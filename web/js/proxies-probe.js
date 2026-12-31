/* ---------------- 代理纯净度 / 出口探测 / 编辑器与表单智能解析 ---------------- */
function bindSshKeyPicker(keyInputId, fileBtnId, fileInputId, clearBtnId, passInputId) {
  const keyEl = $(keyInputId);
  const btnEl = $(fileBtnId);
  const fileEl = $(fileInputId);
  const clearEl = $(clearBtnId);
  const passEl = $(passInputId);
  const syncClear = () => {
    if (clearEl) clearEl.hidden = !(keyEl && keyEl.value.trim());
  };
  if (keyEl) keyEl.addEventListener("input", syncClear);
  if (btnEl && fileEl) {
    btnEl.addEventListener("click", () => {
      fileEl.value = "";
      fileEl.click();
    });
    fileEl.addEventListener("change", () => {
      const file = fileEl.files && fileEl.files[0];
      if (!file) return;
      if (file.size > 32768) {
        toast("SSH 私钥文件过大（上限 32 KB），请确认选择的是私钥文本文件", true);
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        const text = String(reader.result || "").replace(/\r\n/g, "\n").trim();
        if (!text) return toast("所选文件为空", true);
        if (keyEl) {
          keyEl.value = text;
          keyEl.dispatchEvent(new Event("input"));
        }
        toast(`已载入私钥文件：${file.name}`);
      };
      reader.onerror = () => toast("读取私钥文件失败", true);
      reader.readAsText(file);
    });
  }
  if (clearEl && keyEl) {
    clearEl.addEventListener("click", () => {
      keyEl.value = "";
      if (passEl) passEl.value = "";
      syncClear();
      keyEl.focus();
    });
  }
  syncClear();
  return syncClear;
}

function activeProxyCheckChannel() {
  const val = $("proxyBatchChannel")?.value || $("pCheckChannel")?.value || localStorage.getItem("moltskin.proxy_channel") || "ipinfo";
  return ["ipinfo", "google", "decodo", "ipapi", "ipify"].includes(val) ? val : "ipinfo";
}

function syncProxyPageChannel(nextVal) {
  const ch = ["ipinfo", "google", "decodo", "ipapi", "ipify"].includes(nextVal) ? nextVal : "ipinfo";
  if ($("proxyBatchChannel") && $("proxyBatchChannel").value !== ch) $("proxyBatchChannel").value = ch;
  if ($("pCheckChannel") && $("pCheckChannel").value !== ch) $("pCheckChannel").value = ch;
  try { localStorage.setItem("moltskin.proxy_channel", ch); } catch (_) {}
}

(() => {
  const saved = localStorage.getItem("moltskin.proxy_channel");
  if (saved) syncProxyPageChannel(saved);
  $("proxyBatchChannel")?.addEventListener("change", (e) => syncProxyPageChannel(e.target.value));
  $("pCheckChannel")?.addEventListener("change", (e) => syncProxyPageChannel(e.target.value));
})();

function renderGoogleGeoTagHtml(p) {
  const st = String(p?.google_status || "").trim().toLowerCase();
  if (!st) return "";
  const gc = String(p?.google_country || "").trim().toUpperCase();
  const rc = String(p?.geo_country || p?.country || "").trim().toUpperCase();
  const label = p?.google_label || (
    st === "send_to_cn" ? "疑似 Google 送中"
      : st === "mismatch" ? (rc && gc ? `Google 漂移 (${rc}→${gc})` : "Google 归属漂移")
      : st === "captcha" ? "Google 易弹验证码"
      : st === "match" ? (gc ? `Google 一致 (${gc})` : "Google 一致")
      : "Google 不可达"
  );
  const cls = st === "match" ? "is-good"
    : (st === "mismatch" ? "is-warn" : (st === "send_to_cn" || st === "captcha" ? "is-bad" : "is-unk"));
  const tip = st === "send_to_cn"
    ? `常规库识别为 ${rc || "海外"}，但 Google 将此出口识别为中国大陆 (CN)，登录 Google / YouTube / Gemini 易受限`
    : st === "mismatch"
    ? `常规库识别为 ${rc || "未知"}，Google 实际识别为 ${gc || "未知"}（存在跨国漂移）`
    : st === "captcha"
    ? "访问 Google 搜索触发人机验证码 (/sorry)，风控风险较高"
    : st === "match"
    ? `Google 视角归属地与常规库一致 (${gc || rc})，未触发人机验证`
    : "当前出口未能连通 Google 地域检测端点";
  return `<span class="px-google-tag ${cls}" title="${esc(tip)}">${esc(label)}</span>`;
}

