/* ---------------- 前置代理（代理 IP 页状态条 + 配置弹窗） ---------------- */
let _preproxyState = null;

function renderProxyPreproxyBar(info) {
  if (info) _preproxyState = info;
  const st = _preproxyState;
  const pill = $("proxyPagePreproxyPill");
  const summary = $("proxyPagePreproxySummary");
  const sub = $("proxyPagePreproxySub");
  const testBtn = $("proxyPageTestPreproxyBtn");
  if (!pill || !summary || !sub || !st) return;
  const modeLabel = st.relay_mode === "always" ? "始终中转" : (st.relay_mode === "off" ? "已关闭" : "智能中转");
  pill.classList.remove("is-off", "is-warn");
  if (st.relay_mode === "off") {
    pill.classList.add("is-off");
    summary.textContent = "前置代理已关闭（直连目标代理）";
    sub.textContent = "如需经 Clash / Surge / v2rayN 中转再连静态住宅 IP，点击右侧配置";
    if (testBtn) testBtn.disabled = true;
    return;
  }
  if (testBtn) testBtn.disabled = false;
  if (st.relay_source === "custom" && st.custom_relay_url) {
    summary.textContent = `${modeLabel} · 自定义前置 ${st.custom_relay_url}`;
    sub.textContent = "无需开 TUN 或系统代理，静态住宅 / 海外落地 IP 自动经此通道链式转发";
  } else if (st.relay_source === "system" && st.system_proxy_url) {
    summary.textContent = `${modeLabel} · 跟随系统代理 ${st.system_proxy_url}`;
    sub.textContent = "海外落地 IP 自动经本机系统代理转发，无需开 TUN 模式（也可切换为手动指定端口）";
  } else {
    pill.classList.add("is-warn");
    summary.textContent = `${modeLabel} · 未检测到系统代理`;
    sub.textContent = "若不想开系统代理或 TUN，点右侧「配置前置代理」一键扫描 Clash 7897 等本机端口";
  }
}

async function loadPreproxyStatus() {
  try {
    const info = await api("/network/preproxy");
    renderProxyPreproxyBar(info);
    return info;
  } catch (_) {
    return null;
  }
}

function _ppShortAddr(url) {
  return String(url || "").trim().replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").replace(/^[^@/]*@/, "").replace(/\/+$/, "");
}

function _renderGlobalPreproxyRoute() {
  const box = $("preproxyRoute");
  if (!box) return;
  const mode = $("preproxyMode")?.value || "auto";
  const source = $("preproxySource")?.value || "system";
  const sysAddr = _ppShortAddr(_preproxyState?.system_proxy_url || "");
  const addr = source === "custom" ? _ppShortAddr($("preproxyUrlInput")?.value || "") : sysAddr;
  const node = (cap, val, cls = "") => `<div class="rx-route-node ${cls}"><i aria-hidden="true"></i><small>${cap}</small><b>${val}</b></div>`;
  let relay;
  if (mode === "off" || !addr) {
    relay = node("<span>前置代理</span>", "<span>直连</span>", "is-skip");
  } else {
    relay = node(mode === "always" ? "<span>始终中转</span>" : "<span>智能中转</span>", esc(addr), "is-relay");
  }
  box.innerHTML = [
    node("<span>本机出口</span>", "<span>浏览器</span>"),
    relay,
    node("<span>落地 IP</span>", "<span>住宅 / ISP</span>", "is-exit"),
    node("<span>目标网站</span>", "Web"),
  ].join("");
}

