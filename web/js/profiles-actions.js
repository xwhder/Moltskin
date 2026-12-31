/* Profiles actions: row menus, batch dispatcher, toolbar tools & start/stop/duplicate/trash actions. */
/* 行内操作 */
async function handleProfileAction(e) {
  const el = e.target.closest("[data-action]");
  const menuBtn = e.target.closest("[data-menu]");
  if (menuBtn) {
    openRowMenu(menuBtn, menuBtn.dataset.menu);
    return;
  }
  if (!el) return;
  const { action, id } = el.dataset;
  if (action === "detail") return openDetail(id);
  if (action === "edit-seq") return beginInlineSeqEdit(id, el);
  if (action === "toggle-daily-task") return toggleDailyTaskCheck(id);
  if (action === "quick-module") return openModulePicker([id]);
  if (action === "quick-group") return openQuickGroupModal([id]);
  if (action === "inline-proxy-pop") return openInlineProxySwitcher(el, id);
  if (action === "quick-proxy") return openQuickProxyModal(id, el.dataset.seq);
  if (action === "quick-tags") return openQuickTagsModal(id);
  if (action === "edit-credentials") {
    await openProfileModal(id, { section: "profileSocial", credPlatform: el.dataset.credPlat || "" });
    setTimeout(() => ($("fAccountUser")?.value ? $("fAccountPass") : $("fAccountUser"))?.focus(), 60);
    return;
  }
  if (action === "copy-totp") return copyProfileTotp(id);
  if (action === "bound-email-menu") {
    const p = state.profiles.find((x) => x.id === id);
    const hasEmail = Boolean(p && (p.has_email_oauth || p.email_profile_id));
    if (!hasEmail) return window.openQuickEmailBindModal(id);
    const ep = p.email_profile_id ? state.profiles.find((x) => x.id === p.email_profile_id) : null;
    const epTitle = p.has_email_oauth
      ? `OAuth2 直连邮箱${p.email_otp_address ? " · " + p.email_otp_address : ""}`
      : (ep ? `${ep.name}${ep.account_username ? " · " + ep.account_username : ""}` : (p.email_profile_name || "绑定的邮箱窗口"));
    openPop(el, `
      <div class="pop-title">${esc(epTitle)}</div>
      <button data-cmd="autofill-email-otp" data-id="${esc(id)}">${icon("at")}读取最新邮件验证码并填入</button>
      ${!p.has_email_oauth && ep ? `<button data-cmd="start" data-id="${esc(ep.id)}">${icon("play")}打开该邮箱窗口</button>` : ""}
      <button data-cmd="quick-bind-email" data-id="${esc(id)}">${icon("edit")}更换 / 解绑接码邮箱</button>
    `);
    return;
  }
  if (action === "autofill-email-otp") return window.autofillProfileEmailOtp(id);
  if (action === "bound-sms-menu") {
    const p = state.profiles.find((x) => x.id === id);
    if (!p || !p.sms_phone) return window.openSmsGatewayModal(id);
    openPop(el, `
      <div class="pop-title">${esc(`绑定手机 · ${p.sms_phone}`)}</div>
      <button data-cmd="autofill-sms-otp" data-id="${esc(id)}">${icon("bolt")}读取最新短信验证码并填入</button>
      <button data-cmd="quick-bind-sms" data-id="${esc(id)}">${icon("sliders")}更换手机号 / 配置短信网关</button>
    `);
    return;
  }
  if (action === "autofill-sms-otp") return window.autofillProfileSmsOtp(id);
  if (action === "autofill") return autofillProfileLogin(id);
  if (action === "start") return startProfile(id);
  if (action === "stop") return stopProfile(id);
  if (action === "live-view") return dockWindowInRightMonitor(id, { expandDock: true });
  if (action === "create") return openProfileModal();
  if (action === "export") return exportProfiles();
  if (action === "import") return $("importFile").click();
}
$("rows").addEventListener("click", handleProfileAction);
$("cards").addEventListener("click", handleProfileAction);
$("rows").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const trigger = e.target.closest('[data-action="inline-proxy-pop"]');
  if (!trigger) return;
  e.preventDefault();
  openInlineProxySwitcher(trigger, trigger.dataset.id);
});

