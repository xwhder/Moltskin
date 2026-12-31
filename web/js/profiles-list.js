/* Profiles list: brand marks, table/card rendering, filtering, sorting, column resizing, selection & drag reorder. */
/* ---------------- 表格列 ---------------- */
const TEXT_SEARCH_OPS = [
  ["contains", "包含"],
  ["not_contains", "不包含"],
  ["equals", "等于"],
];
const SEQ_SEARCH_OPS = [
  ["range", "范围"],
  ["equals", "等于"],
  ["gt", "大于"],
  ["lt", "小于"],
  ["gte", "大于等于"],
  ["lte", "小于等于"],
];
const DEFAULT_SEARCH_PLACEHOLDER = "搜索名称、备注或 IP…";
const SEQ_SEARCH_PLACEHOLDER = "输入序号，如 10-50、1,5…";

function syncSearchControlsForField() {
  const opEl = $("searchOp");
  const inputEl = $("searchInput");
  const isSeq = state.field === "sequence";
  const ops = isSeq ? SEQ_SEARCH_OPS : TEXT_SEARCH_OPS;
  if (opEl) {
    opEl.innerHTML = ops.map(([val, lbl]) => `<option value="${val}">${lbl}</option>`).join("");
    if (!ops.some(([val]) => val === state.op)) {
      state.op = isSeq ? "range" : "contains";
    }
    opEl.value = state.op;
  }
  if (inputEl) {
    inputEl.placeholder = isSeq ? SEQ_SEARCH_PLACEHOLDER : DEFAULT_SEARCH_PLACEHOLDER;
  }
}

function matchesSequenceQuery(rawSeq, op, rawQuery) {
  const seq = Number(rawSeq);
  if (!Number.isFinite(seq) || seq <= 0) return false;
  const normalized = String(rawQuery || "")
    .replace(/[，、；]/g, ",")
    .replace(/[～—–－]/g, "-")
    .replace(/＞/g, ">")
    .replace(/＜/g, "<")
    .replace(/＝/g, "=")
    .trim();
  if (!normalized) return true;

  if (op === "gt" || op === "lt" || op === "gte" || op === "lte") {
    const cleaned = normalized.replace(/^[><=\s]+/, "");
    const num = Number.parseInt(cleaned, 10);
    if (!Number.isFinite(num) || !/^\d+$/.test(cleaned)) return false;
    if (op === "gt") return seq > num;
    if (op === "lt") return seq < num;
    if (op === "gte") return seq >= num;
    return seq <= num;
  }

  if (op === "equals") {
    const parts = normalized.split(/[,\s]+/).filter(Boolean);
    let hasValid = false;
    for (const part of parts) {
      if (/^\d+$/.test(part)) {
        hasValid = true;
        if (seq === Number.parseInt(part, 10)) return true;
      }
    }
    return hasValid ? false : false;
  }

  // range (default): supports 10-50, 10-, -50, 1,5,10-20, >100, >=10, <50, <=50
  const tokens = normalized.split(/[,\s]+/).filter(Boolean);
  for (const tok of tokens) {
    let m;
    if ((m = tok.match(/^(\d+)-(\d+)$/))) {
      const a = Number.parseInt(m[1], 10);
      const b = Number.parseInt(m[2], 10);
      if (seq >= Math.min(a, b) && seq <= Math.max(a, b)) return true;
    } else if ((m = tok.match(/^(\d+)-$/))) {
      if (seq >= Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^-(\d+)$/))) {
      if (seq <= Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^>=(\d+)$/))) {
      if (seq >= Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^<=(\d+)$/))) {
      if (seq <= Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^>(\d+)$/))) {
      if (seq > Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^<(\d+)$/))) {
      if (seq < Number.parseInt(m[1], 10)) return true;
    } else if ((m = tok.match(/^=?(\d+)$/))) {
      if (seq === Number.parseInt(m[1], 10)) return true;
    }
  }
  return false;
}

function dailyTaskFeatureActive() {
  return Boolean(state.columns.daily_task || state.columns.task_checked_at);
}

function dayDiffFromToday(rawTs) {
  if (!rawTs) return null;
  const dt = new Date(rawTs);
  if (Number.isNaN(dt.getTime())) return null;
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const targetStart = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate()).getTime();
  return Math.round((todayStart - targetStart) / 86400000);
}

function isDailyTaskDoneToday(p) {
  return dayDiffFromToday(p?.task_checked_at) === 0;
}

function formatTaskCheckedAtText(rawTs) {
  const diff = dayDiffFromToday(rawTs);
  if (diff === null) return "—";
  const dt = new Date(rawTs);
  const hh = String(dt.getHours()).padStart(2, "0");
  const mm = String(dt.getMinutes()).padStart(2, "0");
  if (diff === 0) return `今天 ${hh}:${mm}`;
  if (diff === 1) return `昨天 ${hh}:${mm}`;
  if (diff > 1 && diff < 7) return `${diff} 天前`;
  return fmtTime(rawTs);
}

function formatTaskCheckedAtHtml(rawTs) {
  const diff = dayDiffFromToday(rawTs);
  if (diff === null) return '<span class="dim">—</span>';
  const dt = new Date(rawTs);
  const label = formatTaskCheckedAtText(rawTs);
  const cls = diff === 0 ? "task-done-time is-today" : "task-done-time";
  return `<time class="${cls}" datetime="${esc(rawTs)}" title="${esc(dt.toLocaleString("zh-CN"))}">${esc(label)}</time>`;
}

function dailyTaskCellHtml(p) {
  const doneToday = isDailyTaskDoneToday(p);
  const prevText = p.task_checked_at && !doneToday ? `（上次完成：${formatTaskCheckedAtText(p.task_checked_at)}，已按天自动重置）` : "";
  const title = doneToday
    ? `今日已完成（${formatTaskCheckedAtText(p.task_checked_at)}），点击取消`
    : `点击标记今日完成${prevText}`;
  return `<td class="daily-task-cell">
    <button type="button" class="daily-check-btn ${doneToday ? "is-done" : ""}" data-action="toggle-daily-task" data-id="${p.id}" aria-pressed="${doneToday ? "true" : "false"}" aria-label="${esc(title)}" title="${esc(title)}">
      <svg class="daily-check-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3.5 8.5 6.6 11.4 12.6 4.8"/></svg>
    </button>
  </td>`;
}

function visibleProfileColKeys() {
  const c = state.columns;
  const keys = [];
  if (c.sequence) keys.push("sequence");
  if (c.daily_task) keys.push("daily_task");
  keys.push("name");
  if (c.custom_group) keys.push("custom_group");
  if (c.tags) keys.push("tags");
  if (c.proxy) keys.push("proxy");
  if (c.group && MODULES.length) keys.push("group");
  if (c.last_opened) keys.push("last_opened");
  if (c.task_checked_at) keys.push("task_checked_at");
  if (c.remark) keys.push("remark");
  if (c.created) keys.push("created_at");
  if (c.config) keys.push("config");
  if (c.browser_version) keys.push("browser_version");
  return keys;
}

let _lastActionsColW = 114;
function effectiveActionsWidth(pageItems) {
  if (Array.isArray(pageItems)) {
    const hasRunning = pageItems.some((p) => p.status === "running" && !state.busy.has(p.id));
    _lastActionsColW = hasRunning ? 188 : 114;
  }
  return _lastActionsColW;
}

function syncProfileTableScrollShadow() {
  const scroller = $("profileTable")?.closest(".list-scroll");
  if (!scroller) return;
  const hasRightOverflow = scroller.scrollWidth - scroller.clientWidth - scroller.scrollLeft > 2;
  scroller.classList.toggle("has-right-shadow", hasRightOverflow);
}

function syncProfileTableWidth(pageItems) {
  const table = $("profileTable");
  if (!table) return;
  const actionsW = effectiveActionsWidth(pageItems);
  const total = 32 + actionsW + visibleProfileColKeys().reduce((sum, k) => sum + colWidthPx(k), 0);
  table.style.setProperty("--table-total-w", `${total}px`);
  table.style.setProperty("--actions-col-min", `${actionsW}px`);
  syncProfileTableScrollShadow();
}

