#!/usr/bin/env python3
"""Check Antigravity app version and upstream release/commit updates for all enabled local plugins.

Auto-discovers upstream GitHub repositories from each installed plugin's plugin.json
`repository` field, and optionally merges custom layout overrides or standalone git repos
from ~/.gemini/antigravity/scratch/plugin-auto-updater/registry.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

LS_ADDR = os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "localhost:5387"
CSRF = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
PLUGINS_DIR = os.path.expanduser("~/.gemini/config/plugins")
DATA_DIR = os.path.expanduser(
    os.environ.get("PLUGIN_AUTO_UPDATER_DATA_DIR") or "~/.gemini/antigravity/scratch/plugin-auto-updater"
)
USER_REGISTRY_PATH = os.path.join(DATA_DIR, "registry.json")
STATE_PATH = os.path.join(DATA_DIR, "state.json")
NS = {"a": "http://www.w3.org/2005/Atom"}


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


def clean_html(s: str, limit: int = 900) -> str:
    s = re.sub(r"<li[^>]*>", "\n- ", s)
    s = re.sub(r"<(p|br|h[1-6]|div)[^>]*>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    lines = [re.sub(r"\s+", " ", line).strip() for line in html.unescape(s).splitlines()]
    return "\n".join(line for line in lines if line)[:limit]


def fetch_text(url: str, timeout: int = 12) -> str:
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "plugin-auto-updater/1.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 404 or attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))
        except Exception:
            if attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))
    return ""


def parse_atom(url: str, limit: int = 3, with_notes: bool = False) -> list[dict]:
    txt = fetch_text(url)
    root = ET.fromstring(txt)
    out = []
    for e in root.findall("a:entry", NS)[:limit]:
        title = (e.findtext("a:title", "", NS) or "").strip()
        upd = (e.findtext("a:updated", "", NS) or "").strip()[:10]
        eid = (e.findtext("a:id", "", NS) or "").strip()
        link = e.find("a:link", NS)
        href = link.attrib.get("href", "") if link is not None else ""
        tag = href.rstrip("/").split("/")[-1] if "/releases/tag/" in href else ""
        sha = eid.split("/")[-1][:7] if "Commit/" in eid else ""
        item = {"title": title[:100], "date": upd, "tag": tag, "sha": sha}
        if with_notes:
            item["notes"] = clean_html(e.findtext("a:content", "", NS) or "", 700)
        out.append(item)
    return out


def parse_skill_path_atom(repo: str, skill_path: str, branch: str | None = None) -> list[dict]:
    """Fetch commits for a subpath; tries configured branch or falls back from main -> master on 404."""
    branches = [branch] if branch else ["main", "master"]
    last_err: Exception | None = None
    for br in branches:
        try:
            return parse_atom(f"https://github.com/{repo}/commits/{br}/{skill_path}.atom", 2)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code != 404:
                raise
        except Exception as e:
            last_err = e
            raise
    if last_err is not None:
        raise last_err
    return []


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


def load_json(path: str) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def get_all_plugins() -> list[dict]:
    req = urllib.request.Request(
        f"http://{LS_ADDR}/exa.language_server_pb.LanguageServerService/GetAllPlugins",
        data=b"{}",
        headers={"Content-Type": "application/json", "x-codeium-csrf-token": CSRF},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8")).get("plugins") or []


def extract_repo_from_manifest(plugin_dir: str) -> str:
    pj = os.path.join(PLUGINS_DIR, plugin_dir, "plugin.json")
    if not os.path.isfile(pj):
        return ""
    try:
        with open(pj, encoding="utf-8") as f:
            info = json.load(f)
        return parse_github_slug(info.get("repository"))
    except Exception:
        return ""


def plugin_local_mtime(plugin_dir: str) -> str:
    p = os.path.join(PLUGINS_DIR, plugin_dir)
    latest = os.path.getmtime(p)
    for fn in ("plugin.json", "README.md"):
        fp = os.path.join(p, fn)
        if os.path.exists(fp):
            latest = max(latest, os.path.getmtime(fp))
    return dt.datetime.fromtimestamp(latest).strftime("%Y-%m-%d")


def check_one_plugin(item: dict) -> dict:
    d = item["dir"]
    reg = item["reg"]
    layout = reg.get("layout", "auto")
    out = {
        "dir": d,
        "name": item["name"],
        "localVersion": item.get("version"),
        "localDate": item.get("localDate"),
        "disabled": item.get("disabled", False),
        "layout": layout,
    }
    if item.get("installedFrom"):
        out["status"] = "marketplace_managed"
        return out
    if layout == "local_only":
        out["status"] = "local_only"
        return out
    if layout == "multi_repo_manual":
        sub = {}
        for k, repo in (reg.get("repos") or {}).items():
            try:
                rels = parse_atom(f"https://github.com/{repo}/releases.atom", 2, with_notes=True)
                coms = parse_atom(f"https://github.com/{repo}/commits.atom", 2)
                sub[k] = {"repo": repo, "latestRelease": rels[0] if rels else None, "latestCommit": coms[0] if coms else None}
            except Exception as e:
                sub[k] = {"repo": repo, "error": str(e)}
        out["subRepos"] = sub
        out["status"] = "checked"
        return out

    repo = reg.get("repo") or extract_repo_from_manifest(d)
    if not repo:
        out["status"] = "no_upstream_repo"
        return out
    out["repo"] = repo
    branch = reg.get("branch")
    try:
        rels = parse_atom(f"https://github.com/{repo}/releases.atom", 2, with_notes=True)
        coms = parse_atom(f"https://github.com/{repo}/commits.atom", 4)
        out["latestRelease"] = rels[0] if rels else None
        out["recentCommits"] = coms
        skill_paths = reg.get("skill_commit_paths") or []
        if skill_paths:
            sp_info = {}
            for sp in skill_paths[:8]:
                try:
                    sp_info[sp] = parse_skill_path_atom(repo, sp, branch=branch)
                except Exception as e:
                    sp_info[sp] = [{"error": str(e)}]
            out["skillPathCommits"] = sp_info
        out["status"] = "self_managed" if layout == "self_managed" else "checked"
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
    return out


def check_standalone_repo(spec: dict) -> dict:
    p = os.path.expanduser(spec["path"])
    out = {"name": spec["name"], "path": p, "repo": spec["repo"]}
    if not os.path.isdir(os.path.join(p, ".git")):
        out["status"] = "missing"
        return out
    try:
        local_sha = subprocess.check_output(["git", "-C", p, "rev-parse", "--short", "HEAD"], text=True).strip()
        local_date = subprocess.check_output(["git", "-C", p, "log", "-1", "--format=%ci"], text=True).strip()[:10]
        coms = parse_atom(f"https://github.com/{spec['repo']}/commits.atom", 5)
        out["localSha"] = local_sha
        out["localDate"] = local_date
        out["recentCommits"] = coms
        out["hasNewCommits"] = bool(coms and coms[0].get("sha") and not coms[0]["sha"].startswith(local_sha[:7]))
        out["status"] = "checked"
    except Exception as e:
        out["status"] = "error"
        out["error"] = str(e)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit enabled Antigravity plugins against upstream GitHub releases.")
    ap.add_argument("--include-disabled", action="store_true", help="Also check disabled plugins")
    args = ap.parse_args()

    registry = load_json(USER_REGISTRY_PATH)
    state = load_json(STATE_PATH)
    app_ver = get_app_version()
    last_app_ver = state.get("last_app_version", "")

    app_release_highlights = []
    if app_ver and app_ver != last_app_ver:
        try:
            rel_json = json.loads(fetch_text("https://antigravity.google/api/releases.json"))
            hub = (rel_json.get("latest") or {}).get("hub") or {}
            app_release_highlights = hub.get("highlights") or []
        except Exception:
            pass

    plugins = get_all_plugins()
    jobs = []
    skipped_disabled = []
    for p in plugins:
        if p.get("isBuiltin"):
            continue
        path = p.get("path") or ""
        d = path_basename(path) if path else (p.get("name") or "")
        disabled = bool(p.get("disabled"))
        if disabled and not args.include_disabled:
            skipped_disabled.append({"dir": d, "version": p.get("version")})
            continue
        jobs.append(
            {
                "dir": d,
                "name": p.get("name"),
                "version": p.get("version"),
                "disabled": disabled,
                "installedFrom": p.get("installedFrom"),
                "localDate": plugin_local_mtime(d) if os.path.isdir(os.path.join(PLUGINS_DIR, d)) else None,
                "reg": (registry.get("plugins") or {}).get(d, {}),
            }
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        checked_plugins = list(ex.map(check_one_plugin, jobs))

    standalone = [check_standalone_repo(s) for s in (registry.get("standalone_git_repos") or [])]

    print(
        json.dumps(
            {
                "checkedAt": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                "appVersion": app_ver,
                "lastRecordedAppVersion": last_app_ver,
                "appVersionChanged": bool(app_ver and app_ver != last_app_ver),
                "appReleaseHighlights": app_release_highlights,
                "plugins": checked_plugins,
                "skippedDisabled": skipped_disabled,
                "standaloneRepos": standalone,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
