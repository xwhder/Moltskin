"""Local dashboard workflows exercised in the installed Chromium."""

import json
import os
import re
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from chromium.native import default_binary, probe


pytestmark = pytest.mark.skipif(os.getenv("MOLTSKIN_TEST_NATIVE_BROWSERS") != "1", reason="needs the installed Chromium build")


@pytest.fixture
def panel(data_dir):
    from moltskin.services.core.main import app

    with TestClient(app) as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(probe(default_binary())[0]))
        page = browser.new_page(viewport={"width": 1280, "height": 800})

        def serve(route):
            request = route.request
            url = urlsplit(request.url)
            target = url.path + ("?" + url.query if url.query else "")
            fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "origin", "referer")}
            response = server.request(request.method, target, headers=fwd_headers, content=request.post_data_buffer)
            route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

        page.route("http://panel.test/**", serve)
        page.goto("http://panel.test/#/windows")
        yield page
        browser.close()


def wait_for_startup(panel):
    """Wait for the last start-up redraw: team sync status loads a second after the page and redraws the table."""
    panel.wait_for_function("() => !state.loading && !dashboardLoading && 'device_id' in window.__teamSyncStatus")


def test_openai_protocol_selector_persists_and_is_scoped_to_provider(panel):
    panel.goto("http://panel.test/#/settings")
    panel.locator('[data-st-tab="ai"]').click()
    panel.locator("#sOpenPresetBtn").click()
    panel.locator('[data-preset-id="openai"]').click()
    protocol = panel.locator("#sAgentCustomProtocol")
    expect(protocol).to_be_visible()
    expect(protocol).to_have_value("openai")
    expect(panel.locator("#sAgentCustomNameWrap")).to_be_hidden()
    anthropic = protocol.locator('option[value="anthropic"]')
    expect(anthropic).to_be_disabled()
    protocol.select_option("responses")
    panel.locator("#sAgentBaseUrl").fill("http://127.0.0.1:8080/v1")
    with panel.expect_response(
        lambda response: response.request.method == "PUT" and response.url.endswith("/api/v1/agent/config")
    ) as saved:
        panel.locator("#sSaveDeepseekBtn").click()
    assert saved.value.json()["data"]["protocol"] == "responses"
    card = panel.locator('[data-pcard-id="openai"]')
    expect(card).to_contain_text("Responses")
    card.locator('[data-pcard-act="edit"]').click()
    expect(protocol).to_have_value("responses")

    panel.locator("#sOpenPresetBtn").click()
    panel.locator('[data-preset-id="__blank__"]').click()
    expect(panel.locator("#sAgentCustomNameWrap")).to_be_visible()
    expect(anthropic).to_be_enabled()
    expect(protocol).to_have_value("openai")


def test_team_sync_confirmations_target_the_displayed_owner_and_version(panel):
    recorded = {}
    lock = {"profile_id": "test", "holder": "Alice", "lock_token": "first", "active": True}
    remote = {"revision": 4, "updated_by": "Bob"}

    def sync_endpoint(route):
        endpoint = urlsplit(route.request.url).path.rsplit("/", 1)[-1]
        if endpoint == "config":
            return route.fulfill(json={"data": {"enabled": True, "provider": "local"}})
        if endpoint == "status":
            return route.fulfill(json={"data": {
                "enabled": True, "locks": {"test": lock},
                "conflicts": [{"profile_id": "test", "message": "conflict"}],
            }})
        if endpoint == "revision":
            return route.fulfill(json={"data": remote})
        recorded[endpoint] = route.request.post_data_json
        code = "TEAM_LOCK_CHANGED" if endpoint == "unlock" else "SYNC_CONFLICT"
        return route.fulfill(status=409, json={"error": {"code": code, "message": "changed"}})

    panel.route("**/api/v1/sync/**", sync_endpoint)
    panel.goto("http://panel.test/#/settings")
    panel.locator('[data-st-tab="team"]').click()
    panel.locator("[data-ts-unlock='test']").click()
    expect(panel.locator("#confirmMask")).to_be_visible()
    lock.update(holder="Carol", lock_token="second")
    panel.evaluate("window.loadTeamSync()")
    panel.locator("#confirmOk").click()
    expect(panel.locator("#tsLocksList")).to_contain_text("Carol")
    panel.locator("[data-ts-resolve-push='test']").click()
    expect(panel.locator("#confirmText")).to_contain_text("v4")
    expect(panel.locator("#confirmText")).to_contain_text("Bob")
    remote.update(revision=5)
    with panel.expect_response("**/api/v1/sync/profiles/test/push"):
        panel.locator("#confirmOk").click()
    assert recorded == {
        "unlock": {"force": True, "expected_token": "first"},
        "push": {"force": True, "expected_revision": 4},
    }


