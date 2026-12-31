/* ---------------- 设置 ---------------- */
let settingsCache = null;
function syncSettingSwitches() {
  document.querySelectorAll(".st-switch[data-bind-select]").forEach((btn) => {
    const sel = $(btn.getAttribute("data-bind-select"));
    if (sel) btn.setAttribute("aria-checked", sel.value === "true" ? "true" : "false");
  });
}
document.addEventListener("click", (ev) => {
  const sw = ev.target && ev.target.closest && ev.target.closest(".st-switch[data-bind-select]");
  if (sw) {
    const sel = $(sw.getAttribute("data-bind-select"));
    if (!sel) return;
    const next = sel.value !== "true";
    sel.value = next ? "true" : "false";
    sw.setAttribute("aria-checked", next ? "true" : "false");
    const aiSecKey = sw.getAttribute("data-ai-sec-key");
    if (aiSecKey) saveAiSecuritySwitch(aiSecKey, next);
    return;
  }
  const modeCard = ev.target && ev.target.closest && ev.target.closest("#sAgentModeCards .ai-mode-card[data-ai-mode]");
  if (modeCard) {
    const val = modeCard.getAttribute("data-ai-mode");
    const sel = $("sAgentDefaultMode");
    if (sel && val) sel.value = val;
    document.querySelectorAll("#sAgentModeCards .ai-mode-card").forEach((c) => {
      const on = c === modeCard;
      c.classList.toggle("active", on);
      c.setAttribute("aria-checked", on ? "true" : "false");
    });
    if (val && typeof agentState === "object") {
      agentState.mode = val;
      if (typeof syncAgentModeUI === "function") syncAgentModeUI();
      api("/agent/config", { method: "PUT", body: JSON.stringify({ mode: val }) }).catch(() => {});
    }
    return;
  }
  const roundsChip = ev.target && ev.target.closest && ev.target.closest("#sAgentRoundsChips [data-ai-rounds]");
  if (roundsChip) {
    const val = roundsChip.getAttribute("data-ai-rounds");
    if (val && typeof window.saveAgentMaxToolRounds === "function") {
      window.saveAgentMaxToolRounds(val);
    }
    return;
  }
  const roundsApply = ev.target && ev.target.closest && ev.target.closest("#sAgentMaxRoundsApply");
  if (roundsApply) {
    const inp = $("sAgentMaxRoundsInput");
    if (inp && typeof window.saveAgentMaxToolRounds === "function") {
      window.saveAgentMaxToolRounds(inp.value);
    }
    return;
  }
  const reasoningChip = ev.target && ev.target.closest && ev.target.closest("#sAgentReasoningChips [data-ai-reasoning]");
  if (reasoningChip) {
    const val = reasoningChip.getAttribute("data-ai-reasoning");
    if (val && typeof window.saveAgentReasoningEffort === "function") {
      window.saveAgentReasoningEffort(val);
    }
    return;
  }
  const eyeBtn = ev.target && ev.target.closest && ev.target.closest("#sDeepseekKeyToggle");
  if (eyeBtn) {
    const inp = $("sDeepseekKey");
    if (inp) inp.type = inp.type === "password" ? "text" : "password";
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && ev.target && ev.target.id === "sAgentMaxRoundsInput") {
    ev.preventDefault();
    if (typeof window.saveAgentMaxToolRounds === "function") {
      window.saveAgentMaxToolRounds(ev.target.value);
    }
  }
});

function syncBgResidentUi(enabled) {
  const on = enabled !== false;
  document.querySelectorAll("#sBgResidentSeg [data-bg-resident]").forEach((btn) => {
    const active = (btn.dataset.bgResident === "true") === on;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-checked", String(active));
  });
}

$("sBgResidentSeg")?.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-bg-resident]");
  if (!btn) return;
  const enabled = btn.dataset.bgResident === "true";
  syncBgResidentUi(enabled);
  try {
    await api("/settings", { method: "PUT", body: JSON.stringify({ background_resident: enabled }) });
    if (settingsCache) settingsCache.background_resident = enabled;
    toast(enabled
      ? "已开启常态驻留后台（关闭面板后保留菜单栏与定时服务）"
      : "已关闭常态驻留（关闭面板且无运行窗口时自动彻底退出并清理后台进程）");
  } catch (err) {
    toast(err.message || "保存失败", true);
  }
});

function syncQuitOnCloseUi(enabled) {
  const on = enabled !== false;
  document.querySelectorAll("#sQuitOnCloseSeg [data-quit-on-close]").forEach((btn) => {
    const active = (btn.dataset.quitOnClose === "true") === on;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-checked", String(active));
  });
}

$("sQuitOnCloseSeg")?.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-quit-on-close]");
  if (!btn) return;
  const enabled = btn.dataset.quitOnClose === "true";
  syncQuitOnCloseUi(enabled);
  try {
    await api("/settings", { method: "PUT", body: JSON.stringify({ quit_on_last_window_close: enabled }) });
    if (settingsCache) settingsCache.quit_on_last_window_close = enabled;
    toast(enabled
      ? "已开启关闭最后窗口自动退出环境进程"
      : "已改为保留后台进程（macOS 原生行为，需 Cmd+Q 或面板停止）");
  } catch (err) {
    toast(err.message || "保存失败", true);
  }
});