function theadHtml(pageItems = []) {
  const c = state.columns;
  const actionsW = effectiveActionsWidth(pageItems);
  const resizer = (colKey) =>
    `<span class="col-resizer" data-resize-col="${colKey}" title="拖动调整列宽，双击恢复默认" aria-hidden="true"></span>`;
  const thStyle = (colKey) => {
    const w = colWidthPx(colKey);
    return `style="width:${w}px;--column-width:${w}px"`;
  };
  const sortBtn = (key, label, colKey = key, extraCls = "") => {
    const active = state.sort === key;
    const order = state.order === "desc" ? "descending" : "ascending";
    const dirCls = active ? (state.order === "desc" ? " is-desc" : " is-asc") : "";
    return `<th class="sortable resizable ${active ? "sorted" : ""}${dirCls}${extraCls ? " " + extraCls : ""}" data-sort="${key}" data-col="${colKey}" aria-sort="${active ? order : "none"}" ${thStyle(colKey)}>
      <button type="button" class="column-sort"><span class="th-label">${label}</span>
        <span class="sort" aria-hidden="true"><i class="up"></i><i class="down"></i></span>
      </button>${resizer(colKey)}</th>`;
  };
  const plainTh = (colKey, label, opts = {}) => {
    const cls = ["resizable", opts.cls || ""].filter(Boolean).join(" ");
    const titleAttr = opts.title ? ` title="${esc(opts.title)}"` : "";
    return `<th class="${cls}" data-col="${colKey}" ${thStyle(colKey)}${titleAttr}><span class="th-label">${label}</span>${resizer(colKey)}</th>`;
  };
  return `
    <th class="col-select" style="width:32px;--column-width:32px"><input type="checkbox" id="selectAll" aria-label="全选"></th>
    ${c.sequence ? sortBtn("sequence", "序号", "sequence", "col-seq") : ""}
    ${c.daily_task ? plainTh("daily_task", "今日任务", { cls: "col-daily-task", title: "按天自动重置的每日任务打卡（点击切换今日完成状态）" }) : ""}
    ${sortBtn("name", "窗口名称", "name")}
    ${c.custom_group ? plainTh("custom_group", "分组") : ""}
    ${c.tags ? plainTh("tags", "标签") : ""}
    ${c.proxy ? plainTh("proxy", "代理 IP") : ""}
    ${c.group && MODULES.length ? plainTh("group", "所属模块") : ""}
    ${c.last_opened ? sortBtn("last_opened", "最近打开时间", "last_opened") : ""}
    ${c.task_checked_at ? sortBtn("task_checked_at", "完成时间", "task_checked_at") : ""}
    ${c.remark ? plainTh("remark", "备注") : ""}
    ${c.created ? sortBtn("created_at", "创建时间", "created_at") : ""}
    ${c.config ? plainTh("config", "配置") : ""}
    ${c.browser_version ? plainTh("browser_version", "上次启动版本", { title: "上次成功启动的浏览器内核版本" }) : ""}
    <th class="col-actions" data-col="actions" style="width:auto;min-width:${actionsW}px;--column-width:${actionsW}px">操作</th>`;
}

/* ---------------- 列表逻辑 ---------------- */
function filtered() {
  const q = state.q.trim().toLowerCase();
  let list = state.profiles;

  // 防御性排除内置默认个人浏览器（仅作 CLI / MCP 零参数后台目标，不展示在窗口列表）
  list = list.filter((p) => !isPersonalBrowser(p));
  if (state.tab === "running") list = list.filter((p) => p.status === "running");
  else if (state.tab === "stopped") list = list.filter((p) => p.status !== "running");
  else if (state.tab === "crashed") list = list.filter((p) => p.status === "crashed" || p.status === "proxy_failed");
  else if (state.tab === "unopened") list = list.filter((p) => !p.last_opened_at);

  if (state.groupId === "__none__") list = list.filter((p) => !p.group);
  else if (state.groupId) list = list.filter((p) => p.group?.id === state.groupId);
  if (state.moduleKey === "__none__") list = list.filter((p) => profileModulesOf(p).length === 0);
  else if (state.moduleKey) list = list.filter((p) => profileModulesOf(p).includes(state.moduleKey));

  if (state.tag) list = list.filter((p) => (p.tags || []).includes(state.tag));

  if (dailyTaskFeatureActive()) {
    if (state.taskStatus === "checked") list = list.filter((p) => isDailyTaskDoneToday(p));
    else if (state.taskStatus === "unchecked") list = list.filter((p) => !isDailyTaskDoneToday(p));

    if (state.taskDate === "today") list = list.filter((p) => dayDiffFromToday(p.task_checked_at) === 0);
    else if (state.taskDate === "yesterday") list = list.filter((p) => dayDiffFromToday(p.task_checked_at) === 1);
    else if (state.taskDate === "7d") {
      list = list.filter((p) => {
        const d = dayDiffFromToday(p.task_checked_at);
        return d !== null && d >= 0 && d < 7;
      });
    } else if (state.taskDate === "never") list = list.filter((p) => !p.task_checked_at);
  }

  if (q) {
    if (state.field === "sequence") {
      list = list.filter((p) => matchesSequenceQuery(profileSeq(p.id), state.op, state.q));
    } else {
      const match = (p) => {
        const values = {
          name: p.name,
          remark: p.remark,
          proxy: [p.proxy?.name, p.proxy?.exit_ip, p.proxy?.group_name].filter(Boolean).join(" "),
          custom_group: p.group?.name || "",
          tags: (p.tags || []).join(" "),
          group: moduleLabelsText(p),
        };
        const pool = state.field === "all" ? Object.values(values) : [values[state.field] || ""];
        const matches = (v) => {
          const text = String(v).toLowerCase();
          if (state.op === "equals") return text === q;
          return text.includes(q);
        };
        return state.op === "not_contains" ? !pool.some(matches) : pool.some(matches);
      };
      list = list.filter(match);
    }
  }

  const dir = state.order === "asc" ? 1 : -1;
  const key = {
    sequence: (p) => profileSeq(p.id),
    name: (p) => p.name,
    created_at: (p) => p.created_at,
    last_opened: (p) => p.last_opened_at || "",
    task_checked_at: (p) => p.task_checked_at || "",
    open_count: (p) => p.open_count || 0,
  }[state.sort];
  if (key) {
    list = list.toSorted((a, b) => {
      const av = key(a), bv = key(b);
      if (av === bv) return 0;
      if ((state.sort === "last_opened" || state.sort === "task_checked_at") && (!av || !bv)) return av ? -1 : 1;
      return av > bv ? dir : -dir;
    });
  }
  return list;
}

function isPersonalBrowser(p) {
  return Boolean(p && p.id === "pf_default_personal");
}
function selectableProfiles(list) {
  return list.filter((p) => !isPersonalBrowser(p));
}

function statusHtml(p) {
  if (p.status !== "running" && p.hibernated_at) {
    const tabCnt = Array.isArray(p.hibernated_tabs) ? p.hibernated_tabs.length : 0;
    const label = tabCnt > 0 ? `已休眠 · ${tabCnt}页` : "已休眠";
    return `<span class="status" title="已保存标签页与 Cookie 并释放内存，点击打开自动恢复"><span class="dot-s s-ready" aria-hidden="true"></span>${esc(label)}</span>`;
  }
  const unopened = p.status === "ready" && !p.last_opened_at && !p.open_count;
  const st = unopened ? ["未打开", "s-ready"] : STATUS[p.status] || [p.status, "s-ready"];
  const pinSuffix = p.pinned_resident ? " · 常驻" : "";
  return `<span class="status"><span class="dot-s ${st[1]}" aria-hidden="true"></span>${esc(st[0] + pinSuffix)}</span>`;
}

function engineName() {
  return "Moltskin Chromium";
}

function fontsLabel(p) {
  return p.local_fonts === "restricted" ? "禁止枚举" : "站点授权";
}


const BARE_BRAND_RULES = [
  [/\b(cli-)?github\b/, "b-github", "#181717"],
  [/\b(cli-)?(xhs|xiaohongshu)\b|小红书/, "b-xiaohongshu", "#FF2442"],
  [/\b(cli-)?(amz|amazon)\b|亚马逊/, "b-amazon-color", "#FF9900"],
  [/\b(cli-)?(hn|hacker\s?news|ycombinator)\b/, "b-ycombinator", "#FF6600"],
  [/\b(cli-)?(bili|bilibili)\b|b站/, "b-bilibili", "#00A1D6"],
  [/\b(cli-)?(douyin|tiktok|tiktok_shop)\b|抖音/, "b-tiktok-color", "#09090b"],
  [/\b(cli-)?(yt|youtube)\b/, "b-youtube", "#FF0000"],
  [/\b(cli-)?(ig|instagram)\b/, "b-instagram", "#E4405F"],
  [/\b(cli-)?reddit\b/, "b-reddit", "#FF4500"],
  [/\b(cli-)?linkedin\b/, "b-linkedin", "#0A66C2"],
  [/\b(cli-)?(fb|facebook)\b/, "b-facebook", "#0866FF"],
  [/\b(cli-)?discord\b/, "b-discord", "#5865F2"],
  [/\b(cli-)?telegram\b/, "b-telegram", "#26A5E4"],
  [/\b(cli-)?pinterest\b/, "b-pinterest", "#E60023"],
  [/\b(cli-)?threads\b/, "b-threads", "#09090b"],
  [/\bchatgpt\b|\bopenai\b/, "b-chatgpt", "#0d0d0d"],
  [/\bclaude\b/, "b-claude", "#D97757"],
  [/\bgemini\b/, "b-gemini-color", "#4285F4"],
  [/\bgrok\b/, "b-grok", "#09090b"],
  [/\bperplexity\b/, "b-perplexity", "#20808D"],
  [/\bdeepseek\b/, "b-deepseek", "#4D6BFE"],
  [/\bmuse\b/, "b-muse-color", "#0064E0"],
  [/\bcue\b|\bmanus\b/, "b-cue-color", "#429DFA"],
  [/\bhark\b/, "b-hark", "#18181b"],
  [/\bdoubao\b|\bxiaodou\b|豆包|小豆/, "img:/assets/brands/doubao.png", "#3b82f6"],
  [/\b(cli-x|twitter)\b|^x$|^x\s*[·\-]/, "b-x", "#09090b"],
  [/\bshopify\b/, "b-shopify", "#5E8E3E"],
  [/\bshopee\b/, "b-shopee", "#EE4D2D"],
  [/\btemu\b/, "b-temu", "#FB7701"],
  [/\bebay\b/, "b-ebay", "#0064D2"],
  [/\betsy\b/, "b-etsy", "#F1641E"],
  [/\bwalmart\b/, "b-walmart", "#0071CE"],
  [/\bgoogle\b|\bgmail\b/, "b-google", "#4285F4"],
  [/\boutlook\b/, "b-outlook", "#0078D4"],
  [/\bproton(mail)?\b/, "b-protonmail", "#6D4AFF"],
  [/\byahoo\b/, "b-yahoo", "#6001D2"],
];

