"""Regression tests for SSH dynamic forwarding (`protocol='ssh'`) proxy support."""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import threading

import asyncssh
from fastapi.testclient import TestClient
import httpx
import pytest

from moltskin import standalone
from moltskin.services.core import db, main, proxy_bridge, proxy_checker, proxy_parser, secret_store, ssh_known_hosts
from moltskin.services.core.db import migrations
from moltskin.services.core.security import get_token
from moltskin.services.core.ssh_tunnel import validate_ssh_private_key


@pytest.fixture
def api_client(data_dir):
    with TestClient(main.app) as client:
        client.headers["Authorization"] = f"Bearer {get_token()}"
        yield client


class _LoopbackSshServer:
    """In-process asyncssh server supporting password + Ed25519 key auth and direct-tcpip."""

    def __init__(
        self,
        *,
        expected_user: str = "tunneluser",
        expected_password: str | None = "tunnelpass",
        authorized_pubkeys: list[str] | None = None,
        allow_forwarding: bool = True,
        host_keys: list[asyncssh.SSHKey] | None = None,
        port: int = 0,
    ) -> None:
        self.expected_user = expected_user
        self.expected_password = expected_password
        self.authorized_keys = (
            asyncssh.import_authorized_keys("\n".join(authorized_pubkeys))
            if authorized_pubkeys
            else None
        )
        self.allow_forwarding = allow_forwarding
        self.host_keys = host_keys or [asyncssh.generate_private_key("ssh-ed25519")]
        self.port = port
        self.connection_count = 0
        self.passwords_received = 0
        self.auth_methods: list[str] = []
        self.forwarded_targets: list[tuple[str, int]] = []
        self._active_conns: list[asyncssh.SSHServerConnection] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncssh.SSHAcceptor | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "_LoopbackSshServer":
        ready = threading.Event()
        err: list[BaseException] = []
        outer = self

        class _Handler(asyncssh.SSHServer):
            def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
                outer.connection_count += 1
                outer._active_conns.append(conn)

            def connection_lost(self, exc: Exception | None) -> None:
                pass

            def begin_auth(self, username: str) -> bool:
                return True

            def password_auth_supported(self) -> bool:
                return outer.expected_password is not None

            def validate_password(self, username: str, password: str) -> bool:
                outer.passwords_received += 1
                ok = username == outer.expected_user and password == outer.expected_password
                if ok:
                    outer.auth_methods.append("password")
                return ok

            def public_key_auth_supported(self) -> bool:
                return outer.authorized_keys is not None

            def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
                if username != outer.expected_user or outer.authorized_keys is None:
                    return False
                ok = outer.authorized_keys.validate(key, "127.0.0.1", "127.0.0.1") is not None
                if ok:
                    outer.auth_methods.append("publickey")
                return ok

            def connection_requested(
                self, dest_host: str, dest_port: int, orig_host: str, orig_port: int
            ) -> bool:
                outer.forwarded_targets.append((dest_host, dest_port))
                if not outer.allow_forwarding:
                    raise asyncssh.ChannelOpenError(
                        asyncssh.OPEN_ADMINISTRATIVELY_PROHIBITED,
                        "TCP forwarding disabled",
                    )
                return True

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            try:
                srv = loop.run_until_complete(
                    asyncssh.create_server(
                        _Handler,
                        "127.0.0.1",
                        self.port,
                        server_host_keys=self.host_keys,
                        reuse_address=os.name == "posix",
                    )
                )
                self._server = srv
                self.port = srv.sockets[0].getsockname()[1]
                ready.set()
                loop.run_forever()
            except BaseException as exc:  # noqa: BLE001
                err.append(exc)
                ready.set()
            finally:
                if self._server is not None:
                    self._server.close()
                loop.close()

        self._thread = threading.Thread(target=_runner, daemon=True)
        self._thread.start()
        ready.wait(timeout=5.0)
        if err:
            raise err[0]
        return self

    def drop_active_connections(self) -> None:
        if self._loop is None or not self._loop.is_running():
            return

        async def _drop() -> None:
            for conn in list(self._active_conns):
                try:
                    conn.abort()
                except Exception:  # noqa: BLE001
                    pass
            self._active_conns.clear()

        fut = asyncio.run_coroutine_threadsafe(_drop(), self._loop)
        fut.result(timeout=3.0)

    def close(self) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            async def _stop() -> None:
                for conn in list(self._active_conns):
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                self._active_conns.clear()
                if self._server is not None:
                    self._server.close()
                    await self._server.wait_closed()

            try:
                asyncio.run_coroutine_threadsafe(_stop(), loop).result(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=3.0)


class _LoopbackConnectRelay:
    """Minimal loopback HTTP CONNECT proxy for testing SSH pre-proxy chaining."""

    def __init__(self) -> None:
        self.port = 0
        self.connect_targets: list[tuple[str, int]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "_LoopbackConnectRelay":
        ready = threading.Event()

        async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            try:
                while True:
                    chunk = await r.read(65536)
                    if not chunk:
                        break
                    w.write(chunk)
                    await w.drain()
            except OSError:
                pass
            finally:
                try:
                    w.close()
                except OSError:
                    pass

        async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            upstream_w = None
            try:
                head = await reader.readuntil(b"\r\n\r\n")
                first = head.split(b"\r\n", 1)[0].decode("latin-1").split()
                if len(first) != 3 or first[0].upper() != "CONNECT":
                    writer.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                    await writer.drain()
                    return
                host, _, port_s = first[1].rpartition(":")
                target_port = int(port_s)
                self.connect_targets.append((host, target_port))
                upstream_r, upstream_w = await asyncio.open_connection(host, target_port)
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
                await asyncio.gather(_pipe(reader, upstream_w), _pipe(upstream_r, writer))
            except Exception:  # noqa: BLE001
                pass
            finally:
                for w in (upstream_w, writer):
                    if w is not None:
                        try:
                            w.close()
                        except OSError:
                            pass

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            srv = loop.run_until_complete(asyncio.start_server(_handle, "127.0.0.1", 0))
            self._server = srv
            self.port = srv.sockets[0].getsockname()[1]
            ready.set()
            try:
                loop.run_forever()
            finally:
                srv.close()
                loop.close()

        self._thread = threading.Thread(target=_runner, daemon=True)
        self._thread.start()
        ready.wait(timeout=5.0)
        return self

    def close(self) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            async def _stop() -> None:
                if self._server is not None:
                    self._server.close()
                    await self._server.wait_closed()

            try:
                asyncio.run_coroutine_threadsafe(_stop(), loop).result(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=2.0)


def _start_probe_http_server(payload: dict) -> tuple[HTTPServer, str]:
    body = json.dumps(payload).encode("utf-8")

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}/json"


def _start_tcp_echo_server() -> tuple[socket.socket, int, threading.Event]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    srv.settimeout(0.5)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def _serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                data = conn.recv(4096)
                if data:
                    conn.sendall(b"ECHO:" + data)

    threading.Thread(target=_serve, daemon=True).start()
    return srv, port, stop


def _generate_ed25519_pair(passphrase: str | None = None) -> tuple[str, str]:
    key = asyncssh.generate_private_key("ssh-ed25519")
    if passphrase:
        priv = key.export_private_key(format_name="openssh", passphrase=passphrase).decode("utf-8")
    else:
        priv = key.export_private_key(format_name="openssh").decode("utf-8")
    pub = key.export_public_key().decode("utf-8").strip()
    return priv, pub