function _syncPreproxyModalFields() {
  const mode = $("preproxyMode")?.value || "auto";
  const source = $("preproxySource")?.value || "system";
  if ($("preproxySourceField")) $("preproxySourceField").hidden = mode === "off";
  if ($("preproxyCustomBox")) $("preproxyCustomBox").hidden = mode === "off" || source !== "custom";
  if ($("preproxySystemHint")) $("preproxySystemHint").hidden = source === "custom";
  if ($("preproxyProbeBtn")) $("preproxyProbeBtn").disabled = mode === "off";
  document.querySelectorAll("#preproxyMask [data-pp-mode]").forEach((el) => {
    const on = el.dataset.ppMode === mode;
    el.classList.toggle("is-active", on);
    el.setAttribute("aria-checked", on ? "true" : "false");
    el.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll("#preproxyMask [data-pp-src]").forEach((el) => {
    const on = el.dataset.ppSrc === source;
    el.classList.toggle("is-active", on);
    el.setAttribute("aria-selected", on ? "true" : "false");
  });
  _renderGlobalPreproxyRoute();
}

document.querySelectorAll("#preproxyMask [data-pp-mode]").forEach((el) => {
  el.addEventListener("click", () => {
    const sel = $("preproxyMode");
    if (!sel || sel.value === el.dataset.ppMode) return _syncPreproxyModalFields();
    sel.value = el.dataset.ppMode;
    sel.dispatchEvent(new Event("change"));
  });
});
document.querySelectorAll("#preproxyMask [data-pp-src]").forEach((el) => {
  el.addEventListener("click", () => {
    const sel = $("preproxySource");
    if (!sel || sel.value === el.dataset.ppSrc) return _syncPreproxyModalFields();
    sel.value = el.dataset.ppSrc;
    sel.dispatchEvent(new Event("change"));
  });
});
$("preproxyMask")?.querySelector(".rx-opts")?.addEventListener("keydown", (e) => {
  if (!["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"].includes(e.key)) return;
  const opts = [...document.querySelectorAll("#preproxyMask [data-pp-mode]")];
  const idx = opts.findIndex((o) => o.classList.contains("is-active"));
  const step = (e.key === "ArrowRight" || e.key === "ArrowDown") ? 1 : -1;
  const next = opts[(Math.max(idx, 0) + step + opts.length) % opts.length];
  e.preventDefault();
  next.click();
  next.focus();
});
$("preproxyUrlInput")?.addEventListener("input", _renderGlobalPreproxyRoute);

function _populatePreproxyPoolSelect() {
  const sel = $("preproxyPoolSelect");
  const row = $("preproxyPoolRow");
  if (!sel || !row) return;
  // Global pre-proxy stores a single URL (cannot carry multiline PEM keys), so skip key-only SSH nodes here.
  const list = (state.proxies || []).filter((p) => {
    const isSsh = String(p.protocol || "").toLowerCase() === "ssh";
    return !isSsh || !p.has_ssh_key || p.has_password;
  });
  row.hidden = !list.length;
  sel.innerHTML = `<option value="">— 从代理池快捷填入 —</option>` + list.map((p) => {
    const url = `${p.protocol}://${p.host}:${p.port}`;
    return `<option value="${esc(url)}">${esc(p.name || url)} (${esc(url)})</option>`;
  }).join("");
}

async function openPreproxyModal() {
  const info = (await loadPreproxyStatus()) || _preproxyState || {
    relay_mode: "auto",
    relay_source: "none",
    custom_relay_url: "",
    has_custom_relay_auth: false,
    system_proxy_url: null,
  };
  if ($("preproxyMode")) $("preproxyMode").value = info.relay_mode || "auto";
  const useCustom = Boolean(info.custom_relay_url);
  if ($("preproxySource")) $("preproxySource").value = useCustom ? "custom" : "system";
  if ($("preproxyUrlInput")) $("preproxyUrlInput").value = info.custom_relay_url || "";
  if ($("preproxySystemHint")) {
    $("preproxySystemHint").textContent = info.system_proxy_url
      ? `当前已检测到本机系统代理：${info.system_proxy_url}`
      : "当前未检测到系统代理；建议选「手动指定」并点「扫描本机端口」直连 Clash Verge 7897 等端口。";
  }
  if ($("preproxyAuthNote")) $("preproxyAuthNote").hidden = !info.has_custom_relay_auth;
  if ($("preproxyProbeResult")) $("preproxyProbeResult").hidden = true;
  if ($("preproxyDetectedList")) {
    $("preproxyDetectedList").hidden = true;
    $("preproxyDetectedList").replaceChildren();
  }
  _populatePreproxyPoolSelect();
  _syncPreproxyModalFields();
  openModal("preproxyMask", useCustom ? $("preproxyUrlInput") : (document.querySelector("#preproxyMask [data-pp-mode].is-active") || $("savePreproxyBtn")));
}

if ($("preproxyMode")) $("preproxyMode").addEventListener("change", _syncPreproxyModalFields);
if ($("preproxySource")) $("preproxySource").addEventListener("change", () => {
  _syncPreproxyModalFields();
  if ($("preproxySource").value === "custom" && $("preproxyUrlInput") && !$("preproxyUrlInput").value.trim()) {
    $("preproxyScanBtn")?.click();
  }
});
if ($("preproxyPoolSelect")) {
  $("preproxyPoolSelect").addEventListener("change", () => {
    const val = $("preproxyPoolSelect").value;
    if (val && $("preproxyUrlInput")) {
      $("preproxyUrlInput").value = val;
      _renderGlobalPreproxyRoute();
      $("preproxyPoolSelect").value = "";
    }
  });
}
if ($("proxyPageConfigPreproxyBtn")) $("proxyPageConfigPreproxyBtn").onclick = openPreproxyModal;

if ($("proxyPageTestPreproxyBtn")) {
  $("proxyPageTestPreproxyBtn").onclick = async () => {
    const btn = $("proxyPageTestPreproxyBtn");
    btn.disabled = true;
    try {
      const res = await checkProxyApi("/proxies/preproxy/probe", { method: "POST", body: JSON.stringify({}) });
      if (res?.status === "ok" || res?.status === "slow") {
        const geo = [countryNameZh(res.country), res.city].filter(Boolean).join(" · ");
        toast(`前置代理可用：${res.relay_url} → ${res.exit_ip}${geo ? " · " + geo : ""}${res.latency_ms != null ? " · " + res.latency_ms + "ms" : ""}`);
      } else {
        toast(res?.error || "前置代理不可用", true);
      }
    } catch (err) {
      toast(err.message || "前置代理检测失败", true);
    } finally {
      btn.disabled = (_preproxyState?.relay_mode === "off");
    }
  };
}

if ($("preproxyScanBtn")) {
  $("preproxyScanBtn").onclick = async () => {
    const btn = $("preproxyScanBtn");
    const box = $("preproxyDetectedList");
    btn.disabled = true;
    try {
      const res = await api("/network/preproxy/detect");
      const list = Array.isArray(res?.candidates) ? res.candidates : [];
      if (!box) return;
      if (!list.length) {
        box.hidden = true;
        box.replaceChildren();
        toast("未扫描到运行中的本机代理端口，请先启动 Clash / Surge / v2rayN 或手动输入地址", true);
        return;
      }
      box.hidden = false;
      box.innerHTML = list.map((c) => (
        `<button type="button" class="preproxy-chip" data-pick-preproxy="${esc(c.url)}"><code>${esc(c.url)}</code><span>${esc(c.label)}</span></button>`
      )).join("");
      if ($("preproxyUrlInput") && !$("preproxyUrlInput").value.trim()) {
        $("preproxyUrlInput").value = list[0].url;
        _renderGlobalPreproxyRoute();
      }
      toast(`扫描到 ${list.length} 个本机代理端口，点击标签可快速填入`);
    } catch (err) {
      toast(err.message || "扫描失败", true);
    } finally {
      btn.disabled = false;
    }
  };
}

if ($("preproxyDetectedList")) {
  $("preproxyDetectedList").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-pick-preproxy]");
    if (!chip || !$("preproxyUrlInput")) return;
    $("preproxyUrlInput").value = chip.dataset.pickPreproxy || "";
    _renderGlobalPreproxyRoute();
    $("preproxyUrlInput").focus();
  });
}