function renderIpPurityBadgeHtml(p, { compact = false } = {}) {
  const score = p?.purity_score;
  const ipType = p?.ip_type || "";
  const googleTag = renderGoogleGeoTagHtml(p);
  if (score == null && !ipType && !googleTag) {
    return compact ? "" : `<span class="dim" style="font-size:11.5px">点击检测评估</span>`;
  }
  const shortTypeLabel = ipType === "datacenter" ? "机房 IP"
    : ipType === "residential" ? "原生家宽"
    : ipType === "mobile" ? "移动蜂窝"
    : ipType === "residential_isp" ? "本土宽带"
    : (p.ip_type_label || "待识别");
  const typeLabel = p.ip_type_label || shortTypeLabel;
  const typeCls = ipType === "datacenter" ? "is-dc" : (ipType === "residential" || ipType === "mobile" || ipType === "residential_isp" ? "is-res" : "is-unk");
  const numScore = Number(score);
  const scoreCls = Number.isFinite(numScore)
    ? (numScore >= 80 ? "is-good" : (numScore >= 55 ? "is-warn" : "is-bad"))
    : "";
  const usageLabel = p.usage_label || (
    Number.isFinite(numScore)
      ? (numScore >= 80 ? "真人使用为主" : (numScore >= 55 ? "真人与代理混用" : "机器 / 爬虫高频段"))
      : ""
  );
  const orgTip = p.isp_org ? `运营商：${p.isp_org}` : "";
  const tip = [typeLabel, Number.isFinite(numScore) ? `启发式估计 ${numScore}/100（仅供参考）` : "", usageLabel, p.google_label || "", orgTip, p.exit_ip ? "点击前往 Ping0 核验" : ""].filter(Boolean).join(" · ");
  const verifyHref = p.exit_ip ? `https://ping0.cc/ip/${encodeURIComponent(p.exit_ip)}` : "";

  if (compact) {
    const scorePart = Number.isFinite(numScore) ? `<span class="px-score-pill ${scoreCls}">${numScore}分</span>` : "";
    const usagePart = usageLabel ? `<span class="px-usage-tag ${scoreCls}">${esc(usageLabel)}</span>` : "";
    const inner = `<span class="px-type-tag ${typeCls}">${esc(shortTypeLabel)}</span>${scorePart}${googleTag}${usagePart}`;
    return verifyHref
      ? `<a class="px-purity-link" href="${verifyHref}" target="_blank" rel="noopener" title="${esc(tip)}">${inner}</a>`
      : `<span class="px-purity-link" title="${esc(tip)}">${inner}</span>`;
  }

  const topHtml = `<div class="px-purity-top">
    <span class="px-type-tag ${typeCls}">${esc(shortTypeLabel)}</span>
    ${Number.isFinite(numScore) ? `<span class="px-score-pill ${scoreCls}">${numScore}分</span>` : ""}
    ${googleTag}
  </div>`;
  // Usage label stays in the tooltip to keep table rows calm and scannable.
  return verifyHref
    ? `<a class="px-purity-cell-link" href="${verifyHref}" target="_blank" rel="noopener" title="${esc(tip)}">${topHtml}</a>`
    : `<div class="px-purity-cell-link" title="${esc(tip)}">${topHtml}</div>`;
}

