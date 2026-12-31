"""Social media anti-detect kernel audit (0033) & AdsPower-parity operations suite tests."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
from typing import Any

from fastapi.testclient import TestClient
import pytest

from chromium.native import CDP_STEALTH_CAPABILITY, default_binary, probe_capabilities
from moltskin.services.core import bookmarks_warmup, db, main, social_accounts, window_manager
from moltskin.services.core.security import get_token


def _native_social_ready() -> bool:
    if os.environ.get("MOLTSKIN_TEST_NATIVE_BROWSERS") != "1":
        return False
    try:
        binary, _, capabilities = probe_capabilities(default_binary())
    except Exception:  # noqa: BLE001
        return False
    return bool(binary and CDP_STEALTH_CAPABILITY in capabilities)


def test_rfc6238_totp_and_encrypted_social_credentials(data_dir):
    # Known RFC 6238 / Base32 vector determinism + otpauth:// URI parsing
    raw_res = social_accounts.generate_totp("JBSW Y3DP-EHPK 3PXP", timestamp=1700000000)
    uri_res = social_accounts.generate_totp(
        "otpauth://totp/X%3A%40moltskin_ops?secret=JBSWY3DPEHPK3PXP&issuer=X&period=30&digits=6",
        timestamp=1700000000,
    )
    assert len(raw_res["code"]) == 6 and raw_res["code"].isdigit()
    assert raw_res["code"] == uri_res["code"]
    assert uri_res["issuer"] == "X"
    assert 1 <= uri_res["remaining_seconds"] <= 30

    with pytest.raises(social_accounts.TOTPError):
        social_accounts.generate_totp("not-base32-!@#")

    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        catalog = client.get("/api/v1/social/platforms").raise_for_status().json()["data"]
        platforms = catalog["platforms"]
        platform_ids = {p["id"] for p in platforms}
        assert {"x", "tiktok", "instagram", "facebook", "reddit", "youtube", "discord", "linkedin"} <= platform_ids

        created = (
            client.post(
                "/api/v1/profiles",
                json={
                    "name": "TikTok US Matrix #01",
                    "social_platform": "tiktok",
                    "account_username": "@creator_us_01",
                    "account_password": "TikTok#Password2026",
                    "totp_secret": "otpauth://totp/TikTok:creator_us_01?secret=JBSWY3DPEHPK3PXP&issuer=TikTok",
                },
            )
            .raise_for_status()
            .json()["data"]
        )
        pid = created["id"]
        assert created["social_platform"] == "tiktok"
        assert created["account_username"] == "@creator_us_01"
        assert created["has_account_password"] is True
        assert created["has_totp"] is True
        # Sensitive fields must never leak in profile list/detail payloads
        assert "account_password" not in created
        assert "totp_secret" not in created

        # Verify SQLite at-rest Fernet encryption
        with db.session() as conn:
            raw_row = conn.execute(
                "SELECT account_password, totp_secret FROM profiles WHERE id=?", (pid,)
            ).fetchone()
        assert str(raw_row["account_password"]).startswith("enc:v1:")
        assert str(raw_row["totp_secret"]).startswith("enc:v1:")

        totp_live = client.get(f"/api/v1/profiles/{pid}/totp").raise_for_status().json()["data"]
        assert len(totp_live["code"]) == 6 and totp_live["code"].isdigit()

        revealed = client.get(f"/api/v1/profiles/{pid}/credentials").raise_for_status().json()["data"]
        assert revealed["account_password"] == "TikTok#Password2026"
        assert revealed["has_totp"] is True


def test_shared_bookmarks_import_and_nondestructive_chromium_merge(tmp_path, data_dir):
    profile_dir = tmp_path / "pf_bm_test"
    default_dir = profile_dir / "Default"
    default_dir.mkdir(parents=True)

    # Simulate an existing user-starred bookmark inside Chromium's Default/Bookmarks
    initial_bookmarks = {
        "version": 1,
        "roots": {
            "bookmark_bar": {
                "children": [
                    {
                        "date_added": "13350000000000000",
                        "guid": "00000000-0000-4000-8000-000000000099",
                        "id": "5",
                        "name": "My Personal Star",
                        "type": "url",
                        "url": "https://news.ycombinator.com/",
                    }
                ],
                "id": "1",
                "name": "书签栏",
                "type": "folder",
            },
            "other": {"children": [], "id": "2", "name": "其他书签", "type": "folder"},
            "synced": {"children": [], "id": "3", "name": "移动设备书签", "type": "folder"},
        },
    }
    (default_dir / "Bookmarks").write_text(json.dumps(initial_bookmarks), encoding="utf-8")

    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        netscape_html = """
        <!DOCTYPE NETSCAPE-Bookmark-file-1>
        <DL><p>
          <DT><A HREF="https://ads.tiktok.com/">TikTok Ads Manager</A>
          <DT><A HREF="https://business.facebook.com/">Meta Business Suite</A>
        </DL><p>
        """
        imported = (
            client.post("/api/v1/bookmarks/bulk", json={"text": netscape_html, "folder": "社媒后台"})
            .raise_for_status()
            .json()["data"]
        )
        assert imported["created"] == 2

        single = (
            client.post(
                "/api/v1/bookmarks",
                json={"title": "X Creator Studio", "url": "https://studio.x.com/", "folder": ""},
            )
            .raise_for_status()
            .json()["data"]
        )
        all_bms = client.get("/api/v1/bookmarks").raise_for_status().json()["data"]
        assert len(all_bms) == 3

        count = bookmarks_warmup.sync_bookmarks_to_chromium_profile(profile_dir, all_bms)
        assert count == 3

        merged = json.loads((default_dir / "Bookmarks").read_text(encoding="utf-8"))
        bar_children = merged["roots"]["bookmark_bar"]["children"]
        # Managed folder + top-level managed item + preserved user bookmark
        names = [c["name"] for c in bar_children]
        assert "社媒后台" in names
        assert "X Creator Studio" in names
        assert "My Personal Star" in names

        prefs = json.loads((default_dir / "Preferences").read_text(encoding="utf-8"))
        assert prefs["bookmark_bar"]["show_on_all_tabs"] is True

        # Deleting a managed bookmark updates Chromium cleanly while still keeping user bookmark
        client.delete(f"/api/v1/bookmarks/{single['id']}").raise_for_status()
        remaining = client.get("/api/v1/bookmarks").raise_for_status().json()["data"]
        bookmarks_warmup.sync_bookmarks_to_chromium_profile(profile_dir, remaining)
        merged_after = json.loads((default_dir / "Bookmarks").read_text(encoding="utf-8"))
        names_after = [c["name"] for c in merged_after["roots"]["bookmark_bar"]["children"]]
        assert "X Creator Studio" not in names_after
        assert "My Personal Star" in names_after


def test_sync_bookmarks_keep_personal_entries_inside_managed_folders(data_dir, monkeypatch):
    from moltskin.services.core import launcher
    from moltskin.services.core._launcher import start as launcher_start

    monkeypatch.setattr(launcher.chromium, "prepare_launch", lambda *a, **kw: (["unused"], "159.0.8154.113"))

    def _stop_at_popen(*args, **kwargs):
        raise OSError("stop-at-popen-boundary")

    monkeypatch.setattr(launcher_start.subprocess, "Popen", _stop_at_popen)

    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        prof = client.post("/api/v1/profiles", json={"name": "bm-folder-preserve"}).raise_for_status().json()["data"]
        pid = prof["id"]
        profile_dir = Path(prof["user_data_dir"])
        bm_file = profile_dir / "Default" / "Bookmarks"

        work_bm = (
            client.post(
                "/api/v1/bookmarks",
                json={"title": "Team Portal", "url": "https://team.example/portal", "folder": "Work"},
            )
            .raise_for_status()
            .json()["data"]
        )

        # First launch syncs the managed `Work` folder onto disk before Popen.
        with pytest.raises(launcher.LaunchError):
            launcher.launch(pid)
        tree_1 = json.loads(bm_file.read_text(encoding="utf-8"))
        bar_1 = tree_1["roots"]["bookmark_bar"]
        work_1 = next(c for c in bar_1["children"] if c["name"] == "Work")
        assert (work_1.get("meta_info") or {}).get("moltskin_managed") == "1"

        # Simulate the user adding personal bookmarks at root and inside `Work` (including nested subfolders).
        bar_1["children"].append(
            {
                "date_added": "13350000000000091",
                "guid": "00000000-0000-4000-8000-000000000091",
                "id": "91",
                "meta_info": {"custom_tag": "keep-root"},
                "name": "Root Personal",
                "type": "url",
                "url": "https://personal.example/91",
            }
        )
        work_1["children"].extend(
            [
                {
                    "date_added": "13350000000000092",
                    "guid": "00000000-0000-4000-8000-000000000092",
                    "id": "92",
                    "meta_info": {"custom_tag": "keep-work"},
                    "name": "Work Personal 1",
                    "type": "url",
                    "url": "https://personal.example/92",
                },
                {
                    "children": [
                        {
                            "children": [
                                {
                                    "date_added": "13350000000000095",
                                    "guid": "00000000-0000-4000-8000-000000000095",
                                    "id": "95",
                                    "name": "Deep Spec",
                                    "type": "url",
                                    "url": "https://personal.example/95",
                                }
                            ],
                            "date_added": "13350000000000094",
                            "guid": "00000000-0000-4000-8000-000000000094",
                            "id": "94",
                            "name": "Q4",
                            "type": "folder",
                        }
                    ],
                    "date_added": "13350000000000093",
                    "guid": "00000000-0000-4000-8000-000000000093",
                    "id": "93",
                    "name": "Drafts",
                    "type": "folder",
                },
                {
                    "date_added": "13350000000000096",
                    "guid": "00000000-0000-4000-8000-000000000096",
                    "id": "96",
                    "name": "Work Personal 2",
                    "type": "url",
                    "url": "https://personal.example/96",
                },
            ]
        )
        bm_file.write_text(json.dumps(tree_1, ensure_ascii=False, indent=2), encoding="utf-8")

        # Second launch + an immediate consecutive sync must preserve personal entries without duplicates.
        with pytest.raises(launcher.LaunchError):
            launcher.launch(pid)
        active_bms = client.get("/api/v1/bookmarks").raise_for_status().json()["data"]
        bookmarks_warmup.sync_bookmarks_to_chromium_profile(profile_dir, active_bms)

        assert list((profile_dir / "Default").glob("*.tmp")) == []
        tree_2 = json.loads(bm_file.read_text(encoding="utf-8"))
        bar_2 = tree_2["roots"]["bookmark_bar"]["children"]

        root_personal = next(c for c in bar_2 if c.get("url") == "https://personal.example/91")
        assert (root_personal["id"], root_personal["meta_info"]) == ("91", {"custom_tag": "keep-root"})

        work_2 = next(c for c in bar_2 if c["name"] == "Work")
        assert [c["name"] for c in work_2["children"]] == [
            "Team Portal",
            "Work Personal 1",
            "Drafts",
            "Work Personal 2",
        ]
        wp1 = work_2["children"][1]
        assert (wp1["id"], wp1["guid"], wp1["meta_info"]) == (
            "92",
            "00000000-0000-4000-8000-000000000092",
            {"custom_tag": "keep-work"},
        )
        deep = work_2["children"][2]["children"][0]["children"][0]
        assert (deep["id"], deep["url"]) == ("95", "https://personal.example/95")
        assert work_2["children"][3]["id"] == "96"

        def _collect_guids_and_ids(nodes):
            guids, ids = [], []
            for n in nodes:
                if n.get("guid"):
                    guids.append(n["guid"])
                if n.get("id"):
                    ids.append(n["id"])
                if n.get("children"):
                    g2, i2 = _collect_guids_and_ids(n["children"])
                    guids.extend(g2)
                    ids.extend(i2)
            return guids, ids

        all_guids, all_ids = _collect_guids_and_ids(bar_2)
        assert len(all_guids) == len(set(all_guids))
        assert len(all_ids) == len(set(all_ids))

        # Revoking the managed `Work` folder while another folder `Ops` is synced demotes `Work`
        # (stripping `moltskin_managed`) and retains its personal subtree; empty `Ops` is dropped later.
        client.delete(f"/api/v1/bookmarks/{work_bm['id']}").raise_for_status()
        ops_bm = (
            client.post(
                "/api/v1/bookmarks",
                json={"title": "Ops Dashboard", "url": "https://ops.example/dash", "folder": "Ops"},
            )
            .raise_for_status()
            .json()["data"]
        )
        bookmarks_warmup.sync_bookmarks_to_chromium_profile(
            profile_dir, client.get("/api/v1/bookmarks").raise_for_status().json()["data"]
        )
        tree_3 = json.loads(bm_file.read_text(encoding="utf-8"))
        bar_3 = tree_3["roots"]["bookmark_bar"]["children"]
        work_demoted = next(c for c in bar_3 if c["name"] == "Work")
        assert "moltskin_managed" not in (work_demoted.get("meta_info") or {})
        assert [c["id"] for c in work_demoted["children"]] == ["92", "93", "96"]
        assert any(c["name"] == "Ops" for c in bar_3)

        # Removing `Ops` (which holds no personal items) drops `Ops`, and re-adding a managed bookmark
        # to `Work` merges cleanly without creating duplicate `Work` folders or GUID collisions.
        client.delete(f"/api/v1/bookmarks/{ops_bm['id']}").raise_for_status()
        client.post(
            "/api/v1/bookmarks",
            json={"title": "Team Wiki", "url": "https://team.example/wiki", "folder": "Work"},
        ).raise_for_status()
        bookmarks_warmup.sync_bookmarks_to_chromium_profile(
            profile_dir, client.get("/api/v1/bookmarks").raise_for_status().json()["data"]
        )
        tree_4 = json.loads(bm_file.read_text(encoding="utf-8"))
        bar_4 = tree_4["roots"]["bookmark_bar"]["children"]
        assert all(c["name"] != "Ops" for c in bar_4)
        work_folders = [c for c in bar_4 if c["name"] == "Work"]
        assert len(work_folders) == 1
        assert [c["name"] for c in work_folders[0]["children"]] == [
            "Team Wiki",
            "Work Personal 1",
            "Drafts",
            "Work Personal 2",
        ]
        guids_4, ids_4 = _collect_guids_and_ids(bar_4)
        assert len(guids_4) == len(set(guids_4))
        assert len(ids_4) == len(set(ids_4))


def test_sync_bookmarks_preserves_moved_demoted_folder_when_sharing_resumes(tmp_path):
    path = tmp_path / "Default" / "Bookmarks"
    work = {"id": "team", "title": "Team", "url": "https://team.example/", "folder": "Work"}
    ops = {"id": "ops", "title": "Ops", "url": "https://ops.example/", "folder": "Ops"}
    mine = {
        "type": "url",
        "name": "Mine",
        "url": "https://mine.example/",
        "id": "91",
        "guid": "00000000-0000-4000-8000-000000000091",
        "meta_info": {"tag": "keep"},
    }

    def sync(*bookmarks):
        bookmarks_warmup.sync_bookmarks_to_chromium_profile(tmp_path, list(bookmarks))
        return json.loads(path.read_text(encoding="utf-8"))

    data = sync(work, ops)
    folder = next(c for c in data["roots"]["bookmark_bar"]["children"] if c["name"] == "Work")
    managed_guid = folder["guid"]
    folder["children"].append(mine)
    path.write_text(json.dumps(data), encoding="utf-8")

    # Work becomes personal. The user then moves it under Archive in Chromium.
    data = sync(ops)
    bar = data["roots"]["bookmark_bar"]["children"]
    demoted = next(c for c in bar if c["name"] == "Work")
    bar.remove(demoted)
    assert demoted["children"] == [mine]
    assert "moltskin_managed" not in demoted.get("meta_info", {})
    archive = {
        "type": "folder",
        "name": "Archive",
        "children": [demoted],
        "id": "110",
        "guid": "00000000-0000-4000-8000-000000000110",
    }
    bar.append(archive)
    path.write_text(json.dumps(data), encoding="utf-8")

    restored = dict(work, id="new-team")
    moved_guid = None
    for _ in range(2):
        bar = sync(restored, ops)["roots"]["bookmark_bar"]["children"]
        assert sorted(c["name"] for c in bar) == ["Archive", "Ops", "Work"]
        shared = next(c for c in bar if c["name"] == "Work")
        assert shared["guid"] == managed_guid
        assert [entry["url"] for entry in shared["children"]] == [work["url"]]
        personal = next(c for c in bar if c["name"] == "Archive")
        assert len(personal["children"]) == 1
        moved = personal["children"][0]
        if moved_guid is None:
            moved_guid = moved["guid"]
            assert moved_guid and moved_guid != managed_guid
        assert moved["id"] != shared["id"]
        assert personal == dict(archive, children=[dict(demoted, guid=moved_guid)])


def test_window_arrangement_bounds_layouts():
    grid = window_manager.compute_window_bounds(4, layout="grid", screen_width=1600, screen_height=900, gap=10)
    assert len(grid) == 4
    assert grid[0]["left"] < grid[1]["left"]
    assert grid[0]["top"] == grid[1]["top"]
    assert grid[2]["top"] > grid[0]["top"]

    horiz = window_manager.compute_window_bounds(3, layout="horizontal", screen_width=1800, screen_height=900)
    assert len(horiz) == 3
    assert horiz[0]["top"] == horiz[1]["top"] == horiz[2]["top"]
    assert horiz[0]["left"] < horiz[1]["left"] < horiz[2]["left"]

    cascade = window_manager.compute_window_bounds(3, layout="cascade", screen_width=1600, screen_height=900)
    assert len(cascade) == 3
    assert cascade[0]["left"] < cascade[1]["left"] < cascade[2]["left"]
    assert cascade[0]["top"] < cascade[1]["top"] < cascade[2]["top"]


@pytest.mark.skipif(not _native_social_ready(), reason="Native Moltskin Chromium social test disabled")
def test_native_social_media_uach_codecs_and_stealth_0033(data_dir):
    captured_headers: dict[str, dict[str, str]] = {}

    class SocialProbeHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            return

        def _send_ch_headers(self) -> None:
            self.send_header(
                "Accept-CH",
                "Sec-CH-UA, Sec-CH-UA-Mobile, Sec-CH-UA-Platform, Sec-CH-UA-Platform-Version, "
                "Sec-CH-UA-Arch, Sec-CH-UA-Bitness, Sec-CH-UA-Full-Version-List",
            )
            self.send_header(
                "Critical-CH",
                "Sec-CH-UA-Platform, Sec-CH-UA-Platform-Version, Sec-CH-UA-Arch, Sec-CH-UA-Bitness",
            )

        def do_GET(self) -> None:  # noqa: N802
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            if self.path.startswith("/subresource"):
                captured_headers["subresource"] = hdrs
                self.send_response(200)
                self._send_ch_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(hdrs).encode("utf-8"))
                return

            captured_headers["nav"] = hdrs
            self.send_response(200)
            self._send_ch_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html = """<!doctype html>