function matchBareBrandSpec(input) {
  const candidates = [];
  if (typeof input === "string") {
    candidates.push(input);
  } else if (input && typeof input === "object") {
    if (input.name) candidates.push(String(input.name));
    if (Array.isArray(input.social_platforms)) candidates.push(...input.social_platforms.map(String));
    if (input.social_platform) candidates.push(...String(input.social_platform).split(","));
  }
  for (const raw of candidates) {
    const s = String(raw || "").trim();
    if (!s) continue;
    const low = s.toLowerCase();
    for (const [re, sym, color] of BARE_BRAND_RULES) {
      if (re.test(low)) return { kind: "brand", sym, color };
    }
    if (/数据采集|采集|scraper|crawler|collect|^cli[-_\s]/i.test(s)) {
      return { kind: "cli" };
    }
  }
  return null;
}

const _DARK_MONO_COLORS = new Set(["#000", "#000000", "#09090b", "#0f172a", "#111", "#111111", "#111827", "#18181b", "#1f2937", "#27272a"]);

window.bareBrandMarkHtml = function bareBrandMarkHtml(input, cls = "mem-row-ico is-bare", fallbackNeutral = true) {
  const hit = matchBareBrandSpec(input);
  if (hit?.kind === "brand") {
    if (String(hit.sym || "").startsWith("img:")) {
      return `<span class="${cls}" aria-hidden="true"><img class="brand-ico brand-ico-img" src="${hit.sym.slice(4)}" alt=""></span>`;
    }
    const monoCls = _DARK_MONO_COLORS.has(String(hit.color || "").trim().toLowerCase()) ? " is-dark-mono" : "";
    return `<span class="${cls}${monoCls}" style="color:${hit.color}" aria-hidden="true"><svg class="brand-ico"><use href="#${hit.sym}"/></svg></span>`;
  }
  if (hit?.kind === "cli") {
    return `<span class="${cls} is-dark-mono" style="color:#27272a" aria-hidden="true"><svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><polyline points="7 10 10.5 13 7 16"/><line x1="13" y1="16" x2="17" y2="16"/></svg></span>`;
  }
  if (!fallbackNeutral) return "";
  return `<span class="${cls} is-neutral-bare" aria-hidden="true"><svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="4" width="19" height="16" rx="2.5"/><path d="M2.5 9h19"/><path d="M6 6.5h.01M9 6.5h.01"/></svg></span>`;
};

function profileRowIconHtml(p) {
  return window.bareBrandMarkHtml(p, "profile-row-ico", false);
}

function lastOpenedHtml(value) {
  if (!value) return '<span class="dim">从未打开</span>';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const seconds = String(date.getSeconds()).padStart(2, "0");
  return `<time class="last-opened" datetime="${esc(value)}" title="${esc(date.toLocaleString("zh-CN"))}">${fmtTime(value)}:${seconds}</time>`;
}

function lastBrowserVersion(p) {
  return p.browser_version || (p.open_count ? "暂无版本记录" : "尚未启动");
}

function rowHtml(p, index) {
  const proxy = proxyLabel(p);
  const c = state.columns;
  const cfg = [p.chromium_version ? "Chromium " + p.chromium_version : "Chromium", chromiumConfigSummary(p),
    "字体" + fontsLabel(p), p.media_capture === "blocked" && "音视频采集已阻止",
    p.geolocation === "blocked" ? "位置已阻止" : p.geolocation === "auto" ? "代理定位拟真" : p.geolocation === "custom" ? "自定义定位" : null,
    p.webrtc_policy === "proxy"
      ? (p.webrtc_public_ip ? `WebRTC 代理保护 (${p.webrtc_public_ip})` : "WebRTC 代理保护")
      : p.webrtc_policy === "forward" ? "WebRTC 转发模式"
      : p.webrtc_policy === "local" ? "WebRTC 本地真实接口"
      : p.webrtc_policy === "disabled" ? "禁用非代理UDP" : null,
    p.chromium_do_not_track === "on" ? "DNT: 1" : p.chromium_do_not_track === "off" ? "DNT 关" : null,
    p.chromium_gpu_mode === "disabled" ? "GPU 禁用" : p.chromium_gpu_mode === "enabled" ? "GPU 强制开启" : null,
    p.canvas_readback === "blocked" && "Canvas 读取受限", p.webgl_debug_info === "blocked" && "WebGL 显卡信息受限",
    p.chromium_hardware_concurrency && p.chromium_hardware_concurrency + " 核",
    p.chromium_device_memory && p.chromium_device_memory + " GiB",
    p.hardware_reporting === "limited" && "硬件读数受限", p.chromium_mute_audio && "静音", p.chromium_renderer_limit && p.chromium_renderer_limit + " 个渲染进程"].filter(Boolean).join(" · ");
  return `<tr class="${state.selected.has(p.id) ? "selected" : ""}" data-profile-id="${p.id}" draggable="true">
    <td class="col-select"><input type="checkbox" data-select="${p.id}" ${state.selected.has(p.id) ? "checked" : ""} aria-label="选择 ${esc(p.name)}"></td>
    ${c.sequence ? `<td class="dim seq-cell" title="点击数字修改序号，或拖动行调整顺序"><button type="button" class="seq-num-btn" data-action="edit-seq" data-id="${p.id}" title="点击输入目标序号">${profileSeq(p.id)}</button></td>` : ""}
    ${c.daily_task ? dailyTaskCellHtml(p) : ""}
    <td class="profile-identity">
      <div class="cell-name">
        <div class="cell-name-top">
          ${profileRowIconHtml(p)}
          <button type="button" class="txt" data-action="detail" data-id="${p.id}" aria-haspopup="dialog" title="${esc(p.name)}">${esc(p.name)}</button>
          ${agentControlBadge(p)}
        </div>
        <span class="profile-meta">${statusHtml(p)}<span class="profile-engine" title="${esc(cfg)}" translate="no">Chromium</span>${socialRowBadges(p)}${typeof window.teamSyncRowBadge === "function" ? window.teamSyncRowBadge(p) : ""}</span>
      </div>
    </td>
    ${c.custom_group ? `<td>
      <div class="group-cell" data-action="quick-group" data-id="${p.id}" title="${p.group?.name ? esc(`分组：${p.group.name}（点击切换或新建分组）`) : "点击归入或新建自定义分组"}">
        <span class="group-cell-pill${p.group?.name ? " assigned" : ""}">${icon("folder")}<span class="ellipsis">${esc(p.group?.name || "未分组")}</span></span>
        <button type="button" class="group-edit-btn" data-action="quick-group" data-id="${p.id}" aria-label="修改分组" title="修改分组">${icon("edit")}</button>
      </div>
    </td>` : ""}
    ${c.tags ? `<td>
      <div class="tags-cell" data-action="quick-tags" data-id="${p.id}" title="${(p.tags || []).length ? esc(`标签：${p.tags.join("、")}（点击编辑）`) : "点击添加自定义标签"}">
        <div class="tags-cell-list">${(p.tags || []).length
          ? p.tags.slice(0, 3).map((t) => `<span class="tag">${esc(t)}</span>`).join("")
            + (p.tags.length > 3 ? `<span class="tag dim">+${p.tags.length - 3}</span>` : "")
          : `<span class="tags-empty-hint">+ 标签</span>`}</div>
        <button type="button" class="tags-edit-btn" data-action="quick-tags" data-id="${p.id}" aria-label="编辑标签" title="编辑标签">${icon("edit")}</button>
      </div>
    </td>` : ""}
    ${c.proxy ? `<td>
      <div class="ip-cell">
        <div class="ip-cell-trigger" data-action="inline-proxy-pop" data-id="${p.id}" data-seq="${profileSeq(p.id)}" role="button" tabindex="0" title="${(p.status === "running" || p.status === "starting" || p.status === "stopping" || state.busy.has(p.id)) ? "窗口运行中，关闭后可切换代理" : "点击快速切换代理（或点右侧铅笔自定义/粘贴代理）"}">
          ${proxy.badgeHtml || `<span class="badge">${proxy.flag || icon("globe")}</span>`}
          <div class="stack">
            ${proxy.directIp
              ? `<span class="ip-head"><span class="addr" title="${esc(proxy.text)}">${esc(proxy.text)}</span>${proxy.directCountry ? `<span class="geo" title="${esc(proxy.directCountry)}">${esc(proxy.directCountry)}</span>` : ""}</span>
                 <span class="ip-exit" title="${esc(proxy.directIp)}">${esc(proxy.directIp)}</span>`
              : `<span class="addr" title="${esc(proxy.text)}">${esc(proxy.text)}</span>
                 ${proxy.geo ? `<span class="geo" title="${esc(proxy.geo)}">${esc(proxy.geo)}</span>` : ""}`}
          </div>
          <span class="ip-switch-caret" aria-hidden="true">${icon("chev")}</span>
        </div>
        <button type="button" class="ip-edit-btn" data-action="quick-proxy" data-id="${p.id}" data-seq="${profileSeq(p.id)}" aria-label="完整代理设置" title="完整代理设置 / 粘贴新代理">${icon("edit")}</button>
      </div>
    </td>` : ""}
    ${c.group && MODULES.length ? `<td>
      <div class="group-cell" data-action="quick-module" data-id="${p.id}" title="点击设置所属模块（支持多选）">
        <div class="module-pills-wrap">${profileModulesOf(p).length
          ? profileModulesOf(p).map((k) => `<span class="group-cell-pill assigned">${icon("folder")}<span class="ellipsis">${esc(moduleLabel(k))}</span></span>`).join("")
          : `<span class="group-cell-pill"><span class="ellipsis">未选择</span></span>`}</div>
        <button type="button" class="group-edit-btn" data-action="quick-module" data-id="${p.id}" aria-label="修改所属模块" title="修改所属模块">${icon("edit")}</button>
      </div>
    </td>` : ""}
    ${c.last_opened ? `<td class="muted nowrap">${lastOpenedHtml(p.last_opened_at)}</td>` : ""}
    ${c.task_checked_at ? `<td class="muted nowrap">${formatTaskCheckedAtHtml(p.task_checked_at)}</td>` : ""}
    ${c.remark ? `<td class="muted ellipsis" title="${esc(p.remark || "")}">${esc(p.remark || "—")}</td>` : ""}
    ${c.created ? `<td class="muted nowrap">${esc(fmtTime(p.created_at))}</td>` : ""}
    ${c.config ? `<td>
      <div class="cfg">
        ${icon("finger")}
        <div class="stack">
          <span title="${esc(cfg)}" style="font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(cfg)}</span>
          <span class="sub">打开 ${p.open_count || 0} 次</span>
        </div>
      </div>
    </td>` : ""}
    ${c.browser_version ? `<td class="muted nowrap">${esc(lastBrowserVersion(p))}</td>` : ""}
    <td class="col-actions">
      <div class="action-cell">
        ${openBtn(p)}
        <button class="icon-btn" data-menu="${p.id}" aria-label="更多操作">${icon("more")}</button>
      </div>
    </td>
  </tr>`;
}

