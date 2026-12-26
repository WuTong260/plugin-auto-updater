# Plugin Auto Updater

English | [简体中文](./README_CN.md)

An AI agent plugin & skill for **Google Antigravity** (macOS, Windows, Linux; Python 3.9+ stdlib only) that detects desktop app updates via a **zero-token pre-gate**, audits all enabled local plugins against upstream GitHub releases & commits, evaluates real update value, runs layered static security scans and automatic backups, and autonomously updates valuable plugins.

## Key Features

- **Cross-Platform Zero-Token Pre-Gate (`skills/plugin-auto-updater/scripts/gate_app_update.py`)**: Pure Python stdlib checker for `Antigravity.app` (macOS) or `agy --version` (Windows/Linux/CLI) against `state.json`. Exits `0` silently with **0 LLM tokens** when unchanged.
- **Automatic Repo Discovery (`skills/plugin-auto-updater/scripts/check_plugin_updates.py`)**: Reads live plugin status from `GetAllPlugins` (Windows & POSIX path safe), discovers upstream GitHub repos (including dotted repo names like `owner/next.js`), supports custom `branch` overrides with `main → master` fallback, and merges optional overrides from `~/.gemini/antigravity/scratch/plugin-auto-updater/registry.json`.
- **Value-Driven Filtering**: Skips disabled plugins, Marketplace-managed plugins, self-updating plugins, and README/SEO/sponsor-only churn.
- **Layered Security Circuit Breaker & Atomic Backups (`skills/plugin-auto-updater/scripts/apply_plugin_update.py`)**:
  - Scans executable scripts, `hooks.json`/`mcp_config.json`, and `SKILL.md`/`agents/*.md`/`rules/*.md` for hard red-lines (`curl|sh`, `base64 -d | sh`, remote PowerShell `iex`, shortlink execution, prompt-injection overrides, covert exfiltration) before touching disk; also pre-scans fetched diffs for `--git-repo` updates before merging.
  - Backs up each plugin as `.tar.gz` (retaining the latest 2 snapshots per plugin) and performs atomic directory swaps with automatic rollback on failure.
  - Compatible with Python 3.9+ (safe `tarfile` extraction fallback when `tarfile.data_filter` is unavailable) and verifies live reload via `GetAllPlugins`.

## Installation

### Option 1: Install as an Antigravity Plugin (Recommended)

```bash
git clone https://github.com/WuTong260/plugin-auto-updater.git ~/.gemini/config/plugins/plugin-auto-updater
chmod +x ~/.gemini/config/plugins/plugin-auto-updater/skills/plugin-auto-updater/scripts/*.py
```

### Option 2: Install via `skills.sh` CLI

All helper scripts are bundled directly inside `skills/plugin-auto-updater/scripts/`, so `npx skills add` installs the complete self-contained skill:

```bash
npx skills add WuTong260/plugin-auto-updater
```

## Optional: Run Automatically After Every Antigravity Update

1. Record your current baseline version:
   ```bash
   python3 ~/.gemini/config/plugins/plugin-auto-updater/skills/plugin-auto-updater/scripts/apply_plugin_update.py --record-app-version
   ```
2. Copy `examples/sidecar.example.json` to `~/.gemini/config/sidecars/plugin-auto-updater/sidecar.json`, replace `/ABSOLUTE/PATH/TO/HOME` with your `$HOME` path, and enable it in Antigravity's **Automations** dashboard.

> **Pinning reports to one conversation**: Because this schedule wraps `agentapi` behind a custom zero-token pre-gate (`gate_app_update.py`), Antigravity's built-in `--reuse-conversation` flag is ignored by the scheduler. To deliver every update report into a single pinned conversation, replace `"new-conversation", "--model=flash", "--"` with `"send-message", "--as-user", "--model=flash", "<your-conversation-id>"`.

## Companion Plugin

Pair with **[weekly-skill-scout](https://github.com/WuTong260/weekly-skill-scout)** to scan your last 7 days of Antigravity conversations every week and discover high-star community skills tailored to your active workflows.

## License

[MIT](./LICENSE)