function formatProbeSummary(res, isDirect = false) {
  if (!res || res.status === "failed" || !res.exit_ip) {
    return `${isDirect ? "本机出口检测失败" : "代理连接失败"}：${res?.error || "无法连接目标节点"}`;
  }
  const loc = [countryNameZh(res.country), res.region, res.city].filter(Boolean).join(" · ");
  const tz = res.timezone ? ` · ${res.timezone}` : "";
  const ms = res.latency_ms != null ? ` · ${res.latency_ms}ms` : "";
  const pur = res.ip_type_label && res.purity_score != null
    ? ` · ${res.ip_type_label} (${res.purity_score}分 · ${res.usage_label || ""})`
    : "";
  const gTag = res.google_label ? ` · ${res.google_label}` : "";
  const relayTag = !isDirect && res.via_system_proxy
    ? (res.relay_source === "proxy_custom" || res.relay_source === "proxy_node"
      ? ` · 经专属前置中转${res.system_proxy ? ` (${res.system_proxy})` : ""}`
      : (res.relay_source === "custom"
        ? ` · 经前置代理中转${res.system_proxy ? ` (${res.system_proxy})` : ""}`
        : " · 经系统代理中转"))
    : "";
  return `✓ ${isDirect ? "本机出口" : "代理可用"}：${res.exit_ip}${loc ? " · " + loc : ""}${tz}${ms}${pur}${gTag}${relayTag}`;
}

function exitIpUsageToastNote(usage) {
  if (!usage || !usage.profile_count) return "";
  return ` · ⚠ 该出口 IP 已被 ${usage.profile_count} 个环境使用`;
}

function renderProbeResult(el, res, isDirect = false) {
  if (!el) return;
  const ok = Boolean(res && (isDirect ? res.exit_ip : (res.status === "ok" || res.status === "slow")));
  el.hidden = false;
  el.className = "proxy-check-pill " + (ok ? "ok" : "err");
  el.textContent = "";
  const line = document.createElement("div");
  line.textContent = formatProbeSummary(res, isDirect);
  el.appendChild(line);
  if (ok && res?.google_status) {
    const gNote = document.createElement("div");
    const gst = String(res.google_status);
    const gc = res.google_country || "";
    const rc = res.geo_country || res.country || "";
    if (gst === "send_to_cn") {
      gNote.className = "proxy-ip-usage dup";
      gNote.textContent = `⚠ Google 将该出口识别为 CN（疑似送中），常规库为 ${rc || "海外"}，建议使用更纯净的住宅 IP`;
    } else if (gst === "mismatch") {
      gNote.className = "proxy-ip-usage dup";
      gNote.textContent = `⚠ Google 归属地漂移：常规库为 ${rc || "未知"}，Google 实际识别为 ${gc || "未知"}`;
    } else if (gst === "captcha") {
      gNote.className = "proxy-ip-usage dup";
      gNote.textContent = "⚠ 该出口访问 Google 搜索触发人机验证 (/sorry)，风控风险较高";
    } else if (gst === "match") {
      gNote.className = "proxy-ip-usage fresh";
      gNote.textContent = `✓ Google 归属地一致（${gc || rc}），未触发搜索人机验证`;
    } else {
      gNote.className = "proxy-ip-usage";
      gNote.textContent = "Google 地域检测不可达（可能无法直连 Google 服务）";
    }
    el.appendChild(gNote);
  }
  const usage = !isDirect && ok ? res?.exit_ip_usage : null;
  if (!usage) return;
  const badge = document.createElement("div");
  const count = Number(usage.profile_count || 0);
  if (count > 0) {
    badge.className = "proxy-ip-usage dup";
    const names = (usage.profiles || []).map((p) => p?.name).filter(Boolean);
    const preview = names.slice(0, 3).join("、");
    const more = count > 3 ? ` 等 ${count} 个` : "";
    badge.textContent = preview
      ? `⚠ 该出口 IP 已被 ${count} 个环境使用：${preview}${more}`
      : `⚠ 该出口 IP 已被 ${count} 个环境使用`;
    if (names.length) badge.title = names.join("、");
  } else if (usage.used_by_self) {
    badge.className = "proxy-ip-usage fresh";
    badge.textContent = "✓ 仅当前环境正在使用此出口 IP，无其他环境共用";
  } else if (Number(usage.proxy_count || 0) > 0) {
    badge.className = "proxy-ip-usage fresh";
    badge.textContent = `✓ 暂无环境使用此出口 IP（代理池已有 ${usage.proxy_count} 条同出口记录）`;
  } else {
    badge.className = "proxy-ip-usage fresh";
    badge.textContent = "✓ 该出口 IP 尚未在本软件中使用过";
  }
  el.appendChild(badge);
}

