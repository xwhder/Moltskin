/* Moltskin Control Panel 20-Language Engine (with RTL/LTR Layout Switching)
 * Supported: zh-CN, zh-TW, en, ja, ko, ru, uk, pt, vi, th, hi, de, es, fr, it, pl, tr, id, fa, ar
 * Strictly UI-only (stored in panel localStorage); never touches browser
 * profile fingerprint settings, --moltskin-locale, or proxy regions.
 */
(function () {
  "use strict";

  const STORAGE_KEY = "moltskin_ui_lang";
  const SUPPORTED = [
    { code: "zh-CN", label: "简体中文", short: "简中" },
    { code: "zh-TW", label: "繁體中文", short: "繁中" },
    { code: "en", label: "English", short: "EN" },
    { code: "ja", label: "日本語", short: "日本語" },
    { code: "ko", label: "한국어", short: "한국어" },
    { code: "ru", label: "Русский", short: "RU" },
    { code: "pt", label: "Português", short: "PT" },
    { code: "vi", label: "Tiếng Việt", short: "VI" },
    { code: "de", label: "Deutsch", short: "DE" },
    { code: "es", label: "Español", short: "ES" },
    { code: "fr", label: "Français", short: "FR" },
    { code: "tr", label: "Türkçe", short: "TR" },
    { code: "id", label: "Bahasa Indonesia", short: "ID" },
    { code: "th", label: "ไทย", short: "TH" },
    { code: "uk", label: "Українська", short: "UK" },
    { code: "hi", label: "हिन्दी", short: "HI" },
    { code: "pl", label: "Polski", short: "PL" },
    { code: "it", label: "Italiano", short: "IT" },
    { code: "fa", label: "فارسی", short: "FA", dir: "rtl" },
    { code: "ar", label: "العربية", short: "AR", dir: "rtl" },
  ];
  const RTL_LANGS = new Set(["fa", "ar"]);
  const SUPPORTED_CODES = new Set(SUPPORTED.map((x) => x.code));

  // Lazy per-language dictionary cache (loaded on demand from /i18n/<lang>.json)
  const LOADED_DICTS = new Map();
  const PENDING_DICTS = new Map();
  // Translation runs for every text node on every language change and for every
  // DOM mutation in non-zh-CN panels. Memoize completed top-level translations
  // to avoid rescanning the same string against all regex patterns repeatedly.
  const TRANSLATION_CACHE = new Map();
  const TRANSLATION_CACHE_MAX = 2000;

  function _compileTplPairs(tplPairs) {
    const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return (tplPairs || []).map((pair) => {
      const zhTpl = pair[0];
      const targetTpl = pair[1];
      const parts = zhTpl.split("${X}");
      let pattern = "^";
      for (let i = 0; i < parts.length; i++) {
        pattern += escRe(parts[i]);
        if (i < parts.length - 1) {
          const isTrailing = i === parts.length - 2 && parts[parts.length - 1] === "";
          pattern += isTrailing ? "([\\s\\S]+)" : "([\\s\\S]+?)";
        }
      }
      pattern += "$";
      return { re: new RegExp(pattern), targetTpl };
    });
  }

  function registerLangDict(lang, payload) {
    if (!lang || !payload || typeof payload !== "object") return null;
    const staticMap = new Map(Object.entries(payload.static || {}));
    const compiledTpls = _compileTplPairs(payload.tpl || []);
    const dict = { staticMap, compiledTpls };
    LOADED_DICTS.set(lang, dict);
    // A freshly registered dictionary may override earlier pattern-only results.
    TRANSLATION_CACHE.clear();
    return dict;
  }

  function loadLangDict(lang) {
    if (!lang || lang === "zh-CN" || !SUPPORTED_CODES.has(lang)) {
      return Promise.resolve(null);
    }
    if (LOADED_DICTS.has(lang)) {
      return Promise.resolve(LOADED_DICTS.get(lang));
    }
    if (PENDING_DICTS.has(lang)) {
      return PENDING_DICTS.get(lang);
    }
    const req = (async () => {
      try {
        const res = await fetch(`/i18n/${encodeURIComponent(lang)}.json`, { cache: "no-store" });
        if (!res || !res.ok) return null;
        const data = await res.json();
        return registerLangDict(lang, data);
      } catch (_) {
        return null;
      } finally {
        PENDING_DICTS.delete(lang);
      }
    })();
    PENDING_DICTS.set(lang, req);
    return req;
  }

  // Dynamic regex patterns with full 12-language native formatters
  const PATTERNS = window.__MOLTSKIN_I18N_PATTERNS || [];

  const ZH_CHAR_RE = /[\u4e00-\u9fff]/;
  const REGION_ZH_RE = /^[\u4e00-\u9fff·\s]+\(([A-Z]{2})\)$/;
  const origText = new WeakMap();
  const origAttrs = new WeakMap();
  const ATTRS = ["placeholder", "title", "aria-label"];

  let currentLang = "zh-CN";
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved && SUPPORTED_CODES.has(saved)) currentLang = saved;
  } catch (_) {}
  function syncDir() {
    const dir = RTL_LANGS.has(currentLang) ? "rtl" : "ltr";
    if (document.documentElement.getAttribute("dir") !== dir) {
      document.documentElement.setAttribute("dir", dir);
    }
    if (document.body && document.body.getAttribute("dir") !== dir) {
      document.body.setAttribute("dir", dir);
    }
  }
  syncDir();

  function formatRegionCode(cc, lang) {
    try {
      const locMap = {
        "zh-CN": "zh-CN", "zh-TW": "zh-TW", en: "en", ja: "ja", ko: "ko",
        ru: "ru", pt: "pt", vi: "vi", de: "de", es: "es", fr: "fr", tr: "tr", id: "id", fa: "fa", ar: "ar",
        th: "th", uk: "uk", hi: "hi", pl: "pl", it: "it",
      };
      const loc = locMap[lang] || "en";
      const name = new Intl.DisplayNames([loc], { type: "region" }).of(cc);
      return name && name !== cc ? `${name} (${cc})` : cc;
    } catch (_) {
      return cc;
    }
  }

  function translateTextUncached(src, lang, depth = 0) {
    if (!src || lang === "zh-CN" || depth > 3) return src;
    const trimmed = src.trim();
    if (!trimmed) return src;

    const dict = LOADED_DICTS.get(lang);
    if (dict) {
      const hit = dict.staticMap.get(trimmed);
      if (hit) {
        return src.replace(trimmed, hit);
      }
    }

    const regMatch = trimmed.match(REGION_ZH_RE);
    if (regMatch) {
      return src.replace(trimmed, formatRegionCode(regMatch[1], lang));
    }

    for (let i = 0; i < PATTERNS.length; i++) {
      const p = PATTERNS[i];
      const m = trimmed.match(p.re);
      if (m) {
        const fn = p[lang] || p.en;
        if (fn) return src.replace(trimmed, fn(...m));
      }
    }

    if (ZH_CHAR_RE.test(trimmed)) {
      const compiledTpls = dict ? dict.compiledTpls : [];
      for (let i = 0; i < compiledTpls.length; i++) {
        const ct = compiledTpls[i];
        const m = trimmed.match(ct.re);
        if (m) {
          const targetTpl = ct.targetTpl;
          const rendered = targetTpl.replace(/\$\{(\d+)\}/g, (_, k) => {
            const idx = Number(k);
            const val = m[idx] != null ? m[idx] : "";
            return ZH_CHAR_RE.test(val) ? translateTextUncached(val, lang, depth + 1) : val;
          });
          return src.replace(trimmed, rendered);
        }
      }
      const seqMatch = trimmed.match(/^#(\d+)\s+(.+)$/);
      if (seqMatch) {
        const inner = translateTextUncached(seqMatch[2], lang, depth + 1);
        if (inner !== seqMatch[2]) return src.replace(trimmed, `#${seqMatch[1]} ${inner}`);
      }
      if (trimmed.includes(" · ")) {
        const parts = trimmed.split(" · ");
        const mapped = parts.map((pt) => translateTextUncached(pt, lang, depth + 1));
        if (mapped.some((v, idx) => v !== parts[idx])) {
          return src.replace(trimmed, mapped.join(" · "));
        }
      }
    }
    return src;
  }

  function translateText(src, lang, depth = 0) {
    // Only cache top-level lookups: nested calls carry an internal depth and
    // must stay uncached so recursive results can never be reused incorrectly.
    if (depth !== 0 || !src || lang === "zh-CN") return translateTextUncached(src, lang, depth);
    const key = lang + "\u0000" + src;
    const cached = TRANSLATION_CACHE.get(key);
    if (cached !== undefined) return cached;
    const translated = translateTextUncached(src, lang, depth);
    if (TRANSLATION_CACHE.size >= TRANSLATION_CACHE_MAX) {
      TRANSLATION_CACHE.delete(TRANSLATION_CACHE.keys().next().value);
    }
    TRANSLATION_CACHE.set(key, translated);
    return translated;
  }

  function pageUnitForLang(lang) {
    if (lang === "zh-CN") return "页";
    if (lang === "zh-TW") return "頁";
    if (lang === "ja") return "ページ";
    if (lang === "ko") return "페이지";
    return "";
  }

  function isSkippedNode(el, forAttr = false) {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (tag === "SCRIPT" || tag === "STYLE" || tag === "PRE" || tag === "SVG") {
      return true;
    }
    if (el.hasAttribute("data-no-i18n")) {
      return true;
    }
    if (!forAttr && el.getAttribute("translate") === "no") {
      return true;
    }
    if (el.classList && (
      el.classList.contains("agent-msg-text") ||
      el.classList.contains("chat-msg-body") ||
      el.classList.contains("profile-name-cell") ||
      el.classList.contains("mono-val")
    )) {
      return true;
    }
    return false;
  }

  function applyText(node) {
    const cur = node.nodeValue;
    let entry = origText.get(node);
    // Some languages render the pagination unit as an empty text node.
    if (!cur.trim() && !(entry && cur === entry.last)) return;
    if (!entry || (cur !== entry.last && cur !== entry.base)) {
      entry = { base: cur, last: cur };
    }
    for (let p = node.parentElement; p; p = p.parentElement) {
      if (p.tagName === "TEXTAREA" || isSkippedNode(p)) return;
      if (p.tagName === "CODE" && !ZH_CHAR_RE.test(entry.base)) return;
    }
    const base = entry.base;
    let next = base;
    if (currentLang !== "zh-CN") {
      if (base.trim() === "页") {
        const unit = pageUnitForLang(currentLang);
        next = unit ? base.replace("页", unit) : "";
      } else {
        next = translateText(base, currentLang);
      }
    }
    entry.last = next;
    origText.set(node, entry);
    if (cur !== next) node.nodeValue = next;
  }

  function applyAttributes(el) {
    if (isSkippedNode(el, true)) return;
    let saved = origAttrs.get(el);
    if (!saved) {
      saved = {};
      origAttrs.set(el, saved);
    }
    for (let j = 0; j < ATTRS.length; j++) {
      const attr = ATTRS[j];
      if (!el.hasAttribute(attr)) continue;
      const curVal = el.getAttribute(attr);
      let entry = saved[attr];
      if (!entry || (curVal !== entry.last && curVal !== entry.base)) {
        entry = { base: curVal, last: curVal };
        saved[attr] = entry;
      }
      const nextVal = currentLang === "zh-CN" ? entry.base : translateText(entry.base, currentLang);
      entry.last = nextVal;
      if (curVal !== nextVal) {
        el.setAttribute(attr, nextVal);
      }
    }
  }

  const attrSelector = "[placeholder],[title],[aria-label]";
  function applyToTree(root) {
    if (root.nodeType === 3) return applyText(root);
    if (root.nodeType !== 1) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) applyText(node);
    if (root.matches(attrSelector)) applyAttributes(root);
    for (const el of root.querySelectorAll(attrSelector)) applyAttributes(el);
  }

  let isApplying = false;
  let observer;
  function applyMutations(records) {
    if (isApplying || currentLang === "zh-CN") return;
    const roots = new Set();
    const attrs = new Set();
    for (const record of records) {
      if (record.type === "attributes") attrs.add(record.target);
      else if (record.type === "characterData") roots.add(record.target);
      else for (const node of record.addedNodes) roots.add(node);
    }
    // A single DOM update often inserts a container and then fills its children.
    function covered(node) {
      for (let p = node.parentElement; p; p = p.parentElement) {
        if (roots.has(p)) return true;
      }
      return false;
    }
    for (const root of roots) {
      if (!root.isConnected || covered(root)) continue;
      applyToTree(root);
      if (root.nodeType === 1) {
        if (root.matches(".ui-lang-select")) root.value = currentLang;
        syncSelectors(root);
      }
    }
    for (const el of attrs) {
      if (el.isConnected && !roots.has(el) && !covered(el)) applyAttributes(el);
    }
    // Discard only the synchronous translations generated by this pass.
    observer.takeRecords();
  }

  function syncSelectors(root = document) {
    const selects = root.querySelectorAll(".ui-lang-select");
    for (let i = 0; i < selects.length; i++) {
      if (selects[i].value !== currentLang) {
        selects[i].value = currentLang;
      }
    }
  }

  let origDocTitle = "";
  function applyAll() {
    if (isApplying) return;
    isApplying = true;
    try {
      document.documentElement.lang = currentLang;
      syncDir();
      if (!origDocTitle && document.title) origDocTitle = document.title;
      if (origDocTitle) {
        document.title = currentLang === "zh-CN" ? origDocTitle : translateText(origDocTitle, currentLang);
      }
      if (document.body) {
        applyToTree(document.body);
      }
      syncSelectors();
      observer?.takeRecords();
    } finally {
      isApplying = false;
    }
  }

  function setLang(lang) {
    if (!SUPPORTED_CODES.has(lang)) return;
    currentLang = lang;
    try {
      localStorage.setItem(STORAGE_KEY, lang);
    } catch (_) {}
    if (lang !== "zh-CN" && !LOADED_DICTS.has(lang)) {
      loadLangDict(lang).then(() => {
        if (currentLang === lang) {
          applyAll();
          window.dispatchEvent(new CustomEvent("moltskin:langchange", { detail: { lang } }));
        }
      });
    }
    applyAll();
    window.dispatchEvent(new CustomEvent("moltskin:langchange", { detail: { lang } }));
  }


  function init() {
    if (currentLang !== "zh-CN" && !LOADED_DICTS.has(currentLang)) {
      loadLangDict(currentLang).then(() => {
        applyAll();
        window.dispatchEvent(new CustomEvent("moltskin:langchange", { detail: { lang: currentLang } }));
      });
    }
    applyAll();
    document.addEventListener("change", (ev) => {
      const t = ev.target;
      if (t && t.classList && t.classList.contains("ui-lang-select")) {
        setLang(t.value);
      }
    });

    if (typeof MutationObserver !== "undefined" && document.body) {
      observer = new MutationObserver(applyMutations);
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ATTRS,
      });
    }
  }

  window.MoltskinI18n = {
    LANGUAGES: SUPPORTED,
    getLang: () => currentLang,
    isRtl: (langOverride) => RTL_LANGS.has(langOverride || currentLang),
    setLang,
    loadLang: loadLangDict,
    _registerDict: registerLangDict,
    t: (text, langOverride) => translateText(text, langOverride || currentLang),
    apply: applyAll,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
