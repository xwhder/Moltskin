"""Loopback HTTP proxy that forwards to an authenticated upstream proxy.

Chromium cannot take proxy credentials on its command line without exposing
them. Each profile gets a private listener on 127.0.0.1; Chromium points at
that listener, and this process performs HTTP CONNECT or SOCKS5 authentication
upstream over an asyncio streaming event loop. A failed upstream connection is
returned to the browser as a 502 proxy error, never as a direct connection.
"""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import Future
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlsplit

import psutil

from . import proxy_settings, ssh_known_hosts
from .ssh_tunnel import SSH_IO_ERRORS, SshTunnelSession, wrap_stream_with_tls

BUFFER_SIZE = 64 * 1024
HEADER_LIMIT = 64 * 1024
CONNECT_TIMEOUT = 20.0
DIRECT_FALLBACK_TIMEOUT = 5.0
HEADER_TIMEOUT = 30.0
IDLE_TIMEOUT = 300.0
MAX_BRIDGE_CONNECTIONS = 128
_SYSTEM_PROXY_CACHE_TTL = 5.0
_BRIDGE_PREFER_RELAY_TTL = 120.0


def _connection_budget() -> int:
    # Two sockets per tunnel. Leave room for the panel, SQLite and listeners.
    try:
        limit = os.sysconf("SC_OPEN_MAX")
    except (AttributeError, ValueError, OSError):
        limit = -1
    return min(512, max(8, (limit - 64) // 2)) if limit > 0 else 512


MAX_TOTAL_CONNECTIONS = _connection_budget()
_connection_slots = threading.BoundedSemaphore(MAX_TOTAL_CONNECTIONS)


class ProxyBridgeError(RuntimeError):
    pass


class ProxyAuthError(ProxyBridgeError):
    pass


class _DirectUpstreamConnectError(ProxyBridgeError):
    pass


_SOCKS5_REPLY_LABELS: dict[int, str] = {
    1: "通用代理服务器错误",
    2: "规则禁止连接",
    3: "网络不可达",
    4: "主机不可达",
    5: "目标拒绝连接",
    6: "TTL 超时",
    7: "不支持的命令",
    8: "不支持的地址类型",
}


_ALLOWED_TCP_STATES = frozenset({
    psutil.CONN_ESTABLISHED,
    psutil.CONN_FIN_WAIT1,
    psutil.CONN_FIN_WAIT2,
    psutil.CONN_CLOSE_WAIT,
})


class _LocalClients:
    """Verify the connecting socket belongs to this browser, not just this host."""

    def __init__(self):
        self.owner = psutil.Process()
        self.network = None
        self._check: asyncio.Lock | None = None
        self._waiting = {}

    def _find_network_service(self) -> psutil.Process | None:
        if self.owner.pid == os.getpid():
            return None
        for child in self.owner.children(recursive=True):
            try:
                if "--utility-sub-type=network.mojom.NetworkService" in child.cmdline():
                    return child
            except psutil.Error:
                continue
        return None

    def _collect_peers(self, processes: list[psutil.Process | None]) -> set:
        peers: set = set()
        seen_pids: set[int] = set()
        for proc in processes:
            if proc is None or proc.pid in seen_pids:
                continue
            seen_pids.add(proc.pid)
            try:
                for c in proc.net_connections(kind="tcp4"):
                    if c.status in _ALLOWED_TCP_STATES and c.raddr:
                        peers.add((c.laddr, c.raddr))
            except (OSError, psutil.Error):
                continue
        return peers

    def _peers(self, *, refresh: bool = False) -> set:
        if not self.owner.is_running():
            return set()
        if self.owner.pid != os.getpid() and (refresh or not self.network or not self.network.is_running()):
            self.network = self._find_network_service()
        procs = [self.network, self.owner] if self.network else [self.owner]
        return self._collect_peers(procs)

    async def permits(self, writer: asyncio.StreamWriter) -> bool:
        pair = (writer.get_extra_info("peername"), writer.get_extra_info("sockname"))
        if not pair[0] or pair[0][0] != "127.0.0.1":
            return False
        if self._check is None:
            self._check = asyncio.Lock()
        # Coalesce bursts, but do not cache endpoints after a connection closes.
        self._waiting[pair] = None
        try:
            async with self._check:
                if self._waiting[pair] is None:
                    batch = list(self._waiting)
                    try:
                        peers = await asyncio.to_thread(self._peers)
                    except (OSError, psutil.Error):
                        peers = set()
                    if self.owner.pid != os.getpid() and any(key not in peers for key in batch):
                        try:
                            peers |= await asyncio.to_thread(self._peers, refresh=True)
                        except (OSError, psutil.Error):
                            pass
                    for key in batch:
                        if key in self._waiting and self._waiting[key] is None:
                            self._waiting[key] = key in peers
                return bool(self._waiting[pair])
        finally:
            self._waiting.pop(pair, None)


def _basic_auth(proxy: dict) -> str:
    username = proxy.get("username") or ""
    password = proxy.get("password") or ""
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Proxy-Authorization: Basic {token}\r\n"


def _set_nodelay(writer: asyncio.StreamWriter) -> None:
    sock = writer.get_extra_info("socket")
    if sock is not None:
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass


def _split_host_port(target: str, default_port: int) -> tuple[str, int]:
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port = int(rest[1:]) if rest.startswith(":") else default_port
        return host, port
    host, sep, port_text = target.rpartition(":")
    if sep and host:
        try:
            return host, int(port_text)
        except ValueError:
            pass
    return target, default_port


async def _close_writer(writer: asyncio.StreamWriter | None) -> None:
    if writer is None:
        return
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
    except (OSError, asyncio.TimeoutError, ssl.SSLError, *SSH_IO_ERRORS):
        pass


async def _read_http_head(reader: asyncio.StreamReader, timeout: float) -> tuple[str, dict[str, str]]:
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout)
    except asyncio.LimitOverrunError as exc:
        raise ProxyBridgeError("HTTP 头部超过大小限制") from exc
    except asyncio.IncompleteReadError as exc:
        raise ProxyBridgeError("连接在完整 HTTP 头部到达前关闭") from exc
    except asyncio.TimeoutError as exc:
        raise ProxyBridgeError("读取 HTTP 头部超时") from exc

    if len(raw) > HEADER_LIMIT:
        raise ProxyBridgeError("HTTP 头部超过大小限制")

    head = raw[:-4]
    lines = head.split(b"\r\n")
    first_line = lines[0].decode("latin-1")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        key, sep, value = line.partition(b":")
        if not sep:
            continue
        headers[key.decode("latin-1").strip().lower()] = value.decode("latin-1").strip()
    return first_line, headers


def _format_authority(host: str, port: int) -> str:
    clean = host.strip("[]")
    return f"[{clean}]:{port}" if ":" in clean else f"{clean}:{port}"


async def _socks5_handshake(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    proxy: dict,
    host: str,
    port: int,
    *,
    timeout: float = CONNECT_TIMEOUT,
    label: str = "SOCKS5 代理",
) -> None:
    try:
        async with asyncio.timeout(timeout):
            username = proxy.get("username") or ""
            password = proxy.get("password") or ""
            user_bytes = username.encode("utf-8")
            pass_bytes = password.encode("utf-8")
            methods = b"\x00\x02" if (username or password) else b"\x00"
            writer.write(b"\x05" + bytes([len(methods)]) + methods)
            await writer.drain()

            reply = await reader.readexactly(2)
            if reply[0] != 5:
                raise ProxyBridgeError(f"{label}握手失败")
            if reply[1] == 2:
                if len(user_bytes) > 255 or len(pass_bytes) > 255:
                    raise ProxyAuthError(f"{label}凭据过长")
                writer.write(
                    b"\x01" + bytes([len(user_bytes)]) + user_bytes
                    + bytes([len(pass_bytes)]) + pass_bytes
                )
                await writer.drain()
                auth_reply = await reader.readexactly(2)
                if auth_reply[1] != 0:
                    raise ProxyAuthError(f"{label}认证失败（账号或密码错误）")
            elif reply[1] != 0:
                raise ProxyAuthError(f"{label}不支持所选认证方式")

            clean_host = host.strip("[]")
            try:
                address = b"\x01" + socket.inet_pton(socket.AF_INET, clean_host)
            except OSError:
                try:
                    address = b"\x04" + socket.inet_pton(socket.AF_INET6, clean_host)
                except OSError:
                    encoded = clean_host.encode("idna")
                    if len(encoded) > 255:
                        raise ProxyBridgeError(f"{label}主机名过长")
                    address = b"\x03" + bytes([len(encoded)]) + encoded

            writer.write(b"\x05\x01\x00" + address + struct.pack("!H", port))
            await writer.drain()

            head = await reader.readexactly(4)
            if head[0] != 5 or head[1] != 0:
                reason = _SOCKS5_REPLY_LABELS.get(head[1], f"错误码 {head[1]}") if head[0] == 5 else "响应无效"
                raise ProxyBridgeError(f"{label}连接目标失败（{reason}）")
            if head[3] == 1:
                await reader.readexactly(4)
            elif head[3] == 4:
                await reader.readexactly(16)
            elif head[3] == 3:
                length = (await reader.readexactly(1))[0]
                if length:
                    await reader.readexactly(length)
            else:
                raise ProxyBridgeError(f"{label}地址类型未知")
            await reader.readexactly(2)
    except ProxyBridgeError:
        raise
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError, UnicodeError) as exc:
        raise ProxyBridgeError(f"{label}隧道建立失败：{exc}") from exc


