/* ---------------- 行内快捷「修改代理」弹窗逻辑 ---------------- */
let quickProxyProfileId = null;
let _qpLoadedPoolProxyId = null;
let _qpCurrentProxyId = "";

const _syncQpSshClear = bindSshKeyPicker(
  "qpSshPrivateKey",
  "qpSshKeyFileBtn",
  "qpSshKeyFile",
  "qpSshKeyClearBtn",
  "qpSshPassphrase"
);

function syncQuickProxyRelayFields() {
  const mode = $("qpRelayMode")?.value || "inherit";
  const custom = mode === "always" || mode === "auto";
  if ($("qpRelayUrl")) $("qpRelayUrl").hidden = !custom;
  if ($("qpRelayNodeSelect")) $("qpRelayNodeSelect").hidden = !custom;
}

function populateQuickProxyRelayNodes(excludeId = "", selectedId = "") {
  const sel = $("qpRelayNodeSelect");
  if (!sel) return;
  const others = (state.proxies || []).filter((x) => !excludeId || x.id !== excludeId);
  sel.innerHTML = `<option value="">— 或选代理池其他节点作为前置（含 SSH 隧道）—</option>` + others.map((px) => {
    const tag = px.has_ssh_key ? " · SSH 私钥" : "";
    return `<option value="${esc(px.id)}">${esc(px.name)} (${esc(px.protocol)}://${esc(px.host)}:${esc(px.port)}${tag})</option>`;
  }).join("");
  sel.value = selectedId || "";
}

function _loadPoolProxyAuxFields(px) {
  if (!px) return;
  _qpLoadedPoolProxyId = px.id;
  if ($("qpRefreshUrl")) $("qpRefreshUrl").value = px.refresh_url || "";
  if ($("qpAutoRefresh")) $("qpAutoRefresh").checked = Boolean(px.auto_refresh);
  if ($("qpRelayMode")) $("qpRelayMode").value = px.relay_mode || "inherit";
  if ($("qpRelayUrl")) $("qpRelayUrl").value = px.relay_url || "";
  populateQuickProxyRelayNodes(px.id, px.relay_proxy_id || "");
}

function syncQuickProxyLayout() {
  const source = $("qpSourcePool").checked ? "pool" : "custom";
  const type = $("qpType").value;
  $("qpTypeField").hidden = source !== "custom";
  $("qpPoolField").hidden = source !== "pool";
  const isDirect = source === "pool" ? !$("qpPoolSelect").value : type === "direct";
  const isCustomSsh = source === "custom" && type === "ssh";
  $("qpDirectCard").hidden = !isDirect;
  $("qpSmartWrap").hidden = source !== "custom";
  $("qpCustomInputs").hidden = !(source === "custom" && type !== "direct");
  if ($("qpSshKeyBox")) $("qpSshKeyBox").hidden = !isCustomSsh;
  if ($("qpUser")) $("qpUser").placeholder = isCustomSsh ? "必填（如 root / ubuntu）" : "可选";
  if ($("qpPass")) $("qpPass").placeholder = isCustomSsh ? "密码或下方填 SSH 私钥" : "可选";
  if (isCustomSsh && $("qpPort")) {
    const cur = ($("qpPort").value || "").trim();
    if (!cur || ["8080", "1080", "443", "10001"].includes(cur)) $("qpPort").value = "22";
  }
  if ($("qpRelayRow")) $("qpRelayRow").hidden = isDirect;
  if ($("qpRefreshUrlRow")) $("qpRefreshUrlRow").hidden = isDirect;
  if (source === "pool" && $("qpPoolSelect").value) {
    const pickedPx = (state.proxies || []).find((x) => x.id === $("qpPoolSelect").value);
    if (pickedPx && pickedPx.id !== _qpLoadedPoolProxyId) {
      _loadPoolProxyAuxFields(pickedPx);
    }
  } else if (source === "custom") {
    _qpLoadedPoolProxyId = null;
    populateQuickProxyRelayNodes(_qpCurrentProxyId, $("qpRelayNodeSelect")?.value || "");
  }
  syncQuickProxyRelayFields();
  $("qpTestBtn").querySelector("span").textContent = isDirect ? "检测本机 IP" : "检测代理";
}

