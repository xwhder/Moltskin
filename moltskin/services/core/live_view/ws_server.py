"""RFC 6455 loopback WebSocket connection and listener for live viewport streaming."""

from __future__ import annotations

import base64
import hashlib
import json
import select
import socket
import struct
import threading
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from .. import cdp, security

if TYPE_CHECKING:
    from .manager import LiveViewportManager

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_CONNECTIONS = 64
WS_PING_INTERVAL_SEC = 30.0
WS_IDLE_TIMEOUT_SEC = 75.0
WS_SEND_TIMEOUT_SEC = 1.5


def _wait_socket(sock: socket.socket, *, for_write: bool, timeout: float) -> bool:
    fd = sock.fileno()
    if fd < 0:
        raise OSError("socket closed")
    timeout = max(0.0, float(timeout))
    if hasattr(select, "poll"):
        poller = select.poll()
        poller.register(fd, select.POLLOUT if for_write else select.POLLIN)
        return bool(poller.poll(timeout * 1000.0))
    if for_write:
        _, ready, _ = select.select([], [sock], [], timeout)
    else:
        ready, _, _ = select.select([sock], [], [], timeout)
    return bool(ready)


def _normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme:
        return url
    if " " in url or "." not in url:
        return f"https://www.google.com/search?q={url}"
    return f"https://{url}"