@pytest.mark.parametrize("request_fields", [False, True], ids=["page-and-image", "text-labels"])
def test_agent_snapshot_evidence_live_and_in_history(panel, request_fields):
    card = {
        "card_type": "snapshot_report",
        "items": [
            {"profile_id": "one", "name": "窗口一", "ok": True, "has_preview": False,
             "title": "<b>页面标题</b>", "url": "https://one.test/results", "next_text_offset": 1000},
            {"profile_id": "two", "name": "窗口二", "ok": False, "has_preview": True,
             "error": "页面读取超时"},
            {"profile_id": "three", "name": "窗口三", "ok": True, "has_preview": False},
        ],
    }
    if request_fields:
        card["requested_fields"] = ["地址", "<b>状态</b>"]
        card["items"][0].update(matched_fields=["地址"], missing_fields=["<b>状态</b>"])
        card["items"][2].update(matched_fields=card["requested_fields"], missing_fields=[])
    step = {"call_id": "read", "tool": "compare_windows_snapshots", "ok": True, "card": card}
    events = [{"type": "step_start", **step}, {"type": "step_done", **step}, {"type": "done"}]
    panel.route("**/api/v1/agent/chat", lambda route: route.fulfill(
        content_type="text/event-stream",
        body="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    ))
    panel.evaluate("sendAgentPrompt('读取目标窗口')")
    report = panel.locator("#agentTimeline .agent-batch-card")
    expect(report).to_contain_text("页面读取 2/3 · 截图 1/3")
    expect(report.locator(".agent-batch-row").nth(0)).to_contain_text("页面已读取 · 无截图 · 还有后续正文")
    expect(report).to_contain_text("<b>页面标题</b>")
    expect(report.locator(".agent-batch-row").nth(1)).to_contain_text("读取失败 · 已截图")
    expect(report).to_contain_text("页面读取超时")
    if request_fields:
        expect(report).to_contain_text("指定文本全部定位 1/3 窗")
        expect(report.locator(".agent-batch-row").nth(0)).to_contain_text("未定位：<b>状态</b>")
        expect(report.locator(".agent-batch-row").nth(1)).to_contain_text("指定文本未核对")
        expect(report.locator(".agent-batch-row").nth(2)).to_contain_text("指定文本均已定位")
    else:
        expect(report).not_to_contain_text("指定文本")
    live_text = report.text_content()

    legacy = {"type": "step", "tool": "compare_windows_snapshots", "ok": True,
              "summary": "已并发采集 4/4 个窗口的实时快照"}
    panel.route("**/api/v1/agent/threads/test-history", lambda route: route.fulfill(
        json={"data": {"id": "test-history", "ui_events": [legacy, {"type": "step", **step}]}},
    ))
    panel.evaluate("loadSavedAgentThread('test-history')")
    expect(report).to_have_count(1)
    assert report.text_content() == live_text
    expect(panel.locator("#agentTimeline .agent-step").first).to_contain_text("截图 4/4 · 未记录逐窗页面读取状态")


@pytest.fixture
def agent_history(panel):
    panel.clock.set_fixed_time("2025-04-20T12:00:00+08:00")
    dates = panel.evaluate("""() => [0, 1].map(daysAgo => {
        const day = new Date();
        day.setDate(day.getDate() - daysAgo);
        return day.toISOString();
    })""")
    profile_ids = []
    for name in ("华南测试窗", "东区单据复核窗口"):
        profile = panel.evaluate("""name => api('/profiles', {
            method: 'POST', body: JSON.stringify({name})
        })""", name)
        profile_ids.append(profile["id"])
    panel.evaluate("refresh()")
    threads = {
        "shipping": {"id": "shipping", "title": "核对发货", "scope_profiles": profile_ids,
                     "created_at": dates[0], "updated_at": dates[0]},
        "inventory": {"id": "inventory", "title": "核对库存", "scope_profiles": [],
                      "created_at": dates[1], "updated_at": dates[1]},
    }
    panel.route("**/api/v1/agent/threads", lambda route: route.fulfill(
        json={"data": list(threads.values())},
    ))
    deletes = []

    def thread_detail(route):
        thread_id = urlsplit(route.request.url).path.rsplit("/", 1)[-1]
        if route.request.method == "DELETE":
            deletes.append(thread_id)
            del threads[thread_id]
            route.fulfill(json={"data": {"deleted": True}})
        elif route.request.method == "GET":
            thread = threads[thread_id]
            route.fulfill(json={"data": {**thread, "ui_events": [
                {"type": "user", "text": f"此前的问题：{thread['title']}"},
                {"type": "bot_text", "text": f"已记录：{thread['title']}"},
            ]}})
        else:
            route.fulfill(status=405)

    panel.route("**/api/v1/agent/threads/*", thread_detail)
    panel.evaluate("toggleSideAgent(true)")
    return deletes


def test_agent_history_search_switch_keyboard_and_narrow_viewport(panel, agent_history):
    panel.set_viewport_size({"width": 360, "height": 720})
    toggle = panel.locator("#agentThreadsBtn")
    dialog = panel.get_by_role("dialog", name="历史对话")
    toggle.click()
    expect(panel.locator("#agentThreadHistory:popover-open")).to_be_visible()
    expect(dialog.get_by_text("今天", exact=False)).to_be_visible()
    expect(dialog.get_by_text("昨天", exact=False)).to_be_visible()
    bounds = dialog.bounding_box()
    assert bounds is not None and 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= 360.5
    search = dialog.locator("#agentHistorySearch")
    search.fill("不存在的窗口")
    expect(dialog.get_by_text("没有找到「不存在的窗口」相关的对话", exact=False)).to_be_visible()
    expect(dialog.locator("[data-load-thread]")).to_have_count(0)
    search.fill("单据复核")
    shipping = dialog.locator('[data-load-thread="shipping"]')
    expect(shipping).to_be_visible()
    expect(dialog.locator('[data-load-thread="inventory"]')).to_have_count(0)
    shipping.click()
    expect(dialog).to_be_hidden()
    timeline = panel.locator("#agentTimeline")
    expect(timeline).to_contain_text("此前的问题：核对发货")
    expect(timeline).to_contain_text("已记录：核对发货")

    toggle.click()
    expect(shipping).to_have_attribute("aria-current", "true")
    search.fill("库存")
    expect(dialog.locator("[data-load-thread]")).to_have_count(1)
    inventory = dialog.locator('[data-load-thread="inventory"]')
    inventory.click()
    expect(timeline).to_contain_text("此前的问题：核对库存")
    expect(timeline).not_to_contain_text("核对发货")

    toggle.click()
    expect(inventory).to_have_attribute("aria-current", "true")
    search.focus()
    search.press("Escape")
    expect(dialog).to_be_hidden()
    expect(toggle).to_be_focused()
    toggle.click()
    expect(dialog).to_be_visible()
    toggle.click()
    expect(dialog).to_be_hidden()


def test_agent_history_inline_delete_cancel_and_confirm(panel, agent_history):
    panel.locator("#agentThreadsBtn").click()
    dialog = panel.locator("#agentThreadHistory:popover-open")
    search = dialog.locator("#agentHistorySearch")
    search.fill("核对")
    row = dialog.locator('.thread-history-row:has([data-load-thread="shipping"])')
    delete = row.locator('[data-del-thread="shipping"]')
    expect(delete).to_have_accessible_name(re.compile("删除对话"))
    row.hover()
    delete.click()
    cancel = dialog.locator("[data-cancel-del]")
    confirm = dialog.locator('[data-confirm-del="shipping"]')
    expect(cancel).to_be_visible()
    expect(confirm).to_be_visible()
    cancel.click()
    expect(search).to_have_value("核对")
    expect(dialog.locator("[data-load-thread]")).to_have_count(2)
    assert agent_history == []

    search.fill("发货")
    expect(dialog.locator("[data-load-thread]")).to_have_count(1)
    row.hover()
    delete.click()
    dialog.locator('[data-confirm-del="shipping"]').click()
    expect(dialog.locator('[data-load-thread="shipping"]')).to_have_count(0)
    expect(dialog).to_be_visible()
    assert agent_history == ["shipping"]
    search.fill("")
    expect(dialog.locator('[data-load-thread="inventory"]')).to_be_visible()
    expect(dialog.locator("[data-load-thread]")).to_have_count(1)


def test_agent_history_scope_disclosure_and_arrow_navigation(panel, agent_history):
    panel.locator("#agentThreadsBtn").click()
    dialog = panel.locator("#agentThreadHistory:popover-open")
    search = dialog.locator("#agentHistorySearch")
    shipping = dialog.locator('[data-load-thread="shipping"]')
    inventory = dialog.locator('[data-load-thread="inventory"]')
    row = dialog.locator('.thread-history-row:has([data-load-thread="shipping"])')
    for name in ("华南测试窗", "东区单据复核窗口"):
        expect(row.get_by_text(name, exact=False)).to_be_visible()

    search.focus()
    panel.keyboard.press("ArrowDown")
    expect(shipping).to_be_focused()
    panel.keyboard.press("ArrowDown")
    expect(inventory).to_be_focused()
    panel.keyboard.press("ArrowUp")
    expect(shipping).to_be_focused()
    panel.keyboard.press("Enter")
    expect(dialog).to_be_hidden()
    expect(panel.locator("#agentTimeline")).to_contain_text("此前的问题：核对发货")


def test_totp_button_appears_after_saving_a_key_for_that_window(panel):
    import base64
    import secrets

    profile = panel.evaluate("""() => api('/profiles', {
        method: 'POST', body: JSON.stringify({name: 'Authenticator test'})
    })""")
    panel.evaluate("refresh()")
    button = panel.locator(f'[data-action="copy-totp"][data-id="{profile["id"]}"]')
    expect(button).to_have_count(0)
    panel.evaluate("id => openProfileModal(id, {section: 'profileSocial'})", profile["id"])
    panel.locator("#fTotpSecret").fill(base64.b32encode(secrets.token_bytes(20)).decode("ascii"))
    panel.locator("#confirmProfile").click()
    expect(button).to_be_visible()


def test_saved_memory_card_is_read_only_and_quick_cfg_removed(panel):
    card = {"card_type": "memory_saved", "profile": {"name": "测试窗口"},
            "sop_playbook": "已保存的流程"}
    panel.route("**/api/v1/agent/threads/saved-memory", lambda route: route.fulfill(
        json={"data": {"id": "saved-memory", "ui_events": [
            {"type": "step", "tool": "save_window_memory", "ok": True, "card": card},
        ]}},
    ))
    panel.evaluate("toggleSideAgent(true)")
    panel.evaluate("loadSavedAgentThread('saved-memory')")
    report = panel.locator("#agentTimeline .agent-memory-card")
    expect(report).to_contain_text("已保存的流程")
    expect(report.get_by_role("button")).to_have_count(0)
    expect(panel.locator("#agentMemoryBtn, #agentMemoryDrawer")).to_have_count(0)
    expect(panel.locator("#agentQuickCfg, #agentCfgToggleBtn")).to_have_count(0)
    expect(panel.locator("#page-home, a[href='#/home']")).to_have_count(0)
    expect(panel.locator("#agentPinAddBtn")).to_be_visible()
    panel.goto("http://panel.test/#/home")
    expect(panel).to_have_url("http://panel.test/#/windows")
    expect(panel.locator("#page-windows")).to_have_class(re.compile(r"\bactive\b"))

    # Verify pending-password prompt & multi-platform independent credential tabs (X + Walmart)
    panel.evaluate(
        "() => api('/profiles', {method: 'POST', body: JSON.stringify({name: 'X+Walmart 店铺号', social_platforms: ['x', 'walmart']})})"
    )
    panel.evaluate("refresh()")
    row = panel.locator("#rows tr").filter(has_text="X+Walmart 店铺号")
    pending_btn = row.get_by_role("button", name="账号密码待输入中")
    expect(pending_btn).to_be_visible()
    pending_btn.click()
    expect(panel.locator("#profileSocial")).to_be_visible()
    expect(panel.locator("#fPlatformCredTabsWrap")).to_be_visible()
    expect(panel.locator("#fPlatformCredTabs [data-cred-tab]")).to_have_count(2)
    expect(panel.locator("#fAccountUserLabel")).to_contain_text("X ·")
    panel.locator("#fAccountUser").fill("@x_official")
    panel.locator("#fAccountPass").fill("x-pass-123!")
    panel.locator("#confirmProfile").click()

    # Now X is configured, so row specifically prompts for Walmart's missing password and opens straight onto Walmart tab
    walmart_btn = row.get_by_role("button", name="Walmart 密码待输入")
    expect(walmart_btn).to_be_visible()
    walmart_btn.click()
    expect(panel.locator("#fAccountUserLabel")).to_contain_text("Walmart ·")
    panel.locator("#fAccountUser").fill("seller@walmart-store.com")
    panel.locator("#fAccountPass").fill("wmt-pass-456!")
    panel.locator("#confirmProfile").click()
    expect(row.locator(".cred-pending-pill")).to_have_count(0)
    expect(row.locator(".social-pill")).to_have_count(2)
    expect(row).to_contain_text("@x_official")
    expect(row).to_contain_text("seller@walmar")


def test_oversized_snapshot_request_shows_the_batch_limit_in_sidebar(panel):
    from moltskin.services.core import agent

    session = agent.AgentSession("snapshot-limit")
    call = {"id": "oversize", "function": {
        "name": "compare_windows_snapshots",
        "arguments": json.dumps({"profile_ids": [f"test-{i}" for i in range(9)]}),
    }}
    stream = "".join(agent.AgentOrchestrator()._execute_tool_batch(
        session, [call], mode="auto", model="test",
    ))
    panel.route("**/api/v1/agent/chat", lambda route: route.fulfill(
        content_type="text/event-stream", body=stream + 'data: {"type":"done"}\n\n',
    ))
    panel.evaluate("sendAgentPrompt('读取所有九个窗口')")
    step = panel.locator("#agentTimeline .agent-step.err")
    expect(step).to_contain_text("9 个不同窗口")
    expect(step).to_contain_text("请分批读取，每批最多 8 个窗口")
    expect(panel.locator("#agentTimeline .agent-batch-card")).to_have_count(0)


def test_proxy_import_formats_credentials_and_physical_lines(panel):
    lines = [
        "\ufeff# proxies", "", "socks5://user%3Aone:p%40ss%2Fword@[2001:0db8::1]:1080",
        "SOCKS5,[2001:db8::1],1080,,", "host,port,username,password",
        'example.test.,80,fixture,"comma, double""quote"', "EXAMPLE.test:80:other:private",
        "127.0.0.2:3128:name:with:colons", "https;localhost;443;;", "localhost 8888 name pass",
        "protocol,host,port,username,password", "https,localhost,443,,", "192.0.2.3:1080",
        "[2001:db8::1],8080,name,pass",
    ]
    existing = [{"protocol": "http", "host": "192.0.2.3", "port": 1080}]
    rows = panel.evaluate("([text, saved]) => parseProxyImport(text, saved)", ["\r\n".join(lines), existing])
    assert [(row["line"], row["status"]) for row in rows] == [
        (3, "valid"), (4, "duplicate"), (6, "valid"), (7, "duplicate"), (8, "valid"),
        (9, "valid"), (10, "valid"), (12, "duplicate"), (13, "duplicate"), (14, "valid"),
    ]
    assert rows[0]["item"] == {"protocol": "socks5", "host": "[2001:db8::1]", "port": 1080,
                               "username": "user:one", "password": "p@ss/word"}
    assert rows[2]["item"]["password"] == 'comma, double"quote'
    assert rows[4]["item"]["password"] == "with:colons"
    assert rows[-2]["reason"] != rows[1]["reason"]
    assert all("password" not in row["item"] and "username" not in row["item"]
               for row in rows if row["status"] == "duplicate")

    invalid = [
        "192.0.2.256:80", "127.1:80", "0177.0.0.1:80", "0x7f.0.0.1:80", "[2001::x]:80",
        "http://name:fixture-secret@host:65536", "https://u%ZZ:fixture-secret@host:443",
        "http://u%3Aone:fixture-secret@host:80", "http://u:%0a@host:80",
        "https://user:fixture-secret@host", "https://host:80/path", "invalid@host:8080",
        "ftp://name:fixture-secret@host:21", 'host,80,user,"unterminated', "host,80,user,pass,extra",
        "example.test,8080,,fixture-secret",
    ]
    issues = panel.evaluate("text => parseProxyImport(text)", "\n".join(invalid))
    assert len(issues) == len(invalid)
    assert all(row["status"] == "invalid" and "item" not in row and "fixture-secret" not in row["reason"]
               for row in issues)


def test_nested_dialog_keyboard_and_mobile_navigation(panel):
    page = panel
    page.wait_for_load_state("networkidle")
    trigger = page.locator("#windowEmptyCreate")
    expect(trigger).to_be_visible()
    trigger.focus()
    trigger.press("Enter")
    name = page.locator("#fName")
    expect(name).to_be_visible()
    expect(name).to_be_focused()
    name.fill("Editor draft")
    # Built-in vertical workbenches are opt-in Open-Core plugins (0 module checkboxes until enabled)
    expect(page.locator('#fModule input[type="checkbox"]')).to_have_count(0)
    expect(page.locator("#fModule")).to_contain_text("工作台插件")
    expect(name).to_have_value("Editor draft")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()

    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#viewGrid")).to_have_attribute("aria-pressed", "true")
    menu = page.locator("#mobileNavBtn")
    menu.press("Enter")
    expect(page.locator("#mobileNavDrawer")).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_focused()
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator("#viewTable")).to_have_attribute("aria-pressed", "true")


@pytest.mark.parametrize("live", [False, True])
def test_profile_launch_refreshes_once_before_opening_monitor(panel, live):
    panel.route("**/profiles/*/launch", lambda route: route.fulfill(json={"data": {"state": "running"}}))
    result = panel.evaluate("""async live => {
        const {id} = await api("/profiles", {method: "POST", body: JSON.stringify({name: "Test window"})});
        await refresh();
        const events = [];
        const original = refresh;
        window.refresh = async (options) => {
            await original(options);
            events.push("refreshed");
        };
        window.openLiveViewport = () => events.push("live");
        window.dockWindowInRightMonitor = () => events.push("dock");
        await startProfile(id, {openLive: live});
        return {events, busy: state.busy.has(id), visible: $("launchMask").open};
    }""", live)
    assert result == {"events": ["refreshed", "live" if live else "dock"], "busy": False, "visible": False}


def test_open_progress_background_and_failure(panel):
    for name in ("Window A", "Window B"):
        panel.evaluate("name => api('/profiles', {method: 'POST', body: JSON.stringify({name, engine: 'chromium'})})", name)
    panel.evaluate("refresh()")
    rows = panel.locator("#rows tr")
    first = rows.filter(has_text="Window A")
    second = rows.filter(has_text="Window B")
    pending = []
    panel.route("**/profiles/*/launch", lambda route: pending.append(route))
    dialog = panel.get_by_role("dialog", name="正在启动浏览器")

    with panel.expect_request("**/launch"):
        first.get_by_role("button", name="打开", exact=True).press("Enter")
    expect(dialog).to_contain_text("Window A")
    expect(dialog.get_by_role("progressbar")).to_be_visible()
    assert dialog.get_by_role("progressbar").get_attribute("aria-valuenow") is None
    expect(dialog.get_by_role("button", name="后台继续")).to_be_focused()
    panel.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(first.get_by_role("button", name="Window A")).to_be_focused()
    expect(first.get_by_role("button", name="正在处理")).to_be_disabled()
    first.get_by_label("更多操作").click()
    expect(panel.locator('[data-cmd="start"]')).to_be_disabled()
    panel.keyboard.press("Escape")

    with panel.expect_request("**/launch"):
        second.get_by_role("button", name="打开", exact=True).click()
    expect(dialog).to_contain_text("Window B")
    assert len(pending) == 2
    pending[0].fulfill(json={"data": {"state": "running", "session_id": "a"}})
    expect(panel.locator("#toast")).to_have_text("「Window A」已启动")
    expect(dialog).to_contain_text("Window B")
    pending[1].fulfill(status=409, json={"error": {"message": "已达到并发上限"}})
    failed = panel.get_by_role("dialog", name="启动失败")
    expect(failed).to_be_visible()
    expect(failed.locator("#launchStatus")).to_have_text("已达到并发上限")
    expect(failed.get_by_role("progressbar")).to_have_count(0)
    failed.get_by_role("button", name="返回列表").click()
    expect(second.get_by_role("button", name="打开", exact=True)).to_be_enabled()

    with panel.expect_request("**/launch"):
        second.get_by_role("button", name="打开", exact=True).click()
    pending[2].fulfill(json={"data": {"state": "running", "session_id": "b"}})
    expect(dialog).to_have_count(0)
    expect(panel.locator("#toast")).to_have_text("「Window B」已启动")


def test_proxy_selection_create_edit_and_batch(panel):
    def add_proxy(name, **extra):
        return panel.evaluate("""proxy => api('/proxies', {method: 'POST', body: JSON.stringify(proxy)})""",
                              {"name": name, "host": "office.example.test", "port": 8100, **extra})["id"]

    fixed = add_proxy("Office")
    authenticated = add_proxy("Accounts", username="member")
    panel.evaluate("refreshProxies()")
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("Office window")
    panel.locator('button[aria-controls="profileNetwork"]').click()
    proxy = panel.locator("#fProxy")
    proxy.select_option(authenticated)
    panel.locator('button[aria-controls="profileBrowser"]').click()
    panel.locator("#confirmProfile").click()
    row = panel.locator("#rows tr").filter(has_text="Office window")
    expect(row.locator(".addr")).to_have_text("Accounts")
    row.get_by_label("更多操作").click()
    panel.locator('[data-cmd="edit"]').click()
    panel.locator('button[aria-controls="profileNetwork"]').click()
    expect(proxy).to_have_value(authenticated)
    proxy.select_option(fixed)
    expect(panel.locator("#fNetworkSummary")).to_contain_text("Office")
    panel.locator("#confirmProfile").click()
    expect(row.locator(".addr")).to_have_text("Office")
    row.get_by_label("更多操作").click()
    panel.locator('[data-cmd="edit"]').click()
    panel.locator('button[aria-controls="profileNetwork"]').click()
    proxy.select_option("")
    panel.locator("#confirmProfile").click()
    expect(row.locator(".addr")).to_have_text("系统网络")

    panel.locator("#createMenuBtn").click()
    panel.locator('[data-create="batch"]').click()
    panel.locator("#bPrefix").fill("Team")
    panel.locator("#bCount").fill("2")
    bulk = panel.locator("#bProxy")
    expect(bulk.locator(f'option[value="{authenticated}"]')).not_to_be_disabled()
    bulk.select_option(fixed)
    panel.locator("#confirmBatch").click()
    expect(panel.locator("#rows tr .cell-name .txt").first).to_have_text("Team-2")
    for name in ("Team-1", "Team-2"):
        expect(panel.locator("#rows tr").filter(has_text=name).locator(".addr")).to_have_text("Office")


def test_chromium_permission_controls_create_edit_and_batch(panel, monkeypatch):
    from chromium import native

    # Exercise the panel for a capable build even when the installed UI test browser is older.
    probe_capabilities = native.probe_capabilities

    def privacy_capabilities(binary):
        path, version, capabilities = probe_capabilities(binary)
        return path, version, capabilities | {
            native.CANVAS_READBACK_CAPABILITY, native.WEBGL_DEBUG_INFO_CAPABILITY, native.HARDWARE_REPORTING_CAPABILITY,
        }

    monkeypatch.setattr(native, "probe_capabilities", privacy_capabilities)
    panel.reload()
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("Media A")
    panel.locator('button[aria-controls="profileBrowser"]').click()
    field = panel.locator("#fMediaCapture")
    location = panel.locator("#fGeolocation")
    canvas = panel.locator("#fCanvasReadback")
    webgl = panel.locator("#fWebglDebugInfo")
    hardware = panel.locator("#fHardwareReporting")
    panel.locator('button[aria-controls="profileHardware"]').click()
    expect(hardware).to_have_value("standard")
    hardware.select_option("limited")
    expect(panel.locator("#fHardwareSummary")).to_contain_text("硬件读数受限")
    panel.locator('button[aria-controls="profileFingerprint"]').click()
    expect(field).to_have_value("standard")
    field.select_option("blocked")
    expect(location).to_have_value("standard")
    location.select_option("blocked")
    expect(canvas).to_have_value("standard")
    canvas.select_option("blocked")
    webgl.select_option("blocked")
    panel.locator("#confirmProfile").click()

    row = panel.locator("#rows tr").filter(has_text="Media A")
    row.get_by_role("button", name="Media A").click()
    expect(panel.locator("#fingerprintPreview .kv").filter(has_text="网页可读取的硬件信息")).to_contain_text("最多 4 个逻辑处理器、4 GiB")
    expect(panel.locator("#fingerprintPreview .kv").filter(has_text="摄像头和麦克风")).to_contain_text("始终阻止")
    expect(panel.locator("#fingerprintPreview .kv").filter(has_text="Canvas 像素读取")).to_contain_text("限制读取")
    expect(panel.locator("#fingerprintPreview .kv").filter(has_text="WebGL 显卡信息")).to_contain_text("限制读取")
    panel.keyboard.press("Escape")
    row.get_by_label("更多操作").click()
    panel.locator('[data-cmd="edit"]').click()
    panel.locator('button[aria-controls="profileFingerprint"]').click()
    expect(field).to_have_value("blocked")
    expect(location).to_have_value("blocked")
    expect(canvas).to_have_value("blocked")
    canvas.select_option("standard")
    expect(webgl).to_have_value("blocked")
    webgl.select_option("standard")
    field.select_option("standard")
    location.select_option("standard")
    panel.locator('button[aria-controls="profileHardware"]').click()
    expect(hardware).to_have_value("limited")
    hardware.select_option("standard")
    with panel.expect_response(lambda r: r.request.method == "PATCH" and "/profiles/" in r.url) as updated:
        panel.locator("#confirmProfile").click()
    assert updated.value.json()["data"]["hardware_reporting"] == "standard"
    assert updated.value.json()["data"]["geolocation"] == "standard"
    assert updated.value.json()["data"]["canvas_readback"] == "standard"
    assert updated.value.json()["data"]["webgl_debug_info"] == "standard"
    row.get_by_role("button", name="Media A").click()
    expect(panel.locator("#fingerprintPreview .kv").filter(has_text="地理位置")).to_contain_text("由网站请求授权")
    panel.keyboard.press("Escape")

    panel.locator("#createMenuBtn").click()
    panel.locator('[data-create="batch"]').click()
    panel.locator("#bPrefix").fill("Media batch")
    panel.locator("#bCount").fill("2")
    panel.locator("#bPreviewPlatform").select_option("Linux")
    panel.locator("#bPreviewArchitecture").select_option("arm64")
    panel.locator("#bPreviewPlatformVersion").fill("6.1")
    panel.locator("#bUserAgent").fill("Moltskin-Batch-QA/1.0")
    panel.locator("#bBrowserLanguage").select_option("en-GB")
    panel.locator("#bBrowserTimezone").select_option("Europe/London")
    panel.locator("#bBrowserWindowSize").select_option("1440x900")
    panel.locator("#bRendererLimit").select_option("2")
    panel.locator("#bHardwareReporting").select_option("limited")
    panel.locator("#bHeapLimit").select_option("256")
    panel.locator("#bMuteAudio").check()
    panel.locator("#bMediaCapture").select_option("blocked")
    panel.locator("#bGeolocation").select_option("blocked")
    panel.locator("#bCanvasReadback").select_option("blocked")
    panel.locator("#bWebglDebugInfo").select_option("blocked")
    panel.locator("#confirmBatch").click()
    for name in ("Media batch-1", "Media batch-2"):
        panel.get_by_role("button", name=name, exact=True).click()
        expect(panel.locator("#fingerprintPreview")).to_contain_text("Moltskin-Batch-QA/1.0")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("Linux · arm64 · 系统版本 6.1")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("en-GB")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("Europe/London")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("1440 × 900")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("2 个进程")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("256 MiB")
        expect(panel.locator("#fingerprintPreview")).to_contain_text("最多 4 个逻辑处理器、4 GiB")
        expect(panel.locator("#fingerprintPreview .kv").filter(has_text="静音播放")).to_contain_text("开启")
        expect(panel.locator("#fingerprintPreview .kv").filter(has_text="摄像头和麦克风")).to_contain_text("始终阻止")
        expect(panel.locator("#fingerprintPreview .kv").filter(has_text="地理位置")).to_contain_text("始终阻止")
        expect(panel.locator("#fingerprintPreview .kv").filter(has_text="Canvas 像素读取")).to_contain_text("限制读取")
        expect(panel.locator("#fingerprintPreview .kv").filter(has_text="WebGL 显卡信息")).to_contain_text("限制读取")
        panel.keyboard.press("Escape")


def test_chromium_fingerprint_choices_saved_by_window_and_locked_while_running(panel):
    from moltskin.services.core import db

    panel.set_viewport_size({"width": 390, "height": 844})
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("东京窗口")
    panel.locator('button[aria-controls="profileBrowser"]').click()
    settings_tab = panel.locator('button[aria-controls="profileFingerprint"]')
    expect(settings_tab).to_be_visible()
    settings_tab.click()
    language = panel.get_by_label("网站首选语言", exact=True).filter(visible=True)
    timezone = panel.locator("#fBrowserTimezone")
    size = panel.locator("#fBrowserWindowSize")
    expect(language).to_have_value("")
    expect(timezone).to_have_value("")
    expect(size).not_to_have_value("")
    language.select_option("ja-JP")
    timezone.select_option("Asia/Tokyo")
    # Pin a screen whose macOS/Windows available work area always fits 1280x800
    # (prevents CI flakes when random preset rolls a 1280x832 / 1352x878 laptop screen).
    panel.locator("#fChromiumScreen").select_option("1920x1080x24@2")
    size.select_option("1280x800")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        panel.locator("#confirmProfile").click()
    profile_id = created.value.json()["data"]["id"]
    panel.get_by_role("button", name="东京窗口", exact=True).click()
    detail = panel.locator("#fingerprintPreview")
    for text in ("ja-JP", "Asia/Tokyo", "1280 × 800"):
        expect(detail).to_contain_text(text)
    panel.get_by_role("button", name="编辑指纹设置").click()
    expect(panel.locator("#profileFingerprint")).to_have_attribute("open", "")
    expect(language).to_have_value("ja-JP")
    expect(timezone).to_have_value("Asia/Tokyo")
    expect(size).to_have_value("1280x800")
    language.select_option("")
    with panel.expect_response(lambda r: r.request.method == "PATCH" and r.url.endswith(profile_id)) as updated:
        panel.locator("#confirmProfile").click()
    assert updated.value.json()["data"]["browser_language"] == ""

    with db.session() as conn:
        conn.execute("UPDATE profiles SET status='running' WHERE id=?", (profile_id,))
    panel.reload()
    panel.get_by_role("button", name="东京窗口", exact=True).click()
    expect(detail).to_contain_text("自动按 IP 匹配")
    expect(detail).to_contain_text("Asia/Tokyo")
    panel.get_by_role("button", name="查看指纹设置").click()
    expect(language).to_be_disabled()
    expect(timezone).to_be_disabled()
    expect(size).to_be_disabled()
    for control in ("fHardwareReporting", "fCanvasReadback", "fWebglDebugInfo", "fChromiumVersion", "fRendererLimit", "fHeapLimit", "fMuteAudio", "fUserAgent", "fResetUserAgent",
                    "fPreviewPlatform", "fPreviewPlatformVersion", "fPreviewArchitecture", "fResetPlatformPreview"):
        expect(panel.locator("#" + control)).to_be_disabled()
    expect(panel.locator("#fRegionHint")).to_contain_text("关闭此窗口后")


def test_chromium_build_pin_and_resource_controls(panel):
    page = panel
    page.set_viewport_size({"width": 320, "height": 720})
    page.locator("#windowEmptyCreate").click()
    page.locator("#fName").fill("Pinned window")
    page.locator('button[aria-controls="profileBrowser"]').click()
    pin = page.get_by_label("启动内核版本", exact=True).filter(visible=True)
    version = probe(default_binary())[1]
    expect(pin).to_have_value("")
    pin.select_option(version)
    expect(page.locator("#fHostOs")).not_to_have_text("未提供")
    expect(page.locator("#fHostArch")).not_to_be_empty()
    page.locator('button[aria-controls="profileHardware"]').click()
    assert page.locator(".editor-nav").evaluate("nav => nav.scrollWidth <= nav.clientWidth")
    page.locator("#fRendererLimit").select_option("4")
    page.locator("#fHeapLimit").select_option("512")
    expect(page.locator("#fHardwareSummary")).to_contain_text("4 个进程 · 512 MiB")
    link = page.locator("#profileHardware").get_by_role("link", name="查看当前浏览器实测值")
    expect(link).to_have_attribute("href", "/runtime.html")
    page.locator('button[aria-controls="profileStartup"]').click()
    page.locator("#fMuteAudio").check()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        page.locator("#confirmProfile").click()
    profile = created.value.json()["data"]
    assert (profile["chromium_version"], profile["chromium_renderer_limit"],
            profile["chromium_js_heap_mb"], profile["chromium_mute_audio"]) == (version, 4, 512, True)
    page.get_by_role("button", name="Pinned window", exact=True).click()
    preview = page.locator("#fingerprintPreview")
    for rendered in (version, "4 个进程", "512 MiB"):
        expect(preview).to_contain_text(rendered)
    page.get_by_role("button", name="编辑指纹设置").click()
    page.locator('button[aria-controls="profileBrowser"]').click()
    expect(pin).to_have_value(version)
    pin.select_option("")
    page.locator('button[aria-controls="profileHardware"]').click()
    expect(page.locator("#fHeapLimit")).to_have_value("512")
    page.locator("#fHeapLimit").select_option("0")
    with page.expect_response(lambda r: r.request.method == "PATCH") as edited:
        page.locator("#confirmProfile").click()
    saved = edited.value.json()["data"]
    assert (saved["chromium_version"], saved["chromium_js_heap_mb"], saved["chromium_renderer_limit"]) == ("", 0, 4)


def test_only_installed_build_enables_its_own_permissions(panel):
    version = "150.0.2.3"
    older_version = "149.0.1.0"
    panel.route("**/api/v1/engine", lambda route: route.fulfill(json={"data": {
        "browsers": [], "chromium": {
            "version": None, "available": True, "installed_versions": [
                {"version": version, "supports_media_capture_policy": True, "supports_geolocation_policy": False,
                 "supports_canvas_readback_policy": True, "supports_webgl_debug_info_policy": True,
                 "supports_hardware_reporting_policy": True},
                {"version": older_version, "supports_webgl_debug_info_policy": True}],
            "supports_media_capture_policy": False, "supports_geolocation_policy": False,
            "supports_canvas_readback_policy": False, "supports_webgl_debug_info_policy": False,
        },
    }}))
    panel.goto("http://panel.test/?build-catalog#/windows/new/chromium/browser")
    expect(panel.locator("#profileBrowser")).to_have_attribute("open", "")
    expect(panel.locator("#fUserAgent")).to_be_disabled()
    for field in ("PreviewPlatform", "PreviewArchitecture", "PreviewPlatformVersion", "RunPlatformPreview"):
        expect(panel.locator("#f" + field)).to_be_disabled()
    expect(panel.locator("#fPreviewAvailability")).to_contain_text("当前服务版本")
    expect(panel.locator("#fUserAgentHint")).to_contain_text("当前服务版本")
    hint = panel.locator("#fChromiumVersionHint")
    expect(hint).to_contain_text("缺少默认内核")
    panel.locator("#fChromiumVersion").select_option(version)
    expect(hint).to_contain_text("2 个版本")
    panel.locator('button[aria-controls="profileHardware"]').click()
    hardware = panel.locator("#fHardwareReporting")
    hardware.select_option("limited")
    panel.locator('button[aria-controls="profileFingerprint"]').click()
    expect(panel.locator('#fMediaCapture option[value="blocked"]')).to_be_enabled()
    expect(panel.locator('#fGeolocation option[value="blocked"]')).to_be_disabled()
    webgl = panel.locator("#fWebglDebugInfo")
    canvas = panel.locator("#fCanvasReadback")
    canvas.select_option("blocked")
    webgl.select_option("blocked")
    panel.locator('button[aria-controls="profileBrowser"]').click()
    panel.locator("#fChromiumVersion").select_option(older_version)
    expect(canvas.locator('option[value="blocked"]')).to_be_disabled()
    expect(webgl.locator('option[value="blocked"]')).to_be_enabled()
    expect(hardware.locator('option[value="limited"]')).to_be_disabled()
    panel.locator("#fChromiumVersion").select_option("")
    expect(panel.locator('#fMediaCapture option[value="blocked"]')).to_be_disabled()
    expect(canvas.locator('option[value="blocked"]')).to_be_disabled()
    expect(webgl.locator('option[value="blocked"]')).to_be_disabled()
    panel.locator('button[aria-controls="profileBasics"]').click()
    panel.locator("#fName").fill("GPU permissions")
    panel.locator("#confirmProfile").click()
    expect(hardware).to_be_focused()
    expect(hardware).to_have_value("limited")
    expect(panel.locator("#fHardwareReportingHint")).to_contain_text("不支持")
    hardware.select_option("standard")
    panel.locator("#confirmProfile").click()
    expect(canvas).to_be_focused()
    expect(canvas).to_have_value("blocked")
    expect(panel.locator("#fCanvasHint")).to_contain_text("不支持")
    canvas.select_option("standard")
    panel.locator("#confirmProfile").click()
    expect(webgl).to_be_focused()
    expect(webgl).to_have_value("blocked")
    expect(panel.locator("#fWebglHint")).to_contain_text("不支持")
    webgl.select_option("standard")
    panel.locator('button[aria-controls="profileStartup"]').click()
    expect(panel.locator("#fDashboardHint")).to_have_text("此启动方式默认打开空白页。")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as saved:
        panel.locator("#confirmProfile").click()
    assert saved.value.status == 201
    assert saved.value.json()["data"]["canvas_readback"] == "standard"
    assert saved.value.json()["data"]["webgl_debug_info"] == "standard"
    panel.goto("http://panel.test/?build-catalog#/windows/new/chromium/hardware")
    expect(panel.locator("#profileHardware")).to_have_attribute("open", "")


def test_local_platform_preview_measures_draft_and_restores_saved_choices(panel):
    panel.set_viewport_size({"width": 320, "height": 720})
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("Platform QA")
    browser_tab = panel.locator('button[aria-controls="profileBrowser"]')
    browser_tab.click()
    fields = panel.locator("#fPlatformPreview")
    expect(fields).to_contain_text("常规网页沿用“指纹设置”中的运行平台或本机默认值")
    assert fields.evaluate("el => el.scrollWidth <= el.clientWidth")
    platform = fields.get_by_label("测试系统", exact=True)
    arch = fields.get_by_label("测试处理器架构")
    version = fields.get_by_label("预览系统版本（可选）")
    run = fields.get_by_role("button", name="运行本地预览")
    result = fields.get_by_role("status", include_hidden=True)
    pin = probe(default_binary())[1]
    panel.locator("#fChromiumVersion").select_option(pin)
    platform.select_option("Windows")
    arch.select_option("x86_64")
    for invalid in ("15..1", "６", "1.2.3.4", "123456"):
        version.fill(invalid)
        expect(run).to_be_disabled()
        expect(panel.locator("#fPreviewVersionError")).to_be_visible()
    panel.locator('button[aria-controls="profileStartup"]').click()
    panel.locator("#confirmProfile").click()
    expect(version).to_be_focused()
    version.fill("15.4.1")
    settings = {"preview_platform": "Windows", "preview_architecture": "x86_64", "preview_platform_version": "15.4.1"}
    with panel.expect_response("**/chromium/platform-preview") as measured:
        run.click()
    assert measured.value.request.post_data_json == {**settings, "chromium_version": pin}
    assert measured.value.ok
    expect(result).to_contain_text("系统 Windows · 系统版本 15.4.1 · 架构 x86 · 位数 64")
    version.fill("")
    run.click()
    expect(result).to_contain_text("系统 Windows · 系统版本 浏览器未提供 · 架构 x86 · 位数 64")
    version.fill("15.4.1")
    arch.select_option("")
    expect(result).to_be_empty()
    expect(platform).to_have_value("Windows")
    expect(version).to_have_value("15.4.1")
    arch.select_option("x86_64")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        panel.locator("#confirmProfile").click()
    profile = created.value.json()["data"]
    assert {k: profile[k] for k in settings} == settings
    panel.get_by_role("button", name="Platform QA", exact=True).click()
    expect(panel.locator("#fingerprintPreview")).to_contain_text("Windows · x86_64 · 系统版本 15.4.1")
    panel.get_by_role("button", name="编辑指纹设置").click()
    browser_tab.click()
    expect(platform).to_have_value("Windows")
    expect(arch).to_have_value("x86_64")
    expect(version).to_have_value("15.4.1")
    expect(result).to_be_empty()
    fields.get_by_role("button", name="重置预览设置").click()
    for field in (platform, arch, version):
        expect(field).to_have_value("")
    with panel.expect_response(lambda r: r.request.method == "PATCH") as updated:
        panel.locator("#confirmProfile").click()
    assert all(updated.value.json()["data"][key] == "" for key in settings)


def test_local_preview_ignores_superseded_requests_and_shows_inline_failures(panel):
    panel.goto("http://panel.test/#/windows/new/chromium/browser")
    endpoint = "**/chromium/platform-preview"
    pending = []
    panel.route(endpoint, lambda route: pending.append(route))
    run = panel.locator("#fRunPlatformPreview")
    result = panel.locator("#fPlatformPreviewResult")
    with panel.expect_request(endpoint):
        run.click()
    expect(run).to_be_disabled()
    expect(result).to_contain_text("正在读取")
    panel.locator("#fPreviewArchitecture").select_option("arm64")
    pending.pop().fulfill(json={"data": {"platform": "过期", "architecture": "x86", "bitness": "64", "platform_version": ""}})
    expect(result).to_be_empty()
    expect(run).to_be_enabled()
    panel.route(endpoint, lambda route: route.fulfill(status=503, json={"error": {"message": "测试内核不可用"}}))
    run.click()
    expect(result).to_contain_text("本地预览失败：测试内核不可用")
    panel.locator("#fResetPlatformPreview").click()
    expect(result).to_be_empty()


def test_chromium_startup_page_distinguishes_workbench_and_manager(panel):
    panel.goto("http://panel.test/#/windows/new/chromium/browser")
    panel.locator('button[aria-controls="profileStartup"]').click()
    startup = panel.locator("#fStartupPage")
    hint = panel.locator("#fDashboardHint")
    expect(startup).to_have_value("default")
    expect(hint).to_contain_text("首个标签页显示当前环境的工作台")
    panel.locator("#fHeadless").select_option("1")
    expect(hint).to_contain_text("空白页")
    startup.select_option(label="管理首页（全部环境）")
    expect(startup).to_have_value("dashboard")
    expect(hint).to_be_hidden()
    startup.select_option(label="空白页")
    expect(startup).to_have_value("blank")
    panel.keyboard.press("Escape")
    panel.locator("#createMenuBtn").click()
    panel.locator('[data-create="batch"]').click()
    expect(panel.locator("#bDashboardHint")).to_contain_text("当前环境的工作台")
    panel.locator("#bHeadless").select_option("1")
    expect(panel.locator("#bDashboardHint")).to_contain_text("空白页")
    panel.keyboard.press("Escape")
    panel.get_by_role("link", name="设置", exact=True).click()
    expect(panel.locator("#sManagerHint")).to_contain_text("无头 Chromium 打开空白页")


def test_chromium_manual_ua_validation_save_and_reset(panel):
    ua = panel.locator("#fUserAgent")
    reset = panel.locator("#fResetUserAgent")
    error = panel.locator("#fUserAgentError")
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("UA test window")
    browser_tab = panel.locator('button[aria-controls="profileBrowser"]')
    browser_tab.click()
    expect(ua).to_have_value("")
    expect(reset).to_be_disabled()
    for value, feedback in [("test\nheader", "单行"), ("UA 尾", "ASCII"), (" UA/1", "首尾空格"), ("A" * 513, "512")]:
        ua.fill(value)
        expect(error).to_contain_text(feedback)
    panel.locator('button[aria-controls="profileStartup"]').click()
    panel.locator("#confirmProfile").click()
    expect(ua).to_be_focused()
    custom = "Moltskin-Test/1.0 (<lab> & local)"
    ua.fill(custom)
    expect(error).to_be_hidden()
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        panel.locator("#confirmProfile").click()
    assert created.value.json()["data"]["chromium_user_agent"] == custom
    panel.get_by_role("button", name="UA test window").click()
    preview = panel.locator("#fingerprintPreview")
    expect(preview).to_contain_text(custom)
    expect(preview.locator("lab")).to_have_count(0)
    panel.get_by_role("button", name="编辑指纹设置").click()
    browser_tab.click()
    expect(ua).to_have_value(custom)
    reset.click()
    expect(ua).to_be_focused()
    expect(ua).to_have_value("")
    expect(reset).to_be_disabled()
    with panel.expect_response(lambda r: r.request.method == "PATCH") as updated:
        panel.locator("#confirmProfile").click()
    assert updated.value.json()["data"]["chromium_user_agent"] == ""
    panel.get_by_role("button", name="UA test window").click()
    expect(preview.locator(".kv").filter(has_text="User-Agent")).to_contain_text("跟随内核默认")


def test_one_click_random_chromium_fingerprint_button_populates_modal_and_saves(panel):
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("一键随机画像窗口")
    btn = panel.locator("#previewPreset")
    expect(btn).to_be_visible()
    expect(btn).to_contain_text("换一套指纹配置")
    btn.click()
    expect(btn).to_contain_text("换一套指纹配置")
    expect(panel.locator("#fPresetInfo")).to_be_visible()
    expect(panel.locator("#fPresetInfo")).to_contain_text("显卡渲染")
    expect(panel.locator("#fPresetInfo")).to_contain_text("运行平台")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        panel.locator("#confirmProfile").click()
    profile = created.value.json()["data"]
    assert profile["engine"] == "chromium"
    # Same-OS one-click preset intentionally keeps chromium_user_agent empty so Chromium emits live native UA (#154)
    assert profile["chromium_user_agent"] == ""
    assert profile["webrtc_policy"] == "standard"
    assert profile["chromium_platform"]
    assert profile["chromium_screen"]
    assert profile["chromium_webgl"]
    assert profile["fingerprint_preview"]["user_agent"] is None


def test_hubstudio_file_import_targets_selected_chromium_window(panel):
    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("运营环境甲")
    panel.locator("#confirmProfile").click()
    panel.get_by_role("button", name="运营环境甲", exact=True).click()
    panel.locator("#cookieImportBtn").click()
    expect(panel.locator("#cookieTarget")).to_contain_text("运营环境甲")
    panel.locator("#cookieFile").set_input_files({
        "name": "environment-A.txt", "mimeType": "text/plain",
        "buffer": b'[{"Name":"sid","Value":"fixture-a","Domain":".example.test","Path":"/"}]',
    })
    panel.locator("#cookieMode").select_option("replace")
    panel.locator("#cookieImportOk").click()
    expect(panel.locator("#cookieMask")).not_to_be_visible()
    expect(panel.locator("#cookieSummary")).to_contain_text("共 1 条")

    panel.locator("#cookieImportBtn").click()
    panel.locator("#cookieMode").select_option("replace")
    panel.locator("#cookieText").fill("[{")
    with panel.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/cookies")) as response:
        panel.locator("#cookieImportOk").click()
    assert response.value.status == 422
    expect(panel.locator("#cookieMask")).to_be_visible()
    panel.keyboard.press("Escape")
    panel.locator("#cookieRefresh").click()
    expect(panel.locator("#cookieSummary")).to_contain_text("共 1 条")
    with panel.expect_response(lambda r: "/cookies/export?" in r.url) as export:
        with panel.expect_download() as download:
            panel.locator("#cookieExportJson").click()
    assert export.value.status == 200
    assert "filename*=UTF-8''" in export.value.headers["content-disposition"]
    assert download.value.suggested_filename == "cookies-运营环境甲.json"


def test_netscape_export_explains_scope_error_without_downloading(panel):
    import sqlite3
    from contextlib import closing
    from moltskin.services.core import config, cookies

    panel.locator("#windowEmptyCreate").click()
    panel.locator("#fName").fill("Scoped cookie export")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/profiles")) as created:
        panel.locator("#confirmProfile").click()
    profile_id = created.value.json()["data"]["id"]
    database = cookies.chromium_cookies_path(config.profile_directory(profile_id))
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.executescript(cookies.CHROMIUM_SCHEMA)
        conn.execute(
            "INSERT INTO cookies ("
            "creation_utc, host_key, top_frame_site_key, name, value, encrypted_value, "
            "path, expires_utc, is_secure, is_httponly, last_access_utc, has_expires, "
            "is_persistent, priority, samesite, source_scheme, source_port, "
            "last_update_utc, source_type, has_cross_site_ancestor"
            ") VALUES (1, 'example.test', 'https://example.test', 'scoped', 'fixture', X'', '/', 0, 1, 0, 1, 0, 0, 1, 0, 2, 443, 1, 1, 0)"
        )
    panel.get_by_role("button", name="Scoped cookie export", exact=True).click()
    downloads = []
    panel.on("download", lambda download: downloads.append(download))
    with panel.expect_response(lambda r: r.url.endswith("/cookies/export?format=netscape")) as response:
        panel.locator("#cookieExportNetscape").click()
    assert response.value.status == 422
    expect(panel.locator("#toast")).to_contain_text(response.value.json()["error"]["message"])
    assert not downloads


def test_proxy_import_txt_and_csv_previews_and_imports_valid_rows(panel, monkeypatch):
    from moltskin.services.core import db, proxy_checker

    monkeypatch.setattr(proxy_checker, "check_and_save", lambda _: pytest.fail("Importing must not contact proxies"))
    panel.locator('a[href="#/proxies"]').click()
    start = panel.locator("#bulkProxyBtn")
    file = panel.locator("#bulkProxyFile")
    preview = panel.locator("#bulkProxyPreview")
    confirm = panel.locator("#confirmBulkProxy")
    rows = panel.locator("#proxyRows tr")
    dialog = panel.locator("#bulkProxyMask")

    start.click()
    expect(file).to_be_attached()
    with panel.expect_file_chooser() as picker:
        dialog.get_by_role("button", name="选择文件").click()
    picker.value.set_files({
        "name": "endpoints.txt", "mimeType": "text/plain",
        "buffer": b"socks5://fixture-user:fixture-secret@127.0.0.1:18080\r\n"
                  b"socks5://127.0.0.1:18080\r\ninvalid-endpoint",
    })
    for summary in ("可导入 1 条", "重复 1 条", "无效 1 条"):
        expect(preview).to_contain_text(summary)
    expect(dialog).to_contain_text(re.compile(r"第\s*3\s*行"))
    expect(preview).not_to_contain_text("fixture-user")
    expect(preview).not_to_contain_text("fixture-secret")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/proxies/bulk")) as imported:
        confirm.click()
    assert imported.value.json()["data"]["created"] == 1
    expect(dialog).to_be_visible()
    expect(panel.locator("#bulkProxyResult")).to_contain_text("已导入 1 条代理，跳过 2 条")
    expect(confirm).to_be_disabled()
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("socks5://127.0.0.1:18080")

    panel.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    start.click()
    file.set_input_files({
        "name": "endpoints.csv", "mimeType": "text/csv",
        "buffer": b"protocol,host,port,username,password\r\n"
                  b"socks5,127.0.0.1,18080,,\r\n"
                  b'https,127.0.0.1,18443,another-user,"pass,with,comma"\r\n',
    })
    for summary in ("可导入 1 条", "重复 1 条", "无效 0 条"):
        expect(preview).to_contain_text(summary)
    expect(preview).not_to_contain_text("another-user")
    expect(preview).not_to_contain_text("pass,with,comma")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/proxies/bulk")) as imported:
        confirm.click()
    assert imported.value.json()["data"]["created"] == 1
    expect(dialog).not_to_be_visible()
    expect(rows).to_have_count(2)
    from moltskin.services.core.secret_store import decrypt, is_encrypted

    with db.session() as conn:
        saved = conn.execute("SELECT protocol, host, port, username, password FROM proxies ORDER BY port").fetchall()
    assert [tuple(row)[:4] for row in saved] == [
        ("socks5", "127.0.0.1", 18080, "fixture-user"),
        ("https", "127.0.0.1", 18443, "another-user"),
    ]
    assert [decrypt(row["password"]) for row in saved] == ["fixture-secret", "pass,with,comma"]
    assert all(is_encrypted(row["password"]) for row in saved)


def test_proxy_import_cancel_resets_file_text_and_preview(panel):
    panel.locator('a[href="#/proxies"]').click()
    start = panel.locator("#bulkProxyBtn")
    file = panel.locator("#bulkProxyFile")
    text = panel.locator("#bulkProxyText")
    preview = panel.locator("#bulkProxyPreview")
    confirm = panel.locator("#confirmBulkProxy")
    start.click()
    expect(file).to_be_attached()
    file.set_input_files({"name": "cancelled.txt", "mimeType": "text/plain", "buffer": b"127.0.0.1:18111"})
    expect(preview).to_contain_text("可导入 1 条")
    expect(confirm).to_be_enabled()
    panel.locator("#bulkProxyMask").get_by_role("button", name="取消").click()
    start.click()
    expect(file).to_have_value("")
    expect(text).to_have_value("")
    expect(preview).not_to_contain_text("18111")
    expect(confirm).to_be_disabled()
    text.fill("only-a-host")
    expect(panel.locator("#bulkProxyMask")).to_contain_text(re.compile(r"第\s*1\s*行"))
    expect(confirm).to_be_disabled()
    expect(panel.locator("#proxyRows tr")).to_have_count(0)


def test_proxy_import_corrects_only_the_selected_line_after_partial_import(panel):
    from moltskin.services.core import db

    panel.locator('a[href="#/proxies"]').click()
    panel.locator("#bulkProxyBtn").click()
    dialog = panel.locator("#bulkProxyMask")
    text = panel.locator("#bulkProxyText")
    confirm = panel.locator("#confirmBulkProxy")
    initial = "# 🦎 本地测试\n\n127.0.0.1:18111\nmissing-port\n# end"
    text.fill(initial)
    confirm.click()
    expect(panel.locator("#bulkProxyResult")).to_contain_text("已导入 1 条代理，跳过 1 条")
    expect(confirm).to_be_disabled()

    edit = dialog.get_by_role("button", name="修改第 4 行", exact=True)
    expect(edit).to_be_visible()
    edit.click()
    expect(text).to_be_focused()
    assert text.evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)") == "missing-port"
    panel.keyboard.insert_text("127.0.0.1:18112")
    expect(text).to_have_value(initial.replace("missing-port", "127.0.0.1:18112"))
    expect(panel.locator("#bulkProxyCounts")).to_contain_text("可导入 1 条")
    with panel.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/proxies/bulk")) as corrected:
        confirm.click()
    assert [item["port"] for item in corrected.value.request.post_data_json["proxies"]] == [18112]
    assert corrected.value.json()["data"]["created"] == 1
    expect(dialog).not_to_be_visible()
    with db.session() as conn:
        saved = conn.execute("SELECT host, port FROM proxies ORDER BY port").fetchall()
    assert [tuple(row) for row in saved] == [("127.0.0.1", 18111), ("127.0.0.1", 18112)]


