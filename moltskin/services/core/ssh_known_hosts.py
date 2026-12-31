"""Host keys of SSH servers: trusted on first use, pinned afterwards.

The equivalent of OpenSSH's ``known_hosts``, kept in the panel database. Keys are filed
under an *endpoint*: ``host:port`` for every route to a public server, but ``host:port via
jump:port`` for a private address behind an SSH jump host, because that address can be a
different machine behind each jump host.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import sqlite3
import threading

from . import config, db, proxy_settings

_log = logging.getLogger(__name__)
_MAX_REFUSALS = 256
_refusals: dict[str, dict[str, str]] = {}
_refusals_lock = threading.Lock()


def endpoint(host: str, port: int, via: str = "") -> str:
    name = f"{proxy_settings.normalize_host(str(host))}:{int(port)}"
    return f"{name} via {via}" if via else name


def fingerprint(host_key: str) -> str:
    """``SHA256:...`` as printed by ``ssh-keygen -lf``, for an ``algorithm base64`` line."""
    digest = hashlib.sha256(base64.b64decode(host_key.split()[1])).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def lookup(name: str) -> str:
    """Return the pinned key, or "" when there is none. Any other failure is raised: do not connect."""
    if not config.DB_PATH.is_file():  # the standalone launcher runs without a database
        return ""
    try:
        with db.session() as conn:
            row = conn.execute("SELECT host_key FROM ssh_known_hosts WHERE endpoint=?", (name,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return ""
        raise
    return row["host_key"] if row else ""


def remember(name: str, host_key: str) -> str:
    """Pin the key of a server seen for the first time and return the key that is pinned now.

    The result differs from *host_key* when another connection pinned a different key first.
    """
    if not config.DB_PATH.is_file():
        return host_key
    try:
        with db.session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO ssh_known_hosts(endpoint, host_key, created_at) VALUES (?, ?, ?)",
                (name, host_key, db.now()),
            )
            row = conn.execute("SELECT host_key FROM ssh_known_hosts WHERE endpoint=?", (name,)).fetchone()
        return row["host_key"]
    except sqlite3.Error as exc:
        # The caller still holds the key in memory; the next session gets another chance to store it.
        _log.warning("Could not store the SSH host key of %s: %s", name, exc)
        return host_key


def refuse(name: str, pinned: str, offered: str) -> str:
    """Note a changed key, so that the user can review and accept it. Returns the error text."""
    saved, current = fingerprint(pinned), fingerprint(offered)
    message = f"主机密钥已变更，已拒绝连接 {name}（已保存 {saved}，当前 {current}）"
    with _refusals_lock:
        previous = _refusals.pop(name, None)
        _refusals[name] = {"message": message, "host_key": offered, "saved": saved, "current": current}
        while len(_refusals) > _MAX_REFUSALS:
            del _refusals[next(iter(_refusals))]
    if previous is None or previous["message"] != message:  # a page retries many times
        _log.warning(
            "SSH host key of %s changed (saved %s, current %s); connection refused. "
            "Check the proxy in the panel to review the new key.", name, saved, current,
        )
    return message


def refusal_in(error: str | None) -> dict[str, str] | None:
    """Return the endpoint and both fingerprints if *error* contains the text of a refusal."""
    with _refusals_lock:
        for name, refusal in _refusals.items():
            if refusal["message"] in (error or ""):
                return {
                    "endpoint": name,
                    "saved_fingerprint": refusal["saved"],
                    "fingerprint": refusal["current"],
                }
    return None


def trust(name: str, accepted_fingerprint: str) -> bool:
    """Pin the refused key the user has just reviewed. False when that key is not the one on file."""
    with _refusals_lock:
        refusal = _refusals.get(name)
        if refusal is None or refusal["current"] != accepted_fingerprint:
            return False
    with db.session() as conn:
        conn.execute(
            "INSERT INTO ssh_known_hosts(endpoint, host_key, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(endpoint) DO UPDATE SET host_key=excluded.host_key, created_at=excluded.created_at",
            (name, refusal["host_key"], db.now()),
        )
    with _refusals_lock:
        if _refusals.get(name) is refusal:
            del _refusals[name]
    db.log("ssh.host_key_trusted", None, {"endpoint": name, "fingerprint": accepted_fingerprint})
    return True
