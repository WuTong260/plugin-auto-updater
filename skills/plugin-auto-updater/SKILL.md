---
name: plugin-auto-updater
description: >-
  Audit all enabled local Antigravity plugins against upstream GitHub releases
  and commits (typically triggered automatically via a zero-token pre-gate
  after Antigravity updates), evaluate real update value (skipping README/SEO
  noise and disabled plugins), run static security red-line scans and automatic
  backups, and autonomously update valuable plugins.
---

# Plugin Auto Updater

Keep locally installed Antigravity plugins healthy and compatible after Antigravity updates, without blindly overwriting plugins on docs-only noise or unsafe scripts.

Scripts live at `~/.gemini/config/plugins/plugin-auto-updater/scripts/`. State, optional layout overrides (`registry.json`), backups, and dated reports live under `~/.gemini/antigravity/scratch/plugin-auto-updater/`.

## Workflow

### 1. Audit App version & all upstream plugin changes (read-only)

```bash
python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/check_plugin_updates.py
```

- Inspect `appVersion`, `lastRecordedAppVersion`, `appReleaseHighlights`, `plugins`, `skippedDisabled`, and `standaloneRepos`.
- The script automatically discovers GitHub repositories from each plugin's `plugin.json` `repository` field, and merges optional overrides from `~/.gemini/antigravity/scratch/plugin-auto-updater/registry.json`.

### 2. Evaluate real update value per enabled plugin

Classify each plugin before touching disk:

- **UPDATE (real value)**:
  - Host compatibility fixes (especially for the newly installed Antigravity release or OS)
  - Real bug fixes, reliability/security fixes, or meaningful new features/APIs
  - Token-budget or skill discovery optimizations
  - Standalone git repositories in `registry.json` with meaningful feature/fix commits
- **SKIP (low value or externally managed)**:
  - Disabled plugins (`skippedDisabled`) — skip unless explicitly requested
  - `marketplace_managed`, `local_only`, built-in plugins
  - `self_managed` plugins (e.g., plugins with their own built-in auto-updater) — report version status only
  - Upstream changes limited to README/docs wording, website SEO, sponsors, badges, or CI-only tweaks with no skill/script impact

### 3. Apply valuable updates with security red-line scan & backup

For each plugin judged **UPDATE**:

- Choose `--ref`: use `latestRelease.tag` when a newer semantic release tag exists, otherwise `HEAD`; pass `--version` when known.
- Run:
  ```bash
  python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/apply_plugin_update.py --plugin "<dir>" --ref "<ref>" --version "<ver>"
  ```
- For standalone git repos configured in `registry.json`:
  ```bash
  python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/apply_plugin_update.py --git-repo "<name>"
  ```
- **Security circuit breaker**: If `apply_plugin_update.py` returns `blockedBySecurityScan` (e.g. `curl|sh`, `base64 -d | sh`, remote PowerShell `iex`, shortlink exec), **never bypass or force-update** — report the exact finding for human review.
- **Backups**: Before overwriting, `apply_plugin_update.py` saves a timestamped `.tar.gz` backup under `~/.gemini/antigravity/scratch/plugin-auto-updater/backups/` (retaining the latest 2 backups per plugin) and verifies reload via `GetAllPlugins`.

### 4. Record current App version & write audit report

- Record the current Antigravity version so the daily pre-gate closes until the next update:
  ```bash
  python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/apply_plugin_update.py --record-app-version
  ```
- Save a dated report to:
  `~/.gemini/antigravity/scratch/plugin-auto-updater/reports/update-YYYY-MM-DD.md`
- Present a concise summary table (matching the user's language) with:
  1. Current Antigravity version (and highlights if newly updated)
  2. **Updated plugins** (old → new version, why it was worth updating, backup path, `GetAllPlugins` verification)
  3. **Skipped plugins** (with reason: docs-only / disabled / marketplace-managed / self-managed)
  4. **Security blocks or errors** (if any)

## Guardrails

- Never read or edit `~/.gemini/config/config.json`.
- Never call restricted Language Server mutation RPCs (`JetboxWriteState`, `DeletePlugin`, `InstallCustomization`).
- Always link managed plugins using `[<name>](customization://<dir>)`.
