#!/usr/bin/env bash
# Zero-token pass-through pre-gate script for Antigravity app update detection.
# Exits 0 silently (0 LLM tokens) when the local Antigravity version has not changed.
# When the version changes (or --force is passed), execs "$@" (e.g. agentapi ...).
set -euo pipefail

FORCE=0
if [[ "${1:-}" == "--force" ]]; then
  FORCE=1
  shift
fi

DATA_DIR="${PLUGIN_AUTO_UPDATER_DATA_DIR:-$HOME/.gemini/antigravity/scratch/plugin-auto-updater}"
STATE_FILE="$DATA_DIR/state.json"

CUR_VER=""
if [[ -f "/Applications/Antigravity.app/Contents/Info.plist" ]]; then
  CUR_VER="$(/usr/bin/defaults read /Applications/Antigravity.app/Contents/Info.plist CFBundleShortVersionString 2>/dev/null || true)"
elif command -v agy >/dev/null 2>&1; then
  CUR_VER="$(agy --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 || true)"
fi

if [[ -z "$CUR_VER" ]]; then
  exit 0
fi

LAST_VER=""
if [[ -f "$STATE_FILE" ]]; then
  LAST_VER="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("last_app_version",""))' "$STATE_FILE" 2>/dev/null || true)"
fi

if [[ "$FORCE" -eq 0 && "$CUR_VER" == "$LAST_VER" ]]; then
  exit 0
fi

exec "$@"
