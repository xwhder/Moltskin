# 独立验证、基准测评与平台维护范围

[English](../VERIFICATION.md) · **简体中文** · [返回中文 README](README.zh-CN.md)

本文汇总 Moltskin 的一键自验脚本、商业风控四层能力边界、全量基准测评索引、跨平台成熟度矩阵以及开发者 CI / 原生验收命令。

---

## 1. 一键独立公开验证脚本（零额外依赖）

无需轻信仓库截图，安装 `Moltskin.app` / `Moltskin.exe` 后，仅用 Python 3.10+ 标准库即可在 1 分钟内独立验证本机二进制、`42/42` 项 C++ 补丁、双窗口指纹/存储隔离、第三方检测站实时结果与本地 API 安全边界，并导出 `verify-report.md`、`verify-report.json` 与现场截图：

```bash
# 全量独立验证（自动发现本机已安装的 Moltskin Chromium，含 SannySoft / CreepJS / BrowserScan）：
python3 scripts/verify_moltskin.py

# 纯离线 10 秒快验（二进制与 C++ 能力探针 + 双窗口隔离 + 本地 API 安全边界）：
python3 scripts/verify_moltskin.py --offline

# 通过你自己的住宅/家宽代理实测外网检测站：
python3 scripts/verify_moltskin.py --proxy socks5://user:pass@host:port
```

---

## 2. 基准测评与实测报告索引

| 测评模块 | 核心实测结果 | 本地复现脚本 / 命令 | 完整报告 |
| :--- | :--- | :--- | :--- |
| **综合基准跑分套件** | Speedometer 3.1（`32.90`）、MotionMark 1.3.1（`6,081.51`）、JetStream 3.0（`438.83`）、20 项指纹表面与主线程/Worker 一致性（`20/20`）、6 项拟人行为遥测（`6/6`）、CDP 延迟与安全自检（`12/12`） | `uv run python chromium/benchmark_fingerprint.py` | [docs/BENCHMARKS.md](../BENCHMARKS.md) |
| **外部 Agent 操控对比（vs `ego-lite`）** | 25 轮表单链路（无头 `119 ms` / 可视 `152 ms`，含 `140 ms` 异步等待 `284 ms` / `328 ms` vs `~455 ms`）、4 窗口并发快照 `12 ms`，以及 10 题对抗式跨域与公网盲测（快照体积省 `2–6×`、`26,000 px` 整页完整拼接、跨域 OOPIF 点击 `25 ms`） | `python -m scripts.agent_form_bench --profile bench-eval --rounds 25` · [`scripts/agent_bench_fixture.py`](../../scripts/agent_bench_fixture.py) | [docs/AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md](../AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md) |
| **公开指纹检测站观测** | BrowserScan（真实度 `100%`、`Bot Detection: No`）、CreepJS（`0% Headless / 0% Stealth`、Worker 一致）、Rebrowser（0 红 0 黄）、Sannysoft（`31/0`）、BotD（`false`）、AreYouABot（`22/22` 全假）、BrowserLeaks WebRTC（`No Leak`） | `python3 scripts/verify_moltskin.py` | [docs/fingerprint-verification-report.md](../fingerprint-verification-report.md) |
| **Chromium `159` 内核补丁覆盖** | 10 组正交 C++ 子系统补丁（`0001`–`0010`）+ V8 控制台预览抑制、`43/43` 项声明原生探针（macOS 与 Windows 均达 `42/42`）与上游自动化跟进 SLA | `uv run python chromium/verify_upstream.py` | [chromium/README.md](chromium-README.zh-CN.md) · [fingerprint-coverage.zh-CN.md](fingerprint-coverage.zh-CN.md) · [UPSTREAM_SLA.md](../../chromium/UPSTREAM_SLA.md) |
| **架构与安全边界** | 三层架构解耦（内核 / Agent / 插件）、23 个模块化业务域 FastAPI APIRouter、Open-Core 插件加载、Fail-Closed Keychain/DPAPI 与外部 MCP/CLI 最小权限受限令牌隔离 | `uv run pytest -q tests/test_docs_consistency.py tests/test_ai_mcp_cli_security_hardening.py` | [docs/ARCHITECTURE.md](../ARCHITECTURE.md) · [SECURITY.md](../../SECURITY.md) |