def test_proxy_import_limits_and_unreadable_files_preserve_draft(panel):
    from moltskin.services.core import db

    panel.locator('a[href="#/proxies"]').click()
    panel.locator("#bulkProxyBtn").click()
    text = panel.locator("#bulkProxyText")
    file = panel.locator("#bulkProxyFile")
    confirm = panel.locator("#confirmBulkProxy")
    feedback = panel.locator("#bulkProxyResult")
    draft = "\n".join(f"127.0.0.1:{port}" for port in range(18000, 18500))
    text.fill(draft)
    expect(confirm).to_be_enabled()
    too_many = draft + "\n127.0.0.1:18500"
    text.fill(too_many)
    expect(panel.locator("#bulkProxyCounts")).to_contain_text("每次最多 500 条")
    expect(confirm).to_be_disabled()

    for name, data, reason in [
        ("too-large.txt", b"x" * (2 * 1024 * 1024 + 1), "超过 2 MiB"),
        ("not-utf8.csv", b"\xff\x80", "UTF-8"),
    ]:
        file.set_input_files({"name": name, "mimeType": "text/plain", "buffer": data})
        expect(feedback).to_contain_text(reason)
        expect(text).to_have_value(too_many)
        expect(confirm).to_be_disabled()
    with db.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM proxies").fetchone()[0] == 0


