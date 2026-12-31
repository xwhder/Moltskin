# Verification, Benchmarks & Platform Scope

**English** · [简体中文](i18n/VERIFICATION.zh-CN.md) · [Back to README](../README.md)

This document consolidates Moltskin's self-verification commands, commercial risk-control boundary, platform maturity matrix, CI/native acceptance commands, and full benchmark index.

---

## 1. Independent One-Command Self-Verification (Zero Extra Dependencies)

Verify your own installed `Moltskin.app` / `Moltskin.exe` in ~60 seconds using only Python 3.10+ stdlib (no Playwright or `pip install` required):

```bash
# Auto-detect installed Moltskin Chromium, probe 42/42 C++ capabilities, run dual-profile
# isolation + live Bot.SannySoft / CreepJS / BrowserScan + local API boundary checks,
# and emit verify-report.md + verify-report.json + raw screenshots:
python3 scripts/verify_moltskin.py

# Fast ~10s offline-only verification (binary probe + dual-profile isolation + API boundary):
python3 scripts/verify_moltskin.py --offline

# Test live detectors through your own residential/ISP proxy:
python3 scripts/verify_moltskin.py --proxy socks5://user:pass@host:port
```

---

## 2. Benchmark & Evaluation Report Index

| Area | Summary | Reproducible Command / Script | Full Report |
| :--- | :--- | :--- | :--- |
| **Full Benchmark Suite** | Speedometer 3.1 (`32.90`), MotionMark 1.3.1 (`6,081.51`), JetStream 3.0 (`438.83`), 20-surface fingerprint isolation (`20/20`), 6-signal behavioral biometrics (`6/6`), CDP latency & security self-check (`12/12`) | `uv run python chromium/benchmark_fingerprint.py` | [docs/BENCHMARKS.md](BENCHMARKS.md) |
| **External Agent Control vs. `ego-lite`** | 25-round form pipeline (`119 ms` headless / `152 ms` headed; `284 ms` / `328 ms` with `140 ms` async wait vs `~455 ms`), 4-window parallel snapshot (`12 ms`), and 10-task adversarial cross-origin & open-web CLI suite (`2–6×` smaller snapshots, intact `26,000 px` PNG, `25 ms` OOPIF click) | `python -m scripts.agent_form_bench --profile bench-eval --rounds 25` · [`scripts/agent_bench_fixture.py`](../scripts/agent_bench_fixture.py) | [docs/AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md](AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md) |
| **Public Detector Observations** | BrowserScan (`100%` Authenticity, `Bot Detection: No`), CreepJS (`0% Headless / 0% Stealth`, Worker parity), Rebrowser (`0` red / `0` yellow), Sannysoft (`31/0`), BotD (`false`), AreYouABot (`22/22` false), BrowserLeaks WebRTC (`No Leak`) | `python3 scripts/verify_moltskin.py` | [docs/fingerprint-verification-report.md](fingerprint-verification-report.md) |
| **Chromium `159` C++ Patch Coverage** | 10 orthogonal C++ patches (`0001`–`0010`) + V8 Inspector console-preview suppression, `43/43` declared native capability probes (`42/42` on macOS & Windows), and upstream rebase pipeline | `uv run python chromium/verify_upstream.py` | [chromium/README.md](../chromium/README.md) · [chromium/fingerprint-coverage.md](../chromium/fingerprint-coverage.md) · [chromium/UPSTREAM_SLA.md](../chromium/UPSTREAM_SLA.md) |
| **Architecture & Security Boundaries** | 3-layer separation (Core / Agent / Plugins), 23 modular FastAPI domain APIRouters, Open-Core extension loader, fail-closed OS Keychain/DPAPI secrets, and least-privilege MCP/CLI scoped token isolation | `uv run pytest -q tests/test_docs_consistency.py tests/test_ai_mcp_cli_security_hardening.py` | [docs/ARCHITECTURE.md](ARCHITECTURE.md) · [SECURITY.md](../SECURITY.md) |

