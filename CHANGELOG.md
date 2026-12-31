# Changelog

## Unreleased

- **SSH Host Key Pinning**: SSH proxies and SSH jump hosts now remember the server's host key after the first successful login. If the key changes, the connection is refused before the password is sent, and the proxy check shows both fingerprints so that a reinstalled server can be accepted.
- **AI Schedule Management (`Issue #348`)**:
  - Side Agent `create_recurring_schedule` now supports one-off dates (`run_at`), several daily times (`run_times`) and `weekdays`. Previously `once` was accepted without a date and never fired, `check_proxies` was always rejected, and `keep_open` / `close` fell back to the default.
  - Added Side Agent `list_schedules` / `manage_schedule` (update, pause, resume, delete) and MCP `update_schedule` / `delete_schedule`; MCP `create_schedule` accepts every trigger mode.
  - `/api/v1/schedules` rejects `once` tasks whose `run_at` is missing, malformed or already past, and changing `run_at` re-arms a finished one-off. `PATCH` now merges `task_config` instead of replacing it.
  - Updating or deleting a schedule now applies the same external-agent and token checks as creating one, based on the schedule's current targets.

## 1.0.21 — 2026-12-30

### Per-Proxy Pre-Proxy Chaining & UI Redesign, Google IP Geo/CN-Drift Cross-Check, Side Agent Reliability Overhaul, Multi-Platform Warmup, Proxy-Timezone Scheduling & macOS Intel Support (`PRs #205–#316`)

- **Per-Proxy Pre-Proxy Chaining, Proxy UI Redesign & Google IP Intelligence (`Issues #314`, `PRs #295, #306, #315, #316`)**:
  - **Per-Proxy Custom Pre-Proxy & Global Bypass (`#314`, `#315`)**: Added per-proxy relay overrides (`inherit`, `off`, `always`, `smart`) with encrypted custom relay URLs or proxy-pool node binding (`relay_proxy_id`), 16-step relay-chain cycle protection, `409` delete-in-use guard, non-mutating probe testing, and credential retention across mode switches.
  - **Refined Proxy Page & Pre-Proxy Modals (`#316`)**: Unified the top network/pre-proxy route header into a single hairline-split card, rebuilt both global and per-proxy relay modals with live 4-node route previews, hairline strategy lists, segmented source switchers, dark-mode parity, and full 19-language i18n coverage.
  - **Zero-Cost Google IP Geo & CN-Drift Channel (`#306`)**: Added free Google Search geolocation, CN-drift ("送中") detection, and CAPTCHA cross-check alongside IPinfo/Scamalytics.
  - **SOCKS5-over-TLS (`socks5-tls://`) & `#remark` Parsing (`#295`)**: Added `socks5-tls` proxy support and trailing `#remark` preservation across imports and runtime bridges.
- **Side Agent Stability Overhaul, OpenAI Responses, MCP Servers & Local Skills (`Issues #293`, `PRs #289–#292, #297–#305`)**:
  - **4-Stage Side Agent Hardening (`#300–#305`)**: Hardened streaming tool calls across reasoning models & Anthropic replay, added `turn_gen` concurrency and disconnect state-machine guards, stabilized browser snap-ref & multi-tab tools, and fixed SSE parsing/UI races.
  - **OpenAI `/v1/responses` Protocol (`#301`)**, **Operator-Configured MCP Servers (`#297`)**, **Configurable `max_tool_rounds` (5–100, default 40) (`#298`)**, and **Local `SKILL.md` Folder Loading (`#290`)** across providers with `$name` invocation and on-demand Markdown references.
  - **Expanded Coding Agent Ecosystem (`#291`, `#292`)**: Added native skill/CLI onboarding for DeepSeek Harness (`dsh`), OpenCode, Gemini CLI, Cline, Claude Desktop, Pi, Oh My Pi (`omp`), Amp, Copilot CLI, Roo, Kilo, Kiro, Factory Droid, Kimi, and Goose.
- **Multi-Platform Warmup & Proxy-Timezone Scheduling (`Issues #307–#309`, `PRs #310–#312`)**:
  - Allowed one profile to run multiple social warmup templates concurrently across platforms without overwriting existing templates (`#311`).
  - Added proxy/browser timezone-aware schedule triggers with per-profile tracking (`#312`) and plugin schedule action validation + toast z-index fixes (`#310`).
- **Platform Reach, Reliability, Security & Architecture (`Issues #225–#237`, `PRs #219, #238, #242, #246, #250, #266–#285, #296, #313`)**:
  - **macOS Intel (`x86_64`) Support (`#246`)**, **Windows Native Frameless WCO Panel Titlebar (`#219`)**, **Standalone Kernel CLI & Docs (`#242`)**, and **Opt-In LAN Access Toggle (`#296`)**.
  - Resolved profile launch lock false-positives (`#225`, `#237`, `#250`), hardened core/runtime/plugin/frontend security boundaries, and modularized 20+ large Python/JS monoliths into cohesive packages (`#266–#285`).

## 1.0.20 — 2026-12-27

### `v119` (`40/40`) Anti-Detect Kernel, Custom Pre-Proxy Chaining & Clash Bulk Import, Least-Privilege MCP/CLI Security, Idle CPU/RAM Governance & Systemic Security Guardrails (`Issues #118–#165`, `PRs #156, #164, #166, #167, #170–#174`)

- **Chromium `159.0.8154.113` `v119` (`40/40`) Stealth Kernel & Cross-Surface Anti-Detect Hardening (`Issues #118, #119, #122, #124, #125, #129, #131, #135–#152`)**:
  - **Zero-Noise Anti-Tamper Defaults (`#118, #120, #124`)**: Aligned default Canvas/Audio/ClientRects stealth noise policy (`high_sensitivity` zero-noise default with explicit opt-in `multi_account` noise tier) across UI, batch creation, AI/MCP, standalone launches, and compat bridges, eliminating ML tampering scores on FingerprintJS Pro / BrowserScan.
  - **C++ WebGL/WebGPU, Font, WebRTC, Screen & V8 Hardening (`0005`, `0006`, `0007`, `0008`, `v8/0001`)**: Expanded structured WebGL/WebGPU alignment, factory-baseline font filtering, WebRTC geolocation/network hardening, DPR & screen-metrics parity (`#119`), same-OS blank UA preservation (`#125`, `#154`), and V8 console-preview suppression.
- **Custom Pre-Proxy Chaining (Zero-TUN / Zero-System-Proxy) & Clash Multi-Port Bulk Import (`PR #173`)**:
  - Added encrypted custom pre-proxy setting (`proxy_relay_url`) wired across `ProxyBridge`, `launcher`, and `proxy_checker`, enabling `Browser → Pre-Proxy (e.g. Clash Verge 127.0.0.1:7897) → Static Residential IP → Target Site` without enabling TUN mode or OS system proxy (with loopback-target loop prevention).
  - Added a prominent **Pre-Proxy** status bar and configuration modal on the Proxies page (synced with Settings), one-click loopback port scanner (`GET /api/v1/network/preproxy/detect`), and live connectivity probe (`POST /api/v1/proxies/preproxy/probe`).
  - Upgraded Bulk Proxy Import to parse **Clash / Mihomo YAML `listeners:`** (block & flow syntax, preserving `proxy:` node labels) and **port-range syntax** (`127.0.0.1:42001-42020#prefix`) with an inline port-range generator.
- **Least-Privilege MCP/CLI Security, Secret Redaction & Structural CI Guardrails (`Issues #153–#165`, `PRs #164, #166, #170`)**:
  - Enforced revocable scoped `msk_` API tokens, per-profile ACL isolation, external AI hard-blocking on vault/backup/secret endpoints, page-snapshot secret redaction, sensitive-profile AI isolation locks, and explicit allowlists across `/settings` and `/proxies` (`refresh_url` redaction).
  - Blocked profile-ID parameter smuggling on global & batch mutations (`#153`), hardened download-dir writes, `email_profile_id`/duplicate/vault ACLs (`#157–#163`), and added 3 permanent CI structural guardrails (`tests/test_structural_guardrails.py` + `tests/test_panel_assets.py` DOM-JS contract).
- **Multi-Window CPU & Memory Optimization**:
  - Restored native Chromium occlusion throttling (`--disable-background-timer-throttling` / `--disable-renderer-backgrounding` removed by default, opt-in toggle preserved), paused idle embedded screencasts, and pre-filtered autofill polling to cut idle multi-window CPU and RAM usage.