@pytest.fixture
def proxy_inventory(panel):
    from moltskin.services.core import db

    with db.session() as conn:
        conn.executemany(
            "INSERT INTO proxies(id,name,host,status,exit_ip,protocol,port,created_at,updated_at) "
            "VALUES (?,?,?,?,?,'http',8080,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            [
                ("px_alpha", "Office A", "alpha.example.test", "ok", "192.0.2.10"),
                ("px_beta", "Office B", "beta.example.test", "slow", "192.0.2.11"),
                ("px_gamma", "Lab", "gamma.example.test", "failed", None),
                ("px_delta", "Spare", "delta.example.test", "unchecked", None),
            ],
        )
    panel.locator('a[href="#/proxies"]').click()
    panel.locator("#refreshProxies").click()
    expect(panel.locator("#proxyRows tr")).to_have_count(4)
    return panel


def test_workspace_header_images_decode_locally(panel):
    logo = panel.locator(".side .brand img")
    assert logo.evaluate("""async image => {
      await image.decode();
      return new URL(image.currentSrc).origin === location.origin && image.naturalWidth > 0;
    }""")

    panel.locator('a[href="#/proxies"]').click()
    hero = panel.locator("#page-proxies .proxy-hero-image")
    assert hero.evaluate("""async image => {
      await image.decode();
      return new URL(image.currentSrc).origin === location.origin && image.naturalWidth > 0;
    }""")