async function loadSettings() {
  try {
    const [s, engine] = await Promise.all([api("/settings"), api("/engine")]);
    state.engine = engine;
    settingsCache = s;
    $("sMax").value = s.max_concurrent;
    $("sHeadless").value = String(s.headless);
    $("sManager").value = String(s.open_manager_on_launch);
    syncBgResidentUi(s.background_resident !== false);
    syncQuitOnCloseUi(s.quit_on_last_window_close !== false);
    $("sProfileLimit").value = s.profile_limit ?? 200;
    $("sDailyLimit").value = s.daily_open_limit ?? 20000;
    $("sProxyUrl").value = s.proxy_check_url;
    $("sProxyHealth").value = s.proxy_health_check_minutes ?? 30;
    $("sRequireProxy").value = String(s.require_proxy_ok ?? false);
    if ($("sDirectIpProbe")) $("sDirectIpProbe").value = String(s.direct_ip_probe_enabled !== false);
    if ($("sProxyExternalIntel")) $("sProxyExternalIntel").value = String(Boolean(s.proxy_external_intel_enabled));
    state.directIpProbeEnabled = s.direct_ip_probe_enabled !== false;
    if ($("sProxyRelayMode")) $("sProxyRelayMode").value = s.proxy_relay_mode || "auto";
    if ($("sProxyRelayUrl")) $("sProxyRelayUrl").value = s.proxy_relay_url || "";
    syncProxyRelayStatusUi(s.system_proxy_url || null, null, s);
    $("sPortScan").value = String(s.port_scan_protection ?? true);
    $("sPortScanAllow").value = s.port_scan_allowlist ?? "";
    if ($("sAiBlockSecretRoutes")) $("sAiBlockSecretRoutes").value = String(s.ai_block_external_secret_routes !== false);
    if ($("sAiRedactPageSecrets")) $("sAiRedactPageSecrets").value = String(s.ai_redact_page_secrets !== false);
    if ($("sAiProtectDefaultBrowser")) $("sAiProtectDefaultBrowser").value = String(Boolean(s.ai_protect_default_browser));
    _aiBlockedProfileIds = new Set(Array.isArray(s.ai_blocked_profile_ids) ? s.ai_blocked_profile_ids : []);
    if ($("sWidevineMode")) $("sWidevineMode").value = s.widevine_cdm_mode || "off";
    if ($("sWidevinePath")) $("sWidevinePath").value = s.widevine_cdm_path || "";
    syncWidevineUi(s.widevine_status || null, Boolean(s.widevine_auto_migrated_notice));
    $("dataDir").textContent = s.data_dir || "data/";
    syncSettingSwitches();
    renderEngine(engine);
    hydrateProfileDefaultsForm(s.profile_defaults || {}, engine);
    loadUpdateStatus();
    loadKernels();
    loadAgentSkills();
    renderAiSecurityProfiles();
    loadAiScopedTokens(true);
    loadBitbrowserCompatStatus();
    loadAdspowerCompatStatus();
    loadNativeTranslateSettings();
  } catch (err) {
    toast(err.message, true);
  }
}

function syncNativeTranslateUi(cfg) {
  if (!cfg) return;
  const enabled = cfg.enabled !== false;
  document.querySelectorAll("#sNativeTrEnabledSeg [data-native-tr-enabled]").forEach((btn) => {
    const active = (btn.dataset.nativeTrEnabled === "true") === enabled;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-checked", String(active));
  });
  if ($("sNativeTrEngine") && cfg.engine) $("sNativeTrEngine").value = cfg.engine;
  if ($("sNativeTrTarget") && cfg.target_lang) $("sNativeTrTarget").value = cfg.target_lang;
  const mode = cfg.display_mode || "replace";
  document.querySelectorAll("#sNativeTrModeSeg [data-native-tr-mode]").forEach((btn) => {
    const active = btn.dataset.nativeTrMode === mode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-checked", String(active));
  });
  if ($("sNativeTrCacheDesc")) {
    $("sNativeTrCacheDesc").textContent = `本地已缓存 ${Number(cfg.cache_entries || 0)} 条译文（相同文本直接秒出）`;
  }
}

async function loadNativeTranslateSettings() {
  try {
    const cfg = await api("/translate/config");
    syncNativeTranslateUi(cfg);
  } catch (_) {}
}

async function saveNativeTranslatePatch(patch, okMsg) {
  try {
    const cfg = await api("/translate/config", { method: "PUT", body: JSON.stringify(patch) });
    syncNativeTranslateUi(cfg);
    if (okMsg) toast(okMsg);
  } catch (err) {
    toast(err.message || "翻译设置保存失败", true);
  }
}

$("sNativeTrEnabledSeg")?.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-native-tr-enabled]");
  if (!btn) return;
  const enabled = btn.dataset.nativeTrEnabled === "true";
  saveNativeTranslatePatch(
    { enabled },
    enabled ? "已开启 Chrome 原生整页翻译（新启动窗口生效）" : "已关闭 Chrome 原生整页翻译"
  );
});

$("sNativeTrEngine")?.addEventListener("change", (e) => {
  saveNativeTranslatePatch({ engine: e.target.value }, "翻译引擎已更新");
});

$("sNativeTrTarget")?.addEventListener("change", (e) => {
  saveNativeTranslatePatch({ target_lang: e.target.value }, "默认目标翻译语言已更新");
});

$("sNativeTrModeSeg")?.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-native-tr-mode]");
  if (!btn) return;
  const display_mode = btn.dataset.nativeTrMode;
  saveNativeTranslatePatch(
    { display_mode },
    display_mode === "bilingual" ? "已切换为双语对照模式（刷新或重译生效）" : "已切换为 Chrome 原生替换模式"
  );
});

$("sNativeTrTestBtn")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "测试中…";
  try {
    const res = await api("/translate/test", {
      method: "POST",
      body: JSON.stringify({
        engine: $("sNativeTrEngine")?.value || "auto",
        target_lang: $("sNativeTrTarget")?.value || "zh-CN",
      }),
    });
    if ($("sNativeTrCacheDesc")) {
      $("sNativeTrCacheDesc").textContent = `✓ [${res.engine}] ${res.translated}`;
    }
    toast(`翻译连通正常（${res.engine}）：${res.translated}`);
  } catch (err) {
    if ($("sNativeTrCacheDesc")) $("sNativeTrCacheDesc").textContent = `✕ ${err.message}`;
    toast(err.message || "翻译测试失败", true);
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
});

$("sNativeTrClearBtn")?.addEventListener("click", async () => {
  try {
    const res = await api("/translate/clear-cache", { method: "POST" });
    if ($("sNativeTrCacheDesc")) {
      $("sNativeTrCacheDesc").textContent = `本地已缓存 ${Number(res.cache_entries || 0)} 条译文`;
    }
    toast(`已清空 ${Number(res.cleared || 0)} 条翻译缓存`);
  } catch (err) {
    toast(err.message || "清空缓存失败", true);
  }
});


function renderEngine(engine) {
  $("sManagerHint").textContent = engine.dashboard_startup_available === false ? "本机已禁用启动时打开本地页面。" :
    "选择「沿用默认设置」并开启此项后，" + (engine.chromium?.supports_session_workbench ?
      "有头 Chromium 的首个标签页显示当前环境的工作台，无头 Chromium 打开空白页。" : "Chromium 默认打开空白页。");
  if ($("batchMask").open) {
    setEngineFields("b");
    renderStartupHint("b");
  }
  if (editor.classList.contains("show")) {
    setEngineFields("f");
    renderEditorSettings();
  }
  const card = $("engineCard");
  const chromium = engine.chromium;
  const version = chromium?.version || (chromium?.available ? "需选择版本" : "未就绪");
  const hostText = [chromium?.host_os, chromium?.host_arch].filter(Boolean).join(" · ") || "本机";
  const shortHost = [String(chromium?.host_os || "").split(" ")[0], chromium?.host_arch].filter(Boolean).join(" · ") || "本机";
  card.innerHTML = `<div class="engine-row"><strong>内核</strong><small>${esc(version)}</small></div>
    <div class="engine-row"><strong>宿主</strong><small>${esc(shortHost)}</small></div>`;
  const installedHtml = (chromium?.installed_versions || []).map((b) => esc(b.version)).join("<br>") || "—";
  $("enginePanel").innerHTML = `
    <div class="st-stat-grid">
      <div class="st-stat"><span class="st-stat-label">Moltskin Chromium 默认版本</span><span class="st-stat-val mono">${esc(version)}</span>
        ${!chromium?.available && chromium?.message ? `<span class="hint">${esc(chromium.message)}</span>` : ""}</div>
      <div class="st-stat"><span class="st-stat-label">本机运行环境</span><span class="st-stat-val mono">${esc(hostText)}</span></div>
      <div class="st-stat"><span class="st-stat-label">已安装的 Chromium 内核</span><span class="st-stat-val mono">${installedHtml}</span></div>
    </div>`;
}