function renderDirectIpHints() {
  const d = state.directIp;
  const flag = flagOf(d?.country);
  const globeIco = '<svg class="i" aria-hidden="true"><use href="#i-globe"/></svg>';
  const text = d?.exit_ip
    ? `系统网络（当前出口：${d.exit_ip}${d.country ? " · " + countryNameZh(d.country) : ""}${d.timezone ? " · " + d.timezone : ""}）`
    : "系统网络（跟随当前出口国家与公网 IP）";
  if ($("fDirectIpText")) $("fDirectIpText").textContent = text;
  if ($("qpDirectInfo")) $("qpDirectInfo").textContent = text;
  if ($("fDirectIpFlag")) $("fDirectIpFlag").innerHTML = flag || globeIco;
  if ($("qpDirectFlag")) $("qpDirectFlag").innerHTML = flag || globeIco;
  if ($("proxyPageDirectPill")) {
    $("proxyPageDirectPill").textContent = flag ? `${flag} 系统网络` : "系统网络";
  }
  if ($("proxyPageDirectIp")) {
    $("proxyPageDirectIp").textContent = d?.exit_ip
      ? `${d.exit_ip}${d.country ? " · " + countryNameZh(d.country) : ""}${d.timezone ? " · " + d.timezone : ""}`
      : "尚未检测出口 IP";
  }
  if ($("proxyPageDirectPurity")) {
    const html = d?.exit_ip ? renderIpPurityBadgeHtml(d, { compact: true }) : "";
    $("proxyPageDirectPurity").hidden = !html;
    $("proxyPageDirectPurity").innerHTML = html;
  }
  if ($("fDirectIpCard")) {
    $("fDirectIpCard").hidden = Boolean($("fProxy")?.value) || Boolean($("fCustomHost")?.value.trim());
  }
}

let directIpProbing = false;
async function probeSystemNetworkSilently({ force = false, channel = "ipinfo" } = {}) {
  if (!force && state.directIpProbeEnabled === false) return null;
  if (directIpProbing) return state.directIp;
  directIpProbing = true;
  try {
    const qs = `${force ? "refresh=true&" : ""}channel=${encodeURIComponent(channel || "ipinfo")}`;
    const res = await api(`/network/direct-ip?${qs}`);
    if (res?.disabled) {
      state.directIpProbeEnabled = false;
      state.directIp = null;
      renderDirectIpHints();
      return res;
    }
    if (res?.exit_ip) {
      state.directIpProbeEnabled = true;
      const changed = state.directIp?.exit_ip !== res.exit_ip || state.directIp?.country !== res.country;
      state.directIp = res;
      if (changed) {
        renderDirectIpHints();
        renderList();
      }
    }
    return res;
  } catch {
    return null;
  } finally {
    directIpProbing = false;
  }
}

async function loadDirectIp(channel) {
  try {
    const res = await api(`/network/direct-ip?refresh=true&channel=${encodeURIComponent(channel)}`);
    if (res?.exit_ip) {
      state.directIp = res;
      renderDirectIpHints();
      renderList();
    } else {
      toast(res?.error || "未能获取本机公网 IP", true);
    }
    return res;
  } catch (err) {
    toast(err.message, true);
    return null;
  }
}

function syncInlineCustomRelayField() {
  const mode = $("fCustomRelayMode")?.value || "inherit";
  if ($("fCustomRelayUrl")) $("fCustomRelayUrl").hidden = !(mode === "always" || mode === "auto");
}
$("fCustomRelayMode")?.addEventListener("change", syncInlineCustomRelayField);