def test_proxy_inventory_combines_search_and_status_and_refreshes(proxy_inventory):
    from moltskin.services.core import db

    page = proxy_inventory
    search = page.locator("#proxySearch")
    status = page.locator("#proxyStatusFilter")
    rows = page.locator("#proxyRows tr")
    search.fill("office")
    expect(rows).to_have_count(2)
    status.select_option("slow")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("Office B")
    expect(page.locator("#proxyTotal")).to_have_text("4")
    expect(page.locator("#proxyAvailable")).to_have_text("2")
    expect(page.locator("#proxyFailed")).to_have_text("1")
    expect(page.locator("#proxyUnchecked")).to_have_text("1")

    search.fill("alpha.example")
    expect(rows).to_have_count(0)
    expect(page.locator("#proxyNoMatches")).to_be_visible()
    expect(page.locator("#proxyEmpty")).to_be_hidden()
    page.locator("#clearProxyFilters").click()
    expect(search).to_have_value("")
    expect(status).to_have_value("all")
    expect(rows).to_have_count(4)

    for query in ("ALPHA.EXAMPLE", "192.0.2.10"):
        search.fill(query)
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Office A")
    status.select_option("ok")
    with db.session() as conn:
        conn.execute("UPDATE proxies SET status='failed' WHERE id='px_alpha'")
    page.locator("#refreshProxies").click()
    expect(page.locator("#proxyNoMatches")).to_be_visible()
    expect(search).to_have_value("192.0.2.10")
    expect(status).to_have_value("ok")
    expect(page.locator("#proxyFailed")).to_have_text("2")


