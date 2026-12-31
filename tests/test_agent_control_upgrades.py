"""Regression tests for internal Side Agent + external Antigravity/Codex/MCP/CLI & CDP upgrades."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
import pytest

from moltskin import browser_cli
from moltskin.services.core import (
    agent as side_agent,
    agent_tools,
    cdp,
    cdp_common,
    cdp_ops,
    humanize,
    main,
    mcp_server,
    memory_governor,
    security,
    social_accounts,
)


# ---------------------------------------------------------------------------
# 1. Shared CDP Engine, Input, Snapshot & Security Guards
# ---------------------------------------------------------------------------


def test_paste_as_human_typing_no_selector_uses_type_focused(monkeypatch, tmp_path):
    called: dict[str, Any] = {}

    def _fake_type_focused(profile_dir, text, **kw):
        called["profile_dir"] = profile_dir
        called["text"] = text
        called.update(kw)
        return {"target_id": "t1", "typed": True, "length": len(text), "keystrokes": 4, "humanized": True}

    monkeypatch.setattr(cdp, "type_focused", _fake_type_focused)
    res = social_accounts.paste_as_human_typing(str(tmp_path), "hello", clear=True, submit=True, target_id="t1")
    assert res["typed"] is True
    assert called["text"] == "hello"
    assert called["clear"] is True
    assert called["submit"] is True
    assert called["target_id"] == "t1"


def test_humanize_typing_plan_crlf_and_zwj_emoji():
    plan_crlf = humanize.generate_typing_plan("a\r\nb")
    enter_steps = [s for s in plan_crlf if s.key == "Enter"]
    assert len(enter_steps) == 1
    assert all(s.text != "\r\n" for s in plan_crlf)

    family_emoji = "👨‍👩‍👧‍👦"
    plan_emoji = humanize.generate_typing_plan(family_emoji)
    assert len(plan_emoji) == 1
    assert plan_emoji[0].kind == "ime"
    assert plan_emoji[0].text == family_emoji


def test_dispatch_key_op_supports_chords_extended_keys_and_punctuation_vk():
    def _run_key(key: str) -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []
        gen = cdp_ops.dispatch_key_op("sid1", key, humanized=False)
        try:
            cmd = next(gen)
            while True:
                if getattr(cmd, "method", None) == "call" and cmd.args and cmd.args[0] == "Input.dispatchKeyEvent":
                    sent.append(dict(cmd.args[1] or {}))
                cmd = gen.send({})
        except StopIteration:
            return sent

    # Modifier chord: Control+a
    chord_events = _run_key("Control+a")
    assert chord_events[0]["key"] == "Control" and chord_events[0]["modifiers"] == 2
    assert any(ev["key"] == "a" and ev["modifiers"] == 2 and ev["type"] == "rawKeyDown" for ev in chord_events)
    assert chord_events[-1]["key"] == "Control" and chord_events[-1]["type"] == "keyUp"

    # Extended key: Home
    home_events = _run_key("Home")
    assert home_events[0]["windowsVirtualKeyCode"] == 36 and home_events[0]["code"] == "Home"

    # Punctuation '.' must send VK 190 (Period), NOT VK_DELETE (46)!
    dot_events = _run_key(".")
    assert dot_events[0]["windowsVirtualKeyCode"] == 190
    assert dot_events[0]["code"] == "Period"


def test_snapshot_js_includes_spa_roles_aria_states_ring_buffer_and_frame_ref_hints():
    js = cdp_common._SNAPSHOT_JS
    for token in (
        '[role="option"]',
        '[role="menuitem"]',
        '[role="switch"]',
        '[role="searchbox"]',
        '[contenteditable]:not([contenteditable="false"])',
        "scroll_pct",
        "active_modal",
        "prevHistory.size > 8",
    ):
        assert token in js

    cdp_common.remember_snapshot_refs([
        {"ref": "snap-ref:abc:1:1:deadbeef", "selector": "#pub", "label": "Publish Now"},
        {"selector": "frame-ref:tab1:1:2", "label": "Confirm Payment"},
    ])
    assert "Publish Now" in cdp_common.lookup_snapshot_ref_hint("snap-ref:abc:1:1:deadbeef")
    assert "Confirm Payment" in cdp_common.lookup_snapshot_ref_hint("frame-ref:tab1:1:2")


@pytest.fixture
def api(builtin_plugins):
    with TestClient(
        main.app,
        headers={"Authorization": f"Bearer {security.get_token()}"},
        raise_server_exceptions=True,
    ) as client:
        yield client


def test_scoped_token_blocks_file_scheme_navigation_and_default_browser_acl(api):
    api.get("/api/v1/default-browser").raise_for_status()
    other = api.post("/api/v1/profiles", json={"name": "Scoped Only", "engine": "chromium"}).raise_for_status().json()["data"]

    restricted = security.create_scoped_token(
        "restricted-bc",
        ["browser-control"],
        profile_ids=[other["id"]],
    )
    raw_client = TestClient(main.app)
    hdrs = {"Authorization": f"Bearer {restricted['token']}"}

    # Restricted profile_ids token cannot access/launch Default Main Browser
    assert raw_client.get("/api/v1/default-browser", headers=hdrs).status_code == 403
    assert raw_client.post("/api/v1/default-browser/launch", headers=hdrs, json={}).status_code == 403

    # Scoped browser-control token cannot navigate to file:// or javascript:
    r_file = raw_client.post(f"/api/v1/profiles/{other['id']}/pages/navigate", headers=hdrs, json={"url": "file:///etc/passwd"})
    assert r_file.status_code == 403
    assert r_file.json()["error"]["code"] == "URL_SCHEME_BLOCKED"

    r_js = raw_client.post(f"/api/v1/profiles/{other['id']}/pages/navigate", headers=hdrs, json={"url": "javascript:alert(1)"})
    assert r_js.status_code == 403


# ---------------------------------------------------------------------------
# 2. MCP Server Upgrades (ToolError, Proxy Immunity, Compact @N, Batch, Governor)
# ---------------------------------------------------------------------------


def test_mcp_tool_error_propagates_through_sdk_and_loopback_bypasses_proxy(monkeypatch):
    assert mcp_server._is_loopback_http("http://127.0.0.1:8765") is True
    assert mcp_server._is_loopback_http("http://localhost:8765") is True
    assert mcp_server._is_loopback_http("https://example.com") is False

    # Simulate an API error and confirm MCP SDK 2.x preserves the real message (not masked into opaque error)
    def _boom(*_a, **_kw):
        raise ToolError("[NOT_RUNNING] Profile is stopped. Hint: Call launch_profile.")

    monkeypatch.setattr(mcp_server, "_request", _boom)
    with pytest.raises(ToolError) as exc_info:
        asyncio.run(mcp_server.mcp.call_tool("navigate_page", {"profile_id": "pf_x", "url": "https://example.com"}))
    assert "[NOT_RUNNING]" in str(exc_info.value)
    assert "launch_profile" in str(exc_info.value)


def test_mcp_compact_snapshot_at_refs_and_batch_steps(monkeypatch):
    calls: list[tuple[str, str, Any]] = []

    def _fake_req(method: str, path: str, **kw):
        calls.append((method, path, kw.get("json")))
        if path.endswith("/pages/snapshot"):
            return {
                "target_id": "tab_42",
                "url": "https://demo.example.com/form",
                "title": "Demo Form",
                "viewport": {"width": 1280, "height": 800, "scroll_pct": 25, "more_below": True},
                "active_modal": "Quick Search",
                "elements": [
                    {"ref": "snap-ref:p1:1:1:aa11", "selector": "#q", "tag": "input", "type": "text", "label": "Search", "value": ""},
                    {"ref": "snap-ref:p1:1:2:bb22", "selector": "#go", "tag": "button", "label": "Go"},
                ],
                "text": "Welcome to Demo Form",
                "next_text_offset": None,
            }
        if path.endswith("/pages/fill"):
            return {"target_id": "tab_42", "filled": True, "verified": True}
        if path.endswith("/pages/click"):
            if kw.get("json", {}).get("selector") == "#bad":
                raise ToolError("[ELEMENT_NOT_FOUND] missing #bad")
            return {"target_id": "tab_42", "clicked": True}
        if path.endswith("/pages/dialog"):
            return {"target_id": "tab_42", "handled": True, "accept": True}
        return {"ok": True}

    monkeypatch.setattr(mcp_server, "_request", _fake_req)
    snap = mcp_server.snapshot_page(profile_id="pf_demo")
    assert snap["_untrusted_web_content"] is True
    assert snap["element_count"] == 2
    assert '@1 input[text] "Search"' in snap["digest"]
    assert '@2 button "Go"' in snap["digest"]
    assert "Modal: Quick Search" in snap["digest"]

    # @1 / @2 resolve to underlying snap-ref automatically!
    mcp_server.fill_page(profile_id="pf_demo", selector="@1", value="moltskin")
    assert calls[-1][2]["selector"] == "snap-ref:p1:1:1:aa11"
    mcp_server.click_page(profile_id="pf_demo", selector="@2", dialog="accept", prompt_text="yes")
    assert calls[-1][2]["selector"] == "snap-ref:p1:1:2:bb22"
    assert calls[-1][2]["dialog"] == "accept"
    assert calls[-1][2]["prompt_text"] == "yes"

    # Batch run_browser_steps reports partial results on mid-batch failure
    rep = mcp_server.run_browser_steps(
        [
            {"action": "snapshot_text"},
            {"action": "fill", "target": "@1", "value": "hi"},
            {"action": "click", "target": "#bad"},
            {"action": "handle_dialog", "accept": True},
        ],
        profile_id="pf_demo",
    )
    assert rep["ok"] is False
    assert rep["failed_step"] == 3
    assert rep["steps_executed"] == 2
    assert "[ELEMENT_NOT_FOUND]" in rep["error"]

    # ToolAnnotations set on read-only tools
    snap_tool = next(t for t in mcp_server.mcp._tool_manager.list_tools() if t.name == "snapshot_page")
    assert snap_tool.annotations is not None and snap_tool.annotations.read_only_hint is True


def test_memory_governor_protects_active_external_agent_windows():
    memory_governor.clear_agent_control("pf_ext_test")
    memory_governor.record_agent_control("pf_ext_test", "antigravity", "pages/snapshot")
    reason = memory_governor.protection_reason({"id": "pf_ext_test", "pinned_resident": 0}, front_pid=None)
    assert reason is not None and "antigravity" in reason
    memory_governor.clear_agent_control("pf_ext_test")


# ---------------------------------------------------------------------------
# 3. External CLI, Packaged SKILL.md, Multi-Agent Refs & One-Click MCP Config
# ---------------------------------------------------------------------------


def test_packaged_skill_md_synced_and_truthful():
    root_skill = Path(__file__).resolve().parents[1] / "skills" / "moltskin-browser" / "SKILL.md"
    pkg_skill = Path(__file__).resolve().parents[1] / "moltskin" / "_skills" / "moltskin-browser" / "SKILL.md"
    assert root_skill.read_bytes() == pkg_skill.read_bytes()
    text = root_skill.read_text(encoding="utf-8")
    assert "11 platforms" in text
    assert "site douyin" not in text
    assert "site bilibili" not in text
    assert "site xhs" not in text
    assert "159.0.8154.113" in text


def test_install_skills_and_mcp_configs_for_agy_codex_claude_cursor_windsurf(tmp_path):
    # Pre-populate existing user configs to verify non-destructive merge!
    (tmp_path / ".gemini" / "antigravity").mkdir(parents=True)
    agy_cfg = tmp_path / ".gemini" / "antigravity" / "mcp_config.json"
    agy_cfg.write_text(json.dumps({"mcpServers": {"other_tool": {"command": "echo"}}}), encoding="utf-8")

    (tmp_path / ".codex").mkdir(parents=True)
    codex_cfg = tmp_path / ".codex" / "config.toml"
    codex_cfg.write_text('model = "o3"\n\n[mcp_servers.existing]\ncommand = "foo"\n', encoding="utf-8")

    (tmp_path / ".codeium" / "windsurf").mkdir(parents=True)

    res_sk = browser_cli.install_skills(targets=["claude", "codex", "antigravity", "windsurf"], home=tmp_path, install_bin=True)
    assert (tmp_path / ".codex" / "skills" / "moltskin-browser" / "SKILL.md").exists()
    assert (tmp_path / ".agents" / "skills" / "moltskin-browser" / "SKILL.md").exists()
    assert (tmp_path / ".gemini" / "config" / "skills" / "moltskin-browser" / "SKILL.md").exists()
    assert (tmp_path / ".codeium" / "windsurf" / "skills" / "moltskin-browser" / "SKILL.md").exists()
    assert Path(res_sk["mcp_bin"]).exists()

    res_mcp = browser_cli.install_mcp_configs(targets=["antigravity", "codex", "claude", "windsurf"], home=tmp_path, toolset="core")
    assert set(res_mcp["configured"].keys()) == {"antigravity", "codex", "claude", "windsurf"}

    # Existing Antigravity MCP server preserved alongside moltskin
    agy_parsed = json.loads(agy_cfg.read_text(encoding="utf-8"))
    assert "other_tool" in agy_parsed["mcpServers"]
    assert "moltskin" in agy_parsed["mcpServers"]
    assert "--toolset" in agy_parsed["mcpServers"]["moltskin"]["args"]

    # Existing Codex config preserved and re-running install_mcp_configs is idempotent (no duplicate sections)
    browser_cli.install_mcp_configs(targets=["codex"], home=tmp_path, toolset="full")
    codex_text = codex_cfg.read_text(encoding="utf-8")
    assert 'model = "o3"' in codex_text
    assert "[mcp_servers.existing]" in codex_text
    assert codex_text.count("[mcp_servers.moltskin]") == 1
    assert '"full"' in codex_text

    det = browser_cli.detect_agent_skills(home=tmp_path)
    by_id = {a["id"]: a for a in det["agents"]}
    assert by_id["antigravity"]["mcp_installed"] is True
    assert by_id["codex"]["mcp_installed"] is True
    assert by_id["windsurf"]["mcp_installed"] is True
    assert ".venv/bin/python moltskin/services/core/mcp_server.py" not in det["mcp_command"]


def test_ref_cache_store_isolates_concurrent_agent_sessions(tmp_path):
    store = browser_cli._RefCacheStore(tmp_path / "cli_refs.json")
    store.select_target("pf_shared", "tab_agy", url="https://a.example", refs={"@1": {"selector": "#a"}}, session_key="antigravity")
    store.select_target("pf_shared", "tab_codex", url="https://b.example", refs={"@1": {"selector": "#b"}}, session_key="codex")

    tid_agy, refs_agy, _ = store.load_profile_state("pf_shared", session_key="antigravity")
    tid_codex, refs_codex, _ = store.load_profile_state("pf_shared", session_key="codex")
    assert tid_agy == "tab_agy" and refs_agy["@1"]["selector"] == "#a"
    assert tid_codex == "tab_codex" and refs_codex["@1"]["selector"] == "#b"


# ---------------------------------------------------------------------------
# 4. Internal Side Agent Upgrades (Gates, PII, Local-Only SSE, Loop & Malformed JSON)
# ---------------------------------------------------------------------------


def test_side_agent_publish_gate_catches_at_refs_frame_refs_and_batch_snap_refs(data_dir):
    # 1) @N ref inside run_browser_steps resolved from agent-refs cache
    refs_dir = data_dir / "agent-refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    (refs_dir / "pf_1.json").write_text(
        json.dumps({"pf_1": {"last_target_id": "t1", "targets": {"t1": {"refs": {"@5": {"selector": "button.go", "label": "Publish Post"}}}}}}),
        encoding="utf-8",
    )
    assert agent_tools._is_high_impact_or_publish(
        "run_browser_steps",
        {"profile_id": "pf_1", "steps": [{"action": "click", "target": "@5"}]},
    ) is True

    # 2) frame-ref: OOPIF button caught on click_element
    cdp_common.remember_snapshot_refs([{"selector": "frame-ref:t1:1:9", "label": "Delete Account"}])
    assert agent_tools._is_high_impact_or_publish(
        "click_element",
        {"profile_id": "pf_1", "selector": "frame-ref:t1:1:9"},
    ) is True

    # 3) snap-ref: caught in batch_dispatch_windows
    cdp_common.remember_snapshot_refs([{"ref": "snap-ref:pk:1:3:aaaa", "selector": "#btn", "label": "Submit Order"}])
    assert agent_tools._is_high_impact_or_publish(
        "batch_dispatch_windows",
        {"tasks": [{"profile_id": "pf_1", "click_selector": "snap-ref:pk:1:3:aaaa"}]},
    ) is True


def test_pii_redaction_preserves_hrefs_tweet_ids_and_timestamps_while_redacting_cards():
    sample = {
        "href": "https://x.com/user/status/1865432109876543210",
        "text": "Order #12345678901234 at 1735030340000; card 4111-1111-1111-1111; mail a@b.com",
    }
    redacted = agent_tools.redact_pii_for_cloud_llm(sample)
    assert redacted["href"] == "https://x.com/user/status/1865432109876543210"
    assert "12345678901234" in redacted["text"]
    assert "1735030340000" in redacted["text"]
    assert "4111-1111-1111-1111" not in redacted["text"]
    assert "[REDACTED_CARD]" in redacted["text"]
    assert "[REDACTED_EMAIL]" in redacted["text"]


def test_side_agent_local_only_sse_error_and_malformed_json_and_loop_guard(data_dir, monkeypatch):
    from moltskin.services.core import db

    db.init_db()
    db.set_setting("agent_local_only", True)
    monkeypatch.setattr(
        side_agent,
        "resolve_model_target",
        lambda *_a, **_kw: {
            "provider": "deepseek",
            "provider_name": "DeepSeek",
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test",
        },
    )
    events = [
        json.loads(line.removeprefix("data: ").strip())
        for line in side_agent.orchestrator.stream_user_turn(user_message="hi")
        if line.startswith("data:")
    ]
    assert any(ev.get("type") == "error" and ev.get("code") == "LOCAL_ONLY_BLOCKED" for ev in events)

    # Disable local-only and test malformed tool JSON + repeated identical failure loop guard
    db.set_setting("agent_local_only", False)
    round_counter = {"n": 0}

    def _looping_llm(messages, **_kw):
        round_counter["n"] += 1
        # Round 1: malformed JSON; Rounds 2..4: identical failing tool call
        if round_counter["n"] == 1:
            yield {
                "type": "_assistant_done",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "c_bad", "type": "function", "function": {"name": "click_element", "arguments": "{broken"}}
                    ],
                },
            }
            return
        yield {
            "type": "_assistant_done",
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c_loop_{round_counter['n']}",
                        "type": "function",
                        "function": {"name": "click_element", "arguments": json.dumps({"profile_id": "pf_missing", "selector": "#x"})},
                    }
                ],
            },
        }

    out_events = [
        json.loads(line.removeprefix("data: ").strip())
        for line in side_agent.orchestrator.stream_user_turn(
            user_message="try click",
            mode="auto",
            completion_fn=_looping_llm,
        )
        if line.startswith("data:")
    ]
    # Round 1 malformed JSON returned JSON_PARSE_ERROR without executing; loop stopped at round 4 (3 identical fails)
    assert round_counter["n"] == 4
    assert any(ev.get("type") == "step_done" and ev.get("call_id") == "c_bad" and ev.get("ok") is False for ev in out_events)
    assert any(ev.get("type") == "text" and "自动中止循环" in ev.get("delta", "") for ev in out_events)


@pytest.mark.skipif(
    os.getenv("MOLTSKIN_TEST_NATIVE_BROWSERS") != "1",
    reason="needs the installed Chromium build",
)
def test_live_chromium_spa_ring_buffer_contenteditable_and_key_chords(api):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    all_tools = [t.name for t in mcp_server.mcp._tool_manager.list_tools()]
    assert len(all_tools) == 75
    assert len(mcp_server._MCP_CORE_TOOLSET) >= 30 and mcp_server._MCP_CORE_TOOLSET.issubset(set(all_tools))

    html = b"""<!doctype html><html><head><meta charset="utf-8"><title>Agent Upgrade Smoke</title>
    <style>body{height:2400px;padding:24px;font-family:sans-serif}</style></head>
    <body>
      <div id="sw" role="switch" aria-checked="false" tabindex="0" onclick="this.setAttribute('aria-checked','true'); window.__sw=true;">Dark Mode</div>
      <div id="ce" contenteditable="true" style="border:1px solid #888;padding:8px;min-height:28px;">init</div>
      <input id="inp" type="text" value="hello">
      <button id="btn1" type="button" onclick="window.__b1=true;">First Action</button>
      <dialog open aria-label="Quick Confirm"><p>Ready</p></dialog>
      <script>
        window.__keys = [];
        document.getElementById('inp').addEventListener('keydown', e => {
          window.__keys.push({key:e.key, code:e.code, ctrl:e.ctrlKey, vk:e.keyCode});
        });
      </script>
    </body></html>"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *_args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        prof = api.post(
            "/api/v1/profiles",
            json={"name": "Live Agent Upgrade Smoke", "engine": "chromium", "headless": True, "startup_page": "blank"},
        ).raise_for_status().json()["data"]
        pid = prof["id"]
        udir = prof["user_data_dir"]
        api.post(f"/api/v1/profiles/{pid}/launch").raise_for_status()
        try:
            cdp.navigate(udir, f"http://127.0.0.1:{port}/", wait_until="load")
            snap1 = cdp.snapshot(udir)
            assert snap1.get("active_modal") == "Quick Confirm"
            assert "scroll_pct" in (snap1.get("viewport") or {})
            els = snap1.get("elements") or []
            sw_el = next((e for e in els if e.get("role") == "switch"), None)
            ce_el = next((e for e in els if e.get("selector") == "#ce"), None)
            b1_el = next((e for e in els if e.get("selector") == "#btn1"), None)
            assert sw_el is not None and sw_el.get("checked") is False
            assert ce_el is not None and b1_el is not None

            # 4-generation ring buffer: taking snap2 must NOT invalidate snap1's ref!
            snap2 = cdp.snapshot(udir)
            assert snap2["elements"]
            cdp.click(udir, selector=b1_el["ref"], humanize_input="fast")
            assert cdp.evaluate(udir, "window.__b1 === true")["result"] is True

            # contenteditable fill with ZWJ emoji cluster
            cdp.fill(udir, selector="#ce", value="Hello \U0001f468\u200d\U0001f4bb world!", clear=True, humanize_input="fast")
            ce_text = cdp.evaluate(udir, "document.getElementById('ce').textContent")["result"]
            assert "Hello" in ce_text and "\U0001f468\u200d\U0001f4bb" in ce_text

            # Modifier chord (Control+a), extended key (Home), and '.' Period VK 190
            cdp.click(udir, selector="#inp", humanize_input="fast")
            cdp.press_key(udir, "Control+a", humanize_input="fast")
            cdp.press_key(udir, "Home", humanize_input="fast")
            cdp.press_key(udir, ".", humanize_input="fast")
            keys = cdp.evaluate(udir, "window.__keys")["result"]
            assert any(k["key"] == "a" and k["ctrl"] for k in keys)
            assert any(k["key"] == "Home" and k["vk"] == 36 for k in keys)
            assert any(k["key"] == "." and k["vk"] == 190 and k["code"] == "Period" for k in keys)
        finally:
            api.post(f"/api/v1/profiles/{pid}/stop").raise_for_status()
    finally:
        srv.shutdown()
        srv.server_close()