function syncInlineCustomSshFields() {
  const isSsh = ($("fCustomProto")?.value || "http") === "ssh";
  if ($("fCustomSshKeyBox")) $("fCustomSshKeyBox").hidden = !isSsh;
  if ($("fCustomUser")) $("fCustomUser").placeholder = isSsh ? "SSH 用户名（必填，如 root）" : "代理账号（可选）";
  if ($("fCustomPass")) $("fCustomPass").placeholder = isSsh ? "登录密码（或下方填私钥）" : "代理密码（可选）";
  if (isSsh && $("fCustomPort")) {
    const cur = ($("fCustomPort").value || "").trim();
    if (!cur || ["8080", "1080", "443", "10001"].includes(cur)) $("fCustomPort").value = "22";
  }
}
$("fCustomProto")?.addEventListener("change", syncInlineCustomSshFields);
const _syncInlineSshClear = bindSshKeyPicker(
  "fCustomSshPrivateKey",
  "fCustomSshKeyFileBtn",
  "fCustomSshKeyFile",
  "fCustomSshKeyClearBtn",
  "fCustomSshPassphrase"
);

function resetInlineCustomProxyFields() {
  for (const id of [
    "fProxyPaste", "fCustomHost", "fCustomPort", "fCustomUser", "fCustomPass",
    "fCustomSshPrivateKey", "fCustomSshPassphrase", "fCustomProxyName", "fCustomRefreshUrl", "fCustomRelayUrl",
  ]) {
    if ($(id)) $(id).value = "";
  }
  if ($("fCustomRelayMode")) $("fCustomRelayMode").value = "inherit";
  syncInlineCustomRelayField();
  if ($("fCustomAutoRefresh")) $("fCustomAutoRefresh").checked = false;
  if ($("fCustomProto")) $("fCustomProto").value = "http";
  syncInlineCustomSshFields();
  _syncInlineSshClear();
  if ($("fProxyChannel")) $("fProxyChannel").value = "ipinfo";
  if ($("fCustomProxyResult")) {
    $("fCustomProxyResult").hidden = true;
    $("fCustomProxyResult").textContent = "";
    $("fCustomProxyResult").className = "proxy-check-pill";
  }
  renderDirectIpHints();
}

function fillInlineCustomProxyFields(parsed) {
  $("fCustomProto").value = parsed.protocol || "http";
  $("fCustomHost").value = parsed.host || "";
  $("fCustomPort").value = parsed.port || "";
  $("fCustomUser").value = parsed.username || "";
  $("fCustomPass").value = parsed.password || "";
  syncInlineCustomSshFields();
  if (parsed.name && !$("fCustomProxyName").value.trim()) $("fCustomProxyName").value = parsed.name;
  if (parsed.channel && $("fProxyChannel")) $("fProxyChannel").value = parsed.channel;
  $("fProxy").value = "";
  $("fNetworkSummary").textContent = `${(parsed.protocol || "http").toUpperCase()} · ${parsed.host}:${parsed.port}`;
  renderDirectIpHints();
}

async function parseIntoInlineCustomProxy(rawText, { quiet = false } = {}) {
  const text = (rawText ?? $("fProxyPaste").value).trim();
  if (!text) {
    if (!quiet) toast("请先粘贴代理内容或 curl 命令", true);
    return null;
  }
  try {
    const parsed = await api("/proxies/parse", { method: "POST", body: JSON.stringify({ text }) });
    fillInlineCustomProxyFields(parsed);
    const pill = $("fCustomProxyResult");
    pill.hidden = false;
    pill.className = "proxy-check-pill ok";
    pill.textContent = `已识别：${parsed.protocol.toUpperCase()}://${parsed.host}:${parsed.port}` +
      (parsed.username ? ` · 账号 ${parsed.username}` : "") +
      (parsed.name ? ` · 备注「${parsed.name}」` : "");
    if (!quiet) toast("已自动解析代理参数");
    return parsed;
  } catch (err) {
    if (!quiet) toast(err.message, true);
    return null;
  }
}