function hydrateProfileDefaultsForm(pd, engine) {
  const info = engine?.chromium || {};
  const fill = (id, list, emptyLabel, labelFn = (v) => v) => {
    const el = $(id);
    if (!el) return;
    const opts = [["", emptyLabel], ...(list || []).map((v) => [v, labelFn(v)])];
    el.innerHTML = opts.map(([val, lbl]) => `<option value="${esc(val)}">${esc(lbl)}</option>`).join("");
  };
  fill("pdBrowserLanguage", info.browser_languages, "自动按 IP 匹配", (v) => (typeof regionLabel === "function" ? regionLabel(v) : v));
  fill("pdBrowserTimezone", info.browser_timezones, "自动按 IP 匹配", (v) => (typeof regionLabel === "function" ? regionLabel(v) : v));
  fill("pdPlatform", info.chromium_platform_presets, "跟随本机系统", (v) => (typeof regionLabel === "function" ? regionLabel(v) : v));
  fill("pdWindowSize", info.browser_window_sizes, "浏览器默认");
  fill("pdScreen", info.chromium_screen_presets, "跟随系统", (v) => (typeof regionLabel === "function" ? regionLabel(v) : v));
  fill("pdWebgl", info.chromium_webgl_presets, "跟随系统", (v) => (typeof webglLabel === "function" ? webglLabel(v) : v.split("|")[0]));

  const d = pd || {};
  if ($("pdLangMode")) $("pdLangMode").value = d.language_mode || "auto_ip";
  if ($("pdBrowserLanguage")) $("pdBrowserLanguage").value = d.browser_language || "";
  if ($("pdBrowserTimezone")) $("pdBrowserTimezone").value = d.browser_timezone || "";
  if ($("pdStartupPage")) $("pdStartupPage").value = d.startup_page || "default";
  if ($("pdStartupUrls")) $("pdStartupUrls").value = Array.isArray(d.startup_urls) ? d.startup_urls.join("\n") : "";
  if ($("pdHardwareMode")) $("pdHardwareMode").value = d.hardware_mode || "random_auto";
  if ($("pdPlatform")) $("pdPlatform").value = d.chromium_platform || "";
  if ($("pdWindowSize")) $("pdWindowSize").value = d.browser_window_size || "";
  if ($("pdScreen")) $("pdScreen").value = d.chromium_screen || "";
  if ($("pdWebgl")) $("pdWebgl").value = d.chromium_webgl || "";
  if ($("pdWebrtc")) $("pdWebrtc").value = d.webrtc_policy || "standard";
  if ($("pdGeolocation")) $("pdGeolocation").value = d.geolocation || "standard";
  if ($("pdLocalFonts")) $("pdLocalFonts").value = d.local_fonts || "restricted";
  if ($("pdUserAgent")) $("pdUserAgent").value = d.chromium_user_agent || "";
  if ($("pdBlockImages")) $("pdBlockImages").checked = Boolean(d.block_images);
  if ($("pdMuteAudio")) $("pdMuteAudio").checked = Boolean(d.chromium_mute_audio);
  if ($("pdCanvasNoise")) $("pdCanvasNoise").checked = Boolean(d.chromium_canvas_noise);
  if ($("pdAudioNoise")) $("pdAudioNoise").checked = Boolean(d.chromium_audio_noise);
  if ($("pdShowBookmarkBar")) $("pdShowBookmarkBar").checked = d.show_bookmark_bar !== false;
  syncProfileDefaultsLangState();
  syncProfileDefaultsHardwareState();
  syncProfileDefaultsNoiseTierUi();
}

function syncProfileDefaultsNoiseTierUi() {
  const bar = $("pdNoiseTierBar");
  if (!bar) return;
  const c = Boolean($("pdCanvasNoise")?.checked);
  const a = Boolean($("pdAudioNoise")?.checked);
  const mode = (!c && !a) ? "stealth" : (c && a) ? "isolation" : "custom";
  for (const btn of bar.querySelectorAll("[data-pd-noise-tier]")) {
    const active = btn.dataset.pdNoiseTier === mode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  }
}

$("pdNoiseTierBar")?.querySelectorAll("[data-pd-noise-tier]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const enable = btn.dataset.pdNoiseTier === "isolation";
    if ($("pdCanvasNoise")) $("pdCanvasNoise").checked = enable;
    if ($("pdAudioNoise")) $("pdAudioNoise").checked = enable;
    syncProfileDefaultsNoiseTierUi();
  });
});
$("pdCanvasNoise")?.addEventListener("change", syncProfileDefaultsNoiseTierUi);
$("pdAudioNoise")?.addEventListener("change", syncProfileDefaultsNoiseTierUi);

function syncProfileDefaultsLangState() {
  const mode = $("pdLangMode")?.value || "auto_ip";
  if ($("pdBrowserLanguage")) $("pdBrowserLanguage").disabled = mode !== "fixed";
}

function syncProfileDefaultsCrossOsWarn() {
  if (typeof updateCrossOsBanner !== "function") return;
  const mode = $("pdHardwareMode")?.value || "random_auto";
  let targetFamily = "";
  if (mode === "random_macos") targetFamily = "macos";
  else if (mode === "random_windows") targetFamily = "windows";
  else if (mode === "manual") {
    targetFamily = typeof platformOsFamily === "function"
      ? platformOsFamily($("pdPlatform")?.value || "")
      : "";
  }
  updateCrossOsBanner("pdCrossOsWarn", "pdCrossOsRoute", targetFamily);
}

function syncProfileDefaultsHardwareState() {
  const mode = $("pdHardwareMode")?.value || "random_auto";
  const isRandom = mode !== "manual";
  for (const id of ["pdPlatform", "pdWindowSize", "pdScreen", "pdWebgl"]) {
    const el = $(id);
    if (!el) continue;
    el.disabled = isRandom;
    if (isRandom) el.value = "";
  }
  syncProfileDefaultsCrossOsWarn();
}

