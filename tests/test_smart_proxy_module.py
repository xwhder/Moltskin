"""Tests for smart proxy parsing (including Decodo/Smartproxy curl commands),
direct host IP probing, nested JSON probe responses, and quick-proxy UI workflow.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import httpx
import pytest

from moltskin.services.core import db, main, proxy_checker, proxy_parser
from moltskin.services.core.security import get_token


def test_parse_decodo_curl_snippet_with_region_label():
    raw = (
        "美国\n"
        'curl -U "user-mock01-ip-48.45.79.140:MockPass=922StaticISP" '
        '-x "isp.decodo.com:10001" "https://ip.decodo.com/json?provider=IPinfo"'
    )
    parsed = proxy_parser.parse_proxy_text(raw)
    assert parsed == {
        "name": "美国 · 48.45.79.140",
        "protocol": "http",
        "host": "isp.decodo.com",
        "port": 10001,
        "username": "user-mock01-ip-48.45.79.140",
        "password": "MockPass=922StaticISP",
        "channel": "decodo",
        "sticky_ip_hint": "48.45.79.140",
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "curl --socks5-hostname pr.oxylabs.io:7777 --proxy-user 'customer-us:p@ss:w=rd' https://ipinfo.io/json",
            ("socks5", "pr.oxylabs.io", 7777, "customer-us", "p@ss:w=rd", "ipinfo"),
        ),
        (
            "socks5h://acct_1:s3cr@t=key@gate.example.com:1080",
            ("socks5", "gate.example.com", 1080, "acct_1", "s3cr@t=key", "ipinfo"),
        ),
        (
            "socks5://isp.decodo.com:10002:user_a:pw:with:colons",
            ("socks5", "isp.decodo.com", 10002, "user_a", "pw:with:colons", "decodo"),
        ),
        (
            "日本住宅\n198.51.100.8:9000:jp_user:jp=pass",
            ("http", "198.51.100.8", 9000, "jp_user", "jp=pass", "ipinfo"),
        ),
        (
            "主机: gate.example.net\n端口: 8123\n协议: HTTPS\n账号: alice\n密码: tok=99\n备注: 英国店",
            ("https", "gate.example.net", 8123, "alice", "tok=99", "ipinfo"),
        ),
    ],
)
def test_parse_common_vendor_formats(raw, expected):
    parsed = proxy_parser.parse_proxy_text(raw)
    proto, host, port, user, pw, channel = expected
    assert (parsed["protocol"], parsed["host"], parsed["port"], parsed["username"], parsed["password"], parsed["channel"]) == (
        proto,
        host,
        port,
        user,
        pw,
        channel,
    )


def test_parse_nested_decodo_probe_response():
    resp = httpx.Response(
        200,
        json={
            "ip": {"ip": "48.45.79.140"},
            "country": {"code": "US", "name": "United States"},
            "region": {"name": "Illinois"},
            "city": {"name": "Chicago"},
            "location": {"latitude": 41.8781, "longitude": -87.6298, "time_zone": "America/Chicago"},
        },
    )
    parsed = proxy_checker._parse_probe_response(resp)
    assert parsed["exit_ip"] == "48.45.79.140"
    assert parsed["country"] == "US"
    assert parsed["region"] == "Illinois"
    assert parsed["city"] == "Chicago"
    assert parsed["timezone"] == "America/Chicago"
    assert parsed["coords"] == (41.8781, -87.6298)


def test_parse_test_direct_and_assign_proxy_api(data_dir, monkeypatch):
    db.init_db()
    monkeypatch.setattr(
        proxy_checker,
        "check_direct_ip",
        lambda **_: {
            "status": "ok",
            "exit_ip": "223.166.199.238",
            "country": "CN",
            "region": "Shanghai",
            "city": "Shanghai",
            "timezone": "Asia/Shanghai",
            "locale": "zh-CN",
            "latitude": 31.2304,
            "longitude": 121.4737,
            "latency_ms": 28,
            "error": None,
        },
    )
    monkeypatch.setattr(
        proxy_checker,
        "check_proxy",
        lambda protocol, host, port, username=None, password=None, channel=None: {
            "status": "ok",
            "exit_ip": "48.45.79.140",
            "country": "US",
            "region": "Illinois",
            "city": "Chicago",
            "timezone": "America/Chicago",
            "locale": "en-US",
            "latitude": 41.8781,
            "longitude": -87.6298,
            "latency_ms": 142,
            "error": None,
        },
    )

    headers = {"Authorization": f"Bearer {get_token()}"}
    with TestClient(main.app, headers=headers) as client:
        direct = client.get("/api/v1/network/direct-ip").raise_for_status().json()["data"]
        assert direct["exit_ip"] == "223.166.199.238"
        assert direct["country"] == "CN"

        snippet = (
            "美国\n"
            'curl -U "user-mock01-ip-48.45.79.140:MockPass=922StaticISP" '
            '-x "isp.decodo.com:10001" "https://ip.decodo.com/json?provider=IPinfo"'
        )
        parsed = client.post("/api/v1/proxies/parse", json={"text": snippet}).raise_for_status().json()["data"]
        assert parsed["host"] == "isp.decodo.com"
        assert parsed["password"] == "MockPass=922StaticISP"

        tested = client.post("/api/v1/proxies/test", json={"text": snippet, "channel": "decodo"}).raise_for_status().json()["data"]
        assert tested["exit_ip"] == "48.45.79.140"

        prof = client.post("/api/v1/profiles", json={"name": "Shop 1"}).raise_for_status().json()["data"]
        assigned = client.put(
            f"/api/v1/profiles/{prof['id']}/proxy",
            json={"mode": "custom", "text": snippet, "channel": "decodo"},
        ).raise_for_status().json()["data"]
        assert assigned["profile"]["proxy"]["exit_ip"] == "48.45.79.140"
        assert assigned["profile"]["browser_timezone"] == "America/Chicago"
        assert assigned["profile"]["browser_language"] == "en-US"

        # Re-assigning the identical custom proxy reuses the existing proxy row instead of duplicating
        prof2 = client.post("/api/v1/profiles", json={"name": "Shop 2"}).raise_for_status().json()["data"]
        assigned2 = client.put(
            f"/api/v1/profiles/{prof2['id']}/proxy",
            json={"mode": "custom", "text": snippet, "channel": "decodo"},
        ).raise_for_status().json()["data"]
        assert assigned2["profile"]["proxy"]["id"] == assigned["profile"]["proxy"]["id"]

        # Switch back to direct mode
        cleared = client.put(
            f"/api/v1/profiles/{prof['id']}/proxy",
            json={"mode": "direct"},
        ).raise_for_status().json()["data"]
        assert cleared["profile"]["proxy"] is None


def test_system_proxy_url_normalization(monkeypatch):
    monkeypatch.setattr(
        proxy_checker,
        "getproxies",
        lambda: {"http": "http://127.0.0.1:7890", "https": "https://127.0.0.1:7890"},
    )
    assert proxy_checker._system_proxy_url() == "http://127.0.0.1:7890"

    monkeypatch.setattr(proxy_checker, "getproxies", lambda: {"socks": "socks://127.0.0.1:1080"})
    assert proxy_checker._system_proxy_url() == "socks5://127.0.0.1:1080"


@pytest.mark.skipif(os.getenv("MOLTSKIN_TEST_NATIVE_BROWSERS") != "1", reason="needs installed Chromium")
def test_quick_proxy_modal_parses_curl_and_updates_row_in_panel(builtin_plugins, data_dir, monkeypatch):
    from playwright.sync_api import expect, sync_playwright
    from chromium.native import default_binary, probe

    direct_requests = []

    def check_host_exit(**kwargs):
        direct_requests.append(kwargs)
        if kwargs.get("force_refresh"):
            return {"status": "ok", "exit_ip": "192.0.2.17", "country": "JP"}
        return {"status": "ok", "exit_ip": "198.51.100.25", "country": "US"}

    monkeypatch.setattr(proxy_checker, "check_direct_ip", check_host_exit)
    monkeypatch.setattr(
        proxy_checker,
        "check_proxy",
        lambda *a, **kw: {
            "status": "ok",
            "exit_ip": "48.45.79.140",
            "country": "US",
            "region": "California",
            "city": "Los Angeles",
            "timezone": "America/Los_Angeles",
            "locale": "en-US",
            "latitude": 34.0522,
            "longitude": -118.2437,
            "latency_ms": 135,
            "error": None,
        },
    )

    with TestClient(main.app) as server, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=str(probe(default_binary())[0]))
        page = browser.new_page(viewport={"width": 1280, "height": 800})

        def serve(route):
            req = route.request
            url = urlsplit(req.url)
            target = url.path + ("?" + url.query if url.query else "")
            fwd_headers = {k: v for k, v in req.headers.items() if k.lower() not in ("host", "origin", "referer")}
            res = server.request(req.method, target, headers=fwd_headers, content=req.post_data_buffer)
            route.fulfill(status=res.status_code, headers=dict(res.headers), body=res.content)

        page.route("http://control.test/**", serve)
        page.goto("http://control.test/#/windows", wait_until="domcontentloaded")

        page.locator("#windowEmptyCreate").click()
        page.locator("#fName").fill("美区测试店")
        page.locator("#confirmProfile").click()

        row = page.locator("#rows tr").filter(has_text="美区测试店")
        expect(row.locator(".badge-direct")).to_have_text("🇺🇸")
        expect(row.locator(".addr")).to_have_text("系统网络")
        expect(row.locator(".geo")).to_contain_text("美国(US)")
        row.locator(".ip-edit-btn").click()

        expect(page.locator("#quickProxyMask")).to_be_visible()
        expect(page.locator("#quickProxyTitle")).to_contain_text("修改代理（序号：1")
        assert direct_requests == [{"channel": "ipinfo", "force_refresh": False}]
        page.locator("#qpSourcePool").check()
        expect(page.locator("#qpTestBtn")).to_have_text("检测本机 IP")
        page.locator("#qpTestBtn").click()
        expect(page.locator("#qpDirectFlag")).to_have_text("🇯🇵")
        expect(page.locator("#qpDirectInfo")).to_contain_text("192.0.2.17")
        expect(page.locator("#qpDirectInfo")).to_contain_text("日本(JP)")
        expect(row.locator(".badge-direct")).to_have_text("🇯🇵")
        assert direct_requests == [
            {"channel": "ipinfo", "force_refresh": False},
            {"channel": "ipinfo", "force_refresh": True},
        ]
        page.locator("#qpSourceCustom").check()
        snippet = (
            "美国\n"
            'curl -U "user-mock01-ip-48.45.79.140:MockPass=922StaticISP" '
            '-x "isp.decodo.com:10001" "https://ip.decodo.com/json?provider=IPinfo"'
        )
        page.locator("#qpPasteText").fill(snippet)
        page.locator("#qpParseBtn").click()

        expect(page.locator("#qpType")).to_have_value("http")
        expect(page.locator("#qpChannel")).to_have_value("decodo")
        expect(page.locator("#qpHost")).to_have_value("isp.decodo.com")
        expect(page.locator("#qpPort")).to_have_value("10001")
        expect(page.locator("#qpUser")).to_have_value("user-mock01-ip-48.45.79.140")
        expect(page.locator("#qpPass")).to_have_value("MockPass=922StaticISP")
        expect(page.locator("#qpName")).to_have_value("美国 · 48.45.79.140")

        page.locator("#qpConfirmBtn").click()
        expect(page.locator("#quickProxyMask")).not_to_be_visible()
        expect(row.locator(".addr")).to_have_text("48.45.79.140")
        expect(row.locator(".geo")).to_contain_text("美国(US)")

        # Reopening a saved proxy with password defaults to the pool entry so retesting reuses stored credentials.
        row.locator(".ip-edit-btn").click()
        expect(page.locator("#qpSourcePool")).to_be_checked()
        expect(page.locator("#qpPass")).to_have_value("")
        saved_id = page.locator("#qpPoolSelect").input_value()
        assert saved_id
        with page.expect_response(f"**/api/v1/proxies/{saved_id}/check?*"):
            page.locator("#qpTestBtn").click()
        expect(page.locator("#qpCheckStatus")).to_contain_text("48.45.79.140")
        page.locator("#quickProxyMask button.x").click()

        # Closed-loop inline module assignment in table row
        module_cell = row.locator('.group-cell[data-action="quick-module"]')
        expect(module_cell.locator(".group-cell-pill")).to_have_text("未选择")
        module_cell.click()
        mod_dialog = page.get_by_role("dialog", name="设置所属模块（可多选）")
        expect(mod_dialog).to_be_visible()
        mod_dialog.get_by_label("跨境电商").check()
        mod_dialog.get_by_role("button", name="确定").click()
        expect(mod_dialog).not_to_be_visible()
        expect(module_cell.locator(".group-cell-pill")).to_contain_text("跨境电商")

        browser.close()


def test_group_members_sync_and_batch_move_api(data_dir):
    db.init_db()
    headers = {"Authorization": f"Bearer {get_token()}"}
    with TestClient(main.app, headers=headers) as client:
        p1 = client.post("/api/v1/profiles", json={"name": "Win A"}).raise_for_status().json()["data"]["id"]
        p2 = client.post("/api/v1/profiles", json={"name": "Win B"}).raise_for_status().json()["data"]["id"]
        p3 = client.post("/api/v1/profiles", json={"name": "Win C"}).raise_for_status().json()["data"]["id"]
        grp = client.post("/api/v1/groups", json={"name": "TK 矩阵组"}).raise_for_status().json()["data"]

        synced = (
            client.put(f"/api/v1/groups/{grp['id']}/members", json={"profile_ids": [p1, p2]})
            .raise_for_status()
            .json()["data"]
        )
        assert synced["profile_count"] == 2
        items = {x["id"]: x for x in client.get("/api/v1/profiles").raise_for_status().json()["data"]["items"]}
        assert items[p1]["group"]["id"] == grp["id"]
        assert items[p2]["group"]["id"] == grp["id"]
        assert items[p3]["group"] is None

        # Remove p1 and add p3 via members sync
        synced2 = (
            client.put(f"/api/v1/groups/{grp['id']}/members", json={"profile_ids": [p2, p3]})
            .raise_for_status()
            .json()["data"]
        )
        assert synced2["profile_count"] == 2
        items2 = {x["id"]: x for x in client.get("/api/v1/profiles").raise_for_status().json()["data"]["items"]}
        assert items2[p1]["group"] is None
        assert items2[p3]["group"]["id"] == grp["id"]

        # Batch move back to ungrouped ("") normalizes to NULL cleanly
        client.post(
            "/api/v1/profiles/batch",
            json={"action": "move", "ids": [p2, p3], "group_id": ""},
        ).raise_for_status()
        items3 = {x["id"]: x for x in client.get("/api/v1/profiles").raise_for_status().json()["data"]["items"]}
        assert items3[p2]["group"] is None
        assert items3[p3]["group"] is None


def test_starter_groups_and_social_profiles_seed_once_and_respect_user_deletion(data_dir, monkeypatch):
    from pathlib import Path

    monkeypatch.delenv("MOLTSKIN_DISABLE_STARTER_GROUPS", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    db.init_db()
    with db.session() as conn:
        names = [r["name"] for r in conn.execute("SELECT name FROM groups ORDER BY sort_order").fetchall()]
        assert names == [
            "社媒 · 矩阵主号",
            "社媒 · 冷启动养号",
            "社媒 · 社群私域",
            "电商 · 独立防关联店铺",
        ]
        all_prof_rows = conn.execute("SELECT id FROM profiles ORDER BY id ASC").fetchall()
        assert len(all_prof_rows) == 21
        prof_rows = conn.execute(
            "SELECT p.id, p.name, p.social_platform, p.startup_page, p.startup_urls, p.user_data_dir, g.name AS group_name "
            "FROM profiles p LEFT JOIN groups g ON g.id = p.group_id "
            "WHERE p.id LIKE 'pf_starter_soc_%' ORDER BY p.id ASC"
        ).fetchall()
        assert len(prof_rows) == 10
        assert [r["social_platform"] for r in prof_rows] == [
            "tiktok", "x", "instagram", "youtube", "facebook",
            "linkedin", "reddit", "pinterest", "discord", "telegram",
        ]
        assert prof_rows[0]["name"] == "TikTok · 短视频主号"
        assert prof_rows[0]["group_name"] == "社媒 · 矩阵主号"
        assert prof_rows[6]["name"] == "Reddit · 社区口碑号"
        assert prof_rows[6]["group_name"] == "社媒 · 冷启动养号"
        assert prof_rows[8]["name"] == "Discord · 社群管理号"
        assert prof_rows[8]["group_name"] == "社媒 · 社群私域"
        for r in prof_rows:
            assert r["startup_page"] == "custom"
            assert Path(r["user_data_dir"]).is_dir()

        conn.execute("DELETE FROM groups WHERE id='grp_preset_ecom_stores'")
        conn.execute("DELETE FROM profiles WHERE id='pf_starter_soc_10'")

    # Re-running init_db must NOT resurrect a starter group or starter social window deleted by the user
    db.init_db()
    with db.session() as conn:
        names_after = [r["name"] for r in conn.execute("SELECT name FROM groups ORDER BY sort_order").fetchall()]
        assert "电商 · 独立防关联店铺" not in names_after
        assert len(names_after) == 3
        profs_after = [r["id"] for r in conn.execute("SELECT id FROM profiles WHERE id LIKE 'pf_starter_soc_%' ORDER BY id ASC").fetchall()]
        assert "pf_starter_soc_10" not in profs_after
        assert len(profs_after) == 9


def test_macos_socks_system_proxy_scheme_normalization(monkeypatch):
    # macOS urllib.request.getproxies_macosx_sysconf prefixes SOCKS entries with http://
    monkeypatch.setattr(proxy_checker, "getproxies", lambda: {"socks": "http://127.0.0.1:1080"})
    assert proxy_checker._system_proxy_url() == "socks5://127.0.0.1:1080"


def test_check_proxy_auto_relay_fallback_and_auth_error_behavior(data_dir, monkeypatch):
    from moltskin.services.core import proxy_settings

    db.init_db()
    proxy_settings.clear_relay_hint("198.11.36.187", 1324)

    # 1. Auto mode: direct ConnectionRefused -> automatically retries via system proxy relay
    relay_calls = []
    monkeypatch.setattr(
        proxy_checker,
        "_probe_via_direct_client",
        lambda *a, **kw: (None, None, "[Errno 61] Connection refused", False, True),
    )

    def fake_relay_probe(proxy_cfg, probe_urls, *, relay_url, allow_local_relay=False):
        relay_calls.append((proxy_cfg["host"], proxy_cfg["port"], relay_url))
        return (
            {
                "exit_ip": "12.104.2.225",
                "country": "US",
                "region": "Massachusetts",
                "city": "Boston",
                "timezone": "America/New_York",
                "coords": (42.35848, -71.060074),
                "isp_org": "AT&T",
            },
            180,
            None,
            False,
        )

    monkeypatch.setattr(proxy_checker, "_probe_via_relay_bridge", fake_relay_probe)
    monkeypatch.setattr(proxy_checker, "_lookup_ip_intel", lambda *a, **kw: {})

    res = proxy_checker.check_proxy(
        "socks5",
        "198.11.36.187",
        1324,
        "user",
        "pass",
        relay_mode="auto",
        relay_url="http://127.0.0.1:7890",
    )
    assert res["status"] == "ok"
    assert res["exit_ip"] == "12.104.2.225"
    assert res["via_system_proxy"] is True
    assert res["system_proxy"] == "http://127.0.0.1:7890"
    assert relay_calls == [("198.11.36.187", 1324, "http://127.0.0.1:7890")]
    assert proxy_settings.has_relay_hint("198.11.36.187", 1324) is True

    # 2. Direct auth failure must NOT trigger relay fallback
    proxy_settings.clear_relay_hint("198.11.36.187", 1324)
    relay_calls.clear()
    monkeypatch.setattr(
        proxy_checker,
        "_probe_via_direct_client",
        lambda *a, **kw: (None, None, "Invalid username/password", True, False),
    )
    res_auth = proxy_checker.check_proxy(
        "socks5",
        "198.11.36.187",
        1324,
        "user",
        "wrong",
        relay_mode="auto",
        relay_url="http://127.0.0.1:7890",
    )
    assert res_auth["status"] == "failed"
    assert relay_calls == []
    assert "账号或密码" in res_auth["error"]

    # 3. Off mode with Connection refused gives actionable Chinese guidance
    monkeypatch.setattr(
        proxy_checker,
        "_probe_via_direct_client",
        lambda *a, **kw: (None, None, "[Errno 61] Connection refused", False, True),
    )
    res_off = proxy_checker.check_proxy(
        "socks5",
        "198.11.36.187",
        1324,
        "user",
        "pass",
        relay_mode="off",
        relay_url="http://127.0.0.1:7890",
    )
    assert res_off["status"] == "failed"
    assert "使用系统代理连接代理" in res_off["error"]


def test_settings_proxy_relay_mode_and_system_proxy_api(data_dir, monkeypatch):
    db.init_db()
    monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: "http://127.0.0.1:7890")
    monkeypatch.setattr(
        proxy_checker,
        "check_system_proxy",
        lambda channel="ipinfo": {
            "configured": True,
            "status": "ok",
            "system_proxy": "http://127.0.0.1:7890",
            "exit_ip": "156.9.146.47",
            "country": "US",
            "city": "Los Angeles",
            "latency_ms": 95,
            "error": None,
        },
    )

    headers = {"Authorization": f"Bearer {get_token()}"}
    with TestClient(main.app, headers=headers) as client:
        s = client.get("/api/v1/settings").raise_for_status().json()["data"]
        assert s["proxy_relay_mode"] == "auto"
        assert s["system_proxy_url"] == "http://127.0.0.1:7890"

        updated = client.put("/api/v1/settings", json={"proxy_relay_mode": "always"}).raise_for_status().json()["data"]
        assert updated["proxy_relay_mode"] == "always"

        bad = client.put("/api/v1/settings", json={"proxy_relay_mode": "invalid"})
        assert bad.status_code == 422

        sys_info = client.get("/api/v1/network/system-proxy").raise_for_status().json()["data"]
        assert sys_info == {"configured": True, "system_proxy": "http://127.0.0.1:7890"}

        sys_probe = client.get("/api/v1/network/system-proxy?probe=true").raise_for_status().json()["data"]
        assert sys_probe["status"] == "ok"
        assert sys_probe["exit_ip"] == "156.9.146.47"


def test_proxy_check_reports_exit_ip_duplicate_usage_and_excludes_self(data_dir, monkeypatch):
    """Ordinary proxy test/check reports whether an exit IP is fresh, self-only, or shared by other profiles."""
    db.init_db()
    fake_probe = {
        "status": "ok",
        "exit_ip": "12.104.2.225",
        "country": "US",
        "region": "Massachusetts",
        "city": "Boston",
        "timezone": "America/New_York",
        "locale": "en-US",
        "latitude": 42.35848,
        "longitude": -71.060074,
        "latency_ms": 88,
        "isp_org": "AS7018 AT&T Services",
        "ip_type": "residential",
        "ip_type_label": "住宅 IP",
        "purity_score": 96,
        "usage_label": "高纯净度",
        "error": None,
    }
    monkeypatch.setattr(proxy_checker, "check_proxy", lambda *a, **kw: dict(fake_probe))

    headers = {"Authorization": f"Bearer {get_token()}"}
    with TestClient(main.app, headers=headers) as client:
        # 1. Fresh exit IP: never used by any profile or proxy yet
        r_fresh = client.post(
            "/api/v1/proxies/test",
            json={"protocol": "socks5", "host": "198.11.36.187", "port": 1324},
        ).raise_for_status().json()["data"]
        assert r_fresh["exit_ip_usage"] == {
            "exit_ip": "12.104.2.225",
            "used": False,
            "profile_count": 0,
            "profiles": [],
            "used_by_self": False,
            "proxy_count": 0,
        }

        # 2. Bind proxy with that exit IP to Profile A
        px_a = client.post(
            "/api/v1/proxies",
            json={"name": "US-Boston-A", "protocol": "socks5", "host": "198.11.36.187", "port": 1324},
        ).raise_for_status().json()["data"]["id"]
        client.post(f"/api/v1/proxies/{px_a}/check").raise_for_status()
        p_a = client.post(
            "/api/v1/profiles",
            json={"name": "muse_1", "proxy_id": px_a},
        ).raise_for_status().json()["data"]["id"]

        # 3. Retesting on Profile A itself excludes self -> used=False, used_by_self=True
        r_self = client.post(
            f"/api/v1/proxies/{px_a}/check?exclude_profile_id={p_a}",
        ).raise_for_status().json()["data"]
        assert r_self["exit_ip_usage"]["used"] is False
        assert r_self["exit_ip_usage"]["profile_count"] == 0
        assert r_self["exit_ip_usage"]["used_by_self"] is True
        assert r_self["exit_ip_usage"]["proxy_count"] == 0

        # 4. Testing for a new profile (or Profile B) warns that muse_1 already uses this exit IP
        p_b = client.post("/api/v1/profiles", json={"name": "muse_2"}).raise_for_status().json()["data"]["id"]
        r_dup = client.post(
            "/api/v1/proxies/test",
            json={
                "protocol": "socks5",
                "host": "198.11.36.188",
                "port": 1324,
                "exclude_profile_id": p_b,
            },
        ).raise_for_status().json()["data"]
        assert r_dup["exit_ip_usage"]["used"] is True
        assert r_dup["exit_ip_usage"]["profile_count"] == 1
        assert r_dup["exit_ip_usage"]["profiles"] == [{"id": p_a, "name": "muse_1"}]
        assert r_dup["exit_ip_usage"]["used_by_self"] is False
        assert r_dup["exit_ip_usage"]["proxy_count"] == 1

        # 5. Also detects profiles matched via bound_exit_ip (even if proxy row has no exit_ip yet)
        p_c = client.post("/api/v1/profiles", json={"name": "muse_3"}).raise_for_status().json()["data"]["id"]
        with db.session() as conn:
            conn.execute("UPDATE profiles SET bound_exit_ip=? WHERE id=?", ("12.104.2.225", p_c))
        r_dup2 = client.post(
            "/api/v1/proxies/test",
            json={"protocol": "socks5", "host": "198.11.36.189", "port": 1324, "exclude_profile_id": p_b},
        ).raise_for_status().json()["data"]
        assert r_dup2["exit_ip_usage"]["profile_count"] == 2
        assert [x["name"] for x in r_dup2["exit_ip_usage"]["profiles"]] == ["muse_1", "muse_3"]


def test_custom_preproxy_settings_encryption_probe_detect_and_bridge(data_dir, monkeypatch):
    """Custom pre-proxy works without OS system proxy, encrypts credentials at rest, and resolves in ProxyBridge."""
    from moltskin.services.core import proxy_bridge, proxy_settings
    from moltskin.services.core.secret_store import is_encrypted

    db.init_db()
    # OS system proxy is OFF
    monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: None)
    monkeypatch.setattr(proxy_settings, "system_proxy_url", lambda: None)
    monkeypatch.setattr(proxy_checker, "_is_loopback_port_open", lambda port, timeout=0.15: port in (7897, 10808))

    headers = {"Authorization": f"Bearer {get_token()}"}
    with TestClient(main.app, headers=headers) as client:
        # 1. Local port scanner detects Clash Verge (7897) & v2rayN (10808)
        det = client.get("/api/v1/network/preproxy/detect").raise_for_status().json()["data"]
        assert [c["port"] for c in det["candidates"]] == [7897, 10808]
        assert det["candidates"][0]["url"] == "http://127.0.0.1:7897"

        # 2. Save shorthand custom pre-proxy (`127.0.0.1:7897`) without OS system proxy
        saved = client.put(
            "/api/v1/settings",
            json={"proxy_relay_mode": "always", "proxy_relay_url": "127.0.0.1:7897"},
        ).raise_for_status().json()["data"]
        assert saved["proxy_relay_mode"] == "always"
        assert saved["proxy_relay_url"] == "http://127.0.0.1:7897"
        assert saved["proxy_relay_source"] == "custom"
        assert saved["effective_relay_url"] == "http://127.0.0.1:7897"
        assert saved["has_proxy_relay_auth"] is False

        # ProxyBridge resolves custom pre-proxy automatically for public residential targets
        br = proxy_bridge.ProxyBridge(
            {"protocol": "socks5", "host": "48.45.79.140", "port": 10001},
            relay_mode="always",
        )
        resolved = br._resolve_relay()
        assert resolved is not None and resolved["host"] == "127.0.0.1" and resolved["port"] == 7897

        # Loopback Clash listener targets (e.g. 127.0.0.1:42001) are never double-relayed through 7897
        br_local = proxy_bridge.ProxyBridge(
            {"protocol": "http", "host": "127.0.0.1", "port": 42001},
            relay_mode="always",
        )
        assert br_local._resolve_relay() is None

        # 3. Authenticated custom pre-proxy is encrypted in SQLite, redacted in API, and preserved on re-save
        saved_auth = client.put(
            "/api/v1/settings",
            json={"proxy_relay_url": "socks5://alice:s3cr3tPass@127.0.0.1:10808"},
        ).raise_for_status().json()["data"]
        assert saved_auth["proxy_relay_url"] == "socks5://127.0.0.1:10808"
        assert saved_auth["has_proxy_relay_auth"] is True
        assert "s3cr3tPass" not in str(saved_auth)
        raw_stored = db.get_setting("proxy_relay_url", "")
        assert is_encrypted(raw_stored) and "s3cr3tPass" not in raw_stored

        # Resubmitting the redacted URL preserves existing credentials
        resaved = client.put(
            "/api/v1/settings",
            json={"proxy_relay_url": "socks5://127.0.0.1:10808"},
        ).raise_for_status().json()["data"]
        assert resaved["has_proxy_relay_auth"] is True
        assert proxy_settings.configured_relay_url() == "socks5://alice:s3cr3tPass@127.0.0.1:10808"

        # GET /api/v1/network/preproxy returns redacted state without leaking secrets
        st = client.get("/api/v1/network/preproxy").raise_for_status().json()["data"]
        assert st["relay_source"] == "custom"
        assert st["custom_relay_url"] == "socks5://127.0.0.1:10808"
        assert st["has_custom_relay_auth"] is True
        assert "s3cr3tPass" not in str(st)

        # 4. Invalid URLs are rejected with 422
        for bad_url in ("ftp://127.0.0.1:7897", "http://127.0.0.1:99999", "not a proxy url"):
            r_bad = client.put("/api/v1/settings", json={"proxy_relay_url": bad_url})
            assert r_bad.status_code == 422
            assert r_bad.json()["error"]["code"] == "INVALID_PROXY_RELAY_URL"

        # 5. Probe endpoint validates URL and delegates to probe_preproxy
        monkeypatch.setattr(
            proxy_checker,
            "probe_preproxy",
            lambda relay_url=None, channel="ipinfo": {
                "configured": True,
                "status": "ok",
                "relay_source": "custom",
                "relay_url": "http://127.0.0.1:7897",
                "system_proxy": "http://127.0.0.1:7897",
                "exit_ip": "203.0.113.9",
                "country": "JP",
                "city": "Tokyo",
                "latency_ms": 62,
                "error": None,
            },
        )
        p_ok = client.post("/api/v1/proxies/preproxy/probe", json={"relay_url": "127.0.0.1:7897"})
        assert p_ok.status_code == 200
        assert p_ok.json()["data"]["exit_ip"] == "203.0.113.9"

        # 6. Clearing proxy_relay_url falls back to system / none
        cleared = client.put("/api/v1/settings", json={"proxy_relay_url": ""}).raise_for_status().json()["data"]
        assert cleared["proxy_relay_url"] == ""
        assert cleared["proxy_relay_source"] == "none"
        assert cleared["has_proxy_relay_auth"] is False