function populateQuickProxyPoolSelect(selectedId = "") {
  const sel = $("qpPoolSelect");
  if (!sel) return;
  const grpFilter = $("qpPoolGroupFilter");
  const curGrp = grpFilter ? grpFilter.value || "all" : "all";
  const all = state.proxies || [];
  const filtered = all.filter((px) => {
    const g = String(px.group_name || "").trim();
    if (curGrp === "all") return true;
    if (curGrp === "__none__") return !g;
    return g === curGrp;
  });
  const poolOpts = [
    ["", "直连模式（不使用代理）"],
    ...filtered.map((px) => {
      const gPrefix = px.group_name ? `[${px.group_name}] ` : "";
      return [
        px.id,
        `${gPrefix}${px.name} · ${px.protocol.toUpperCase()}://${px.host}:${px.port}${px.exit_ip ? " (" + px.exit_ip + ")" : ""}`,
      ];
    }),
  ];
  updateOptions(sel, poolOpts, selectedId);
}

function openQuickProxyModal(profileId, seqLabel = "") {
  const p = state.profiles.find((x) => x.id === profileId);
  if (!p) return;
  if (p.status === "running" || p.status === "starting" || p.status === "stopping" || state.busy.has(profileId)) {
    return toast("请先关闭该浏览器窗口再修改代理", true);
  }
  quickProxyProfileId = profileId;
  const idx = seqLabel || profileSeq(profileId);
  $("quickProxyTitle").textContent = `修改代理（序号：${idx} · ${p.name}）`;

  // Populate pool group filter & dropdown
  const grpFilter = $("qpPoolGroupFilter");
  if (grpFilter) {
    const groups = [...new Set((state.proxies || []).map((x) => String(x.group_name || "").trim()).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b, "zh-CN"));
    const hasUngrouped = (state.proxies || []).some((x) => !String(x.group_name || "").trim());
    grpFilter.innerHTML = [
      `<option value="all">全部分组</option>`,
      ...groups.map((g) => `<option value="${esc(g)}">${esc(g)}</option>`),
      ...(hasUngrouped ? [`<option value="__none__">未分组</option>`] : []),
    ].join("");
    grpFilter.value = "all";
    grpFilter.hidden = groups.length === 0;
  }
  populateQuickProxyPoolSelect(p.proxy?.id || "");

  $("qpPasteText").value = "";
  $("qpCheckStatus").hidden = true;
  $("qpCheckStatus").textContent = "";
  $("qpCheckStatus").className = "proxy-check-pill";
  $("qpChannel").value = "ipinfo";

  if ($("qpSshPrivateKey")) $("qpSshPrivateKey").value = "";
  if ($("qpSshPassphrase")) $("qpSshPassphrase").value = "";
  _syncQpSshClear();

  if (p.proxy?.id) {
    const saved = state.proxies.find((x) => x.id === p.proxy.id) || p.proxy;
    _qpCurrentProxyId = saved.id || "";
    _qpLoadedPoolProxyId = saved.id || null;
    // Retest through the saved record. Custom fields deliberately never contain stored secrets.
    const reuse = (saved.has_password || saved.has_ssh_key) && $("qpPoolSelect").value === saved.id;
    $(reuse ? "qpSourcePool" : "qpSourceCustom").checked = true;
    $("qpType").value = saved.protocol || "http";
    $("qpHost").value = saved.host || "";
    $("qpPort").value = saved.port || "";
    $("qpUser").value = saved.username || "";
    $("qpPass").value = "";
    $("qpName").value = saved.name || "";
    if ($("qpRefreshUrl")) $("qpRefreshUrl").value = saved.refresh_url || "";
    if ($("qpAutoRefresh")) $("qpAutoRefresh").checked = Boolean(saved.auto_refresh);
    if ($("qpRelayMode")) $("qpRelayMode").value = saved.relay_mode || "inherit";
    if ($("qpRelayUrl")) $("qpRelayUrl").value = saved.relay_url || "";
    populateQuickProxyRelayNodes(saved.id || "", saved.relay_proxy_id || "");
  } else {
    _qpCurrentProxyId = "";
    _qpLoadedPoolProxyId = null;
    $("qpSourceCustom").checked = true;
    $("qpType").value = "direct";
    $("qpHost").value = "";
    $("qpPort").value = "";
    $("qpUser").value = "";
    $("qpPass").value = "";
    $("qpName").value = "";
    if ($("qpRefreshUrl")) $("qpRefreshUrl").value = "";
    if ($("qpAutoRefresh")) $("qpAutoRefresh").checked = false;
    if ($("qpRelayMode")) $("qpRelayMode").value = "inherit";
    if ($("qpRelayUrl")) $("qpRelayUrl").value = "";
    populateQuickProxyRelayNodes("", "");
  }
  renderDirectIpHints();
  syncQuickProxyLayout();
  openModal("quickProxyMask", $("qpSourcePool").checked ? $("qpPoolSelect") : $("qpPasteText"));
}