function openBtn(p) {
  const running = p.status === "running";
  const busy = state.busy.has(p.id);
  const liveBtn = running && !busy
    ? `<button type="button" class="live-btn" data-action="live-view" data-id="${p.id}" title="在 Moltskin 内嵌视口实时查看并操控（可点击、输入、扫码）"><svg class="i" aria-hidden="true"><use href="#i-window"/></svg>内嵌操控</button>`
    : "";
  return `${liveBtn}<button class="open-btn ${running ? "stop" : ""}" data-action="${running ? "stop" : "start"}" data-id="${p.id}" ${busy ? 'disabled aria-label="正在处理"' : ""}>
    ${busy ? '<span class="spinner"></span>' : (running ? "关闭" : "打开")}
  </button>`;
}

function cardHtml(p) {
  const proxy = proxyLabel(p);
  return `<article class="env-card ${state.selected.has(p.id) ? "selected" : ""}" data-profile-id="${p.id}">
    <div class="env-card-head">
      <input type="checkbox" data-select="${p.id}" ${state.selected.has(p.id) ? "checked" : ""} aria-label="选择 ${esc(p.name)}">
      <div class="grow">
        <button type="button" class="env-card-name" data-action="detail" data-id="${p.id}" aria-haspopup="dialog">${esc(p.name)}</button>
        <div class="env-card-sub">${engineName(p)} · <button type="button" class="card-group-link" data-action="quick-group" data-id="${p.id}" title="点击切换自定义分组">${esc(p.group?.name || "未分组")}</button>${MODULES.length ? ` · <button type="button" class="card-group-link" data-action="quick-module" data-id="${p.id}" title="点击设置所属模块">${esc(moduleLabelsText(p))}</button>` : ""}${(parseProfilePlatforms(p).length > 0 || p.account_username) && !p.has_account_password ? ` · <button type="button" class="cred-pending-pill" data-action="edit-credentials" data-id="${p.id}" title="点击填写该窗口的账号与密码">账号密码待输入中</button>` : ""}${(p.has_email_oauth || p.email_profile_id) && typeof formatBoundEmailBadgeLabel === "function" ? ` · <button type="button" class="mini-act" data-action="bound-email-menu" data-id="${p.id}">${esc(formatBoundEmailBadgeLabel(p))}</button>` : ""}${p.sms_phone && typeof formatBoundSmsBadgeLabel === "function" ? ` · <button type="button" class="mini-act" data-action="bound-sms-menu" data-id="${p.id}">${esc(formatBoundSmsBadgeLabel(p))}</button>` : ""}</div>
      </div>
      ${statusHtml(p)}
    </div>
    <div class="env-card-meta">
      <div><span class="k">代理</span><button type="button" class="v mono card-group-link" data-action="inline-proxy-pop" data-id="${p.id}" data-seq="${profileSeq(p.id)}" title="点击快速切换代理">${esc(proxy.text)}${proxy.geo ? ` · ${esc(proxy.geo)}` : ""}</button></div>
      <div><span class="k">指纹设置</span><span class="v">${esc(chromiumConfigSummary(p))}</span></div>
      <div><span class="k">打开次数</span><span class="v">${p.open_count || 0} 次</span></div>
      <div><span class="k">上次版本</span><span class="v">${esc(lastBrowserVersion(p))}</span></div>
      <div><span class="k">最近打开</span><span class="v">${lastOpenedHtml(p.last_opened_at)}</span></div>
    </div>
    <div class="env-card-tags" data-action="quick-tags" data-id="${p.id}" style="cursor:pointer" title="点击编辑标签">${(p.tags || []).length ? p.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("") : `<span class="tags-empty-hint">+ 标签</span>`}</div>
    <div class="env-card-foot">
      ${openBtn(p)}
      <button class="icon-btn" data-menu="${p.id}" aria-label="更多操作">${icon("more")}</button>
    </div>
  </article>`;
}

// Preserve filters and explicit sort choices, including when creating from a later page.
function revealCreatedProfile(id) {
  if (!id || state.page !== "windows") return;
  const index = filtered().findIndex((p) => p.id === id);
  if (index < 0) return;
  const page = Math.floor(index / state.pageSize) + 1;
  if (state.pageNo !== page) {
    state.pageNo = page;
    renderList();
  }
  const list = $(state.view === "table" ? "rows" : "cards");
  const item = list.querySelector(`[data-action="detail"][data-id="${CSS.escape(id)}"]`)?.closest("tr, .env-card");
  if (!item) return;
  const scroller = list.closest(".list-scroll");
  if (scroller && index % state.pageSize === 0) scroller.scrollTop = 0;
  else item.scrollIntoView({ block: "center", inline: "nearest" });
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    item.animate([{ backgroundColor: "var(--accent-soft)" }, { backgroundColor: "transparent" }], 2200);
  }
}

function renderList() {
  if (_isColResizing) {
    _pendingRenderAfterResize = true;
    return;
  }
  const list = filtered();
  // 个人浏览器不参与批量操作：清理任何残留的勾选
  for (const p of state.profiles) if (isPersonalBrowser(p)) state.selected.delete(p.id);
  const totalPages = Math.max(1, Math.ceil(list.length / state.pageSize));
  if (!Number.isFinite(state.pageNo) || state.pageNo < 1) state.pageNo = 1;
  if (state.pageNo > totalPages) state.pageNo = totalPages;
  const start = (state.pageNo - 1) * state.pageSize;
  const pageItems = list.slice(start, start + state.pageSize);

  const focused = document.activeElement;
  const focusedSort = focused.closest("th[data-sort]")?.dataset.sort;
  let rowControl;
  if (focused.closest("#rows, #cards")) {
    const { id, action, menu, select } = focused.dataset;
    if (id && action) rowControl = `[data-action="${CSS.escape(action)}"][data-id="${CSS.escape(id)}"]`;
    else if (menu) rowControl = `[data-menu="${CSS.escape(menu)}"]`;
    else if (select) rowControl = `[data-select="${CSS.escape(select)}"]`;
  }
  $("theadRow").innerHTML = theadHtml(pageItems);
  syncProfileTableWidth(pageItems);
  if (focusedSort) $("theadRow").querySelector(`[data-sort="${focusedSort}"] button`)?.focus({ preventScroll: true });
  $("rows").innerHTML = pageItems.map(rowHtml).join("");
  $("cards").innerHTML = pageItems.map(cardHtml).join("");

  const tableMode = state.view === "table";
  $("profileTable").style.display = tableMode ? "" : "none";
  $("cards").style.display = tableMode ? "none" : "";
  if (rowControl) {
    const replacement = $(tableMode ? "rows" : "cards").querySelector(rowControl);
    (replacement && !replacement.disabled ? replacement : $("searchInput")).focus({ preventScroll: true });
  } else if (focused.id === "selectAll") {
    $("selectAll")?.focus({ preventScroll: true });
  }
  const empty = Boolean(state.stats) && !state.loading && list.length === 0;
  $("empty").hidden = !empty;
  if (empty) {
    const filteredOut = selectableProfiles(state.profiles).length > 0;
    const activeGrp = (filteredOut && state.groupId && state.groupId !== "__none__" && !(state.q || "").trim() && !state.tag)
      ? (state.groups || []).find((g) => g.id === state.groupId)
      : null;
    if (activeGrp) {
      $("windowEmptyTitle").textContent = `分组「${activeGrp.name}」还没有移入窗口`;
      $("windowEmptyHint").textContent = "点击下方按钮将现有浏览器窗口勾选归入此分组，或查看全部环境。";
    } else {
      $("windowEmptyTitle").textContent = filteredOut ? "没有匹配的环境" : "还没有浏览器环境";
      $("windowEmptyHint").textContent = filteredOut
        ? "试试其他关键词，或清除当前筛选条件。" : "为第一个 Moltskin Chromium 环境命名，或一键生成自洽指纹画像。";
    }
    $("windowEmptyCreate").hidden = filteredOut;
    $("windowEmptyImport").hidden = filteredOut;
    if ($("windowEmptyAssignGroup")) {
      $("windowEmptyAssignGroup").hidden = !activeGrp;
      $("windowEmptyAssignGroup").dataset.groupId = activeGrp ? activeGrp.id : "";
    }
    $("windowEmptyReset").hidden = !filteredOut;
  }

  $("listTotal").textContent = state.loading ? "正在加载…" : `共 ${list.length} 条`;
  syncPager($("pager"), state.pageNo, totalPages, "data-page", state.pageSize);

  const selectable = selectableProfiles(list);
  const selectedAllCount = selectable.filter((p) => state.selected.has(p.id)).length;
  $("mobileSelectLabel").hidden = tableMode || !list.length;
  for (const selectAll of [$("selectAll"), $("mobileSelectAll")]) {
    selectAll.disabled = !selectable.length;
    selectAll.checked = selectable.length > 0 && selectedAllCount === selectable.length;
    selectAll.indeterminate = selectedAllCount > 0 && selectedAllCount < selectable.length;
  }
  $("batchBar").hidden = state.selected.size === 0;
  $("selCount").textContent = state.selected.size;
  const taskOn = dailyTaskFeatureActive();
  if ($("batchDailyCheckBtn")) $("batchDailyCheckBtn").hidden = !taskOn;
  if ($("batchDailyUncheckBtn")) $("batchDailyUncheckBtn").hidden = !taskOn;
  syncDailyTaskBar();
  renderFilterBar();
  renderQuota();
}

