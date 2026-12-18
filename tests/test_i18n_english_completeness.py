"""Regression tests ensuring 100% UI localization coverage & RTL/LTR switching across all 15 languages."""

from __future__ import annotations

import html
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"
ZH_RE = re.compile(r"[\u4e00-\u9fff]")
SIMP_ONLY_RE = re.compile(
    r"[们这没为进开关设浏览账态页缓唤驻软户绑检测选择删编辑复粘贴导录码钥盘执创暂无败错误试联网级统计详预规则权调]"
)
NON_CJK_LANGS = ("en", "ko", "ru", "uk", "pt", "vi", "th", "hi", "de", "es", "fr", "it", "pl", "tr", "id", "fa", "ar")
ALL_NON_ZH_CN = ("zh-TW", "en", "ja", "ko", "ru", "uk", "pt", "vi", "th", "hi", "de", "es", "fr", "it", "pl", "tr", "id", "fa", "ar")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to evaluate web/i18n.js")
def test_i18n_20langs_and_rtl_switching_cover_all_static_html_and_dynamic_patterns():
    i18n_path = WEB_DIR / "i18n.js"

    # 1. JavaScript syntax check
    subprocess.run(["node", "--check", str(i18n_path)], check=True)

    # 2. Verify #sUiLang includes all 20 languages and RTL CSS block exists
    from moltskin.services.core.web_templates import render_index_html

    raw_html = render_index_html(WEB_DIR)
    rtl_css = (WEB_DIR / "styles" / "rtl.css").read_text(encoding="utf-8")
    assert ':root[dir="rtl"]' in rtl_css
    assert 'rel="stylesheet" href="/styles/rtl.css' in raw_html
    m_sel = re.search(r'<select[^>]*id="sUiLang"[^>]*>([\s\S]*?)</select>', raw_html)
    assert m_sel is not None
    opt_vals = re.findall(r'<option\s+value="([^"]+)"', m_sel.group(1))
    for required_lang in ("zh-CN", *ALL_NON_ZH_CN):
        assert required_lang in opt_vals, f"Missing {required_lang} in #sUiLang"

    # 3. Extract static HTML text nodes and translatable attributes from web/index.html
    html_without_scripts = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", "", raw_html, flags=re.I)

    static_strings: set[str] = set()
    native_lang_labels = {"简体中文", "繁體中文", "日本語", "한국어", "ไทย", "हिन्दी", "فارسی", "العربية"}

    for m in re.finditer(r">([^<>]+)<", html_without_scripts):
        val = html.unescape(re.sub(r"\s+", " ", m.group(1)).strip())
        if val and val != "页" and val not in native_lang_labels and ZH_RE.search(val):
            static_strings.add(val)

    for m in re.finditer(r'(?:placeholder|title|aria-label)\s*=\s*"([^"]+)"', html_without_scripts):
        val = html.unescape(m.group(1)).strip()
        if val and ZH_RE.search(val):
            static_strings.add(val)

    dynamic_samples = [
        "系统网络 · 日本(JP) · 103.76.86.13",
        "系统网络（当前出口：103.76.86.13 · 日本(JP) · Asia/Tokyo）",
        "🇯🇵 系统网络(JP)",
        "覆盖 3 / 12 窗",
        "2 / 4 家已绑代理 IP",
        "3 / 4 家开启安全起始页",
        "2 家 2FA · 18 条 Cookie",
        "余量 188",
        "40% 负载",
        "唤醒",
        "休眠",
        "粉丝",
        "https://用户名:密码@主机:端口",
        "socks5://主机:端口",
        "主机:端口:用户名:密码",
        "#1 TikTok · 短视频主号",
        "23 小时前",
        "正在测试存储读写和占用锁…",
        "存储读写与本机文件锁测试通过（32 ms）",
        "存储读写与条件写入测试通过（55 ms）",
        "当前云端为 v4（Bob），确定用本机配置和 Cookie 覆盖吗？",
        "确认期间云端版本已变为 v5，请重新核对后再覆盖",
        "此窗口的占用者已变更，请刷新后重新确认",
    ]
    all_inputs = sorted(static_strings | set(dynamic_samples))

    node_script = """
const fs = require("fs");
const vm = require("vm");
const inputs = JSON.parse(fs.readFileSync(0, "utf8"));
const langs = ["zh-TW", "en", "ja", "ko", "ru", "uk", "pt", "vi", "th", "hi", "de", "es", "fr", "it", "pl", "tr", "id", "fa", "ar"];
const attrs = {};
const bodyAttrs = {};
const sandbox = {
  window: { addEventListener(){}, dispatchEvent(){} },
  document: {
    readyState: "loading",
    documentElement: {
      lang: "en",
      getAttribute(k){ return attrs[k] || null; },
      setAttribute(k, v){ attrs[k] = String(v); },
      removeAttribute(k){ delete attrs[k]; },
    },
    body: {
      getAttribute(k){ return bodyAttrs[k] || null; },
      setAttribute(k, v){ bodyAttrs[k] = String(v); },
      querySelectorAll(){ return []; },
    },
    createTreeWalker(){ return { nextNode(){ return null; } }; },
    addEventListener(){},
    querySelector(){ return null; },
    querySelectorAll(){ return []; },
  },
  localStorage: { getItem(){ return "en"; }, setItem(){} },
  CustomEvent: function(n, o){ this.type = n; this.detail = o && o.detail; },
  NodeFilter: { SHOW_TEXT: 4, FILTER_ACCEPT: 1, FILTER_REJECT: 2 },
  queueMicrotask,
  fetch: async () => ({ ok: false }),
  setTimeout,
  Intl,
};
sandbox.window.window = sandbox.window;
sandbox.window.document = sandbox.document;
sandbox.window.localStorage = sandbox.localStorage;
vm.createContext(sandbox);
const path = require("path");
const patternsPath = path.join(path.dirname(process.argv[1]), "js", "i18n-patterns.js");
if (fs.existsSync(patternsPath)) {
  vm.runInContext(fs.readFileSync(patternsPath, "utf8"), sandbox);
}
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const i18n = sandbox.window.MoltskinI18n;
const i18nDir = path.join(path.dirname(process.argv[1]), "i18n");
for (const lang of langs) {
  const pack = JSON.parse(fs.readFileSync(path.join(i18nDir, `${lang}.json`), "utf8"));
  i18n._registerDict(lang, pack);
}

// Test RTL / LTR direction toggling
const dirTrace = {};
for (const lg of ["en", "fa", "zh-CN", "ar", "ja"]) {
  i18n.setLang(lg);
  dirTrace[lg] = { htmlDir: attrs.dir, bodyDir: bodyAttrs.dir, isRtl: i18n.isRtl() };
}

const out = {};
for (const lang of langs) {
  out[lang] = inputs.map((s) => [s, i18n.t(s, lang)]);
}

// Memoization probe: a repeated dynamic string must not re-run the 69 regexes.
// Patch inside the vm context so the sandbox's String prototype is instrumented.
vm.runInContext(`
  globalThis.__matchCalls = 0;
  globalThis.__origMatch = String.prototype.match;
  String.prototype.match = function (...args) {
    globalThis.__matchCalls += 1;
    return globalThis.__origMatch.apply(this, args);
  };
`, sandbox);
const probeSrc = "覆盖 77 / 88 窗";
const first = i18n.t(probeSrc, "en");
const firstMatches = sandbox.__matchCalls;
sandbox.__matchCalls = 0;
const second = i18n.t(probeSrc, "en");
const secondMatches = sandbox.__matchCalls;
vm.runInContext(`
  String.prototype.match = globalThis.__origMatch;
`, sandbox);
// Re-registering a dictionary must invalidate memoized results.
i18n._registerDict("en", { static: { "删除": "REMOVED" }, tpl: [] });
const afterReload = i18n.t("删除", "en");
const cacheProbe = { first, second, firstMatches, secondMatches, afterReload };
process.stdout.write(JSON.stringify({ dirTrace, out, cacheProbe }));
"""
    proc = subprocess.run(
        ["node", "-e", node_script, str(i18n_path)],
        input=json.dumps(all_inputs, ensure_ascii=False),
        text=True,
        capture_output=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    dir_trace = payload["dirTrace"]
    results = payload["out"]
    cache_probe = payload["cacheProbe"]
    assert cache_probe["first"] == cache_probe["second"] == "Covers 77 / 88 windows"
    assert cache_probe["firstMatches"] > 0
    assert cache_probe["secondMatches"] == 0
    assert cache_probe["afterReload"] == "REMOVED"

    assert dir_trace["en"] == {"htmlDir": "ltr", "bodyDir": "ltr", "isRtl": False}
    assert dir_trace["fa"] == {"htmlDir": "rtl", "bodyDir": "rtl", "isRtl": True}
    assert dir_trace["zh-CN"] == {"htmlDir": "ltr", "bodyDir": "ltr", "isRtl": False}
    assert dir_trace["ar"] == {"htmlDir": "rtl", "bodyDir": "rtl", "isRtl": True}
    assert dir_trace["ja"] == {"htmlDir": "ltr", "bodyDir": "ltr", "isRtl": False}

    for lang in NON_CJK_LANGS:
        leaks = [(src, tr) for src, tr in results[lang] if ZH_RE.search(tr)]
        assert leaks == [], f"[{lang}] Untranslated CJK strings: {leaks[:10]}"

    ja_leaks = [(src, tr) for src, tr in results["ja"] if SIMP_ONLY_RE.search(tr)]
    assert ja_leaks == [], f"[ja] Residual Simplified Chinese chars: {ja_leaks[:10]}"

    tw_leaks = [(src, tr) for src, tr in results["zh-TW"] if SIMP_ONLY_RE.search(tr)]
    assert tw_leaks == [], f"[zh-TW] Residual Simplified Chinese chars: {tw_leaks[:10]}"
