# Plugin Auto Updater（客户端更新后插件自动巡检与安全更新）

[English](./README.md) | 简体中文

面向 **Google Antigravity**（跨 macOS / Windows / Linux，纯 Python 3.9+ 标准库零依赖）的本地插件维护工具：通过**零 Token 消耗的跨平台版本门控脚本**检测客户端升级，在升级后自动巡检全部已启用插件的上游版本、评估真实更新价值、执行分层静态安全扫描与原子替换备份，并自主完成高价值插件的更新与重载校验。

## 核心特性

- **跨平台零消耗版本门控（`skills/plugin-auto-updater/scripts/gate_app_update.py`）**：纯 Python 检测 macOS `Antigravity.app`（或 Windows/Linux `agy --version`）版本号并与 `state.json` 比对；版本未变时静默退出（**0 Token 消耗、0 打扰**），仅在检测到升级时唤醒 Agent。
- **自动发现上游仓库（`skills/plugin-auto-updater/scripts/check_plugin_updates.py`）**：通过 `GetAllPlugins` 获取本机已启用插件列表（兼容 Windows/POSIX 路径与带点号 `.` 的仓库名如 `owner/next.js`），支持 `registry.json` 指定自定义 `branch` 并自带 `main → master` 自动回退。
- **价值评估过滤噪音**：只更新有实质价值的改动（兼容性修复、Bug 修复、新功能、Token 优化），自动跳过已禁用插件、官方商店托管插件、自带自动更新的插件，以及仅改 README/SEO/赞助商的噪音提交。
- **分层安全红线熔断 + 原子替换回滚（`skills/plugin-auto-updater/scripts/apply_plugin_update.py`）**：
  - 覆盖前扫描可执行脚本、`hooks.json`/`mcp_config.json`，以及 `SKILL.md`/`agents/*.md`/`rules/*.md`（拦截 `curl|sh`、`base64 -d | sh`、远程 PowerShell `iex`、短链执行、Prompt 注入覆盖与隐蔽外传）；`--git-repo` 模式也会先 `git fetch` 扫描改动文件再合并；
  - 更新前自动打包备份至 `~/.gemini/antigravity/scratch/plugin-auto-updater/backups/`（每插件保留最近 2 份），采用同级临时目录原子替换并在异常时自动回滚；
  - 兼容 Python 3.9+（不支持 `tarfile.data_filter` 时自动走路径穿越校验兜底），更新后通过 `GetAllPlugins` 校验重载状态。

## 安装方式

### 方式一：安装为 Antigravity 本地插件（推荐）

```bash
git clone https://github.com/WuTong260/plugin-auto-updater.git ~/.gemini/config/plugins/plugin-auto-updater
chmod +x ~/.gemini/config/plugins/plugin-auto-updater/skills/plugin-auto-updater/scripts/*.py
```

### 方式二：通过 `skills.sh` 一键安装

所有辅助脚本均随 Skill 打包在 `skills/plugin-auto-updater/scripts/` 内，通过 `skills.sh` 安装同样完整可用：

```bash
npx skills add WuTong260/plugin-auto-updater
```

## 可选：配置为每日零消耗检测 + 更新后自动执行

1. 记录当前 Antigravity 基线版本号：
   ```bash
   python3 ~/.gemini/config/plugins/plugin-auto-updater/skills/plugin-auto-updater/scripts/apply_plugin_update.py --record-app-version
   ```
2. 复制 `examples/sidecar.example.json` 到 `~/.gemini/config/sidecars/plugin-auto-updater/sidecar.json`，将 `/ABSOLUTE/PATH/TO/HOME` 替换为你的 `$HOME` 路径并在 Antigravity 的 **Automations** 面板中手动启用。

> **关于固定推送到同一对话**：由于本任务在 `agentapi` 前加了自定义零消耗门控脚本（`gate_app_update.py`），Antigravity 调度器会忽略内置的 `--reuse-conversation` 参数。如需固定推送到某一条对话，请将 `args` 中的 `"new-conversation", "--model=flash", "--"` 替换为 `"send-message", "--as-user", "--model=flash", "<你的对话ID>"`。

## 姊妹插件

推荐搭配 **[weekly-skill-scout](https://github.com/WuTong260/weekly-skill-scout)**：每周自动复盘你近 7 天的 Antigravity 作业场景，结合 `skills.sh` 与 GitHub 推荐高赞 Skill。

## 协议

[MIT](./LICENSE)