function handleProfileContextMenu(e) {
  if (e.target.closest("input, textarea, select, [contenteditable]")) return;
  const host = e.target.closest("tr[data-profile-id], .env-card[data-profile-id]");
  if (!host) return;
  const id = host.dataset.profileId;
  if (!id || !state.profiles.find((x) => x.id === id)) return;
  e.preventDefault();
  const html = buildProfileMenuHtml(id, { contextMenu: true });
  if (!html) return;
  openPopAt(e.clientX, e.clientY, html, { highlightEl: host, extraClass: "is-ctx-menu" });
}
$("rows").addEventListener("contextmenu", handleProfileContextMenu);
$("cards").addEventListener("contextmenu", handleProfileContextMenu);

let _inlineProxyState = { profileId: "", group: "all", query: "" };

function isProfileProxyLocked(p) {
  return Boolean(p && (p.status === "running" || p.status === "starting" || p.status === "stopping" || state.busy.has(p.id)));
}

function _renderInlineProxyList() {
  const box = $("inlinePxList");
  if (!box) return;
  const p = state.profiles.find((x) => x.id === _inlineProxyState.profileId);
  if (!p) return;
  const running = isProfileProxyLocked(p);
  const curId = p.proxy?.id || "";
  const q = (_inlineProxyState.query || "").trim().toLowerCase();
  const grp = _inlineProxyState.group || "all";
  const list = (state.proxies || []).filter((px) => {
    const g = (px.group_name || "").trim();
    if (grp === "__none__" && g) return false;
    if (grp !== "all" && grp !== "__none__" && g !== grp) return false;
    if (!q) return true;
    return [px.name, px.group_name, px.host, px.exit_ip, px.country, px.protocol]
      .some((v) => String(v || "").toLowerCase().includes(q));
  });
  const directHtml = (!q || "直连系统网络direct".includes(q)) && grp === "all"
    ? `<button type="button" class="ipx-row${!curId ? " is-current" : ""}" data-inline-px-apply="" ${running ? "disabled" : ""}>
        <span class="ipx-flag">${icon("globe")}</span>
        <span class="ipx-body">
          <span class="ipx-name">直连模式（系统网络）</span>
          <span class="ipx-meta">不使用代理池节点</span>
        </span>
        ${!curId ? '<span class="ipx-cur">当前</span>' : ""}
      </button>`
    : "";
  const rowsHtml = list.map((px) => {
    const isCur = curId === px.id;
    const flag = px.country ? flagOf(px.country) : (px.protocol || "HTTP").toUpperCase().slice(0, 4);
    const meta = [
      px.exit_ip || `${px.host}:${px.port}`,
      px.latency_ms != null ? `${px.latency_ms}ms` : "",
      px.used_by ? `${px.used_by}窗` : "",
    ].filter(Boolean).join(" · ");
    const gTag = px.group_name ? `<span class="ipx-grp">${esc(px.group_name)}</span>` : "";
    return `<button type="button" class="ipx-row${isCur ? " is-current" : ""}" data-inline-px-apply="${esc(px.id)}" ${running ? "disabled" : ""}>
      <span class="ipx-flag"><span class="ipx-dot ${esc(px.status || "unchecked")}"></span>${flag}</span>
      <span class="ipx-body">
        <span class="ipx-name">${esc(px.name)}${gTag}</span>
        <span class="ipx-meta mono">${esc(meta)}</span>
      </span>
      ${isCur ? '<span class="ipx-cur">当前</span>' : ""}
    </button>`;
  }).join("");
  box.innerHTML = (directHtml + rowsHtml) || '<div class="ipx-empty">没有匹配的代理节点</div>';
}