def test_ssh_parser_uris_and_cli_commands():
    # Standard SSH URI with #label
    p1 = proxy_parser.parse_proxy_text("ssh://root:mysecret@203.0.113.10:2222#Tokyo")
    assert (p1["protocol"], p1["host"], p1["port"], p1["username"], p1["password"], p1["name"]) == (
        "ssh",
        "203.0.113.10",
        2222,
        "root",
        "mysecret",
        "Tokyo",
    )

    # SSH URI omitting port defaults to 22 (and allows key-only without password)
    p2 = proxy_parser.parse_proxy_text("ssh://ubuntu@vps.example.com#SG")
    assert (p2["protocol"], p2["host"], p2["port"], p2["username"], p2["password"], p2["name"]) == (
        "ssh",
        "vps.example.com",
        22,
        "ubuntu",
        None,
        "SG",
    )

    # Password containing @ and #
    p3 = proxy_parser.parse_proxy_text("ssh://alice:p@ss#123@vps.example.com:2200#de")
    assert (p3["protocol"], p3["host"], p3["port"], p3["username"], p3["password"], p3["name"]) == (
        "ssh",
        "vps.example.com",
        2200,
        "alice",
        "p@ss#123",
        "de",
    )

    # OpenSSH CLI invocations (including combined flags and -i path ignored safely)
    p4 = proxy_parser.parse_proxy_text("ssh -D 1080 -ND 1080 -fCN -i ~/.ssh/id_ed25519 -p 2222 ubuntu@vps.example.com")
    assert (p4["protocol"], p4["host"], p4["port"], p4["username"], p4["password"]) == (
        "ssh",
        "vps.example.com",
        2222,
        "ubuntu",
        None,
    )

    p5 = proxy_parser.parse_proxy_text("日本 VPS\nssh -fCNp2202 -l root 198.51.100.7")
    assert (p5["protocol"], p5["host"], p5["port"], p5["username"], p5["name"]) == (
        "ssh",
        "198.51.100.7",
        2202,
        "root",
        "日本 VPS",
    )

    # Leading protocol keyword form
    p6 = proxy_parser.parse_proxy_text("ssh 198.51.100.9 22 root pass123")
    assert (p6["protocol"], p6["host"], p6["port"], p6["username"], p6["password"]) == (
        "ssh",
        "198.51.100.9",
        22,
        "root",
        "pass123",
    )

    # Key-value form with omitted port defaults to 22 for SSH
    p7 = proxy_parser.parse_proxy_text("Protocol: ssh\nHost: vps.example.com\nUsername: deploy")
    assert (p7["protocol"], p7["host"], p7["port"], p7["username"]) == (
        "ssh",
        "vps.example.com",
        22,
        "deploy",
    )


def test_validate_ssh_private_key_security_and_formats():
    plain_pem, _ = _generate_ed25519_pair()
    enc_pem, _ = _generate_ed25519_pair(passphrase="s3cret-phrase")

    assert validate_ssh_private_key(plain_pem).startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert validate_ssh_private_key(enc_pem, "s3cret-phrase").startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert validate_ssh_private_key("") == ""
    assert validate_ssh_private_key(None) == ""

    # Must reject local filesystem paths to prevent LFI
    for path_like in ("/Users/orlando/.ssh/id_ed25519", "~/.ssh/id_rsa", r"C:\Users\admin\.ssh\id_ed25519"):
        with pytest.raises(ValueError, match="不支持填写本地文件路径"):
            validate_ssh_private_key(path_like)

    # Encrypted key without passphrase or with wrong passphrase
    with pytest.raises(ValueError, match="Passphrase"):
        validate_ssh_private_key(enc_pem, None)
    with pytest.raises(ValueError, match="Passphrase"):
        validate_ssh_private_key(enc_pem, "wrong-pass")

    # Malformed PEM & null byte
    with pytest.raises(ValueError):
        validate_ssh_private_key("-----BEGIN OPENSSH PRIVATE KEY-----\ngarbage\n-----END OPENSSH PRIVATE KEY-----")
    with pytest.raises(ValueError):
        validate_ssh_private_key(plain_pem + "\x00")