class _ServerWebSocketConn:
    """Minimal RFC 6455 server-side WebSocket connection over loopback TCP."""

    def __init__(self, conn: socket.socket) -> None:
        self._sock = conn
        self._is_real_sock = isinstance(conn, socket.socket)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self._is_real_sock:
            # Keep real TCP sockets non-blocking and enforce independent read/write
            # deadlines via _wait_socket() so broadcaster sends never mutate the
            # shared socket timeout while recv_text() is reading.
            self._sock.setblocking(False)
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self._closed = False
        now = time.monotonic()
        self._last_rx = now
        self._last_ping = now

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass

    def _read_exact(self, n: int, *, timeout: float | None = None) -> bytes:
        deadline = None if timeout is None else time.monotonic() + max(0.0, float(timeout))
        while len(self._buf) < n:
            if self._closed:
                raise EOFError("client disconnected")
            if self._is_real_sock:
                try:
                    chunk = self._sock.recv(max(16384, n - len(self._buf)))
                except BlockingIOError:
                    if deadline is None:
                        _wait_socket(self._sock, for_write=False, timeout=1.0)
                        continue
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("WebSocket recv timed out") from None
                    _wait_socket(self._sock, for_write=False, timeout=min(remaining, 1.0))
                    continue
                except (ValueError, OSError):
                    if self._closed:
                        raise EOFError("client disconnected") from None
                    raise
            else:
                chunk = self._sock.recv(max(16384, n - len(self._buf)))
            if not chunk:
                raise EOFError("client disconnected")
            self._buf.extend(chunk)
            self._last_rx = time.monotonic()
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def recv_text(self) -> str | None:
        frag_buf: bytearray | None = None
        while not self._closed:
            now = time.monotonic()
            idle_rem = WS_IDLE_TIMEOUT_SEC - (now - self._last_rx)
            if idle_rem <= 0:
                return None
            if frag_buf is not None or self._buf:
                stalled_rem = WS_PING_INTERVAL_SEC - (now - self._last_rx)
                if stalled_rem <= 0:
                    return None
                header_wait = min(idle_rem, stalled_rem)
            else:
                ping_rem = WS_PING_INTERVAL_SEC - (now - self._last_ping)
                if ping_rem <= 0:
                    try:
                        self._send_raw(0x9, b"")
                    except OSError:
                        return None
                    self._last_ping = time.monotonic()
                    continue
                header_wait = min(idle_rem, ping_rem)
            try:
                b0, b1 = self._read_exact(2, timeout=header_wait)
            except TimeoutError:
                continue
            now = time.monotonic()
            self._last_rx = now
            self._last_ping = now
            body_timeout = max(0.05, min(WS_IDLE_TIMEOUT_SEC, WS_PING_INTERVAL_SEC))
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read_exact(2, timeout=body_timeout))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read_exact(8, timeout=body_timeout))
            if length > 4 * 1024 * 1024:
                raise ValueError("WebSocket frame too large")
            mask_key = self._read_exact(4, timeout=body_timeout) if masked else b""
            payload = bytearray(self._read_exact(length, timeout=body_timeout)) if length else bytearray()
            if masked:
                for i in range(length):
                    payload[i] ^= mask_key[i & 3]
            if opcode == 0x8:  # close
                return None
            if opcode == 0x9:  # ping
                self._send_raw(0xA, bytes(payload))
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x1:  # text
                if fin:
                    return payload.decode("utf-8", errors="replace")
                frag_buf = payload
                continue
            if opcode == 0x0 and frag_buf is not None:  # continuation
                if len(frag_buf) + len(payload) > 4 * 1024 * 1024:
                    raise ValueError("WebSocket fragmented message too large")
                frag_buf.extend(payload)
                if fin:
                    text = frag_buf.decode("utf-8", errors="replace")
                    frag_buf = None
                    return text
        return None

    def _send_raw(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            return
        n = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if n < 126:
            header.append(n)
        elif n < 65536:
            header.append(126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", n))
        frame = bytes(header) + payload
        with self._send_lock:
            if self._closed:
                return
            if not self._is_real_sock:
                self._sock.sendall(frame)
                return
            view = memoryview(frame)
            sent = 0
            deadline = time.monotonic() + WS_SEND_TIMEOUT_SEC
            while sent < len(view):
                if self._closed:
                    return
                try:
                    n_sent = self._sock.send(view[sent:])
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    try:
                        ready = remaining > 0 and _wait_socket(self._sock, for_write=True, timeout=remaining)
                    except ValueError:
                        raise OSError("socket closed") from None
                    if not ready:
                        raise TimeoutError("WebSocket send timed out") from None
                    continue
                if n_sent <= 0:
                    raise OSError("WebSocket send returned 0 bytes")
                sent += n_sent

    def send_json(self, data: dict[str, Any]) -> None:
        self._send_raw(0x1, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def send_binary_frame(self, meta: dict[str, Any], jpeg_bytes: bytes) -> None:
        meta_bytes = json.dumps(meta, ensure_ascii=False).encode("utf-8")
        packet = struct.pack("!I", len(meta_bytes)) + meta_bytes + jpeg_bytes
        self._send_raw(0x2, packet)


class _LoopbackWsServer:
    """Single background RFC 6455 WebSocket listener bound strictly to 127.0.0.1:0."""

    def __init__(self, manager: LiveViewportManager) -> None:
        self._manager = manager
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(32)
        self.port: int = self._sock.getsockname()[1]
        self._conn_slots = threading.BoundedSemaphore(MAX_WS_CONNECTIONS)
        self._thread = threading.Thread(target=self._accept_loop, name="live-ws-srv", daemon=True)
        self._thread.start()

    def _accept_loop(self) -> None:
        while True:
            try:
                conn, _addr = self._sock.accept()
            except OSError:
                break
            if not self._conn_slots.acquire(blocking=False):
                try:
                    conn.settimeout(0.2)
                    conn.sendall(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                    conn.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            try:
                threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()
            except Exception:  # noqa: BLE001
                self._conn_slots.release()
                try:
                    conn.close()
                except OSError:
                    pass

    def _handle_client(self, conn: socket.socket) -> None:
        try:
            self._serve_client(conn)
        finally:
            self._conn_slots.release()

    def _serve_client(self, conn: socket.socket) -> None:
        conn.settimeout(8.0)
        buf = bytearray()
        try:
            while b"\r\n\r\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    conn.close()
                    return
                buf.extend(chunk)
                if len(buf) > 32768:
                    conn.close()
                    return
            idx = buf.index(b"\r\n\r\n")
            head = bytes(buf[:idx]).decode("latin-1")
            lines = head.split("\r\n")
            req_line = lines[0].split(" ")
            if len(req_line) < 2:
                conn.close()
                return
            path = req_line[1]
            # Expected path: /ws/<token>
            parts = path.strip("/").split("/")
            ws_token = parts[1] if len(parts) >= 2 and parts[0] == "ws" else ""
            resolved = self._manager.resolve_ws_token_with_policy(ws_token)
            if resolved is None:
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                conn.close()
                return
            relay, allow_non_http = resolved
            if not relay.is_alive:
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                conn.close()
                return

            headers: dict[str, str] = {}
            for line in lines[1:]:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()
            origin = headers.get("origin", "")
            if origin and not security.is_allowed_origin(origin):
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                conn.close()
                return
            sec_key = headers.get("sec-websocket-key", "")
            if not sec_key:
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                conn.close()
                return

            accept = base64.b64encode(
                hashlib.sha1((sec_key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            )
            conn.sendall(resp.encode("latin-1"))
        except Exception:
            try:
                conn.close()
            except OSError:
                pass
            return

        ws_client = _ServerWebSocketConn(conn)
        leftover = bytes(buf[idx + 4 :])
        if leftover:
            ws_client._buf.extend(leftover)
        relay.add_ws_client(ws_client)
        try:
            while relay.is_alive:
                raw = ws_client.recv_text()
                if raw is None:
                    break
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                mtype = msg.get("type")
                if mtype == "input":
                    evs = msg.get("events")
                    if isinstance(evs, list) and evs:
                        relay.dispatch_events(evs)
                elif mtype == "control":
                    act = str(msg.get("action") or "")
                    if act:
                        try:
                            if not allow_non_http and act in ("navigate", "new_tab"):
                                raw_u = str(msg.get("url") or "").strip()
                                if raw_u and raw_u.lower() != "about:blank":
                                    sch = (urlparse(raw_u).scheme or "").lower()
                                    if sch and sch not in ("http", "https"):
                                        raise cdp.CDPError(
                                            "URL_SCHEME_BLOCKED",
                                            f"受限 token 不允许导航到 {sch}:// 协议",
                                            403,
                                        )
                            relay.control(act, msg)
                        except cdp.CDPError as exc:
                            ws_client.send_json({"type": "error", "message": exc.message})
                elif mtype == "ping":
                    ws_client.send_json({"type": "pong"})
        except Exception:
            pass
        finally:
            relay.remove_ws_client(ws_client)