function syncDailyTaskBar() {
  const bar = $("dailyTaskBar");
  if (!bar) return;
  const active = dailyTaskFeatureActive();
  bar.hidden = !active;
  if (!active) return;

  const allProfiles = state.profiles.filter((p) => !isPersonalBrowser(p));
  const total = allProfiles.length;
  const doneToday = allProfiles.filter((p) => isDailyTaskDoneToday(p)).length;
  const pct = total > 0 ? Math.min(100, (doneToday / total) * 100) : 0;

  if ($("taskStatusFilter")) $("taskStatusFilter").value = state.taskStatus || "all";
  if ($("taskDateFilter")) $("taskDateFilter").value = state.taskDate || "all";
  if ($("dailyTaskCount")) {
    $("dailyTaskCount").textContent = `今日完成 ${doneToday} / ${total}`;
  }
  if ($("dailyTaskFill")) {
    $("dailyTaskFill").style.width = `${pct.toFixed(1)}%`;
  }
  if ($("clearTodayTasksBtn")) {
    $("clearTodayTasksBtn").disabled = doneToday === 0;
  }
}

function pagerNavHtml(current, total, attr) {
  const pages = [];
  const push = (n) => pages.push(`<button type="button" ${attr}="${n}" class="${n === current ? "active" : ""}" aria-label="第 ${n} 页" ${n === current ? 'aria-current="page"' : ""}>${n}</button>`);
  if (total <= 7) {
    for (let i = 1; i <= total; i++) push(i);
  } else {
    push(1);
    if (current > 3) pages.push('<button type="button" disabled>…</button>');
    for (let i = Math.max(2, current - 1); i <= Math.min(total - 1, current + 1); i++) push(i);
    if (current < total - 2) pages.push('<button type="button" disabled>…</button>');
    push(total);
  }
  return `<button type="button" ${attr}="${Math.max(1, current - 1)}" ${current === 1 ? "disabled" : ""} aria-label="上一页">${icon("left")}</button>
    ${pages.join("")}
    <button type="button" ${attr}="${Math.min(total, current + 1)}" ${current === total ? "disabled" : ""} aria-label="下一页">${icon("right")}</button>`;
}

function pagerHtml(current, total, attr, pageSize = state.pageSize) {
  return `<span class="pager-nav">${pagerNavHtml(current, total, attr)}</span>
    <span class="jump">前往<input aria-label="跳转到页码" inputmode="numeric" type="number" min="1" max="${total}" value="${current}" data-jump="${attr}">页</span>
    <select class="select page-size" aria-label="每页显示条数" data-pagesize="${attr}">${[10, 20, 50, 100].map((n) =>
      `<option value="${n}" ${n === pageSize ? "selected" : ""}>${n} 条/页</option>`).join("")}</select>`;
}

function syncPager(el, current, total, attr, pageSize = state.pageSize) {
  if (!el) return;
  const navSig = `${current}|${total}|${attr}`;
  let nav = el.querySelector(":scope > .pager-nav");
  let jump = el.querySelector(":scope > .jump > input[data-jump]");
  let sel = el.querySelector(":scope > select[data-pagesize]");
  if (!nav || !jump || !sel || sel.dataset.pagesize !== attr) {
    el.innerHTML = pagerHtml(current, total, attr, pageSize);
    el.dataset.pagerNavSig = navSig;
    return;
  }
  if (el.dataset.pagerNavSig !== navSig) {
    nav.innerHTML = pagerNavHtml(current, total, attr);
    el.dataset.pagerNavSig = navSig;
  }
  const maxStr = String(total);
  if (jump.max !== maxStr) jump.max = maxStr;
  const curStr = String(current);
  if (document.activeElement !== jump && jump.value !== curStr) jump.value = curStr;
  const sizeStr = String(pageSize);
  if (document.activeElement !== sel && sel.value !== sizeStr) sel.value = sizeStr;
}

function renderQuota() {
  const s = state.stats;
  if (!s) return;
  const pxList = state.proxies || [];
  const pxTotal = pxList.length || s.proxies_total || 0;
  const pxAvail = pxList.filter((x) => x.status === "available").length || pxTotal;
  const latencies = pxList.map((x) => Number(x.latency_ms)).filter((n) => n > 0);
  const avgMs = latencies.length ? Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length) : 0;
  const countries = new Set(pxList.map((x) => x.country).filter(Boolean)).size;
  const runCnt = Number(s.profiles_running) || 0;
  const maxConc = Math.max(1, Number(s.max_concurrent ?? 10));
  const profCap = Number(s.profile_limit ?? 200);
  const profUsed = Number(s.profiles_total) || 0;
  const profPct = profCap > 0 ? Math.min(100, (profUsed / profCap) * 100) : 0;
  const dayCap = Number(s.daily_open_limit ?? 20000);
  const dayUsed = Number(s.today_opened) || 0;
  const dayPct = dayCap > 0 ? Math.min(100, (dayUsed / dayCap) * 100) : 0;

  const slotCount = 10;
  const activeSlots = Math.min(slotCount, Math.round((runCnt / maxConc) * slotCount));
  const slotsHtml = Array.from({ length: slotCount }, (_, i) => `<i class="${i < activeSlots ? "on" : ""}"></i>`).join("");
  const directMeta = state.directIp?.country
    ? `${flagOf(state.directIp.country)} 系统网络(${state.directIp.country})`
    : "系统网络";
  const proxyMeta = pxTotal > 0
    ? [countries ? `${countries} 国出口` : "", avgMs ? `${avgMs}ms` : ""].filter(Boolean).join(" · ") || `${pxTotal} 节点`
    : directMeta;
  const pxPct = pxTotal > 0 ? Math.min(100, (pxAvail / pxTotal) * 100) : 0;

  if ($("quota")) $("quota").innerHTML = `
    <div class="quota-card">
      <div class="quota-top"><span class="quota-label">环境配额</span><a class="quota-gear" href="#/settings" title="调整上限" aria-label="调整上限">${icon("gear")}</a></div>
      <div class="quota-main"><div class="quota-value"><strong>${profUsed.toLocaleString("zh-CN")}</strong><span class="quota-limit">/ ${profCap <= 0 ? "不限" : profCap.toLocaleString("zh-CN")}</span></div><span class="quota-meta">余量 ${Math.max(0, profCap - profUsed)}</span></div>
      <div class="quota-track" aria-hidden="true"><span style="width:${Math.max(profUsed > 0 ? 4 : 0, profPct).toFixed(1)}%"></span></div>
    </div>
    <div class="quota-card">
      <div class="quota-top"><span class="quota-label">并发实例</span><span class="quota-meta">${Math.round((runCnt / maxConc) * 100)}% 负载</span></div>
      <div class="quota-main"><div class="quota-value"><strong>${runCnt.toLocaleString("zh-CN")}</strong><span class="quota-limit">/ ${maxConc.toLocaleString("zh-CN")}</span></div><span class="quota-meta">独立进程</span></div>
      <div class="quota-slots" aria-hidden="true">${slotsHtml}</div>
    </div>
    <div class="quota-card">
      <div class="quota-top"><span class="quota-label">代理通道</span><span class="quota-meta">${esc(proxyMeta)}</span></div>
      <div class="quota-main"><div class="quota-value"><strong>${pxAvail.toLocaleString("zh-CN")}</strong><span class="quota-limit">/ ${pxTotal.toLocaleString("zh-CN")} 可用</span></div></div>
      <div class="quota-track" aria-hidden="true"><span style="width:${pxPct.toFixed(1)}%"></span></div>
    </div>
    <div class="quota-card">
      <div class="quota-top"><span class="quota-label">今日启动</span><span class="quota-meta">${dayCap > 0 ? (dayPct < 1 && dayUsed > 0 ? "< 1%" : Math.round(dayPct) + "%") : "不限"}</span></div>
      <div class="quota-main"><div class="quota-value"><strong>${dayUsed.toLocaleString("zh-CN")}</strong><span class="quota-limit">/ ${dayCap <= 0 ? "不限" : dayCap.toLocaleString("zh-CN")}</span></div></div>
      <div class="quota-track" aria-hidden="true"><span style="width:${Math.max(dayUsed > 0 ? 3 : 0, dayPct).toFixed(1)}%"></span></div>
    </div>`;
  const fpProfiles = state.profiles.filter((p) => !isPersonalBrowser(p));
  setNavBadge("navWindows", s.profiles_total || 0);
  setNavBadge("navProxies", pxTotal);
  setTrashBadge((s.trashed_total || 0) + (s.pending_cleanup_total || 0));
  $("tabAll").textContent = fpProfiles.length;
  $("tabRunning").textContent = fpProfiles.filter((p) => p.status === "running").length;
  $("tabStopped").textContent = fpProfiles.filter((p) => p.status !== "running").length;
  $("tabCrashed").textContent = fpProfiles.filter((p) => p.status === "crashed" || p.status === "proxy_failed").length;
  $("tabUnopened").textContent = fpProfiles.filter((p) => !p.last_opened_at).length;
}