---

## 3. Commercial Risk Control: 4-Layer Boundary

Commercial WAFs and platform risk engines (Cloudflare, Akamai, DataDome, social & e-commerce anti-fraud models) evaluate four distinct layers together. Instead of marketing unverifiable *"100% bypass"* claims, Moltskin makes every software-controllable layer **open, auditable, and reproducible** on your own hardware:

| Risk Evaluation Layer | Owner | What Moltskin Ships & Quantitatively Verifies |
| :--- | :---: | :--- |
| **1. Protocol & Kernel Coherence**<br/>TLS/JA3/H2/H3, cross-API & Worker fingerprint, CDP leak suppression | **Browser Kernel** | Genuine Chromium `159` BoringSSL stack + 10 C++ patches (`0001`–`0010`) + V8 console-preview suppression, `42/42` native capability probes on macOS `arm64` & Windows `x64` (`v1.0.22`) and `40/40` on Linux `x86_64` (`v1.0.22`), `20/20` multi-surface & Window ↔ Worker parity (`benchmark_fingerprint.py`), and `rebrowser-bot-detector` zero-`Runtime.enable`-leak stealth. |
| **2. Input & Behavioral Telemetry**<br/>`isTrusted` events, pointer dynamics, typing rhythm, scroll cadence | **Control Engine** | Adaptive `--mode auto` automatically engages biomechanical `human` telemetry on social & high-risk login/checkout/e-commerce domains (`6/6` behavioral audit in `benchmark_behavioral.py`: Fitts's law + cubic Bézier arcs, 2D Gaussian hitbox dispersion, bigram cadence, inertial scrolling). |
| **3. Session Isolation & Risk Escalation**<br/>Profile boundaries, cooldowns, safe failure handling | **Control Plane** | Isolated `user_data_dir`, Cookie, and proxy stacks per window with exit-IP timezone/language alignment; fail-fast pause on login walls, rate limits, or CAPTCHAs with diagnostic tab snapshots and 1-click foreground human handoff (zero built-in CAPTCHA solving or bypasses). |
| **4. IP Reputation & Account Trust**<br/>Residential IP purity, ASN score, account age, real-time platform rules | **User Environment** | Outside any browser engine's scope (open-source or commercial). Clean residential/ISP proxies, healthy account warm-up, and compliant operational cadence determine real-world stability alongside Layers 1–3. |

---

## 4. Platform Releases & Modular Architecture Scope

### Platform Release Matrix

| Platform | Current Release | Kernel & Distribution | Verification Scope |
| :--- | :--- | :--- | :--- |
| **macOS (`arm64` & `x86_64`)** | **`v1.0.22`** (`arm64`) / **`v1.0.21`** (`x86_64`) | Primary 10-patch Chromium `159.0.8154.113` (`42/42` on `arm64` `v1.0.22` with cross-OS SIL OFL fonts, native/chassis-aware `mediaDevices`, macOS quit-on-last-window-close & CDP input stealth; `40/40` on `x86_64` `v1.0.21`) · Apple Developer ID signed & notarized `.dmg` | Native compile + `42/42` C++ capability probe + `147/147` strict native acceptance on exact packaged `v1.0.22` binary (`dirty=False` @ `e282028`) + `20/20` fingerprint benchmark + `6/6` behavioral benchmark + live packaged-app site audit (BrowserScan `100%` on both macOS native & Windows 11 cross-OS, Pixelscan `No masking detected` + `No automated behavior detected`, Rebrowser 0 red, Sannysoft all green, BrowserLeaks Fonts & MediaDevices verified) on [v1.0.22](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22) |
| **Windows (`x64`)** | **`v1.0.22`** | Primary 10-patch Chromium `159.0.8154.113` (`42/42` with frameless WCO titlebar, native/chassis-aware `mediaDevices`, cross-OS font support, CDP input stealth & V8 stealth; `158`/`156` available on demand) · Inno Setup `.exe` & Portable `.zip` with fail-closed `SHA256SUMS.txt` verification (Azure Trusted Signing ready in [docs/windows-code-signing.md](windows-code-signing.md)) | Native Windows 11 x64 compile + `42/42` C++ capability probe + `20/20` fingerprint benchmark + `6/6` behavioral benchmark (`214/214` `isTrusted=True`) + `45/45` Windows native kernel tests (`#363`, `#233/#178`, `Runtime.enable`, WebDriver, Screen, Hardware, WebRTC) + `44/44` Windows unit tests + packaged `Browser\chrome.exe` & FastAPI smoke verification published to [`v1.0.22`](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22) |
| **Linux (`x86_64`)** | **`v1.0.22`** | Primary 10-patch Chromium `159.0.8154.113` (`40/40` with cross-OS SIL OFL fonts, native/chassis-aware `mediaDevices`, CDP input stealth & V8 stealth) · Ubuntu/Debian `.deb`, Portable `.tar.gz` & standalone kernel tarball (plus source build via `chromium/build_linux.py`) | Native Ubuntu 24.04 x86_64 compile + `40/40` C++ capability probe + `20/20` fingerprint benchmark + `6/6` behavioral benchmark (`188/188` `isTrusted=True`) + `49/49` Linux native kernel tests (`#363`, `#233/#178`, `Runtime.enable`, WebDriver, Screen, Hardware, WebRTC) + `.deb` AppArmor & packaged FastAPI smoke verification published to [`v1.0.22`](https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22) |

### Core Runtime vs. Modular Plugin Ecosystem

| Layer | Included Modules | Architecture & Extensibility |
| :--- | :--- | :--- |
| **Core Runtime** | 10-patch Chromium `159` primary line (`158`/`156` on demand), isolated profiles/proxies/cookies/vault, fail-closed updater & portable backups, Scoped API Tokens + Per-Profile ACL, and the **15 Core MCP/CLI browser primitives** (`list/create/launch/stop_profile`, `assign_profile_proxy`, `navigate/snapshot/click/fill/hover/scroll/press_key/upload/screenshot/wait_for_page`). | Regression-tested first-class foundation with priority upstream tracking and security fixes. |
| **Modular Plugins & Site Adapters** | Toggleable built-in workbench plugins (`ai_accounts`, `ai_web`, `social`, `ecommerce`), Open-Core external plugins (`extensions_loader.py`), and 11-platform / 185-action structured site adapters (`moltskin-browser site`). | On-demand modular architecture: toggle at runtime without restarts, hot-patch adapters via `~/.moltskin/adapters/*.py`, and fall back automatically to generic `snapshot_page` + `click`/`fill`/`upload` primitives on DOM changes. |

### Production Maintenance & Automated Upstream Sync

- **Real-World Backing**: Initiated and maintained by the **Tech Lead at Socialydia**, battle-tested in production multi-account operations.
- **Automated Upstream Rebase**: Uses 10 orthogonal C++ patches (at most one patch per upstream Chromium file), [`chromium/rebase_upstream.py`](../chromium/rebase_upstream.py) + [`chromium/schedule_rebase.sh`](../chromium/schedule_rebase.sh) for fast incremental Ninja rebuilds, and the live kernel catalog ([`chromium/kernels_catalog.json`](../chromium/kernels_catalog.json)).

---

## 5. Developer CI & Native Acceptance Suite

```bash
# Offline lint, byte-compile & unit tests (matches GitHub Actions CI):
uv tool run ruff check --select E9,F chromium moltskin tests
uv run python -m compileall -q chromium moltskin tests
MOLTSKIN_CHROMIUM_BINARY=/nonexistent uv run pytest -q

# Native Chromium acceptance suite + build-manifest.json & JUnit evidence bundle:
uv run python chromium/run_native_acceptance.py \
  --binary "/path/to/Moltskin Browser.app/Contents/MacOS/Chromium" \
  --evidence-dir data/native-evidence \
  --min-capabilities 35 --min-tests 100
```
