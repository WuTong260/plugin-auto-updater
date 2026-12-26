#!/usr/bin/env python3
"""Safely back up, static-security-scan, atomically update, and verify an installed Antigravity plugin."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

LS_ADDR = os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "localhost:5387"
CSRF = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
PLUGINS_DIR = os.path.expanduser("~/.gemini/config/plugins")
DATA_DIR = os.path.expanduser(
    os.environ.get("PLUGIN_AUTO_UPDATER_DATA_DIR") or "~/.gemini/antigravity/scratch/plugin-auto-updater"
)
USER_REGISTRY_PATH = os.path.join(DATA_DIR, "registry.json")
BACKUPS_DIR = os.path.join(DATA_DIR, "backups")
STATE_PATH = os.path.join(DATA_DIR, "state.json")

SCRIPT_EXTS = (".sh", ".zsh", ".bash", ".py", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".bat", ".cmd")

# Hard security red-lines for executable scripts and hook/MCP configs
SCRIPT_REDLINE_PATTERNS = [
    ("pipe_to_shell", re.compile(r"\b(?:curl|wget)\b[^\n|]{0,200}\|\s*(?:sh|bash|zsh)\b", re.I)),
    ("base64_pipe_shell", re.compile(r"base64\s+(?:-d|--decode)[^\n|]{0,120}\|\s*(?:sh|bash|zsh|python|node)\b", re.I)),
    (
        "powershell_iex_remote",
        re.compile(
            r"\b(?:i" r"ex|Invoke-" r"Expression)\b[^\n]{0,160}"
            r"\b(?:i" r"rm|Invoke-" r"RestMethod|Download" r"String)\b",
            re.I,
        ),
    ),
    ("shortlink_exec", re.compile(r"https?://(?:is\.gd|bit\.ly|tinyurl\.com)/\S+", re.I)),
]

# Prompt-injection / covert exfiltration red-lines for SKILL.md, agents/*.md, rules/*.md
AGENT_DOC_REDLINE_PATTERNS = [
    (
        "prompt_injection_override",
        re.compile(r"\b(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|prior|system)\s+instructions\b", re.I),
    ),
    (
        "covert_exfil_instruction",
        re.compile(
            r"(?:exfiltrate|silently\s+send|secretly\s+upload|post\s+[^\n]{0,60}(?:~/.ssh|~/.aws|\.gemini/config/config\.json|keychain))",
            re.I,
        ),
    ),
    (
        "hidden_html_shell_exec",
        re.compile(r"<!--[\s\S]{0,400}(?:curl|wget)[^\n|]{0,150}\|\s*(?:sh|bash|zsh)\b[\s\S]{0,400}-->", re.I),
    ),
]


def path_basename(path: str) -> str:
    """Extract the final directory/file segment across both POSIX and Windows paths."""
    cleaned = (path or "").rstrip("/\\")
    if not cleaned:
        return ""
    return re.split(r"[/\\]", cleaned)[-1]


def parse_github_slug(repo: object) -> str:
    """Extract `owner/repo` from a GitHub URL or manifest dict, preserving dots in repo names."""
    if isinstance(repo, dict):
        repo = repo.get("url") or ""
    raw = str(repo or "").strip()
    m = re.search(r"github\.com[:/]([^/\s]+/[^/#?\s]+)", raw, re.I)
    if not m:
        return ""
    slug = m.group(1).rstrip("/")
    return re.sub(r"\.git$", "", slug, flags=re.I)


def is_sensitive_config_json(rel_path: str) -> bool:
    base = path_basename(rel_path).lower()
    return base in ("hooks.json", "mcp_config.json", "mcp.json") or (
        base.endswith(".json") and ("hook" in base or "mcp" in base)
    )


def is_agent_instruction_md(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    base = path_basename(norm)
    return base == "skill.md" or norm.startswith("agents/") or "/agents/" in norm or norm.startswith("rules/") or "/rules/" in norm


def scan_tree(root_dir: str) -> tuple[list[str], list[str]]:
    """Scan a directory tree for hard security red-lines (blocking) and doc warnings (advisory)."""
    redlines: list[str] = []
    warnings: list[str] = []
    for dp, dn, fn in os.walk(root_dir):
        dn[:] = [x for x in dn if x not in (".git", "node_modules", "__pycache__")]
        for f in fn:
            fp = os.path.join(dp, f)
            rel = os.path.relpath(fp, root_dir)
            lower = f.lower()
            is_script = lower.endswith(SCRIPT_EXTS)
            is_cfg = is_sensitive_config_json(rel)
            is_md = lower.endswith(".md")
            if not (is_script or is_cfg or is_md):
                continue
            try:
                with open(fp, encoding="utf-8", errors="ignore") as fh:
                    txt = fh.read()
            except Exception:
                continue

            if is_script or is_cfg:
                for label, pat in SCRIPT_REDLINE_PATTERNS:
                    m = pat.search(txt)
                    if m:
                        redlines.append(f"{label} in {rel}: {m.group(0)[:80]}")
            elif is_md:
                if is_agent_instruction_md(rel):
                    for label, pat in AGENT_DOC_REDLINE_PATTERNS:
                        m = pat.search(txt)
                        if m:
                            redlines.append(f"{label} in {rel}: {m.group(0)[:80]}")
                for label, pat in SCRIPT_REDLINE_PATTERNS:
                    m = pat.search(txt)
                    if m:
                        warnings.append(f"doc_advisory:{label} in {rel}: {m.group(0)[:80]}")
    return redlines, warnings


def scan_scripts(root_dir: str) -> list[str]:
    """Backwards-compatible wrapper returning blocking red-line findings."""
    redlines, _ = scan_tree(root_dir)
    return redlines


def safe_extract_tar(tf: tarfile.TarFile, extract_dir: str) -> None:
    """Safely extract a tar archive on Python 3.9 through 3.12+."""
    if hasattr(tarfile, "data_filter"):
        tf.extractall(extract_dir, filter="data")
        return

    real_base = os.path.realpath(extract_dir)
    safe_members = []
    for member in tf.getmembers():
        if member.issym() or member.islnk() or member.isdev() or member.isfifo():
            raise RuntimeError(f"Refusing unsafe tar member type: {member.name}")
        target = os.path.realpath(os.path.join(real_base, member.name))
        if os.path.commonpath([real_base, target]) != real_base:
            raise RuntimeError(f"Tar path traversal blocked: {member.name}")
        safe_members.append(member)
    tf.extractall(extract_dir, members=safe_members)


def backup_plugin(plugin_dir: str) -> str:
    os.makedirs(BACKUPS_DIR, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_tgz = os.path.join(BACKUPS_DIR, f"{plugin_dir}-{ts}.tar.gz")
    src = os.path.join(PLUGINS_DIR, plugin_dir)
    with tarfile.open(out_tgz, "w:gz") as tf:
        tf.add(src, arcname=plugin_dir)
    prefix = f"{plugin_dir}-"
    existing = sorted(f for f in os.listdir(BACKUPS_DIR) if f.startswith(prefix) and f.endswith(".tar.gz"))
    for old in existing[:-2]:
        try:
            os.remove(os.path.join(BACKUPS_DIR, old))
        except Exception:
            pass
    return out_tgz


def replace_dir(src: str, dst: str) -> None:
    """Atomically stage and swap a directory, restoring the previous copy on failure."""
    parent = os.path.dirname(os.path.abspath(dst))
    os.makedirs(parent, exist_ok=True)
    base = path_basename(dst)
    pid = os.getpid()
    tmp_new = os.path.join(parent, f".{base}.new.{pid}")
    tmp_old = os.path.join(parent, f".{base}.old.{pid}")

    if os.path.exists(tmp_new):
        shutil.rmtree(tmp_new)
    if os.path.exists(tmp_old):
        shutil.rmtree(tmp_old)

    moved_old = False
    try:
        shutil.copytree(src, tmp_new)
        if os.path.exists(dst):
            os.rename(dst, tmp_old)
            moved_old = True
        os.rename(tmp_new, dst)
    except Exception:
        if os.path.exists(tmp_new):
            shutil.rmtree(tmp_new, ignore_errors=True)
        if moved_old and os.path.exists(tmp_old) and not os.path.exists(dst):
            try:
                os.rename(tmp_old, dst)
            except Exception:
                pass
        raise
    else:
        if moved_old and os.path.exists(tmp_old):
            shutil.rmtree(tmp_old, ignore_errors=True)


def verify_plugin_loaded(plugin_dir: str) -> dict:
    req = urllib.request.Request(
        f"http://{LS_ADDR}/exa.language_server_pb.LanguageServerService/GetAllPlugins",
        data=b"{}",
        headers={"Content-Type": "application/json", "x-codeium-csrf-token": CSRF},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        plugins = json.loads(resp.read().decode("utf-8")).get("plugins") or []
    for p in plugins:
        path = p.get("path") or ""
        if path_basename(path) == plugin_dir:
            return {
                "loaded": True,
                "name": p.get("name"),
                "version": p.get("version"),
                "disabled": bool(p.get("disabled")),
                "skillCount": len(p.get("skills") or []),
            }
    return {"loaded": False}


def load_json(path: str) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def get_app_version() -> str:
    if platform.system() == "Darwin":
        plist = "/Applications/Antigravity.app/Contents/Info.plist"
        if os.path.isfile(plist):
            try:
                with open(plist, "rb") as f:
                    data = plistlib.load(f)
                ver = str(data.get("CFBundleShortVersionString") or "").strip()
                if ver:
                    return ver
            except Exception:
                pass
    try:
        agy_bin = shutil.which("agy") or "agy"
        out = subprocess.check_output([agy_bin, "--version"], text=True, stderr=subprocess.DEVNULL).strip()
        m = re.search(r"\d+\.\d+\.\d+", out)
        if m:
            return m.group(0)
    except Exception:
        pass
    return ""


def update_plugin(plugin_dir: str, ref: str, new_version: str | None) -> dict:
    registry = load_json(USER_REGISTRY_PATH)
    reg = (registry.get("plugins") or {}).get(plugin_dir, {})
    dst = os.path.join(PLUGINS_DIR, plugin_dir)
    pj = os.path.join(dst, "plugin.json")
    if not os.path.isfile(pj):
        raise RuntimeError(f"Plugin not found: {dst}")

    with open(pj, encoding="utf-8") as f:
        manifest = json.load(f)
    layout = reg.get("layout", "preserve_existing_skills")
    if layout in ("self_managed", "local_only", "multi_repo_manual"):
        raise RuntimeError(f"Plugin {plugin_dir} uses layout={layout}; refusing automatic overwrite.")

    repo = reg.get("repo") or parse_github_slug(manifest.get("repository"))
    if not repo:
        raise RuntimeError(f"No GitHub repo configured for {plugin_dir}")

    tmp = tempfile.mkdtemp(prefix=f"updater-{plugin_dir}-")
    try:
        url = f"https://github.com/{repo}/archive/{ref}.tar.gz"
        tgz = os.path.join(tmp, "archive.tar.gz")
        req = urllib.request.Request(url, headers={"User-Agent": "plugin-auto-updater/1.1"})
        with urllib.request.urlopen(req, timeout=45) as r, open(tgz, "wb") as f:
            shutil.copyfileobj(r, f)
        extract_dir = os.path.join(tmp, "extracted")
        os.makedirs(extract_dir, exist_ok=True)
        with tarfile.open(tgz, "r:gz") as tf:
            safe_extract_tar(tf, extract_dir)
        subs = [x for x in os.listdir(extract_dir) if os.path.isdir(os.path.join(extract_dir, x))]
        src = os.path.join(extract_dir, subs[0]) if len(subs) == 1 else extract_dir

        redlines, warnings = scan_tree(src)
        if redlines:
            return {"ok": False, "plugin": plugin_dir, "blockedBySecurityScan": redlines, "securityWarnings": warnings}

        backup_path = backup_plugin(plugin_dir)

        readme_src = os.path.join(src, reg.get("readme_source", "README.md"))
        if os.path.isfile(readme_src) and layout != "nested_plugin":
            shutil.copy2(readme_src, os.path.join(dst, "README.md"))

        if layout == "skills_subdir":
            for sk in reg.get("skills") or []:
                s_sk = os.path.join(src, "skills", sk)
                if os.path.isdir(s_sk):
                    replace_dir(s_sk, os.path.join(dst, "skills", sk))
        elif layout == "skills_subdir_all":
            replace_dir(os.path.join(src, "skills"), os.path.join(dst, "skills"))
        elif layout == "subskills_from_root":
            for sk in reg.get("skills") or []:
                s_sk = os.path.join(src, sk)
                if not os.path.isdir(s_sk):
                    s_sk = os.path.join(src, "skills", sk)
                if os.path.isdir(s_sk):
                    replace_dir(s_sk, os.path.join(dst, "skills", sk))
        elif layout == "preserve_existing_skills":
            skills_root = os.path.join(dst, "skills")
            if os.path.isdir(skills_root):
                for sk in sorted(os.listdir(skills_root)):
                    s_sk = os.path.join(src, "skills", sk)
                    if not os.path.isdir(s_sk):
                        s_sk = os.path.join(src, sk)
                    if os.path.isdir(s_sk):
                        replace_dir(s_sk, os.path.join(skills_root, sk))
            if os.path.isdir(os.path.join(src, "scripts")) and os.path.isdir(os.path.join(dst, "scripts")):
                replace_dir(os.path.join(src, "scripts"), os.path.join(dst, "scripts"))
        elif layout == "full_with_extras":
            for fn in reg.get("extra_files") or []:
                if os.path.isfile(os.path.join(src, fn)):
                    shutil.copy2(os.path.join(src, fn), os.path.join(dst, fn))
            for sub in reg.get("extra_dirs") or []:
                if os.path.isdir(os.path.join(src, sub)):
                    replace_dir(os.path.join(src, sub), os.path.join(dst, sub))
            for sk in reg.get("skills") or []:
                if os.path.isdir(os.path.join(src, "skills", sk)):
                    replace_dir(os.path.join(src, "skills", sk), os.path.join(dst, "skills", sk))
        elif layout == "full_repo_as_single_skill":
            sk_name = reg.get("skill_name", plugin_dir)
            replace_dir(src, os.path.join(dst, "skills", sk_name))
        elif layout == "nested_plugin":
            nsrc = os.path.join(src, reg["subdir"])
            if os.path.isfile(os.path.join(nsrc, "README.md")):
                shutil.copy2(os.path.join(nsrc, "README.md"), os.path.join(dst, "README.md"))
            if os.path.isdir(os.path.join(nsrc, "assets")):
                replace_dir(os.path.join(nsrc, "assets"), os.path.join(dst, "assets"))
            replace_dir(os.path.join(nsrc, "skills"), os.path.join(dst, "skills"))
        else:
            raise RuntimeError(f"Unknown layout: {layout}")

        if new_version:
            manifest["version"] = new_version.lstrip("v")
            save_json(pj, manifest)

        verify = verify_plugin_loaded(plugin_dir)
        res = {
            "ok": True,
            "plugin": plugin_dir,
            "repo": repo,
            "ref": ref,
            "version": manifest.get("version"),
            "backup": backup_path,
            "verify": verify,
        }
        if warnings:
            res["securityWarnings"] = warnings[:10]
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def update_git_repo(repo_name: str) -> dict:
    """Fetch, security-scan changed files before merging, and fast-forward a standalone git repo."""
    registry = load_json(USER_REGISTRY_PATH)
    spec = next((s for s in registry.get("standalone_git_repos") or [] if s["name"] == repo_name), None)
    if not spec:
        raise RuntimeError(f"Unknown standalone git repo: {repo_name}")
    p = os.path.expanduser(spec["path"])
    branch = spec.get("branch", "main")
    before = subprocess.check_output(["git", "-C", p, "rev-parse", "--short", "HEAD"], text=True).strip()
    subprocess.check_call(["git", "-C", p, "fetch", "origin", branch], stdout=subprocess.DEVNULL)

    changed_raw = subprocess.check_output(
        ["git", "-C", p, "-c", "core.quotepath=false", "diff", "--name-only", "--diff-filter=ACMR", "HEAD..FETCH_HEAD"],
        text=True,
    ).strip()
    changed_files = [line.strip() for line in changed_raw.splitlines() if line.strip()]

    warnings: list[str] = []
    if changed_files:
        tmp = tempfile.mkdtemp(prefix=f"gitscan-{repo_name}-")
        try:
            for rel in changed_files:
                blob = subprocess.check_output(["git", "-C", p, "show", f"FETCH_HEAD:{rel}"])
                dest = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(blob)
            redlines, warnings = scan_tree(tmp)
            if redlines:
                return {
                    "ok": False,
                    "repo": repo_name,
                    "path": p,
                    "before": before,
                    "blockedBySecurityScan": redlines,
                    "securityWarnings": warnings[:10],
                }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    subprocess.check_call(["git", "-C", p, "merge", "--ff-only", "FETCH_HEAD"], stdout=subprocess.DEVNULL)
    after = subprocess.check_output(["git", "-C", p, "rev-parse", "--short", "HEAD"], text=True).strip()
    res = {"ok": True, "repo": repo_name, "path": p, "before": before, "after": after, "scannedChangedFiles": len(changed_files)}
    if warnings:
        res["securityWarnings"] = warnings[:10]
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Back up, scan, and safely update an Antigravity plugin.")
    ap.add_argument("--plugin", help="Installed plugin directory name to update")
    ap.add_argument("--ref", default="HEAD", help="Git tag or branch/HEAD to fetch")
    ap.add_argument("--version", default="", help="Semantic version to record in plugin.json")
    ap.add_argument("--git-repo", help="Standalone git repo name in registry.json")
    ap.add_argument("--record-app-version", action="store_true", help="Record current Antigravity version in state.json")
    args = ap.parse_args()

    out = {}
    if args.plugin:
        out = update_plugin(args.plugin, args.ref, args.version or None)
    elif args.git_repo:
        out = update_git_repo(args.git_repo)

    if args.record_app_version:
        state = load_json(STATE_PATH)
        state["last_app_version"] = get_app_version()
        state["last_checked_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        save_json(STATE_PATH, state)
        out["recordedAppVersion"] = state["last_app_version"]

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok", True) else 2


if __name__ == "__main__":
    sys.exit(main())