if ($("preproxyProbeBtn")) {
  $("preproxyProbeBtn").onclick = async () => {
    const btn = $("preproxyProbeBtn");
    const out = $("preproxyProbeResult");
    const source = $("preproxySource")?.value || "system";
    const inputUrl = source === "custom" ? ($("preproxyUrlInput")?.value.trim() || "") : "";
    if (source === "custom" && !inputUrl) {
      toast("请先填写或扫描本机前置代理地址", true);
      return;
    }
    btn.disabled = true;
    try {
      const res = await checkProxyApi("/proxies/preproxy/probe", {
        method: "POST",
        body: JSON.stringify({ relay_url: inputUrl || null }),
      });
      if (out) {
        const ok = res && (res.status === "ok" || res.status === "slow");
        out.hidden = false;
        out.className = "proxy-check-pill " + (ok ? "ok" : "err");
        if (ok) {
          const geo = [countryNameZh(res.country), res.city].filter(Boolean).join(" · ");
          const ms = res.latency_ms != null ? ` · ${res.latency_ms}ms` : "";
          out.textContent = `✓ 前置通道可用：${res.relay_url} → 出口 ${res.exit_ip}${geo ? "（" + geo + "）" : ""}${ms}`;
        } else {
          out.textContent = `✗ ${res?.error || "无法通过该前置代理访问外网"}`;
        }
      }
    } catch (err) {
      if (out) {
        out.hidden = false;
        out.className = "proxy-check-pill err";
        out.textContent = `✗ ${err.message || "检测失败"}`;
      }
    } finally {
      btn.disabled = false;
    }
  };
}