function renderFilterBar() {
  const chips = [];
  if (state.moduleKey) {
    const name = state.moduleKey === "__none__" ? "未选择" : moduleLabel(state.moduleKey);
    chips.push(`<span class="chip">所属模块：${esc(name)}<button data-clear="module" aria-label="清除所属模块筛选">${icon("x")}</button></span>`);
  }
  if (state.groupId) {
    const name = state.groupId === "__none__" ? "未分组" : (state.groups.find((g) => g.id === state.groupId)?.name || "分组");
    chips.push(`<span class="chip">分组：${esc(name)}<button data-clear="group" aria-label="清除分组筛选">${icon("x")}</button></span>`);
  }
  if (state.tag) {
    chips.push(`<span class="chip">标签：${esc(state.tag)}<button data-clear="tag" aria-label="清除标签筛选">${icon("x")}</button></span>`);
  }
  if (dailyTaskFeatureActive()) {
    if (state.taskStatus && state.taskStatus !== "all") {
      const lbl = state.taskStatus === "checked" ? "今日已完成" : "未打勾";
      chips.push(`<span class="chip">任务：${lbl}<button data-clear="taskStatus" aria-label="清除任务状态筛选">${icon("x")}</button></span>`);
    }
    if (state.taskDate && state.taskDate !== "all") {
      const dateLabels = { today: "今天", yesterday: "昨天", "7d": "近 7 天", never: "从未" };
      chips.push(`<span class="chip">完成日期：${dateLabels[state.taskDate] || state.taskDate}<button data-clear="taskDate" aria-label="清除完成日期筛选">${icon("x")}</button></span>`);
    }
  }
  if (state.q) {
    if (state.field === "sequence") {
      const seqOpLabels = { range: "范围", equals: "等于", gt: ">", lt: "<", gte: "≥", lte: "≤" };
      const opLbl = seqOpLabels[state.op] || "范围";
      chips.push(`<span class="chip">序号（${opLbl}）：${esc(state.q)}<button data-clear="q" aria-label="清除序号筛选">${icon("x")}</button></span>`);
    } else {
      chips.push(`<span class="chip">${state.op === "not_contains" ? "排除" : "关键词"}：${esc(state.q)}<button data-clear="q" aria-label="清除关键词">${icon("x")}</button></span>`);
    }
  }
  $("filterChips").innerHTML = chips.length
    ? chips.join("") + `<button class="btn small ghost" data-clear="all">清除全部</button>`
    : "";
  if ($("customGroupFilterBtn")) {
    const activeName = state.groupId === "__none__"
      ? "未分组"
      : (state.groupId ? (state.groups.find((g) => g.id === state.groupId)?.name || "分组") : "");
    $("customGroupFilterBtn").classList.toggle("is-filter-on", Boolean(state.groupId));
    const span = $("customGroupFilterBtn").querySelector("span");
    if (span) span.textContent = activeName ? `分组：${activeName}` : "分组";
  }
  if ($("tagFilterBtn")) {
    $("tagFilterBtn").classList.toggle("is-filter-on", Boolean(state.tag));
    const span = $("tagFilterBtn").querySelector("span");
    if (span) span.textContent = state.tag ? `标签：${state.tag}` : "标签";
  }
}

function setTab(tab) {
  state.tab = tab;
  state.pageNo = 1;
  document.querySelectorAll("#tabs button").forEach((button) => {
    const active = button.dataset.tab === tab;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  renderList();
}

$("tabs").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-tab]");
  if (btn) setTab(btn.dataset.tab);
});
$("windowEmptyReset").onclick = () => {
  state.groupId = "";
  state.moduleKey = "";
  state.tag = "";
  state.q = "";
  state.taskStatus = "all";
  state.taskDate = "all";
  $("searchInput").value = "";
  setTab("all");
};
$("filterChips").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-clear]");
  if (!btn) return;
  const what = btn.dataset.clear;
  if (what === "group" || what === "all") state.groupId = "";
  if (what === "module" || what === "all") state.moduleKey = "";
  if (what === "tag" || what === "all") state.tag = "";
  if (what === "taskStatus" || what === "all") state.taskStatus = "all";
  if (what === "taskDate" || what === "all") state.taskDate = "all";
  if (what === "q" || what === "all") { state.q = ""; $("searchInput").value = ""; }
  state.pageNo = 1;
  renderList();
});

if ($("taskStatusFilter")) {
  $("taskStatusFilter").addEventListener("change", (e) => {
    state.taskStatus = e.target.value || "all";
    state.pageNo = 1;
    renderList();
  });
}
if ($("taskDateFilter")) {
  $("taskDateFilter").addEventListener("change", (e) => {
    state.taskDate = e.target.value || "all";
    state.pageNo = 1;
    renderList();
  });
}
if ($("clearTodayTasksBtn")) {
  $("clearTodayTasksBtn").addEventListener("click", async () => {
    const doneCount = state.profiles.filter((p) => !isPersonalBrowser(p) && isDailyTaskDoneToday(p)).length;
    if (!doneCount) return;
    const ok = await askConfirm({
      title: "清空今日任务打勾",
      text: `确定将今日已完成的 <b>${doneCount}</b> 个环境全部重置为未打勾吗？昨天及更早的历史完成时间不受影响。`,
      okText: "清空今日",
      danger: true,
    });
    if (!ok) return;
    const btn = $("clearTodayTasksBtn");
    btn.disabled = true;
    try {
      const res = await api("/profiles/daily-check/clear-today", {
        method: "POST",
        body: JSON.stringify({ tz_offset_minutes: new Date().getTimezoneOffset() }),
      });
      const clearedSet = new Set(res?.ids || []);
      for (const p of state.profiles) {
        if (clearedSet.has(p.id)) p.task_checked_at = null;
      }
      renderList();
      toast(`已清空今日 ${res?.cleared || 0} 个环境的打勾记录`);
    } catch (err) {
      toast(err.message, true);
    } finally {
      syncDailyTaskBar();
    }
  });
}

let searchTimer;
$("searchInput").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = e.target.value;
    state.pageNo = 1;
    renderList();
  }, 160);
});
$("searchField").addEventListener("change", (e) => {
  state.field = e.target.value;
  syncSearchControlsForField();
  state.pageNo = 1;
  renderList();
});
$("searchOp").addEventListener("change", (e) => { state.op = e.target.value; state.pageNo = 1; renderList(); });
syncSearchControlsForField();

$("mobileFilterBtn").onclick = (e) => {
  const expanded = $("filterBar").classList.toggle("filters-expanded");
  e.currentTarget.setAttribute("aria-expanded", String(expanded));
};
$("viewTable").onclick = () => setView("table", true);
$("viewGrid").onclick = () => setView("grid", true);
function setView(view, remember = false) {
  state.view = view;
  if (remember) localStorage.setItem(viewPreferenceKey(), view);
  $("viewTable").classList.toggle("active", view === "table");
  $("viewGrid").classList.toggle("active", view === "grid");
  $("viewTable").setAttribute("aria-pressed", view === "table");
  $("viewGrid").setAttribute("aria-pressed", view === "grid");
  $("columnsBtn").disabled = view === "grid";
  renderList();
}