function openInlineProxySwitcher(anchor, profileId) {
  const p = state.profiles.find((x) => x.id === profileId);
  if (!p) return;
  const running = isProfileProxyLocked(p);
  _inlineProxyState = { profileId, group: "all", query: "" };
  const groupCounts = new Map();
  let ungrouped = 0;
  for (const px of (state.proxies || [])) {
    const g = (px.group_name || "").trim();
    if (g) groupCounts.set(g, (groupCounts.get(g) || 0) + 1);
    else ungrouped += 1;
  }
  const groupNames = [...groupCounts.keys()].sort((a, b) => a.localeCompare(b, "zh-CN"));
  const chipsHtml = groupNames.length
    ? `<div class="ipx-groups" id="inlinePxGroups">
        <button type="button" class="ipx-gchip is-active" data-inline-px-grp="all">全部 (${(state.proxies || []).length})</button>
        ${groupNames.map((g) => `<button type="button" class="ipx-gchip" data-inline-px-grp="${esc(g)}">${esc(g)} (${groupCounts.get(g)})</button>`).join("")}
        ${ungrouped ? `<button type="button" class="ipx-gchip" data-inline-px-grp="__none__">未分组 (${ungrouped})</button>` : ""}
      </div>`
    : "";
  const html = `
    <div class="ipx-head">
      <span class="ellipsis"><b>快速切换代理</b> · #${profileSeq(profileId)} ${esc(p.name)}</span>
    </div>
    ${running ? `<div class="ipx-warn">窗口运行中，请先关闭窗口再切换代理</div>` : ""}
    <div class="ipx-search-wrap">
      <input type="search" class="input ipx-search" id="inlinePxSearch" placeholder="搜索代理名称、分组或出口 IP…" autocomplete="off">
    </div>
    ${chipsHtml}
    <div class="ipx-list" id="inlinePxList"></div>
    <div class="sep"></div>
    <button type="button" data-inline-px-full="${esc(profileId)}" ${running ? "disabled" : ""}>${icon("sliders")}完整代理设置 / 粘贴新代理…</button>`;
  openPop(anchor, html, { align: "left", extraClass: "is-proxy-pop" });
  _renderInlineProxyList();
}

pop.addEventListener("input", (e) => {
  if (e.target.id === "inlinePxSearch") {
    _inlineProxyState.query = e.target.value || "";
    _renderInlineProxyList();
  }
});

pop.addEventListener("click", async (e) => {
  const grpBtn = e.target.closest("[data-inline-px-grp]");
  if (grpBtn) {
    _inlineProxyState.group = grpBtn.dataset.inlinePxGrp || "all";
    pop.querySelectorAll("[data-inline-px-grp]").forEach((b) => b.classList.toggle("is-active", b === grpBtn));
    _renderInlineProxyList();
    return;
  }
  const fullBtn = e.target.closest("[data-inline-px-full]");
  if (fullBtn) {
    const pid = fullBtn.dataset.inlinePxFull;
    closePop();
    openQuickProxyModal(pid);
    return;
  }
  const applyBtn = e.target.closest("[data-inline-px-apply]");
  if (applyBtn) {
    const proxyId = applyBtn.dataset.inlinePxApply || "";
    const profileId = _inlineProxyState.profileId;
    if (!profileId) return;
    applyBtn.disabled = true;
    try {
      await api(`/profiles/${encodeURIComponent(profileId)}/proxy`, {
        method: "PUT",
        body: JSON.stringify(
          proxyId
            ? { mode: "pool", proxy_id: proxyId, auto_check: false }
            : { mode: "direct", auto_check: false }
        ),
      });
      closePop();
      const px = proxyId ? (state.proxies || []).find((x) => x.id === proxyId) : null;
      toast(px ? `已切换代理：${px.name}` : "已切换为直连模式（系统网络）");
      await refresh({ silent: true });
    } catch (err) {
      toast(err.message || "切换代理失败", true);
      applyBtn.disabled = false;
    }
    return;
  }
});

async function toggleDailyTaskCheck(id) {
  const p = state.profiles.find((x) => x.id === id);
  if (!p) return;
  const nextChecked = !isDailyTaskDoneToday(p);
  const prevTs = p.task_checked_at;
  p.task_checked_at = nextChecked ? new Date().toISOString() : null;
  renderList();
  try {
    const updated = await api(`/profiles/${id}/daily-check`, {
      method: "PATCH",
      body: JSON.stringify({ checked: nextChecked }),
    });
    if (updated && "task_checked_at" in updated) {
      p.task_checked_at = updated.task_checked_at;
      renderList();
    }
  } catch (err) {
    p.task_checked_at = prevTs;
    renderList();
    toast(err.message, true);
  }
}