function collectProfileDefaultsForm() {
  const rawUrls = ($("pdStartupUrls")?.value || "")
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  let startupPage = $("pdStartupPage")?.value || "default";
  if (rawUrls.length && startupPage === "default") startupPage = "custom";
  const hwMode = $("pdHardwareMode")?.value || "random_auto";
  const isManualHw = hwMode === "manual";
  return {
    language_mode: $("pdLangMode")?.value || "auto_ip",
    browser_language: ($("pdLangMode")?.value === "fixed") ? ($("pdBrowserLanguage")?.value || "") : "",
    browser_timezone: $("pdBrowserTimezone")?.value || "",
    startup_page: startupPage,
    startup_urls: rawUrls,
    hardware_mode: hwMode,
    chromium_platform: isManualHw ? ($("pdPlatform")?.value || "") : "",
    chromium_user_agent: ($("pdUserAgent")?.value || "").trim(),
    browser_window_size: isManualHw ? ($("pdWindowSize")?.value || "") : "",
    chromium_screen: isManualHw ? ($("pdScreen")?.value || "") : "",
    chromium_webgl: isManualHw ? ($("pdWebgl")?.value || "") : "",
    webrtc_policy: $("pdWebrtc")?.value || "standard",
    geolocation: $("pdGeolocation")?.value || "standard",
    local_fonts: $("pdLocalFonts")?.value || "restricted",
    block_images: Boolean($("pdBlockImages")?.checked),
    chromium_mute_audio: Boolean($("pdMuteAudio")?.checked),
    chromium_canvas_noise: Boolean($("pdCanvasNoise")?.checked),
    chromium_audio_noise: Boolean($("pdAudioNoise")?.checked),
    show_bookmark_bar: Boolean($("pdShowBookmarkBar") ? $("pdShowBookmarkBar").checked : true),
  };
}

$("pdLangMode")?.addEventListener("change", syncProfileDefaultsLangState);
$("pdHardwareMode")?.addEventListener("change", syncProfileDefaultsHardwareState);
$("pdPlatform")?.addEventListener("change", syncProfileDefaultsCrossOsWarn);
$("pdStartupUrls")?.addEventListener("input", () => {
  if (($("pdStartupUrls").value || "").trim() && $("pdStartupPage")?.value === "default") {
    $("pdStartupPage").value = "custom";
  }
});