<html><body>
<script>
window.__socialProbe = (async () => {
  const sub = await fetch('/subresource').then(r => r.json());
  const he = navigator.userAgentData
    ? await navigator.userAgentData.getHighEntropyValues([
        'architecture', 'bitness', 'platform', 'platformVersion', 'fullVersionList', 'model'
      ])
    : null;
  const v = document.createElement('video');
  const a = document.createElement('audio');
  return {
    ua: navigator.userAgent,
    platform: navigator.platform,
    webdriver: navigator.webdriver,
    he,
    subHeaders: sub,
    codecs: {
      h264: v.canPlayType('video/mp4; codecs="avc1.42E01E"'),
      vp9: v.canPlayType('video/webm; codecs="vp9"'),
      av1: v.canPlayType('video/mp4; codecs="av01.0.05M.08"'),
      aac: a.canPlayType('audio/mp4; codecs="mp4a.40.2"'),
    }
  };
})();
</script>
</body></html>"""
            self.wfile.write(html.encode("utf-8"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), SocialProbeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
            # Generate a Windows cross-OS preset (populates BOTH chromium_platform AND chromium_user_agent!)
            preset = (
                client.post("/api/v1/chromium/fingerprint-preset", json={"os_family": "windows", "seed": 33})
                .raise_for_status()
                .json()["data"]
            )
            assert preset["chromium_platform"].startswith("windows:")
            assert "Windows NT 10.0" in preset["chromium_user_agent"]

            prof = (
                client.post(
                    "/api/v1/profiles",
                    json={
                        "name": "X Windows Stealth Probe",
                        "headless": True,
                        "chromium_platform": preset["chromium_platform"],
                        "chromium_user_agent": preset["chromium_user_agent"],
                        "chromium_webgl": preset["chromium_webgl"],
                        "chromium_screen": preset["chromium_screen"],
                        "browser_window_size": preset["browser_window_size"],
                        "chromium_hardware_concurrency": preset["chromium_hardware_concurrency"],
                        "chromium_device_memory": preset["chromium_device_memory"],
                    },
                )
                .raise_for_status()
                .json()["data"]
            )
            pid = prof["id"]
            try:
                client.post(f"/api/v1/profiles/{pid}/launch").raise_for_status()
                client.post(
                    f"/api/v1/profiles/{pid}/pages/navigate",
                    json={"url": f"http://127.0.0.1:{port}/", "wait_until": "load"},
                ).raise_for_status()
                probe = (
                    client.post(
                        f"/api/v1/profiles/{pid}/pages/evaluate",
                        json={"expression": "window.__socialProbe", "await_promise": True},
                    )
                    .raise_for_status()
                    .json()["data"]["result"]
                )

                # 1. No HeadlessChrome leak in JS or HTTP User-Agent
                assert "HeadlessChrome" not in probe["ua"]
                assert "Windows NT 10.0; Win64; x64" in probe["ua"]
                assert probe["webdriver"] is False
                assert probe["platform"] == "Win32"

                # 2. Patch 0033 verification: High-entropy UA-CH headers + JS userAgentData NOT blanked by --user-agent!
                sub_h = probe["subHeaders"]
                assert "HeadlessChrome" not in sub_h.get("user-agent", "")
                assert sub_h.get("sec-ch-ua-platform") == '"Windows"'
                assert sub_h.get("sec-ch-ua-arch") == '"x86"'
                assert sub_h.get("sec-ch-ua-bitness") == '"64"'
                expected_win_ver = preset["chromium_platform"].split(":")[1]
                assert expected_win_ver in ("10.0.0", "13.0.0", "14.0.0", "15.0.0", "19.0.0")
                assert sub_h.get("sec-ch-ua-platform-version") == f'"{expected_win_ver}"'
                assert "Google Chrome" in sub_h.get("sec-ch-ua-full-version-list", "")

                assert probe["he"]["platform"] == "Windows"
                assert probe["he"]["platformVersion"] == expected_win_ver
                assert probe["he"]["architecture"] == "x86"
                assert probe["he"]["bitness"] == "64"
                assert any(b["brand"] == "Google Chrome" for b in probe["he"]["fullVersionList"])

                # 3. Proprietary social media video/audio codecs enabled natively
                assert probe["codecs"]["h264"] == "probably"
                assert probe["codecs"]["aac"] == "probably"
                assert probe["codecs"]["vp9"] == "probably"
            finally:
                client.post(f"/api/v1/profiles/{pid}/stop")
    finally:
        server.shutdown()


@pytest.mark.skipif(not _native_social_ready(), reason="Native Moltskin Chromium social test disabled")
def test_native_biometric_autofill_paste_as_human_synchronizer_and_warmup(data_dir):
    class SocialAppHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/warmup"):
                self.send_response(200)
                self.send_header("Set-Cookie", "moltskin_warm=1; Path=/")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                body = (
                    "<!doctype html><html><body style='height:2600px'>"
                    "<h1>Warmup Feed</h1><a href='/warmup-2'>Trending Topic</a>"
                    "</body></html>"
                )
                self.wfile.write(body.encode("utf-8"))
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html = """<!doctype html>
<html><body style="padding:32px;font-family:sans-serif">
  <form id="auth-form" onsubmit="event.preventDefault(); window.__submitted = true;">
    <input id="login-user" name="username" type="text" placeholder="Username or email" style="display:block;width:260px;height:36px;margin-bottom:12px" />
    <input id="login-pass" name="password" type="password" placeholder="Password" style="display:block;width:260px;height:36px;margin-bottom:12px" />
    <input id="otp-code" name="totp" autocomplete="one-time-code" placeholder="6-digit 2FA code" style="display:block;width:260px;height:36px;margin-bottom:12px" />
  </form>
  <textarea id="post-box" placeholder="What is happening?!" style="display:block;width:360px;height:90px"></textarea>
  <script>
    window.__pasteEvents = 0;
    window.__keyDownEvents = 0;
    document.addEventListener('paste', () => { window.__pasteEvents++; }, true);
    document.addEventListener('keydown', (e) => { if (e.isTrusted) window.__keyDownEvents++; }, true);
  </script>