if ($("savePreproxyBtn")) {
  $("savePreproxyBtn").onclick = async () => {
    const btn = $("savePreproxyBtn");
    const mode = $("preproxyMode")?.value || "auto";
    const source = $("preproxySource")?.value || "system";
    const relayUrl = (mode !== "off" && source === "custom") ? ($("preproxyUrlInput")?.value.trim() || "") : "";
    if (mode !== "off" && source === "custom" && !relayUrl) {
      toast("请填写前置代理地址（如 127.0.0.1:7897），或切换为自动跟随系统代理", true);
      return;
    }
    btn.disabled = true;
    try {
      const saved = await api("/settings", {
        method: "PUT",
        body: JSON.stringify({ proxy_relay_mode: mode, proxy_relay_url: relayUrl }),
      });
      if (saved) {
        if (typeof settingsCache !== "undefined") settingsCache = saved;
        if ($("sProxyRelayMode")) $("sProxyRelayMode").value = saved.proxy_relay_mode || "auto";
        if ($("sProxyRelayUrl")) $("sProxyRelayUrl").value = saved.proxy_relay_url || "";
        if (typeof syncProxyRelayStatusUi === "function") {
          syncProxyRelayStatusUi(saved.system_proxy_url || null, null, saved);
        } else {
          await loadPreproxyStatus();
        }
      }
      closeModal("preproxyMask");
      toast(mode === "off" ? "已关闭前置代理中转" : (relayUrl ? `已保存前置代理：${saved?.proxy_relay_url || relayUrl}` : "已切换为自动跟随系统代理"));
    } catch (err) {
      toast(err.message || "保存失败", true);
    } finally {
      btn.disabled = false;
    }
  };
}

/* ---------------- 单条代理独立前置配置弹窗 ---------------- */
let _editingRelayProxyId = null;

function _piShortAddr(url) {
  return String(url || "").trim().replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").replace(/^[^@/]*@/, "").replace(/\/+$/, "");
}