function beginInlineSeqEdit(id, btnEl) {
  if (!btnEl || btnEl.dataset.editing === "1") return;
  const curSeq = Number(profileSeq(id));
  const eligible = state.profiles.filter((x) => !isPersonalBrowser(x));
  const maxSeq = Math.max(1, eligible.length);
  if (!Number.isFinite(curSeq) || curSeq <= 0) return;

  btnEl.dataset.editing = "1";
  const input = document.createElement("input");
  input.type = "number";
  input.className = "seq-inline-input";
  input.min = "1";
  input.max = String(maxSeq);
  input.value = String(curSeq);
  input.setAttribute("aria-label", "输入目标序号");
  btnEl.replaceWith(input);
  input.focus();
  input.select();

  let settled = false;
  const restore = () => {
    if (settled) return;
    settled = true;
    btnEl.dataset.editing = "0";
    if (input.isConnected) input.replaceWith(btnEl);
  };
  const commit = async () => {
    if (settled) return;
    settled = true;
    btnEl.dataset.editing = "0";
    const raw = Number.parseInt(String(input.value || "").trim(), 10);
    if (!Number.isFinite(raw)) {
      if (input.isConnected) input.replaceWith(btnEl);
      return;
    }
    const target = Math.max(1, Math.min(maxSeq, raw));
    if (target === curSeq) {
      if (input.isConnected) input.replaceWith(btnEl);
      return;
    }
    // Optimistic local reorder matching backend /profiles/{id}/move
    const orderedIds = orderedProfilesList(eligible).map((x) => x.id).filter((pid) => pid !== id);
    orderedIds.splice(target - 1, 0, id);
    const orderMap = new Map(orderedIds.map((pid, idx) => [pid, idx + 1]));
    for (const item of state.profiles) {
      if (orderMap.has(item.id)) item.sort_order = orderMap.get(item.id);
    }
    invalidateProfileSeqCache();
    state.sort = "sequence";
    state.order = "asc";
    saveSortPref();
    const index = filtered().findIndex((p) => p.id === id);
    if (index >= 0) state.pageNo = Math.floor(index / state.pageSize) + 1;
    renderList();

    try {
      await api(`/profiles/${encodeURIComponent(id)}/move`, {
        method: "POST",
        body: JSON.stringify({ position: target }),
      });
      toast(`已移至第 ${target} 位`);
      await refresh({ silent: true });
    } catch (err) {
      toast(err.message || "调整序号失败", true);
      await refresh({ silent: true });
    }
  };

  input.addEventListener("pointerdown", (ev) => ev.stopPropagation());
  input.addEventListener("click", (ev) => ev.stopPropagation());
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      commit();
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      restore();
    }
  });
  input.addEventListener("blur", () => commit());
}

/* 页面头部 / 空状态的动作 */
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]");
  if (!el) return;
  const action = el.dataset.action;
  if (action === "create") openProfileModal();
  else if (action === "export") exportProfiles();
  else if (action === "import") $("importFile").click();
});