</body></html>"""
            self.wfile.write(html.encode("utf-8"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), SocialAppHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
            client.post(
                "/api/v1/bookmarks",
                json={"title": "Creator Portal", "url": "https://creator.example.com/", "folder": "运营工具"},
            ).raise_for_status()

            prof_a = (
                client.post(
                    "/api/v1/profiles",
                    json={
                        "name": "Social Matrix A",
                        "headless": True,
                        "social_platform": "x",
                        "account_username": "matrix_alpha",
                        "account_password": "AlphaPass!99",
                        "totp_secret": "JBSWY3DPEHPK3PXP",
                    },
                )
                .raise_for_status()
                .json()["data"]
            )
            prof_b = (
                client.post(
                    "/api/v1/profiles",
                    json={"name": "Social Matrix B", "headless": True, "social_platform": "x"},
                )
                .raise_for_status()
                .json()["data"]
            )
            pid_a, pid_b = prof_a["id"], prof_b["id"]

            try:
                client.post(f"/api/v1/profiles/{pid_a}/launch").raise_for_status()
                client.post(f"/api/v1/profiles/{pid_b}/launch").raise_for_status()

                # Verify launcher injected shared bookmarks into Chromium's Default/Bookmarks
                bm_file = Path(prof_a["user_data_dir"]) / "Default" / "Bookmarks"
                assert bm_file.is_file()
                assert "Creator Portal" in bm_file.read_text(encoding="utf-8")

                app_url = f"http://127.0.0.1:{port}/login"
                client.post(f"/api/v1/profiles/{pid_a}/pages/navigate", json={"url": app_url}).raise_for_status()
                client.post(f"/api/v1/profiles/{pid_b}/pages/navigate", json={"url": app_url}).raise_for_status()

                # 1. Biometric 1-click autofill (username + password + live 6-digit TOTP)
                # Explicit platform selection must obey the same origin check.
                for hint in ({}, {"platform": "x"}):
                    blocked_af = client.post(f"/api/v1/profiles/{pid_a}/autofill", json=hint)
                    assert blocked_af.status_code == 422
                    assert blocked_af.json()["error"]["code"] == "NO_MATCHING_SITE_CREDENTIAL"
                from moltskin.services.core import vault
                vault.create_item(
                    title="Loopback fixture", profile_id=pid_a, site_url=app_url, username="matrix_alpha",
                    password="test-only", totp_secret="JBSWY3DPEHPK3PXP",
                )

                af = (
                    client.post(
                        f"/api/v1/profiles/{pid_a}/autofill",
                        json={"submit": False, "speed": 2.2},
                    )
                    .raise_for_status()
                    .json()["data"]
                )
                assert set(af["filled_fields"]) == {"username", "password", "totp"}

                state_a = (
                    client.post(
                        f"/api/v1/profiles/{pid_a}/pages/evaluate",
                        json={
                            "expression": """({
                              u: document.querySelector('#login-user').value,
                              p: document.querySelector('#login-pass').value,
                              otp: document.querySelector('#otp-code').value,
                              keys: window.__keyDownEvents,
                              pastes: window.__pasteEvents
                            })"""
                        },
                    )
                    .raise_for_status()
                    .json()["data"]["result"]
                )
                assert state_a["u"] == "matrix_alpha"
                assert state_a["p"] == "test-only"
                assert len(state_a["otp"]) == 6 and state_a["otp"].isdigit()
                assert state_a["keys"] >= 10
                assert state_a["pastes"] == 0

                # 2. Paste-as-Human typing (ASCII + CJK with zero DOM paste events)
                client.post(
                    f"/api/v1/profiles/{pid_a}/paste-human",
                    json={"selector": "#post-box", "text": "Hello 社媒!", "clear": True, "speed": 2.2},
                ).raise_for_status()
                post_check = (
                    client.post(
                        f"/api/v1/profiles/{pid_a}/pages/evaluate",
                        json={
                            "expression": "({val: document.querySelector('#post-box').value, pastes: window.__pasteEvents})"
                        },
                    )
                    .raise_for_status()
                    .json()["data"]["result"]
                )
                assert post_check["val"] == "Hello 社媒!"
                assert post_check["pastes"] == 0

                # 3. Multi-window Synchronizer broadcast (`paste_unique` distinct copy per account)
                bcast = (
                    client.post(
                        "/api/v1/synchronizer/broadcast",
                        json={
                            "action": "paste_unique",
                            "profile_ids": [pid_a, pid_b],
                            "selector": "#post-box",
                            "clear": True,
                            "texts_per_window": ["Unique Tweet #A", "Unique Tweet #B"],
                            "speed": 2.4,
                        },
                    )
                    .raise_for_status()
                    .json()["data"]
                )
                assert bcast["ok"] == 2
                val_a = (
                    client.post(
                        f"/api/v1/profiles/{pid_a}/pages/evaluate",
                        json={"expression": "document.querySelector('#post-box').value"},
                    )
                    .raise_for_status()
                    .json()["data"]["result"]
                )
                val_b = (
                    client.post(
                        f"/api/v1/profiles/{pid_b}/pages/evaluate",
                        json={"expression": "document.querySelector('#post-box').value"},
                    )
                    .raise_for_status()
                    .json()["data"]["result"]
                )
                assert val_a == "Unique Tweet #A"
                assert val_b == "Unique Tweet #B"

                # 4. Cookie Robot Warm-Up (`POST /profiles/{id}/warmup`)
                warm = (
                    client.post(
                        f"/api/v1/profiles/{pid_b}/warmup",
                        json={
                            "urls": [f"http://127.0.0.1:{port}/warmup", f"http://127.0.0.1:{port}/warmup?page=2"],
                            "dwell_seconds": 0.35,
                            "scroll_rounds": 1,
                        },
                    )
                    .raise_for_status()
                    .json()["data"]
                )
                assert warm["visited_total"] == 2
                assert warm["succeeded"] == 2
                refreshed_b = client.get(f"/api/v1/profiles/{pid_b}").raise_for_status().json()["data"]
                assert refreshed_b["cookie_robot_warmed_at"] is not None
            finally:
                client.post(f"/api/v1/profiles/{pid_a}/stop")
                client.post(f"/api/v1/profiles/{pid_b}/stop")
    finally:
        server.shutdown()


def test_multi_social_platform_selection_and_agent_filter(data_dir):
    from moltskin.services.core import agent as side_agent

    assert social_accounts.normalize_platform(["twitter", "fb", "ig", "x"]) == "x,facebook,instagram"
    assert social_accounts.parse_platforms("x, tiktok, facebook") == ["x", "tiktok", "facebook"]

    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        created = (
            client.post(
                "/api/v1/profiles",
                json={
                    "name": "北美跨平台人设 #01",
                    "social_platforms": ["x", "facebook", "instagram"],
                    "account_username": "@us_creator_hub",
                },
            )
            .raise_for_status()
            .json()["data"]
        )
        assert created["social_platform"] == "x,facebook,instagram"
        assert created["social_platforms"] == ["x", "facebook", "instagram"]

        # Patch via comma-separated string
        updated = (
            client.patch(
                f"/api/v1/profiles/{created['id']}",
                json={"social_platform": "tiktok, youtube, x"},
            )
            .raise_for_status()
            .json()["data"]
        )
        assert updated["social_platform"] == "tiktok,youtube,x"
        assert updated["social_platforms"] == ["tiktok", "youtube", "x"]

        # Agent list_profiles matches any of the profile's selected platforms
        yt_hits = side_agent.execute_agent_tool("list_profiles", {"platform": "youtube"})["result"]["profiles"]
        assert any(p["id"] == created["id"] for p in yt_hits)
        x_hits = side_agent.execute_agent_tool("list_profiles", {"platform": "x"})["result"]["profiles"]
        assert any(p["id"] == created["id"] for p in x_hits)


def test_multi_platform_independent_credentials_and_domain_routing(data_dir):
    from moltskin.services.core import vault as secret_vault

    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        prof = (
            client.post(
                "/api/v1/profiles",
                json={
                    "name": "X + Walmart 双栖窗口",
                    "social_platforms": ["x", "walmart"],
                    "platform_credentials": [
                        {"platform": "x", "username": "@x_brand", "password": "x-secret-password"},
                    ],
                },
            )
            .raise_for_status()
            .json()["data"]
        )
        # Only 1 of 2 platforms has a password -> missing_password_platforms == ["walmart"]
        assert prof["has_account_password"] is False
        assert prof["missing_password_platforms"] == ["walmart"]
        assert prof["platform_accounts"]["x"]["has_password"] is True
        assert prof["platform_accounts"]["walmart"]["has_password"] is False

        # Save Walmart's independent password + TOTP without overwriting X's saved password
        patched = (
            client.patch(
                f"/api/v1/profiles/{prof['id']}",
                json={
                    "platform_credentials": [
                        {"platform": "x", "username": "@x_brand"},
                        {
                            "platform": "walmart",
                            "username": "seller@brand.com",
                            "password": "walmart-seller-secret",
                            "totp_secret": "JBSWY3DPEHPK3PXP",
                        },
                    ],
                },
            )
            .raise_for_status()
            .json()["data"]
        )
        assert patched["has_account_password"] is True
        assert patched["missing_password_platforms"] == []
        assert patched["has_totp"] is True

        # Per-platform TOTP endpoint resolves Walmart's TOTP secret
        w_totp = client.get(f"/api/v1/profiles/{prof['id']}/totp?platform=walmart").raise_for_status().json()["data"]
        assert len(w_totp["code"]) == 6

        # Domain matcher & decrypted credentials map stay strictly isolated per platform
        assert social_accounts.match_platform_for_url("https://x.com/i/flow/login") == "x"
        assert social_accounts.match_platform_for_url("https://seller.walmart.com/login") == "walmart"
        _, plat_map = secret_vault.resolve_profile_credentials_map(prof["id"])
        assert plat_map["x"][:2] == ("@x_brand", "x-secret-password")
        assert plat_map["walmart"][:2] == ("seller@brand.com", "walmart-seller-secret")

