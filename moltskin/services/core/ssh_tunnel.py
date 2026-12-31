"""Persistent asyncssh dynamic port-forwarding session for Moltskin ProxyBridge.

Provides ``SshTunnelSession`` which maintains a single multiplexed SSH client
connection (``direct-tcpip`` channels, equivalent to ``ssh -D`` with remote DNS
resolution and zero subprocesses), supporting password and in-memory PEM/PPK
private-key authentication, keepalive + auto-reconnect, and optional pre-proxy
chaining via an in-process ``socket.socketpair()`` pump.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import socket
import sqlite3
import ssl
from typing import Any

try:
    import asyncssh
except ImportError:  # pragma: no cover - optional fallback guard
    asyncssh = None  # type: ignore[assignment]

from . import proxy_settings, ssh_known_hosts

SSH_CONNECT_TIMEOUT = 20.0
SSH_LOGIN_TIMEOUT = 20.0
SSH_CHANNEL_TIMEOUT = 20.0
SSH_KEEPALIVE_INTERVAL = 20.0
SSH_KEEPALIVE_COUNT_MAX = 3
_PUMP_BUFFER_SIZE = 64 * 1024
_MAX_PRIVATE_KEY_BYTES = 32 * 1024

SSH_IO_ERRORS: tuple[type[BaseException], ...] = (
    (asyncssh.Error,) if asyncssh is not None else ()
)

RelayStreamOpener = Callable[
    [str, int],
    Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]],
]


def _require_asyncssh() -> Any:
    if asyncssh is None:
        raise RuntimeError("未安装 asyncssh 依赖，无法使用 SSH 代理（请安装 asyncssh>=2.17）")
    return asyncssh


def validate_ssh_private_key(pem_text: str | None, passphrase: str | None = None) -> str:
    """Validate raw PEM/OpenSSH/PPK private key text in memory (never accepts file paths).

    Returns normalized key text, or ``""`` when *pem_text* is empty.
    Raises ``ValueError`` with a user-facing message on invalid format, path-like input,
    or wrong/missing passphrase.
    """
    if pem_text is None:
        return ""
    raw = str(pem_text)
    if not raw.strip():
        return ""
    if "\x00" in raw:
        raise ValueError("SSH 私钥包含无效空字节")
    clean = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(clean.encode("utf-8")) > _MAX_PRIVATE_KEY_BYTES:
        raise ValueError("SSH 私钥体积过大（上限 32 KB）")

    is_pem = clean.startswith("-----BEGIN ") and "PRIVATE KEY-----" in clean
    is_ppk = clean.startswith("PuTTY-User-Key-File-")
    if not (is_pem or is_ppk):
        raise ValueError(
            "SSH 私钥必须为 PEM / OpenSSH / PPK 密钥原文（以 -----BEGIN ... PRIVATE KEY----- 开头），不支持填写本地文件路径"
        )

    ssh_mod = _require_asyncssh()
    pw = passphrase if (passphrase is not None and passphrase != "") else None
    try:
        ssh_mod.import_private_key(clean, passphrase=pw)
    except (ssh_mod.KeyImportError, ValueError, TypeError) as exc:
        msg = str(exc).lower()
        if "passphrase" in msg or "encrypted" in msg or "cipher" in msg or "decrypt" in msg:
            if not pw:
                raise ValueError("该 SSH 私钥已加密，请填写私钥口令（Passphrase）") from exc
            raise ValueError("SSH 私钥口令（Passphrase）不正确，无法解密私钥") from exc
        raise ValueError(f"SSH 私钥格式无效：{exc}") from exc

    return clean


def _load_client_keys(pem_text: str | None, passphrase: str | None) -> list[Any]:
    # asyncssh interprets a tuple as a (key, cert) pair; always pass a list.
    clean = validate_ssh_private_key(pem_text, passphrase)
    if not clean:
        return []
    ssh_mod = _require_asyncssh()
    pw = passphrase if (passphrase is not None and passphrase != "") else None
    return [ssh_mod.import_private_key(clean, passphrase=pw)]


def _host_key_algs(pinned: str) -> list[str]:
    """asyncssh's defaults, with the type of the pinned key first: a server may hold several keys.

    Certificate algorithms are left out: no CA is trusted here, so they could never be verified.
    """
    defaults = [alg.decode("ascii") for alg in _require_asyncssh().public_key.get_default_public_key_algs()]
    pinned_type = pinned.partition(" ")[0]
    preferred = ("rsa-sha2-512", "rsa-sha2-256") if pinned_type == "ssh-rsa" else (pinned_type,)
    return sorted(defaults, key=lambda alg: alg not in preferred)


def _host_key_client(pinned: str) -> Any:
    """An ``SSHClient`` that records the server's host key and accepts only *pinned*, or any key if ""."""

    class _Client(_require_asyncssh().SSHClient):
        offered = ""

        def validate_host_public_key(self, _host: str, _addr: str, _port: int, key: Any) -> bool:
            self.offered = " ".join(key.export_public_key("openssh").decode("ascii").split()[:2])
            return not pinned or self.offered == pinned

    return _Client()