---

## 3. 商业风控四层能力边界

商业 WAF 与平台风控（Cloudflare、Akamai、DataDome 及社媒/电商风控引擎）并不会只看浏览器指纹，而是综合评估以下四层信号。Moltskin 将软件层可控的前三层全部开源、量化、可独立复现，同时清晰划出第四层的外部环境边界：

| 商业风控评估层 | 归属层 | Moltskin 已实现并可量化复现的能力 |
| :--- | :---: | :--- |
| **1. 协议栈与内核一致性**<br/>TLS/JA3/H2/H3、跨 API 与 Worker 指纹、CDP 隐身 | **浏览器内核** | 真 Chromium `159` BoringSSL 协议栈 + 10 组 C++ 补丁（`0001`–`0010`）+ V8 控制台预览抑制，macOS `arm64` 与 Windows `x64` 均达 `42/42` 原生探针（`v1.0.22`）、Linux `x86_64` 达 `40/40`（`v1.0.22`）、`20/20` 多表面与主线程/Worker 一致性测试（`benchmark_fingerprint.py`），以及 `rebrowser-bot-detector` 零 `Runtime.enable` 泄漏隐身。 |
| **2. 输入与行为遥测**<br/>`isTrusted` 事件、鼠标动力学、击键节律、惯性滚动 | **操控引擎** | 默认 `--mode auto` 在社媒与高风控登录/支付/电商页自动切换生物特征 `human` 操控（`benchmark_behavioral.py` `6/6` 通过：费茨定律 + 三次贝塞尔曲线、二维高斯热区偏移、双字母组击键节律与惯性滚轮）。 |
| **3. 环境隔离与风控接管**<br/>独立沙箱、熔断保护、人工接管闭环 | **控制台编排** | 窗口级独立 `user_data_dir`、Cookie 与代理隔离，代理出口时区/语言自动对齐；触发登录墙、限流或人机验证时立即停机熔断，留存任务页现场截图并一键唤起前台交由人工处理（不内置任何验证码破解或绕过机制）。 |
| **4. IP 声誉与账号权重**<br/>住宅 IP 纯净度、ASN 评分、养号周期、平台实时策略 | **外部部署资产** | 任何开源或商业浏览器内核均无法替脏 IP 或未养号的新账号兜底；真实业务的长期稳定性取决于洁净代理、合规操作节奏与前三层能力的共同配合。 |

---

## 4. 多平台发行矩阵与模块化插件生态

### 平台发行与验收矩阵

| 平台 | 当前发行版 | 内核与分发形态 | 验证覆盖范围 |
| :--- | :--- | :--- | :--- |
| **macOS (`arm64` & `x86_64`)** | **`v1.0.22`**（`arm64`）/ **`v1.0.21`**（`x86_64`） | 主力 10 组补丁 Chromium `159.0.8154.113`（`arm64` `v1.0.22` 为 `42/42` 含跨系统 SIL OFL 字体替换、原生/机型感知 `mediaDevices`、关窗退出与 CDP 输入加固；`x86_64` `v1.0.21` 为 `40/40`）· Apple Developer ID 签名与公证 `.dmg` | 本机真机编译 + `42/42` C++ 能力探针 + `v1.0.22` 打包二进制 `147/147` 全量严格原生验收（`dirty=False` @ `e282028`）+ `20/20` 指纹基准 + `6/6` 行为基准 + 打包件真网多站实测（BrowserScan macOS 原生与 Windows 11 跨系统双 `100%`、Pixelscan 双端 `No masking detected` + `No automated behavior detected`、Rebrowser 零红灯、Sannysoft 全绿、BrowserLeaks 字体与 MediaDevices 实测通过）（[v1.0.22](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22)） |
| **Windows (`x64`)** | **`v1.0.22`** | 主力 10 组补丁 Chromium `159.0.8154.113`（`42/42` 含原生无边框 WCO 标题栏、原生/机型感知 `mediaDevices`、跨系统字体、CDP 输入加固与 V8 隐身；`158`/`156` 按需切换）· Inno Setup `.exe` 与便携 `.zip`，全量 `SHA256SUMS.txt` 闭环校验（Azure Trusted Signing 接入方案见 [docs/windows-code-signing.md](../windows-code-signing.md)） | Windows 11 x64 真机编译 + `42/42` C++ 能力探针 + `20/20` 指纹基准 + `6/6` 行为基准（`214/214` `isTrusted=True`）+ `45/45` Windows 原生内核回归（`#363`、`#233/#178`、`Runtime.enable`、WebDriver、屏幕、硬件、WebRTC）+ `44/44` Windows 单元测试 + 成品包 `Browser\chrome.exe` 与 FastAPI 端到端冒烟验证（[`v1.0.22`](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22)） |
| **Linux (`x86_64`)** | **`v1.0.22`** | 主力 10 组补丁 Chromium `159.0.8154.113`（`40/40` 含跨系统 SIL OFL 字体、原生/机型感知 `mediaDevices`、CDP 输入加固与 V8 隐身）· Ubuntu/Debian `.deb`、免安装 `.tar.gz` 与独立内核包（亦支持通过 `chromium/build_linux.py` 源码编译） | Ubuntu 24.04 x86_64 真机编译 + `40/40` C++ 能力探针 + `20/20` 指纹基准 + `6/6` 行为基准（`188/188` `isTrusted=True`）+ `49/49` Linux 原生内核回归（`#363`、`#233/#178`、`Runtime.enable`、WebDriver、屏幕、硬件、WebRTC）+ `.deb` AppArmor 与成品包 FastAPI 冒烟验收（[`v1.0.22`](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22)） |