$("pdSaveBtn")?.addEventListener("click", async () => {
  const btn = $("pdSaveBtn");
  btn.disabled = true;
  try {
    const res = await api("/settings", {
      method: "PUT",
      body: JSON.stringify({ profile_defaults: collectProfileDefaultsForm() }),
    });
    settingsCache = res;
    hydrateProfileDefaultsForm(res.profile_defaults || {}, state.engine);
    toast("新建环境全局偏好模板已保存，后续新建窗口将自动应用");
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

$("pdApplyNoiseAllBtn")?.addEventListener("click", async () => {
  const btn = $("pdApplyNoiseAllBtn");
  const c = Boolean($("pdCanvasNoise")?.checked);
  const a = Boolean($("pdAudioNoise")?.checked);
  const tierText = (!c && !a)
    ? "高敏风控（无噪声）"
    : (c && a)
      ? "多号强隔离（开噪声）"
      : `自定义噪声（Canvas: ${c ? "开" : "关"} / Audio: ${a ? "开" : "关"}）`;
  const ok = await askConfirm({
    title: "批量切换指纹噪声档位",
    text: `确定将当前选定的 <b>${tierText}</b> 同步应用到<b>全部存量窗口</b>（并保存为今后新建窗口默认值）？<br><span class="muted">各环境的 Cookie、登录态、硬件画像与代理配置将 100% 保留；正在运行中的窗口将在下次重启后生效。</span>`,
    okText: "立即同步应用",
  });
  if (!ok) return;
  btn.disabled = true;
  try {
    const savedSettings = await api("/settings", {
      method: "PUT",
      body: JSON.stringify({ profile_defaults: collectProfileDefaultsForm() }),
    });
    settingsCache = savedSettings;
    hydrateProfileDefaultsForm(savedSettings.profile_defaults || {}, state.engine);
    const batchPayload = (!c && !a)
      ? { action: "noise", ids: ["*"], apply_all: true, noise_mode: "stealth" }
      : (c && a)
        ? { action: "noise", ids: ["*"], apply_all: true, noise_mode: "isolation" }
        : { action: "noise", ids: ["*"], apply_all: true, chromium_canvas_noise: c, chromium_audio_noise: a };
    const res = await api("/profiles/batch", {
      method: "POST",
      body: JSON.stringify(batchPayload),
    });
    if (typeof refresh === "function") await refresh({ silent: true });
    const runSuffix = Number(res?.running_affected || 0) > 0
      ? `（其中 ${res.running_affected} 个运行中窗口将在下次重启后生效）`
      : "";
    toast(`已将全部 ${res?.ok || 0} 个存量环境同步为「${tierText}」${runSuffix}`);
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

$("pdResetBtn")?.addEventListener("click", async () => {
  const btn = $("pdResetBtn");
  btn.disabled = true;
  try {
    const res = await api("/settings", {
      method: "PUT",
      body: JSON.stringify({
        profile_defaults: {
          language_mode: "auto_ip",
          browser_language: "",
          browser_timezone: "",
          startup_page: "default",
          startup_urls: [],
          hardware_mode: "random_auto",
          chromium_platform: "",
          chromium_user_agent: "",
          browser_window_size: "",
          chromium_screen: "",
          chromium_webgl: "",
          webrtc_policy: "standard",
          geolocation: "standard",
          local_fonts: "restricted",
          block_images: false,
          chromium_mute_audio: false,
          chromium_canvas_noise: false,
          chromium_audio_noise: false,
          show_bookmark_bar: true,
        },
      }),
    });
    settingsCache = res;
    hydrateProfileDefaultsForm(res.profile_defaults || {}, state.engine);
    toast("已恢复出厂默认偏好（同系统随机硬件 · 字体受限 · 高敏风控无噪声 · 按 IP 匹配语言）");
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});

function syncWidevineUi(st, migratedNotice = false) {
  const modeEl = $("sWidevineMode");
  const pathRow = $("sWidevinePathRow");
  const statusEl = $("sWidevineStatus");
  const mode = (modeEl ? modeEl.value : (st && st.mode)) || "off";
  if (pathRow) pathRow.style.display = mode === "custom" ? "" : "none";
  if (!statusEl) return;
  statusEl.textContent = "";
  const setStatus = (label, suffix, color) => {
    const a = document.createElement("span");
    a.textContent = label;
    statusEl.appendChild(a);
    if (suffix) {
      const b = document.createElement("span");
      b.textContent = suffix;
      statusEl.appendChild(b);
    }
    statusEl.style.color = color || "";
  };
  if (st && st.env_override) {
    const ver = st.detected && st.version ? ` · ${st.version}` : "";
    if (st.reason === "disabled") {
      setStatus("当前状态：已由环境变量 MOLTSKIN_WIDEVINE_CDM_PATH 禁用（覆盖设置页）", "", "var(--warn, #b45309)");
    } else if (st.ready) {
      setStatus("当前状态：已由环境变量 MOLTSKIN_WIDEVINE_CDM_PATH 接管（覆盖设置页）", ver, "var(--accent, #0f766e)");
    } else if (st.reason === "kernel_unsupported") {
      setStatus("当前状态：环境变量已配置，但当前内核暂不支持外部 Widevine CDM 加载", ver, "var(--warn, #b45309)");
    } else {
      setStatus("当前状态：环境变量 MOLTSKIN_WIDEVINE_CDM_PATH 指向的目录无效", "", "var(--warn, #b45309)");
    }
    return;
  }
  if (!st || mode === "off") {
    if (mode === "off") {
      if (migratedNotice) {
        setStatus("当前状态：已随新版本自动切换为关闭（避免触发风控检测）；如需播放 DRM 视频可随时切回「自动复用本机」", "", "var(--accent, #0f766e)");
      } else {
        setStatus("当前状态：已关闭（推荐，避免风控检测）", "", "");
      }
    }
    return;
  }
  if (st.mode && mode !== st.mode) {
    setStatus("当前状态：模式已更改，点击保存后刷新检测状态", "", "");
    return;
  }
  const srcVer = st.detected ? `${st.source || "Widevine"} ${st.version || ""}`.trim() : "";
  if (st.ready) {
    setStatus("当前状态：已就绪", srcVer ? ` · ${srcVer}` : "", "var(--accent, #0f766e)");
  } else if (st.reason === "kernel_unsupported") {
    setStatus("当前状态：当前内核暂不支持外部 Widevine CDM 加载", srcVer ? ` · ${srcVer}` : "", "var(--warn, #b45309)");
  } else if (st.reason === "invalid_custom_path") {
    setStatus("当前状态：请填写有效的 WidevineCdm 目录", "", "var(--warn, #b45309)");
  } else {
    setStatus("当前状态：未检测到本机 Chrome / Edge / Brave 的 Widevine CDM", "", "");
  }
}

if ($("sWidevineMode")) {
  $("sWidevineMode").addEventListener("change", () => syncWidevineUi(settingsCache?.widevine_status || null));
}

function syncProxyRelayStatusUi(systemProxyUrl, probeResult = null, settingsObj = null) {
  const el = $("sProxyRelayStatus");
  const cfg = settingsObj || settingsCache || {};
  const customUrl = String(
    ($("sProxyRelayUrl") ? $("sProxyRelayUrl").value : cfg.proxy_relay_url) || "",
  ).trim();
  const mode = String(
    ($("sProxyRelayMode") ? $("sProxyRelayMode").value : cfg.proxy_relay_mode) || "auto",
  );
  if (typeof renderProxyPreproxyBar === "function" && settingsObj) {
    renderProxyPreproxyBar({
      relay_mode: settingsObj.proxy_relay_mode || "auto",
      relay_source: settingsObj.proxy_relay_source || (settingsObj.proxy_relay_url ? "custom" : (systemProxyUrl ? "system" : "none")),
      custom_relay_url: settingsObj.proxy_relay_url || "",
      has_custom_relay_auth: Boolean(settingsObj.has_proxy_relay_auth),
      system_proxy_url: systemProxyUrl || null,
      effective_relay_url: settingsObj.effective_relay_url || settingsObj.proxy_relay_url || systemProxyUrl || null,
      configured: Boolean(settingsObj.effective_relay_url || settingsObj.proxy_relay_url || systemProxyUrl),
    });
  }
  if (!el) return;
  const setText = (text, color = "") => {
    el.textContent = text;
    el.style.color = color;
  };
  if (probeResult) {
    if (!probeResult.configured) {
      setText(probeResult.error || "未配置自定义前置代理，且未检测到本机系统代理", "var(--warn, #b45309)");
      return;
    }
    const target = probeResult.relay_url || probeResult.system_proxy || "";
    const srcLabel = probeResult.relay_source === "custom" ? "自定义前置代理" : "系统代理";
    if (probeResult.status === "ok" || probeResult.status === "slow") {
      const geo = [countryNameZh(probeResult.country), probeResult.city].filter(Boolean).join(" · ");
      const ms = probeResult.latency_ms != null ? ` · ${probeResult.latency_ms}ms` : "";
      setText(
        `${srcLabel}可用：${target} → ${probeResult.exit_ip || ""}${geo ? "（" + geo + "）" : ""}${ms}`,
        "var(--ok, #059669)",
      );
      return;
    }
    setText(
      `${srcLabel}不可用：${target}（${probeResult.error || "连接失败"}）`,
      "var(--danger, #dc2626)",
    );
    return;
  }
  if (mode === "off") {
    setText("已关闭前置代理中转（所有目标代理均直接连接）", "");
    return;
  }
  if (customUrl) {
    setText(`当前使用自定义前置代理：${customUrl}（无需开启系统代理或 TUN）`, "var(--ok, #059669)");
  } else if (systemProxyUrl) {
    setText(`当前自动跟随本机系统代理：${systemProxyUrl}`, "var(--ok, #059669)");
  } else {
    setText("未检测到系统代理；可在上方直接填写本机代理端口（如 127.0.0.1:7897）或点击扫描", "");
  }
}

if ($("sDetectPreproxyBtn")) {
  $("sDetectPreproxyBtn").addEventListener("click", async () => {
    const btn = $("sDetectPreproxyBtn");
    const box = $("sDetectedPreproxyChips");
    btn.disabled = true;
    btn.textContent = "扫描中…";
    try {
      const res = await api("/network/preproxy/detect");
      const list = Array.isArray(res?.candidates) ? res.candidates : [];
      if (!box) return;
      if (!list.length) {
        box.hidden = true;
        box.replaceChildren();
        toast("未探测到运行中的本机代理端口，请先启动 Clash / Surge / v2rayN", true);
        return;
      }
      box.hidden = false;
      box.innerHTML = list.map((c) => (
        `<button type="button" class="preproxy-chip" data-fill-preproxy="${esc(c.url)}"><code>${esc(c.url)}</code><span>${esc(c.label)}</span></button>`
      )).join("");
      toast(`发现 ${list.length} 个本机代理端口，点击即可填入`);
    } catch (err) {
      toast(err.message || "扫描失败", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "扫描本机端口";
    }
  });
}

if ($("sDetectedPreproxyChips")) {
  $("sDetectedPreproxyChips").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-fill-preproxy]");
    if (!chip || !$("sProxyRelayUrl")) return;
    $("sProxyRelayUrl").value = chip.dataset.fillPreproxy || "";
    syncProxyRelayStatusUi(settingsCache?.system_proxy_url || null);
    toast(`已填入前置代理：${chip.dataset.fillPreproxy}`);
  });
}

if ($("sCheckSystemProxyBtn")) {
  $("sCheckSystemProxyBtn").addEventListener("click", async () => {
    const btn = $("sCheckSystemProxyBtn");
    btn.disabled = true;
    btn.textContent = "检测中…";
    try {
      const inputUrl = $("sProxyRelayUrl") ? $("sProxyRelayUrl").value.trim() : "";
      const res = await checkProxyApi("/proxies/preproxy/probe", {
        method: "POST",
        body: JSON.stringify({ relay_url: inputUrl || null }),
      });
      syncProxyRelayStatusUi(settingsCache?.system_proxy_url || null, res);
      if (res?.status === "ok" || res?.status === "slow") {
        toast(`前置代理可用：${res.exit_ip || res.relay_url}`);
      } else {
        toast(res?.error || "前置代理不可用", true);
      }
    } catch (err) {
      toast(err.message || "检测失败", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "检测前置代理";
    }
  });
}

$("saveSettings").onclick = async () => {
  const btn = $("saveSettings");
  btn.disabled = true;
  try {
    const saved = await api("/settings", { method: "PUT", body: JSON.stringify({
      max_concurrent: Number($("sMax").value),
      headless: $("sHeadless").value === "true",
      open_manager_on_launch: $("sManager").value === "true",
      profile_limit: Number($("sProfileLimit").value),
      daily_open_limit: Number($("sDailyLimit").value),
      proxy_check_url: $("sProxyUrl").value.trim(),
      proxy_health_check_minutes: Number($("sProxyHealth").value) || 0,
      require_proxy_ok: $("sRequireProxy").value === "true",
      direct_ip_probe_enabled: $("sDirectIpProbe") ? $("sDirectIpProbe").value === "true" : true,
      proxy_external_intel_enabled: $("sProxyExternalIntel") ? $("sProxyExternalIntel").value === "true" : false,
      proxy_relay_mode: $("sProxyRelayMode") ? $("sProxyRelayMode").value : "auto",
      proxy_relay_url: $("sProxyRelayUrl") ? $("sProxyRelayUrl").value.trim() : "",
      port_scan_protection: $("sPortScan").value === "true",
      port_scan_allowlist: $("sPortScanAllow").value.trim(),
      ai_block_external_secret_routes: $("sAiBlockSecretRoutes") ? $("sAiBlockSecretRoutes").value === "true" : true,
      ai_redact_page_secrets: $("sAiRedactPageSecrets") ? $("sAiRedactPageSecrets").value === "true" : true,
      ai_protect_default_browser: $("sAiProtectDefaultBrowser") ? $("sAiProtectDefaultBrowser").value === "true" : false,
      ai_blocked_profile_ids: Array.from(_aiBlockedProfileIds),
      widevine_cdm_mode: $("sWidevineMode") ? $("sWidevineMode").value : "off",
      widevine_cdm_path: $("sWidevinePath") ? $("sWidevinePath").value.trim() : "",
      profile_defaults: collectProfileDefaultsForm(),
    })});
    if (saved) {
      settingsCache = saved;
      if (saved.widevine_status) syncWidevineUi(saved.widevine_status, Boolean(saved.widevine_auto_migrated_notice));
      if ($("sProxyRelayUrl")) $("sProxyRelayUrl").value = saved.proxy_relay_url || "";
      syncProxyRelayStatusUi(saved.system_proxy_url || null, null, saved);
    }
    const directProbeOn = $("sDirectIpProbe") ? $("sDirectIpProbe").value === "true" : true;
    state.directIpProbeEnabled = directProbeOn;
    if (!directProbeOn) {
      state.directIp = null;
      if (typeof renderDirectIpHints === "function") renderDirectIpHints();
    } else {
      if (typeof probeSystemNetworkSilently === "function") probeSystemNetworkSilently().catch(() => {});
    }
    toast("已保存");
    await refresh();
  } catch (err) { toast(err.message, true); }
  finally { btn.disabled = false; }
};

/* ---------------- 备份 / 恢复 ---------------- */
$("backupBtn").onclick = async () => {
  const includeProfiles = $("backupProfiles").checked;
  const btn = $("backupBtn");
  btn.disabled = true;
  btn.textContent = "打包中…";
  try {
    const res = await fetch(`/api/v1/backup?include_profiles=${includeProfiles ? "true" : "false"}`, {
      headers: { Authorization: "Bearer " + TOKEN },
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body?.error?.message || "导出失败");
    }
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `moltskin-backup-${new Date().toISOString().slice(0, 10)}.zip`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast("备份已下载");
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "导出备份";
  }
};

$("restoreBtn").onclick = () => $("restoreFile").click();

$("restoreFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const ok = await askConfirm({
    title: "恢复备份",
    text: "恢复会用备份里的数据库替换当前数据，当前数据库会自动留一份 <b>.bak</b>。<br>确定继续？",
    okText: "恢复", danger: true,
  });
  if (!ok) return;
  const form = new FormData();
  form.append("file", file);
  try {
    const res = await fetch("/api/v1/backup/restore", {
      method: "POST",
      headers: { Authorization: "Bearer " + TOKEN },
      body: form,
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body?.error?.message || "恢复失败");
    toast(`已恢复：${body.data.manifest?.profiles?.length ?? 0} 个环境配置`);
    await refresh();
    go("windows");
  } catch (err) {
    toast(err.message, true);
  }
});


/* ---------------- BitBrowser Local API 兼容模式 ---------------- */
/* ---------------- 设置分类标签页 ---------------- */
const SETTINGS_TABS = ["general", "defaults", "network", "kernel", "ai", "team", "data", "usage"];
let _activeSettingsCat = "general";

function _ensureSettingsPanelMeta(panel) {
  if (!panel || panel.nodeType !== 1) return "general";
  if (!panel.dataset.stCat) {
    const headText = panel.querySelector(".panel-head")?.textContent || "";
    const probe = `${panel.id || ""} ${headText}`;
    let inferred = "";
    if (/ai|agent|skill|mcp|llm|model/i.test(probe)) inferred = "ai";
    else if (/proxy|network|dns|webrtc|port|compat/i.test(probe)) inferred = "network";
    else if (/kernel|chromium|engine/i.test(probe)) inferred = "kernel";
    else if (/team|sync|member/i.test(probe)) inferred = "team";
    else if (/backup|export|import|data/i.test(probe)) inferred = "data";
    else if (/usage|token|quota/i.test(probe)) inferred = "usage";
    else inferred = panel.previousElementSibling?.dataset?.stCat || "general";
    panel.dataset.stCat = SETTINGS_TABS.includes(inferred) ? inferred : "general";
  }
  const head = panel.querySelector(":scope > .panel-head");
  const firstSpan = head?.querySelector(":scope > span:first-child:not(.st-head-title):not(.st-panel-sub)");
  if (firstSpan && !head.querySelector(".st-head-title")) {
    const isAi = panel.dataset.stCat === "ai";
    const wrap = document.createElement("span");
    wrap.className = "st-head-title";
    const ico = document.createElement("span");
    ico.className = "st-head-ico";
    ico.dataset.tone = isAi ? "indigo" : "slate";
    ico.setAttribute("aria-hidden", "true");
    ico.innerHTML = `<svg class="i"><use href="${isAi ? "#i-puzzle" : "#i-sliders"}"></use></svg>`;
    const txt = document.createElement("span");
    txt.textContent = firstSpan.textContent || "";
    wrap.append(ico, txt);
    firstSpan.replaceWith(wrap);
  }
  return panel.dataset.stCat;
}

function _syncSettingsGridPanels(cat = _activeSettingsCat) {
  document.querySelectorAll("#page-settings .settings-grid > .panel").forEach((panel) => {
    const panelCat = _ensureSettingsPanelMeta(panel);
    panel.hidden = panelCat !== cat;
  });
}

function openSettingsSection(target) {
  let cat = target;
  if (!SETTINGS_TABS.includes(cat)) {
    const el = typeof target === "string" ? $(target) : target;
    const hostPanel = el?.closest?.("#page-settings .settings-grid > .panel");
    cat = (hostPanel ? _ensureSettingsPanelMeta(hostPanel) : el?.closest?.("[data-st-cat]")?.dataset.stCat) || "general";
  }
  _activeSettingsCat = cat;
  try { localStorage.setItem("moltskin.settings_tab", cat); } catch (_) {}
  document.querySelectorAll("#settingsJumpBar [data-st-tab]").forEach((btn) => {
    const on = btn.dataset.stTab === cat;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", String(on));
    btn.tabIndex = on ? 0 : -1;
  });
  _syncSettingsGridPanels(cat);
  const scroller = $("settingsScroll");
  if (scroller) scroller.scrollTop = 0;
  // 图表在隐藏状态下宽度为 0，切换后触发一次重排
  if (cat === "usage") requestAnimationFrame(() => window.dispatchEvent(new Event("resize")));
  return cat;
}
window.openSettingsSection = openSettingsSection;
if ($("settingsJumpBar")) {
  $("settingsJumpBar").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-st-tab]");
    if (btn) openSettingsSection(btn.dataset.stTab);
  });
  $("settingsJumpBar").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    const tabs = [...$("settingsJumpBar").querySelectorAll("[data-st-tab]")];
    const cur = tabs.findIndex((t) => t.classList.contains("active"));
    let next = e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : cur + (e.key === "ArrowRight" ? 1 : -1);
    next = (next + tabs.length) % tabs.length;
    e.preventDefault();
    openSettingsSection(tabs[next].dataset.stTab);
    tabs[next].focus();
  });
  const settingsGridEl = document.querySelector("#page-settings .settings-grid");
  if (settingsGridEl && typeof MutationObserver !== "undefined") {
    new MutationObserver(() => _syncSettingsGridPanels(_activeSettingsCat)).observe(settingsGridEl, { childList: true });
  }
  let initialTab = "general";
  try { initialTab = localStorage.getItem("moltskin.settings_tab") || "general"; } catch (_) {}
  openSettingsSection(SETTINGS_TABS.includes(initialTab) ? initialTab : "general");
}