def test_proxy_inventory_mobile_address_and_actions_fit(proxy_inventory):
    page = proxy_inventory
    page.set_viewport_size({"width": 390, "height": 844})
    row = page.locator("#proxyRows tr").filter(has_text="Office A")
    endpoint = row.get_by_text("http://alpha.example.test:8080", exact=True)
    check = row.get_by_role("button", name=re.compile("检测"))
    delete = row.get_by_role("button", name=re.compile("删除"))
    row.scroll_into_view_if_needed()
    for element in (endpoint, check, delete):
        expect(element).to_be_visible()
        box = element.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    delete.click()
    expect(page.locator("#confirmMask")).to_contain_text("Office A")
    page.keyboard.press("Escape")
    expect(row).to_be_visible()


def test_dashboard_coalesces_idle_reads_and_rejects_stale_refreshes(panel):
    wait_for_startup(panel)
    result = panel.evaluate("""async () => {
        const profile = await api('/profiles', {method:'POST',body:JSON.stringify({name:'Old name'})});
        await refresh();
        const read = window.api;
        const calls = [];
        const first = document.querySelector('#rows tr');
        window.api = (...args) => { calls.push(args[0]); return read(...args); };
        await Promise.all([pollDashboard(), pollDashboard(), pollDashboard()]);
        const idle = {calls: calls.splice(0), preserved: first.isConnected};
        await read('/profiles/' + profile.id, {method:'PATCH', body:JSON.stringify({name:'After edit'})});
        await pollDashboard();
        const updated = state.profiles.find(p=>p.id===profile.id).name;
        let release;
        const barrier = new Promise(resolve => {release=resolve;});
        let order = 0;
        state.schedules = [{id:'previous',enabled:false}];
        window.api = async (path, ...args) => {
            if (path === '/schedules') throw new Error('Optional resource offline');
            if (!path.startsWith('/profiles?')) return read(path, ...args);
            const i = ++order;
            const data = await read(path);
            if (i === 1) await barrier;
            data.items.find(p=>p.id===profile.id).name = i === 1 ? 'stale' : 'latest';
            return data;
        };
        const older = refresh({silent:true});
        await refresh({silent:true});
        release(); await older;
        window.api = read;
        return {idle, updated, finalName:state.profiles.find(p=>p.id===profile.id).name,
                schedules:state.schedules[0].id};
    }""")
    profile_calls = [c for c in result["idle"]["calls"] if c.startswith("/profiles")]
    assert len(profile_calls) == 1 and "status_only=true" in profile_calls[0], result["idle"]["calls"]
    assert result["idle"]["preserved"] and result["updated"] == "After edit"
    assert result["finalName"] == "latest" and result["schedules"] == "previous"
    expect(panel.locator("#errorBanner")).to_be_hidden()


def test_snapshot_unicode_boundaries_in_form_fields(panel):
    from moltskin.services.core.cdp_common import _SNAPSHOT_JS
    from starlette.responses import JSONResponse

    page = panel.context.browser.new_page()
    try:
        page.set_content("<button></button><input><textarea></textarea><select><option>test</option></select>"
                         "<div role='textbox' contenteditable='true'></div><iframe></iframe>")
        page.evaluate("""() => {
            document.title = 'Sample' + String.fromCharCode(0xd83d);
            const text = n => '文'.repeat(n) + '😊 end';
            document.querySelector('button').textContent = text(119);
            document.querySelector('input').value = text(239);
            document.querySelector('textarea').value = text(1199);
            document.querySelector('option').value = text(119);
            document.querySelector('div').textContent = text(1199);
            document.querySelector('iframe').contentDocument.body.innerText = text(599);
        }""")
        script = (_SNAPSHOT_JS.replace("__MAX_ELEMENTS__", "30").replace("__INCLUDE_TEXT__", "true")
                  .replace("__VIEWPORT_ONLY__", "false")
                  .replace("__TEXT_OFFSET__", "0").replace("__REQUESTED_FIELDS__", "[]"))
        snap = json.loads(page.evaluate("() => JSON.stringify(" + script + ")"))
        JSONResponse({"data": snap})
        assert snap["title"] == "Sample\ufffd"
        fields = {el["tag"]: el for el in snap["elements"]}
        assert fields["button"]["label"] == "文" * 119
        assert fields["input"]["value"] == "文" * 239 + "…"
        assert fields["textarea"]["value"] == "文" * 1199 + "…"
        assert fields["select"]["value"] == "文" * 119
        assert fields["div"]["value"] == "文" * 1199 + "…"
        assert "😊" in snap["text"]
    finally:
        page.close()


def test_i18n_dynamic_changes_stay_local_and_restore(panel):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("MoltskinI18n.loadLang('en')")
    panel.evaluate("MoltskinI18n.setLang('en')")
    panel.evaluate("""() => {
      const walk = document.createTreeWalker.bind(document);
      window.fullScans = 0;
      document.createTreeWalker = (root, ...args) => {
        if (root === document.body) fullScans++;
        return walk(root, ...args);
      };
      const el = document.createElement('section');
      el.id = "dynamic-i18n";
      document.body.append(el);
      el.innerHTML = '<button title="添加">保存</button><span translate="no"></span><textarea></textarea><small>页</small>';
    }""")
    root = panel.locator("#dynamic-i18n")
    button = root.locator("button")
    expect(button).to_have_text("Save")
    expect(button).to_have_attribute("title", "Add")
    expect(root.locator("small")).to_have_text("")
    root.evaluate("""el => {
      el.querySelector("button").firstChild.data = "添加";
      el.querySelector("button").setAttribute("aria-label", "保存");
      el.querySelector("span").innerHTML = "<b>保存</b>";
      el.querySelector("textarea").textContent = "添加";
    }""")
    expect(button).to_have_text("Add")
    expect(button).to_have_attribute("aria-label", "Save")
    expect(root.locator("span")).to_have_text("保存")
    expect(root.locator("textarea")).to_have_value("添加")
    assert panel.evaluate("fullScans") == 0
    panel.evaluate("MoltskinI18n.setLang('ar')")
    expect(panel.locator("html")).to_have_attribute("dir", "rtl")
    panel.evaluate("MoltskinI18n.setLang('zh-CN')")
    expect(button).to_have_text("添加")
    expect(button).to_have_attribute("aria-label", "保存")
    expect(root.locator("small")).to_have_text("页")


def test_live_monitor_effect_is_separate_from_preview_and_input(panel):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("""() => {
      liveViewState.profileId = "panel-test";
      window.sentEvents = [];
      liveViewState.ws = {readyState: 1, send: msg => sentEvents.push(msg)};
      document.getElementById("liveViewMask").showModal();
      const canvas = document.getElementById("liveViewCanvas");
      const context = canvas.getContext("2d");
      context.fillStyle = "#5874b2";
      context.fillRect(0, 0, canvas.width, canvas.height);
      window.originalPreview = canvas.toDataURL();
      window._syncLiveStageAiAura("panel-test", 5200);
    }""")
    panel.wait_for_function("""() => {
      const layer = document.querySelector("#liveStage > .ai-fluid-aura-canvas");
      return layer && layer.width && layer.height && layer.getContext("2d")
        .getImageData(0, 0, layer.width, layer.height).data.some(v => v !== 0);
    }""", timeout=5000)
    expect(panel.locator("#liveStage > .ai-fluid-aura-canvas")).to_have_css("pointer-events", "none")
    assert panel.evaluate("document.getElementById('liveViewCanvas').toDataURL() === originalPreview")
    assert panel.evaluate("sentEvents") == []


def test_open_core_hides_extension_modules_in_table_import_and_preserves_them_on_edit(panel):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    created_id = panel.evaluate("""async () => {
      const res = await api("/profiles", {
        method: "POST",
        body: JSON.stringify({ name: "SharedDB-Window", modules: ["social", "sales"], headless: true }),
      });
      await refresh({ silent: true });
      return res.id;
    }""")

    # Table Import dropdown must not show unloaded extension modules like 'sales'
    panel.evaluate("() => window.openTableImportModal()")
    ti_values = panel.eval_on_selector_all("#tiDefaultModule option", "els => els.map(e => e.value)")
    assert "sales" not in ti_values
    assert "" in ti_values
    assert set(ti_values) <= {"", "social", "ai_web", "ecommerce", "scraper", "ai_accounts"}
    panel.keyboard.press("Escape")

    # Editing a shared-DB profile in Open-Core must preserve its hidden extension module tags
    panel.evaluate("(id) => openProfileModal(id)", created_id)
    expect(panel.locator("#profileMask")).to_be_visible()
    panel.fill("#fRemark", "edited in open-core")
    panel.click("#confirmProfile")
    expect(panel.locator("#profileMask")).not_to_be_visible()

    updated = panel.evaluate("(id) => api('/profiles/' + id)", created_id)
    assert updated["remark"] == "edited in open-core"
    assert set(updated["modules"]) == {"social", "sales"}


def test_dark_mode_proxy_box_and_ui_mode_sync(panel, data_dir):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("() => window.MoltskinAppearance.setMode('dark')")
    panel.wait_for_function("() => document.documentElement.getAttribute('data-mode') === 'dark'")
    panel.evaluate("() => openProfileModal(null, { section: 'profileNetwork' })")
    expect(panel.locator("#profileMask")).to_be_visible()

    bg = panel.eval_on_selector("#fCustomProxyBox", "el => getComputedStyle(el).backgroundColor")
    # Must be dark panel-2 (#1b2431 -> rgb(27, 36, 49)), never white (#fafbfc -> rgb(250, 251, 252))
    assert bg == "rgb(27, 36, 49)", f"Unexpected dark mode proxy box bg: {bg}"
    meta_tc = panel.eval_on_selector('meta[name="theme-color"]', "el => el.getAttribute('content')")
    assert meta_tc == "#0f141c"
    # Verify panel_ui_mode file synced for macOS native titlebar shim
    panel.wait_for_timeout(300)
    assert (data_dir / "panel_ui_mode").read_text(encoding="utf-8").strip() == "dark"


def test_dark_mode_bulk_proxy_preview_matches_dark_panel(panel, data_dir):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("() => window.MoltskinAppearance.setMode('dark')")
    panel.wait_for_function("() => document.documentElement.getAttribute('data-mode') === 'dark'")
    panel.locator('a[href="#/proxies"]').click()
    panel.locator("#bulkProxyBtn").click()
    expect(panel.locator("#bulkProxyMask")).to_be_visible()

    # Empty preview state must not render a white card in dark mode
    empty_bg = panel.eval_on_selector(".proxy-import .preview-empty", "el => getComputedStyle(el).backgroundColor")
    assert empty_bg == "rgb(22, 29, 39)", f"Unexpected dark mode empty preview bg: {empty_bg}"

    panel.locator("#bulkProxyText").fill("127.0.0.1:19201\nbad-line\n127.0.0.1:19202")
    expect(panel.locator("#bulkProxyPreview")).to_be_visible()
    panel.locator("#bulkProxyText").fill("socks5://127.0.0.1:19201\nsocks5://127.0.0.1:19201\nbad-line")
    expect(panel.locator("#bulkProxyCounts")).to_contain_text("重复 1 条")

    bg = panel.eval_on_selector(".proxy-import .preview-list", "el => getComputedStyle(el).backgroundColor")
    assert bg == "rgb(22, 29, 39)", f"Unexpected dark mode preview list bg: {bg}"

    for cls, fg in (("valid", "rgb(134, 239, 172)"), ("duplicate", "rgb(252, 211, 77)"), ("invalid", "rgb(252, 165, 165)")):
        color, pill_bg = panel.eval_on_selector(
            f".proxy-import .row-status.{cls}",
            "el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]",
        )
        assert color == fg, f"Unexpected dark mode {cls} status color: {color}"
        assert pill_bg.startswith("rgba("), f"{cls} status pill should use a dark translucent tint, got {pill_bg}"