### 核心底座 vs. 可选插件生态

| 层级 | 包含模块 | 架构与扩展机制 |
| :--- | :--- | :--- |
| **Core 核心底座** | 10 组 C++ 补丁 Chromium `159` 主线（`158`/`156` 按需切换）、环境/代理/Cookie/凭证物理隔离、Fail-Closed 更新器与便携口令备份、Scoped Token + 每环境 ACL，以及 **15 个核心 MCP/CLI 浏览器原语**（`list/create/launch/stop_profile`、`assign_profile_proxy`、`navigate/snapshot/click/fill/hover/scroll/press_key/upload/screenshot/wait_for_page`）。 | 持续回归测试与上游同步的主力核心底座。 |
| **可选插件与站点适配器** | 可按需启停的内置垂直工作台插件（AI 叠号台、AI 网页、社媒运营、跨境电商）、Open-Core 外部扩展加载机制（`extensions_loader.py`），以及 11 平台 185 条站点快捷命令（`moltskin-browser site`）。 | 模块化热插拔架构：控制台内随时开关或加载本地插件目录，站点命令支持 `~/.moltskin/adapters/*.py` 热扩展并在网站改版时自动回退通用 `snapshot_page` 原语。 |

### 生产维护与自动化上游跟进

- **真实生产背景**：由头部社媒运营公司 **Socialydia** 技术负责人发起并长期维护，服务真实多账号业务场景。
- **自动化上游同步**：基于 10 组正交 C++ 补丁（每个上游源文件最多只被 1 个补丁修改），配合 [`chromium/rebase_upstream.py`](../../chromium/rebase_upstream.py) 与 [`chromium/schedule_rebase.sh`](../../chromium/schedule_rebase.sh) 实现快速增量 Ninja 重编与多版本内核目录切换（[`chromium/kernels_catalog.json`](../../chromium/kernels_catalog.json)）。

---

## 5. 开发者 CI 与全量原生验收

```bash
# 离线 Lint、字节码编译与回归测试（与 GitHub Actions CI 一致）：
uv tool run ruff check --select E9,F chromium moltskin tests
uv run python -m compileall -q chromium moltskin tests
MOLTSKIN_CHROMIUM_BINARY=/nonexistent uv run pytest -q

# 针对指定 Chromium 二进制运行全套原生测试并生成 build-manifest.json 与 JUnit 证据包：
uv run python chromium/run_native_acceptance.py \
  --binary "/path/to/Moltskin Browser.app/Contents/MacOS/Chromium" \
  --evidence-dir data/native-evidence \
  --min-capabilities 35 --min-tests 100
```