async def _open_via_relay(
    relay: dict,
    target_host: str,
    target_port: int,
    *,
    timeout: float = CONNECT_TIMEOUT,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a raw TCP byte stream to ``target_host:target_port`` chained through ``relay``."""
    relay_host = relay["host"].strip("[]")
    relay_port = int(relay["port"])
    relay_proto = relay["protocol"]
    relay_ssl = ssl.create_default_context() if relay_proto in ("https", "socks5-tls") else None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                relay_host,
                relay_port,
                ssl=relay_ssl,
                server_hostname=relay_host if relay_ssl else None,
                limit=HEADER_LIMIT,
            ),
            timeout=timeout,
        )
    except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
        raise ProxyBridgeError(f"连接系统代理（{relay_host}:{relay_port}）失败：{exc}") from exc

    _set_nodelay(writer)
    try:
        if relay_proto in ("socks5", "socks5-tls"):
            await _socks5_handshake(
                reader,
                writer,
                relay,
                target_host,
                target_port,
                timeout=timeout,
                label="系统代理",
            )
            return reader, writer

        authority = _format_authority(target_host, target_port)
        req = (
            f"CONNECT {authority} HTTP/1.1\r\n"
            f"Host: {authority}\r\n"
            f"Proxy-Connection: keep-alive\r\n"
        )
        if relay.get("username") or relay.get("password"):
            req += _basic_auth(relay)
        writer.write((req + "\r\n").encode("latin-1"))
        await asyncio.wait_for(writer.drain(), timeout=timeout)
        status_line, _ = await _read_http_head(reader, timeout)
        parts = status_line.split()
        status = parts[1] if len(parts) > 1 else ""
        if not parts or parts[0] not in ("HTTP/1.0", "HTTP/1.1") or status != "200":
            raise ProxyBridgeError(f"系统代理拒绝中转连接到目标代理（{status or '无响应'}）")
        return reader, writer
    except BaseException:
        await _close_writer(writer)
        raise


async def _open_upstream_tcp(
    proxy: dict,
    *,
    with_tls: bool,
    relay: dict | None = None,
    timeout: float = CONNECT_TIMEOUT,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    host = proxy_settings.normalize_host(str(proxy["host"])).strip("[]")
    port = int(proxy["port"])
    ssl_ctx = ssl.create_default_context() if with_tls else None

    if relay is None:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    host,
                    port,
                    ssl=ssl_ctx,
                    server_hostname=host if ssl_ctx else None,
                    limit=HEADER_LIMIT,
                ),
                timeout=timeout,
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
            raise _DirectUpstreamConnectError(f"连接上游代理失败：{exc}") from exc
        _set_nodelay(writer)
        return reader, writer

    reader, writer = await _open_via_relay(relay, host, port, timeout=timeout)
    if ssl_ctx is not None:
        try:
            await asyncio.wait_for(
                writer.start_tls(ssl_ctx, server_hostname=host),
                timeout=timeout,
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
            await _close_writer(writer)
            raise ProxyBridgeError(f"经系统代理中转后 TLS 握手失败：{exc}") from exc
    return reader, writer


async def _connect_upstream(
    proxy: dict,
    *,
    relay: dict | None = None,
    timeout: float = CONNECT_TIMEOUT,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await _open_upstream_tcp(
        proxy,
        with_tls=(proxy["protocol"] == "https"),
        relay=relay,
        timeout=timeout,
    )


async def _socks5_connect(
    proxy: dict,
    host: str,
    port: int,
    *,
    relay: dict | None = None,
    timeout: float = CONNECT_TIMEOUT,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    proto = str(proxy.get("protocol") or "socks5").strip().lower()
    use_tls = proto == "socks5-tls"
    if relay is None:
        preproxy_port = proxy_settings.socks5_preproxy_port(proto, str(proxy["host"]))
        if preproxy_port is not None:
            relay = proxy_settings.parse_relay_url(f"http://127.0.0.1:{preproxy_port}")
    reader, writer = await _open_upstream_tcp(
        proxy,
        with_tls=use_tls,
        relay=relay,
        timeout=timeout,
    )
    try:
        await _socks5_handshake(
            reader,
            writer,
            proxy,
            host,
            port,
            timeout=CONNECT_TIMEOUT,
            label="SOCKS5-TLS 代理" if use_tls else "SOCKS5 代理",
        )
    except BaseException:
        await _close_writer(writer)
        raise
    return reader, writer


async def _http_connect_tunnel(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    proxy: dict,
    host: str,
    port: int,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    try:
        authority = _format_authority(host, port)
        request = (
            f"CONNECT {authority} HTTP/1.1\r\n"
            f"Host: {authority}\r\n"
            f"Proxy-Connection: keep-alive\r\n"
        )
        if proxy.get("username") or proxy.get("password"):
            request += _basic_auth(proxy)
        writer.write((request + "\r\n").encode("latin-1"))
        await asyncio.wait_for(writer.drain(), timeout=CONNECT_TIMEOUT)

        status_line, _ = await _read_http_head(reader, CONNECT_TIMEOUT)
        parts = status_line.split()
        status = parts[1] if len(parts) > 1 else ""
        if status == "407":
            raise ProxyAuthError("上游代理认证失败（HTTP 407，请检查账号或密码）")
        if not parts or parts[0] not in ("HTTP/1.0", "HTTP/1.1") or status != "200":
            raise ProxyBridgeError(f"上游代理拒绝 CONNECT（{status or '无响应'}）")
    except BaseException:
        await _close_writer(writer)
        raise
    return reader, writer


async def _upstream_tunnel(
    proxy: dict,
    host: str,
    port: int,
    *,
    relay: dict | None = None,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    if proxy["protocol"] in ("socks5", "socks5-tls"):
        return await _socks5_connect(proxy, host, port, relay=relay)
    reader, writer = await _connect_upstream(proxy, relay=relay)
    return await _http_connect_tunnel(reader, writer, proxy, host, port)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await asyncio.wait_for(reader.read(BUFFER_SIZE), timeout=IDLE_TIMEOUT)
            if not chunk:
                if writer.can_write_eof():
                    try:
                        writer.write_eof()
                    except (OSError, *SSH_IO_ERRORS):
                        pass
                return
            writer.write(chunk)
            await asyncio.wait_for(writer.drain(), timeout=IDLE_TIMEOUT)
    except (OSError, asyncio.TimeoutError, ssl.SSLError, *SSH_IO_ERRORS):
        writer.close()


async def _relay_bidirectional(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    upstream_reader: asyncio.StreamReader,
    upstream_writer: asyncio.StreamWriter,
) -> None:
    c2u = asyncio.create_task(_pipe(client_reader, upstream_writer))
    u2c = asyncio.create_task(_pipe(upstream_reader, client_writer))
    try:
        await asyncio.gather(c2u, u2c)
    finally:
        for task in (c2u, u2c):
            if not task.done():
                task.cancel()
        await asyncio.gather(c2u, u2c, return_exceptions=True)


async def _stream_fixed_body(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, length: int
) -> None:
    remaining = length
    while remaining > 0:
        chunk = await asyncio.wait_for(
            reader.read(min(BUFFER_SIZE, remaining)),
            timeout=IDLE_TIMEOUT,
        )
        if not chunk:
            raise ProxyBridgeError("请求体提前结束")
        writer.write(chunk)
        await asyncio.wait_for(writer.drain(), timeout=IDLE_TIMEOUT)
        remaining -= len(chunk)


async def _stream_chunked_body(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    while True:
        try:
            line = await asyncio.wait_for(reader.readuntil(b"\r\n"), timeout=IDLE_TIMEOUT)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
            raise ProxyBridgeError("分块请求体不完整") from exc
        try:
            size = int(line[:-2].split(b";", 1)[0].strip(), 16)
        except ValueError as exc:
            raise ProxyBridgeError("请求体分块格式无效") from exc
        if size < 0:
            raise ProxyBridgeError("分块请求体长度无效")
        writer.write(line)
        if size == 0:
            # Forward trailing headers until CRLF.
            trailer_bytes = 0
            while True:
                trailer = await asyncio.wait_for(reader.readuntil(b"\r\n"), timeout=IDLE_TIMEOUT)
                trailer_bytes += len(trailer)
                if trailer_bytes > HEADER_LIMIT:
                    raise ProxyBridgeError("分块请求尾部超过大小限制")
                writer.write(trailer)
                if trailer == b"\r\n":
                    await asyncio.wait_for(writer.drain(), timeout=IDLE_TIMEOUT)
                    return
        remaining = size + 2
        while remaining > 0:
            chunk = await asyncio.wait_for(reader.read(min(BUFFER_SIZE, remaining)), timeout=IDLE_TIMEOUT)
            if not chunk:
                raise ProxyBridgeError("分块请求体提前关闭")
            writer.write(chunk)
            await asyncio.wait_for(writer.drain(), timeout=IDLE_TIMEOUT)
            remaining -= len(chunk)


class ProxyBridge:
    def __init__(
        self,
        proxy: dict,
        *,
        bind_port: int = 0,
        relay_mode: str = "off",
        relay_url: str | None = None,
        relay_config: dict | None = None,
        allow_local_relay: bool = False,
    ):
        self.proxy = dict(proxy)
        self._bind_port = bind_port
        self._relay_mode = proxy_settings.normalize_relay_mode(relay_mode, default="off")
        self._explicit_relay_url = relay_url
        self._explicit_relay_config = dict(relay_config) if isinstance(relay_config, dict) else None
        self._allow_local_relay = bool(allow_local_relay)
        self._relay_cache_ts = 0.0
        self._relay_cache_val: dict | None = None
        self._prefer_relay_until = 0.0
        self.used_relay = False
        self.last_error: str | None = None
        self._clients = _LocalClients()
        self.port = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._thread: threading.Thread | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = threading.Lock()
        self._closed = False
        self._relay_ssh_session: SshTunnelSession | None = None
        self._relay_ssh_sig: tuple | None = None
        self._ssh_session: SshTunnelSession | None = (
            SshTunnelSession(
                self.proxy,
                direct_connect_error_cls=_DirectUpstreamConnectError,
                bridge_error_cls=ProxyBridgeError,
                auth_error_cls=ProxyAuthError,
            )
            if self.proxy.get("protocol") == "ssh"
            else None
        )

    def _resolve_relay(self) -> dict | None:
        if self._relay_mode == "off":
            return None
        target_host = str(self.proxy.get("host") or "")
        target_port = int(self.proxy.get("port") or 0)
        if self._explicit_relay_config is not None:
            if not proxy_settings.can_relay_target(
                target_host, target_port, self._explicit_relay_config, allow_local=self._allow_local_relay
            ):
                return None
            return self._explicit_relay_config
        if self._explicit_relay_url is not None:
            if not proxy_settings.can_relay_target(
                target_host, target_port, self._explicit_relay_url, allow_local=self._allow_local_relay
            ):
                return None
            return proxy_settings.parse_relay_url(self._explicit_relay_url)
        now = time.monotonic()
        if (now - self._relay_cache_ts) < _SYSTEM_PROXY_CACHE_TTL:
            return self._relay_cache_val
        raw, _ = proxy_settings.effective_relay_url()
        parsed = (
            proxy_settings.parse_relay_url(raw)
            if raw and proxy_settings.can_relay_target(
                target_host, target_port, raw, allow_local=self._allow_local_relay
            )
            else None
        )
        self._relay_cache_val = parsed
        self._relay_cache_ts = now
        return parsed

    async def _get_relay_ssh_session(self, relay: dict) -> SshTunnelSession:
        sig = (
            str(relay.get("host") or ""),
            int(relay.get("port") or 0),
            str(relay.get("username") or ""),
            str(relay.get("password") or ""),
            str(relay.get("ssh_private_key") or ""),
            str(relay.get("ssh_passphrase") or ""),
        )
        if self._relay_ssh_session is not None and self._relay_ssh_sig == sig:
            return self._relay_ssh_session
        old = self._relay_ssh_session
        self._relay_ssh_session = SshTunnelSession(
            relay,
            direct_connect_error_cls=ProxyBridgeError,
            bridge_error_cls=ProxyBridgeError,
            auth_error_cls=ProxyAuthError,
            label="前置 SSH 隧道",
        )
        self._relay_ssh_sig = sig
        if old is not None:
            await old.close()
        return self._relay_ssh_session

    async def _open_via_relay_stream(
        self,
        relay: dict,
        target_host: str,
        target_port: int,
        *,
        timeout: float = CONNECT_TIMEOUT,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if relay.get("protocol") == "ssh":
            sess = await self._get_relay_ssh_session(relay)
            return await sess.open_tunnel(
                target_host,
                target_port,
                connector=lambda: sess.connect_direct(timeout=timeout),
            )
        return await _open_via_relay(relay, target_host, target_port, timeout=timeout)

    async def _open_upstream_tcp_via(
        self,
        proxy: dict,
        *,
        with_tls: bool,
        relay: dict | None = None,
        timeout: float = CONNECT_TIMEOUT,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if relay is not None and relay.get("protocol") == "ssh":
            host = proxy_settings.normalize_host(str(proxy["host"])).strip("[]")
            port = int(proxy["port"])
            reader, writer = await self._open_via_relay_stream(relay, host, port, timeout=timeout)
            if with_tls:
                ssl_ctx = ssl.create_default_context()
                try:
                    return await wrap_stream_with_tls(
                        reader,
                        writer,
                        ssl_ctx,
                        server_hostname=host,
                        timeout=timeout,
                        limit=HEADER_LIMIT,
                    )
                except (OSError, asyncio.TimeoutError, ssl.SSLError, *SSH_IO_ERRORS) as exc:
                    raise ProxyBridgeError(f"经前置 SSH 隧道中转后 TLS 握手失败：{exc}") from exc
            return reader, writer
        return await _open_upstream_tcp(proxy, with_tls=with_tls, relay=relay, timeout=timeout)

    async def _open_upstream_stream(
        self, *, with_tls: bool
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        target_proto = str(self.proxy.get("protocol") or "http")
        target_host = str(self.proxy.get("host") or "")
        target_port = int(self.proxy.get("port") or 0)

        # Explicit MOLTSKIN_SOCKS5_PREPROXY_PORT is strictly opt-in & fail-closed (never falls back direct).
        preproxy_port = proxy_settings.socks5_preproxy_port(target_proto, target_host)
        if preproxy_port is not None:
            pre_relay = proxy_settings.parse_relay_url(f"http://127.0.0.1:{preproxy_port}")
            stream = await self._open_upstream_tcp_via(self.proxy, with_tls=with_tls, relay=pre_relay)
            self.used_relay = True
            return stream

        relay = self._resolve_relay()

        if self._relay_mode == "always":
            if relay is None:
                raise ProxyBridgeError(
                    "已配置始终经前置代理中转，但当前未解析到可用的前置代理（已拒绝静默直连）"
                )
            stream = await self._open_upstream_tcp_via(self.proxy, with_tls=with_tls, relay=relay)
            self.used_relay = True
            return stream

        if self._relay_mode == "auto" and relay is not None:
            now = time.monotonic()
            prefer_relay = (now < self._prefer_relay_until) or proxy_settings.has_relay_hint(
                target_host, target_port
            )
            if prefer_relay:
                try:
                    stream = await self._open_upstream_tcp_via(self.proxy, with_tls=with_tls, relay=relay)
                    self.used_relay = True
                    return stream
                except ProxyBridgeError:
                    # System proxy may have been turned off mid-session; fall back to direct once.
                    self._prefer_relay_until = 0.0
                    proxy_settings.clear_relay_hint(target_host, target_port)
                    return await _open_upstream_tcp(self.proxy, with_tls=with_tls, relay=None)

            try:
                return await _open_upstream_tcp(
                    self.proxy,
                    with_tls=with_tls,
                    relay=None,
                    timeout=min(CONNECT_TIMEOUT, DIRECT_FALLBACK_TIMEOUT),
                )
            except _DirectUpstreamConnectError:
                stream = await self._open_upstream_tcp_via(self.proxy, with_tls=with_tls, relay=relay)
                self._prefer_relay_until = time.monotonic() + _BRIDGE_PREFER_RELAY_TTL
                proxy_settings.mark_relay_hint(target_host, target_port)
                self.used_relay = True
                return stream

        return await _open_upstream_tcp(self.proxy, with_tls=with_tls, relay=None)

    async def _connect_ssh(self):
        assert self._ssh_session is not None
        target_host = str(self.proxy.get("host") or "")
        target_port = int(self.proxy.get("port") or 0)
        relay = self._resolve_relay()

        def _make_relay_opener(relay_cfg: dict):
            async def _opener(h: str, p: int):
                return await self._open_via_relay_stream(relay_cfg, h, p, timeout=CONNECT_TIMEOUT)
            return _opener

        via = ""
        if (
            relay is not None
            and relay.get("protocol") == "ssh"
            and proxy_settings.is_local_or_non_global_host(target_host)
        ):
            via = ssh_known_hosts.endpoint(str(relay["host"]), int(relay["port"]))

        if self._relay_mode == "always":
            if relay is None:
                raise ProxyBridgeError(
                    "已配置始终经前置代理中转，但当前未解析到可用的前置代理（已拒绝静默直连）"
                )
            res = await self._ssh_session.connect_via_relay(
                _make_relay_opener(relay), timeout=CONNECT_TIMEOUT, via=via
            )
            self.used_relay = True
            return res

        if self._relay_mode == "auto" and relay is not None:
            now = time.monotonic()
            prefer_relay = (now < self._prefer_relay_until) or proxy_settings.has_relay_hint(
                target_host, target_port
            )
            if prefer_relay:
                try:
                    res = await self._ssh_session.connect_via_relay(
                        _make_relay_opener(relay), timeout=CONNECT_TIMEOUT, via=via
                    )
                    self.used_relay = True
                    return res
                except ProxyAuthError:
                    raise
                except ProxyBridgeError:
                    self._prefer_relay_until = 0.0
                    proxy_settings.clear_relay_hint(target_host, target_port)
                    return await self._ssh_session.connect_direct(timeout=CONNECT_TIMEOUT)

            try:
                return await self._ssh_session.connect_direct(
                    timeout=min(CONNECT_TIMEOUT, DIRECT_FALLBACK_TIMEOUT)
                )
            except _DirectUpstreamConnectError:
                res = await self._ssh_session.connect_via_relay(
                    _make_relay_opener(relay), timeout=CONNECT_TIMEOUT, via=via
                )
                self._prefer_relay_until = time.monotonic() + _BRIDGE_PREFER_RELAY_TTL
                proxy_settings.mark_relay_hint(target_host, target_port)
                self.used_relay = True
                return res

        return await self._ssh_session.connect_direct(timeout=CONNECT_TIMEOUT)

    async def _open_tunnel(self, host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        proto = self.proxy["protocol"]
        if proto == "ssh":
            assert self._ssh_session is not None
            return await self._ssh_session.open_tunnel(host, port, connector=self._connect_ssh)
        if proto in ("socks5", "socks5-tls"):
            use_tls = proto == "socks5-tls"
            reader, writer = await self._open_upstream_stream(with_tls=use_tls)
            try:
                await _socks5_handshake(
                    reader,
                    writer,
                    self.proxy,
                    host,
                    port,
                    timeout=CONNECT_TIMEOUT,
                    label="SOCKS5-TLS 代理" if use_tls else "SOCKS5 代理",
                )
            except BaseException:
                await _close_writer(writer)
                raise
            return reader, writer
        reader, writer = await self._open_upstream_stream(with_tls=(proto == "https"))
        return await _http_connect_tunnel(reader, writer, self.proxy, host, port)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def bind_browser(self, pid: int) -> None:
        """Replace the creating process with the launched browser as sole client."""
        clients = _LocalClients()
        try:
            clients.owner = psutil.Process(pid)
        except psutil.Error as exc:
            raise ProxyBridgeError("无法确认本地代理桥的浏览器进程") from exc
        self._clients = clients

    def start(self) -> "ProxyBridge":
        ready: Future[int] = Future()
        loop = asyncio.new_event_loop()
        self._loop = loop
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(loop, ready),
            name="moltskin-proxy-bridge",
            daemon=True,
        )
        self._thread.start()
        try:
            self.port = ready.result(timeout=5.0)
        except BaseException:
            self.close()
            raise
        return self

    def _run_loop(self, loop: asyncio.AbstractEventLoop, ready: Future[int]) -> None:
        asyncio.set_event_loop(loop)
        try:
            server = loop.run_until_complete(
                asyncio.start_server(
                    self._on_client,
                    host="127.0.0.1",
                    port=self._bind_port,
                    backlog=MAX_BRIDGE_CONNECTIONS,
                    limit=HEADER_LIMIT,
                )
            )
            self._server = server
            sockets = server.sockets or ()
            if not sockets:
                raise ProxyBridgeError("本地代理桥未能绑定端口")
            ready.set_result(sockets[0].getsockname()[1])
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            loop.close()
            return

        try:
            if not self._closed:
                loop.run_forever()
        finally:
            server.close()
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
            loop.close()

    async def _shutdown(self) -> None:
        if self._server is not None:
            self._server.close()
            if hasattr(self._server, "abort_clients"):
                self._server.abort_clients()
        pending = list(self._tasks)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if self._ssh_session is not None:
            await self._ssh_session.close()
        if self._relay_ssh_session is not None:
            await self._relay_ssh_session.close()
        if self._server is not None:
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=1.0)
            except asyncio.TimeoutError:
                pass

    def _on_client(
        self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
    ) -> None:
        if self._closed:
            client_writer.close()
            return
        if len(self._tasks) >= MAX_BRIDGE_CONNECTIONS or not _connection_slots.acquire(blocking=False):
            client_writer.write(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            client_writer.close()
            return
        task = asyncio.create_task(self._handle_client(client_reader, client_writer))
        self._tasks.add(task)
        task.add_done_callback(self._client_done)

    def _client_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        _connection_slots.release()

    async def _handle_client(
        self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
    ) -> None:
        _set_nodelay(client_writer)
        upstream_writer: asyncio.StreamWriter | None = None
        tunnel_established = False
        try:
            try:
                request_line, headers = await _read_http_head(client_reader, HEADER_TIMEOUT)
            except ProxyBridgeError:
                return
            parts = request_line.split()
            if len(parts) != 3:
                return
            method, target, version = parts[0], parts[1], parts[2]
            if (version not in ("HTTP/1.0", "HTTP/1.1")
                    or (method.upper() != "CONNECT" and not target.startswith(("http://", "https://")))
                    or not await self._clients.permits(client_writer)):
                client_writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                return

            if method.upper() == "CONNECT":
                host, port = _split_host_port(target, 443)
                if not host:
                    raise ProxyBridgeError("CONNECT 缺少目标主机")
                upstream_reader, upstream_writer = await self._open_tunnel(host, port)
                client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await client_writer.drain()
                self.last_error = None
                tunnel_established = True
                await _relay_bidirectional(
                    client_reader, client_writer, upstream_reader, upstream_writer
                )
                return

            parsed = urlsplit(target)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query

            if not host:
                raise ProxyBridgeError("HTTP 请求缺少目标主机")

            if self.proxy["protocol"] in ("socks5", "socks5-tls", "ssh"):
                upstream_reader, upstream_writer = await self._open_tunnel(host, port)
                request_target = path
                extra = ""
            else:
                upstream_reader, upstream_writer = await self._open_upstream_stream(
                    with_tls=(self.proxy["protocol"] == "https")
                )
                request_target = target
                extra = (
                    _basic_auth(self.proxy)
                    if (self.proxy.get("username") or self.proxy.get("password"))
                    else ""
                )

            content_length: int | None = None
            if "content-length" in headers:
                try:
                    content_length = int(headers["content-length"])
                    if content_length < 0:
                        raise ValueError
                except ValueError as exc:
                    raise ProxyBridgeError("请求体长度无效") from exc
            is_chunked = "chunked" in headers.get("transfer-encoding", "").lower()

            forward_headers: list[str] = []
            for key, value in headers.items():
                if key in ("proxy-authorization", "proxy-connection", "connection"):
                    continue
                forward_headers.append(f"{key}: {value}\r\n")
            forward_headers.append("Connection: close\r\n")
            outbound_head = (
                f"{method} {request_target} {version}\r\n"
                + "".join(forward_headers)
                + extra
                + "\r\n"
            )
            upstream_writer.write(outbound_head.encode("latin-1"))
            await asyncio.wait_for(upstream_writer.drain(), timeout=CONNECT_TIMEOUT)

            if is_chunked:
                await _stream_chunked_body(client_reader, upstream_writer)
            elif content_length:
                await _stream_fixed_body(client_reader, upstream_writer, content_length)

            tunnel_established = True
            self.last_error = None
            await _pipe(upstream_reader, client_writer)
        except (OSError, ProxyBridgeError, ValueError, asyncio.TimeoutError, asyncio.LimitOverrunError,
                asyncio.IncompleteReadError, ssl.SSLError, *SSH_IO_ERRORS) as exc:
            self.last_error = str(exc) or type(exc).__name__
            if not tunnel_established:
                try:
                    client_writer.write(
                        b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
                    )
                    await client_writer.drain()
                except OSError:
                    pass
        except asyncio.CancelledError:
            raise
        finally:
            await _close_writer(upstream_writer)
            await _close_writer(client_writer)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
            thread = self._thread
            self._loop = None
            self._thread = None

        if loop is not None and loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._shutdown(), loop)
                fut.result(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
            finally:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=2.0)