def test_ssh_proxy_bridge_password_connect_and_auto_reconnect():
    ssh_srv = _LoopbackSshServer(expected_user="alice", expected_password="pw1").start()
    probe_srv, probe_url = _start_probe_http_server(
        {"ip": "203.0.113.77", "country": "JP", "city": "Tokyo", "timezone": "Asia/Tokyo", "org": "AS2516 KDDI"}
    )
    echo_srv, echo_port, echo_stop = _start_tcp_echo_server()
    bridge = proxy_bridge.ProxyBridge(
        {
            "protocol": "ssh",
            "host": "127.0.0.1",
            "port": ssh_srv.port,
            "username": "alice",
            "password": "pw1",
        },
        relay_mode="off",
    ).start()
    try:
        # 1. Plain HTTP GET through SSH dynamic forwarding (two requests reuse 1 SSH connection)
        with httpx.Client(proxy=bridge.url, timeout=8.0, trust_env=False) as client:
            r1 = client.get(probe_url)
            r2 = client.get(probe_url)
        assert r1.status_code == 200 and r1.json()["ip"] == "203.0.113.77"
        assert r2.status_code == 200 and r2.json()["country"] == "JP"
        assert ssh_srv.connection_count == 1
        assert ssh_srv.auth_methods == ["password"]

        # 2. Raw HTTP CONNECT tunnel (HTTPS path) through the same persistent SSH connection
        with socket.create_connection(("127.0.0.1", bridge.port), timeout=5.0) as sock:
            sock.sendall(f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += sock.recv(1024)
            assert head.startswith(b"HTTP/1.1 200")
            sock.sendall(b"ping-over-ssh")
            assert sock.recv(1024) == b"ECHO:ping-over-ssh"
        assert ssh_srv.connection_count == 1

        # 3. Simulate dropped SSH connection -> ProxyBridge auto-reconnects seamlessly
        ssh_srv.drop_active_connections()
        with httpx.Client(proxy=bridge.url, timeout=8.0, trust_env=False) as client:
            r3 = client.get(probe_url)
        assert r3.status_code == 200 and r3.json()["ip"] == "203.0.113.77"
        assert ssh_srv.connection_count == 2
    finally:
        bridge.close()
        echo_stop.set()
        echo_srv.close()
        probe_srv.shutdown()
        probe_srv.server_close()
        ssh_srv.close()


def test_ssh_proxy_bridge_private_key_passphrase_auth_failure_and_forwarding_disabled():
    plain_pem, plain_pub = _generate_ed25519_pair()
    enc_pem, enc_pub = _generate_ed25519_pair(passphrase="key-pass-42")
    wrong_pem, _ = _generate_ed25519_pair()

    ssh_srv = _LoopbackSshServer(
        expected_user="deploy",
        expected_password=None,
        authorized_pubkeys=[plain_pub, enc_pub],
    ).start()
    probe_srv, probe_url = _start_probe_http_server({"ip": "198.51.100.22", "country": "SG"})
    try:
        # Unencrypted Ed25519 key auth
        b1 = proxy_bridge.ProxyBridge(
            {
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "deploy",
                "ssh_private_key": plain_pem,
            },
            relay_mode="off",
        ).start()
        try:
            with httpx.Client(proxy=b1.url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
            assert r.status_code == 200 and r.json()["ip"] == "198.51.100.22"
        finally:
            b1.close()

        # Passphrase-encrypted Ed25519 key auth
        b2 = proxy_bridge.ProxyBridge(
            {
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "deploy",
                "ssh_private_key": enc_pem,
                "ssh_passphrase": "key-pass-42",
            },
            relay_mode="off",
        ).start()
        try:
            with httpx.Client(proxy=b2.url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
            assert r.status_code == 200 and r.json()["country"] == "SG"
        finally:
            b2.close()

        assert set(ssh_srv.auth_methods) == {"publickey"}
        assert len(ssh_srv.auth_methods) >= 2

        # Unauthorized private key -> 502 fail-closed with auth error
        b_bad = proxy_bridge.ProxyBridge(
            {
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "deploy",
                "ssh_private_key": wrong_pem,
            },
            relay_mode="off",
        ).start()
        try:
            with httpx.Client(proxy=b_bad.url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
            assert r.status_code == 502
            assert b_bad.last_error and "SSH 认证失败" in b_bad.last_error
        finally:
            b_bad.close()

        # Server with AllowTcpForwarding no -> crisp actionable error
        ssh_nofwd = _LoopbackSshServer(
            expected_user="deploy",
            expected_password="pw",
            allow_forwarding=False,
        ).start()
        b_nofwd = proxy_bridge.ProxyBridge(
            {
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_nofwd.port,
                "username": "deploy",
                "password": "pw",
            },
            relay_mode="off",
        ).start()
        try:
            with httpx.Client(proxy=b_nofwd.url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
            assert r.status_code == 502
            assert b_nofwd.last_error and "AllowTcpForwarding" in b_nofwd.last_error
        finally:
            b_nofwd.close()
            ssh_nofwd.close()
    finally:
        probe_srv.shutdown()
        probe_srv.server_close()
        ssh_srv.close()


def test_ssh_proxy_bridge_via_preproxy_relay():
    ssh_srv = _LoopbackSshServer(expected_user="relayuser", expected_password="relaypass").start()
    relay_srv = _LoopbackConnectRelay().start()
    probe_srv, probe_url = _start_probe_http_server({"ip": "203.0.113.88", "country": "US"})
    bridge = proxy_bridge.ProxyBridge(
        {
            "protocol": "ssh",
            "host": "127.0.0.1",
            "port": ssh_srv.port,
            "username": "relayuser",
            "password": "relaypass",
        },
        relay_mode="always",
        relay_url=f"http://127.0.0.1:{relay_srv.port}",
        allow_local_relay=True,
    ).start()
    try:
        with httpx.Client(proxy=bridge.url, timeout=8.0, trust_env=False) as client:
            r = client.get(probe_url)
        assert r.status_code == 200 and r.json()["ip"] == "203.0.113.88"
        assert bridge.used_relay is True
        assert ("127.0.0.1", ssh_srv.port) in relay_srv.connect_targets
    finally:
        bridge.close()
        probe_srv.shutdown()
        probe_srv.server_close()
        relay_srv.close()
        ssh_srv.close()


def test_ssh_proxy_checker_and_routed_proxy_url(monkeypatch):
    enc_pem, enc_pub = _generate_ed25519_pair(passphrase="probe-pp")
    ssh_srv = _LoopbackSshServer(
        expected_user="probeuser",
        expected_password="probepass",
        authorized_pubkeys=[enc_pub],
    ).start()
    probe_srv, probe_url = _start_probe_http_server(
        {
            "ip": "203.0.113.99",
            "country": "JP",
            "city": "Tokyo",
            "timezone": "Asia/Tokyo",
            "org": "AS2516 KDDI CORPORATION",
        }
    )
    monkeypatch.setattr(proxy_checker, "_probe_urls_for_channel", lambda channel=None: [probe_url])
    monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: None)
    try:
        # 1. check_proxy with encrypted SSH key + passphrase
        res = proxy_checker.check_proxy(
            "ssh",
            "127.0.0.1",
            ssh_srv.port,
            "probeuser",
            None,
            ssh_private_key=secret_store.encrypt(enc_pem),
            ssh_passphrase=secret_store.encrypt("probe-pp"),
            relay_mode="off",
        )
        assert res["status"] in ("ok", "slow")
        assert res["exit_ip"] == "203.0.113.99"
        assert res["country"] == "JP"
        assert res["timezone"] == "Asia/Tokyo"

        # 2. routed_proxy_url automatically spins up local ProxyBridge for ssh://
        with proxy_checker.routed_proxy_url(f"ssh://probeuser:probepass@127.0.0.1:{ssh_srv.port}") as local_url:
            assert local_url and local_url.startswith("http://127.0.0.1:")
            with httpx.Client(proxy=local_url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
            assert r.status_code == 200 and r.json()["ip"] == "203.0.113.99"
    finally:
        probe_srv.shutdown()
        probe_srv.server_close()
        ssh_srv.close()


def test_ssh_db_migration_lossless(tmp_path):
    db_file = tmp_path / "legacy_pre_ssh.db"
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE proxies (
          id              TEXT PRIMARY KEY,
          name            TEXT NOT NULL,
          protocol        TEXT NOT NULL CHECK (protocol IN ('http','https','socks5','socks5-tls')),
          host            TEXT NOT NULL,
          port            INTEGER NOT NULL,
          username        TEXT,
          password        TEXT,
          exit_ip         TEXT,
          country         TEXT,
          timezone        TEXT,
          latitude        REAL,
          longitude       REAL,
          latency_ms      INTEGER,
          isp_org         TEXT,
          ip_type         TEXT,
          purity_score    INTEGER,
          usage_label     TEXT,
          google_country  TEXT,
          google_status   TEXT,
          google_captcha  INTEGER,
          refresh_url     TEXT NOT NULL DEFAULT '',
          auto_refresh    INTEGER NOT NULL DEFAULT 0,
          relay_mode      TEXT NOT NULL DEFAULT 'inherit',
          relay_url       TEXT NOT NULL DEFAULT '',
          relay_proxy_id  TEXT,
          status          TEXT NOT NULL DEFAULT 'unchecked',
          last_checked_at TEXT,
          created_at      TEXT NOT NULL,
          updated_at      TEXT NOT NULL
        );
        INSERT INTO proxies (id, name, protocol, host, port, status, created_at, updated_at)
        VALUES ('px_old', 'Legacy TLS', 'socks5-tls', 'tls.example.com', 443, 'ok', '2026-01-01', '2026-01-01');
        """
    )

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO proxies (id, name, protocol, host, port, created_at, updated_at) "
            "VALUES ('px_ssh', 'SSH', 'ssh', 'vps.example.com', 22, '2026-01-01', '2026-01-01')"
        )

    conn.executescript(db.SCHEMA)
    migrations._migrate(conn)
    conn.execute(
        "INSERT INTO proxies (id, name, protocol, host, port, username, ssh_private_key, ssh_passphrase, created_at, updated_at) "
        "VALUES ('px_ssh', 'Tokyo VPS', 'ssh', 'vps.example.com', 22, 'root', 'enc:v1:abc', '', '2026-01-01', '2026-01-01')"
    )
    rows = conn.execute("SELECT id, protocol, ssh_private_key FROM proxies ORDER BY id").fetchall()
    assert [(r["id"], r["protocol"], r["ssh_private_key"]) for r in rows] == [
        ("px_old", "socks5-tls", ""),
        ("px_ssh", "ssh", "enc:v1:abc"),
    ]
    conn.close()


def test_ssh_api_crud_encryption_redaction_and_relay_guards(api_client, monkeypatch):
    enc_pem, enc_pub = _generate_ed25519_pair(passphrase="api-pp-99")
    plain_pem, plain_pub = _generate_ed25519_pair()
    ssh_srv = _LoopbackSshServer(
        expected_user="ops",
        expected_password=None,
        authorized_pubkeys=[enc_pub, plain_pub],
    ).start()
    probe_srv, probe_url = _start_probe_http_server(
        {"ip": "203.0.113.55", "country": "US", "city": "Los Angeles", "timezone": "America/Los_Angeles"}
    )
    monkeypatch.setattr(proxy_checker, "_probe_urls_for_channel", lambda channel=None: [probe_url])
    monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: None)

    try:
        # Reject file path as private key
        r_lfi = api_client.post(
            "/api/v1/proxies",
            json={
                "name": "Bad Key Path",
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "ops",
                "ssh_private_key": "/Users/orlando/.ssh/id_ed25519",
            },
        )
        assert r_lfi.status_code == 422

        # Reject missing username or missing both password and key
        r_nouser = api_client.post(
            "/api/v1/proxies",
            json={"name": "No User", "protocol": "ssh", "host": "127.0.0.1", "port": 22, "password": "pw"},
        )
        assert r_nouser.status_code == 422

        r_nocred = api_client.post(
            "/api/v1/proxies",
            json={"name": "No Cred", "protocol": "ssh", "host": "127.0.0.1", "port": 22, "username": "ops"},
        )
        assert r_nocred.status_code == 422

        # Create key+passphrase SSH proxy
        r_create = api_client.post(
            "/api/v1/proxies",
            json={
                "name": "US VPS Key",
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "ops",
                "ssh_private_key": enc_pem,
                "ssh_passphrase": "api-pp-99",
            },
        )
        assert r_create.status_code == 201
        created = r_create.json()["data"]
        proxy_id = created["id"]
        assert created["has_ssh_key"] is True
        assert created["has_ssh_passphrase"] is True
        assert "ssh_private_key" not in created
        assert "ssh_passphrase" not in created

        # Verify SQLite stores encrypted key & passphrase, never plaintext
        with db.session() as conn:
            raw_row = conn.execute(
                "SELECT ssh_private_key, ssh_passphrase FROM proxies WHERE id=?", (proxy_id,)
            ).fetchone()
        assert raw_row["ssh_private_key"].startswith("enc:v1:")
        assert raw_row["ssh_passphrase"].startswith("enc:v1:")
        assert "BEGIN OPENSSH" not in raw_row["ssh_private_key"]
        assert "api-pp-99" not in raw_row["ssh_passphrase"]

        # GET /api/v1/proxies redacts secrets and marks chromium_compatible=True
        listed = [x for x in api_client.get("/api/v1/proxies").json()["data"] if x["id"] == proxy_id][0]
        assert listed["protocol"] == "ssh"
        assert listed["chromium_compatible"] is True
        assert listed["has_ssh_key"] is True
        assert listed["has_ssh_passphrase"] is True
        assert "ssh_private_key" not in listed
        assert "ssh_passphrase" not in listed

        # Allow using an SSH proxy as another proxy's relay_proxy_id (Issue #357)
        r_ssh_relay = api_client.post(
            "/api/v1/proxies",
            json={
                "name": "Landing",
                "protocol": "http",
                "host": "198.51.100.1",
                "port": 8080,
                "relay_mode": "always",
                "relay_proxy_id": proxy_id,
            },
        )
        assert r_ssh_relay.status_code == 201
        landing_data = r_ssh_relay.json()["data"]
        assert landing_data["relay_proxy_id"] == proxy_id
        # Clean up landing so later key-edit assertions operate independently
        assert api_client.delete(f"/api/v1/proxies/{landing_data['id']}").status_code == 200

        # Check saved key-auth SSH proxy end-to-end
        r_chk = api_client.post(f"/api/v1/proxies/{proxy_id}/check")
        assert r_chk.status_code == 200
        chk = r_chk.json()["data"]
        assert chk["status"] in ("ok", "slow")
        assert chk["exit_ip"] == "203.0.113.55"

        # Ad-hoc test with key-auth SSH proxy
        r_test = api_client.post(
            "/api/v1/proxies/test",
            json={
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "ops",
                "ssh_private_key": plain_pem,
                "relay_mode": "off",
            },
        )
        assert r_test.status_code == 200
        assert r_test.json()["data"]["exit_ip"] == "203.0.113.55"

        # PATCH name preserves status and encrypted key; PATCH key resets status to unchecked
        r_rename = api_client.patch(f"/api/v1/proxies/{proxy_id}", json={"name": "US VPS Key Renamed"})
        assert r_rename.status_code == 200
        after_rename = [x for x in api_client.get("/api/v1/proxies").json()["data"] if x["id"] == proxy_id][0]
        assert after_rename["status"] in ("ok", "slow")
        assert after_rename["has_ssh_key"] is True

        # Clearing key without password must fail 422
        r_clear = api_client.patch(f"/api/v1/proxies/{proxy_id}", json={"ssh_private_key": ""})
        assert r_clear.status_code == 422

        # Replacing key resets status to unchecked
        r_rekey = api_client.patch(
            f"/api/v1/proxies/{proxy_id}",
            json={"ssh_private_key": plain_pem, "ssh_passphrase": ""},
        )
        assert r_rekey.status_code == 200
        after_rekey = [x for x in api_client.get("/api/v1/proxies").json()["data"] if x["id"] == proxy_id][0]
        assert after_rekey["status"] == "unchecked"
        assert after_rekey["has_ssh_key"] is True
        assert after_rekey["has_ssh_passphrase"] is False

        # Assign custom SSH proxy to a profile via PUT /api/v1/profiles/{id}/proxy
        prof = api_client.post("/api/v1/profiles", json={"name": "SSH Test Window"}).json()["data"]
        r_assign = api_client.put(
            f"/api/v1/profiles/{prof['id']}/proxy",
            json={
                "mode": "custom",
                "name": "Assigned SSH VPS",
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_srv.port,
                "username": "ops",
                "ssh_private_key": plain_pem,
                "relay_mode": "off",
                "auto_check": True,
            },
        )
        assert r_assign.status_code == 200
        assign_data = r_assign.json()["data"]
        assert assign_data["check"]["exit_ip"] == "203.0.113.55"
        assert assign_data["profile"]["proxy"]["protocol"] == "ssh"
    finally:
        probe_srv.shutdown()
        probe_srv.server_close()
        ssh_srv.close()


def test_standalone_and_bulk_import_js_support_ssh():
    proxy_arg, bridge = standalone._parse_proxy_url("ssh://root:secret@vps.example.com")
    try:
        assert bridge is not None
        assert proxy_arg == bridge.url
        assert bridge.proxy["protocol"] == "ssh"
        assert bridge.proxy["host"] == "vps.example.com"
        assert bridge.proxy["port"] == 22
        assert bridge.proxy["username"] == "root"
        assert bridge.proxy["password"] == "secret"
    finally:
        if bridge is not None:
            bridge.close()

    node = shutil.which("node")
    if not node:
        return
    proxies_js = (Path(__file__).resolve().parents[1] / "web" / "js" / "proxies-bulk-import.js").read_text(encoding="utf-8")
    start = proxies_js.index("class ProxyImportError")
    end = proxies_js.index("let bulkProxyDraft = null;")
    snippet = proxies_js[start:end]
    script = snippet + r"""
const rows = parseProxyImport([
  "ssh://root:pass1@jp.example.com#JP",
  "ssh://ubuntu:pass2@us.example.com:2222",
  "ssh://root@nokey.example.com:22",
].join("\n"), []);
process.stdout.write(JSON.stringify(rows));
"""
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    rows = json.loads(proc.stdout)
    assert rows[0]["status"] == "valid"
    assert (rows[0]["item"]["protocol"], rows[0]["item"]["port"], rows[0]["item"]["name"]) == ("ssh", 22, "JP")
    assert rows[1]["status"] == "valid"
    assert (rows[1]["item"]["protocol"], rows[1]["item"]["port"]) == ("ssh", 2222)
    assert rows[2]["status"] == "invalid"
    assert "密码" in rows[2]["reason"]


def test_proxy_over_ssh_tunnel_http_socks5_ssh_and_api_end_to_end(api_client, monkeypatch):
    """Issue #357: real Local -> SSH Tunnel -> HTTP / SOCKS5 / SSH proxy chaining + fail-closed checks."""
    import base64
    import select
    import struct
    from moltskin.services.core import proxy_settings

    def _pipe_sockets(s1: socket.socket, s2: socket.socket) -> None:
        try:
            while True:
                rlist, _, _ = select.select([s1, s2], [], [], 5.0)
                if not rlist:
                    break
                for src in rlist:
                    dst = s2 if src is s1 else s1
                    data = src.recv(65536)
                    if not data:
                        return
                    dst.sendall(data)
        except OSError:
            pass
        finally:
            for s in (s1, s2):
                try:
                    s.close()
                except OSError:
                    pass

    # 1. URL parsing & remote-SSH-to-loopback can_relay_target policy
    parsed_ssh = proxy_settings.parse_relay_url("ssh://ops:pass123@203.0.113.10")
    assert parsed_ssh is not None
    assert (parsed_ssh["protocol"], parsed_ssh["host"], parsed_ssh["port"]) == ("ssh", "203.0.113.10", 22)
    assert proxy_settings.validate_custom_relay_url("ssh://ops:pass123@203.0.113.10") == "ssh://ops:pass123@203.0.113.10:22"
    with pytest.raises(ValueError, match="密码"):
        proxy_settings.validate_custom_relay_url("ssh://ops@203.0.113.10:22")
    # Remote SSH jump host may safely forward to a proxy listening on its own loopback / VPC
    assert proxy_settings.can_relay_target("127.0.0.1", 3128, "ssh://ops:pw@203.0.113.10:22") is True
    assert proxy_settings.can_relay_target("10.0.0.5", 1080, "ssh://ops:pw@203.0.113.10:22") is True
    # Local HTTP proxy still blocks loopback target when allow_local=False; self-loop always blocked
    assert proxy_settings.can_relay_target("127.0.0.1", 3128, "http://127.0.0.1:7897") is False
    assert proxy_settings.can_relay_target("203.0.113.10", 22, "ssh://ops:pw@203.0.113.10:22") is False

    # 2. Target HTTP probe server
    probe_hits: list[str] = []

    class _ProbeHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            probe_hits.append(self.path)
            body = json.dumps({
                "ip": "198.51.100.77",
                "country": "JP",
                "timezone": "Asia/Tokyo",
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    probe_srv = HTTPServer(("127.0.0.1", 0), _ProbeHandler)
    probe_port = probe_srv.server_address[1]
    threading.Thread(target=probe_srv.serve_forever, daemon=True).start()

    # 3. Authenticated HTTP landing proxy (supports absolute-URI GET + CONNECT)
    http_proxy_hits = 0

    class _AuthHttpProxy(BaseHTTPRequestHandler):
        def _check_auth(self) -> bool:
            expected = "Basic " + base64.b64encode(b"huser:hpass").decode("ascii")
            return self.headers.get("Proxy-Authorization") == expected

        def do_GET(self):
            nonlocal http_proxy_hits
            if not self._check_auth():
                self.send_response(407)
                self.send_header("Proxy-Authenticate", 'Basic realm="test"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            http_proxy_hits += 1
            resp = httpx.get(self.path, timeout=5.0, trust_env=False)
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_CONNECT(self):
            nonlocal http_proxy_hits
            if not self._check_auth():
                self.send_response(407)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            http_proxy_hits += 1
            host, _, port_s = self.path.rpartition(":")
            upstream = socket.create_connection((host, int(port_s)), timeout=5.0)
            self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            self.wfile.flush()
            _pipe_sockets(self.connection, upstream)

        def log_message(self, *args):
            pass

    http_proxy_srv = HTTPServer(("127.0.0.1", 0), _AuthHttpProxy)
    http_proxy_port = http_proxy_srv.server_address[1]
    threading.Thread(target=http_proxy_srv.serve_forever, daemon=True).start()

    # 4. Authenticated SOCKS5 landing proxy
    socks5_hits = 0
    socks5_stop = threading.Event()
    socks5_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    socks5_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    socks5_sock.bind(("127.0.0.1", 0))
    socks5_port = socks5_sock.getsockname()[1]
    socks5_sock.listen(16)
    socks5_sock.settimeout(0.2)

    def _serve_socks5():
        nonlocal socks5_hits

        def _handle(conn: socket.socket):
            nonlocal socks5_hits
            try:
                conn.settimeout(5.0)
                hdr = conn.recv(2)
                if len(hdr) < 2 or hdr[0] != 5:
                    return
                methods = conn.recv(hdr[1])
                if 2 not in methods:
                    conn.sendall(b"\x05\xff")
                    return
                conn.sendall(b"\x05\x02")
                ver = conn.recv(1)
                if ver != b"\x01":
                    return
                ulen = conn.recv(1)[0]
                u = conn.recv(ulen).decode("utf-8")
                plen = conn.recv(1)[0]
                p = conn.recv(plen).decode("utf-8")
                if (u, p) != ("suser", "spass"):
                    conn.sendall(b"\x01\x01")
                    return
                conn.sendall(b"\x01\x00")
                req = conn.recv(4)
                atyp = req[3]
                if atyp == 1:
                    dst_host = socket.inet_ntoa(conn.recv(4))
                elif atyp == 3:
                    dlen = conn.recv(1)[0]
                    dst_host = conn.recv(dlen).decode("utf-8")
                else:
                    conn.sendall(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
                    return
                dst_port = struct.unpack("!H", conn.recv(2))[0]
                upstream = socket.create_connection((dst_host, dst_port), timeout=5.0)
                socks5_hits += 1
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
                _pipe_sockets(conn, upstream)
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

        while not socks5_stop.is_set():
            try:
                c, _ = socks5_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=_handle, args=(c,), daemon=True).start()

    threading.Thread(target=_serve_socks5, daemon=True).start()

    # 5. In-process SSH jump server (supports BOTH password and encrypted Ed25519 key)
    client_key = asyncssh.generate_private_key("ssh-ed25519")
    pub_openssh = client_key.export_public_key("openssh").decode("utf-8")
    enc_pem = client_key.export_private_key("openssh", passphrase="jump-pp").decode("utf-8")

    ssh_jump = _LoopbackSshServer(
        expected_user="jumpuser",
        expected_password="jumppass",
        authorized_pubkeys=[pub_openssh],
    ).start()

    # Second SSH server for 2-hop SSH -> SSH test
    ssh_exit = _LoopbackSshServer(
        expected_user="exituser",
        expected_password="exitpass",
    ).start()

    # Disabled-forwarding SSH server for fail-closed verification
    ssh_nofwd = _LoopbackSshServer(
        expected_user="nofwd",
        expected_password="pw",
        allow_forwarding=False,
    ).start()

    try:
        # Case A: ProxyBridge Local -> SSH Tunnel (password relay_url) -> Auth HTTP Proxy -> Target
        bridge_http = proxy_bridge.ProxyBridge(
            {
                "protocol": "http",
                "host": "127.0.0.1",
                "port": http_proxy_port,
                "username": "huser",
                "password": "hpass",
            },
            relay_mode="always",
            relay_url=f"ssh://jumpuser:jumppass@127.0.0.1:{ssh_jump.port}",
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge_http.url, timeout=8.0, trust_env=False) as client:
                r1 = client.get(f"http://127.0.0.1:{probe_port}/over-ssh-http-1")
                r2 = client.get(f"http://127.0.0.1:{probe_port}/over-ssh-http-2")
                assert r1.status_code == 200 and r1.json()["ip"] == "198.51.100.77"
                assert r2.status_code == 200 and r2.json()["ip"] == "198.51.100.77"
            assert bridge_http.used_relay is True
            assert http_proxy_hits >= 2
            assert ("127.0.0.1", http_proxy_port) in ssh_jump.forwarded_targets
            # Multiplexed: 2 requests reused 1 SSH jump connection
            assert ssh_jump.connection_count == 1
        finally:
            bridge_http.close()

        # Case B: ProxyBridge Local -> SSH Tunnel (Ed25519 key+passphrase relay_config) -> Auth SOCKS5 -> Target
        bridge_socks = proxy_bridge.ProxyBridge(
            {
                "protocol": "socks5",
                "host": "127.0.0.1",
                "port": socks5_port,
                "username": "suser",
                "password": "spass",
            },
            relay_mode="always",
            relay_config={
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_jump.port,
                "username": "jumpuser",
                "password": None,
                "ssh_private_key": enc_pem,
                "ssh_passphrase": "jump-pp",
                "url": f"ssh://127.0.0.1:{ssh_jump.port}",
            },
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge_socks.url, timeout=8.0, trust_env=False) as client:
                r = client.get(f"http://127.0.0.1:{probe_port}/over-ssh-socks5")
                assert r.status_code == 200 and r.json()["ip"] == "198.51.100.77"
            assert bridge_socks.used_relay is True
            assert socks5_hits >= 1
            assert ("127.0.0.1", socks5_port) in ssh_jump.forwarded_targets
            assert "publickey" in ssh_jump.auth_methods
        finally:
            bridge_socks.close()

        # Case C: 2-hop SSH Jump -> Target SSH Exit -> Target HTTP
        bridge_ssh2 = proxy_bridge.ProxyBridge(
            {
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_exit.port,
                "username": "exituser",
                "password": "exitpass",
            },
            relay_mode="always",
            relay_url=f"ssh://jumpuser:jumppass@127.0.0.1:{ssh_jump.port}",
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge_ssh2.url, timeout=8.0, trust_env=False) as client:
                r = client.get(f"http://127.0.0.1:{probe_port}/over-ssh-ssh")
                assert r.status_code == 200 and r.json()["ip"] == "198.51.100.77"
            assert bridge_ssh2.used_relay is True
            assert ("127.0.0.1", ssh_exit.port) in ssh_jump.forwarded_targets
            assert ("127.0.0.1", probe_port) in ssh_exit.forwarded_targets
        finally:
            bridge_ssh2.close()

        # Case D: Fail-closed when SSH relay auth fails or AllowTcpForwarding is disabled (must NOT hit SOCKS5 directly)
        prev_socks_hits = socks5_hits
        bridge_fail_auth = proxy_bridge.ProxyBridge(
            {
                "protocol": "socks5",
                "host": "127.0.0.1",
                "port": socks5_port,
                "username": "suser",
                "password": "spass",
            },
            relay_mode="always",
            relay_url=f"ssh://jumpuser:WRONGPASS@127.0.0.1:{ssh_jump.port}",
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge_fail_auth.url, timeout=6.0, trust_env=False) as client:
                resp = client.get(f"http://127.0.0.1:{probe_port}/must-fail-auth")
                assert resp.status_code == 502
            assert bridge_fail_auth.last_error and "前置 SSH 隧道认证失败" in bridge_fail_auth.last_error
            assert socks5_hits == prev_socks_hits
        finally:
            bridge_fail_auth.close()

        bridge_nofwd = proxy_bridge.ProxyBridge(
            {
                "protocol": "socks5",
                "host": "127.0.0.1",
                "port": socks5_port,
                "username": "suser",
                "password": "spass",
            },
            relay_mode="always",
            relay_url=f"ssh://nofwd:pw@127.0.0.1:{ssh_nofwd.port}",
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge_nofwd.url, timeout=6.0, trust_env=False) as client:
                resp = client.get(f"http://127.0.0.1:{probe_port}/must-fail-nofwd")
                assert resp.status_code == 502
            assert bridge_nofwd.last_error and "AllowTcpForwarding" in bridge_nofwd.last_error
            assert socks5_hits == prev_socks_hits
        finally:
            bridge_nofwd.close()

        # Case E: Full API CRUD + /api/v1/proxies/{id}/check + /api/v1/proxies/preproxy/probe with key-auth SSH relay_proxy_id
        monkeypatch.setattr(proxy_checker, "_probe_urls_for_channel", lambda ch=None: [f"http://127.0.0.1:{probe_port}/api-check"])
        monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: None)
        orig_check = proxy_checker.check_proxy

        def _check_allow_local(*args, **kwargs):
            kwargs.setdefault("allow_local_relay", True)
            return orig_check(*args, **kwargs)

        monkeypatch.setattr(proxy_checker, "check_proxy", _check_allow_local)

        ssh_node = api_client.post(
            "/api/v1/proxies",
            json={
                "name": "JP Jump SSH Key",
                "protocol": "ssh",
                "host": "127.0.0.1",
                "port": ssh_jump.port,
                "username": "jumpuser",
                "ssh_private_key": enc_pem,
                "ssh_passphrase": "jump-pp",
                "relay_mode": "off",
            },
        ).raise_for_status().json()["data"]

        socks_landing = api_client.post(
            "/api/v1/proxies",
            json={
                "name": "SOCKS5 over SSH",
                "protocol": "socks5",
                "host": "127.0.0.1",
                "port": socks5_port,
                "username": "suser",
                "password": "spass",
                "relay_mode": "always",
                "relay_proxy_id": ssh_node["id"],
            },
        ).raise_for_status().json()["data"]
        assert socks_landing["relay_proxy_id"] == ssh_node["id"]

        r_check = api_client.post(f"/api/v1/proxies/{socks_landing['id']}/check").raise_for_status().json()["data"]
        assert r_check["status"] in ("ok", "slow")
        assert r_check["exit_ip"] == "198.51.100.77"
        assert r_check["via_system_proxy"] is True
        assert r_check["system_proxy"] == f"ssh://127.0.0.1:{ssh_jump.port}"

        # Probe standalone ssh:// preproxy URL via /api/v1/proxies/preproxy/probe
        r_preprobe = api_client.post(
            "/api/v1/proxies/preproxy/probe",
            json={"relay_url": f"ssh://jumpuser:jumppass@127.0.0.1:{ssh_jump.port}"},
        ).raise_for_status().json()["data"]
        assert r_preprobe["status"] in ("ok", "slow")
        assert r_preprobe["exit_ip"] == "198.51.100.77"
        assert r_preprobe["relay_url"] == f"ssh://127.0.0.1:{ssh_jump.port}"
    finally:
        socks5_stop.set()
        try:
            socks5_sock.close()
        except OSError:
            pass
        http_proxy_srv.shutdown()
        http_proxy_srv.server_close()
        probe_srv.shutdown()
        probe_srv.server_close()
        ssh_jump.close()
        ssh_exit.close()
        ssh_nofwd.close()


def test_socks5_tls_over_ssh_tunnel_real_tls_handshake(tmp_path: Path, monkeypatch):
    """Issue #357: real Local -> SSH Tunnel -> SOCKS5-TLS proxy (verifies wrap_stream_with_tls)."""
    import ssl
    from tests.test_socks5_tls_proxy import _LoopbackTlsSocks5Server, _generate_localhost_cert

    cert_path, key_path = _generate_localhost_cert(tmp_path)
    client_ctx = ssl.create_default_context(cafile=str(cert_path))
    monkeypatch.setattr(proxy_bridge.ssl, "create_default_context", lambda *a, **kw: client_ctx)

    probe_srv, probe_url = _start_probe_http_server({"ip": "198.51.100.88", "country": "DE"})
    tls_socks = _LoopbackTlsSocks5Server(
        cert_path, key_path, expected_user="tlsuser", expected_pass="tlspass"
    ).start()
    ssh_jump = _LoopbackSshServer(expected_user="jump", expected_password="pw").start()
    try:
        bridge = proxy_bridge.ProxyBridge(
            {
                "protocol": "socks5-tls",
                "host": "127.0.0.1",
                "port": tls_socks.port,
                "username": "tlsuser",
                "password": "tlspass",
            },
            relay_mode="always",
            relay_url=f"ssh://jump:pw@127.0.0.1:{ssh_jump.port}",
            allow_local_relay=True,
        ).start()
        try:
            with httpx.Client(proxy=bridge.url, timeout=8.0, trust_env=False) as client:
                r = client.get(probe_url)
                assert r.status_code == 200
                assert r.json()["ip"] == "198.51.100.88"
            assert bridge.used_relay is True
            assert ("127.0.0.1", tls_socks.port) in ssh_jump.forwarded_targets
            assert tls_socks.tls_handshakes >= 1
            assert tls_socks.authed_requests >= 1
        finally:
            bridge.close()
    finally:
        tls_socks.close()
        ssh_jump.close()
        probe_srv.shutdown()
        probe_srv.server_close()


def _host_key_line(key: asyncssh.SSHKey) -> str:
    return " ".join(key.export_public_key("openssh").decode("ascii").split()[:2])


def _pins() -> dict[str, str]:
    with db.session() as conn:
        return {r["endpoint"]: r["host_key"] for r in conn.execute("SELECT endpoint, host_key FROM ssh_known_hosts")}


def _bridge_status(bridge: proxy_bridge.ProxyBridge, url: str) -> int:
    with httpx.Client(proxy=bridge.url, timeout=15.0, trust_env=False) as client:
        return client.get(url).status_code


@pytest.fixture
def ssh_servers():
    """Start loopback SSH servers; ``replace`` puts one with another host key on the same port."""
    running: list[_LoopbackSshServer] = []

    def start(**kwargs) -> _LoopbackSshServer:
        server = _LoopbackSshServer(**kwargs).start()
        running.append(server)
        return server

    def replace(server: _LoopbackSshServer, **kwargs) -> _LoopbackSshServer:
        server.drop_active_connections()
        server.close()
        return start(port=server.port, **kwargs)

    start.replace = replace
    yield start
    for server in running:
        server.close()


@pytest.fixture
def probe_url():
    server, url = _start_probe_http_server({"ip": "203.0.113.77", "country": "JP", "timezone": "Asia/Tokyo"})
    yield url
    server.shutdown()
    server.server_close()


def _ssh_node(server: _LoopbackSshServer) -> dict:
    return {
        "protocol": "ssh",
        "host": "127.0.0.1",
        "port": server.port,
        "username": server.expected_user,
        "password": server.expected_password,
    }


def test_changed_ssh_host_key_is_refused_until_the_user_accepts_it(api_client, monkeypatch, ssh_servers, probe_url):
    monkeypatch.setattr(proxy_checker, "_probe_urls_for_channel", lambda channel=None: [probe_url])
    monkeypatch.setattr(proxy_checker, "_system_proxy_url", lambda: None)
    server = ssh_servers()
    endpoint = f"127.0.0.1:{server.port}"
    created = api_client.post("/api/v1/proxies", json={"name": "vps", **_ssh_node(server)}).json()["data"]
    check = f"/api/v1/proxies/{created['id']}/check"
    trust = "/api/v1/security/ssh-host-keys/trust"

    first = api_client.post(check).json()["data"]
    assert first["status"] in ("ok", "slow") and "ssh_host_key_change" not in first
    assert _pins() == {endpoint: _host_key_line(server.host_keys[0])}

    impostor = ssh_servers.replace(server)
    refused = api_client.post(check).json()["data"]
    change = refused["ssh_host_key_change"]
    assert refused["status"] == "failed" and "主机密钥已变更" in refused["error"]
    assert change == {
        "endpoint": endpoint,
        "saved_fingerprint": server.host_keys[0].get_fingerprint(),
        "fingerprint": impostor.host_keys[0].get_fingerprint(),
    }
    relay_url = f"ssh://{impostor.expected_user}:{impostor.expected_password}@{endpoint}"
    for path, body in (("test", _ssh_node(impostor)), ("preproxy/probe", {"relay_url": relay_url})):
        result = api_client.post(f"/api/v1/proxies/{path}", json=body).json()["data"]
        assert result["ssh_host_key_change"] == change
    assert impostor.passwords_received == 0

    # Only the key that was shown can be accepted, and only by the user.
    accept = {"endpoint": endpoint, "fingerprint": change["fingerprint"]}
    assert api_client.post(trust, json={**accept, "fingerprint": change["saved_fingerprint"]}).status_code == 409
    assert api_client.post(trust, json=accept, headers={"X-Moltskin-Agent": "test"}).status_code == 403
    scoped = api_client.post("/api/v1/auth/tokens", json={"name": "agent", "scopes": ["browser-control"]}).json()["data"]
    assert api_client.post(trust, json=accept, headers={"Authorization": f"Bearer {scoped['token']}"}).status_code == 403
    assert api_client.post(check).json()["data"]["status"] == "failed"
    assert impostor.passwords_received == 0

    assert api_client.post(trust, json=accept).status_code == 200
    assert api_client.post(trust, json=accept).status_code == 409
    assert _pins() == {endpoint: _host_key_line(impostor.host_keys[0])}
    assert api_client.post(check).json()["data"]["status"] in ("ok", "slow")


@pytest.mark.parametrize("with_database", [True, False])
def test_running_ssh_bridge_does_not_reconnect_to_another_host_key(data_dir, ssh_servers, probe_url, with_database):
    if with_database:
        db.init_db()
    server = ssh_servers()
    bridge = proxy_bridge.ProxyBridge(_ssh_node(server), relay_mode="off").start()
    try:
        assert _bridge_status(bridge, probe_url) == 200
        impostor = ssh_servers.replace(server)
        assert _bridge_status(bridge, probe_url) == 502
        assert "主机密钥已变更" in bridge.last_error
        assert impostor.passwords_received == 0
        ssh_servers.replace(impostor, host_keys=server.host_keys)
        assert _bridge_status(bridge, probe_url) == 200
    finally:
        bridge.close()
    assert (data_dir / "moltskin.db").exists() is with_database  # the standalone launcher has none


@pytest.mark.parametrize("relay_mode", ["always", "auto"])
def test_changed_host_key_of_ssh_jump_host_is_refused(data_dir, ssh_servers, probe_url, relay_mode):
    db.init_db()
    jump, target = ssh_servers(), ssh_servers()
    # Nothing answers on the direct route, so "auto" needs the jump host too.
    node = _ssh_node(target)
    options = {"relay_mode": "always", "relay_config": _ssh_node(jump), "allow_local_relay": True}
    bridge = proxy_bridge.ProxyBridge(node, **options).start()
    try:
        assert _bridge_status(bridge, probe_url) == 200
    finally:
        bridge.close()

    impostor = ssh_servers.replace(jump)
    if relay_mode == "auto":
        target.close()
    target.passwords_received = 0
    bridge = proxy_bridge.ProxyBridge(node, **{**options, "relay_mode": relay_mode}).start()
    try:
        assert _bridge_status(bridge, probe_url) == 502
        assert "前置 SSH 隧道主机密钥已变更" in bridge.last_error
    finally:
        bridge.close()
    assert (impostor.passwords_received, target.passwords_received) == (0, 0)


def test_same_private_address_behind_two_jump_hosts_has_two_pins(data_dir, ssh_servers, probe_url):
    db.init_db()
    jump_a, jump_b, machine_a = ssh_servers(), ssh_servers(), ssh_servers()

    def status_via(jump: _LoopbackSshServer, target: _LoopbackSshServer) -> int:
        bridge = proxy_bridge.ProxyBridge(
            _ssh_node(target), relay_mode="always", relay_config=_ssh_node(jump), allow_local_relay=True
        ).start()
        try:
            return _bridge_status(bridge, probe_url)
        finally:
            bridge.close()

    assert status_via(jump_a, machine_a) == 200
    machine_b = ssh_servers.replace(machine_a)
    assert status_via(jump_b, machine_b) == 200
    assert status_via(jump_a, machine_b) == 502
    address = f"127.0.0.1:{machine_a.port}"
    pins = _pins()
    assert pins[f"{address} via 127.0.0.1:{jump_a.port}"] == _host_key_line(machine_a.host_keys[0])
    assert pins[f"{address} via 127.0.0.1:{jump_b.port}"] == _host_key_line(machine_b.host_keys[0])


def test_public_server_keeps_its_pin_behind_a_jump_host(data_dir, monkeypatch, ssh_servers, probe_url):
    db.init_db()
    jump, server = ssh_servers(), ssh_servers()
    monkeypatch.setattr(proxy_bridge.proxy_settings, "is_local_or_non_global_host", lambda host: False)
    ssh_known_hosts.remember(f"127.0.0.1:{server.port}", _host_key_line(asyncssh.generate_private_key("ssh-ed25519")))
    bridge = proxy_bridge.ProxyBridge(
        _ssh_node(server), relay_mode="always", relay_config=_ssh_node(jump), allow_local_relay=True
    ).start()
    try:
        assert _bridge_status(bridge, probe_url) == 502
        assert "SSH 主机密钥已变更" in bridge.last_error
    finally:
        bridge.close()
    assert (jump.passwords_received, server.passwords_received) == (1, 0)


def test_refusals_of_similar_endpoints_are_not_mixed_up(caplog):
    keys = [_host_key_line(asyncssh.generate_private_key("ssh-ed25519")) for _ in range(3)]
    names = ["203.0.113.10:22", "203.0.113.10:22 via 198.51.100.1:22", "203.0.113.10:2222", "198.51.100.1:22"]
    errors = {name: ssh_known_hosts.refuse(name, keys[i % 2], keys[2]) for i, name in enumerate(names)}
    ssh_known_hosts.refuse(names[0], keys[0], keys[2])
    for i, name in enumerate(names):
        assert ssh_known_hosts.refusal_in(f"SSH {errors[name]}") == {
            "endpoint": name,
            "saved_fingerprint": ssh_known_hosts.fingerprint(keys[i % 2]),
            "fingerprint": ssh_known_hosts.fingerprint(keys[2]),
        }
    assert ssh_known_hosts.refusal_in("SSH 认证失败") is None and ssh_known_hosts.refusal_in(None) is None
    assert len(caplog.records) == len(names)  # one warning per change, however often a page retries


def test_pinned_host_key_survives_additional_server_keys(data_dir, ssh_servers, probe_url):
    db.init_db()
    rsa = asyncssh.generate_private_key("ssh-rsa", key_size=2048)
    server = ssh_servers(host_keys=[rsa])
    for keys in ([rsa], [asyncssh.generate_private_key("ssh-ed25519"), rsa]):
        server = ssh_servers.replace(server, host_keys=keys)
        bridge = proxy_bridge.ProxyBridge(_ssh_node(server), relay_mode="off").start()
        try:
            assert _bridge_status(bridge, probe_url) == 200, bridge.last_error
        finally:
            bridge.close()
    assert list(_pins().values()) == [_host_key_line(rsa)]


def test_unreadable_or_conflicting_host_key_store_fails_closed(data_dir, monkeypatch, ssh_servers, probe_url):
    db.init_db()
    server = ssh_servers()

    def status() -> tuple[int, str]:
        bridge = proxy_bridge.ProxyBridge(_ssh_node(server), relay_mode="off").start()
        try:
            return _bridge_status(bridge, probe_url), bridge.last_error or ""
        finally:
            bridge.close()

    def broken(_endpoint: str) -> str:
        raise sqlite3.DatabaseError("database disk image is malformed")

    with monkeypatch.context() as patch:
        patch.setattr(ssh_known_hosts, "lookup", broken)
        code, error = status()
    assert code == 502 and "无法读取已保存的 SSH 主机密钥" in error
    assert server.passwords_received == 0

    # Another connection pinned a different key between our lookup and our login.
    other = _host_key_line(asyncssh.generate_private_key("ssh-ed25519"))
    ssh_known_hosts.remember(f"127.0.0.1:{server.port}", other)
    with monkeypatch.context() as patch:
        patch.setattr(ssh_known_hosts, "lookup", lambda _endpoint: "")
        code, error = status()
    assert code == 502 and "主机密钥已变更" in error
    assert list(_pins().values()) == [other]


def test_existing_database_gains_ssh_known_hosts_table(data_dir):
    db.init_db()
    with db.session() as conn:
        conn.execute("DROP TABLE ssh_known_hosts")
        conn.execute("DELETE FROM settings WHERE key='_db_schema_signature'")
    assert ssh_known_hosts.lookup("203.0.113.10:22") == ""
    db.init_db()
    assert _pins() == {}