function _piChainNode(caption, value, cls = "") {
  return `<div class="rx-route-node ${cls}"><i aria-hidden="true"></i><small>${caption}</small><b>${value}</b></div>`;
}

function _renderPiRelayChain() {
  const box = $("piRelayChain");
  if (!box) return;
  const px = (state.proxies || []).find((x) => x.id === _editingRelayProxyId);
  const mode = $("piRelayMode")?.value || "inherit";
  const src = $("piRelaySource")?.value || "url";
  const g = _preproxyState || {};
  const globalAddr = _piShortAddr(g.custom_relay_url || g.system_proxy_url || "");
  const arrow = "";

  let relayHtml = "";
  if (mode === "off" || (mode === "inherit" && (g.relay_mode === "off" || !globalAddr))) {
    relayHtml = _piChainNode("<span>前置代理</span>", "<span>直连</span>", "is-skip");
  } else if (mode === "inherit") {
    relayHtml = _piChainNode("<span>跟随全局前置设置</span>", esc(globalAddr), "is-relay");
  } else {
    let val = "";
    if (src === "node") {
      const node = (state.proxies || []).find((x) => x.id === ($("piRelayNodeSelect")?.value || ""));
      val = node ? esc(node.name) : "—";
    } else if (src === "url") {
      val = esc(_piShortAddr($("piRelayUrl")?.value || "")) || "—";
    } else {
      val = esc(globalAddr) || "—";
    }
    const cap = mode === "always" ? "<span>始终中转</span>" : "<span>智能回退</span>";
    relayHtml = _piChainNode(cap, val, mode === "auto" ? "is-relay is-auto" : "is-relay");
  }
  const exitVal = px ? esc(`${px.host}:${px.port}`) : "—";
  box.innerHTML = [
    _piChainNode("<span>本机出口</span>", "<span>浏览器</span>", "is-edge"),
    relayHtml,
    _piChainNode("<span>落地 IP</span>", exitVal, "is-exit"),
    _piChainNode("<span>目标网站</span>", "Web", "is-edge"),
  ].join(arrow);
}