$("qpSourceCustom").onchange = $("qpSourcePool").onchange = syncQuickProxyLayout;
$("qpType").onchange = syncQuickProxyLayout;
$("qpPoolSelect").onchange = syncQuickProxyLayout;
$("qpPoolGroupFilter")?.addEventListener("change", () => {
  populateQuickProxyPoolSelect($("qpPoolSelect")?.value || "");
  syncQuickProxyLayout();
});
$("qpRelayMode")?.addEventListener("change", syncQuickProxyRelayFields);
$("qpRelayNodeSelect")?.addEventListener("change", () => {
  if ($("qpRelayNodeSelect").value && $("qpRelayUrl")) $("qpRelayUrl").value = "";
});
$("qpRelayUrl")?.addEventListener("input", () => {
  if ($("qpRelayUrl").value.trim() && $("qpRelayNodeSelect")) $("qpRelayNodeSelect").value = "";
});

async function parseQuickProxyPaste(rawText, { quiet = false } = {}) {
  const text = (rawText ?? $("qpPasteText").value).trim();
  if (!text) {
    if (!quiet) toast("请先粘贴代理内容或 curl 命令", true);
    return null;
  }
  try {
    const parsed = await api("/proxies/parse", { method: "POST", body: JSON.stringify({ text }) });
    $("qpSourceCustom").checked = true;
    $("qpType").value = parsed.protocol || "http";
    $("qpHost").value = parsed.host || "";
    $("qpPort").value = parsed.port || "";
    $("qpUser").value = parsed.username || "";
    $("qpPass").value = parsed.password || "";
    $("qpName").value = parsed.name || "";
    if (parsed.channel) $("qpChannel").value = parsed.channel;
    syncQuickProxyLayout();
    const status = $("qpCheckStatus");
    status.hidden = false;
    status.className = "proxy-check-pill ok";
    status.textContent = `已解析：${parsed.protocol.toUpperCase()} · ${parsed.host}:${parsed.port}` +
      (parsed.username ? ` · 账号 ${parsed.username}` : "") +
      (parsed.name ? ` · 备注「${parsed.name}」` : "");
    if (!quiet) toast("已识别代理信息");
    return parsed;
  } catch (err) {
    if (!quiet) toast(err.message, true);
    return null;
  }
}

$("qpParseBtn").onclick = () => parseQuickProxyPaste();
$("qpPasteText").addEventListener("paste", () => {
  setTimeout(() => parseQuickProxyPaste($("qpPasteText").value, { quiet: true }), 20);
});

$("qpRefreshDirectBtn").onclick = async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "检测中…";
  const res = await loadDirectIp($("qpChannel").value);
  if (res) {
    const status = $("qpCheckStatus");
    status.hidden = false;
    status.className = "proxy-check-pill " + (res.exit_ip ? "ok" : "err");
    status.textContent = formatProbeSummary(res, true);
  }
  btn.disabled = false;
  btn.textContent = "刷新本机 IP";
};