$("columnsBtn").onclick = (e) => {
  const cols = COLUMNS.filter((c) => c.key !== "group" || MODULES.length > 0);
  const html = `<div class="pop-title">显示的列</div>` + cols.map((c) =>
    `<label class="opt"><input type="checkbox" data-col="${c.key}" ${state.columns[c.key] ? "checked" : ""}>${c.label}</label>`).join("")
    + `<div class="sep"></div><button type="button" data-reset-col-widths="1">${icon("refresh")}恢复默认列宽</button>`;
  openPop(e.currentTarget, html, { align: "right" });
};

if ($("customGroupFilterBtn")) $("customGroupFilterBtn").onclick = (e) => {
  const visibleProfs = selectableProfiles(state.profiles || []);
  const ungroupedCnt = visibleProfs.filter((p) => !p.group).length;
  const grpRows = (state.groups || []).map((g) => {
    const cnt = visibleProfs.filter((p) => p.group?.id === g.id).length;
    const on = state.groupId === g.id;
    return `<div class="pop-grp-row${on ? " is-active" : ""}">
      <button type="button" class="pop-grp-pick" data-group-pick="${esc(g.id)}">
        ${icon("folder")}<span class="ellipsis" style="flex:1">${esc(g.name)}</span><span class="dim">${cnt}</span>
      </button>
      <button type="button" class="pop-grp-act" data-group-members="${esc(g.id)}" title="管理分组成员" aria-label="管理分组成员">${icon("list")}</button>
      <button type="button" class="pop-grp-act" data-group-rename="${esc(g.id)}" title="重命名分组" aria-label="重命名分组">${icon("edit")}</button>
      <button type="button" class="pop-grp-act danger" data-group-del="${esc(g.id)}" title="删除分组" aria-label="删除分组">${icon("trash")}</button>
    </div>`;
  }).join("");
  const html = `
    <div class="pop-title">自定义分组筛选与管理</div>
    <div class="scroll-list">
      <button type="button" class="${!state.groupId ? "is-active" : ""}" data-group-pick=""><span style="flex:1">全部分组</span><span class="dim">${visibleProfs.length}</span></button>
      <button type="button" class="${state.groupId === "__none__" ? "is-active" : ""}" data-group-pick="__none__"><span style="flex:1">未分组</span><span class="dim">${ungroupedCnt}</span></button>
      ${grpRows ? '<div class="sep"></div>' + grpRows : ""}
    </div>
    <div class="sep"></div>
    <button type="button" data-group-create="1">${icon("plus")}新建自定义分组…</button>`;
  openPop(e.currentTarget, html, { align: "right" });
};

if ($("groupFilterBtn")) $("groupFilterBtn").hidden = MODULES.length === 0;
$("groupFilterBtn").onclick = (e) => {
  const count = (key) => state.profiles.filter((p) => (key === "__none__" ? profileModulesOf(p).length === 0 : profileModulesOf(p).includes(key))).length;
  const items = [
    `<button data-module-pick="">全部模块</button>`,
    '<div class="sep"></div>',
    ...MODULES.map((m) => `<button data-module-pick="${m.key}">
      <span style="flex:1">${esc(m.label)}</span><span class="dim">${count(m.key)}</span></button>`),
    `<button data-module-pick="__none__"><span style="flex:1">未选择</span><span class="dim">${count("__none__")}</span></button>`,
  ];
  openPop(e.currentTarget, `<div class="scroll-list">${items.join("")}</div>`, { align: "right" });
};

if ($("tagFilterBtn")) $("tagFilterBtn").onclick = (e) => {
  const tagMap = new Map();
  (state.tags || []).forEach((t) => { if (t?.tag) tagMap.set(t.tag, Number(t.count || 0)); });
  selectableProfiles(state.profiles || []).forEach((p) => {
    (p.tags || []).forEach((t) => { if (t && !tagMap.has(t)) tagMap.set(t, 1); });
  });
  const tagList = [...tagMap.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const items = [
    `<button type="button" class="${!state.tag ? "is-active" : ""}" data-tag-pick=""><span style="flex:1">全部标签</span></button>`,
    tagList.length
      ? '<div class="sep"></div>' + tagList.map(([tag, cnt]) =>
          `<button type="button" class="${state.tag === tag ? "is-active" : ""}" data-tag-pick="${esc(tag)}">
            ${icon("tag")}<span class="ellipsis" style="flex:1">${esc(tag)}</span><span class="dim">${cnt}</span></button>`
        ).join("")
      : `<div class="pop-title" style="padding:8px 9px">暂无标签，可在窗口行内或右键添加</div>`,
  ];
  openPop(e.currentTarget, `<div class="pop-title">按标签筛选</div><div class="scroll-list">${items.join("")}</div>`, { align: "right" });
};

pop.addEventListener("click", async (e) => {
  const resetWidthsBtn = e.target.closest("[data-reset-col-widths]");
  if (resetWidthsBtn) {
    state.colWidths = {};
    saveColWidths();
    closePop();
    renderList();
    toast("已恢复默认列宽");
    return;
  }
  const gPick = e.target.closest("[data-group-pick]");
  if (gPick) {
    state.groupId = gPick.dataset.groupPick || "";
    state.pageNo = 1;
    closePop();
    renderList();
    return;
  }
  const gCreate = e.target.closest("[data-group-create]");
  if (gCreate) {
    closePop();
    const raw = (window.prompt("请输入新分组名称（例如：TikTok 美区、跨境主店）：") || "").trim();
    if (!raw) return;
    try {
      const created = await api("/groups", { method: "POST", body: JSON.stringify({ name: raw }) });
      await refresh({ silent: true });
      state.groupId = created.id;
      state.pageNo = 1;
      renderList();
      toast(`已创建分组「${raw}」`);
    } catch (err) { toast(err.message, true); }
    return;
  }
  const gMem = e.target.closest("[data-group-members]");
  if (gMem) {
    const gid = gMem.dataset.groupMembers;
    closePop();
    if (typeof openGroupMembersModal === "function") openGroupMembersModal(gid);
    return;
  }
  const gRen = e.target.closest("[data-group-rename]");
  if (gRen) {
    const gid = gRen.dataset.groupRename;
    const grp = (state.groups || []).find((x) => x.id === gid);
    closePop();
    if (!grp) return;
    const next = (window.prompt("重命名分组：", grp.name) || "").trim();
    if (!next || next === grp.name) return;
    try {
      await api(`/groups/${encodeURIComponent(gid)}`, { method: "PATCH", body: JSON.stringify({ name: next }) });
      await refresh({ silent: true });
      toast(`分组已重命名为「${next}」`);
    } catch (err) { toast(err.message, true); }
    return;
  }
  const gDel = e.target.closest("[data-group-del]");
  if (gDel) {
    const gid = gDel.dataset.groupDel;
    const grp = (state.groups || []).find((x) => x.id === gid);
    closePop();
    if (!grp) return;
    const ok = await askConfirm({
      title: "删除自定义分组",
      text: `删除分组「<b>${esc(grp.name)}</b>」？组内浏览器窗口不会被删除，会自动变为「未分组」。`,
      okText: "删除分组",
      danger: true,
    });
    if (!ok) return;
    try {
      await api(`/groups/${encodeURIComponent(gid)}`, { method: "DELETE" });
      if (state.groupId === gid) state.groupId = "";
      await refresh({ silent: true });
      toast(`已删除分组「${grp.name}」`);
    } catch (err) { toast(err.message, true); }
    return;
  }
  const m = e.target.closest("[data-module-pick]");
  const t = e.target.closest("[data-tag-pick]");
  if (m) {
    state.moduleKey = m.dataset.modulePick;
    state.pageNo = 1;
    closePop();
    renderList();
  }
  if (t) {
    state.tag = t.dataset.tagPick;
    state.pageNo = 1;
    closePop();
    renderList();
  }
});
pop.addEventListener("change", (e) => {
  const box = e.target.closest("[data-col]");
  if (!box) return;
  state.columns[box.dataset.col] = box.checked ? 1 : 0;
  if (!dailyTaskFeatureActive()) {
    state.taskStatus = "all";
    state.taskDate = "all";
  }
  localStorage.setItem(COLUMNS_STORAGE_KEY, JSON.stringify(state.columns));
  renderList();
});

$("pager").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-page]");
  if (!btn || btn.disabled || !$("pager").contains(btn)) return;
  const nextPage = Number(btn.dataset.page);
  if (!Number.isFinite(nextPage) || nextPage < 1) return;
  state.pageNo = nextPage;
  renderList();
});
$("pager").addEventListener("change", (e) => {
  const size = e.target.closest("[data-pagesize]");
  if (size) {
    const nextSize = Number(size.value);
    if (VALID_PAGE_SIZES.has(nextSize)) {
      state.pageSize = nextSize;
      savePageSizePref(nextSize);
      state.pageNo = 1;
      renderList();
    }
  }
  const jump = e.target.closest("[data-jump]");
  if (jump) {
    const list = filtered();
    const total = Math.max(1, Math.ceil(list.length / state.pageSize));
    state.pageNo = Math.min(total, Math.max(1, Number(jump.value) || 1));
    renderList();
  }
});
$("logPager").addEventListener("change", (e) => {
  const size = e.target.closest("[data-pagesize]");
  if (size) { state.logs.pageSize = Number(size.value); state.logs.page = 1; loadLogs(); }
  const jump = e.target.closest("[data-jump]");
  if (jump) {
    const total = Math.max(1, Math.ceil(state.logs.total / state.logs.pageSize));
    state.logs.page = Math.min(total, Math.max(1, Number(jump.value) || 1));
    loadLogs();
  }
});