$("fParseProxyBtn").onclick = () => parseIntoInlineCustomProxy();
$("fProxyPaste").addEventListener("paste", () => {
  setTimeout(() => parseIntoInlineCustomProxy($("fProxyPaste").value, { quiet: true }), 20);
});
$("fCustomHost").addEventListener("input", () => {
  if ($("fCustomHost").value.trim()) $("fProxy").value = "";
  renderDirectIpHints();
});
$("fProxy").addEventListener("change", () => {
  if ($("fProxy").value) {
    resetInlineCustomProxyFields();
    if ($("fWebrtcPolicy") && $("fWebrtcPolicy").value === "standard") {
      $("fWebrtcPolicy").value = "proxy";
    }
  }
  $("fNetworkSummary").textContent = $("fProxy").selectedOptions[0]?.text || "";
  renderDirectIpHints();
});
$("fClearCustomProxyBtn").onclick = () => {
  resetInlineCustomProxyFields();
  $("fNetworkSummary").textContent = $("fProxy").selectedOptions[0]?.text || "";
};
$("fCheckDirectIpBtn").onclick = async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "检测中…";
  await loadDirectIp($("fProxyChannel").value);
  btn.disabled = false;
  btn.textContent = "检测本机 IP";
};
$("fTestCustomProxyBtn").onclick = async (e) => {
  const btn = e.currentTarget;
  if (!$("fCustomHost").value.trim() && $("fProxyPaste").value.trim()) {
    const ok = await parseIntoInlineCustomProxy($("fProxyPaste").value);
    if (!ok) return;
  }
  const host = $("fCustomHost").value.trim();
  const port = Number($("fCustomPort").value);
  if (!host || !port) return toast("请先粘贴代理或填写主机与端口", true);
  btn.disabled = true;
  btn.textContent = "检测中…";
  const pill = $("fCustomProxyResult");
  pill.hidden = false;
  pill.className = "proxy-check-pill";
  pill.textContent = "正在通过所选渠道检测代理连通与出口归属地…";
  try {
    const fRelayMode = $("fCustomRelayMode")?.value || "inherit";
    const fRelayUrl = (fRelayMode === "always" || fRelayMode === "auto") ? ($("fCustomRelayUrl")?.value || "").trim() : "";
    const fProto = $("fCustomProto").value;
    const fSshKey = fProto === "ssh" ? ($("fCustomSshPrivateKey")?.value || "").trim() : "";
    const fSshPp = (fProto === "ssh" && fSshKey) ? ($("fCustomSshPassphrase")?.value || "") : "";
    const res = await checkProxyApi("/proxies/test", {
      method: "POST",
      body: JSON.stringify({
        protocol: fProto,
        host,
        port,
        username: $("fCustomUser").value.trim() || null,
        password: $("fCustomPass").value || null,
        ssh_private_key: fSshKey || null,
        ssh_passphrase: fSshPp || null,
        relay_mode: fRelayMode,
        relay_url: fRelayUrl || null,
        channel: $("fProxyChannel").value,
        exclude_profile_id: state.editingId || null,
      }),
    });
    const ok = res.status === "ok" || res.status === "slow";
    renderProbeResult(pill, res, false);
    if (ok && res.timezone && !$("fBrowserTimezone").value) $("fBrowserTimezone").value = res.timezone;
    if (ok && res.locale && !$("fBrowserLanguage").value && [...$("fBrowserLanguage").options].some(o => o.value === res.locale)) {
      $("fBrowserLanguage").value = res.locale;
    }
  } catch (err) {
    pill.className = "proxy-check-pill err";
    pill.textContent = err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "检测代理连通";
  }
};

