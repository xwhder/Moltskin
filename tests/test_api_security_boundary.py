"""Security boundary tests: anti-DNS-rebinding Host check, cross-origin block & headers."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from moltskin.services.core import main, security

pytestmark = pytest.mark.usefixtures("data_dir")


def test_dns_rebinding_host_blocked_on_root_and_api():
    client = TestClient(main.app)

    r_root = client.get("/", headers={"Host": "evil.example.com:8765"})
    assert r_root.status_code == 403
    assert r_root.json()["error"]["code"] == "HOST_NOT_ALLOWED"

    r_health = client.get("/api/v1/health", headers={"Host": "rebind.attacker.net:8765"})
    assert r_health.status_code == 403
    assert r_health.json()["error"]["code"] == "HOST_NOT_ALLOWED"


def test_cross_origin_request_blocked():
    client = TestClient(main.app)
    token = security.get_token()

    r = client.get(
        "/api/v1/profiles",
        headers={
            "Host": "127.0.0.1:8765",
            "Origin": "https://evil.example.com",
            "Authorization": f"Bearer {token}",
        },
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


def test_loopback_request_allowed_with_security_headers():
    client = TestClient(main.app)

    r = client.get(
        "/api/v1/health",
        headers={
            "Host": "127.0.0.1:8765",
            "Origin": "http://127.0.0.1:8765",
        },
    )
    assert r.status_code == 200
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("referrer-policy") == "no-referrer"
    assert r.headers.get("cache-control") == "no-store"


def test_profile_listing_clamps_oversized_page_size():
    with TestClient(main.app) as client:
        token = security.get_token()
        headers = {"Host": "127.0.0.1:8765", "Authorization": f"Bearer {token}"}
        r = client.get("/api/v1/profiles", params={"page_size": 1000000}, headers=headers)
        assert r.status_code == 200
        assert r.json()["data"]["page_size"] == 500

        r = client.get("/api/v1/profiles", params={"page": -5, "page_size": -1}, headers=headers)
        assert r.status_code == 200
        assert r.json()["data"]["page"] == 1
        assert r.json()["data"]["page_size"] == 1


def test_lan_ip_allowed_only_for_authenticated_api_unless_explicitly_whitelisted(monkeypatch):
    with TestClient(main.app) as client:
        token = security.get_token()

        # Unauthenticated GET / on LAN IP must be blocked by default
        r_root = client.get("/", headers={"Host": "192.168.1.25:8765"})
        assert r_root.status_code == 403

        # Authenticated mobile companion API call on LAN IP is allowed
        r_api = client.get(
            "/api/v1/stats",
            headers={"Host": "192.168.1.25:8765", "Authorization": f"Bearer {token}"},
        )
        assert r_api.status_code == 200

        # Explicit MOLTSKIN_ALLOWED_HOSTS allows custom hostnames when operator opts in
        monkeypatch.setenv("MOLTSKIN_ALLOWED_HOSTS", "moltskin.lan")
        r_opt = client.get("/api/v1/health", headers={"Host": "moltskin.lan:8765"})
        assert r_opt.status_code == 200
