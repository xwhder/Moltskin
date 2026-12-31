<div align="center">

<picture>
  <img src="../logo-wordmark.svg" width="280" alt="Moltskin">
</picture>

### 面向多账号与 AI Agent 的开源指纹浏览器

<p>
  <a href="https://trendshift.io/repositories/400561?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-400561" target="_blank" rel="noopener noreferrer">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://trendshift.io/api/badge/repositories/400561?theme=dark">
      <img src="https://trendshift.io/api/badge/repositories/400561" alt="yushui2022/Moltskin-Browser | Trendshift" width="250" height="55">
    </picture>
  </a>
</p>

<p>
  <a href="https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22"><img src="https://img.shields.io/badge/版本-v1.0.22-2563eb?style=flat-square" alt="v1.0.22"></a>
  <a href="https://github.com/yushui2022/Moltskin-Browser/releases"><img src="https://img.shields.io/github/downloads/yushui2022/Moltskin-Browser/total?style=flat-square&amp;label=%E4%B8%8B%E8%BD%BD%E9%87%8F&amp;color=brightgreen" alt="GitHub 下载量"></a>
  <img src="https://img.shields.io/badge/内核-Chromium_159.0.8154.113-0f172a?style=flat-square" alt="Chromium 159.0.8154.113">
  <img src="https://img.shields.io/badge/运行平台-macOS_arm64_%7C_Windows_x64_%7C_Linux_x86__64-475569?style=flat-square" alt="运行平台">
  <a href="../../LICENSE"><img src="https://img.shields.io/badge/开源协议-MIT-16a34a?style=flat-square" alt="MIT"></a>
</p>

<p>
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="README.fr.md">Français</a>
</p>

<p>
  <a href="https://moltskin.org/zh/"><strong>官方网站</strong></a> ·
  <a href="https://moltskin.org/zh/tutorials/">实战攻略</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#下载安装v1022">桌面端下载</a> ·
  <a href="#ai-agentmcp-与-playwright">AI 与 MCP</a> ·
  <a href="#文档索引">文档</a> ·
  <a href="https://discord.gg/KaRR3RXVB">Discord</a> ·
  <a href="#社区共建">社区与微信群</a>
</p>

</div>

---

**Moltskin** 是一款本地优先、MIT 开源的**防关联指纹浏览器**（基于自研 C++ 补丁的 Chromium `159` 内核）。每个窗口运行在物理隔离的配置目录中，拥有自洽的硬件/系统指纹、独立 Cookie 与专属代理——既可作为开箱即用的**多账号桌面浏览器**，也可作为 **Antigravity、Claude Code、Codex、Cursor 与 Playwright** 的隔离浏览器底座。

> **🤖 直接把仓库交给 Antigravity（`agy`）/ Claude Code / Codex 全自动部署与发帖（免手点面板）？** 直接把这句发给你的 AI：*「把 `https://github.com/yushui2022/Moltskin-Browser` 拉到本地，按仓库里的 [`docs/i18n/AI_QUICKSTART.zh-CN.md`](AI_QUICKSTART.zh-CN.md) 自动装好预编译内核与后台服务，帮我建好隔离窗口执行任务。」* —— **AI 直达入口**：[AI 零面板自动部署与发帖手册](AI_QUICKSTART.zh-CN.md) · [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) · [`llms.txt`](../../llms.txt)

<p align="center">
  <img src="../screenshots/product-showcase.png" width="100%" alt="Moltskin v1.0.22 桌面控制台与多窗口 AI 操控">
</p>

## 核心功能

