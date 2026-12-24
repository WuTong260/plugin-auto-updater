# Plugin Auto Updater

English | [简体中文](./README_CN.md)

An AI agent plugin & skill for **Google Antigravity** that detects desktop app updates via a **zero-token pre-gate**, audits all enabled local plugins against upstream GitHub releases & commits, evaluates real update value, runs static security red-line scans and automatic backups, and autonomously updates valuable plugins.

## Key Features

- **Zero-Token Pre-Gate (`scripts/gate_app_update.sh`)**: Checks `Antigravity.app` (macOS) or `agy --version` (Linux/CLI) against `state.json`. Exits `0` silently with **0 LLM tokens** when the app has not updated.
- **Automatic Repo Discovery (`scripts/check_plugin_updates.py`)**: Reads live plugin status from `GetAllPlugins` and discovers upstream GitHub repos from each plugin's `plugin.json` `repository` field (with optional custom layout overrides in `~/.gemini/antigravity/scratch/plugin-auto-updater/registry.json`).
- **Value-Driven Filtering**: Skips disabled plugins, Marketplace-managed plugins, self-updating plugins, and README/SEO/sponsor-only churn.
- **Safety Circuit Breaker & Automatic Backups (`scripts/apply_plugin_update.py`)**:
  - Scans all scripts for hard red-lines (`curl|sh`, `wget|sh`, `base64 -d | sh`, remote PowerShell `iex`, shortlink execution) before touching disk.
  - Backs up each plugin as `.tar.gz` (retaining the latest 2 snapshots per plugin) before updating.
  - Preserves your `plugin.json` and verifies live loading via `GetAllPlugins`.

## Installation

### Option 1: Install as an Antigravity Plugin (Recommended)

```bash
git clone https://github.com/WuTong260/plugin-auto-updater.git ~/.gemini/config/plugins/plugin-auto-updater
chmod +x ~/.gemini/config/plugins/plugin-auto-updater/scripts/*.py ~/.gemini/config/plugins/plugin-auto-updater/scripts/*.sh
```

### Option 2: Install via `skills.sh` CLI

```bash
npx skills add WuTong260/plugin-auto-updater
```

## Optional: Run Automatically After Every Antigravity Update

1. Record your current baseline version:
   ```bash
   python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/apply_plugin_update.py --record-app-version
   ```
2. Copy `examples/sidecar.example.json` to `~/.gemini/config/sidecars/plugin-auto-updater/sidecar.json`, replace `/ABSOLUTE/PATH/TO/HOME` with your `$HOME` path, and enable it in Antigravity's **Automations** dashboard.

> **Tip**: To pin every update report into a single dedicated conversation instead of opening a new chat, replace `"new-conversation", "--model=flash", "--"` with `"send-message", "--as-user", "--model=flash", "<your-conversation-id>"`.

## Companion Plugin

Pair with **[weekly-skill-scout](https://github.com/WuTong260/weekly-skill-scout)** to scan your last 7 days of Antigravity conversations every week and discover high-star community skills tailored to your active workflows.

## License

[MIT](./LICENSE)
