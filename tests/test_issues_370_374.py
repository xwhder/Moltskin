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


def _encode_masked_ws_frame(opcode: int, payload: bytes, *, fin: bool = True) -> bytes:
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    mask = b"\x12\x34\x56\x78"
    n = len(payload)
    if n < 126:
        header = bytes([b0, 0x80 | n])
    elif n < 65536:
        header = bytes([b0, 0x80 | 126]) + n.to_bytes(2, "big")
    else:
        header = bytes([b0, 0x80 | 127]) + n.to_bytes(8, "big")
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return header + mask + masked


def _decode_server_ws_frames(raw: bytes) -> list[tuple[int, bytes]]:
    frames: list[tuple[int, bytes]] = []
    pos = 0
    while pos + 2 <= len(raw):
        opcode = raw[pos] & 0x0F
        length = raw[pos + 1] & 0x7F
        pos += 2
        if length == 126:
            if pos + 2 > len(raw):
                break
            length = int.from_bytes(raw[pos : pos + 2], "big")
            pos += 2
        elif length == 127:
            if pos + 8 > len(raw):
                break
            length = int.from_bytes(raw[pos : pos + 8], "big")
            pos += 8
        if pos + length > len(raw):
            break
        frames.append((opcode, raw[pos : pos + length]))
        pos += length
    return frames


def _tcp_socketpair() -> tuple[socket.socket, socket.socket]:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        cli = socket.create_connection(listener.getsockname(), timeout=2.0)
        srv, _ = listener.accept()
        return srv, cli
    finally:
        listener.close()


def test_ws_server_concurrent_streaming_does_not_race_recv_timeout_or_spam_pings(
    monkeypatch: pytest.MonkeyPatch,
):
    """Broadcaster _send_raw() must not mutate socket timeout, spam pings, or drop split frames."""
    import time

    monkeypatch.setattr(ws_server, "WS_PING_INTERVAL_SEC", 0.35)
    monkeypatch.setattr(ws_server, "WS_IDLE_TIMEOUT_SEC", 1.5)
    monkeypatch.setattr(ws_server, "WS_SEND_TIMEOUT_SEC", 0.05)

    srv_sock, cli_sock = _tcp_socketpair()
    ws_conn = ws_server._ServerWebSocketConn(srv_sock)
    received_texts: list[str | None] = []
    stop_stream = threading.Event()
    stream_errors: list[Exception] = []

    def _reader() -> None:
        try:
            received_texts.append(ws_conn.recv_text())
        except Exception as exc:  # noqa: BLE001
            stream_errors.append(exc)

    def _broadcaster() -> None:
        seq = 0
        while not stop_stream.is_set():
            seq += 1
            try:
                ws_conn.send_binary_frame({"seq": seq, "w": 800, "h": 600}, b"\xff\xd8" + b"x" * 256)
            except Exception as exc:  # noqa: BLE001
                stream_errors.append(exc)
                break
            time.sleep(0.01)

    reader_t = threading.Thread(target=_reader, daemon=True)
    stream_t = threading.Thread(target=_broadcaster, daemon=True)
    reader_t.start()
    stream_t.start()

    client_rx = bytearray()
    cli_sock.settimeout(0.02)
    try:
        # Send first byte of a client text frame while broadcaster is streaming at ~100 fps
        # with WS_SEND_TIMEOUT_SEC=0.05 (< WS_PING_INTERVAL_SEC=0.35). With the old shared
        # settimeout() bug, _send_raw() would shorten recv() to 0.05s and immediately drop
        # the connection on the partial header or spam pings every 0.05s.
        frame = _encode_masked_ws_frame(0x1, b'{"type":"ping"}')
        cli_sock.sendall(frame[:1])
        t_end = time.monotonic() + 0.18
        while time.monotonic() < t_end:
            try:
                chunk = cli_sock.recv(65536)
                if chunk:
                    client_rx.extend(chunk)
            except TimeoutError:
                pass
        # Finish sending the rest of the split frame well within WS_PING_INTERVAL_SEC
        cli_sock.sendall(frame[1:])
        reader_t.join(timeout=2.0)
        assert not reader_t.is_alive()
    finally:
        stop_stream.set()
        stream_t.join(timeout=2.0)
        ws_conn.close()
        cli_sock.close()

    assert not stream_errors, f"unexpected concurrent errors: {stream_errors}"
    assert received_texts == ['{"type":"ping"}']
    frames = _decode_server_ws_frames(bytes(client_rx))
    binary_frames = [f for f in frames if f[0] == 0x2]
    ping_frames = [f for f in frames if f[0] == 0x9]
    assert len(binary_frames) >= 5, "expected continuous screencast binary frames"
    assert len(ping_frames) == 0, f"expected zero premature ping frames before WS_PING_INTERVAL_SEC, got {len(ping_frames)}"


def test_ws_server_stalled_half_frame_still_times_out(monkeypatch: pytest.MonkeyPatch):
    """A genuinely stalled partial WebSocket frame must still disconnect cleanly."""
    monkeypatch.setattr(ws_server, "WS_PING_INTERVAL_SEC", 0.06)
    monkeypatch.setattr(ws_server, "WS_IDLE_TIMEOUT_SEC", 0.5)

    srv_sock, cli_sock = _tcp_socketpair()
    ws_conn = ws_server._ServerWebSocketConn(srv_sock)
    try:
        cli_sock.sendall(b"\x81")  # 1-byte truncated header, never completed
        assert ws_conn.recv_text() is None
    finally:
        ws_conn.close()
        cli_sock.close()