$("qpTestBtn").onclick = async () => {
  const btn = $("qpTestBtn");
  const source = $("qpSourcePool").checked ? "pool" : "custom";
  const channel = $("qpChannel").value;
  const status = $("qpCheckStatus");

  if ((source === "custom" && $("qpType").value === "direct" && !$("qpPasteText").value.trim()) ||
      (source === "pool" && !$("qpPoolSelect").value)) {
    btn.disabled = true;
    const res = await loadDirectIp(channel);
    status.hidden = false;
    status.className = "proxy-check-pill " + (res?.exit_ip ? "ok" : "err");
    status.textContent = formatProbeSummary(res, true);
    btn.disabled = false;
    return;
  }

  btn.disabled = true;
  status.hidden = false;
  status.className = "proxy-check-pill";
  status.textContent = "正在检测代理出口 IP 与归属地…";
  try {
    let res;
    if (source === "pool") {
      const pid = $("qpPoolSelect").value;
      const pickedPx = (state.proxies || []).find((x) => x.id === pid);
      const qpRelayMode = $("qpRelayMode")?.value || "inherit";
      const qpRelayCustom = qpRelayMode === "always" || qpRelayMode === "auto";
      const qpRelayNode = qpRelayCustom ? ($("qpRelayNodeSelect")?.value || "") : "";
      const qpRelayUrl = (qpRelayCustom && !qpRelayNode) ? ($("qpRelayUrl")?.value || "").trim() : "";
      const relayChanged = Boolean(
        pickedPx && (
          qpRelayMode !== (pickedPx.relay_mode || "inherit")
          || (qpRelayCustom && (qpRelayNode !== (pickedPx.relay_proxy_id || "") || qpRelayUrl !== (pickedPx.relay_url || "")))
        )
      );
      if (relayChanged) {
        // Test via /proxies/test with proxy_id so unsaved relay overrides never mutate DB on Cancel.
        const testBody = {
          proxy_id: pid,
          relay_mode: qpRelayMode,
          channel,
          exclude_profile_id: quickProxyProfileId || null,
        };
        if (qpRelayCustom) {
          testBody.relay_url = qpRelayUrl;
          testBody.relay_proxy_id = qpRelayNode;
        }
        res = await checkProxyApi("/proxies/test", { method: "POST", body: JSON.stringify(testBody) });
      } else {
        const qs = new URLSearchParams({ channel });
        if (quickProxyProfileId) qs.set("exclude_profile_id", quickProxyProfileId);
        res = await checkProxyApi(`/proxies/${pid}/check?${qs.toString()}`, { method: "POST" });
        await refreshProxies();
        await refresh({ silent: true });
      }
    } else {
      if (!$("qpHost").value.trim() && $("qpPasteText").value.trim()) {
        const parsed = await parseQuickProxyPaste($("qpPasteText").value);
        if (!parsed) return;
      }
      const host = $("qpHost").value.trim();
      const port = Number($("qpPort").value);
      if (!host || !port) throw new Error("请先粘贴代理内容或填写主机与端口");
      const qpRelayMode = $("qpRelayMode")?.value || "inherit";
      const qpRelayCustom = qpRelayMode === "always" || qpRelayMode === "auto";
      const qpRelayNode = qpRelayCustom ? ($("qpRelayNodeSelect")?.value || "") : "";
      const qpRelayUrl = (qpRelayCustom && !qpRelayNode) ? ($("qpRelayUrl")?.value || "").trim() : "";
      const qpProto = $("qpType").value;
      const qpSshKey = qpProto === "ssh" ? ($("qpSshPrivateKey")?.value || "").trim() : "";
      const qpSshPp = (qpProto === "ssh" && qpSshKey) ? ($("qpSshPassphrase")?.value || "") : "";
      res = await checkProxyApi("/proxies/test", {
        method: "POST",
        body: JSON.stringify({
          protocol: qpProto,
          host,
          port,
          username: $("qpUser").value.trim() || null,
          password: $("qpPass").value || null,
          ssh_private_key: qpSshKey || null,
          ssh_passphrase: qpSshPp || null,
          relay_mode: qpRelayMode,
          relay_url: qpRelayUrl || null,
          relay_proxy_id: qpRelayNode || null,
          channel,
          exclude_profile_id: quickProxyProfileId || null,
        }),
      });
    }
    renderProbeResult(status, res, false);
  } catch (err) {
    status.className = "proxy-check-pill err";
    status.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
};

$("qpTriggerRefreshBtn")?.addEventListener("click", async () => {
  const btn = $("qpTriggerRefreshBtn");
  const status = $("qpCheckStatus");
  const refUrl = ($("qpRefreshUrl")?.value || "").trim();
  const source = $("qpSourcePool").checked ? "pool" : "custom";
  const pid = source === "pool" ? $("qpPoolSelect").value : "";
  if (!refUrl) return toast("请先填写动态代理的刷新 URL", true);

  btn.disabled = true;
  btn.textContent = "刷新中…";
  status.hidden = false;
  status.className = "proxy-check-pill";
  status.textContent = "正在请求刷新 URL 切换出口 IP…";
  try {
    if (pid) {
      await api(`/proxies/${encodeURIComponent(pid)}`, {
        method: "PATCH",
        body: JSON.stringify({ refresh_url: refUrl, auto_refresh: Boolean($("qpAutoRefresh")?.checked) }),
      });
      const qs = new URLSearchParams({ channel: $("qpChannel").value });
      if (quickProxyProfileId) qs.set("exclude_profile_id", quickProxyProfileId);
      const res = await api(`/proxies/${encodeURIComponent(pid)}/refresh-ip?${qs.toString()}`, { method: "POST" });
      await refreshProxies();
      if (res?.check) renderProbeResult(status, res.check, false);
      else {
        status.className = "proxy-check-pill ok";
        status.textContent = "✓ 刷新 URL 请求成功，请点击「检测代理」核对新出口 IP";
      }
    } else {
      await api("/proxies/refresh-url", { method: "POST", body: JSON.stringify({ refresh_url: refUrl }) });
      status.className = "proxy-check-pill ok";
      status.textContent = "✓ 刷新 URL 请求成功，正在自动检测新出口 IP…";
      if ($("qpHost").value.trim() && $("qpPort").value) {
        $("qpTestBtn").click();
      }
    }
  } catch (err) {
    status.className = "proxy-check-pill err";
    status.textContent = err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "刷新 IP";
  }
});

$("qpConfirmBtn").onclick = async () => {
  if (!quickProxyProfileId) return;
  const btn = $("qpConfirmBtn");
  const source = $("qpSourcePool").checked ? "pool" : "custom";
  const channel = $("qpChannel").value;
  const refreshUrl = ($("qpRefreshUrl")?.value || "").trim();
  const autoRefresh = Boolean($("qpAutoRefresh")?.checked);
  let body;

  const qpRelayMode = $("qpRelayMode")?.value || "inherit";
  const qpRelayCustom = qpRelayMode === "always" || qpRelayMode === "auto";
  const qpRelayNode = qpRelayCustom ? ($("qpRelayNodeSelect")?.value || "") : "";
  const qpRelayUrl = (qpRelayCustom && !qpRelayNode) ? ($("qpRelayUrl")?.value || "").trim() : "";

  if (source === "pool") {
    const pid = $("qpPoolSelect").value || null;
    const pickedPx = pid ? (state.proxies || []).find((x) => x.id === pid) : null;
    const extraPoolEdits = {};
    if (pickedPx) {
      if (refreshUrl !== (pickedPx.refresh_url || "")) extraPoolEdits.refresh_url = refreshUrl;
      if (autoRefresh !== Boolean(pickedPx.auto_refresh)) extraPoolEdits.auto_refresh = autoRefresh;
      const modeChanged = qpRelayMode !== (pickedPx.relay_mode || "inherit");
      const targetChanged = qpRelayCustom && (
        qpRelayNode !== (pickedPx.relay_proxy_id || "") || qpRelayUrl !== (pickedPx.relay_url || "")
      );
      if (modeChanged || targetChanged) {
        extraPoolEdits.relay_mode = qpRelayMode;
        if (qpRelayCustom) {
          extraPoolEdits.relay_url = qpRelayUrl;
          extraPoolEdits.relay_proxy_id = qpRelayNode;
        }
      }
    }
    body = {
      mode: "pool",
      proxy_id: pid,
      channel,
      ...extraPoolEdits,
    };
  } else {
    if ($("qpType").value === "direct" && $("qpPasteText").value.trim()) {
      const parsed = await parseQuickProxyPaste($("qpPasteText").value);
      if (!parsed) return;
    }
    if ($("qpType").value === "direct") {
      body = { mode: "direct", channel };
    } else {
      const host = $("qpHost").value.trim();
      const port = Number($("qpPort").value);
      if (!host || !port) return toast("请填写代理主机和端口", true);
      const qpProto = $("qpType").value;
      const qpSshKey = qpProto === "ssh" ? ($("qpSshPrivateKey")?.value || "").trim() : "";
      const qpSshPp = (qpProto === "ssh" && qpSshKey) ? ($("qpSshPassphrase")?.value || "") : "";
      body = {
        mode: "custom",
        name: $("qpName").value.trim() || null,
        protocol: qpProto,
        host,
        port,
        username: $("qpUser").value.trim() || null,
        password: $("qpPass").value || null,
        ssh_private_key: qpSshKey || null,
        ssh_passphrase: qpSshPp || null,
        relay_mode: qpRelayMode,
        relay_url: qpRelayUrl,
        relay_proxy_id: qpRelayNode || null,
        refresh_url: refreshUrl,
        auto_refresh: autoRefresh,
        channel,
        auto_check: true,
      };
    }
  }

  btn.disabled = true;
  btn.textContent = "保存中…";
  try {
    const res = await api(`/profiles/${quickProxyProfileId}/proxy`, {
      method: "PUT",
      body: JSON.stringify(body),
    });
    closeModal("quickProxyMask");
    await refreshProxies();
    await refresh();
    if (res?.check) {
      const ok = res.check.status === "ok" || res.check.status === "slow";
      const dupNote = ok ? exitIpUsageToastNote(res.check.exit_ip_usage) : "";
      toast(ok ? `代理已生效：${res.check.exit_ip} (${countryNameZh(res.check.country)})${dupNote}` : `代理已绑定，但检测未通过：${res.check.error || res.check.status}`, !ok);
    } else {
      toast(body.mode === "direct" || !body.proxy_id ? "已切换为直连模式（跟随本机 IP）" : "代理已更新");
    }
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "确定";
  }
};