function _renderBitbrowserCompat(data) {
  if (!data) return;
  const enabled = Boolean(data.enabled);
  const running = Boolean(data.running);
  const port = Number(data.port || 54345);
  const origin = window.location.origin || "http://127.0.0.1:8765";

  if ($("bbCompatEnabled")) $("bbCompatEnabled").value = enabled ? "true" : "false";
  if ($("bbCompatEnabledSwitch")) $("bbCompatEnabledSwitch").setAttribute("aria-checked", enabled ? "true" : "false");
  if ($("bbCompatPort")) $("bbCompatPort").value = String(port);
  if ($("bbCompatAuthUrl")) $("bbCompatAuthUrl").value = `${origin}/api/v1/compat/bitbrowser`;
  if ($("bbCompatBridgeUrl")) $("bbCompatBridgeUrl").value = `http://127.0.0.1:${port}`;

  const pill = $("bbCompatStatusPill");
  if (pill) {
    if (running) {
      pill.textContent = `监听中 · 127.0.0.1:${port}`;
      pill.classList.add("ok");
    } else if (enabled && data.last_error) {
      pill.textContent = "端口占用 / 启动失败";
      pill.classList.remove("ok");
    } else {
      pill.textContent = "已关闭 · 仅鉴权路由可用";
      pill.classList.remove("ok");
    }
  }
  if ($("bbCompatMsg") && data.last_error) {
    $("bbCompatMsg").textContent = data.last_error;
  }
}

