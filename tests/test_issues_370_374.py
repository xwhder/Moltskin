"""Regression tests for Issues #371, #372, and #374."""

from __future__ import annotations

from pathlib import Path
import socket
import threading

import pytest

from moltskin._chromium import native as chromium_native
from moltskin.services.core import cdp, kernel_manager, live_view
from moltskin.services.core.cdp_ops import input_ops, runner
from moltskin.services.core.live_view import ws_server


class _BaseFakeCdpSession:
    def __init__(self, profile_dir: Path):
        self.profile_dir = profile_dir
        self.events: list[tuple[str, dict]] = []

    def attach_page(self, target_id="", activate=False):
        return ("sid_1", {"target_id": "tab_1", "url": "https://example.com"})

    def page_targets(self):
        return [{"target_id": "tab_1", "url": "https://example.com"}]

    def watch_input_dialogs(self, sid, action=None, prompt_text=""):
        return type("_Dialogs", (), {"handled": []})()

    def eval_isolated(self, sid, expr, await_promise=True):
        return {"w": 1280, "h": 800, "dpr": 1.0}

    def send_async(self, method, params=None, session_id=None):
        self.events.append((method, dict(params or {})))
        return None


@pytest.mark.parametrize("humanized", [False, True])
def test_issue372_dispatch_click_op_releases_mouse_button_on_error(tmp_path: Path, humanized: bool):
    class _FailOnReleaseSession(_BaseFakeCdpSession):
        def __init__(self, d: Path):
            super().__init__(d)
            self._failed_once = False

        def call(self, method, params=None, session_id=None):
            p = dict(params or {})
            self.events.append((method, p))
            if method == "Input.dispatchMouseEvent" and p.get("type") == "mouseReleased" and not self._failed_once:
                self._failed_once = True
                raise RuntimeError("boom during release")
            return {}

    sess = _FailOnReleaseSession(tmp_path)
    with pytest.raises(RuntimeError, match="boom during release"):
        runner.run_sync(
            sess,
            input_ops.dispatch_click_op("sid_1", "tab_1", 100.0, 120.0, humanized=humanized, speed=4.0),
        )
    releases = [
        p for m, p in sess.events if m == "Input.dispatchMouseEvent" and p.get("type") == "mouseReleased"
    ]
    assert len(releases) == 2
    assert releases[-1]["buttons"] == 0
    assert releases[-1]["button"] == "left"


def test_issue372_dispatch_typing_plan_op_releases_shift_on_error(tmp_path: Path):
    class _FailOnCharKeySession(_BaseFakeCdpSession):
        def call(self, method, params=None, session_id=None):
            p = dict(params or {})
            self.events.append((method, p))
            if method == "Input.dispatchKeyEvent" and p.get("type") == "keyDown" and p.get("key") == "A":
                raise RuntimeError("boom mid-shift")
            return {}

    sess = _FailOnCharKeySession(tmp_path)
    with pytest.raises(RuntimeError, match="boom mid-shift"):
        runner.run_sync(sess, input_ops.dispatch_typing_plan_op("sid_1", "A", speed=4.0))

    key_events = [p for m, p in sess.events if m == "Input.dispatchKeyEvent"]
    assert any(e.get("type") == "rawKeyDown" and e.get("key") == "Shift" for e in key_events)
    assert key_events[-1]["type"] == "keyUp"
    assert key_events[-1]["key"] == "Shift"
    assert key_events[-1]["modifiers"] == 0


def test_issue371_atomic_swap_directory_and_native_skips_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kdir = tmp_path / "kernels"
    target = kdir / "159.0.8154.113"
    stage = kdir / ".staging-159.0.8154.113-test"
    target.mkdir(parents=True)
    (target / "ver.txt").write_text("old", encoding="utf-8")
    stage.mkdir(parents=True)
    (stage / "ver.txt").write_text("new", encoding="utf-8")

    kernel_manager._atomic_swap_directory(stage, target)
    assert (target / "ver.txt").read_text(encoding="utf-8") == "new"
    assert not stage.exists()
    assert not list(kdir.glob(".backup-*"))

    # Rollback preserves existing directory if replacement stage is missing
    with pytest.raises(OSError):
        kernel_manager._atomic_swap_directory(kdir / ".staging-missing", target)
    assert (target / "ver.txt").read_text(encoding="utf-8") == "new"

    # build_catalog() ignores .staging-* and .backup-* directories
    probed: list[Path] = []
    (kdir / ".staging-159.0.8154.113-abc" / "Browser").mkdir(parents=True)
    (kdir / ".staging-159.0.8154.113-abc" / "Browser" / "chrome.exe").write_bytes(b"fake")
    (kdir / ".backup-159.0.8154.113-abc" / "Browser").mkdir(parents=True)
    (kdir / ".backup-159.0.8154.113-abc" / "Browser" / "chrome.exe").write_bytes(b"fake")
    monkeypatch.setattr(chromium_native, "default_binary", lambda: tmp_path / "none")
    monkeypatch.setattr(chromium_native, "probe_capabilities", lambda p: probed.append(Path(p)) or (Path(p), "159.0.8154.113", frozenset({chromium_native.CAPABILITY})))
    from moltskin.services.core import config as core_config

    monkeypatch.setattr(core_config, "DATA_DIR", tmp_path)
    chromium_native.build_catalog()
    assert not any(any(part.startswith((".staging-", ".backup-")) for part in p.parts) for p in probed)