- **Site CLI, AI Agent Onboarding & Official Website (`PRs #171, #172, #174`)**:
  - Added Zero-GUI AI Agent playbooks ([`docs/AI_QUICKSTART.md`](docs/AI_QUICKSTART.md), [`docs/i18n/AI_QUICKSTART.zh-CN.md`](docs/i18n/AI_QUICKSTART.zh-CN.md), [`llms.txt`](llms.txt), [`CLAUDE.md`](CLAUDE.md)) and hardened `moltskin-browser` CLI (`adaptive biometric typing`, autofill mutex, AdsPower bridge).
  - Removed Douyin Site CLI scraper adapters (`11 platforms · 185 actions`, preserving all 31 TikTok endpoints and normal browser/social publisher support).
  - Added official website ([moltskin.org](https://moltskin.org/zh/)) and tutorials links across README, desktop Help page, workbench footer, and package metadata, with full 19-language i18n coverage.

## 1.0.19 — 2026-12-25

### `v118` (`40/40`) Anti-Detect Kernel (FingerprintJS Zero-Tamper, Retina DPR, Factory TTS, Structured D3D11 HLSL), Native Chrome Translate (Proxy-Isolated), CC-Switch AI Provider Hub, Batch Ops Trio & AdsPower Local API Bridge (`Issues #64, #99, #105–#117`)

> **Community Thanks**: Sincere thanks to **[@jayck88](https://github.com/jayck88)** for comprehensive kernel, fingerprint, RBAC, proxy, and migration audits across **Issues #99 & #105–#117**, and to **[@IF-CZM](https://github.com/IF-CZM)** for requesting zero-extension native Chrome full-page translation (**Issue #64**).

- **Chromium `159.0.8154.113` `v118` (`40/40`) Stealth Kernel & FingerprintJS Zero-Tamper (`Issues #99, #105, #106, #109, #110`)**:
  - **Retina / HiDPI DPR Fix (`0008`, `#109`, `#110`)**: Fixed `LocalFrame::DevicePixelRatio()` double-multiplying host DSF under `use-zoom-for-dsf`, ensuring `@2` presets on Retina Macs emit exact `devicePixelRatio === 2.0` (`5120×2880`) instead of `4.0`.
  - **19 Google Chrome Cloud TTS Voices & Factory-Only Speech Pruning (`0009`, `#99`, `#110`)**: Added the 19 standard `localService=false` `Google ...` cloud voices shipped by official desktop Chrome (`browser_name: "Chrome 159.0.0"`, `anomaly_score: 0`), plus opt-in `--moltskin-speech-factory-only` (`40th` native capability) to hide non-factory installed host voices on same-OS macOS profiles.
  - **On-Demand Widevine CDM Default (`#110`)**: Switched `widevine_cdm_mode` default to `"off"` so unsigned VMP service-certificate fallbacks never trigger FingerprintJS Pro deterministic `anti_detect_browser` rules on general profiles (remains one-click toggleable for DRM video streaming).
  - **Structured Cross-OS D3D11 HLSL & Desktop `maxTouchPoints=0` (`0005`, `0008`, `#105`, `#106`)**: Upgraded `BuildDynamicD3D11Hlsl()` to emit input/uniform/sampler-dependent valid HLSL (`Texture2D`/`SamplerState`, `PS_INPUT`, `dx_ViewScale`/`dx_ViewAdjust`, GLSL→HLSL statement translation) instead of static `float4(0,0,0,1)` stubs, and normalized `navigator.maxTouchPoints = 0` across all simulated desktop targets (`windows`, `macos`, `linux`) even on touchscreen hosts.
- **Native Chrome Full-Page Translation with Per-Profile Proxy Isolation (`Issues #64, #113`)**:
  - Enabled zero-extension Chrome native full-page translation (address-bar icon, right-click menu, native bubble, **Replace** & **Bilingual** modes, SQLite translation cache, and Bing / Google / MyMemory / configured LLM engines) without altering `navigator.language` or `Accept-Language`.
  - **Clean Disable & Proxy-Isolated Fail-Closed Routing (`#113`)**: Disabling native translate actively writes `translate.enabled = false` into `Default/Preferences`, passes `--disable-features=Translate,TranslateUI`, and gates `/translate_a/l`, `/element.js`, and `/batch` with `403 TRANSLATE_DISABLED`. Signed per-profile tokens (`mtr_<profile_id>.<hmac>`) route all outbound translation requests through each window's bound proxy (`trust_env=False`, fail-closed `502` with zero direct host IP fallback).
- **CC-Switch AI Provider Hub & Side Agent Chat UX**:
  - Added multi-provider API configuration profiles (**Import API-Key** tab) with one-click switching, preset vendor templates, connection probing, relay retry, and custom floating composer popovers (`#agentComposerPop`).
  - Upgraded Side Agent chat bubbles with relative timestamps, copy & `↩` turn rewind/edit (`POST /api/v1/agent/rewind`), assistant regenerate & elapsed/model footer, persisted collapsible reasoning trace, code-block copy buttons, and clickable `#serial` window chips.
- **Batch Operations Trio, Extension Auto-Mount, Dynamic Proxy Refresh & AdsPower Bridge (`Issues #107, #108, #111, #112, #114–#117`)**:
  - **Batch Ops Trio (`#115`, `#117`)**: Added main-table batch proxy assignment (`one_to_one` with strict duplicate-line/`proxy_id` rejection `422 DUPLICATE_PROXY_IN_ONE_TO_ONE`, `shared`, `direct`), batch tags/group/startup URLs, and safe cache cleanup preserving Cookies/LocalStorage (requiring explicit `profile_ids` or `all_profiles: true`, `#117`).
  - **Extension Auto-Mount, Proxy Refresh Encryption & AdsPower Compat RBAC (`#116`)**: Added `auto_mount` for extensions across all new-profile flows (excluding Personal Browser), dynamic proxy rotation URLs Fernet-encrypted at rest in SQLite (with passphrase backup migration and `read-only` token redaction), exit-IP duplicate warnings, and AdsPower Local API v1 compatibility routes + opt-in loopback bridge (`browser-control` / `evaluate` RBAC enforced before `read-only`, plus `batch-proxy` profile ACL).
  - **Migration, Fingerprint Noise Preservation & Recycle Bin Escape Hatch (`#107`, `#108`, `#111`, `#112`, `#114`)**: Prioritized `id` / `user_id` over `acc_id` on AdsPower imports (`#107`); dropped stale imported UAs by default (`#108`) while automatically populating target-OS UAs on cross-OS imports and launch-time fallback (`#114`); preserved individual Canvas/Audio noise toggles across `randomize-chromium` & `reset-fingerprint` (`#112`); and added `allow_record_only=true` to clear orphaned recycle-bin records when on-disk directories were replaced (`#111`).

## 1.0.18 — 2026-12-24

### Chromium `159.0.8154.113` Security Rebase (`252` CVE Fixes), Red-Team C++ Stealth Hardening (`v117`), Default Profile Isolation & 1,863-Tuple macOS Hardware Pool (`Issues #54, #70, #74, #79, #81, #84–#98, #100`)

> **Community Thanks**: Sincere thanks to **[@Keinns](https://github.com/Keinns)** for deep Chromium lab verification on **Issue #94**; **[@jayck88](https://github.com/jayck88)** for relentless source audits and repros across **Issues #54, #74, #79, #81, #84–#93 & #95–#100**; and **[@Yeadon8888](https://github.com/Yeadon8888)** along with our community testers who pushed us to enforce security SLA execution with real binaries and automated upstream watch.

- **Chromium `159.0.8154.113` Security Rebase & Automated Upstream Watch**:
  - Rebased all 10 orthogonal C++ patches (`0001`–`0010`) + V8 stealth patch onto official Chromium **`159.0.8154.113`** (`d5259508ce`, `v8 ac27cdef9f6`, synced Skia / ANGLE / Dawn / PDFium / FFmpeg / libvpx), incorporating Google's Dec 15–17 security backports (`236 + 16 = 252` fixes including Critical V8/Blink CVEs) with **0 patch conflicts** (`39/39` native capabilities, `20/20` `benchmark_fingerprint.py`, `63/63` native regression tests on macOS `arm64`).
  - Published rebuilt macOS `arm64` kernel **`moltskin-kernel-159.0.8154.113-macos-arm64-v117.tar.gz`** (`187 MB`, Developer ID signed & Hardened Runtime) and bundled it in `Moltskin-1.0.18-macOS-arm64.dmg`.
  - Added `.github/workflows/upstream-watch.yml` to check Google Chrome VersionHistory twice weekly and automatically maintain a single tracking Issue whenever a newer security minor or Stable milestone is published.
- **Red-Team C++ & Python Stealth Hardening (`v117` Kernel · `Issues #84–#94`)**:
  - **V8 Inspector RAII Side-Effect Suppression (`patches/v8/0001` & `0010`)**: Added `MoltskinSuppressSideEffectsScope` inside `V8RuntimeAgentImpl::reportMessage()` so `console.clear(Error)`, `el.classList.length` getter probes, and iframe-destroy stack inspection stay side-effect-free even under active `Runtime.enable`.
  - **WebGPU & WebGL Coherence (`0005`)**: Validated `GPUAdapter.requestDevice(requiredLimits)` against tier-capped limits, capped `GPUDevice.limits`, filtered `GPUAdapter.features` by GPU family, exposed `subgroupMinSize`/`MaxSize`, made `getExtension()` case-insensitive, stripped desktop S3TC/BPTC/RGTC extensions on mobile profiles, and aligned fp16 shader precision.
  - **Cross-OS Fonts, Speech & Platform Parity (`0006`, `0008`, `0009`)**: Separated CSS generic families (`serif` / `sans-serif` / `monospace` / `system-ui`) on cross-OS macOS→Windows profiles, preserved Windows CJK/Emoji `kLastResort` fallback, fixed W3C `document.fonts.check()`, gated `-apple-system` / `BlinkMacSystemFont` to Apple targets, expanded synthetic speech synthesis to all 19 Windows locales plus cross-OS macOS/iOS/Linux/Android targets, fixed `MediaDevices` camera labeling, fixed Linux empty `platformVersion` & Android `" Mobile"` UA-CH, disabled macOS touch emulation (`maxTouchPoints=0`), and blocked `[::ffff:0.0.0.0]` / `[::ffff:0:0]` IPv4-mapped port-scan bypasses (`0007`).
  - **Launcher, CDP & Privacy Fixes**: Fixed `hardware_reporting="limited"` suppressing `--moltskin-hardware-concurrency` / `--moltskin-device-memory` overrides (`chromium.py`), Windows space-in-path `--user-data-dir` regex, RFC 6455 non-destructive WebSocket framing in `cdp.py` / `cdp_async.py`, `expected_origin` guards in `cdp_async.fill`/`press_key`, and direct-IP auto geolocation.
- **Default Fingerprint Isolation, Profile Lifecycle & Hardware Pool Expansion (`Issues #95–#98, #100`)**:
  - **Default Isolation (`#95`)**: New profiles now default to `hardware_mode="random_auto"` (same-OS coherent hardware without replacement), `local_fonts="restricted"`, and `chromium_audio_noise=True` (keeping `chromium_canvas_noise=False` by default and keeping Personal Browser `pf_default_personal` 100% pure native), with capability-gated fallback for older Chromium builds and explicit-UA OS alignment.
  - **Duplicate, Randomize & `locale_auto` Fixes (`#96`, `#97`, `#98`)**: Preserved `locale_auto` on `duplicate_profile` and added optional `randomize_hardware` (API + **Duplicate with New Hardware** menu item); wired `exclude_signatures` into `randomize-chromium` / `reset-fingerprint` while preserving manual `locale_auto=0` and explicit `geolocation` (`blocked`/`custom`) & `webrtc_policy` (`disabled`); stopped `create_profile` / `table_import` from promoting `locale_auto=1` under `system` or `fixed` language modes.
  - **Expanded macOS Hardware Pool (`#100`)**: Added authentic shipping `Apple M1/M2/M3/M4 Max` chips, `M1/M2/M3` Mac mini/iMac display sets, and valid Retina window pairs — growing macOS pure hardware tuples from `506 → 1,863` (`23,417` full signatures, `0` pure-tuple collisions across 567 consecutive draws), reserving active preview drafts in `load_existing_hardware_signatures`, wiring `exclude_signatures` across all preset entrypoints (including `standalone.py`), and adding `min_window_size` filtering for batch presets.
- **Security, Dependency & UX Hardening (`Issues #54, #70, #74, #79, #81, #87`)**:
  - Upgraded `cryptography>=50,<51` (`50.0.2`, CVE-2026-69247, `#81`) and `pytest>=9.0.3` (`#87`); enforced disabled-plugin execution skip and unified profile ACL across all plugins (`#74`, `#79`); hardened kernel install URL/scope validation (`#87`), OAuth proxy routing, vault dedup & SQLite busy retry (`#54`); and added optional daily task checkmark/completion-time columns (`#70`).

## 1.0.17 — 2026-12-23

### System-Proxy Relay Chaining, Multi-Custom Side Agent Providers, AI Accounts Tab Reuse & Security/Performance Hardening (`Issues #71–#73, #75–#78, #80`; `PRs #82, #83`)

> **Community Thanks**: Sincere thanks to **[@Yeadon8888](https://github.com/Yeadon8888)** for **PR #82** (auto-opening platform startup URLs, AI Accounts tab reuse & newest-profile-first ordering) and **PR #83** (saved-credential quick-proxy retest, AI quota probe routing, `MOLTSKIN_SOCKS5_PREPROXY_PORT` & security hardening); **[@jayck88](https://github.com/jayck88)** for deep audit reports on **Issues #72, #73, #75, #76, #77, #78 & #80**; and **[@woodlyer](https://github.com/woodlyer)** for reporting third-party AI gateway compatibility & multi-provider needs on **Issue #71**.

- **Built-In System-Proxy Relay Chaining & Saved-Credential Retest (`PR #83`)**:
  - Added native two-hop chaining through the OS system proxy (`HTTP` / `HTTPS` / `SOCKS5`) to reach external `HTTP` / `HTTPS` / `SOCKS5` upstream proxies that block direct connections (`[Errno 61] Connection refused`) — zero extra plugins and no TUN mode required.
  - Added **Settings → Proxy & Security → Connect Proxy via System Proxy** (`proxy_relay_mode`: `auto` default smart fallback / `always` / `off`) plus a live **Test System Proxy** button (`GET /api/v1/network/system-proxy?probe=true`), clear `via system proxy` probe badges, friendly connection diagnostics, and 20-language UI translations.
  - Unified routing across proxy checks, browser `ProxyBridge` (including unauthenticated proxies and `selftest`), and bound AI account quota probes (`quota_probes.py`), while preserving strict opt-in `MOLTSKIN_SOCKS5_PREPROXY_PORT` fail-closed compatibility, `_proxy_hash` session-recovery checks, HTTP `CONNECT` status-line validation, and loopback/non-global bypass (`127.0.0.0/8`, `::1`, `::ffff:127.0.0.1`, `*.localhost`, LAN/CGNAT/Fake-IP).
  - Fixed reopening the **Modify Proxy** modal for password-protected proxies to default to the saved pool entry so retesting reuses stored credentials without exposing passwords to the page.
- **Multiple Custom OpenAI/Anthropic-Compatible Side Agent Providers & Gateway Compatibility (`Issue #71`)**:
  - Added support for creating, naming, switching, and deleting multiple custom OpenAI-compatible and Anthropic-compatible AI gateways (`POST /api/v1/agent/providers`, `DELETE /api/v1/agent/providers/{id}`) with protocol pass-through on `/agent/test` & `/agent/fetch-models` and optgroup switching directly in the Side Agent composer.
  - Hardened Side Agent client parsing for non-SSE JSON responses, structured stream errors, `reasoning_content` / `reasoning` fields, and `/v1` base-URL normalization.
- **AI Accounts Tab Reuse, Auto Platform URLs & Newest Profiles First (`PR #82` by `@Yeadon8888`)**:
  - Auto-syncs platform startup URLs when selecting Muse and other platforms in profile creation/editing, unifies AI Accounts tab reuse (`providerTab` + `target_id` in `/live/session` + per-account `frameCache`), and surfaces newly created profiles at the top of the table (`created_at desc` + `revealCreatedProfile`).
- **Security, Backup, Vault & Polling Hardening (`Issues #72, #73, #75, #76, #77, #78, #80`)**:
  - Cached OS keyring master keys in-process with `timeout=5` on macOS `security` (`#75`).
  - Deduplicated & filtered expired pending cookies on write and reconciled live counts on confirm (`#72`).
  - Made full backup restore cleanly replace stale storage/extensions/native cookies with `missing_profile_dirs` warnings and restore↔launch concurrency locking (`#73`, `#76`).
  - Keyed Vault platform credential sync by `(platform, site_url, username.lower())` so multiple accounts on the same platform never overwrite each other (`#77`).
  - Enforced strict plugin `api_prefixes` regex validation, 29 reserved/core prefix bidirectional guards, and `/` path-boundary matching (`#78`).
  - Eliminated 1.2s serial CDP polling on native-quit macOS sessions and switched the panel to incremental status patching with adaptive `4s`/`10s` polling (`#80`).
- **Documentation & Verification Streamlining**:
  - Streamlined English & Chinese READMEs, indexed full verification matrices & agent benchmark tables under `docs/VERIFICATION.md` and `docs/AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md`, and removed legacy beta labels.

## 1.0.16 — 2026-12-23

### Rebuilt macOS Chromium `159` (`v116`), Multimodal Side Agent Vision, Open-Core Plugin Platform, Personal Browser & Windows Table Upgrade (`Issues #52, #55, #57–#59, #62, #68, #69`; `PRs #60, #65, #66`)

> **Community Thanks**: Sincere thanks to **[@jayck88](https://github.com/jayck88)** for relentless source audits, real-world testing, and repros across **Issues #52, #55, #57, #58, #59, #62, #68 & #69**; **[@Yeadon8888](https://github.com/Yeadon8888)** for contributing **PR #65 & PR #66** (loadable plugin platform & AI multi-account quota hub); **[@xwhder](https://github.com/xwhder)** for **PR #60** (i18n lookup memoization & hot-path resource bounding); and **[@lsg1998](https://github.com/lsg1998)** along with our WeChat developer community members who shared full self-build anti-detect evaluations and multimodal feedback.

- **Rebuilt macOS `arm64` Chromium `159.0.8154.59` Kernel (`v116`, `39/39` Capabilities) & CDP Stealth**:
  - Added companion V8 Inspector patch (`chromium/patches/v8/0001-v8-inspector-suppress-console-preview.patch`) and Blink `ThreadDebuggerCommonImpl::suppressConsolePreview()` in patch `0010` to suppress eager `generatePreview` under `--moltskin-hide-webdriver`, eliminating `console.table` / `Error.stack` preview side-channel leaks even under standard Playwright `connect_over_cdp` while keeping `page.on('console')`, `exposeFunction`, and normal JS `err.stack` intact.
  - Added `MoltskinSystemColorOverride` in patch `0008` (`layout_theme.cc`) to align cross-OS CSS system colors (`ActiveText`, `LinkText`, `VisitedText`, `Highlight`, `ButtonFace`, `GrayText`), bringing `rebrowser-bot-detector` `platformMismatch` cleanly green.
  - Defaulted `cdp.py` / `cdp_async.py` `evaluate()` `userGesture=False` (preventing false `popupBlocking` flags) and opened `new_page` visibly so background-tab throttling no longer stalls detectors.
- **Side Agent Multimodal Vision & Live Browser Screenshot Inspection (`Issue #57`)**:
  - Added full chat image-attachment understanding (`moltskin/services/core/agent_vision.py`) with strict media-vault path validation, Pillow EXIF/resize/compression, OpenAI & Anthropic multimodal wire hydration, multi-turn re-hydration, automatic HTTP 400/422 single-retry text fallback, and zero base64 persisted in SQLite `agent_threads`.
  - Upgraded `screenshot_page` so vision-capable models directly inspect live browser window screenshots (capped at 2 transient captures per request, strictly preserving contiguous `tool` call order for OpenAI/DeepSeek/Qwen/Gemini/Doubao and auto-merging after `tool_result` for Anthropic), with honest `vision_note` & `VISION_UNSUPPORTED` notices for text-only models.
  - Expanded `model_vision_support()` for `qwen3.5-*`, `doubao-seed-1-8` / `doubao-seed-2`, `glm-4.1v`–`glm-5v`, `kimi-k2.5`, `ui-tars`, `gpt-5` / `o4`, `gemma4`, and broader Chinese/gateway vision error detection.
- **Open-Core Plugin Platform, AI Multi-Account Hub & Tabbed Settings (`PRs #65, #66`)**:
  - Modularized vertical workbenches (AI Multi-Account Hub, Social Ops, Data Scraper, Cross-Border Ecommerce, AI Web) into Open-Core loadable plugins with unified MCP, Side Agent, and scheduler hooks; added docked true-window tab switching, brand logos, quota dashboard, and plugin security hardening.
  - Reorganized **Extensions Center** into separate **Workbench Plugins** (default) and **Chrome Extensions** tabs, and restructured **Settings** into clean tabbed sections.
- **Lazy Default Personal Browser & Social CLI Suite (`Issue #68`)**:
  - Added an automatic zero-setup Default Personal Browser (`pf_default_personal`) for MCP / CLI / Agent fallback when no target window is specified — lazily created, excluded from `profile_limit` quotas, and kept invisible in the Windows table UI per community feedback (`#68`).
  - Added multi-platform Social CLI suite and improved `moltskin-browser` CLI ergonomics.
- **Windows Table Upgrade & Pager Select Fix (`Issues #62, #69`)**:
  - Moved the **Sequence** column ahead of window names with asc/desc sorting (`GET /api/v1/profiles?sort=sequence`), inline click-to-move (`POST /api/v1/profiles/{id}/move`), and numeric/range filtering (`10-50`, `1,5,10-20`, `>100`).
  - Implemented 1:1 draggable column resizing with fixed data column widths, subtle column dividers, live vertical alignment guide, background-refresh deferral during drag, `localStorage` persistence, and double-click/one-click reset.
  - Promoted **Last Opened** between Module and Proxy IP, widened default spacing, and gave direct-network exit IPs their own untruncated monospace line.
  - Fixed `#pager` click delegation escaping into ancestor `<section id="page-windows" data-page="windows">` (`#69`), switched `#pager` / `#logPager` to in-place `syncPager()` updates so background refreshes never destroy open `<select>` dropdowns or jump inputs, and persisted selected page size in `localStorage`.
- **Reliability, Scale, Performance & Data-Safety Fixes (`Issues #52, #55, #58, #59`; `PR #60`)**:
  - Memoized `i18n` lookups and bounded hot-path resource usage (`PR #60` by `@xwhder`).
  - Paginated dashboard profile loading past the 500-profile cap, hardened Widevine `auto`/env status & refresh (`#58`, `#59`), and made recycle restore fail closed on missing backup dirs and legacy trash records (`#52`, `#55`).

## 1.0.15 — 2026-12-18

### Compliant External Widevine CDM (`39/39`), Rebuilt macOS Chromium `159` Kernel & Email OTP Hardening (`Issues #47, #53`, `PR #56`)

> **Community Thanks**: Thank you to **[@musaaak](https://github.com/musaaak)** for contributing **PR #56** (email OTP timestamp fail-closed hardening), and **[@lsg1998](https://github.com/lsg1998)** & **[@jayck88](https://github.com/jayck88)** for Widevine CDM and Fingerprint Pro diagnostics on **Issue #47**.

- **Compliant External Widevine CDM Loading (`39/39` C++ Capabilities, `Issue #47`)**:
  - Enabled `enable_widevine = true` (`bundle_widevine_cdm = false`, `enable_widevine_cdm_component = true`) in `chromium/args.gn` & `chromium/args.windows.gn` — **zero Google proprietary binaries are bundled** in the MIT repository, DMG, or EXE installers.
  - Added C++ startup switch `--moltskin-widevine-cdm-path=<dir>` and the 39th capability probe `moltskin-widevine-cdm-path` in patch `0001` (`content/public/common/moltskin_switches.h`, `chrome/common/media/cdm_registration.{h,cc}`, `chrome/app/chrome_main_delegate.cc`), registering Widevine CDM before first tab load across macOS, Windows, and Linux (works even under Playwright `--disable-component-update`).
  - Added `moltskin/services/core/widevine.py` with default `widevine_cdm_mode = "auto"` that automatically discovers and reuses Widevine CDM from locally installed Chrome / Edge / Brave application install directories (avoiding macOS `Application Support` TCC prompts), syncs only the host architecture binary into a single shared cache under `DATA_DIR/widevine/<version>/`, and gracefully falls back when no local browser is installed.
  - Added **Settings → Widevine CDM** (`auto` / `custom` / `off`), live detection status (`GET/PUT /api/v1/settings`), `MOLTSKIN_WIDEVINE_CDM_PATH` override, and 20-language UI translations.
  - Verified on freshly compiled, Developer ID signed & Hardened Runtime macOS `arm64` Chromium `159.0.8154.59`: `requestMediaKeySystemAccess('com.widevine.alpha', ...)` (H.264/AVC1 + AAC, VP8, VP9, AV1) and `createMediaKeys()` + `generateRequest('cenc', pssh)` generate a real `license-request` EME message inside the sandboxed CDM utility process without macOS Library Validation blocks.
- **Rebuilt macOS `arm64` Chromium `159.0.8154.59` Kernel (`v115`) Now Ships All `264df86` C++ Tamper-Guard Patches (`Issue #47`)**:
  - Published the rebuilt macOS `arm64` kernel (`39/39` capabilities, bundled in `Moltskin-1.0.15-macOS-arm64.dmg` and standalone `moltskin-kernel-159.0.8154.59-macos-arm64-v115.tar.gz`) containing all C++ anti-tampering refinements previously merged in source: exact unclipped axis-aligned integer solid-fill Canvas rect paths (`kRectangle`), synthesis/DSP-gated `OfflineAudioContext` noise (preserving bit-exact `AudioBufferSourceNode` pass-through), `1/64 px` `LayoutUnit`-aligned inline/text `ClientRects` noise, and C++ `user_agent_utils.cc` UA-CH preservation (verified `4/4` via `test_fingerprint_tamper_guards.py` with `MOLTSKIN_TEST_UNRELEASED_KERNEL=1`).
- **Email OTP Timestamp Fail-Closed Hardening (`PR #56`, `Issue #53`)**:
  - Merged community contribution **PR #56** (`@musaaak`) so missing or unparseable IMAP / Microsoft Graph email timestamps fail closed instead of bypassing `not_before` freshness windows, with explicit dropped-message warning logs and tightened regression tests.
- **Documentation & Package Hygiene**:
  - Updated README desktop/source install guidance, fixed markdown anchors, and normalized `packages/js/package.json` `bin` entry.

## 1.0.14 — 2026-12-17

### Pipe-Delimited Import, Microsoft OAuth2 OTP, CDP Dialog/Speed Upgrades & Data-Safety Fixes (`Issues #47–#50`)

> **Community Thanks**: Thank you to **[@jayck88](https://github.com/jayck88)** for detailed reports on **Issues #48–#50**, and **[@lsg1998](https://github.com/lsg1998)** for sharing Fingerprint Pro telemetry on **Issue #47**.

- **Recycle Restore Directory Identity & Backup Sync (`Issue #48`)**:
  - Updated `recycle.restore()` to verify `profile["_directory_id"]` against `config.profile_directory_identity(path)` (failing closed with `409 PROFILE_CHANGED` when the archived directory is missing, replaced, or occupied while preserving the trash entry and keeping legacy records compatible), plus `chromium_owns_directory` (`409 PROFILE_RUNNING`) and `reserve_profile` guards (placed after `BEGIN IMMEDIATE` + `_record()` to keep concurrent restore `[200, 404]` semantics).
  - Updated `backup.restore()` to refresh `trashed_profiles._directory_id` inside the transactional rollback block after committing restored directories (and clear stale entries when a config-only backup restores without files), preventing false `PROFILE_CHANGED` errors after cross-directory migration.
- **Vault Edit Modal Password Reveal (`Issue #49`)**:
  - Added `vaultEditState` in `web/js/live-view.js` so clicking `#vTogglePwBtn` when editing a stored credential lazily fetches `POST /api/v1/vault/{id}/reveal` (with in-modal caching and request-sequence / modal-open guards against stale responses).
  - Hiding clears unedited plaintext back to the placeholder, closing the modal wipes DOM and cached values, and form submission sends `password` only when creating a non-empty password or when the user actually edited/generated one.
- **Editable & Exportable Profile `external_id` (`Issue #50`)**:
  - Exposed `external_id` on `ProfileCreate` / `ProfileUpdate`, `POST`/`PATCH /api/v1/profiles`, and `GET /api/v1/export/profiles` (sanitized, up to 128 chars, clearable via `""`), returning `409 EXTERNAL_ID_CONFLICT` for both `idx_profiles_external_id` and legacy duplicate guard triggers (`guard_profile_ext_*`) instead of misreporting `PROFILE_NAME_EXISTS`.
  - Added the `外部编号` field to the profile editor (blank on create/duplicate, inline error focus on conflict), displayed `外部编号 · xxx` in profile detail subtitles when set, updated the import column label to `外部编号 / 幂等键 (user_id / acc_id / serial)` (preserving existing alias precedence), and synced 19-locale translations in `web/i18n/*.json`.
- **Fingerprint Preset, UA-CH & Noise-Probe Hardening (`Issue #47`)**:
  - Excluded `windows:10.*` from `generate_chromium_preset()` on Windows 11 hosts (`build >= 22000`) while keeping the full `enumerate_hardware_candidates()` catalog count and macOS/Linux behavior unchanged.
  - Omitted redundant `--user-agent=` in `chromium.prepare_launch()` when `chromium_platform` is unset and the UA matches the host default reduced Chrome UA with `moltskin-brand` active (fixing truncated high-entropy UA-CH immediately on shipped kernels), and relaxed the `user_agent_utils.cc` early return in C++ patch `0008`.
  - Tightened C++ patches `0001` / `0003` / `0004` (included in source patches and shipping in the next macOS/Windows kernel rebuild): unclipped axis-aligned integer solid-fill rect paths stay exact (`kRectangle`), `OfflineAudioContext` noise is gated on synthesis/DSP nodes so exact `AudioBufferSourceNode` pass-through stays bit-exact, `ClientRects` perturbations stay on Blink's `1/64 px` `LayoutUnit` grid, and element `ClientRects` noise applies only to inline/text layout objects.
- **Pipe-Delimited Account Import & Microsoft OAuth2 OTP Binding**:
  - Added unquoted `|` delimited table import (`QUOTE_NONE` for raw passwords), auto-mapping for 4–8 column OAuth2 account bundles, secret masking, `default_platform`, and companion mailbox vault sync.
  - Added encrypted per-profile OAuth2 mailbox storage (`email_otp_address`, `email_oauth_enc`) with pre-migration backup detection, recycle-bin preservation, direct Microsoft Graph `Mail.Read` OTP polling, per-profile refresh locking, token rotation persistence, missing-asterisk copy/paste warnings, `GET/PUT/DELETE /api/v1/profiles/{id}/email-oauth` and `/test` endpoints, broader multilingual OTP/input detection, and 20-language UI translations.
- **CDP Snapshot Performance, Dialog Priority & Ref Persistence**:
  - Added isolated-world bounded `snap-ref` DOM guards (zero main-world pollution), viewport-scoped `snapshot_page` default, 2-rAF settle replacing fixed sleeps, and skipped redundant synchronous preview screenshots when Live View is connected or in fast mode.
  - Prioritized topmost visible dialog controls and text in snapshots and multi-match `text=` / CSS targeting (preserving `ELEMENT_OCCLUDED` on single occluded targets), and enabled per-profile `persist_refs` under `DATA_DIR/agent-refs` in `run_browser_steps`.
- **Windows `v1.0.12` Kernel & Docs Sync**:
  - Included the `v1.0.12` Windows `159.0.8154.59` `v112` kernel catalog update (Moltskin-branded window icons).

## 1.0.13 — 2026-12-16

### Concurrency & Reliability Hardening, Data-Safety Guards & UI Polish (`Issues #42–#46`)

> **Community Thanks**: Thank you again to **[@jayck88](https://github.com/jayck88)** for targeted bug reports and repros on **Issues #42–#46**.

- **Vault CSV Upload & Dual-Scoped Credential Guard (`Issues #42, #44`)**:
  - Updated `web/js/core.js` `api()` to drop the default `Content-Type: application/json` header when sending `FormData`, fixing the `422` multipart upload error in the frontend Vault CSV import dialog; tightened single-profile import mode checks in `vault.py`.
  - Added `vault.resolve_profile_autofill()` so credentials with both `platform` and `site_url` set stay strictly scoped to `sites` matching without falling back to wider platform/default credentials, and tightened `social_accounts.py` platform matching to known official domains (blocking lookalike prefixes).
- **Fail-Closed Cookie Recovery Queues & Native Storage Backfill Guard (`Issues #43, #45`)**:
  - Added `cookies._read_encrypted_list(..., strict=True)` and a `pending_lock` concurrency lock so unreadable, corrupted, non-encrypted, or symlinked `portable` / `pending` / `quarantine` files fail closed without silently clearing or overwriting original bytes.
  - Added read-only `_native_storage_occupied()` and `cookie_import_state()` checks (including WAL/sidecar validation) plus the `pending_cookie_imports` receipt table so cookie backfill retries only repair previously failed/partial rows without overwriting existing native Chromium login state, consuming each receipt at most once under concurrency.
- **Post-Commit Batch Delete & Safe Directory Cleanup (`Issue #46`)**:
  - Moved batch profile deletion (`recycle.delete_profiles()`) to validate/delete DB rows and register `pending_profile_cleanups` tickets inside `BEGIN IMMEDIATE`, then execute `finish_cleanup()` **after** commit so DB rollbacks never delete profile directories.
  - Failed directory removals remain visible as `PROFILE_CLEANUP_PENDING` tickets in Trash for retry after restart, verified against `_directory_id` to prevent removing replaced or live directories; hardened recycle restore and external-ID conflict checks.
- **Backend Audit P0 Concurrency & Core Hardening (`MS-01–MS-05`, `MS-16`)**:
  - **Scheduled tasks (`MS-01`)**: Added `ops_calendar_tasks.version` and atomic `BEGIN IMMEDIATE` claiming (checking status, version, due time, and grace window) so paused, canceled, or rescheduled queued posts never execute; uncertain posts require review instead of silent retry.
  - **Unified window leases (`MS-02`)**: Added owner tokens, `has_active_lease()`, and owner/reason-checked `release_lease()` in `memory_governor`, unified across calendar, ecommerce patrol, and scraper jobs, preventing concurrent same-window collisions and premature hibernation.
  - **AI Agent session concurrency (`MS-03`)**: Added double-checked locking in `AgentOrchestrator.get_or_create_session()`, skipped active `turn_lock` sessions during idle eviction, and surfaced `_persist_session()` failures via warnings and `agent.persist_failed` audit logs.
  - **Team Sync cross-OS confirmation (`MS-04`)**: Unified `_cross_os_allowed(cfg, allow_cross_os)` defaulting to `False` across `sync_all` and `POST /api/v1/sync/now` (removing forced `True` in router and `web/js/team-sync.js`), returning unconfirmed profiles in `cross_os_pending` for explicit user confirmation.
  - **DB migration backup & streaming (`MS-05`)**: Classified `init_db()` into `new` / `up_to_date` / `needs_migration`, requiring a verified non-empty backup (`DatabaseBackupError` → HTTP `503`) before modifying any DB needing migration; hardened recurring DB repairs, backup streaming, patrol, concurrency, and graceful shutdown.
  - **Router cleanup (`MS-16`)**: Removed `core.main` back-imports and duplicate request schemas across routers.
- **UI Refinement & i18n Sync**:
  - Refined sidebar chrome, added the pine accent swatch, softened focus rings and input/select focus halos to follow the active accent color, and synced missing translation keys across `web/i18n/*.json`.

## 1.0.12 — 2026-12-16

### Security, Data-Safety, Cookie Quarantine, Scale & Vault CSV Batch Import (`Issues #37–#42`)

> **Community Thanks**: Warm thanks again to **[@jayck88](https://github.com/jayck88)** for continued source audits and real-world 567-profile macOS ARM64 migration testing covering **Issues #37–#42**.

- **Extension Delete Path Traversal & Symlink Guard (Issue #39)**:
  - Added strict allowlist `validate_ext_id()` (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`, rejecting `.`, `..`, `..` substrings, `/`, `\`, and `\x00`) and realpath containment + symlink rejection in `extensions.addon_dir()` and `extensions.remove()`; `paths_for()` safely skips invalid/symlinked IDs.
  - Enforced `_require_safe_ext_id()` across `PATCH /api/v1/extensions/{ext_id}`, `DELETE /api/v1/extensions/{ext_id}`, and `PUT /api/v1/extensions/{ext_id}/profiles`, returning `422 INVALID_EXTENSION_ID` on invalid or symlinked targets.
- **0-Byte SQLite DB Fail-Closed Protection (Issue #40)**:
  - Added `allow_empty` to `db.check_db_integrity()` and `_has_prior_data_evidence()` (checking sibling pre-migrate backups and non-empty, non-hidden `profiles/` subdirectories).
  - `_backup_db_before_migration()` now raises `DatabaseCorruptionError` listing verified healthy backups when a 0-byte DB coexists with prior-data evidence (never overwriting backups), while fresh empty installs still initialize cleanly.
  - Updated `db_health_status()`, `list_pre_migrate_backups(verify=True)`, and `backup.py` staged + post-commit restore checks to pass `allow_empty=False` so 0-byte backups and restores are rejected as unhealthy.
- **Pending-Cookie Quarantine, Metadata & Recovery UI (Issue #37)**:
  - Added non-secret failure metadata (`moltskin-pending-cookie-errors.json`, storing `domain`, `path`, `name`, `reason`, `attempts`, `updated_at` — never `value`) and Fernet-encrypted `moltskin-quarantined-cookies.enc`, keeping the `#31`/`#32` snapshot guard active until stuck entries are retried, quarantined, or removed.
  - Extended `GET /api/v1/profiles/{profile_id}/cookies` with `pending_count`, `snapshot_blocked`, and `quarantined_count`, and added redacted management endpoints: `GET`/`DELETE .../cookies/pending` (clearing corrupt unreadable pending files when called without keys), `POST .../cookies/pending/quarantine`, `POST .../cookies/pending/retry`, and `DELETE .../cookies/quarantined`.
  - Added launch `cookie_warnings` error toasts and the `#cookiePendingBox` management panel in profile details (retry while running, quarantine & restore snapshots, delete single, clear pending, clear quarantine).
- **Table-Import Cookie Failure Backfill (Issue #38)**:
  - Cookie write failures after DB commit now include `profile_id` and `code: "COOKIE_WRITE_FAILED"` in `failed` / `cookie_failed_rows`, return `cookie_failed_count`, and log `profile.table_import_cookie_failed`.
  - Re-importing matching `external_id` rows automatically backfills missing cookies when previously flagged as failed (or explicitly when `backfill_missing_cookies=true`), guarded so only stopped profiles with no stored cookies are backfilled; added the Step 3 **一键补写失败 Cookie** button and stat card.
- **Batch Operations Beyond 500 Profiles (Issue #41)**:
  - Raised `POST /api/v1/profiles/batch` limits to `5,000` for `move`, `module`, `tag`, `trash`, and `delete` while keeping synchronous `launch` and `stop` capped at `500`.
  - Chunked SQL `IN (?)` queries to `400` IDs in `jobs.py` (`batch-async`) and `table_import.py` (`export_profiles_table`, preserving `created_at DESC, id ASC` order), and added `window.postProfilesBatch(..., chunkSize = 200)` across batch actions and proxy assignment.
- **Vault Strict Site Matching & Password CSV Batch Import (Issue #42)**:
  - Stopped promoting `site_url`- or `platform`-scoped vault items into `default_creds`; added `resolve_profile_site_credentials()` and `match_site_credential()` (exact origin > exact host > `www.` alias > subdomain under non-public-suffix host; blocks lookalike domains, bare second-level public suffixes such as `co.uk`, and `https` → `http` downgrade).
  - Enforced `allowed_hosts` on `autofill_item()`, returned `422 NO_MATCHING_SITE_CREDENTIAL` from `POST /api/v1/profiles/{id}/autofill` on unrelated active URLs when `platform` is omitted, and updated `tests/test_social_media_suite.py` to assert the guard before invoking explicit `platform="x"` autofill.
  - Extended `POST /api/v1/vault/import-csv` with `user_id`/`external_id`/`acc_id`/`profile_id`/`env_id` (and Chinese) header aliases, `dry_run` preview (with `by_profile`, `unmatched_rows`, `ambiguous_rows`), strict `external_id` matching (exact `profiles.id` fallback), unmatched/ambiguous skip, token ACL filtering, `(profile_id, origin, username)` upsert, 5 MB / 20,000-row caps, zero plaintext passwords in logs/responses, backward-compatible 4-key single-profile responses, and a frontend `dry_run=1` confirmation dialog when uploading with no profile filter selected.
  - *Scope note*: Direct copying or external rewriting of Chromium `Login Data` is intentionally not implemented because Chromium provides no `PasswordStore` write CDP API and OS-level encryption (macOS Keychain / Windows DPAPI & ABE `v20`) makes external SQLite writes unsafe.
- **i18n Completeness & Regression Tests**:
  - Synced 60 missing open-source translation keys across all 19 `web/i18n/*.json` packs and added `tests/test_issues_37_to_42.py`.

## 1.0.11 — 2026-12-15

### One-Step Batch Local Directory Import, Cross-Browser Migration Safety, Extension/Password Discovery & AI Automation Aura (`Issues #35–#36`)

> **Community Thanks**: Thank you again to **[@jayck88](https://github.com/jayck88)** for detailed real-world macOS ARM64 feedback and narrowed repros covering **Issues #35 & #36** — and this release was additionally verified against a live AdsPower Global (`SunBrowser` Chromium `158.0.8127.36`) installation on macOS ARM64.

- **One-Step & Batch Local Directory Import (Issue #36)**:
  - Added admin-scoped `POST /api/v1/import-local-dir/batch-scan` and `POST /api/v1/import-local-dir/batch` endpoints, an optional one-step cache-root picker in Table/TXT Import, and a standalone **批量导入本地目录（Chromium / AdsPower / 比特等）** modal under More Tools.
  - Added declarative `BATCH_SOURCE_PROFILES` resolution covering AdsPower (`cache`, `cwd_global/cache`, `source/cache`, `cwd_global/source/cache`), Dolphin Anty (`data_dir/Default` in both single and batch paths), BitBrowser, and generic Chromium directories, with `external_id` → `name` → `id` exact-match priority and opt-in first-underscore prefix matching (`allow_prefix_match`, auto-enabled only for AdsPower/`cwd_global` paths when omitted).
  - Ignored backup-suffixed directories (`_backup`, `_bak`, `_old`, `_copy`, `_tmp`, `_temp`, `_trash`, `_orig`), marked tying same-tier Chromium folders as `ambiguous`, and separated Firefox/Gecko (`_flower`) directories into `unsupported_dirs` without blocking sibling Chromium folders.
  - Recorded `source_dir` and `imported_parts` in `profile.import_local_dir` audit logs to enable part-aware resume/skip (highlighting partially imported profiles when new parts are checked in both the batch modal and Step 3 one-step import).
  - Exposed unmatched, ambiguous, unsupported, and failed details in the UI with retry-failed-only, formula-safe UTF-8 BOM CSV report export, long-path wrapping, and fixed flex collapse on the preview table.
- **Cross-Engine Import Hardening (Issue #35)**:
  - Excluded Chromium's internal `Extension State` LevelDB from `_EXTENSION_DATA_DIRS` so stale background-page / keep-alive state cannot leak across Chromium kernels.
  - Collapsed high-risk cross-engine options (`extensions_data`, `login_data`, `cookies`) by default, clarified macOS Keychain (`v10`) and AdsPower/SunBrowser compatibility warnings, and surfaced `target_has_cookies` when importing into a profile that already has TXT/portable cookies.
- **Password & Extension Discovery for Migration (Issue #36)**:
  - Added admin-scoped `POST /api/v1/import-local-dir/passwords/scan` and `/import` (WAL-safe read-only temp copy so running locked `Login Data` databases scan without `database is locked` errors), chunked in batches of 25 profiles with live progress and a stop button.
  - Classified unprefixed `Login Data.password_value` blobs as `unrecognized_format` instead of assuming plaintext so proprietary ciphertexts are never imported into the Vault; only cryptographically verified standard Chromium `peanuts` `v10` entries decrypt, while custom-key stores (such as SunBrowser, confirmed on live macOS AdsPower Global) export as read-only URL/username inventory CSVs with zero passwords.
  - Added admin-scoped `POST /api/v1/import-local-dir/extensions/scan` to extract deduplicated 32-character Chrome extension IDs (paired with existing `POST /api/v1/extensions/from-store` batch install), reading both `Default/Preferences` and `Default/Secure Preferences` so modern Chromium (`158+`) store extension metadata is preserved and `location in (5, 10)` / default component extensions are excluded consistently.
- **Live Monitor AI Automation Aura & Cursor Feedback**:
  - Included `run_browser_steps`, `run_scrape`, and `read_verification_code` in monitored AI browser tools, eliminated mid-turn flicker after step completion, pulsed the right-side live monitor on CDP cursor packets, emitted cursor/ripple feedback for scroll and fast-mode click operations, broadcast unified automation activity events for external/scheduled/background CDP operations, and flipped narrow-cell cursor pills earlier (`flipAt = 52`).
- **macOS Bundle & Updater Isolation**:
  - Isolated custom/Pro panel bundles from public open-source auto-update prompts, and kept the internal macOS panel wrapper unregistered from LaunchServices to avoid duplicate desktop icons.
  - Included the `v1.0.10` Windows `tzdata` dependency and `v110` Windows kernel catalog sync on `main`.

## 1.0.10 — 2026-12-15

### Security, Cookie & Data-Safety Hardening + Open-Core Architecture Decoupling (`Issues #23–#34`)

> **Community Thanks**: Deep gratitude to **[@jayck88](https://github.com/jayck88)** for continued real-world macOS ARM64 testing and thorough source audits covering **Issues #23–#34** — every one of these findings is addressed in this release.

- **Zero-Plaintext Cookie Storage & Backup Scrubbing (Issue #25)**:
  - Stopped writing plaintext cookie values into Chromium's `Default/Network/Cookies` SQLite rows during import, sync, and cross-machine backup restore; pending cookies are stored encrypted via Fernet (master key fail-closed) and injected via CDP `Storage.setCookies` on launch so Chromium encrypts them natively using OS Keychain / Windows DPAPI.
  - Added automatic startup and pre-launch migration (`scrub_plaintext_cookies` / `migrate_all_plaintext_cookies`) converting legacy plaintext cookie rows into encrypted snapshots and `VACUUM`-wiping SQLite free pages.
  - Scrubbed and `VACUUM`-wiped plaintext cookie rows from archived SQLite copies in `backup.create()` (`plaintext_cookies_scrubbed=true` in `manifest.json`), and exposed optional `X-Backup-Passphrase` / `Form(passphrase)` on backup REST endpoints.
- **Pending-Cookie Retention & Post-Write Readback Verification (Issue #31)**:
  - `cdp.apply_session_cookies_and_open(..., timeout=15.0)` now returns structured `{"applied", "failed"}` results instead of silently skipping rejected cookies, handles single-cookie rejection without dropping startup URLs or issuing duplicate RPCs, and scopes valid host-only `__Host-` / `__Secure-` cookies via `url` without mutating invalid cookies.
  - Added a post-write `Storage.getCookies` readback check before opening startup URLs to catch cookies silently dropped by Chromium's `CookieMonster` (such as `SameSite=None` without `Secure`, observed on Chromium `159.0.8154.59`); already-expired cookies are skipped so they cannot pin the pending queue forever.
  - `launcher.launch()` clears pending cookies **only** when zero cookies failed; partial failures rewrite `pending` with only rejected cookies (`profile.cookie_inject_partial`), exceptions leave all pending cookies intact (`profile.cookie_inject_failed`), and both attach `cookie_warnings` / `failed_cookie_count` to the launch payload.
- **Pending-Cookie Snapshot Guard (Issue #32)**:
  - Added fail-closed `has_pending_session_cookies()`; while pending cookies remain, `_save_portable_snapshot` (window close), `GET /api/v1/profiles/{id}/cookies`, and `ai_web_ops._exportable_profile_cookies` refuse to overwrite the portable snapshot or clear pending (with `GET /cookies` returning a read-only merged view of `pending` + `live`, `live` winning on `(domain, path, name)`).
  - Skipping the close snapshot logs `profile.cookie_snapshot_skipped` and keeps `snapshot_pending=1`, so existing `SNAPSHOT_UNCONFIRMED` handling prevents team sync from publishing an incomplete state.
- **Atomic Local Import, Atomic Backup Restore & Rollback Preservation (Issues #24, #26, #33, #34)**:
  - Switched AdsPower/Chromium local directory import and backup restore commit stages to same-filesystem staging + atomic rename swaps with full rollback on failure; local import blocks running source profiles by default (with explicit force override).
  - Preserved `rollback_root` instead of deleting it in `finally` whenever rollback itself fails in `backup.restore` or `local_profile_import.import_local_profile_dir`, surfacing `rollback_path` (and `backup_path` on restore) in error messages and `BACKUP_RESTORE_FAILED` / `LOCAL_DIR_IMPORT_FAILED` responses.
  - Marked `db_touched = True` **before** `_copy_database` in `backup.restore`, ran `PRAGMA quick_check` after both commit and rollback, added `timeout=15.0` on SQLite backup connections, and added a non-blocking process-wide `_RESTORE_LOCK` to reject concurrent restores.
- **Database Integrity Check, Rotating Backups & Activity-Aware Auto-Hibernation (Issues #23, #27)**:
  - Added startup `PRAGMA quick_check` and rotating timestamped healthy pre-migration backups (refusing to overwrite good backups when corruption is detected).
  - Updated `memory_governor.py` to recognize manual/foreground window activity and tab URL/title changes without injecting webpage JS, preventing active windows from being auto-hibernated.
- **Batch Reporting, Dark Mode & Bookmark Bar UX (Issues #28, #29, #30)**:
  - Batch move/tag endpoints now report real affected row counts instead of reporting success when no rows changed.
  - Adapted panel titlebar and create-profile proxy paste box to dark mode, and enabled the bookmark bar by default for newly created profiles (skipping `Preferences` initialization in headless mode).
- **Open-Core Architecture & Side-by-Side Bundle Support**:
  - Introduced the Open-Core extension loader (`extensions_loader.py`) and dynamic module/template registration, decoupled optional vertical workspaces from the public core repository, excluded `extensions/` from `ruff` and packaging, and added optional side-by-side macOS panel bundle configuration while keeping the default `Moltskin.app` pure open-source.

## 1.0.9 — 2026-12-14

### Production Migration & Anti-Correlation Overhaul: 300+ OS Font Filter Kernel Upgrade, 11,474 Dual-OS Coherent Hardware Pool (`0` Collisions), Fail-Closed Keychain Protection, Fast Direct-IP Launch & Template Random Strategy

> **Community Thanks**: Deep gratitude to **[@jayck88](https://github.com/jayck88)** for rigorous line-by-line source auditing, quantitative collision modeling, and real-machine verification across **Issues #16, #18, #19, #20, #21, and #22** — this release directly addresses every single one of those findings.

- **Two-Tier OS Factory Font Filter Kernel Upgrade (`0006-fonts-filter.patch`, Issue #16)**:
  - Expanded restricted-mode font whitelists from 54 fonts to authentic OS factory baselines (**macOS 300 core + 129 optional**, **Windows 92 core + 210 optional**, **Linux 34 core + 21 optional**) with deterministic per-profile seeded optional-font differentiation (`--moltskin-hardware-seed`), `.ttc` pair grouping, and style-suffix normalization.
  - Live BrowserScan verification improved from `54` to **`313–331` fonts (`100%` authenticity)** with distinct per-profile font hashes (`64373AF4` vs `ECF97673`).
- **Dual-Platform Hardware Diversity Expansion & Sampling Without Replacement (Issue #20)**:
  - Expanded **macOS** to **5,964** spec-verified combinations (added **Apple M5 Max**, 15 shipping macOS arm64 point versions, 17 Retina/external HiDPI displays × 16 work-area-verified window sizes, real market-share weighting) and **Windows** to **5,510** spec-verified combinations (**14 mainstream Intel/NVIDIA/AMD GPUs** aligned with WebGL families & WebGPU architectures, 5 real Chrome Windows Client Hint versions `10.0.0..19.0.0`, 6 new HiDPI scaling presets).
  - Enabled **weighted sampling without replacement** across both existing DB profiles and the current batch in `POST /api/v1/chromium/fingerprint-preset`, single preview, batch creation, and table import — reducing 567-profile macOS collisions from **~893 pairs to `0` pairs** (and `1,000/1,000` unique with **`0` pairs** on Windows), with explicit pool-exhaustion signaling and per-batch collision reporting.
- **Global Profile Defaults Random Hardware Strategy & Full-Path Inheritance (Issue #19 & Issue #22)**:
  - Added **Default Hardware Profile Strategy (`hardware_mode`)** in **Settings → New Profile Global Defaults** (`manual` / `random_auto` / `random_macos` / `random_windows`): draws a coherent hardware tuple `(platform, WebGL, cores, memory, screen, window)` without replacement across **Single Create, Batch Create, and Table Import** while strictly preserving fixed recipe settings (`local_fonts=restricted`, Canvas/Audio noise, WebRTC, geolocation, auto-by-IP locale, and blank same-OS UA).
  - Fixed Batch Create (`profiles-batch.js`) and Table Import (`table_import.py`) so both hydrate and apply `profile_defaults` identically to Single Create (no longer resetting `local_fonts` to `standard`); raised batch modal limit to `1000`.
- **Idempotent 2,000-Row Table Migration & Per-Row Transaction Isolation (Issue #19)**:
  - Added `profiles.external_id` with partial unique index (`idx_profiles_external_id`) automatically mapping `acc_id`, `serial_number`, `user_id`, `external_id`, `env_id`, `browser_id`, and BitBrowser JSON `id`.
  - Switched `commit_table()` to independent per-row `BEGIN IMMEDIATE` transactions so a single invalid row never rolls back previously committed rows; re-uploading the same file safely skips existing `external_id` rows with zero duplicates.
  - Raised default single-batch `MAX_ROWS` from `500` to **`2000`** (configurable `100..10000` via `MOLTSKIN_TABLE_IMPORT_MAX_ROWS` or `table_import_max_rows`), synced across all 20 UI languages.
- **Fail-Closed Master Key Protection (Issue #18)**:
  - `secret_store.py` now inspects SQLite ciphertext columns and portable cookie blobs read-only before generating a new master key; when macOS Keychain is locked/unavailable and existing encrypted data exists, Moltskin fails closed with `MasterKeyUnavailableError` (`HTTP 503 MASTER_KEY_UNAVAILABLE`) instead of silently overwriting the key and stranding Vault passwords, TOTP secrets, proxy passwords, and cookies. Added admin-scoped `GET /api/v1/security/key-status` & explicit `POST /api/v1/security/reset-key`.
- **Fast Non-Blocking Direct-IP Launch & Disable Toggle (Issue #21)**:
  - Replaced serial exit-IP probing with parallel endpoint racing, 30s failure caching, 5-min healthy cache with async startup warm-up, and stale-while-revalidate non-blocking fallback.
  - Added **Settings → Proxy & Security → Auto-probe exit IP in direct mode (`direct_ip_probe_enabled`)** — cold direct launches now complete in **`122 ms` (OFF) / `249 ms` (ON warm)**.
- **In-Place Upgrade Control Panel Reload**:
  - `open_panel.py` now closes stale desktop panel windows when restarting an outdated background daemon and tracks `X-Moltskin-Version` so the top-left version badge always reflects the running version immediately after upgrading.

## 1.0.8 — 2026-12-14

### Sales & Lead Discovery Polish, BrowserScan 100% WebGL Timing Parity (`38/38` Kernel), IP Auto-Locale Hardening & Native macOS Instant Window Quit

> **Community Thanks**: Sincere thanks to **[@jayck88](https://github.com/jayck88)** (Issues #14 & #15) and **[@home16668](https://github.com/home16668)** (Issue #6) for persistent real-machine testing, blunt feedback, and actionable diagnostics on macOS ARM64 & Docker.

- **Sales & Lead Discovery Workspace Overhaul (`sales-comments.js`, `ws-sales.js`, `sales_ops/`)**:
  - **Refined Lead Discovery & Leads Table UI**: Replaced demo-style status dots with mature cards/tables and the unified blue breathing scan indicator, dropped redundant placeholder letter avatars in the Leads Table, and added **one-click username copy** per lead.
  - **Streamlined Task Switcher & Failure Diagnostics**: Added hover `×` task deletion on the top task bar, removed redundant trailing `+` and historical retry/paused badges, preserved failure-scene preview snapshots for windows requiring login/attention, and fixed clicking "Open Window to Log In" (`打开窗口登录`) so running fingerprint windows are focused directly to the foreground instead of raising a `该环境正在运行` error.
  - **End-to-End Multi-Window Buyer Discovery → Leads Table**: Connected live multi-window AI post & comment discovery seamlessly with the unified customer table for real-time buyer qualification and evidence archiving.
- **BrowserScan 100% WebGL Parity & `38/38` Kernel Upgrade (`0005` + `0001` + `0002`, Issue #15 & Issue #6)**:
  - **WebGL GPU-IPC Timing Side-Channel & `Int32Array` Fix (`0005`)**: `kUnmaskedRendererWebgl` / `kUnmaskedVendorWebgl` now execute the real `ContextGL()->GetString(...)` IPC round-trip before returning the spoofed string (eliminating the 56×–107× timing anomaly), `MAX_VIEWPORT_DIMS` returns a native `DOMInt32Array` (`Int32Array`) instead of a JS `Array` (restoring bit-exact `WebGL Report` hash parity), and WebGL2/extension-gated enums are strictly guarded behind `IsWebGL2()` / `ExtensionEnabled(...)`. Live-verified **100% green** on BrowserScan for Apple M3 & Apple M5 presets.
  - **Native macOS Instant Quit on Last Window Close (`0001` + `0002`, 38th capability `moltskin-quit-on-last-window-close`, Issue #6)**: Added `MoltskinQuitOnLastWindowObserver` inside macOS `AppController` (`GlobalBrowserCollection::OnBrowserClosed`) so closing the last profile window via red `×` or `Cmd+W` terminates Chromium natively in `105–206 ms` (with immediate Dock icon removal, panel status sync, and preserved local cookies), while yellow-button minimize, multi-window partial close, and opt-out (`quit_on_last_window_close = false`) stay alive cleanly. Fixed `open_panel.py` to auto-restart idle outdated-version daemons on in-place app upgrades and verify real CoreGraphics windows.
- **IP-Driven Auto-Language & Auto-Timezone Hardening (Issue #14 — Python, JS SDK & UI)**:
  - Removed all random New York / Tokyo / London fallback pools from both Python (`chromium_presets.py`) and JS SDK (`packages/js/src/presets.mjs`); presets without bound proxy geo now cleanly default to `"自动按 IP 匹配"` (`"" / ""`) and dynamically align to the real proxy or direct/VPN exit IP.
  - Fixed `cached_direct_ip()` status-key matching, added `geoip.timezone_for_country()` fallback, tightened launch-time direct-IP cache freshness to `15 s` for faster VPN node switching, fixed the mid-launch `409 PROFILE_CHANGED` race when launching an unchecked proxy for the first time, fixed partial manual overrides (e.g., pinned language + auto timezone) so the auto field never leaks host timezone, added dynamic `<option>` insertion for non-top-16 IANA timezones in `align-proxy`, and unified empty detail labels to `"自动按 IP 匹配"`.
- **Desktop Visual Polish (`0002` + `web/logo-panel.png`)**:
  - Centered the browser toolbar profile badge pill horizontally with symmetric padding and fixed inactive-window label contrast via `OnThemeChanged()`.
  - Upgraded the macOS Control Panel Dock icon (`web/logo-panel.png`) to a clean Studio Emerald Apple HIG squircle with centered chameleon mark.

## 1.0.7 — 2026-12-13

### Fingerprint Coherence & `37/37` Kernel Stealth, Performance & Auto Dual-Mode Speedups, Team Sync Integrity & Community Contributions

> **Community Thanks**: Heartfelt thanks to our PR contributors **[@dunature](https://github.com/dunature)** (PR #8) and **[@tbs567-rgb](https://github.com/tbs567-rgb)** (PR #10), as well as experienced community practitioners **[@jayck88](https://github.com/jayck88)** (Issues #11, #12, #14, #15), **[@home16668](https://github.com/home16668)** (Issues #6, #9), and **[@IF-CZM](https://github.com/IF-CZM)** (Issues #7, #13) for their real-world production testing, detailed fingerprint diagnostics, and workflow suggestions.

- **Fingerprint Stealth & Coherence Overhaul (`37/37` native C++ capability probes — Issues #12, #14, #15)**:
  - **Cross-Field Preset Coherence Matrix**: Expanded macOS presets (`14.6.0`–`27.2.1`) and Windows presets (Win10/Win11 `10.0.0`/`15.0.0`/`19.0.0`) with weighted realistic sampling; added Apple M4 / M4 Pro / M5 / M5 Pro / M5 Max with strict chip-to-OS minimum floors (`M1>=11`, `M2>=12.5`, `M3>=14`, `M4>=15`, `M5>=26`) and paired `(cores, screen, window)` chassis invariants across Python & JS SDKs. Fixed `0008` Windows desktop UA freezing at `Windows NT 10.0` (with `platformVersion` in UA-CH) and dynamic iOS UA versioning.
  - **Multi-OS System Font Filtering & Canvas `TextMetrics` Fix (`0006` + `0003`, `moltskin-font-filter-profiles`)**: Upgraded `--moltskin-font-filter=<windows|macos|linux>` with authentic factory system/CJK font allowlists (hiding user-installed/exotic fonts while keeping PingFang/Helvetica/Menlo/Emoji and `@font-face` icons). Fixed `0003` `TextMetrics` noise salting to hash by resolved `PlatformData().FontFamilyName()` so blocked fonts never leak under `client_rects_noise`.
  - **Same-OS WebGL/WebGPU Parity (`0005`, `moltskin-webgpu-limits`)**: Enabled `--moltskin-webgl-profile` hardware-family parameter/extension tables for same-OS GPU switching on macOS and Windows (fixing BrowserScan red flags) and added tier-aligned downward WebGPU `adapter.limits` capping so high-memory hosts spoofing base chips do not leak 4 GiB buffer limits.
- **Performance & AI Agent Control Speedups**:
  - **Auto Dual-Mode Input (`auto` / `fast` / `human`)**: Unified across the built-in Side Agent composer (`智能操控` / `极速操控` / `生物特征`) and external CLI / MCP / SDK — normal web & form tasks run in `fast` mode (`119 ms` headless / `152 ms` headed 25-round form median; `284 ms`/`328 ms` with `140 ms` async wait vs `~455 ms` on `ego-browser 0.6.4.33`; 4-window parallel snapshot `12 ms`) while social & high-risk pages automatically engage biometric trajectories & human keystroke cadence.
  - **Core Runtime & UI Latency Optimization**: Cached Chromium capability/version probes, batched SQLite settings & profile reads, serialized concurrent window memory updates, fixed hibernation tab capture, and added `profileSeq` caching + IME-safe Enter / CSS `:has()` / `field-sizing` / dialog light-dismiss (PR #8 by @dunature).
  - **Silent Background Control & Live Window/Tab Awareness**: Replaced per-action `Target.activateTarget` focus steals with `Emulation.setFocusEmulationEnabled` and macOS in-process AppKit hiding (eliminating background window popping and Dock minimize/un-minimize ping-pong while keeping 60fps Live View active); Side Agent now discovers live open tabs on running windows, matches CN/EN platform aliases (`抖音`/`douyin`, `小红书`/`xiaohongshu`, etc.), reuses existing tabs, and blocks duplicate window creation.
- **Team Sync Integrity, Proxy Bridge Hardening & Cross-Platform Reliability**:
  - Added atomic CAS lease locks, immutable sync snapshots, strict complete/empty/error cookie state distinction (preventing deleted cookies from resurrecting or read failures from overwriting remote state), supervisor restart recovery for orphaned browser sessions, and per-window/global concurrency & local auth bounds on `ProxyBridge`.
  - Fixed Windows Chromium rebase lock & patch application (PR #10 by @tbs567-rgb).
- **Desktop UX, Migration & Sales Workspace**:
  - **Local AdsPower / Chrome Profile Migration (Issue #9)**: Import local profile storage (LocalStorage/IndexedDB), bookmarks, history, and Vault password CSV directly from local directories.
  - **Global New-Profile Template & macOS Window Close Lifecycle (Issues #6 & #11)**: Added global default new-profile preferences, IP-driven auto-language, and macOS auto-quit when the last Chromium window closes (with settings toggle and reliable Cookie flush).
  - **AI Lead Discovery & Unified Leads Table**: Added the `Sales & Leads` profile module, multi-window live AI Lead Discovery with persistent multi-task switcher (`#cmTaskBar`), and a clean 100%-width **Leads Table** connected to one-click real fingerprint window handoff.

## 1.0.6 — 2026-12-11

### Kernel Stealth Upgrades (`0005`/`0007`/`0010`), Security Hardening, AdsPower `.txt` Migration & Modularization

- **Chromium `159.0.8154.59` Kernel Stealth Overhaul (now `35/35` native capability probes)**:
  - **Kernel-Level CDP `Runtime.enable` Stealth (`0010-cdp-and-automation-stealth.patch`, `moltskin-runtime-enable-stealth`)**: Added Blink/V8 Inspector side-effect-free `Error` mirroring (`ThreadDebuggerCommonImpl::valueSubtype` / `descriptionForValueSubtype` + `MoltskinSuppressPrepareStackTrace`) so stock Playwright / Puppeteer / `browser-use` clients sending `Runtime.enable` trigger zero `Error.prepareStackTrace`, `stack`, or prototype `name` getter leaks during console replay, live `console.*(new Error())`, and exception/promise reporting — passing `rebrowser-bot-detector` **16/16 green** (0 red, 0 yellow) while preserving normal page `err.stack` reads and Playwright `expose_function` / `console` / `evaluate`.
  - **WebRTC Candidate & `getStats()` De-Signature (`0007-webrtc-geolocation-and-network.patch`, `moltskin-webrtc-native-stats`)**: Removed hardcoded `"Imh%u"`/`"Ims%u"` stat ID prefixes, `network-cost 999`, `"unknown"` network type, and static priorities; replaced with native Chromium `"I"` + 8-char deterministic Base62 IDs, realistic desktop `network_type` (`"ethernet"` / `"wifi"`) with SDP `network-cost` (`10` / `50`), and seed-derived RFC 5245 priorities synchronized across `onicecandidate`, multi-`m=` SDP, and `getStats()`.
  - **Per-GPU/OS WebGL Hardware Parameter Tables (`0005-webgl-and-webgpu-fingerprint.patch`, `moltskin-webgl-gpu-families`)**: Replaced the single static Windows ANGLE table with 5 modeled hardware families (`windows-intel`, `windows-nvidia`, `windows-amd`, `macos-apple`, `linux-mesa`), per-family limits & extension allowlists, and a Windows-only guard (`IsMoltskinWindowsWebglProfile()`) on D3D11 HLSL `WEBGL_debug_shaders`.
- **Security & Key Rotation Hardening (`security.py` + `secret_store.py` + `social_ops.py` + `workbench.html`)**:
  - Fixed plural route scope mapping for `POST /api/v1/profiles/{profile_id}/pages/evaluate` (requiring `evaluate` scope), escalated `GET /api/v1/profiles/{profile_id}/cdp` from `read-only` to `evaluate`, and enforced global Per-Profile ACL (`profile_ids` allowlist) across JSON-body endpoints (`/api/v1/compat/bitbrowser/*`, `/api/v1/profiles/batch`, `/api/v1/sessions/*`, `/api/v1/profiles/trash/*`).
  - Made `rotate_master_key()` crash-safe with atomic `.pending` staging, SQLite `.pre-rotate.bak` backup, and rollback on failure; switched macOS Keychain secret writes to stdin (no `-w` ps exposure); guarded `ingest_local_media_file()` path/scope checks and hardened `web/workbench.html` CSP.
- **AdsPower `.txt` Batch Migration & Large-Cookie Fix (Issue #5)**:
  - Added native AdsPower `.txt` (`key=value` + asterisk block separator) parser across both file upload and clipboard paste, mapping `fakey`, `tab`, `tags`, `resolution`, `ua` (with OS inference), `acc_id`/`id`, and 5-column proxies.
  - Raised CSV `field_size_limit` to 4 MB per cell and file upload cap to 20 MB (fixing 500 `csv.Error` on 700-cookie / ~200 KB cells), converted all `csv.Error`s to friendly 422 errors, gracefully skipped mixed CHIPS partitioned cookies with warnings, and added prominent `proxyid`-only direct-IP warnings in preview UI across all 20 interface languages.
- **Architecture Modularization, PyPI Namespacing & Real Native CI**:
  - Unified sync/async CDP operations into a Sans-I/O `cdp_ops/` engine; split monolithic `agent_tools.py`, `main.py`, `social_ops.py`, `ecommerce_ops.py`, `scraper_ops.py`, `web/js/agent.js`, and `web/js/profiles.js` into focused domain modules.
  - Namespaced PyPI package internals under `moltskin._chromium` and `moltskin._platforms`, removed checked-in `.dylib` binary and local paths, and upgraded GitHub Actions CI to run real Chromium 159 native tests & 20-surface fingerprint benchmarks on macOS ARM64 (2 shards) and Windows x64 alongside Ubuntu lint/offline/JS checks.

## 1.0.5 — 2026-12-10

### External AI Agent Control Overhaul, E2EE Team Sync, Batch Excel Import & Recycle Bin

- **External AI Agent Control Parity & Hardening (`moltskin-browser` CLI + `cdp.py` / `cdp_async.py` / `frame_controls.py` / `full_screenshot.py`)**:
  - Fixed hidden background tab input drops by activating target tabs via `Target.activateTarget` (without stealing macOS window focus), added post-fill verification & automatic recovery, and fixed `Enter`/`Space` CDP key dispatch (`keyDown`) for reliable form submission.
  - Added **cross-origin OOPIF `<iframe>` `@N` controls** (`frame_controls.py`) using Chromium's native `DOM.getFrameOwner` + `Accessibility.getFullAXTree` + dual-boundary hit testing — **zero JS injected into cross-origin frames** and zero sensitive field value exposure (`24 ms` fill / `25 ms` click in `--fast` mode).
  - Upgraded `_SNAPSHOT_JS` with WAI-ARIA / `<label>` naming, 2-level open Shadow DOM & same-origin `<iframe>` piercing (`>>>`), viewport fold hints, `scope="viewport"`, and a `WeakMap` sibling cache that cuts 2,000-row table snapshots by **87%** (`104.3 ms -> 13.6 ms`).
  - Added cross-turn persistent `@N` refs & active tab tracking with file locking and SHA-256 URL invalidation, atomic blocking JS dialog handling (`click(..., dialog="accept"|"dismiss")` plus `UNEXPECTED_DIALOG` auto-recovery in `67 ms` vs `30.8 s` timeout), `Page.stopLoading` slow-navigation recovery (`9.03 s -> 23.5 ms`), streaming `download_scope` + `wait_for_download`, `target="_blank"` popup receipts, and `4096×4096` tiled full-page PNG/JPEG stitching (`full_screenshot.py`, verified intact at `26,000 px`).
  - Added a reproducible 10-task head-to-head agent benchmark ([docs/AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md](docs/AGENT_CONTROL_BENCHMARK_VS_EGOLITE.md) + [scripts/agent_bench_fixture.py](scripts/agent_bench_fixture.py)).
- **Stage 1 Team Collaboration (`sync_storage.py` + `team_sync.py` + `team-sync.js`)**:
  - Added client-side end-to-end encrypted (E2EE) BYOS sync in **Settings → Team Collaboration** supporting S3-compatible storage (Cloudflare R2, Aliyun OSS, Tencent COS, MinIO), WebDAV (Synology NAS, Nextcloud, Nutstore), and Shared Folders (SMB / iCloud / OneDrive) with zero official cloud dependency.
  - Implemented 3-way hash sync with conflict resolution UI, token-guarded active-use lease locks (with launch-abort and graceful-quit unlock), HTTP connection pooling with retries, XXE/symlink guards, and portable `.mskin` single-window encrypted bundles.
- **Batch Excel / CSV Table Import & Export (`table_import.py` + `table-import.js` + `profiles.js`)**:
  - Added a zero-dependency `.xlsx` / `.csv` / clipboard spreadsheet batch import wizard for profiles + proxies, spreadsheet export, and cross-page header Select-All in the Browser Windows table.
- **Dedicated Recycle Bin Module & Standalone Distribution (`profiles.js` + `packages/js` + PyPI)**:
  - Added a dedicated **Recycle Bin** sidebar module under Scheduling & System with batch restore, permanent purge, and one-click empty.
  - Added standalone PyPI `pip install moltskin` (`launch_browser` 3-line CDP API + `uvx --from moltskin moltskin-mcp`) and zero-dependency Node.js/TypeScript package (`packages/js`).

## 1.0.4 — 2026-12-10

### Native Profile Identification, AI Control Polish & UX

- **Native toolbar profile chip & Dock / Taskbar colored pill badge (Issue #4, zero web DOM injection)**:
  - Added a native `MoltskinProfileChipButton` pill inside the Chromium `159.0.8154.59` Views toolbar (between the reload button and omnibox) with crisp high-contrast white semibold text and one-click jump back to the profile workspace — zero nodes injected into web DOMs.
  - Added matching multi-window badges on the macOS Dock icon (Retina 512×512 rounded pill with auto-scaled bold white text) and Windows Taskbar (`ITaskbarList3::SetOverlayIcon`), bringing native capability probes to `32/32` (adding `moltskin-profile-badge`).
  - Defaults cleanly to the profile name out of the box (no redundant `#N` prefix), with optional custom short badge text and style selector (auto colored pill / 5 color presets / text-only / hidden) in Create/Edit Profile, preserved across cloning, import/export, and all UI locales.
- **AI Control live takeover halo & approval card overhaul (`agent.js` + `agent.css` + `agent_tools.py` + `side_agent.py`)**:
  - Added a 60fps fluid breathing blue perimeter glow, soft cursor trail, and floating takeover bar for live viewports and multi-window AI monitoring.
  - Rebuilt Side Agent approval cards with inline encrypted credential overrides (`autofill_overrides`), per-window session auto-approve, multi-window checkboxes, one-click viewport preview, full dark-mode parity, and removal of demo copy/buttons.
  - Fixed Side Agent window numbering mismatch against custom `sort_order` and fixed a theme switching error in `appearance-usage.js`.
- **Optional module selection on profile creation (`profiles.js` + `modals-core.html`)**:
  - Creating or batch-creating profiles no longer requires selecting a business module (profiles default to **Base Profiles**), and module bindings can be cleared or adjusted at any time.

## 1.0.3 — 2026-12-09

### Security, Trust & Engineering Hygiene

- **Zero-dependency public verification script (`scripts/verify_moltskin.py`)**:
  - Uses only Python 3.10+ stdlib to independently verify local binary SHA-256, native C++ capability probes, two-profile fingerprint & storage isolation, live third-party detector results (Bot.SannySoft / CreepJS / BrowserScan), and local API security boundaries in ~1 minute, exporting `verify-report.md`, `verify-report.json`, and screenshots.
- **P1 security boundaries & key hardening (`Dockerfile` + `main.py` + `secret_store.py` + `db.py` + `agent_tools.py` + `agent.py`)**:
  - Reverted `Dockerfile` default `MOLTSKIN_HOST` to `127.0.0.1` and restricted `GET /` master-token injection to loopback clients only.
  - Added `POST /api/v1/security/rotate-key` to atomically rotate the Fernet master key and re-encrypt all 5 secret tables; wired Linux desktop `libsecret` (`secret-tool`) support; added automatic `moltskin.db.pre-migrate.bak` backups before schema migrations in `db.init_db()`.
  - Enabled default PII/secret redaction on `snapshot_page` payloads sent to cloud LLMs and added an `agent_local_only` toggle.
  - Added an automated OpenAPI scope-contract test covering every `/api/v1/*` route.
- **UI, docs & engineering hygiene (`web_templates.py` + `pyproject.toml` + `uv.lock` + `build_release.ps1`)**:
  - Dynamically injected sidebar and settings version badges from `__version__` to prevent version drift.
  - Added `pyproject.toml` and `uv.lock`, streamlined core docs around Chromium `159` as the primary supported line, marked site adapters and vertical workspaces as Experimental, and added Azure Trusted Signing / Authenticode signing hooks to the Windows release script.

## 1.0.2 — 2026-12-09

### Security, Reliability & Cross-Platform Hardening

- **Scoped API tokens & per-profile ACLs (`security.py` + `main.py` + `system_settings.py` + `mcp_server.py`)**:
  - Added `GET/POST/DELETE /api/v1/auth/tokens` (master token / `admin` scope only) to issue short-lived, revocable `msk_*` tokens scoped by capability (`read-only`, `browser-control`, `cookies`, `evaluate`, `vault`, `update`, `admin`) and restricted `profile_ids`, enforced in HTTP middleware.
- **P0/P1 security & reliability fixes (`main.py` + `backup.py` + `updater.py` + `kernel_manager.py` + `ws-scraper.js` + `proxy_checker.py`)**:
  - Hardened `/fonts/{name}` with strict filename allowlisting and canonical path-traversal checks.
  - Fixed backup/restore to work seamlessly with OS key backends (Keychain/DPAPI) without requiring plaintext `proxy.key`, added passphrase-wrapped portable backups, and unified re-encryption across all secret tables (`proxies`, `profiles`, `vault_items`, `settings`, `trashed_profiles`).
  - Changed the updater to strict fail-closed SHA-256 verification (including Windows `SHA256SUMS.txt` parsing) and added code-signature verification plus automatic rollback on macOS `.app` replacement.
  - Fixed scraper screenshot 401 responses, made kernel uninstall fail-closed on DB errors, enforced explicit HTTP 200 verification in release scripts, and clarified heuristic IP-check labels while preserving unknown values.
- **Full AI Control Center tool coverage & drag-and-drop scheduling (`agent_tools.py` + `agent.js`)**:
  - Added drag-and-drop image/video uploads in the side agent pane for auto-scheduling onto the publishing calendar, plus 7 built-in tools covering calendar scheduling, OTP inbox reading, proxy hygiene checks, AI web windows, and scheduled tasks.
- **Windows & UX fixes (`open_panel.py` + `layout.css` + `profiles.js`)**:
  - Fixed right-edge clipping and root scrollbar misalignment under Windows HiDPI scaling.
  - Hardened Windows `open_panel.py` top-level `sys.path` setup and added error dialogs + `data/startup-error.log` capture under `pythonw.exe`.
  - Disabled Chromium's built-in "Save password" prompt inside the control panel window and added automatic random naming when creating a profile with an empty name.

## 1.0.1 — 2026-12-08

### Added & Improved

- **Heuristic proxy IP type & purity estimation (`proxy_checker.py` + `db.py` + `proxies.js`)**:
  - Added an **IP Type / Purity** column classifying residential ISP, mobile cellular, local broadband, and datacenter IPs using `hosting`/`proxy`/`mobile` signals into a `0–100` heuristic score with one-click cross-check on Ping0.
  - Surfaced host exit network type and score in the top System Network bar and persisted results in SQLite.
- **Unified AI Control Center (`⌘J`) button across all workspaces (`agent.js` + workspace views)**:
  - Placed the **AI Control `⌘J`** trigger consistently beside **Create Profile** across Social Ops, AI Web, E-Commerce, Data Collection, and Sales & Inquiries.

## 1.0.0 — 2026-12-08

### Public Beta Milestone (v1.0.0)

- **In-app auto-updater & rate-limit-free GitHub fallback (`updater.py` + `web/js/settings.js`)**:
  - Unified sidebar and settings update checks to download, verify SHA-256 and Apple Developer ID signatures, replace `.app`, and relaunch automatically while preserving all local profiles and cookies.
  - Pointed release checks to `yushui2022/Moltskin-Browser` with a public `releases.atom` + `expanded_assets` fallback to avoid 60 req/hr GitHub API 403 limits behind shared proxies/VPNs.
- **AI Web workspace overhaul (`ai_web_ops.py` + `proxy_checker.py` + `ws-ai-web.js`)**:
  - Added dual-axis **IP + Fingerprint Health Score (0–100)** with a 3-card diagnostic modal and one-click links to Scamalytics, Ping0, BrowserScan, and PixelScan.
  - Added a unified cross-machine import/export modal preserving hardware fingerprints, IP locks, proxies, and portable cookies.
  - Updated official Grok and four-color Gemini SVG icons and refined DeepSeek direct-route vs. overseas AI proxy alignment.
- **Matrix publishing calendar upgrades (`social_ops.py` + `social_publishers.py` + `workspaces.js`)**:
  - Added multi-window staggered fan-out publishing (`POST /api/v1/social-ops/calendar/fanout`), platform/profile filters, drag-to-reschedule across days, `+N` overflow day modal, extended large-video upload timeouts, and sleep-wake anti-burst skip protection.
- **Bring-your-own email & SMS OTP loop (`db.py` + `sms_otp.py` + `launcher.py`)**:
  - Pre-seeded a default `Gmail · OTP Inbox` profile with inline mailbox binding popovers.
  - Added a compliant BYO SMS OTP gateway (Inbound Webhook, HTTP pool API, and Twilio API) with automatic 6-digit segmented code fill.
- **Added "Sales & Inquiries · Beta" placeholder workspace (targeted for Dec 12)**

## 0.11.0-beta — 2026-12-03

### Added & Improved

- **一窗多平台独立账密托管与按域名自动填表（`db.py` + `launcher.py` + `web/index.html`）**：
  - 同一浏览器窗口勾选多个社媒/电商平台时，支持按平台分别独立加密保存账号、密码与 2FA 密钥（`platform_credentials`），窗口列表自动并列展示各平台专属用户名，打开对应网站时按域名精准匹配填入；未设密码窗口提供「待设密码」快捷配置入口。
- **「AI 网页 Beta」稳定会话工作台与启动前出口漂移拦截（`ai_web_ops.py` + `launcher.py`）**：
  - 新增面向 ChatGPT、Claude、Gemini、Grok、Perplexity、DeepSeek 网页端的工作台模式，聚焦稳定隔离会话生成：支持一键创建宿主机同源零噪声环境（`pure_native`）或跨账号独立画像（`isolated_persona`）、WebRTC 代理对齐，以及启动前出口 IP 漂移锁拦截（`check_pre_launch_ai_guard`）。
- **自定义巡检模版与可定制权限化定时任务（`social_ops.py` + `scheduler.py`）**：
  - **日常浏览自定义模版**：支持用户新建、编辑、删除自定义日程浏览模版（多目标网址顺序打开、停留时长、平滑滚动），与内置预置模版共享时间片执行与完成后自动休眠机制。
  - **定制化定时调度与细粒度权限**：定时任务升级支持 8 类动作（AI Agent 自然语言指令、多步自定义动作流、社媒日常巡检、书签预加载、启动、休眠、关闭、代理巡检）、4 种触发模式（每日含随机抖动、每日多时点、固定分钟间隔、单次定时）及 4 项独立执行权限开关（窗口生命周期、网页读取、页面交互、高危发布人工/Solo 权限控制）。
- **密码保险箱、代理 IP 与智能内存池全局 UI 精修（`web/index.html`）**：
  - **密码保险箱**：重构为零横向溢出的紧凑 4 列布局，补齐平台品牌矢量图标、去重清洗站点标题、一键复制账号及行内密码显隐预览胶囊（15 秒自动恢复掩码）。
  - **代理 IP**：移除旧版 3D 塑料地球插画，升级为极简矢量空状态与导入格式胶囊提示；修复工具栏左侧留白并新增协议筛选与 3 列展开表单。
  - **时间片与智能内存池**：将策略栏重构为带胶囊拨动开关与表头常驻保存按钮的 5 格结构化卡片（分栏下自动响应式折行），修正休眠指标卡满格黑条，并为驻留/休眠窗口补齐平台品牌图标与等高双栏布局。

## 0.10.0-beta — 2026-12-02

### Added & Improved

- **开箱预置 10 大社媒独立窗口与业务分组闭环（`db.py` + `main.py`）**：
  - 首次安装自动生成 **TikTok、X、Instagram、YouTube、Facebook、LinkedIn、Reddit、Pinterest、Discord、Telegram** 共 10 个预命名独立窗口与预设业务分组（`社媒 · 品牌主号`、`社媒 · 日常巡检`、`社媒 · 社群运维`、`电商 · 多区域独立店铺`、`采集 · 轮转环境池`），默认直达「浏览器窗口」列表，删除后幂等保留不重复生成。
  - 补齐窗口与分组全流程闭环：列表「分组」列悬停一键移动/新建分组并移入、分组页「管理窗口」批量增减成员及状态胶囊成员预览（`PUT /api/v1/groups/{group_id}/members`）。
- **系统网络出口 IP 实时探测与 249 地区真实国旗显示（`proxy_checker.py` + `web/index.html`）**：
  - 支持读取系统代理（`scutil` / TUN / 环境变量）与离线 MMDB 回退，全面移除旧版橙色「直」徽章，动态展示真实出口国家国旗与公网 IP；补齐 `Shopify`、`Shopee`、`Temu`、`eBay`、`Etsy`、`Walmart` 官方矢量图标。
- **内容排期月历本地视频/图文拖拽上传与 Claude Code / Codex MCP 直通接口（63 个 MCP 工具）**：
  - 内置本地素材保险库（`POST /api/v1/social-ops/media`）与无痕文件注入（`DOM.setFileInputFiles`，支持穿透 Shadow DOM / iframe 且零 `Runtime.enable` 痕迹），支持日历单日拖拽、弹窗拖拽及 `同名视频+文案.txt` 批量拖入自动错峰排期。
  - 新增 `upload_file_to_page`、`stage_social_media`、`schedule_social_post`、`batch_schedule_social_posts`、`list_social_calendar`、`run_social_calendar_task` 共 6 项 MCP 工具。
- **社媒工作台与中控界面极简化精修**：
  - **内容排期月历**与**日常浏览日程**彻底解耦；日程页精简冗余统计卡，平铺 **TikTok / Reddit / X / Instagram / YouTube / LinkedIn** 6 套预置浏览模版卡片，支持一键真实浏览执行并自动休眠释放内存。
  - 移除「首页」将「浏览器窗口」设为默认落地页；移除右侧 AI 中控栏顶部的冗余接口配置块（统一收敛至系统设置页）；精简账号数据看板冗余告警列实现零横向滚动。

## 0.9.0-beta.2 — 2026-12-01

### Added

- **双击即用的独立客户端 `.dmg` 安装包与 macOS 原生菜单栏管家（`menubar_launcher.m` + `build_dmg.sh`）**：
  - 将自研 `Moltskin Browser.app`（`Chromium 158.0.8127.88`）、自包含独立 `CPython 3.12` 运行时及全部依赖打包进单一可拖拽安装的 `Moltskin.app` 并生成标准 Retina 引导背景 `.dmg` 镜像（彻底告别 `Setup.command` / `Start Moltskin.command` 终端黑框及宿主机 Python 环境依赖，支持端口被占用时自动顺延绑定）。
  - 内置原生 Cocoa 菜单栏状态常驻守护组件（`NSStatusItem`），支持实时显示活跃浏览器环境数、快捷重开控制台、直达本地数据目录，以及响应 `⌘Q` 与系统关机/重启（`NSWorkspaceWillPowerOffNotification`）的优雅落盘退出（`POST /api/v1/system/prepare-quit`，自动导出运行窗口实时 Cookie 并安全关闭实例与 SQLite WAL）。
- **内核补丁链扩充至 `0001`–`0039`（39 项 C++ 根级隐私与一致性补丁）及跨平台移植文档（`WINDOWS_AGENT_GUIDE.md`）**：
  - 补齐 Worker / Iframe / MediaCapabilities / WebGL / Intl / 语言时区一致性深水区补丁链，配套完整 Windows x64 构建与平台移植规范。
- **跨境电商矩阵套件升级**：
  - 新增 `TikTok Shop`、`Shopify`、`Shopee`、`Temu`、`eBay`、`Etsy`、`Walmart` 7 大跨境电商平台官方图标与卖家后台预设；新增代理 IP 多店铺防关联冲突检测接口（`GET /api/v1/proxies/conflicts`）与保留登录 Cookie 的安全清缓存能力（`POST /api/v1/profiles/clear-cache`）。
- **登录页无感自动填表（账号 / 密码 / 实时 2FA）与密码保险箱联动**：
  - 窗口运行期间后台自动识别单步/多步登录表单并静默填入已配置的账号、密码与实时 6 位 TOTP 动态码（窗口未单独填写时自动回退读取「密码保险箱」绑定凭证），精简列表冗余按钮。
- **AI 中控全套交互体验升级**：
  - **命令式历史对话切换器**：重构为极简无边框搜索栏，支持口语标题自动清洗、回复结论摘要预览、对话轮数与关联窗口标签展示，以及悬停置顶、原位回车重命名和无跳动删除确认（`PATCH /api/v1/agent/threads/{id}`）。
  - **远程模型列表一键拉取与语音听写**：新增基于自定义 `Base URL` 自动拉取远端可用模型接口（`POST /api/v1/agent/fetch-models`），输入框新增流式语音听写按钮与运行/录音一键停止控制。
  - **侧栏抽屉交互与 macOS 多屏窗口平铺修复**：新增右侧贴边折叠把手与标准 `440px` 默认宽度，修复 macOS 下宫格自动平铺被前景窗口遮挡的问题及列表行内快捷标签编辑弹窗。
- **设置页用量分析（Codex Analytics 风格）与操作日志台账重构**：
  - 重构 `7 天 / 30 天` 窗口活跃堆叠柱状图、三维拆解卡与模型 Token 趋势折线图；全面重做设置卡片与零横向溢出的操作审计日志表。

## 0.9.0-beta.1 — 2026-11-30

### Added

- **60fps 零跳前二进制 WebSocket 内嵌实时视口与 2×2 四宫格同屏墙（`live_view.py` + `panel_dock_shim.m`）**：
  - 外部浏览器窗口启动与受控全程静默留在后台（`--disable-backgrounding-occluded-windows` 保持遮挡窗口合成器 60fps 渲染，macOS Dock 隔离组件避免重复驻留与抢焦点），控制台内通过二进制 WebSocket 实时推送画面与真实鼠标坐标，支持一键全屏交互接管（完整转发鼠标、滚轮、快捷键与中文 IME 输入）。
- **多窗口 AI 真并发波次引擎、双路独立光标与审批拦截卡（`agent.py` + `web/index.html`）**：
  - `_execute_tool_batch` 基于 `ThreadPoolExecutor` 实现跨窗口真并发波次执行，支持 `审批模式 / 自动模式 / Solo模式` 三档策略、发布前多窗口光标并发预落点（`_preposition_publish_cursors`）及单次点击放行多窗口发布审批卡；重构中控空态为 Moltskin 原生隐态变色龙留白意境，并内置离线 `Outfit 650` 品牌几何字标（`moltskin-wordmark.woff2` / `docs/logo-wordmark.svg`）与默认多平台矩阵初始化模块（`workspace_defaults.py`）。
- **控制面板内置多窗口 DeepSeek AI 中控台（Side Agent v2，`agent.py`）**：
  - **多窗口并发智能编排**：支持 `batch_launch_profiles`（多窗口批量启动并自动宫格排版）、`batch_dispatch_windows`（多线程并发跳转、自动填表、逐窗口差异化拟人文案输入）与 `compare_windows_snapshots`（跨窗口无痕快照巡检），顶部监视器新增单窗标签与 **`田 同屏` 多窗口实时画面墙**。
  - **不同窗口独立记忆隔离与上下文治理**：新增 `agent_window_memories` 与 `agent_threads` 表，按窗口独立持久化 `persona`（账号人设）、`facts`（运营规则/禁忌）与最近操作轨迹；支持输入框 **`@ 绑定目标窗口`**、`🧠` 窗口记忆管理抽屉、`🕒` 多会话历史切换，以及超过 4 步的历史 DOM 元素快照自动折叠压缩。
  - **5 类对话交互卡片与可调宽工作台**：支持边缘拖拽调宽与 `⤢` 宽屏模式；提供多账号勾选卡（`ask_account_choice`）、支持**在线直接微调草稿**的单/多窗操作确认卡、最终发布二次确认卡、窗口记忆更新卡与多窗口并发执行战报卡，内置 `核对确认` / `仅发布确认` / `全自动` 三种模式与 DeepSeek 官方密钥 `Fernet` 加密落盘。
- **社媒平台支持多选与多图标联动展示**：创建/编辑窗口的「社媒 / 业务平台」升级为官方品牌矢量图标多选网格（支持同一设备/人设窗口同时绑定 `X`、`Facebook`、`Instagram`、`TikTok`、`YouTube` 等多个平台）；窗口列表、AI 中控卡片（4 宫格拼接/叠层芯片）与浏览器起始页均实时渲染全部已选平台的官方 Logo，兼容单/多平台 API 与 AI 检索筛选。
- **全站接入官方社媒品牌矢量图标（Simple Icons）**：为 `X`、`TikTok`、`Instagram`、`Facebook`、`Reddit`、`YouTube`、`Discord`、`LinkedIn`、`Telegram`、`Pinterest`、`Amazon`、`Google`、`GitHub` 接入标准官方 SVG 品牌图标与品牌配色，彻底替换窗口列表、AI 中控卡片（账号选择/确认/草稿编辑器/`@` 绑定芯片/同屏监视器）与浏览器起始页（`workbench.html`）的字母缩写徽章。
- **AI 中控对话质感升级（对标 Codex / Claude / Antigravity）**：移除顶栏及回复上方的闪星装饰图标框与欢迎页插画框，换用标准 Lucide 几何线性图标；内置流式安全 Markdown 渲染引擎（完整支持标题、加粗、行内代码、代码块、引用、列表与横向滚动表格，彻底告别裸露 `**` 星号）；更新系统提示词禁用助手正文 Emoji 堆砌并采用平实克制的专业工具语气，短测试输入（如 `1`）保持「新对话」标题；工具调用压缩为单行执行轨迹，确认卡片与底部一体化输入框统一为黑白灰克制风格。
- **引入业界前端设计规范（`frontend-design` + `web-design-guidelines`）并完成全站精修**：在 `.agents/skills/` 内置 Anthropic `frontend-design` 与 Vercel `web-design-guidelines` 两套前端技能；修复全站表单无障碍标签、全部图片固有宽高（零 CLS 抖动）、字体预加载、破坏性操作二次确认、拖拽防选中文本与键盘调宽替代、`overscroll-behavior` / `touch-action` 触控体验、路由动态页面标题，以及首页状态感知文案与可执行「使用帮助」页。
- **产品插画体系（WebP）**：新增 8 张统一风格的 3D 产品插画（`web/illustrations/*.webp`，单张 11–18 KB），用于首页欢迎横幅、浏览器窗口 / 代理 / 扩展 / 定时任务 / 日志 / 分组空状态、首页运行与日志面板空状态，以及 AI 中控欢迎页；保留原变色龙品牌标识。
- **AI 中控企业级界面重构（Side Agent UI v3）**：统一 Slate 中性色设计令牌与 SVG 图标体系（移除全部 Emoji），重做顶栏（连接状态指示 + 分组图标操作）、连接设置/窗口记忆面板、带 LIVE 标识的多窗口实时画面、引导式欢迎页、时间线式执行步骤，以及统一外壳（标题区 / 内容区 / 操作区）的账号选择、核对确认（含逐窗口在线改稿与字数统计）、发布确认、记忆更新与执行结果卡片；底部改为一体化输入器（@ 窗口绑定、模型切换、执行策略分段控件）。
- **全站统一蓝白 SaaS 视觉升级**：统一「代理 IP」等全站 9 个子页面设计语言，新增本机直连状态条、新蓝盾品牌标识与高清实机截图。

- **对标 AdsPower 的社媒多账号运营套件（57 个 MCP 工具）**：
  - **账号凭证加密、RFC 6238 2FA 动态码与一键生物特征填表**（`social_accounts.py`）：内置 X、TikTok、Instagram、Facebook、Reddit、YouTube、Discord、LinkedIn 等 12 类社媒快捷预设；账号密码与 Base32 / `otpauth://totp/...` 密钥经 `Fernet` 加密落盘，控制面板与窗口专属起始页（`workbench.html`）实时展示 6 位动态验证码倒计时，支持隔离域识别登录/密码/OTP 输入框并按拟人击键节奏一键填入。
  - **拟人粘贴输入（Paste as Human Typing）**：按双字母组节奏（支持 ASCII 与 CJK IME 分段）逐字真实输入长文案，全程零 `paste` 剪贴板事件触发。
  - **多窗口一键排列与无痕多窗口同步器（`window_manager.py`）**：支持 `grid`（宫格平铺）、`horizontal`（横向并排）、`cascade`（层叠瀑布）窗口自动排版；提供基于 `Page.createIsolatedWorld` 的主从实时同步器及 `paste_unique` 多窗口差异化独立文案群发。
  - **共享书签无损注入与书签预加载（`bookmarks_warmup.py`）**：支持 Netscape `bookmarks.html` 与批量文本导入，启动窗口时无损合并至 `Default/Bookmarks` 并自动开启书签栏（保留用户手存书签）；内置 `social_global`、`ecommerce_us`、`tech_creator` 站点池定时预加载。
- **内核补丁 `0033-social-uach-and-headless-stealth`**：修复同时传入 `--user-agent` 与 `--moltskin-platform` 时上游 `GetUserAgentMetadata()` 触发 `kUACHOverrideBlank` 提前返回导致 `Sec-CH-UA-Arch` / `Bitness` / `Platform-Version` / `Full-Version-List` 被置空的风控漏洞，并在 `--moltskin-hide-webdriver` 下彻底抑制无头模式 `HeadlessChrome` UA 标识。
- **行为生物特征引擎（`humanize.py`）**：为无痕 CDP 与 MCP 页面操控引入每标签页持久光标记忆、费茨定律 + 非对称最小急动度曲线 + 三次贝塞尔手腕弧线 + 阻尼微震颤与过冲回正、二维截断高斯热区采样、多帧惯性滚轮以及双字母组击键动力学。
- **纯自研 Moltskin Chromium 单内核架构**：彻底移除第三方 Firefox/Camoufox 运行时依赖，全链路（环境生命周期、一键随机指纹预设、无头 CreepJS 自检截图、隔离域指纹实测、Cookie/存储同步、备份恢复及代理/离线 MMDB 探测）统一收口至自研 Moltskin Chromium 内核，并支持历史数据库与旧备份自动无感迁移。
- **一键自洽真实硬件画像与启动页增强（`PROFILE_FORMAT_VERSION = 17`）**：支持按宿主机或指定系统一键生成逻辑自洽的 OS、Chrome UA、Client Hints、ANGLE 显卡、屏幕/窗口尺寸、CPU/内存、Canvas/Audio 微噪声配置；支持「恢复上次打开的标签页」与「自定义多标签启动网址」。
- **内核补丁 `0031-geolocation-and-webrtc-ip`**：支持按代理出口经纬度自动微抖动拟真（`auto`）或自定义坐标（`custom`）覆盖 `navigator.geolocation`（同步 `Permissions` 状态为 `granted`），并支持 `--moltskin-webrtc-public-ip` 将 WebRTC ICE 公网候选地址替换为代理出口 IP。
- **内核补丁 `0032-macos-app-identity-and-badge` 与桌面双应用分离**：控制面板（`Moltskin.app`，翡翠绿控制台图标）与打开的指纹窗口（`Moltskin Browser.app`，深海蓝轨道地球图标）彻底分离，修正系统菜单栏与 Dock 品牌名称，支持原生 macOS Dock 窗口序号角标（`1`、`2`…），并重构独立指纹窗口专属起始页（`workbench.html`）。
- **智能代理解析（含 `curl` 命令）与跟随本机直连 IP 模块**：支持直接粘贴代理商（如 Decodo/Smartproxy、Oxylabs 等）带地区备注的 `curl -U ... -x ...` 测试命令、多协议 URI 与四段式拼接串；新增 `IPinfo` / `Decodo` / `IP-API` / `ipify` 多渠道探测、直连模式本机公网出口 IP 展示（橙色 `直` 角标）以及列表行内 `✎` 快捷修改代理弹窗。
- **Chromium 扩展生态（`.crx` / `.zip` MV2 & MV3）**：支持直接上传 `.crx`（解析 CRX2/CRX3 二进制头并保留官方扩展公钥与 32 位 `chrome.runtime.id`）及 `.zip` 扩展，支持 `_locales` 多语言清单解析、按 Chromium 环境独立挂载与跨目录/重启状态持久化。
- **Chromium 登录态轻量备份、跨机恢复与同步**：`include_profiles=True` 覆盖 Chromium 环境的 `Default/Network/Cookies`、SQLite `LocalStorage`/`SessionStorage`、`IndexedDB`、`WebStorage` 与扩展本地存储，自动剔除缓存与锁文件；停止环境时自动保存加密便携 Cookie 快照，支持跨机器恢复水合及环境间 Cookie/存储同步。
- **无痕页面级 MCP 操控与 SDK**：新增私有回环 `DevToolsActivePort` 客户端（硬性禁止 `Runtime.enable` / `Debugger.enable` / `Console.enable`），基于 `Page.createIsolatedWorld` 与 `Input` 可信事件提供标签页管理、`navigate_page`、`snapshot_page`、`click_page`、`fill_page`、`press_key`、`evaluate_page` 与 `screenshot_page` 工具。
- **Chromium 硬件参数面板与全量 IANA 时区**：面板、API、数据库迁移与导入导出（`PROFILE_FORMAT_VERSION = 16`）接入 `chromium_hardware_concurrency` 与 `chromium_device_memory`，扩展时区选项并校验系统全量 IANA 时区。
- **内核补丁 `0030-cdp-stealth`**：根级屏蔽 `--moltskin-hide-webdriver` 下的 `AutomationControlled` 运行态特性与自动化受控提示条，修复跨系统 Windows 画像下 `WEBGL_debug_shaders` 返回 HLSL 着色器源码。

### Changed

- **`asyncio` 高性能流式本地代理桥**：重构 `ProxyBridge` 为单后台事件循环线程，支持高并发 `CONNECT` 隧道、`TCP_NODELAY` 与分块请求体流式转发，上游异常严格返回 `502` 不回退直连。

### Fixed

- **内核补丁 `0029-webgl2-d3d11-and-speech-fix`**：对齐 Windows ANGLE D3D11 FL11_0 WebGL2 限制参数与扩展白名单；修复非跨系统环境下仅设置 `--moltskin-locale` 误触发虚拟 Windows 语音列表的问题。
- **渲染器稳定性**：`chromium/args.gn` 显式设置 `dcheck_always_on = false`，消除 Release 非官方构建在复杂字体/反欺诈站点触发上游 Blink `DCHECK` 导致的页面崩溃。

## 0.8.0-alpha.2 — 2026-11-28

### Fixed

- 虚拟媒体设备标签区分 Windows/macOS/Linux，Linux 不再返回 `FaceTime HD Camera` 等 macOS 名称。
- `AudioContext.outputLatency` 在 `suspended` 状态返回 0，运行后再返回稳定的 `0.016` 秒。
- 固定代理启动参数同时加入 `--webrtc-ip-handling-policy=disable_non_proxied_udp`；实测只加 `--force-...` 时 WebRTC 仍会泄漏 srflx 宿主公网地址，加入后候选列表为空。

## 0.8.0-alpha.1 — 2026-11-27

### Added

- Chromium 内核补丁 `0028-hardware-and-anticorrelation`：`--moltskin-hardware-concurrency` 与 `--moltskin-device-memory` 同步 Navigator、Worker 和 `Device-Memory` Client Hints；`--moltskin-hardware-seed` 按环境生成稳定值。
- Storage Quota 按环境种子选择 256 GiB / 512 GiB / 1 TiB 虚拟磁盘档位，并加入 4 KiB 对齐偏移；同机不同环境不再共享字节级相同的配额。
- Battery 状态统一为插电桌面画像（`charging=true`、`level=1`、`dischargingTime=Infinity`）。
- AudioContext 的 `baseLatency` / `outputLatency` / `destination.maxChannelCount` 使用稳定的 Windows/macOS 桌面画像。
- `enumerateDevices()` 在无权限时仍返回三种标准设备类型；有权限时返回每环境稳定的虚拟麦克风、摄像头、扬声器及设备 ID/分组 ID，避免暴露真实设备列表和 OBS/BlackHole 等虚拟驱动。

## 0.7.0-alpha.2 — 2026-11-27

### Fixed

- `0027` 品牌列表改用官方 `GenerateBrandVersionList` 重新生成，GREASE 品牌、三元素顺序和自定义旧版 Chrome UA 的版本保持一致。
- Windows ANGLE 着色器精度画像修正为浮点 `{127,127,23}`、整数 `{31,30,0}`，避免半精度和越界 `rangeMax`。
- WebGL2 `MAX_VERTEX/FRAGMENT_UNIFORM_COMPONENTS` 改为 `16384`，满足 `COMPONENTS = 4 × VECTORS`。
- WebGPU Apple 预设架构改为真实 Dawn 字符串 `metal-3`；NVIDIA/AMD 按 `rtx 40xx`/`rx 7xxx` 正则选择 `ada-lovelace`/`rdna-3`，并清空宿主 Metal/D3D 驱动描述。

## 0.7.0-alpha.1 — 2026-11-27

### Added

- Chromium 内核补丁 `0027-chrome-brand-and-gpu-profile`：通过 `--moltskin-brand` 输出 `Google Chrome` 品牌、匹配的 `Sec-CH-UA` / `fullVersionList` 版本与 `Chrome/<UA版本>` 产品令牌；自定义 UA 时从 UA 同步主版本，Safari 等非 Chrome UA 不伪造 Chrome 品牌。
- 内部发行构建启用 `proprietary_codecs=true` 与 `ffmpeg_branding="Chrome"`，恢复 H.264/AAC 播放与 `MediaSource.isTypeSupported`，消除自编 Chromium 的媒体能力特征。开源基线可在 `chromium/args.gn` 关闭这两项。
- WebGPU `adapter.info` 的 `vendor` / `architecture` / `device` 可随 WebGL 显卡预设覆盖，避免 WebGL 报 NVIDIA、WebGPU 报 Apple 的矛盾。
- WebGL2 `getParameter` 补齐 `MAX_3D_TEXTURE_SIZE`、`MAX_ARRAY_TEXTURE_LAYERS`、`MAX_SAMPLES`、`MAX_UNIFORM_BUFFER_BINDINGS`、`MAX_COLOR_ATTACHMENTS` 等限制；`ALIASED_LINE_WIDTH_RANGE` / `ALIASED_POINT_SIZE_RANGE` 与 `getShaderPrecisionFormat()` 使用稳定的 Windows ANGLE 画像。

## 0.6.0-alpha.1 — 2026-11-27

### Added

- Chromium 支持带用户名和密码的 HTTP、HTTPS、SOCKS5 代理：每个窗口启动本地回环代理桥，上游认证在主进程完成，密码不进入浏览器命令行；代理失败时不会直连回退。
- 代理检测后自动为空白环境补齐出口时区和网站首选语言，并提供「按代理对齐」入口。
- 代理密码使用本地主密钥加密后写入 SQLite，API、日志和导出不返回明文；备份携带密钥并在恢复时用目标机器密钥重新加密。

### Fixed

- Chromium 内核补丁 `0026-web-font-filter`：字体白名单不再在 CSS 字体列表阶段删除名称，改为只拦截平台字体解析与 `local(...)` 本地字体；远程 `@font-face`（Inter、Roboto、FontAwesome 等）和图标字体恢复正常，同时 `PingFang`、`Helvetica` 等宿主字体仍不可探测。

## 0.5.0-alpha.3 — 2026-11-27

### Added

- Chromium 内核补丁 `0024-canvas-noise-hardening`：Canvas 噪声改为边缘/渐变感知，只扰动文字、路径、不透明抗锯齿、阴影和滤镜像素；纯色块、单像素探针、`putImageData` 区域和纯色 `gl.clear()` 保持原样。`getImageData`、裁剪读取、`toDataURL`、`toBlob`、`OffscreenCanvas` 与 WebGL 导出共享画布绝对坐标和 unpremultiplied 像素，解码后逐像素一致；半透明像素因 PNG 与预乘画布往返会产生舍入差，保持原样。
- Chromium 内核补丁 `0025-audio-noise-hardening`：音频噪声改为与信号幅值成比例的连续微扰，纯静音、前导静音和 `ConstantSourceNode` 直流信号保持精确值；`AnalyserNode` 浮点与字节频域/时域共用同一扰动值，字节读数严格等于浮点读数的量化结果。

### Fixed

- 修复 macOS 上 BGRA 像素读回把 R/B 噪声通道写反的问题。
- 统一 `toDataURL` 与 `toBlob` 的 unpremultiplied 编码路径，避免同一画布出现两套量化结果。
- 修复 WebGL `readPixels` bottom-up 原点与 `toDataURL` top-down 坐标错位的问题。

## 0.5.0-alpha.2 — 2026-11-27

### Security

- 备份恢复先校验压缩包条目：拒绝绝对路径、`..`、反斜杠、加密条目和异常命名，并限制条目数与解压体积，避免恶意备份把文件写到数据目录之外；创建备份时跳过符号链接，避免把数据目录以外的文件带进压缩包。
- 扩展安装与图标读取改用真实路径包含检查，阻止 `../` 和同名前缀目录逃逸；扩展解压增加条目数与解压体积上限，失败时清理半成品目录。
- 数据目录、`profiles`、`run`、`logs`、`selftest` 在启动时收紧为 `0700`，防止同机其他账号读取数据库中的代理凭据和本地 API Token。

## 0.5.0-alpha.1 — 2026-11-26

### Added

- 新增 `platforms/` 平台适配层：macOS/Linux 的路径、进程、时区、单例锁和宿主标签集中管理，Windows 适配器先保留占位。
- 同系统配置优先：窗口目标系统与宿主一致时，保留宿主字体、语音和 WebGL 参数；只有跨系统选择 Windows 画像时才启用字体白名单、Windows 语音和 WebGL 参数画像。Windows/Linux 任务栏与 macOS 菜单栏/Dock 工作区分别计算。社交运营与电商环境建议直接使用与宿主相同的系统画像，避免字体、Emoji 和语音冲突。
- Chromium 内核补丁 `0009-hide-webdriver`：即使通过 Playwright/CDP 启动，`navigator.webdriver` 仍返回 `false`。启动器默认传入 `--moltskin-hide-webdriver`，并登记内核能力。
- Chromium 内核补丁 `0010-screen-metrics`：窗口可选择屏幕尺寸/色深/像素比预设，同步 `screen`、`devicePixelRatio` 和相关媒体查询。
- Chromium 内核补丁 `0011-platform`：窗口可选择运行平台与架构预设，同步 `navigator.platform`、默认 User-Agent、User-Agent Client Hints 高熵值和 HTTP `Sec-CH-UA-*` 请求头。
- Chromium 内核补丁 `0012-webgl-info`：窗口可选择 WebGL 显卡预设，覆盖 `WEBGL_debug_renderer_info` 读取的厂商和型号。
- Chromium 内核补丁 `0013-canvas-noise`：窗口可开启 Canvas 2D 与 WebGL 像素噪声，按环境生成稳定且互不相同的 ±1 颜色噪声，Alpha 保持不变。
- Chromium 内核补丁 `0014-audio-noise`：窗口可开启 AudioContext 指纹噪声，对 OfflineAudioContext 渲染结果和解码音频加入稳定、听感不可闻的样本扰动。
- Chromium 内核补丁 `0015-analyser-noise`：同一音频开关也覆盖 `AnalyserNode` 的浮点/字节频域和时域读数。
- Chromium 内核补丁 `0016-locale`：网站首选语言同时设置渲染进程的 ICU 默认区域，`Intl` 格式化与 `navigator.language` 保持一致。
- Chromium 内核补丁 `0017-speech-voices`：按网站首选语言生成稳定的 Windows 风格语音列表，替换宿主机的 macOS 语音。
- Chromium 内核补丁 `0018-screen-avail`：屏幕预设支持单独设置 `availWidth/availHeight`，产品默认模拟 Windows 任务栏占用。
- Chromium 内核补丁 `0019-font-filter`：Windows 平台预设启用 CSS 字体白名单，隐藏 macOS 专有字体族。
- Chromium 内核补丁 `0020-webgl-params`：Windows 平台预设启用稳定的 WebGL 参数和扩展画像，过滤 ASTC/ETC/PVRTC 等 macOS 常见扩展。
- Chromium 内核补丁 `0021-font-api-filter`：`document.fonts.check()` 和 `FontFace(local(...))` 也遵循字体白名单，堵住 CreepJS 的字体列表检测路径。
- Chromium 内核补丁 `0022-canvas-noise-stealth`：跳过单像素读取探针，保留大区域 Canvas 噪声，同时避免被读数噪声检测器直接标记。
- Chromium 内核补丁 `0023-workbench-toolbar`：工具栏 Moltskin 按钮优先打开当前会话的工作台，已有工作台标签时直接切回；没有会话时回退管理首页。
- macOS Alpha 包的 Chromium 应用图标替换为 Moltskin 变色龙图标。
- Chromium 窗口绑定固定代理时加入 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`，避免 WebRTC 绕过代理使用非代理 UDP。

## 0.4.1 — 2026-11-07

Hardening pass driven by end-to-end testing. 90 checks across four suites
(`tests/test_e2e.py`, `test_edge.py`, `test_runtime.py` + unit tests).

### Fixed

- **无法解绑代理 / 移出分组**：`PATCH` 把 `null` 当成"没传"，在编辑弹窗里选
  「不使用代理」或「未分组」实际不会生效。改用 `exclude_unset` 区分两者。
  代理的用户名密码、分组的 parent_id 同样受益。
- **`require_proxy_ok` 是死设置**：从来没有被读取。现在严格模式会拦下未检测的
  代理；坏代理始终拦截（避免带坏代理启动暴露本机 IP）。
- **环境上限 / 每日打开上限只显示不生效**：现在创建超限返回 409，打开超限返回
  429，错误码 `PROFILE_LIMIT` / `DAILY_LIMIT`。
- **"今日打开"跨时区算错**：本地 0 点直接和 UTC 时间戳比字符串，UTC+8 会漏算。
  改为把本地 0 点换算成 UTC 再比较。
- **定时任务可能重复触发**：用 `last_run_at[:10]`（UTC 日期）判断"今天跑过没"，
  本地凌晨的任务会重复执行整个 10 分钟宽限窗口。改为按本地日期比较。
- **改操作系统不换指纹预设**：`os` 变了但预设还是旧的，UA 与系统对不上。
  现在换系统会自动重新生成预设。
- **运行中导出 Cookie 可能读到旧数据**：只读连接用了 `immutable=1`，会忽略
  WAL。现在优先普通只读，失败才退回。
- **备份临时目录泄漏**：只删了 zip，父目录留在 /tmp。现在随响应一起清理。
- **导入重名静默改名**：现在返回 `renamed` 列表并在提示里说明。

### Tests

- `tests/test_e2e.py` — 全链路 34 项
- `tests/test_edge.py` — 边界与回归 31 项
- `tests/test_runtime.py` — 真实浏览器身份一致、进程回收、调度触发 10 项


## 0.4.0 — 2026-11-06

### Added

- **浏览器内控制台入口** — 每个环境加载一个内置扩展：左侧栏图标、
  工具栏按钮和 `Alt+Shift+M` 都能跳回管理页（图标会出现在浏览器左侧栏）。
- **环境同步** — 把一个环境的 Cookie + localStorage + IndexedDB 覆盖到另一个
  环境，可只同步其中一部分；两个环境都需要关闭。
- **定时任务支持固定间隔** — 除了每天定时，还可以「每 N 分钟」执行，
  新建任务不会立刻触发，从下一个周期开始。
- **备份 / 恢复** — 导出数据库与扩展，可选打包每个环境的登录态；
  恢复前自动把当前数据库留成 `.moltskin.db.bak`。
- 设置页新增「环境内显示控制台按钮」开关。

### Fixed

- runner 被强杀后环境会永远停在「运行中」，卡住并发上限、备份和批量操作：
  新增 15 秒一次的会话回收（`reap_stale`），在列表、统计、启动前也会先校验。
- 新建环境首次打开时左侧栏没有入口：内置扩展会携带管理器地址与水印。


## 0.3.0 — 2026-11-06

The four gaps that mattered most for daily multi-account work.

### Added

- **Cookie 导入 / 导出** — read and write each profile's `cookies.sqlite`
  without launching the browser. Accepts a JSON array, Playwright
  `storage_state`, or Netscape `cookies.txt`; merge or replace; export JSON or
  `cookies.txt`; copy cookies from another profile; clear all.
- **扩展中心** — upload `.xpi` / `.zip`, unpacked into `data/extensions/`,
  assigned per profile and loaded by Camoufox on launch
  (`browser_specific_settings.gecko.id` is injected when missing, otherwise
  Firefox silently drops the add-on).
- **批量进度** — batch open/close now returns a job id and the UI polls
  `/jobs/{id}`, showing per-environment state and failure reasons instead of a
  single toast.
- **定时任务** — daily launch/stop tasks with weekday selection and target
  (all / group / environments), a background scheduler with a 10-minute grace
  window, "run now", enable toggle and last-run result.
- Profile detail now has 扩展 and Cookie sections alongside the fingerprint
  checks.

### API

- `GET|PUT|DELETE /profiles/{id}/cookies`,
  `GET /profiles/{id}/cookies/export?format=json|netscape`,
  `POST /profiles/{id}/cookies/copy-from/{source_id}`.
- `GET|POST /extensions`, `PATCH|DELETE /extensions/{id}`,
  `GET|PUT /profiles/{id}/extensions`.
- `POST /profiles/batch-async`, `GET /jobs`, `GET /jobs/{id}`.
- `GET|POST /schedules`, `PATCH|DELETE /schedules/{id}`,
  `POST /schedules/{id}/run`.
- SDK: cookies / extensions / schedules / jobs helpers.
- MCP: `get_cookies`, `set_cookies`, `copy_cookies`, `list_extensions`,
  `set_profile_extensions`, `list_schedules`, `create_schedule`, `run_schedule`.

### Fixed

- 配置列在 Camoufox 随机字体下出现乱码：混排中文不再使用等宽字体，
  等宽字体链补齐中文回退。
- 窄窗口下表格操作列固定在右侧，工具栏与筛选条件分两行，不再挤压。


## 0.2.0 — 2026-11-06

Management-console pass: the UI now has the density and control surface of a
commercial anti-detect browser.

### Added

- **Pages instead of modals**: 首页 dashboard, 浏览器窗口, 分组管理, 代理 IP,
  操作日志, 设置 — each with its own layout.
- **Home dashboard**: environment / running / today-opened / proxy-health KPIs,
  live running list with inline stop, recent activity feed.
- **Window list**: sortable columns, page-size + jump pagination, column
  visibility, table ⇄ card view, group and tag filters, keyword search with
  field (全部/名称/备注/IP/分组) and operator (包含/不包含/等于).
- **Row menu**: open/close, detail, edit, duplicate, reset fingerprint, delete.
- **Batch bar**: launch, stop, move group, edit tags, export, delete, clear.
- **Batch create**: N environments from one prefix with sequential numbering.
- **Quota strip**: used / total environments, today's opens / daily limit,
  running / concurrency limit.
- **Config column**: fingerprint summary, open count and last-open time.
- **Proxy page**: inline add form, batch check, exit IP with country flag,
  latency, bound-environment count.
- **Groups page**: counts, rename, delete, jump to filtered window list.
- **Logs page**: pagination, action filter, human-readable labels.
- **Settings page**: concurrency, headless, manager tab, environment and daily
  open limits, proxy check URL / interval / requirement, data directory,
  engine versions.

### API

- `GET /api/v1/profiles` gains `sort`, `order`, `field`, `op`, `tag`,
  `opened`/`status` values (`opened`, `unopened`, `stopped`) and
  `group_id=__none__`.
- `GET /api/v1/stats` adds `profiles_opened`, `profiles_crashed`,
  `today_opened`, `profile_limit`, `daily_open_limit`, `groups_total`,
  `tags_total`, `proxies_total`, `proxies_ok`, `proxies_failed`.
- `GET /api/v1/groups` returns `profile_count`.
- `GET /api/v1/proxies` returns `used_by`.
- `GET /api/v1/logs` sets `X-Total-Count`.
- New `GET /api/v1/tags`.
- New `POST /api/v1/profiles/{id}/reset-fingerprint`.
- New settings: `profile_limit`, `daily_open_limit`, `data_dir`.

### Changed

- `profiles.open_count` is tracked and incremented on every launch.
- Version bumped to 0.2.0.

## 0.1.0 — 2026-11-06

First public alpha.

### Added

- Profile create / edit / duplicate / delete with isolated `user_data_dir`.
- Stable fingerprint preset generated once per profile and reused on every launch.
- Fingerprint preview: OS, user agent, platform, CPU cores, screen, WebGL.
- Pre-launch consistency checks: OS/UA, screen, WebGL, proxy, timezone.
- CreepJS self-test with screenshot report.
- Proxy pool with exit IP, country, timezone and latency checks (Camoufox components).
- GeoIP alignment through Camoufox (`geoip=True`).
- Start / stop, persistent cookies, duplicate-launch protection.
- Group, tags, batch launch / stop / delete / move / tag.
- JSON import / export.
- Local REST API with bearer token.
- MCP server with 15 tools.
- Python SDK (`moltskin.client.MoltskinClient`).
- Manager page opened inside the browser on launch.
- Docker image and Compose file.
- Orphan browser cleanup and scheduled proxy health checks.
- Smoke tests and GitHub Actions CI.

### Known limits

- Headful rendering is verified on macOS; Linux is verified through Docker headless.
- No page-level agent control yet (no click / type / extract over MCP).
- No desktop app or auto-update.
- Proxy passwords are stored in the local SQLite database; encryption at rest is planned.
