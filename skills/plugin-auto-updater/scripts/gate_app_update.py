#!/usr/bin/env python3
"""Cross-platform zero-token pre-gate for Antigravity app update detection.

Exits 0 silently (0 LLM tokens) when the local Antigravity version has not changed.
When the version changes (or --force is passed), executes the remaining command
arguments (e.g. `agentapi new-conversation --model=flash -- "..."`).
"""
from __future__ import annotations

import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys

DATA_DIR = os.path.expanduser(
    os.environ.get("PLUGIN_AUTO_UPDATER_DATA_DIR") or "~/.gemini/antigravity/scratch/plugin-auto-updater"
)
STATE_FILE = os.path.join(DATA_DIR, "state.json")


def get_current_version() -> str:
    if platform.system() == "Darwin":
        plist = "/Applications/Antigravity.app/Contents/Info.plist"
        if os.path.isfile(plist):
            try:
                with open(plist, "rb") as f:
                    ver = str(plistlib.load(f).get("CFBundleShortVersionString") or "").strip()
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


def get_last_version(state_file: str) -> str:
    if not os.path.isfile(state_file):
        return ""
    try:
        with open(state_file, encoding="utf-8") as f:
            return str(json.load(f).get("last_app_version") or "").strip()
    except Exception:
        return ""


def main(argv: list[str]) -> int:
    force = False
    args = list(argv)
    if args and args[0] == "--force":
        force = True
        args.pop(0)

    if not args:
        return 0

    cur_ver = get_current_version()
    if not cur_ver and not force:
        return 0

    last_ver = get_last_version(STATE_FILE)
    if not force and cur_ver == last_ver:
        return 0

    cmd = shutil.which(args[0]) or args[0]
    if platform.system() == "Windows":
        return subprocess.call([cmd, *args[1:]])
    os.execvp(cmd, [cmd, *args[1:]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