def _raw_ws_upgrade(port: int, path: str, *, origin: str | None = None) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3.0) as sock:
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: 127.0.0.1:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version: 13",
        ]
        if origin is not None:
            lines.append(f"Origin: {origin}")
        lines.extend(["", ""])
        sock.sendall("\r\n".join(lines).encode("latin-1"))
        return sock.recv(4096)


def test_issue374_ws_server_origin_idle_ping_and_connection_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    removed = threading.Event()

    class _MockRelay:
        is_alive = True
        target_id = "tab_sec"

        def touch(self):
            pass

        def snapshot_state(self):
            return {"target_id": "tab_sec", "url": "https://example.com", "title": "Ex", "viewport": {"width": 800, "height": 600}, "tabs": []}

        def add_ws_client(self, client):
            client.send_json({"type": "meta", **self.snapshot_state()})

        def remove_ws_client(self, client):
            client.close()
            removed.set()

        def close(self):
            self.is_alive = False

    monkeypatch.setattr(ws_server, "MAX_WS_CONNECTIONS", 1)
    monkeypatch.setattr(ws_server, "WS_PING_INTERVAL_SEC", 0.08)
    monkeypatch.setattr(ws_server, "WS_IDLE_TIMEOUT_SEC", 0.25)

    mgr = live_view.LiveViewportManager()
    relay = _MockRelay()
    monkeypatch.setattr(mgr, "get_or_create", lambda *_a, **_kw: relay)
    mgr._relays["pf_sec_1"] = relay
    sess = mgr.create_ws_session("pf_sec_1", tmp_path)
    host_port, ws_path = sess["ws_url"][5:].split("/", 1)
    port = int(host_port.split(":")[1])
    path_str = "/" + ws_path

    # 1. Cross-site Origin rejected with 403
    bad_resp = _raw_ws_upgrade(port, path_str, origin="https://evil.example")
    assert bad_resp.startswith(b"HTTP/1.1 403")

    # 2. Loopback Origin accepted; silent client receives server ping and is disconnected on idle timeout
    with socket.create_connection(("127.0.0.1", port), timeout=3.0) as idle_sock:
        req_lines = [
            f"GET {path_str} HTTP/1.1",
            f"Host: 127.0.0.1:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
            "Sec-WebSocket-Version: 13",
            "Origin: http://127.0.0.1:8765",
            "",
            "",
        ]
        idle_sock.sendall("\r\n".join(req_lines).encode("latin-1"))
        buf = b""
        idle_sock.settimeout(2.0)
        while b"\r\n\r\n" not in buf:
            chunk = idle_sock.recv(4096)
            assert chunk
            buf += chunk
        assert buf.startswith(b"HTTP/1.1 101")
        # Drain frames (meta + ping) until the server drops the unresponsive client
        extra = buf.split(b"\r\n\r\n", 1)[1]
        while True:
            chunk = idle_sock.recv(4096)
            if not chunk:
                break
            extra += chunk
        assert b"\x89\x00" in extra, "expected RFC 6455 ping frame before idle disconnect"
        assert removed.wait(timeout=2.0), "idle unresponsive client should be disconnected and removed"

    # 3. Connection cap rejects second simultaneous socket with 503 and releases slot after close
    removed.clear()
    ws = cdp._LoopbackWebSocket(port, path_str, timeout=3.0)
    try:
        assert ws.recv_json()["type"] == "meta"
        overflow_resp = _raw_ws_upgrade(port, path_str, origin="http://127.0.0.1:8765")
        assert overflow_resp.startswith(b"HTTP/1.1 503")
    finally:
        ws.close()
        assert removed.wait(timeout=2.0)

    # Confirm semaphore slot was released and new client succeeds
    removed.clear()
    ws2 = cdp._LoopbackWebSocket(port, path_str, timeout=3.0)
    try:
        assert ws2.recv_json()["type"] == "meta"
    finally:
        ws2.close()
        mgr.stop("pf_sec_1")