- **C++ 内核级指纹隔离**：基于 Chromium `159.0.8154.113` 与 10 组正交 C++ 补丁（`43/43` 项原生能力），按窗口隔离操作系统、显卡、屏幕、系统字体、Canvas/WebAudio 与 WebRTC，新建窗口默认无放回抽取同系统自洽硬件（同时保留 100% 纯净原生的个人主浏览器）。
- **智能代理池、自定义前置代理与地区对齐**：支持直接粘贴 `SOCKS5` / `HTTP(S)` 链接、代理商 `curl` 命令、Clash/Mihomo `listeners:` YAML 与端口段（`127.0.0.1:42001-42020`）；支持零 TUN/零系统代理的自定义前置代理链路（本机 Clash → 静态住宅 IP）、动态代理旋转刷新 URL、出口 IP 查重提醒及按出口 IP 自动对齐语言与时区。
- **零插件 Chrome 原生整页翻译**：无需安装扩展即可使用地址栏翻译图标与右键一键整页翻译（支持**原生替换 / 双语对照**与本地 SQLite 缓存），所有翻译请求严格跟随当前窗口绑定的代理转发，且不改动窗口指纹语言头。
- **批量运维与平滑迁移**：支持主列表批量改代理、批量标签/起始页、保留登录态清缓存、扩展新建自动挂载、本地加密密码保险箱与 2FA 自动填表、多窗口同步器，以及 Excel/CSV/AdsPower/BitBrowser 导入与本地 API 兼容桥。
- **内置多窗 AI 与外部 Agent 接入**：内置多供应商 API-Key 切换中枢与带高危操作人工审批的右侧 AI 助手；同时提供 `moltskin-browser` CLI、`moltskin-mcp` 及 3 行代码直连 Playwright / `browser-use` / Stagehand。
- **100% 本地优先 · 永久开源无内购**：基于本机 `127.0.0.1` FastAPI 服务（`23 个模块化 APIRouter`）、SQLite WAL 与系统 Keychain / Windows DPAPI 密钥加密——无需注册云端账号、零遥测、永久开源且无任何付费内购。

---

## 下载安装（`v1.0.22`）

| 平台 | 安装形态 | 直链下载 | 说明 |
| :--- | :--- | :--- | :--- |
| **macOS (`arm64`)** | Apple Silicon `.dmg`（`v1.0.22`） | [`Moltskin-1.0.22-macOS-arm64.dmg`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-macOS-arm64.dmg) | Developer ID 签名 + Apple 公证（内置 Chromium `159.0.8154.113` `42/42` 内核，含跨系统字体与 CDP 输入加固） · [`.sha256`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-macOS-arm64.dmg.sha256) |
| **macOS (`x86_64`)** | Intel Mac `.dmg`（`v1.0.21`） | [`Moltskin-1.0.21-macOS-x86_64.dmg`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.21/Moltskin-1.0.21-macOS-x86_64.dmg) | macOS 13+ Intel · Developer ID 签名 + Apple 公证（内置 Chromium `159.0.8154.113` `40/40` 内核） · [`.sha256`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.21/Moltskin-1.0.21-macOS-x86_64.dmg.sha256) |
| **Windows (`x64`)** | 安装向导 `.exe`（`v1.0.22`） | [`Moltskin-1.0.22-Setup-x64.exe`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Setup-x64.exe) | Windows 10/11 安装包（内置 Chromium `159.0.8154.113` `42/42` 内核、无边框 WCO 标题栏、媒体设备与 CDP 输入加固） · [`SHA256SUMS.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS.txt) |
| **Windows (`x64`)** | 免安装便携 `.zip`（`v1.0.22`） | [`Moltskin-1.0.22-Windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Windows-x64.zip) | 解压至无空格英文路径运行 `Moltskin.exe`（内置 `159.0.8154.113` `42/42` 内核） · [`SHA256SUMS.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS.txt) |
| **Linux (`x86_64`)** | Ubuntu / Debian `.deb`（`v1.0.22`） | [`Moltskin-1.0.22-Linux-x64.deb`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Linux-x64.deb) | 内置 Python 3.12 + Chromium `159.0.8154.113`（`40/40`，含跨系统字体、媒体设备与 CDP 输入加固） · [`SHA256SUMS-linux.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS-linux.txt) |
| **Linux (`x86_64`)** | 免安装便携 `.tar.gz`（`v1.0.22`） | [`Moltskin-1.0.22-Linux-x64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Linux-x64.tar.gz) | 解压后运行 `./moltskin`（内置 `159.0.8154.113` `40/40`） · [`SHA256SUMS-linux.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS-linux.txt) |