async def _close_stream_writer(writer: asyncio.StreamWriter | None) -> None:
    if writer is None:
        return
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
    except (OSError, asyncio.TimeoutError, ssl.SSLError, *SSH_IO_ERRORS):
        pass


async def _pump_one_way(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        while True:
            chunk = await reader.read(_PUMP_BUFFER_SIZE)
            if not chunk:
                if writer.can_write_eof():
                    try:
                        writer.write_eof()
                    except OSError:
                        pass
                return
            writer.write(chunk)
            await writer.drain()
    except (OSError, asyncio.CancelledError, ssl.SSLError):
        try:
            writer.close()
        except OSError:
            pass
        raise


class _RelaySocketPump:
    """Bridges an asyncio ``(relay_reader, relay_writer)`` to a raw socket for ``asyncssh.connect(sock=...)``."""

    def __init__(
        self,
        relay_reader: asyncio.StreamReader,
        relay_writer: asyncio.StreamWriter,
        pump_reader: asyncio.StreamReader,
        pump_writer: asyncio.StreamWriter,
    ):
        self._relay_writer = relay_writer
        self._pump_writer = pump_writer
        self._tasks = (
            asyncio.create_task(self._run_pipe(relay_reader, pump_writer)),
            asyncio.create_task(self._run_pipe(pump_reader, relay_writer)),
        )

    @staticmethod
    async def _run_pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await _pump_one_way(reader, writer)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    async def start(
        cls,
        relay_reader: asyncio.StreamReader,
        relay_writer: asyncio.StreamWriter,
    ) -> tuple[socket.socket, "_RelaySocketPump"]:
        s_ssh, s_pump = socket.socketpair()
        try:
            pump_reader, pump_writer = await asyncio.open_connection(sock=s_pump)
        except BaseException:
            for sock in (s_ssh, s_pump):
                try:
                    sock.close()
                except OSError:
                    pass
            raise
        pump = cls(relay_reader, relay_writer, pump_reader, pump_writer)
        return s_ssh, pump

    async def close(self) -> None:
        for task in self._tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await _close_stream_writer(self._pump_writer)
        await _close_stream_writer(self._relay_writer)


class _PumpedStreamWriter:
    """Wraps an asyncio StreamWriter paired with a ``_RelaySocketPump`` so closing cleans up both."""

    def __init__(self, writer: asyncio.StreamWriter, pump: _RelaySocketPump):
        self._writer = writer
        self._pump = pump

    def __getattr__(self, name: str) -> Any:
        return getattr(self._writer, name)

    def write(self, data: bytes | bytearray | memoryview) -> None:
        self._writer.write(data)

    async def drain(self) -> None:
        await self._writer.drain()

    def can_write_eof(self) -> bool:
        return self._writer.can_write_eof()

    def write_eof(self) -> None:
        self._writer.write_eof()

    def close(self) -> None:
        self._writer.close()

    async def wait_closed(self) -> None:
        try:
            await self._writer.wait_closed()
        finally:
            await self._pump.close()


async def wrap_stream_with_tls(
    reader: Any,
    writer: Any,
    ssl_ctx: ssl.SSLContext,
    *,
    server_hostname: str,
    timeout: float,
    limit: int = 64 * 1024,
) -> tuple[asyncio.StreamReader, _PumpedStreamWriter]:
    """Upgrade a non-Transport stream (e.g. asyncssh direct-tcpip channel) with TLS."""
    s_tls, pump = await _RelaySocketPump.start(reader, writer)
    try:
        tls_reader, tls_writer = await asyncio.wait_for(
            asyncio.open_connection(
                sock=s_tls,
                ssl=ssl_ctx,
                server_hostname=server_hostname,
                limit=limit,
            ),
            timeout=timeout,
        )
    except BaseException:
        try:
            s_tls.close()
        except OSError:
            pass
        await pump.close()
        raise
    return tls_reader, _PumpedStreamWriter(tls_writer, pump)


class SshTunnelSession:
    """Manages one persistent, multiplexed ``asyncssh`` connection per ``ProxyBridge``."""

    def __init__(
        self,
        proxy: dict[str, Any],
        *,
        direct_connect_error_cls: type[Exception],
        bridge_error_cls: type[Exception],
        auth_error_cls: type[Exception],
        label: str = "SSH",
    ):
        self._proxy = proxy
        self._direct_connect_error_cls = direct_connect_error_cls
        self._bridge_error_cls = bridge_error_cls
        self._auth_error_cls = auth_error_cls
        self._label = label
        self._conn: Any = None
        self._relay_pump: _RelaySocketPump | None = None
        self._connect_lock: asyncio.Lock | None = None
        self._host_keys: dict[str, str] = {}
        self._closed = False

    def _lock(self) -> asyncio.Lock:
        if self._connect_lock is None:
            self._connect_lock = asyncio.Lock()
        return self._connect_lock

    def _is_conn_usable(self, conn: Any) -> bool:
        if conn is None:
            return False
        try:
            return not conn.is_closed()
        except Exception:  # noqa: BLE001
            return False

    async def _teardown_unlocked(self) -> None:
        conn = self._conn
        pump = self._relay_pump
        self._conn = None
        self._relay_pump = None
        if conn is not None:
            try:
                conn.close()
                await asyncio.wait_for(conn.wait_closed(), timeout=1.5)
            except Exception:  # noqa: BLE001
                pass
        if pump is not None:
            await pump.close()

    async def _invalidate_connection(self, failed_conn: Any) -> None:
        async with self._lock():
            if self._conn is failed_conn:
                await self._teardown_unlocked()

    async def _connect_once(
        self,
        *,
        open_relay_stream: RelayStreamOpener | None,
        connect_timeout: float,
        via: str = "",
    ) -> tuple[Any, _RelaySocketPump | None]:
        ssh_mod = _require_asyncssh()
        host = proxy_settings.normalize_host(str(self._proxy["host"])).strip("[]")
        port = int(self._proxy["port"])
        username = str(self._proxy.get("username") or "").strip()
        if not username:
            raise self._auth_error_cls(f"{self._label}缺少用户名")
        password = self._proxy.get("password")
        password_str = str(password) if (password is not None and str(password) != "") else None
        raw_key = self._proxy.get("ssh_private_key")
        raw_passphrase = self._proxy.get("ssh_passphrase")

        try:
            client_keys = _load_client_keys(raw_key, raw_passphrase)
        except ValueError as exc:
            raise self._auth_error_cls(str(exc)) from exc

        if not client_keys and not password_str:
            raise self._auth_error_cls(f"{self._label}认证失败（请提供登录密码或 SSH 私钥）")

        endpoint = ssh_known_hosts.endpoint(host, port, via)
        try:
            stored = await asyncio.to_thread(ssh_known_hosts.lookup, endpoint)
        except (OSError, sqlite3.Error) as exc:
            raise self._bridge_error_cls(f"无法读取已保存的 SSH 主机密钥，已拒绝连接：{exc}") from exc
        pinned = stored or self._host_keys.get(endpoint, "")
        client = _host_key_client(pinned)

        sock: socket.socket | None = None
        pump: _RelaySocketPump | None = None
        if open_relay_stream is not None:
            relay_reader, relay_writer = await open_relay_stream(host, port)
            try:
                sock, pump = await _RelaySocketPump.start(relay_reader, relay_writer)
            except BaseException:
                await _close_stream_writer(relay_writer)
                raise

        connect_kwargs: dict[str, Any] = {
            "username": username,
            "password": password_str,
            "client_keys": client_keys,
            "agent_path": None,
            "config": None,
            # Empty lists, not None: None would accept every host key without asking the client.
            "known_hosts": ([], [], []),
            "server_host_key_algs": _host_key_algs(pinned),
            "client_factory": lambda: client,
            "keepalive_interval": SSH_KEEPALIVE_INTERVAL,
            "keepalive_count_max": SSH_KEEPALIVE_COUNT_MAX,
            "connect_timeout": connect_timeout,
            "login_timeout": SSH_LOGIN_TIMEOUT,
        }
        if sock is not None:
            connect_kwargs["sock"] = sock

        try:
            conn = await asyncio.wait_for(
                ssh_mod.connect(host, port, **connect_kwargs),
                timeout=max(connect_timeout, SSH_LOGIN_TIMEOUT) + 5.0,
            )
        except ssh_mod.HostKeyNotVerifiable as exc:
            await self._cleanup_failed_attempt(sock, pump)
            raise self._host_key_error(endpoint, pinned, client.offered) from exc
        except ssh_mod.PermissionDenied as exc:
            await self._cleanup_failed_attempt(sock, pump)
            prefix = "SSH " if self._label == "SSH" else self._label
            raise self._auth_error_cls(f"{prefix}认证失败（请检查用户名、密码或私钥）") from exc
        except ssh_mod.KeyImportError as exc:
            await self._cleanup_failed_attempt(sock, pump)
            prefix = "SSH " if self._label == "SSH" else self._label
            raise self._auth_error_cls(f"{prefix}私钥无效：{exc}") from exc
        except ssh_mod.DisconnectError as exc:
            await self._cleanup_failed_attempt(sock, pump)
            prefix = "SSH " if self._label == "SSH" else self._label
            disc_no_auth = getattr(ssh_mod, "DISC_NO_MORE_AUTH_METHODS_AVAILABLE", 14)
            if getattr(exc, "code", None) == disc_no_auth or "auth" in str(exc).lower():
                raise self._auth_error_cls(f"{prefix}认证失败：{exc}") from exc
            if open_relay_stream is None:
                if self._label == "SSH":
                    raise self._direct_connect_error_cls(f"连接上游代理失败（SSH 断开）：{exc}") from exc
                raise self._direct_connect_error_cls(f"连接{self._label}失败（SSH 断开）：{exc}") from exc
            raise self._bridge_error_cls(f"{prefix}连接断开：{exc}") from exc
        except (OSError, asyncio.TimeoutError, ssh_mod.ConnectionLost) as exc:
            await self._cleanup_failed_attempt(sock, pump)
            if open_relay_stream is None:
                if self._label == "SSH":
                    raise self._direct_connect_error_cls(f"连接上游代理失败：{exc}") from exc
                raise self._direct_connect_error_cls(f"连接{self._label}失败：{exc}") from exc
            raise self._bridge_error_cls(f"经前置代理建立 {self._label} 隧道失败：{exc}") from exc
        except ssh_mod.Error as exc:
            await self._cleanup_failed_attempt(sock, pump)
            prefix = "SSH " if self._label == "SSH" else self._label
            raise self._bridge_error_cls(f"{prefix}握手失败：{exc}") from exc
        except BaseException:
            await self._cleanup_failed_attempt(sock, pump)
            raise

        try:
            if not stored:
                stored = await asyncio.to_thread(ssh_known_hosts.remember, endpoint, client.offered)
                if stored != client.offered:  # another connection saw a different server first
                    raise self._host_key_error(endpoint, stored, client.offered)
        except BaseException:
            conn.abort()
            await self._cleanup_failed_attempt(sock, pump)
            raise
        self._host_keys[endpoint] = client.offered
        return conn, pump

    def _host_key_error(self, endpoint: str, pinned: str, offered: str) -> Exception:
        prefix = "SSH " if self._label == "SSH" else self._label
        if not (pinned and offered):
            return self._bridge_error_cls(f"{prefix}主机密钥无法验证，已拒绝连接 {endpoint}")
        # An auth error, so that the bridge does not try another route to the same server.
        return self._auth_error_cls(f"{prefix}{ssh_known_hosts.refuse(endpoint, pinned, offered)}")

    @staticmethod
    async def _cleanup_failed_attempt(
        sock: socket.socket | None,
        pump: _RelaySocketPump | None,
    ) -> None:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if pump is not None:
            await pump.close()

    async def ensure_connection(
        self,
        connector: Callable[[], Awaitable[tuple[Any, _RelaySocketPump | None]]],
    ) -> Any:
        if self._closed:
            raise self._bridge_error_cls("SSH 代理桥已关闭")
        conn = self._conn
        if self._is_conn_usable(conn):
            return conn
        async with self._lock():
            if self._closed:
                raise self._bridge_error_cls("SSH 代理桥已关闭")
            if self._is_conn_usable(self._conn):
                return self._conn
            await self._teardown_unlocked()
            new_conn, new_pump = await connector()
            if self._closed:
                self._conn = new_conn
                self._relay_pump = new_pump
                await self._teardown_unlocked()
                raise self._bridge_error_cls("SSH 代理桥已关闭")
            self._conn = new_conn
            self._relay_pump = new_pump
            return new_conn

    async def connect_direct(self, *, timeout: float = SSH_CONNECT_TIMEOUT) -> tuple[Any, _RelaySocketPump | None]:
        return await self._connect_once(open_relay_stream=None, connect_timeout=timeout)

    async def connect_via_relay(
        self,
        open_relay_stream: RelayStreamOpener,
        *,
        timeout: float = SSH_CONNECT_TIMEOUT,
        via: str = "",
    ) -> tuple[Any, _RelaySocketPump | None]:
        return await self._connect_once(open_relay_stream=open_relay_stream, connect_timeout=timeout, via=via)

    async def open_tunnel(
        self,
        dest_host: str,
        dest_port: int,
        *,
        connector: Callable[[], Awaitable[tuple[Any, _RelaySocketPump | None]]],
    ) -> tuple[Any, Any]:
        """Open a ``direct-tcpip`` channel to ``dest_host:dest_port``, reconnecting once if dropped."""
        ssh_mod = _require_asyncssh()
        clean_host = dest_host.strip("[]")
        port_int = int(dest_port)
        admin_prohibited = getattr(ssh_mod, "OPEN_ADMINISTRATIVELY_PROHIBITED", 1)

        last_exc: Exception | None = None
        for attempt in range(2):
            conn = await self.ensure_connection(connector)
            try:
                return await asyncio.wait_for(
                    conn.open_connection(clean_host, port_int),
                    timeout=SSH_CHANNEL_TIMEOUT,
                )
            except ssh_mod.ChannelOpenError as exc:
                code = getattr(exc, "code", None)
                if code == admin_prohibited:
                    raise self._bridge_error_cls(
                        f"{self._label}服务器禁止 TCP 端口转发（请检查服务端 sshd_config 是否开启 AllowTcpForwarding yes）"
                    ) from exc
                if not self._is_conn_usable(conn) and attempt == 0:
                    last_exc = exc
                    await self._invalidate_connection(conn)
                    continue
                raise self._bridge_error_cls(f"{self._label}转发到目标主机失败：{exc}") from exc
            except (ssh_mod.ConnectionLost, ssh_mod.DisconnectError, OSError) as exc:
                last_exc = exc
                await self._invalidate_connection(conn)
                if attempt == 0 and not self._closed:
                    continue
                raise self._bridge_error_cls(f"{self._label}连接已断开：{exc}") from exc
            except asyncio.TimeoutError as exc:
                raise self._bridge_error_cls(f"{self._label}打开目标转发通道超时：{clean_host}:{port_int}") from exc
            except ssh_mod.Error as exc:
                raise self._bridge_error_cls(f"{self._label}转发错误：{exc}") from exc

        raise self._bridge_error_cls(f"SSH 隧道重连失败：{last_exc}")

    async def close(self) -> None:
        self._closed = True
        async with self._lock():
            await self._teardown_unlocked()