function buildProfileMenuHtml(id, { contextMenu = false } = {}) {
  const p = state.profiles.find((x) => x.id === id);
  if (!p) return "";
  const running = p.status === "running";
  const hasCreds = Boolean(p.account_username || p.has_account_password || p.has_totp);
  const batchPrefix = contextMenu && state.selected.size > 1 && state.selected.has(id)
    ? `<div class="pop-title">批量操作（已选 ${state.selected.size} 个窗口）</div>
      <div class="ctx-batch-strip">
        <button type="button" data-batch-menu="launch">${icon("play")}批量打开</button>
        <button type="button" data-batch-menu="stop">${icon("stop")}批量关闭</button>
        <button type="button" data-batch-menu="batch-proxy">${icon("globe")}批量换代理</button>
        <button type="button" data-batch-menu="group">${icon("folder")}批量分组</button>
        <button type="button" data-batch-menu="tags">${icon("tag")}批量标签</button>
      </div>
      <div class="sep"></div>`
    : "";
  const headerHtml = contextMenu
    ? `<div class="pop-title ctx-head"><span class="ellipsis">#${profileSeq(id)} · ${esc(p.name)}</span></div>`
    : "";
  return `${batchPrefix}${headerHtml}
    <button data-cmd="${running ? "stop" : "start"}" data-id="${id}" ${state.busy.has(id) ? "disabled" : ""}>${icon(running ? "stop" : "play")}${running ? "关闭窗口" : "打开窗口"}</button>
    ${running
      ? `<button data-cmd="live-view" data-id="${id}">${icon("expand")}内嵌实时操控（点击/输入/扫码）</button>`
      : `<button data-cmd="start-live" data-id="${id}" ${state.busy.has(id) ? "disabled" : ""}>${icon("expand")}后台静默打开并内嵌操控</button>`}
    <div class="sep"></div>
    <button data-cmd="quick-proxy" data-id="${id}" ${isProfileProxyLocked(p) ? "disabled" : ""}>${icon("globe")}快速切换代理</button>
    <button data-cmd="quick-group" data-id="${id}">${icon("folder")}移动自定义分组</button>
    <button data-cmd="quick-tags" data-id="${id}">${icon("tag")}编辑自定义标签</button>
    ${MODULES.length ? `<button data-cmd="quick-module" data-id="${id}">${icon("layers")}设置所属模块</button>` : ""}
    <div class="sep"></div>
    <button data-cmd="detail" data-id="${id}">${icon("finger")}查看详情</button>
    <button data-cmd="edit" data-id="${id}">${icon("edit")}编辑环境</button>
    ${hasCreds ? `<button data-cmd="autofill" data-id="${id}" ${running ? "" : "disabled"}>${icon("shield")}一键仿真填入账密/2FA</button>` : ""}
    ${p.has_totp ? `<button data-cmd="copy-totp" data-id="${id}">${icon("copy")}复制 2FA 动态码</button>` : ""}
    ${(p.has_email_oauth || p.email_profile_id) ? `<button data-cmd="autofill-email-otp" data-id="${id}">${icon("at")}读取邮箱验证码并填入</button>` : ""}
    <button data-cmd="quick-bind-email" data-id="${id}">${icon("at")}${(p.has_email_oauth || p.email_profile_id) ? "更换/解绑接码邮箱" : "绑定接码邮箱"}</button>
    ${p.sms_phone ? `<button data-cmd="autofill-sms-otp" data-id="${id}">${icon("bolt")}读取短信验证码并填入</button>` : ""}
    <button data-cmd="quick-bind-sms" data-id="${id}">${icon("sliders")}${p.sms_phone ? "更换手机号 / 短信网关" : "绑定手机号 / 短信网关"}</button>
    <button data-cmd="paste-human" data-id="${id}" ${running ? "" : "disabled"}>${icon("bolt")}仿真人工输入文本</button>
    <button data-cmd="warmup" data-id="${id}">${icon("cookie")}Cookie Robot 自动养号</button>
    ${running ? `<button data-cmd="hibernate" data-id="${id}">${icon("layers")}休眠省内存（保留标签页）</button>` : ""}
    <button data-cmd="toggle-pin-resident" data-id="${id}">${icon("pin")}${p.pinned_resident ? "取消常驻锁定" : "常驻锁定（豁免自动换出）"}</button>
    <div class="sep"></div>
    <button data-cmd="duplicate" data-id="${id}">${icon("copy")}复制环境</button>
    <button data-cmd="duplicate-fresh" data-id="${id}">${icon("shuffle")}复制并换新硬件</button>
    <button data-cmd="export-one" data-id="${id}">${icon("export")}导出指纹与配置</button>
    <button data-cmd="export-mskin" data-id="${id}" ${running ? "disabled" : ""}>${icon("lock")}导出加密迁移包 (.mskin)</button>
    ${window.__teamSyncStatus?.enabled ? `<button data-cmd="sync-push" data-id="${id}" ${running ? "disabled" : ""}>${icon("export")}推送到团队云盘</button>
    <button data-cmd="sync-pull" data-id="${id}" ${running ? "disabled" : ""}>${icon("import")}从团队云盘拉取</button>` : ""}
    <button data-cmd="randomize-chromium" data-id="${id}" ${running ? "disabled" : ""}>${icon("shuffle")}重新生成自洽画像</button>
    <div class="sep"></div>
    <button class="danger" data-cmd="trash" data-id="${id}">${icon("trash")}移入回收站</button>`;
}