async function loadBitbrowserCompatStatus() {
  if (!$("bitbrowserCompatCard")) return;
  try {
    const data = await api("/compat/bitbrowser/status");
    _renderBitbrowserCompat(data);
  } catch { /* non-fatal */ }
}

if ($("bbCompatSaveBtn")) {
  $("bbCompatSaveBtn").onclick = async () => {
    const btn = $("bbCompatSaveBtn");
    const enabled = $("bbCompatEnabled")?.value === "true";
    const port = Number($("bbCompatPort")?.value || 54345);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      return toast("兼容端口必须是 1024-65535 之间的整数", true);
    }
    btn.disabled = true;
    btn.textContent = "保存中…";
    try {
      const data = await api("/compat/bitbrowser/config", {
        method: "PUT",
        body: JSON.stringify({ enabled, port }),
      });
      _renderBitbrowserCompat(data);
      toast(data?.running
        ? `已开启 BitBrowser 兼容端口：http://127.0.0.1:${data.port}`
        : "已关闭本地 54345 兼容端口（鉴权兼容路由仍可用）");
    } catch (err) {
      toast(err.message || "保存 BitBrowser 兼容配置失败", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "保存兼容配置";
    }
  };
}

if ($("bbCompatCopyAuthBtn")) {
  $("bbCompatCopyAuthBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("bbCompatAuthUrl")?.value || "");
      toast("已复制鉴权兼容接口地址");
    } catch { toast("复制失败", true); }
  };
}
if ($("bbCompatCopyBridgeBtn")) {
  $("bbCompatCopyBridgeBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("bbCompatBridgeUrl")?.value || "");
      toast("已复制 BitBrowser 兼容端口地址");
    } catch { toast("复制失败", true); }
  };
}
if ($("bbCompatCopyPyBtn")) {
  $("bbCompatCopyPyBtn").onclick = async () => {
    const base = $("bbCompatEnabled")?.value === "true"
      ? ($("bbCompatBridgeUrl")?.value || "http://127.0.0.1:54345")
      : ($("bbCompatAuthUrl")?.value || "http://127.0.0.1:8765/api/v1/compat/bitbrowser");
    const needsAuth = base.includes("/api/v1/compat/bitbrowser");
    const snippet = [
      "import requests",
      "from playwright.sync_api import sync_playwright",
      "",
      `BASE = "${base}"`,
      needsAuth ? 'HEADERS = {"Authorization": "Bearer <YOUR_MOLTSKIN_TOKEN>"}' : "HEADERS = {}",
      'res = requests.post(f"{BASE}/browser/open", json={"id": "<PROFILE_ID_OR_NAME>"}, headers=HEADERS).json()',
      'assert res["success"], res',
      'ws = res["data"]["ws"]',
      "with sync_playwright() as p:",
      "    browser = p.chromium.connect_over_cdp(ws)",
      "    page = browser.contexts[0].pages[0]",
      '    page.goto("https://example.com")',
    ].join("\n");
    try {
      await navigator.clipboard.writeText(snippet);
      toast("已复制 Playwright 接入示例代码");
    } catch { toast("复制失败", true); }
  };
}