function _syncProxyItemRelayFields() {
  const mode = $("piRelayMode")?.value || "inherit";
  const custom = mode === "always" || mode === "auto";
  const src = $("piRelaySource")?.value || "url";
  if ($("piRelayCustomBox")) $("piRelayCustomBox").hidden = !custom;
  if ($("piRelayUrlWrap")) $("piRelayUrlWrap").hidden = !custom || src !== "url";
  if ($("piRelayNodeWrap")) $("piRelayNodeWrap").hidden = !custom || src !== "node";
  document.querySelectorAll("#proxyItemRelayMask [data-pi-mode]").forEach((el) => {
    const on = el.dataset.piMode === mode;
    el.classList.toggle("is-active", on);
    el.setAttribute("aria-checked", on ? "true" : "false");
    el.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll("#proxyItemRelayMask [data-pi-src]").forEach((el) => {
    const on = el.dataset.piSrc === src;
    el.classList.toggle("is-active", on);
    el.setAttribute("aria-selected", on ? "true" : "false");
  });
  _renderPiRelayChain();
}

document.querySelectorAll("#proxyItemRelayMask [data-pi-mode]").forEach((el) => {
  el.addEventListener("click", () => {
    const sel = $("piRelayMode");
    if (!sel || sel.value === el.dataset.piMode) return _syncProxyItemRelayFields();
    sel.value = el.dataset.piMode;
    sel.dispatchEvent(new Event("change"));
  });
});
document.querySelectorAll("#proxyItemRelayMask [data-pi-src]").forEach((el) => {
  el.addEventListener("click", () => {
    const sel = $("piRelaySource");
    if (!sel || sel.value === el.dataset.piSrc) return _syncProxyItemRelayFields();
    sel.value = el.dataset.piSrc;
    sel.dispatchEvent(new Event("change"));
  });
});
$("proxyItemRelayMask")?.querySelector(".pi-mode-grid")?.addEventListener("keydown", (e) => {
  const keys = ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"];
  if (!keys.includes(e.key)) return;
  const cards = [...document.querySelectorAll("#proxyItemRelayMask [data-pi-mode]")];
  const idx = cards.findIndex((c) => c.classList.contains("is-active"));
  const step = (e.key === "ArrowRight" || e.key === "ArrowDown") ? 1 : -1;
  const next = cards[(Math.max(idx, 0) + step + cards.length) % cards.length];
  e.preventDefault();
  next.click();
  next.focus();
});
$("piRelayUrl")?.addEventListener("input", _renderPiRelayChain);
$("piRelayNodeSelect")?.addEventListener("change", _renderPiRelayChain);

function openProxyItemRelayModal(proxyId) {
  const px = (state.proxies || []).find((x) => x.id === proxyId);
  if (!px) return;
  _editingRelayProxyId = px.id;
  if ($("piRelayTargetInfo")) {
    $("piRelayTargetInfo").innerHTML = `<b>${esc(px.name)}</b><span class="mono">${esc(`${px.protocol}://${px.host}:${px.port}`)}</span>`;
  }
  const mode = px.relay_mode || "inherit";
  if ($("piRelayMode")) $("piRelayMode").value = mode;
  const src = px.relay_proxy_id ? "node" : (px.relay_url ? "url" : (mode === "always" || mode === "auto" ? "global" : "url"));
  if ($("piRelaySource")) $("piRelaySource").value = src;
  if ($("piRelayUrl")) $("piRelayUrl").value = px.relay_url || "";
  if ($("piRelayAuthNote")) $("piRelayAuthNote").hidden = !px.has_relay_auth;
  if ($("piRelayDetectedList")) {
    $("piRelayDetectedList").hidden = true;
    $("piRelayDetectedList").replaceChildren();
  }
  if ($("piRelayResult")) {
    $("piRelayResult").hidden = true;
    $("piRelayResult").textContent = "";
  }
  const sel = $("piRelayNodeSelect");
  if (sel) {
    const others = (state.proxies || []).filter((x) => x.id !== px.id);
    sel.innerHTML = others.length
      ? `<option value="">— 请选择代理池节点（含 SSH 隧道节点）—</option>` + others.map((o) => {
          const tag = o.has_ssh_key ? " · SSH 私钥" : "";
          return `<option value="${esc(o.id)}">${esc(o.name)} (${esc(o.protocol)}://${esc(o.host)}:${esc(o.port)}${tag})</option>`;
        }).join("")
      : `<option value="">暂无其他可选代理节点</option>`;
    sel.value = px.relay_proxy_id || "";
  }
  _syncProxyItemRelayFields();
  openModal("proxyItemRelayMask", document.querySelector("#proxyItemRelayMask [data-pi-mode].is-active") || $("piRelaySaveBtn"));
}

$("piRelayMode")?.addEventListener("change", _syncProxyItemRelayFields);
$("piRelaySource")?.addEventListener("change", () => {
  _syncProxyItemRelayFields();
  if ($("piRelaySource").value === "url" && $("piRelayUrl") && !$("piRelayUrl").value.trim()) {
    $("piRelayScanBtn")?.click();
  }
});

$("piRelayScanBtn")?.addEventListener("click", async () => {
  const btn = $("piRelayScanBtn");
  const box = $("piRelayDetectedList");
  btn.disabled = true;
  try {
    const res = await api("/network/preproxy/detect");
    const list = Array.isArray(res?.candidates) ? res.candidates : [];
    if (!box) return;
    if (!list.length) {
      box.hidden = true;
      box.replaceChildren();
      toast("未扫描到运行中的本机代理端口，请手动输入地址", true);
      return;
    }
    box.hidden = false;
    box.innerHTML = list.map((c) => (
      `<button type="button" class="preproxy-chip" data-pick-pi-relay="${esc(c.url)}"><code>${esc(c.url)}</code><span>${esc(c.label)}</span></button>`
    )).join("");
    if ($("piRelayUrl") && !$("piRelayUrl").value.trim()) {
      $("piRelayUrl").value = list[0].url;
      _renderPiRelayChain();
    }
    toast(`扫描到 ${list.length} 个本机代理端口`);
  } catch (err) {
    toast(err.message || "扫描失败", true);
  } finally {
    btn.disabled = false;
  }
});

$("piRelayDetectedList")?.addEventListener("click", (e) => {
  const chip = e.target.closest("[data-pick-pi-relay]");
  if (!chip || !$("piRelayUrl")) return;
  $("piRelayUrl").value = chip.dataset.pickPiRelay || "";
  _renderPiRelayChain();
  $("piRelayUrl").focus();
});

async function _saveProxyItemRelay({ andCheck = false } = {}) {
  const pid = _editingRelayProxyId;
  if (!pid) return;
  const mode = $("piRelayMode")?.value || "inherit";
  const src = $("piRelaySource")?.value || "url";
  const payload = { relay_mode: mode };
  if (mode === "always" || mode === "auto") {
    if (src === "node") {
      const nodeId = $("piRelayNodeSelect")?.value || "";
      if (!nodeId) return toast("请选择代理池前置节点", true);
      payload.relay_proxy_id = nodeId;
      payload.relay_url = "";
    } else if (src === "url") {
      const rawUrl = ($("piRelayUrl")?.value || "").trim();
      if (!rawUrl) return toast("请填写专属前置地址（如 http://127.0.0.1:7898）", true);
      payload.relay_url = rawUrl;
      payload.relay_proxy_id = "";
    } else {
      payload.relay_url = "";
      payload.relay_proxy_id = "";
    }
  }
  // When switching to 'off' or 'inherit', preserve any saved custom relay_url / relay_proxy_id
  // so toggling back to 'always' / 'auto' later restores the previous config & credentials.

  const saveBtn = $("piRelaySaveBtn");
  const checkBtn = $("piRelaySaveAndCheckBtn");
  const out = $("piRelayResult");
  if (saveBtn) saveBtn.disabled = true;
  if (checkBtn) checkBtn.disabled = true;
  try {
    await api(`/proxies/${encodeURIComponent(pid)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    await refreshProxies();
    if (!andCheck) {
      closeModal("proxyItemRelayMask");
      toast(mode === "off" ? "已设为强制直连（跳过全局前置）" : (mode === "inherit" ? "已恢复跟随全局前置" : "已保存单条代理专属前置配置"));
      return;
    }
    if (out) {
      out.hidden = false;
      out.className = "proxy-check-pill";
      out.textContent = "已保存，正在使用新前置策略检测连通性…";
    }
    const ch = typeof activeProxyCheckChannel === "function" ? activeProxyCheckChannel() : "ipinfo";
    const r = await checkProxyApi(`/proxies/${encodeURIComponent(pid)}/check?channel=${encodeURIComponent(ch)}`, { method: "POST" });
    await refreshProxies();
    if (out && typeof renderProbeResult === "function") {
      renderProbeResult(out, r, false);
    }
    const ok = r && (r.status === "ok" || r.status === "slow");
    toast(ok ? `检测通过：${r.exit_ip} (${r.latency_ms}ms)` : `检测失败：${r?.error || r?.status || "无法连通"}`, !ok);
  } catch (err) {
    toast(err.message || "保存失败", true);
  } finally {
    if (saveBtn) saveBtn.disabled = false;
    if (checkBtn) checkBtn.disabled = false;
  }
}

$("piRelaySaveBtn")?.addEventListener("click", () => _saveProxyItemRelay({ andCheck: false }));
$("piRelaySaveAndCheckBtn")?.addEventListener("click", () => _saveProxyItemRelay({ andCheck: true }));