def test_calendar_review_requires_explicit_versioned_decision_without_dispatch(builtin_plugins, panel):
    from moltskin.services.core import db, social_ops

    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    tasks = [social_ops.create_calendar_task({"title": title, "status": "draft"})
             for title in ("Already posted", "Unsent", "In flight")]
    with db.session() as conn:
        conn.execute("UPDATE ops_calendar_tasks SET status='pending_approval', review_required=1")
        conn.execute("UPDATE ops_calendar_tasks SET status='running', review_required=0,run_owner=? WHERE id=?",
                     (os.getpid(), tasks[2]["id"]))
    sent = []
    panel.on("request", lambda req: sent.append(req.url) if "/run" in req.url else None)
    panel.evaluate("go('social-calendar')")
    first, second, active = (t["id"] for t in tasks)
    expect(panel.locator(f'#calMonthGrid [data-cal-edit="{first}"]')).to_have_attribute("draggable", "false")
    panel.locator(f'#calMonthGrid [data-cal-edit="{first}"]').click()
    expect(panel.locator("#calIssuesWrap")).to_be_visible()
    expect(panel.locator(f'[data-cal-run="{first}"]')).to_have_count(0)
    expect(panel.locator(f'[data-cal-del="{active}"]')).to_have_count(0)
    review = panel.locator(f'#calAttentionList [data-cal-review="{first}"][data-published="yes"]')
    review.click()
    panel.keyboard.press("Escape")
    expect(review).to_be_visible()
    review.click()
    panel.click("#confirmOk")
    expect(review).to_have_count(0)
    panel.click('[data-cal-view="list"]')
    panel.click(f'#calListWrap [data-cal-review="{second}"][data-published="no"]')
    panel.click("#confirmOk")
    expect(panel.locator(f'#calListWrap [data-cal-run="{second}"]')).to_be_visible()
    assert {t["id"]: t["status"] for t in social_ops.list_calendar_tasks()} == {
        first: "completed", second: "draft", active: "running",
    }
    assert sent == []


def test_vault_csv_uses_browser_multipart_and_blocks_single_window_external_ids(panel):
    from moltskin.services.core import db, vault

    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    ids = panel.evaluate("""async () => {
      const records = [];
      for (const name of ['Vault A', 'Vault B']) {
        const saved = await api('/profiles', {method:'POST', body: JSON.stringify({name})});
        records.push(saved.id);
      }
      await refresh();
      return records;
    }""")
    with db.session() as conn:
        conn.executemany("UPDATE profiles SET external_id=? WHERE id=?", zip(("A", "B"), ids))
    panel.evaluate("go('vault')")
    picker = panel.locator("#vaultProfileFilter")
    # 全部窗口 + Vault A + Vault B（内置个人浏览器不在前端列表中显示）
    expect(picker.locator("option")).to_have_count(3)

    def upload(contents):
        with panel.expect_file_chooser() as chooser:
            panel.click("#vaultImportCsvBtn")
        with panel.expect_response("**/vault/import-csv") as received:
            chooser.value.set_files({"name": "mapping.csv", "mimeType": "text/csv", "buffer": contents})
        response = received.value
        assert response.request.headers["content-type"].startswith("multipart/form-data; boundary=")
        return response

    sheet = b"external_id,url,username\nA,https://a.example,first\nB,https://b.example,second\n"
    picker.select_option(ids[0])
    assert upload(sheet).status == 422
    assert not vault.list_items()
    assert upload(b"url,username\nhttps://local.example,local\n").status == 200
    assert [item["username"] for item in vault.list_items(profile_id=ids[0])] == ["local"]
    picker.select_option("")
    assert upload(sheet).json()["data"]["matched_profile_count"] == 2
    expect(panel.locator("#confirmMask")).to_be_visible()
    assert not vault.list_items(profile_id=ids[1])
    with panel.expect_response("**/vault/import-csv") as submitted:
        panel.click("#confirmOk")
    assert submitted.value.status == 200
    assert {i["username"] for i in vault.list_items(profile_id=ids[0])} == {"local", "first"}
    assert [i["username"] for i in vault.list_items(profile_id=ids[1])] == ["second"]