/* 代理页手动表单中的智能粘贴与连通测试 */
async function parseIntoProxyPageForm(rawText, { quiet = false } = {}) {
  const text = (rawText ?? $("pSmartPaste").value).trim();
  if (!text) {
    if (!quiet) toast("请先粘贴代理内容", true);
    return null;
  }
  try {
    const parsed = await api("/proxies/parse", { method: "POST", body: JSON.stringify({ text }) });
    $("pProtocol").value = parsed.protocol || "http";
    $("pHost").value = parsed.host || "";
    $("pPort").value = parsed.port || "";
    $("pUser").value = parsed.username || "";
    $("pPass").value = parsed.password || "";
    if (typeof syncAddProxySshFields === "function") syncAddProxySshFields();
    if (parsed.name) $("pName").value = parsed.name;
    if (parsed.channel && $("pCheckChannel")) $("pCheckChannel").value = parsed.channel;
    const pill = $("pTestResult");
    if (pill) {
      pill.hidden = false;
      pill.className = "proxy-check-pill ok";
      pill.textContent = `已识别：${(parsed.protocol || "http").toUpperCase()}://${parsed.host}:${parsed.port}` +
        (parsed.username ? ` · 账号 ${parsed.username}` : "") +
        (parsed.name ? ` · 备注「${parsed.name}」` : "");
    }
    if (!quiet) toast("已识别并填入代理表单");
    return parsed;
  } catch (err) {
    if (!quiet) toast(err.message, true);
    return null;
  }
}
$("pSmartParseBtn").onclick = () => parseIntoProxyPageForm();
$("pSmartPaste").addEventListener("paste", () => {
  setTimeout(() => parseIntoProxyPageForm($("pSmartPaste").value, { quiet: true }), 20);
});
if ($("emptyProxyBulk")) $("emptyProxyBulk").onclick = () => $("bulkProxyBtn").click();
if ($("proxyPageRefreshDirect")) {
  $("proxyPageRefreshDirect").onclick = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    await loadDirectIp(activeProxyCheckChannel());
    btn.disabled = false;
  };
}
if ($("pTestInlineBtn")) {
  $("pTestInlineBtn").onclick = async (e) => {
    const btn = e.currentTarget;
    if (!$("pHost").value.trim() && $("pSmartPaste").value.trim()) {
      const ok = await parseIntoProxyPageForm($("pSmartPaste").value);
      if (!ok) return;
    }
    const host = $("pHost").value.trim();
    const port = Number($("pPort").value);
    if (!host || !port) return toast("请先粘贴代理或填写主机与端口", true);
    const pill = $("pTestResult");
    pill.hidden = false;
    pill.className = "proxy-check-pill";
    pill.textContent = "正在检测代理连通性与出口归属地…";
    btn.disabled = true;
    try {
      const pRelayMode = $("pRelayMode")?.value || "inherit";
      const pRelayCustom = pRelayMode === "always" || pRelayMode === "auto";
      const pRelayNode = pRelayCustom ? ($("pRelayNode")?.value || "") : "";
      const pRelayUrl = (pRelayCustom && !pRelayNode) ? ($("pRelayUrl")?.value || "").trim() : "";
      const pProto = $("pProtocol").value;
      const pSshKey = pProto === "ssh" ? ($("pSshPrivateKey")?.value || "").trim() : "";
      const pSshPp = (pProto === "ssh" && pSshKey) ? ($("pSshPassphrase")?.value || "") : "";
      const res = await checkProxyApi("/proxies/test", {
        method: "POST",
        body: JSON.stringify({
          protocol: pProto,
          host,
          port,
          username: $("pUser").value.trim() || null,
          password: $("pPass").value || null,
          ssh_private_key: pSshKey || null,
          ssh_passphrase: pSshPp || null,
          relay_mode: pRelayMode,
          relay_url: pRelayUrl || null,
          relay_proxy_id: pRelayNode || null,
          channel: $("pCheckChannel")?.value || "ipinfo",
        }),
      });
      const ok = res.status === "ok" || res.status === "slow";
      renderProbeResult(pill, res, false);
      if (ok && res.country && !$("pName").value.trim()) {
        $("pName").value = `${countryNameZh(res.country)} · ${res.exit_ip}`;
      }
    } catch (err) {
      pill.className = "proxy-check-pill err";
      pill.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };
}