function openRowMenu(anchor, id) {
  const html = buildProfileMenuHtml(id, { contextMenu: false });
  if (!html) return;
  openPop(anchor, html, { align: "right" });
}
pop.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-cmd]");
  if (!btn) return;
  const { cmd, id } = btn.dataset;
  closePop();
  if (cmd === "start") return startProfile(id);
  if (cmd === "start-live") return startProfile(id, { background: true, openLive: true });
  if (cmd === "live-view") return openLiveViewport(id);
  if (cmd === "stop") return stopProfile(id);
  if (cmd === "detail") return openDetail(id);
  if (cmd === "edit") return openProfileModal(id);
  if (cmd === "quick-module") return openModulePicker([id]);
  if (cmd === "quick-group") return openQuickGroupModal([id]);
  if (cmd === "quick-tags") return openQuickTagsModal(id);
  if (cmd === "quick-proxy") return openQuickProxyModal(id);
  if (cmd === "autofill") return autofillProfileLogin(id);
  if (cmd === "copy-totp") return copyProfileTotp(id);
  if (cmd === "autofill-email-otp") return window.autofillProfileEmailOtp(id);
  if (cmd === "quick-bind-email") return window.openQuickEmailBindModal(id);
  if (cmd === "autofill-sms-otp") return window.autofillProfileSmsOtp(id);
  if (cmd === "quick-bind-sms") return window.openSmsGatewayModal(id);
  if (cmd === "paste-human") return openPasteHumanModal(id);
  if (cmd === "warmup") return openWarmupModal([id]);
  if (cmd === "hibernate" && typeof window.hibernateWindowById === "function") return window.hibernateWindowById(id);
  if (cmd === "toggle-pin-resident" && typeof window.togglePinResidentById === "function") return window.togglePinResidentById(id);
  if (cmd === "duplicate") return duplicateProfile(id);
  if (cmd === "duplicate-fresh") return duplicateProfile(id, { randomizeHardware: true });
  if (cmd === "export-one") return exportProfiles([id]);
  if (cmd === "export-mskin") return window.openBundleExportModal?.(id);
  if (cmd === "sync-push") return window.teamSyncPushProfile?.(id);
  if (cmd === "sync-pull") return window.teamSyncPullProfile?.(id);
  if (cmd === "trash") return trashProfile(id);
  if (cmd === "randomize-chromium") {
    const ok = await askConfirm({
      title: "重新生成自洽指纹画像",
      text: "将为该 Chromium 环境重新生成一套自洽的平台、UA、显卡、屏幕、CPU/内存与噪声画像，Cookie 和登录态保持不变。",
      okText: "重新生成",
    });
    if (!ok) return;
    try {
      await api(`/profiles/${id}/randomize-chromium`, { method: "POST", body: JSON.stringify({ os_family: "auto" }) });
      toast("已重新生成自洽指纹画像");
      await refresh();
    } catch (err) { toast(err.message, true); }
    return;
  }
  if (cmd === "reset") {
    const ok = await askConfirm({
      title: "重置指纹",
      text: "将重新生成一份随机指纹，Cookie 和登录状态保持不变。<br><b>已登录的站点可能要求重新验证。</b>",
      okText: "重置",
      danger: true,
    });
    if (!ok) return;
    try {
      await api(`/profiles/${id}/reset-fingerprint`, { method: "POST" });
      toast("指纹已重置");
      await refresh();
    } catch (err) { toast(err.message, true); }
  }
});

/* 批量 */
$("batchBar").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-batch]");
  if (!btn) return;
  await runBatch(btn.dataset.batch);
});

$("batchMoreBtn")?.addEventListener("click", (e) => {
  const count = state.selected.size;
  if (!count) return;
  openPop(e.currentTarget, `
    <button data-batch-menu="group">${icon("folder")}移入业务分组</button>
    <button data-batch-menu="module">${icon("layers")}设置所属模块</button>
    <button data-batch-menu="tags">${icon("tag")}批量改标签</button>
    <button data-batch-menu="startup">${icon("globe")}批量改启动网址（URL）</button>
    <button data-batch-menu="noise">${icon("shield")}批量切换指纹噪声档位</button>
    <div class="sep"></div>
    <button data-batch-menu="warmup">${icon("cookie")}Cookie Robot 自动养号</button>
    <button data-batch-menu="clear-cache">${icon("bolt")}批量清理缓存（保留登录态）</button>
    <button data-batch-menu="export">${icon("export")}导出配置</button>
  `, { align: "right" });
});

pop.addEventListener("click", async (e) => {
  const item = e.target.closest("[data-batch-menu]");
  if (!item) return;
  const act = item.dataset.batchMenu;
  closePop();
  await runBatch(act);
});

async function postProfilesBatch(action, ids, extra = {}, chunkSize = 200) {
  const list = Array.isArray(ids) ? ids : [];
  if (!list.length) return { ok: 0, affected: 0, failed: 0, failed_ids: [], results: [] };
  const size = Math.max(1, Number(chunkSize) || 200);
  const allResults = [];
  const failedIds = [];
  let ok = 0;
  let failed = 0;
  for (let i = 0; i < list.length; i += size) {
    const chunk = list.slice(i, i + size);
    const res = await api("/profiles/batch", {
      method: "POST",
      body: JSON.stringify({ ...extra, action, ids: chunk }),
    });
    ok += Number(res?.ok || 0);
    failed += Number(res?.failed || 0);
    if (Array.isArray(res?.results)) allResults.push(...res.results);
    if (Array.isArray(res?.failed_ids)) failedIds.push(...res.failed_ids);
  }
  return { ok, affected: ok, failed, failed_ids: failedIds, results: allResults };
}
window.postProfilesBatch = postProfilesBatch;

