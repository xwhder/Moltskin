"""Regression tests for WebRTC & locale_auto parity and active-state guards on inline/batch proxy switching."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from moltskin.services.core import db, main
from moltskin.services.core.security import get_token


@pytest.fixture
def api(data_dir):
    db.init_db()
    with TestClient(
        main.app,
        headers={"Authorization": f"Bearer {get_token()}"},
        raise_server_exceptions=True,
    ) as client:
        yield client


def _seed_proxy(api: TestClient, *, name: str, host: str, port: int, country: str, timezone: str, exit_ip: str) -> dict:
    px = api.post(
        "/api/v1/proxies",
        json={"name": name, "protocol": "socks5", "host": host, "port": port},
    ).raise_for_status().json()["data"]
    with db.session() as conn:
        conn.execute(
            "UPDATE proxies SET status='ok', country=?, timezone=?, exit_ip=? WHERE id=?",
            (country, timezone, exit_ip, px["id"]),
        )
    return px


def test_inline_proxy_switch_syncs_webrtc_and_cached_geo_locale_parity(api):
    # Ensure profile starts as direct with webrtc_policy="standard" and locale_auto=1
    api.put("/api/v1/settings", json={"profile_defaults": {"webrtc_policy": "standard"}}).raise_for_status()
    prof = api.post("/api/v1/profiles", json={"name": "Inline-Parity-Win"}).raise_for_status().json()["data"]
    assert prof["proxy"] is None
    assert prof["webrtc_policy"] == "standard"

    px_us = _seed_proxy(
        api,
        name="US-Residential",
        host="198.51.100.10",
        port=1080,
        country="US",
        timezone="America/New_York",
        exit_ip="198.51.100.10",
    )
    px_jp = _seed_proxy(
        api,
        name="JP-ISP",
        host="198.51.100.20",
        port=1080,
        country="JP",
        timezone="Asia/Tokyo",
        exit_ip="198.51.100.20",
    )

    # 1. Inline bind pool proxy (auto_check=False, matching row dropdown) upgrades standard -> proxy & syncs US locale
    bound = api.put(
        f"/api/v1/profiles/{prof['id']}/proxy",
        json={"mode": "pool", "proxy_id": px_us["id"], "auto_check": False},
    ).raise_for_status().json()["data"]["profile"]
    assert bound["proxy"]["id"] == px_us["id"]
    assert bound["webrtc_policy"] == "proxy"
    assert bound["browser_timezone"] == "America/New_York"
    assert bound["browser_language"] == "en-US"

    # 2. Inline switch US -> JP refreshes cached timezone & language immediately
    switched = api.put(
        f"/api/v1/profiles/{prof['id']}/proxy",
        json={"mode": "pool", "proxy_id": px_jp["id"], "auto_check": False},
    ).raise_for_status().json()["data"]["profile"]
    assert switched["proxy"]["id"] == px_jp["id"]
    assert switched["webrtc_policy"] == "proxy"
    assert switched["browser_timezone"] == "Asia/Tokyo"
    assert switched["browser_language"] == "ja-JP"

    # 3. Inline switch back to direct reverts proxy -> standard and clears stale proxy timezone/language
    direct = api.put(
        f"/api/v1/profiles/{prof['id']}/proxy",
        json={"mode": "direct", "auto_check": False},
    ).raise_for_status().json()["data"]["profile"]
    assert direct["proxy"] is None
    assert direct["webrtc_policy"] == "standard"
    assert direct["browser_timezone"] == ""
    assert direct["browser_language"] == ""


def test_inline_proxy_switch_preserves_explicit_webrtc_and_manual_locale(api):
    px_de = _seed_proxy(
        api,
        name="DE-Node",
        host="198.51.100.30",
        port=1080,
        country="DE",
        timezone="Europe/Berlin",
        exit_ip="198.51.100.30",
    )
    prof = api.post(
        "/api/v1/profiles",
        json={
            "name": "Manual-Settings-Win",
            "webrtc_policy": "disabled",
            "browser_timezone": "Asia/Singapore",
            "browser_language": "en-GB",
        },
    ).raise_for_status().json()["data"]
    assert prof["webrtc_policy"] == "disabled"
    assert prof["browser_timezone"] == "Asia/Singapore"
    assert prof["browser_language"] == "en-GB"

    bound = api.put(
        f"/api/v1/profiles/{prof['id']}/proxy",
        json={"mode": "pool", "proxy_id": px_de["id"], "auto_check": False},
    ).raise_for_status().json()["data"]["profile"]
    assert bound["webrtc_policy"] == "disabled"
    assert bound["browser_timezone"] == "Asia/Singapore"
    assert bound["browser_language"] == "en-GB"

    direct = api.put(
        f"/api/v1/profiles/{prof['id']}/proxy",
        json={"mode": "direct", "auto_check": False},
    ).raise_for_status().json()["data"]["profile"]
    assert direct["webrtc_policy"] == "disabled"
    assert direct["browser_timezone"] == "Asia/Singapore"
    assert direct["browser_language"] == "en-GB"


def test_batch_proxy_assign_syncs_webrtc_locale_and_blocks_active_states(api):
    api.put("/api/v1/settings", json={"profile_defaults": {"webrtc_policy": "standard"}}).raise_for_status()
    p_idle = api.post("/api/v1/profiles", json={"name": "Batch-Idle"}).raise_for_status().json()["data"]
    p_starting = api.post("/api/v1/profiles", json={"name": "Batch-Starting"}).raise_for_status().json()["data"]
    p_stopping = api.post("/api/v1/profiles", json={"name": "Batch-Stopping"}).raise_for_status().json()["data"]
    px_uk = _seed_proxy(
        api,
        name="UK-Node",
        host="198.51.100.40",
        port=1080,
        country="GB",
        timezone="Europe/London",
        exit_ip="198.51.100.40",
    )

    with db.session() as conn:
        conn.execute("UPDATE profiles SET status='starting' WHERE id=?", (p_starting["id"],))
        conn.execute("UPDATE profiles SET status='stopping' WHERE id=?", (p_stopping["id"],))

    # Inline PUT must block starting & stopping states with 409 PROFILE_RUNNING
    for active_id in (p_starting["id"], p_stopping["id"]):
        res = api.put(
            f"/api/v1/profiles/{active_id}/proxy",
            json={"mode": "pool", "proxy_id": px_uk["id"], "auto_check": False},
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "PROFILE_RUNNING"

    # Batch proxy assign skips starting/stopping and upgrades webrtc_policy + locale on idle
    batch_res = api.post(
        "/api/v1/profiles/batch-proxy",
        json={
            "mode": "shared",
            "proxy_id": px_uk["id"],
            "profile_ids": [p_idle["id"], p_starting["id"], p_stopping["id"]],
        },
    ).raise_for_status().json()["data"]
    assert batch_res["updated"] == 1
    assert batch_res["skipped_running"] == 2

    refreshed = api.get(f"/api/v1/profiles/{p_idle['id']}").raise_for_status().json()["data"]
    assert refreshed["proxy"]["id"] == px_uk["id"]
    assert refreshed["webrtc_policy"] == "proxy"
    assert refreshed["browser_timezone"] == "Europe/London"
    assert refreshed["browser_language"] == "en-GB"

    # Batch switch back to direct reverts webrtc_policy -> standard & clears timezone/language
    api.post(
        "/api/v1/profiles/batch-proxy",
        json={"mode": "direct", "profile_ids": [p_idle["id"]]},
    ).raise_for_status()
    reverted = api.get(f"/api/v1/profiles/{p_idle['id']}").raise_for_status().json()["data"]
    assert reverted["proxy"] is None
    assert reverted["webrtc_policy"] == "standard"
    assert reverted["browser_timezone"] == ""
    assert reverted["browser_language"] == ""


def test_frontend_inline_proxy_guard_includes_busy_starting_and_stopping_states():
    root = Path(__file__).resolve().parents[1]
    actions_js = (root / "web" / "js" / "profiles-actions.js").read_text(encoding="utf-8")
    quick_modal_js = (root / "web" / "js" / "proxies-quick-modal.js").read_text(encoding="utf-8")

    assert "function isProfileProxyLocked(p)" in actions_js
    assert 'p.status === "starting"' in actions_js
    assert 'p.status === "stopping"' in actions_js
    assert "state.busy.has(p.id)" in actions_js
    assert 'p.status === "starting" || p.status === "stopping" || state.busy.has(profileId)' in quick_modal_js