def test_table_cookie_retry_keeps_existing_profile_and_reuses_unnumbered_target(panel, monkeypatch):
    import csv
    import io
    from unittest.mock import Mock
    from moltskin.services.core import config, cookies, db

    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    existing = panel.evaluate("""() => api('/profiles', {method:'POST',body:JSON.stringify({name:'A'})})""")
    with db.session() as conn:
        conn.execute("UPDATE profiles SET external_id='A' WHERE id=?", (existing["id"],))
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(["external_id", "name", "cookie"])
    for name in ("A", "B", "C"):
        writer.writerow([name if name != "C" else "", name, json.dumps([
            {"name": name, "domain": ".test.invalid", "path": "/", "value": "local-only"},
        ])])
    panel.evaluate("openTableImportModal()")
    panel.fill("#tiPasteArea", text.getvalue())
    panel.click("#tiNextPreviewBtn")
    expect(panel.locator("#tiPreviewRows tr")).to_have_count(3)
    with monkeypatch.context() as mp:
        mp.setattr(cookies, "write_cookies", Mock(side_effect=OSError("interrupted")))
        panel.click("#tiCommitBtn")
        expect(panel.locator("#tiRetryCookiesBtn")).to_have_text(re.compile(r".*\(2\)"))
    with db.session() as conn:
        before = {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM profiles")}
    assert set(before) == {"A", "B", "C"}
    with panel.expect_response("**/import/table/commit") as receipt:
        panel.click("#tiRetryCookiesBtn")
    result = receipt.value.json()["data"]
    assert result["created"] == 0 and result["cookies_backfilled"] == 2
    expect(panel.locator("#tiRetryCookiesBtn")).not_to_be_visible()
    expect(panel.locator("#tiResultGrid .ti-stat-card").first.locator(".ti-stat-val")).to_have_text("2")
    with db.session() as conn:
        assert {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM profiles")} == before
    assert not cookies.has_stored_cookies(config.profile_directory(before["A"]))
    for name in ("B", "C"):
        assert cookies.read_pending_session_cookies(config.profile_directory(before[name]), strict=True)[0]["name"] == name


def test_trash_retries_only_the_durable_directory_cleanup(panel):
    from moltskin.services.core import config, db, recycle

    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    created = panel.evaluate("""() => api('/profiles', {method:'POST', body:JSON.stringify({name:'Cleanup demo'})})""")
    pid = created["id"]
    path = config.profile_directory(pid)
    (path / "marker").write_text("original")
    with db.session() as conn:
        ticket = recycle.remove_profile_record(conn, pid, True)
    panel.evaluate("go('trash')")
    button = panel.locator(f'[data-trash-cleanup="{ticket}"]')
    expect(button).to_be_visible()
    expect(panel.locator("#trashPageEmptyBtn")).to_be_disabled()
    button.click()
    panel.keyboard.press("Escape")
    assert (path / "marker").is_file()
    button.click()
    panel.click("#confirmOk")
    expect(button).to_have_count(0)
    assert not path.exists() and not recycle.list_cleanups()


def test_damaged_cookie_queue_and_stale_clear_confirmation(panel):
    from moltskin.services.core import config, cookies

    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    first, second = panel.evaluate("""async () => {
      const ids = [];
      for (const name of ["Queue A", "Queue B"]) {
        const p = await api("/profiles", {method:"POST",body:JSON.stringify({name})});
        ids.push(p.id);
      }
      await refresh();
      return ids;
    }""")
    pending = config.profile_directory(first) / cookies.PENDING_SESSION_FILENAME
    quarantine = config.profile_directory(first) / cookies.QUARANTINED_COOKIES_FILENAME
    pending.write_bytes(b"damaged-pending")
    quarantine.write_bytes(b"damaged-quarantine")
    deletes = []
    panel.on("request", lambda r: deletes.append(r.url) if r.method == "DELETE" else None)
    panel.evaluate("id => openDetail(id)", first)
    expect(panel.locator("#cookieSummary")).to_contain_text("不可读")
    expect(panel.locator("#cookiePendingBox")).to_contain_text("隔离文件")
    expect(panel.locator('[data-pc-act="quarantine"]')).to_have_count(0)
    panel.click('[data-pc-act="clear-q"]')
    panel.keyboard.press("Escape")
    panel.click("#cookieClearBtn")
    expect(panel.locator("#confirmText")).to_contain_text("Queue A")
    panel.evaluate("id => { detailId = id; detailView++; }", second)
    panel.click("#confirmOk")
    expect(panel.locator("#confirmMask")).not_to_be_visible()
    assert deletes == []
    assert pending.read_bytes() == b"damaged-pending" and quarantine.read_bytes() == b"damaged-quarantine"


def test_profile_table_sequence_and_column_resize(panel):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("""async () => {
      for (const name of ["Seq-One", "Seq-Two", "Seq-Three", "Seq-Four"]) {
        await api("/profiles", { method: "POST", body: JSON.stringify({ name }) });
      }
      await refresh();
    }""")
    expect(panel.locator("#rows tr")).to_have_count(4)

    # Newest first by default, without renumbering existing profiles.
    expect(panel.locator("#rows tr .cell-name .txt")).to_have_text(["Seq-Four", "Seq-Three", "Seq-Two", "Seq-One"])
    expect(panel.locator("#rows .seq-num-btn")).to_have_text(["4", "3", "2", "1"])
    # 1. Explicit sequence sorting still toggles asc -> desc and persists across reload.
    seq_th = panel.locator('th[data-sort="sequence"]')
    seq_th.locator("button.column-sort").click()
    expect(seq_th).to_have_attribute("aria-sort", "ascending")
    seq_th.locator("button.column-sort").click()
    expect(seq_th).to_have_attribute("aria-sort", "descending")
    assert panel.locator("#rows tr .cell-name .txt").all_text_contents() == [
        "Seq-Four", "Seq-Three", "Seq-Two", "Seq-One",
    ]
    panel.reload()
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    expect(panel.locator('th[data-sort="sequence"]')).to_have_attribute("aria-sort", "descending")
    panel.locator('th[data-sort="sequence"] button.column-sort').click()
    expect(panel.locator('th[data-sort="sequence"]')).to_have_attribute("aria-sort", "ascending")

    # 2. Inline sequence editing: move row #4 ("Seq-Four") directly to #1
    row4 = panel.locator("#rows tr").nth(3)
    expect(row4.locator(".cell-name .txt")).to_have_text("Seq-Four")
    with panel.expect_response(re.compile(r"/api/v1/profiles/[^/]+/move$")):
        row4.locator(".seq-num-btn").click()
        inline_input = panel.locator("#rows input.seq-inline-input")
        expect(inline_input).to_be_visible()
        inline_input.fill("1")
        inline_input.press("Enter")
    assert panel.locator("#rows tr .cell-name .txt").all_text_contents() == [
        "Seq-Four", "Seq-One", "Seq-Two", "Seq-Three",
    ]

    # 3. Sequence filtering: range, multi-list, and > / <= comparisons
    panel.select_option("#searchField", "sequence")
    expect(panel.locator("#searchOp")).to_have_value("range")
    panel.fill("#searchInput", "2-3")
    expect(panel.locator("#rows tr .cell-name .txt")).to_have_text(["Seq-One", "Seq-Two"])
    panel.fill("#searchInput", "1,4")
    expect(panel.locator("#rows tr .cell-name .txt")).to_have_text(["Seq-Four", "Seq-Three"])
    panel.select_option("#searchOp", "gt")
    panel.fill("#searchInput", "2")
    expect(panel.locator("#rows tr .cell-name .txt")).to_have_text(["Seq-Two", "Seq-Three"])
    panel.locator('#filterChips [data-clear="q"]').click()
    expect(panel.locator("#rows tr")).to_have_count(4)

    # 4. Draggable column width resize: 1:1 tracking (left columns stay frozen) + persistence + double-click reset
    name_th = panel.locator('th[data-col="name"]')
    seq_th = panel.locator('th[data-col="sequence"]')
    name_before = name_th.bounding_box()
    seq_before = seq_th.bounding_box()
    seq_resizer = seq_th.locator(".col-resizer").bounding_box()
    panel.mouse.move(seq_resizer["x"] + seq_resizer["width"] / 2, seq_resizer["y"] + seq_resizer["height"] / 2)
    panel.mouse.down()
    panel.mouse.move(seq_resizer["x"] + seq_resizer["width"] / 2 + 40, seq_resizer["y"] + seq_resizer["height"] / 2, steps=5)
    panel.mouse.up()
    name_after = name_th.bounding_box()
    seq_after = seq_th.bounding_box()
    assert abs(name_after["width"] - name_before["width"]) <= 1.5
    assert abs((seq_after["width"] - seq_before["width"]) - 40) <= 2.5
    seq_th.locator(".col-resizer").dblclick()
    assert abs(seq_th.bounding_box()["width"] - seq_before["width"]) <= 1.5

    proxy_th = panel.locator('th[data-col="proxy"]')
    before_w = proxy_th.bounding_box()["width"]
    resizer_box = proxy_th.locator(".col-resizer").bounding_box()
    start_x = resizer_box["x"] + resizer_box["width"] / 2
    start_y = resizer_box["y"] + resizer_box["height"] / 2
    panel.mouse.move(start_x, start_y)
    panel.mouse.down()
    panel.mouse.move(start_x + 70, start_y, steps=5)
    panel.mouse.up()
    after_w = proxy_th.bounding_box()["width"]
    assert abs((after_w - before_w) - 70) <= 2.5
    saved_widths = panel.evaluate("() => JSON.parse(localStorage.getItem('moltskin.colWidths.v1') || '{}')")
    assert abs((saved_widths.get("proxy", 0) - before_w) - 70) <= 2.5
    proxy_th.locator(".col-resizer").dblclick()
    reset_widths = panel.evaluate("() => JSON.parse(localStorage.getItem('moltskin.colWidths.v1') || '{}')")
    assert "proxy" not in reset_widths


def test_pager_select_and_jump_never_flash_or_corrupt_page(panel):
    wait_for_startup(panel)
    panel.evaluate("""async () => {
      for (let i = 1; i <= 15; i++) {
        await api("/profiles", { method: "POST", body: JSON.stringify({ name: `Page-${i}` }) });
      }
      await refresh();
    }""")
    expect(panel.locator("#rows tr")).to_have_count(10)

    # Clicking the page-size <select> or jump <input> inside #pager must NOT match
    # ancestor <section data-page="windows">, trigger renderList(), recreate the select,
    # or corrupt state.pageNo to NaN (Issue #69).
    panel.evaluate("""() => {
      window.__selRef = document.querySelector("#pager select.page-size");
      window.__jumpRef = document.querySelector("#pager input[data-jump]");
      window.__pagerRenderHits = 0;
      const orig = window.renderList;
      window.renderList = function(...args) {
        window.__pagerRenderHits++;
        return orig.apply(this, args);
      };
    }""")
    panel.locator("#pager select.page-size").click()
    panel.locator("#pager input[data-jump]").click()
    state_check = panel.evaluate("""() => ({
      hits: window.__pagerRenderHits,
      pageNo: state.pageNo,
      sameSel: document.querySelector("#pager select.page-size") === window.__selRef,
      sameJump: document.querySelector("#pager input[data-jump]") === window.__jumpRef,
    })""")
    assert state_check == {"hits": 0, "pageNo": 1, "sameSel": True, "sameJump": True}

    # Changing page size to 20 updates rows & pager nav in place without destroying the select,
    # and persists across reloads.
    panel.locator("#pager select.page-size").select_option("20")
    expect(panel.locator("#rows tr")).to_have_count(15)
    assert panel.evaluate("() => document.querySelector('#pager select.page-size') === window.__selRef") is True

    # Background renderList() also preserves the exact same <select> element reference.
    panel.evaluate("() => renderList()")
    assert panel.evaluate("() => document.querySelector('#pager select.page-size') === window.__selRef") is True

    panel.reload()
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    expect(panel.locator("#pager select.page-size")).to_have_value("20")
    expect(panel.locator("#rows tr")).to_have_count(15)



def test_platform_picker_tracks_startup_urls_until_manually_overridden(panel):
    panel.evaluate("() => openProfileModal(null, {section: 'profileSocial'})")
    muse = panel.locator('#fSocialPlatformsGrid [data-plat-opt="muse"]')
    claude = panel.locator('#fSocialPlatformsGrid [data-plat-opt="claude"]')
    mode = panel.locator("#fStartupPage")
    urls = panel.locator("#fStartupUrls")
    muse.click()
    expect(mode).to_have_value("custom")
    expect(urls).to_have_value("https://muse.ai/")
    claude.click()
    expect(urls).to_have_value("https://muse.ai/\nhttps://claude.ai/new")
    with panel.expect_response(lambda res: res.url.endswith("/api/v1/profiles") and res.request.method == "POST") as saved:
        panel.locator("#confirmProfile").click()
    profile = saved.value.json()["data"]
    assert profile["startup_page"] == "custom"
    assert profile["startup_urls"] == ["https://muse.ai/", "https://claude.ai/new"]
    expect(panel.locator("#profileMask")).to_be_hidden()
    panel.evaluate("() => refresh()")
    panel.evaluate("id => openProfileModal(id, {section: 'profileSocial'})", profile["id"])
    muse.click()
    expect(urls).to_have_value("https://claude.ai/new")
    claude.click()
    expect(mode).to_have_value("default")
    expect(urls).to_have_value("")
    muse.click()
    urls.evaluate("el => { el.value = 'https://example.org/project'; }")
    claude.click()
    expect(urls).to_have_value("https://example.org/project")
    mode.evaluate("el => { el.value = 'restore'; }")
    muse.click()
    expect(mode).to_have_value("restore")


def test_new_profile_visible_from_later_page(panel):
    panel.wait_for_function("() => !state.loading && !dashboardLoading")
    panel.evaluate("""async () => {
      for (let i = 0; i < 12; i++) {
        await api("/profiles", { method: "POST", body: JSON.stringify({name: 'Existing-' + i}) });
      }
      await refresh();
    }""")
    panel.locator('#pager [data-page="2"]').first.click()
    expect(panel.locator("#rows tr")).to_have_count(2)
    panel.evaluate("() => openProfileModal()")
    panel.fill("#fName", "Muse-new")
    panel.click("#confirmProfile")
    first = panel.locator("#rows tr .cell-name .txt").first
    expect(first).to_have_text("Muse-new")
    expect(panel.locator("#cards .env-card-name").first).to_have_text("Muse-new")
    panel.reload()
    expect(first).to_have_text("Muse-new")
    with panel.expect_response(re.compile(r"/api/v1/profiles/[^/]+/duplicate$")) as duplicated:
        panel.evaluate("() => duplicateProfile(filtered()[0].id)")
    expect(first).to_have_text(duplicated.value.json()["data"]["name"])
    # Creating under a saved name sort should reveal the row without changing the preference.
    panel.locator('th[data-sort="name"] button.column-sort').click()
    panel.evaluate("() => openProfileModal()")
    panel.fill("#fName", "ZZ-last")
    panel.click("#confirmProfile")
    expect(panel.locator("#rows tr .cell-name .txt").last).to_have_text("ZZ-last")
    expect(panel.locator('th[data-sort="name"]')).to_have_attribute("aria-sort", "ascending")


def test_local_skill_directory_picker(panel, tmp_path):
    repo = tmp_path / "运营 skills"
    skill = repo / ".agents" / "skills" / "weekly-report"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: weekly-report\ndescription: Weekly reports\n---\nCheck totals.", encoding="utf-8",
    )
    responses = iter([
        {"path": "", "cancelled": True, "supported": True},
        {"path": str(repo), "cancelled": False, "supported": True},
    ])
    panel.route("**/api/v1/system/pick-directory", lambda route: route.fulfill(json={"data": next(responses)}))
    panel.evaluate("toggleSideAgent(true)")
    panel.locator("#agentLocalSkillsBtn").click()
    dialog = panel.locator("#localSkillsMask")
    path = dialog.locator("#localSkillsPath")
    path.fill("keep this draft")
    picker = dialog.locator("#localSkillsPick")
    picker.click()
    expect(dialog).to_have_attribute("aria-busy", "false")
    expect(path).to_have_value("keep this draft")
    expect(dialog.locator("#localSkillsError")).to_be_empty()
    picker.click()
    expect(dialog.get_by_role("checkbox", name="weekly-report")).not_to_be_checked()
    expect(dialog).to_contain_text("运营 skills")
    assert panel.evaluate("async () => (await api('/agent/skills')).sources") == []


def test_local_skill_preview_selection_and_chat_shortcut(panel, tmp_path):
    folder = tmp_path / "work" / ".agents" / "skills" / "weekly-report"
    folder.mkdir(parents=True)
    entry = folder / "SKILL.md"
    entry.write_text("---\nname: weekly-report\ndescription: 'Create <b>weekly</b> reports'\n---\nCheck totals.", encoding="utf-8")
    panel.goto("http://panel.test/#/settings")
    panel.locator('[data-st-tab="ai"]').click()
    panel.locator("#sLocalSkillsBtn").click()
    dialog = panel.locator("#localSkillsMask")
    expect(dialog).to_be_visible()
    path = dialog.locator("#localSkillsPath")
    path.fill("relative-folder")
    path.press("Enter")
    expect(dialog.locator("#localSkillsError")).not_to_be_empty()
    path.fill(str(tmp_path / "work"))
    dialog.locator("#localSkillsScan").click()
    item = dialog.get_by_role("checkbox", name="weekly-report")
    expect(item).not_to_be_checked()
    expect(dialog).to_contain_text("Create <b>weekly</b> reports")
    expect(dialog.locator("b")).to_have_count(0)
    assert panel.evaluate("async () => (await api('/agent/skills')).sources") == []
    search = dialog.locator("#localSkillsSearch")
    search.fill("no such skill")
    expect(item).not_to_be_visible()
    search.fill("weekly")
    item.check()
    dialog.locator("#localSkillsSave").click()
    expect(dialog).not_to_be_visible()

    panel.evaluate("toggleSideAgent(true)")
    panel.locator("#agentInput").fill("$4.50 this week")
    panel.locator("#agentLocalSkillsBtn").click()
    expect(item).to_be_checked()
    path.fill("unscanned")
    dialog.locator("[data-use-skill]").click()
    expect(panel.locator("#agentInput")).to_have_value("$weekly-report $4.50 this week")
    expect(panel.locator("#agentInput")).to_be_focused()
    panel.locator("#agentLocalSkillsBtn").click()
    dialog.locator("[data-use-skill]").click()
    expect(panel.locator("#agentInput")).to_have_value("$weekly-report $4.50 this week")
    panel.locator("#agentLocalSkillsBtn").click()
    dialog.locator("[data-remove-source]").click()
    dialog.locator("#localSkillsSave").click()
    expect(dialog).not_to_be_visible()
    assert panel.evaluate("async () => (await api('/agent/skills')).sources") == []
    assert entry.is_file()


def test_changed_ssh_host_key_can_be_reviewed_and_accepted(panel):
    change = {
        "endpoint": "203.0.113.10:22",
        "saved_fingerprint": "SHA256:" + "a" * 43,
        "fingerprint": "SHA256:" + "b" * 43,
    }
    refused = {"status": "failed", "error": "SSH 主机密钥已变更，已拒绝连接", "ssh_host_key_change": change}
    accepted = []

    def check(route):
        result = {"status": "ok", "exit_ip": "203.0.113.10", "latency_ms": 20} if accepted else refused
        route.fulfill(json={"data": result})

    def trust(route):
        accepted.append(route.request.post_data_json)
        route.fulfill(json={"data": accepted[-1]})

    proxy = {"name": "vps", "protocol": "ssh", "host": "203.0.113.10", "port": 22, "username": "root", "password": "pw"}
    panel.evaluate("(body) => api('/proxies', { method: 'POST', body: JSON.stringify(body) })", proxy)
    panel.route("**/api/v1/proxies/*/check?**", check)
    panel.route("**/api/v1/security/ssh-host-keys/trust", trust)
    panel.goto("http://panel.test/#/proxies")
    panel.reload()

    button, dialog = panel.locator("#proxyRows [data-check]"), panel.locator("#confirmMask")
    # A late answer must not take over a confirmation that is already open.
    panel.evaluate("() => { askConfirm({ title: 'other', text: 'other question' }); }")
    late_check = "(id) => { checkProxyApi(`/proxies/${id}/check?late=1`, { method: 'POST' }); }"
    with panel.expect_response("**/check?late=1"):
        panel.evaluate(late_check, button.get_attribute("data-check"))
    panel.wait_for_timeout(200)
    expect(dialog).to_contain_text("other question")
    dialog.locator(".foot [data-close]").click()

    button.click()
    for value in change.values():
        expect(dialog).to_contain_text(value)
    dialog.locator(".foot [data-close]").click()
    expect(dialog).to_be_hidden()
    assert accepted == []

    button.click()
    dialog.locator("#confirmOk").click()
    expect(panel.locator("#toast")).to_contain_text("203.0.113.10 (20ms)")
    assert accepted == [{"endpoint": change["endpoint"], "fingerprint": change["fingerprint"]}]