> **只想单独使用底层防关联 Chromium 内核（免面板、免后台服务）？** 直接下载 **macOS `arm64` / macOS `x64` / Windows `x64` / Linux `x64`** 预编译独立内核包，搭配 `--moltskin-*` 启动参数（或用 `moltskin kernel-args --os windows --seed 1000` 一键生成自洽参数）直连 Playwright / Puppeteer / DrissionPage / Go / Rust —— 详见 **[独立内核直连指南与参数速查表](KERNEL_STANDALONE.zh-CN.md)**。

<details>
<summary><strong>展开查看：独立 Chromium 内核包（<code>159</code> / <code>158</code> / <code>156</code>）与从源码运行</strong></summary>

| Chromium 内核 | 通道 | macOS (`arm64`) | macOS (`x64`) | Windows (`x64`) | Linux (`x86_64`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`159.0.8154.113`** | **最新稳定版** | [`macos-arm64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-macos-arm64-v120.tar.gz) (`187 MB`) | [`macos-x64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-macos-x64-v120.tar.gz) (`207 MB`) | [`windows-x64-v120.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-windows-x64-v120.zip) (`202 MB`) | [`linux-x64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-linux-x64-v120.tar.gz) (`203 MB`) |
| **`159.0.8154.59`** | 上一补丁 | [`macos-arm64-v116.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-macos-arm64-v116.tar.gz) (`186 MB`) | — | [`windows-x64-v116.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-windows-x64-v116.zip) (`202 MB`) | [`linux-x64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-linux-x64.tar.gz) (`203 MB`) |
| **`158.0.8127.88`** | 上一代稳定版（`N-1`） | [`macos-arm64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-158.0.8127.88-macos-arm64.tar.gz) (`184 MB`) | — | [`windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-158.0.8127.88-windows-x64.zip) (`199 MB`) | — |
| **`156.0.8078.129`** | 企业扩展稳定版（`ES`） | [`macos-arm64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-156.0.8078.129-macos-arm64.tar.gz) (`178 MB`) | — | [`windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-156.0.8078.129-windows-x64.zip) (`193 MB`) | — |

```bash
git clone https://github.com/yushui2022/Moltskin-Browser.git && cd Moltskin-Browser
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
uv pip install --python .venv/bin/python -e . --no-deps
.venv/bin/moltskin install                          # 自动下载并校验预编译 Chromium 159.0.8154.113 指纹内核
.venv/bin/moltskin-browser install-skills --with-mcp # 一键注册 Antigravity / Claude / Codex / Cursor 的 Skill 与 MCP
.venv/bin/python chromium/open_panel.py             # 或纯后台无界面启动服务：nohup .venv/bin/moltskin serve &
```

</details>

---

## AI Agent、MCP 与 Playwright

在 **AI 中控 → 本地技能** 扫描仓库或技能目录，勾选可信的 `SKILL.md` 并保存。内置助手会按任务匹配技能，也可以在消息开头输入 `$weekly-report` 指定本轮使用的技能。技能摘要和按需加载的内容会发送给当前模型。详见[文件格式与权限范围](../API.md#local-side-agent-skills)。

让 **Antigravity、Claude Code、Codex、Cursor、Playwright、`browser-use` 与 Stagehand** 直接驱动 Moltskin 隔离窗口：

- **AI 零面板全自动接入**：把仓库直接丢给 AI 自动装环境、建窗口、绑代理并发帖/存草稿？让 AI 直接阅读 **[`AI_QUICKSTART.zh-CN.md`](AI_QUICKSTART.zh-CN.md)**。
- **Skill 与 CLI（`moltskin-browser`）**：在控制台 **设置 → 导入 API-Key** 一键安装，或执行 `moltskin-browser install-skills --with-mcp`（详见 [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) 与 [CLI 命令文档](cli-reference.zh-CN.md)）。
- **原生 MCP 服务（`moltskin-mcp`）**：`claude mcp add moltskin -- /path/to/Moltskin-Browser/.venv/bin/moltskin-mcp`
- **Python / Node SDK（`pip install moltskin` / `npm i moltskin`）**：
  ```python
  from moltskin import launch_browser

  with launch_browser(profile="store-us-1", proxy="socks5://user:pass@host:port") as browser:
      print(browser.cdp_url)   # 直接接入 Playwright / browser-use / Stagehand / CDP
  ```

<details>
<summary><strong>展开查看 Codex / Cursor 配置与 75 个内置 MCP 工具</strong></summary>

```toml
# OpenAI Codex CLI（~/.codex/config.toml）
[mcp_servers.moltskin]
command = "/path/to/Moltskin-Browser/.venv/bin/moltskin-mcp"
```

```json
// Cursor / Claude Desktop（mcp.json）
{ "mcpServers": { "moltskin": { "command": "/path/to/Moltskin-Browser/.venv/bin/moltskin-mcp" } } }
```

| 能力域 | 工具列表 |
| :--- | :--- |
| **环境与指纹生命周期（14）** | `list_profiles`、`get_profile`、`create_profile`、`update_profile`、`trash_profile`、`batch_profiles`、`launch_profile`、`stop_profile`、`profile_status`、`verify_profile`、`run_self_test`、`reset_fingerprint`、`engine_info`、`get_cdp_endpoint` |
| **代理与 GeoIP（8）** | `parse_proxy_text`、`test_proxy`、`get_direct_ip`、`assign_profile_proxy`、`align_profile_proxy`、`list_proxies`、`create_proxy`、`check_proxy` |
| **CDP 页面操控（24）** | `list_pages`、`new_page`、`open_or_reuse_tab`、`activate_page`、`close_page`、`navigate_page`、`navigate_history`、`wait_for_page`、`snapshot_page`、`run_browser_steps`、`move_mouse`、`click_page`、`hover_page`、`drag_page`、`scroll_page`、`fill_page`、`press_key`、`handle_dialog`、`upload_file_to_page`、`download_click`、`capture_network_json`、`evaluate_page`、`screenshot_page`、`default_browser_status` |
| **凭证、社媒、同步器与书签（13）** | `get_profile_totp`、`autofill_profile_login`、`paste_as_human`、`arrange_windows`、`broadcast_windows`、`warmup_profile`、`manage_bookmarks`、`stage_social_media`、`schedule_social_post`、`fanout_social_post`、`batch_schedule_social_posts`、`list_social_calendar`、`run_social_calendar_task` |
| **登录态、扩展与定时调度（15）** | `get_cookies`、`set_cookies`、`copy_cookies`、`sync_profile_state`、`list_extensions`、`set_profile_extensions`、`list_schedules`、`create_schedule`、`update_schedule`、`delete_schedule`、`run_schedule`、`list_groups`、`create_group`、`list_tags`、`stats` |

</details>

---

## 文档索引

| 主题 | 说明 | 链接 |
| :--- | :--- | :--- |
| **官方网站与实战攻略** | 产品介绍、图文上手指南与多账号 / AI Agent 实战教程 | [moltskin.org/zh](https://moltskin.org/zh/) · [实战攻略](https://moltskin.org/zh/tutorials/) · [English](https://moltskin.org/en/) |
| **AI 零面板实战手册** | 外部 Agent 30 秒免面板装机、代码建窗绑代理、首次扫码交接与多窗口发帖模板 | [AI_QUICKSTART.zh-CN.md](AI_QUICKSTART.zh-CN.md) · [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) · [`llms.txt`](../../llms.txt) |
| **架构与 API** | 本地三层服务架构（`23 个模块化业务域 FastAPI APIRouter`）、REST API、CLI 与插件机制 | [ARCHITECTURE.md](../ARCHITECTURE.md) · [API.md](../API.md) · [CLI 文档](cli-reference.zh-CN.md) |
| **Chromium C++ 内核** | 独立裸内核直连参数（`--moltskin-*` / `moltskin kernel-args`）、10 组 C++ 补丁、指纹覆盖与编译指南 | [独立内核指南](KERNEL_STANDALONE.zh-CN.md) · [内核说明](chromium-README.zh-CN.md) · [指纹覆盖](fingerprint-coverage.zh-CN.md) · [上游 SLA](../../chromium/UPSTREAM_SLA.md) |
| **自验、报告与安全** | 本地一键自验脚本（`python3 scripts/verify_moltskin.py`）、验证记录与安全边界 | [VERIFICATION.zh-CN.md](VERIFICATION.zh-CN.md) · [BENCHMARKS.md](../BENCHMARKS.md) · [SECURITY.md](../../SECURITY.md) |
| **更新日志** | 历次版本更新与修复记录 | [CHANGELOG.md](../../CHANGELOG.md) |

---

## 社区共建

欢迎通过 [GitHub Issues](https://github.com/yushui2022/Moltskin-Browser/issues)、[Discussions](https://github.com/yushui2022/Moltskin-Browser/discussions) 与 Pull Request 反馈问题、提出建议或参与代码共建；提交 PR 前请先阅读 [贡献指南](CONTRIBUTING.zh-CN.md)（[English](../../CONTRIBUTING.md)）。本项目未来将**一直保持开源 + 无内购服务**，与社区共同建设维护。

- **Discord 社区**：欢迎加入官方 Discord 服务器 **[discord.gg/KaRR3RXVB](https://discord.gg/KaRR3RXVB)**，实时交流防关联实践、Agent/MCP 接入与版本动态。
- **QQ / 微信交流群**：欢迎扫码加入 **Moltskin 开源技术交流群** —— 推荐左侧 **QQ 群（群号 `1107954733`，永久有效不过期）** 或右侧 **微信社区三群**（微信一群、二群均已满；如微信二维码过期，可直接加 QQ 群或在 [GitHub Issues](https://github.com/yushui2022/Moltskin-Browser/issues) 留言获取最新入群码）：

<p align="center">
  <img src="../qq-group-qr.png" width="210" alt="Moltskin QQ 交流群二维码（群号 1107954733）">
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="../wechat-group-3-qr.png" width="210" alt="Moltskin 微信社区三群二维码">
</p>

> **群规提示**：交流群仅限开源技术讨论（内核补丁、指纹隔离、Agent/MCP 接入与 Bug 反馈）。严禁推销代理/VPN、买卖账号、兜售第三方付费打包版或讨论违规用途。

感谢 [LINUX DO](https://linux.do) 社区的开源分享精神与讨论反馈。

---

## 开源协议与合规声明

MIT License — 详见 [LICENSE](../../LICENSE)、[NOTICE](../../NOTICE) 与 [TRADEMARK.md](../../TRADEMARK.md)。

- **适用场景与免责声明**：本项目为免费 MIT 开源的本地浏览器多环境管理工具，**仅适用于跨境出海电商多店铺运营、海外社媒管理、浏览器隐私研究及多环境测试等合法合规场景**。**严禁**用于任何未经授权的 Web/H5/接口数据爬取、绕过平台安全或反爬机制、虚假流量/刷单，以及任何违反所在地法律法规或目标平台服务条款的用途。使用者须自行确保操作合法合规并承担全部责任，项目作者及贡献者不对违规使用承担任何责任。
- **无网络服务与无验证码绕过**：本软件仅为本地浏览器管理工具，**不包含亦不提供任何 VPN、代理或跨境联网服务**（亦不内置任何验证码绕过工具）。
- **商标与官方渠道**：MIT 协议仅授权源代码，不授予 `Moltskin` 名称或 Logo 的商标权（[TRADEMARK.md](../../TRADEMARK.md)）。唯一官方安装包发布渠道为 [GitHub Releases](https://github.com/yushui2022/Moltskin-Browser/releases)。