async function runBatch(action) {
  const ids = [...state.selected];
  if (!ids.length) return;
  if (action === "clear") { state.selected.clear(); renderList(); return; }
  if (action === "export") return exportProfiles(ids);
  if (action === "warmup") return openWarmupModal(ids);
  if (action === "batch-proxy") return openBatchProxyModal(ids);
  if (action === "group" || action === "move") return openQuickGroupModal(ids, { fromBatch: true });
  if (action === "module") return openModulePicker(ids);
  if (action === "tags" || action === "tag") return openBatchTagsModal(ids);
  if (action === "startup") return openBatchStartupModal(ids);
  if (action === "noise") return openBatchNoiseModal(ids);
  if (action === "clear-cache") return runBatchClearCache(ids);

  if (action === "launch" || action === "stop") {
    await runBatchJob(action, ids);
    return;
  }
  if (action === "daily-check" || action === "daily-uncheck") {
    const checked = action === "daily-check";
    try {
      const res = await api("/profiles/daily-check/batch", {
        method: "POST",
        body: JSON.stringify({ ids, checked }),
      });
      const idSet = new Set(ids);
      const nextTs = checked ? (res?.task_checked_at || new Date().toISOString()) : null;
      for (const p of state.profiles) {
        if (idSet.has(p.id)) p.task_checked_at = nextTs;
      }
      state.selected.clear();
      renderList();
      toast(checked ? `已标记 ${res?.updated || ids.length} 个环境今日完成` : `已取消 ${res?.updated || ids.length} 个环境的今日完成标记`);
    } catch (err) {
      toast(err.message, true);
    }
    return;
  }

  if (action === "trash") {
    const ok = await askConfirm({
      title: "移入回收站",
      text: `将选中的 <b>${ids.length}</b> 个环境移入回收站？你可以恢复环境及其浏览数据。`,
      okText: "移入回收站",
    });
    if (!ok) return;
  }

  const body = { action, ids };

  try {
    const { action: _act, ids: _ids, ...extra } = body;
    const data = await postProfilesBatch(action, ids, extra);
    if (action === "trash") {
      const failure = data.results.find((r) => !r.ok);
      for (const result of data.results) if (result.ok) state.selected.delete(result.id);
      let msg = `已移入回收站 ${data.ok} 个`;
      if (failure) msg += `，失败 ${data.failed} 个。${failure.error?.message || "请重试"}`;
      toast(msg, Boolean(failure));
    } else {
      const failure = (data.results || []).find((r) => !r.ok);
      for (const result of (data.results || [])) if (result.ok) state.selected.delete(result.id);
      if (!data.ok) {
        const reason = failure?.error?.message ? `：${failure.error.message}` : "";
        toast(`操作未生效（0 个窗口受影响）${reason}`, true);
      } else if (data.failed > 0) {
        const reason = failure?.error?.message ? `（${failure.error.message}）` : "";
        toast(`完成 ${data.ok} 个，失败 ${data.failed} 个${reason}`, true);
      } else {
        toast(`完成 ${data.ok} 个`);
        state.selected.clear();
      }
    }
    await refresh();
  } catch (err) { toast(err.message, true); }
}

