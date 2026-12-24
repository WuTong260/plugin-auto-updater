# Plugin Auto Updater（客户端更新后插件自动巡检与安全更新）

[English](./README.md) | 简体中文

面向 **Google Antigravity** 的本地插件维护工具：通过**零 Token 消耗的版本门控脚本**检测客户端升级，在升级后自动巡检全部已启用插件的上游版本、评估真实更新价值、执行静态安全红线扫描与自动备份，并自主完成高价值插件的更新与重载校验。

## 核心特性

- **零消耗版本门控（`scripts/gate_app_update.sh`）**：检测 macOS `Antigravity.app`（或 `agy --version`）版本号与 `state.json` 比对；版本未变时静默退出（**0 Token 消耗、0 打扰**），仅在检测到升级时唤醒 Agent。
- **自动发现上游仓库（`scripts/check_plugin_updates.py`）**：通过 `GetAllPlugins` 获取本机已启用插件列表，自动读取各插件 `plugin.json` 中的 `repository` 字段，并支持在 `~/.gemini/antigravity/scratch/plugin-auto-updater/registry.json` 中配置自定义目录结构或独立 Git 仓库（参考 `examples/registry.example.json`）。
- **价值评估过滤噪音**：只更新有实质价值的改动（兼容性修复、Bug 修复、新功能、Token 优化），自动跳过已禁用插件、官方商店托管插件、自带自动更新的插件，以及仅改 README/SEO/赞助商的噪音提交。
- **安全红线熔断 + 自动备份（`scripts/apply_plugin_update.py`）**：
  - 覆盖前对所有脚本做静态安全扫描（拦截 `curl|sh`、`wget|sh`、`base64 -d | sh`、远程 PowerShell `iex`、短链执行），命中即熔断中止并上报人工审查；
  - 更新前自动把旧版打包备份至 `~/.gemini/antigravity/scratch/plugin-auto-updater/backups/`（每插件保留最近 2 份）；
  - 保留原有 `plugin.json`（仅更新版本号），并通过 `GetAllPlugins` 校验重载结果。

## 安装方式

### 方式一：安装为 Antigravity 本地插件（推荐）

```bash
git clone https://github.com/WuTong260/plugin-auto-updater.git ~/.gemini/config/plugins/plugin-auto-updater
chmod +x ~/.gemini/config/plugins/plugin-auto-updater/scripts/*.py ~/.gemini/config/plugins/plugin-auto-updater/scripts/*.sh
```

### 方式二：通过 `skills.sh` 一键安装

```bash
npx skills add WuTong260/plugin-auto-updater
```

## 可选：配置为每日零消耗检测 + 更新后自动执行

1. 记录当前 Antigravity 基线版本号：
   ```bash
   python3 ~/.gemini/config/plugins/plugin-auto-updater/scripts/apply_plugin_update.py --record-app-version
   ```
2. 复制 `examples/sidecar.example.json` 到 `~/.gemini/config/sidecars/plugin-auto-updater/sidecar.json`，将 `/ABSOLUTE/PATH/TO/HOME` 替换为你的 `$HOME` 路径并在 Antigravity 的 **Automations** 面板中手动启用。

> **小技巧**：如果希望每次更新报告固定推送到同一条置顶对话里，把 `args` 中的 `"new-conversation", "--model=flash", "--"` 替换为 `"send-message", "--as-user", "--model=flash", "<你的对话ID>"` 即可。

## 姊妹插件

推荐搭配 **[weekly-skill-scout](https://github.com/WuTong260/weekly-skill-scout)**：每周自动复盘你近 7 天的 Antigravity 作业场景，结合 `skills.sh` 与 GitHub 推荐高赞 Skill。

## 协议

[MIT](./LICENSE)
