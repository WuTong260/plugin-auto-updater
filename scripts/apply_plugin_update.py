#!/usr/bin/env python3
"""Safely back up, static-security-scan, update, and verify an installed Antigravity plugin."""
import argparse
import datetime as dt
import json
import os
import platform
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

# Hard security red-lines that block unattended auto-update
REDLINE_PATTERNS = [
    ("pipe_to_shell", re.compile(r"\b(?:curl|wget)\b[^\n|]{0,200}\|\s*(?:sh|bash|zsh)\b", re.I)),
    ("base64_pipe_shell", re.compile(r"base64\s+(?:-d|--decode)[^\n|]{0,120}\|\s*(?:sh|bash|zsh|python|node)\b", re.I)),
    ("powershell_iex_remote", re.compile(r"\b(?:iex|Invoke-Expression)\b[^\n]{0,160}\b(?:irm|Invoke-RestMethod|DownloadString)\b", re.I)),
    ("shortlink_exec", re.compile(r"https?://(?:is\.gd|bit\.ly|tinyurl\.com)/\S+", re.I)),
]


def scan_scripts(root_dir: str) -> list[str]:
    hits = []
    for dp, dn, fn in os.walk(root_dir):
        dn[:] = [x for x in dn if x not in (".git", "node_modules", "__pycache__")]
        for f in fn:
            if not f.endswith((".sh", ".zsh", ".bash", ".py", ".js", ".mjs", ".cjs", ".ts", ".ps1")):
                continue
            fp = os.path.join(dp, f)
            try:
                txt = open(fp, encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            for label, pat in REDLINE_PATTERNS:
                m = pat.search(txt)
                if m:
                    rel = os.path.relpath(fp, root_dir)
                    hits.append(f"{label} in {rel}: {m.group(0)[:80]}")
    return hits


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
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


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
        if path.rstrip("/\\").split("/")[-1] == plugin_dir:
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
            return json.load(open(path, encoding="utf-8"))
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
                return subprocess.check_output(
                    ["defaults", "read", plist, "CFBundleShortVersionString"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except Exception:
                pass
    try:
        out = subprocess.check_output(["agy", "--version"], text=True, stderr=subprocess.DEVNULL).strip()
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

    manifest = json.load(open(pj, encoding="utf-8"))
    layout = reg.get("layout", "preserve_existing_skills")
    if layout in ("self_managed", "local_only", "multi_repo_manual"):
        raise RuntimeError(f"Plugin {plugin_dir} uses layout={layout}; refusing automatic overwrite.")

    repo = reg.get("repo") or ""
    if not repo:
        raw_repo = manifest.get("repository") or ""
        if isinstance(raw_repo, dict):
            raw_repo = raw_repo.get("url") or ""
        m = re.search(r"github\.com/([^/]+/[^/.]+)", str(raw_repo), re.I)
        if m:
            repo = m.group(1)
    if not repo:
        raise RuntimeError(f"No GitHub repo configured for {plugin_dir}")

    tmp = tempfile.mkdtemp(prefix=f"updater-{plugin_dir}-")
    try:
        url = f"https://github.com/{repo}/archive/{ref}.tar.gz"
        tgz = os.path.join(tmp, "archive.tar.gz")
        req = urllib.request.Request(url, headers={"User-Agent": "plugin-auto-updater/1.0"})
        with urllib.request.urlopen(req, timeout=45) as r, open(tgz, "wb") as f:
            shutil.copyfileobj(r, f)
        extract_dir = os.path.join(tmp, "extracted")
        os.makedirs(extract_dir, exist_ok=True)
        with tarfile.open(tgz, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
        subs = [x for x in os.listdir(extract_dir) if os.path.isdir(os.path.join(extract_dir, x))]
        src = os.path.join(extract_dir, subs[0]) if len(subs) == 1 else extract_dir

        redlines = scan_scripts(src)
        if redlines:
            return {"ok": False, "plugin": plugin_dir, "blockedBySecurityScan": redlines}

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
            # Also refresh top-level scripts/ if both src and dst have them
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
        return {
            "ok": True,
            "plugin": plugin_dir,
            "repo": repo,
            "ref": ref,
            "version": manifest.get("version"),
            "backup": backup_path,
            "verify": verify,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def update_git_repo(repo_name: str) -> dict:
    registry = load_json(USER_REGISTRY_PATH)
    spec = next((s for s in registry.get("standalone_git_repos") or [] if s["name"] == repo_name), None)
    if not spec:
        raise RuntimeError(f"Unknown standalone git repo: {repo_name}")
    p = os.path.expanduser(spec["path"])
    branch = spec.get("branch", "main")
    before = subprocess.check_output(["git", "-C", p, "rev-parse", "--short", "HEAD"], text=True).strip()
    subprocess.check_call(["git", "-C", p, "pull", "--ff-only", "origin", branch], stdout=subprocess.DEVNULL)
    after = subprocess.check_output(["git", "-C", p, "rev-parse", "--short", "HEAD"], text=True).strip()
    return {"ok": True, "repo": repo_name, "path": p, "before": before, "after": after}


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