function _renderAdspowerCompat(data) {
  if (!data) return;
  const enabled = Boolean(data.enabled);
  const running = Boolean(data.running);
  const port = Number(data.port || 50325);
  const origin = window.location.origin || "http://127.0.0.1:8765";

  if ($("apCompatEnabled")) $("apCompatEnabled").value = enabled ? "true" : "false";
  if ($("apCompatEnabledSwitch")) $("apCompatEnabledSwitch").setAttribute("aria-checked", enabled ? "true" : "false");
  if ($("apCompatPort")) $("apCompatPort").value = String(port);
  if ($("apCompatAuthUrl")) $("apCompatAuthUrl").value = `${origin}/api/v1/compat/adspower`;
  if ($("apCompatBridgeUrl")) $("apCompatBridgeUrl").value = `http://local.adspower.net:${port}`;

  const pill = $("apCompatStatusPill");
  if (pill) {
    if (running) {
      pill.textContent = `监听中 · 127.0.0.1:${port}`;
      pill.classList.add("ok");
    } else if (enabled && data.last_error) {
      pill.textContent = "端口占用 / 启动失败";
      pill.classList.remove("ok");
    } else {
      pill.textContent = "已关闭 · 仅鉴权路由可用";
      pill.classList.remove("ok");
    }
  }
  if ($("apCompatMsg") && data.last_error) {
    $("apCompatMsg").textContent = data.last_error;
  }
}

async function loadAdspowerCompatStatus() {
  if (!$("adspowerCompatCard")) return;
  try {
    const data = await api("/compat/adspower/config-status");
    _renderAdspowerCompat(data);
  } catch { /* non-fatal */ }
}

if ($("apCompatSaveBtn")) {
  $("apCompatSaveBtn").onclick = async () => {
    const btn = $("apCompatSaveBtn");
    const enabled = $("apCompatEnabled")?.value === "true";
    const port = Number($("apCompatPort")?.value || 50325);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      return toast("兼容端口必须是 1024-65535 之间的整数", true);
    }
    btn.disabled = true;
    btn.textContent = "保存中…";
    try {
      const data = await api("/compat/adspower/config", {
        method: "PUT",
        body: JSON.stringify({ enabled, port }),
      });
      _renderAdspowerCompat(data);
      toast(data?.running
        ? `已开启 AdsPower 兼容端口：http://127.0.0.1:${data.port}`
        : "已关闭本地 50325 兼容端口（鉴权兼容路由仍可用）");
    } catch (err) {
      toast(err.message || "保存 AdsPower 兼容配置失败", true);
    } finally {
      btn.disabled = false;
      btn.textContent = "保存兼容配置";
    }
  };
}

if ($("apCompatCopyAuthBtn")) {
  $("apCompatCopyAuthBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("apCompatAuthUrl")?.value || "");
      toast("已复制鉴权兼容接口地址");
    } catch { toast("复制失败", true); }
  };
}
if ($("apCompatCopyBridgeBtn")) {
  $("apCompatCopyBridgeBtn").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("apCompatBridgeUrl")?.value || "");
      toast("已复制 AdsPower 兼容端口地址");
    } catch { toast("复制失败", true); }
  };
}
if ($("apCompatCopyPyBtn")) {
  $("apCompatCopyPyBtn").onclick = async () => {
    const base = $("apCompatEnabled")?.value === "true"
      ? ($("apCompatBridgeUrl")?.value || "http://local.adspower.net:50325")
      : ($("apCompatAuthUrl")?.value || "http://127.0.0.1:8765/api/v1/compat/adspower");
    const needsAuth = base.includes("/api/v1/compat/adspower");
    const snippet = [
      "import requests",
      "from playwright.sync_api import sync_playwright",
      "",
      `BASE = "${base}"`,
      needsAuth ? 'HEADERS = {"Authorization": "Bearer <YOUR_MOLTSKIN_TOKEN>"}' : "HEADERS = {}",
      'res = requests.get(f"{BASE}/api/v1/browser/start", params={"user_id": "<PROFILE_ID_OR_EXTERNAL_ID>"}, headers=HEADERS).json()',
      'assert res["code"] == 0, res',
      'ws = res["data"]["ws"]["puppeteer"]',
      "with sync_playwright() as p:",
      "    browser = p.chromium.connect_over_cdp(ws)",
      "    page = browser.contexts[0].pages[0]",
      '    page.goto("https://example.com")',
    ].join("\n");
    try {
      await navigator.clipboard.writeText(snippet);
      toast("已复制 AdsPower Playwright 接入示例代码");
    } catch { toast("复制失败", true); }
  };
}