/* 列宽拖动调整（支持持久化与双击恢复默认） */
let _justResizedCol = false;
let _isColResizing = false;
let _pendingRenderAfterResize = false;
(function initProfileColumnResize() {
  const table = $("profileTable");
  if (!table) return;
  const scroller = table.closest(".list-scroll");
  let active = null;
  let guideEl = null;

  if (scroller) {
    scroller.addEventListener("scroll", syncProfileTableScrollShadow, { passive: true });
    if (typeof ResizeObserver === "function") {
      new ResizeObserver(syncProfileTableScrollShadow).observe(scroller);
    }
  }
  window.addEventListener("resize", syncProfileTableScrollShadow);

  const positionGuide = (th) => {
    if (!guideEl || !scroller || !th) return;
    const sr = scroller.getBoundingClientRect();
    const tr = th.getBoundingClientRect();
    const isRtl = document.documentElement.dir === "rtl";
    const x = (isRtl ? tr.left : tr.right) - sr.left + scroller.scrollLeft;
    guideEl.style.left = `${Math.round(x)}px`;
    guideEl.style.height = `${Math.max(scroller.clientHeight, table.offsetHeight)}px`;
  };

  const finish = () => {
    if (!active) return;
    active.handle.classList.remove("is-dragging");
    document.body.classList.remove("is-col-resizing");
    if (guideEl) {
      guideEl.remove();
      guideEl = null;
    }
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    window.removeEventListener("pointercancel", onUp);
    saveColWidths();
    active = null;
    _isColResizing = false;
    _justResizedCol = true;
    setTimeout(() => { _justResizedCol = false; }, 120);
    if (_pendingRenderAfterResize) {
      _pendingRenderAfterResize = false;
      renderList();
    } else {
      syncProfileTableScrollShadow();
    }
  };

  const onMove = (e) => {
    if (!active) return;
    const isRtl = document.documentElement.dir === "rtl";
    const delta = isRtl ? (active.startX - e.clientX) : (e.clientX - active.startX);
    const next = Math.max(active.min, Math.min(active.max, Math.round(active.startW + delta)));
    state.colWidths[active.colKey] = next;
    active.th.style.width = `${next}px`;
    active.th.style.setProperty("--column-width", `${next}px`);
    syncProfileTableWidth();
    positionGuide(active.th);
  };

  const onUp = () => finish();

  table.addEventListener("pointerdown", (e) => {
    const handle = e.target.closest(".col-resizer[data-resize-col]");
    if (!handle || e.button !== 0) return;
    const colKey = handle.dataset.resizeCol;
    const spec = COL_WIDTH_SPEC[colKey];
    const th = handle.closest("th");
    if (!spec || !th) return;
    e.preventDefault();
    e.stopPropagation();
    const startW = colWidthPx(colKey);
    _isColResizing = true;
    _pendingRenderAfterResize = false;
    active = {
      colKey,
      th,
      handle,
      startX: e.clientX,
      startW,
      min: spec.min,
      max: spec.max,
    };
    handle.classList.add("is-dragging");
    document.body.classList.add("is-col-resizing");
    if (scroller) {
      guideEl = document.createElement("div");
      guideEl.className = "col-resize-guide";
      scroller.appendChild(guideEl);
      positionGuide(th);
    }
    try { handle.setPointerCapture(e.pointerId); } catch { /* ignore synthetic pointer events */ }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });

  table.addEventListener("dblclick", (e) => {
    const handle = e.target.closest(".col-resizer[data-resize-col]");
    if (!handle) return;
    e.preventDefault();
    e.stopPropagation();
    const colKey = handle.dataset.resizeCol;
    if (colKey && state.colWidths) {
      delete state.colWidths[colKey];
      saveColWidths();
      renderList();
      toast("已恢复该列默认宽度");
    }
  });
})();

/* 表头排序 */
$("profileTable").addEventListener("click", (e) => {
  if (_justResizedCol || e.target.closest(".col-resizer")) return;
  const th = e.target.closest("th[data-sort]");
  if (!th) return;
  const key = th.dataset.sort;
  if (state.sort === key) state.order = state.order === "desc" ? "asc" : "desc";
  else { state.sort = key; state.order = (key === "name" || key === "sequence") ? "asc" : "desc"; }
  saveSortPref();
  state.pageNo = 1;
  renderList();
});

/* 选择 */
function onSelectChange(e) {
  const el = e.target.closest("[data-select]");
  if (!el) return;
  if (el.checked) state.selected.add(el.dataset.select);
  else state.selected.delete(el.dataset.select);
  renderList();
}
$("rows").addEventListener("change", onSelectChange);
$("cards").addEventListener("change", onSelectChange);
function selectAllFiltered(e) {
  const list = selectableProfiles(filtered());
  list.forEach((p) => e.target.checked ? state.selected.add(p.id) : state.selected.delete(p.id));
  renderList();
}
$("mobileSelectAll").addEventListener("change", selectAllFiltered);
$("profileTable").addEventListener("change", (e) => {
  if (e.target.id === "selectAll") selectAllFiltered(e);
});


/* ---------------- 拖拽上下调整窗口序号 ---------------- */
(function initProfileRowDragReorder() {
  const tbody = $("rows");
  if (!tbody) return;
  let dragId = null;
  let dragBlocked = false;
  let dropTargetId = null;
  let dropAfter = false;

  const clearDragMarks = () => {
    tbody.querySelectorAll("tr.is-dragging, tr.drag-over-top, tr.drag-over-bottom").forEach((tr) => {
      tr.classList.remove("is-dragging", "drag-over-top", "drag-over-bottom");
    });
  };

  tbody.addEventListener("pointerdown", (e) => {
    dragBlocked = Boolean(e.target.closest("input, button, a, select, textarea, .group-cell"));
  });

  tbody.addEventListener("dragstart", (e) => {
    const tr = e.target.closest("tr[data-profile-id]");
    if (!tr || dragBlocked) {
      e.preventDefault();
      return;
    }
    dragId = tr.dataset.profileId;
    dropTargetId = null;
    tr.classList.add("is-dragging");
    if (e.dataTransfer) {
      e.dataTransfer.effectAllowed = "copyMove";
      e.dataTransfer.setData("text/plain", dragId);
      e.dataTransfer.setData("application/x-moltskin-agent-drop", JSON.stringify({ type: "profile", id: dragId }));
    }
  });

  tbody.addEventListener("dragover", (e) => {
    if (!dragId) return;
    const tr = e.target.closest("tr[data-profile-id]");
    if (!tr || tr.dataset.profileId === dragId) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
    const rect = tr.getBoundingClientRect();
    const after = e.clientY > rect.top + rect.height / 2;
    if (dropTargetId === tr.dataset.profileId && dropAfter === after) return;
    tbody.querySelectorAll("tr.drag-over-top, tr.drag-over-bottom").forEach((row) => {
      row.classList.remove("drag-over-top", "drag-over-bottom");
    });
    dropTargetId = tr.dataset.profileId;
    dropAfter = after;
    tr.classList.add(after ? "drag-over-bottom" : "drag-over-top");
  });

  tbody.addEventListener("dragend", () => {
    dragId = null;
    dropTargetId = null;
    dragBlocked = false;
    clearDragMarks();
  });

  tbody.addEventListener("drop", async (e) => {
    if (!dragId) return;
    e.preventDefault();
    const tr = e.target.closest("tr[data-profile-id]");
    const targetId = tr?.dataset.profileId || dropTargetId;
    const srcId = dragId;
    const after = tr ? (e.clientY > tr.getBoundingClientRect().top + tr.getBoundingClientRect().height / 2) : dropAfter;
    dragId = null;
    dropTargetId = null;
    clearDragMarks();
    if (!targetId || srcId === targetId) return;

    const visibleIds = [...tbody.querySelectorAll("tr[data-profile-id]")].map((r) => r.dataset.profileId);
    const fromIdx = visibleIds.indexOf(srcId);
    if (fromIdx < 0) return;
    const nextVisible = visibleIds.filter((id) => id !== srcId);
    let toIdx = nextVisible.indexOf(targetId);
    if (toIdx < 0) return;
    if (after) toIdx += 1;
    nextVisible.splice(toIdx, 0, srcId);
    if (nextVisible.every((id, i) => id === visibleIds[i])) return;

    // Optimistic local sort_order update matching backend slot replacement
    const globalOrder = orderedProfilesList(state.profiles.filter((p) => !isPersonalBrowser(p))).map((p) => p.id);
    const visSet = new Set(nextVisible);
    let vi = 0;
    const newGlobal = globalOrder.map((id) => (visSet.has(id) ? nextVisible[vi++] : id));
    const orderMap = new Map(newGlobal.map((id, i) => [id, i + 1]));
    for (const p of state.profiles) {
      if (orderMap.has(p.id)) p.sort_order = orderMap.get(p.id);
    }
    invalidateProfileSeqCache();
    state.sort = "sequence";
    state.order = "asc";
    saveSortPref();
    renderList();

    try {
      await api("/profiles/reorder", { method: "POST", body: JSON.stringify({ ids: nextVisible }) });
      toast("窗口序号已更新");
      await refresh({ silent: true });
    } catch (err) {
      toast(err.message || "调整序号失败", true);
      await refresh({ silent: true });
    }
  });
})();