/* ---------------- 环境操作 ---------------- */
async function startProfile(id, opts = {}) {
  const profile = state.profiles.find((p) => p.id === id);
  if (!profile || state.busy.has(id)) return;
  state.busy.add(id);
  const dialog = $("launchMask");
  const visible = () => dialog.open && dialog.dataset.profileId === id;
  dialog.dataset.profileId = id;
  $("launchTitle").textContent = opts.background ? "正在后台启动浏览器" : "正在启动浏览器";
  $("launchName").textContent = profile.name;
  $("launchMeter").hidden = false;
  $("launchStatus").classList.remove("field-error");
  $("launchStatus").textContent = `正在等待 ${engineName(profile)} 确认启动…`;
  $("launchDismiss").textContent = "后台继续";
  openModal("launchMask");
  renderList();
  try {
    const result = await api(`/profiles/${id}/launch`, {
      method: "POST",
      body: JSON.stringify({ background: Boolean(opts.background) }),
    });
    if (visible()) closeModal("launchMask");
    if (Array.isArray(result?.cookie_warnings) && result.cookie_warnings.length) {
      toast(`「${profile.name}」${result.cookie_warnings.join("；")}`, true);
    } else if (!opts.openLive) {
      toast(result?.state === "running" ? `「${profile.name}」已启动` : `「${profile.name}」已提交启动请求`);
    }
  } catch (err) {
    if (visible()) {
      $("launchTitle").textContent = "启动失败";
      $("launchMeter").hidden = true;
      $("launchStatus").classList.add("field-error");
      $("launchStatus").textContent = err.message;
      $("launchDismiss").textContent = "返回列表";
    } else {
      toast(`「${profile.name}」启动失败：${err.message}`, true);
    }
    return;
  } finally {
    state.busy.delete(id);
    await refresh();
  }
  if (opts.openLive) openLiveViewport(id);
  else dockWindowInRightMonitor(id, { expandDock: true, silent: true });
}
async function stopProfile(id) {
  state.busy.add(id); renderList();
  try {
    await api(`/profiles/${id}/stop`, { method: "POST" });
    toast("正在关闭…");
  } catch (err) {
    toast(err.message, true);
  } finally {
    state.busy.delete(id);
    await refresh();
  }
}
async function duplicateProfile(id, { randomizeHardware = false } = {}) {
  try {
    const opts = randomizeHardware
      ? { method: "POST", body: JSON.stringify({ randomize_hardware: true }) }
      : { method: "POST" };
    const data = await api(`/profiles/${id}/duplicate`, opts);
    toast(randomizeHardware ? `已复制并生成新硬件：${data.name}` : `已复制：${data.name}`);
    await refresh();
    revealCreatedProfile(data.id);
  } catch (err) { toast(err.message, true); }
}
async function trashProfile(id) {
  const p = state.profiles.find((x) => x.id === id);
  const ok = await askConfirm({
    title: "移入回收站",
    text: `将「<b>${esc(p?.name || "")}</b>」移入回收站？你可以恢复环境及其浏览数据。`,
    okText: "移入回收站",
  });
  if (!ok) return;
  try {
    await api(`/profiles/${encodeURIComponent(id)}/trash`, { method: "POST" });
    toast("已移入回收站");
    state.selected.delete(id);
    await refresh();
  } catch (err) { toast(err.message, true); }
}

if ($("trashBtn")) $("trashBtn").onclick = () => go("trash");
if ($("tableImportBtn")) $("tableImportBtn").onclick = () => window.openTableImportModal?.();
if ($("moreToolsBtn")) {
  $("moreToolsBtn").onclick = (e) => {
    const syncOn = Boolean(window.__teamSyncStatus?.enabled);
    openPop(e.currentTarget, `
      <button data-more-tool="table-import">${icon("import")}表格批量导入（Excel / CSV）</button>
      <button data-more-tool="batch-local-dir">${icon("import")}批量导入本地目录（Chromium / AdsPower / 比特等）</button>
      <button data-more-tool="table-export">${icon("export")}导出表格（Excel / CSV）</button>
      <button data-more-tool="bundle-import">${icon("lock")}导入加密迁移包 (.mskin)</button>
      ${syncOn ? `<button data-more-tool="sync-now">${icon("refresh")}立即同步团队窗口</button>` : ""}
      <div class="sep"></div>
      <button data-more-tool="import">${icon("import")}导入配置（JSON）</button>
      <button data-more-tool="export">${icon("export")}导出全部配置（JSON）</button>
      <div class="sep"></div>
      <button data-more-tool="trash">${icon("trash")}回收站</button>
    `, { align: "right" });
    pop.querySelectorAll("[data-more-tool]").forEach((btn) => {
      btn.onclick = () => {
        closePop();
        const act = btn.dataset.moreTool;
        if (act === "table-import") window.openTableImportModal?.();
        else if (act === "batch-local-dir") window.openBatchLocalDirModal?.();
        else if (act === "table-export") window.openTableExportModal?.();
        else if (act === "bundle-import") window.openBundleImportModal?.();
        else if (act === "sync-now") window.teamSyncNow?.();
        else if (act === "import") $("importFile").click();
        else if (act === "export") exportProfiles();
        else if (act === "trash") go("trash");
      };
    });
  };
}
