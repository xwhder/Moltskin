"""本地 API token、细粒度 Scope 授权与每环境 ACL 及回环安全边界校验。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlparse

from . import config, db

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

VALID_SCOPES: frozenset[str] = frozenset({
    "read-only",
    "browser-control",
    "cookies",
    "evaluate",
    "vault",
    "update",
    "admin",
})

_PROFILE_ID_RE = re.compile(r"^/api/v1/profiles/(pf_[A-Za-z0-9_-]+)(?:/|$)")
_ANY_PATH_PROFILE_ID_RE = re.compile(r"/(pf_[A-Za-z0-9_-]+)(?=/|$)")
_PROFILE_ID_TOKEN_RE = re.compile(r"^pf_[A-Za-z0-9_-]+$")
_PROFILE_COLLECTION_SEGMENTS = frozenset({
    "batch",
    "batch-async",
    "batch-proxy",
    "clear-cache",
    "daily-check",
    "reorder",
    "preset-preview",
})
_PROFILE_ID_KEYS = frozenset({
    "profile_id",
    "profile_ids",
    "pool_profile_ids",
    "scout_profile_id",
    "store_profile_id",
    "source_id",
    "source_profile_id",
    "target_profile_id",
    "pinned_profile_ids",
    "selected_profile_ids",
    "email_profile_id",
    "bound_email_profile_id",
    "browser_id",
    "browserId",
    "browserIds",
    "user_id",
})
_GENERIC_ID_ACL_PREFIXES = (
    "/api/v1/profiles/batch",
    "/api/v1/profiles/daily-check",
    "/api/v1/profiles/reorder",
    "/api/v1/profiles/clear-cache",
    "/api/v1/trash/profiles/",
    "/api/v1/warmup/batch",
    "/api/v1/windows/arrange",
)
_GLOBAL_ROUTES_DENIED_FOR_PROFILE_ACL = frozenset({
    ("POST", "/api/v1/profiles"),
    ("DELETE", "/api/v1/trash/profiles"),
    ("POST", "/api/v1/agent/chat"),
    ("POST", "/api/v1/agent/confirm"),
    ("POST", "/api/v1/ai-web"),
    ("POST", "/api/v1/ai-web/import"),
    ("POST", "/api/v1/ext/ai-accounts/accounts"),
    ("POST", "/api/v1/ext/ai-accounts/accounts/discover"),
    ("POST", "/api/v1/compat/adspower/api/v1/user/create"),
    ("POST", "/api/v1/compat/adspower/api/v1/group/create"),
    ("POST", "/api/v1/compat/adspower/api/v1/group/update"),
})
# Global resource prefixes where a profile-scoped token MUST ALWAYS be denied on any mutation,
# REGARDLESS of whether the caller smuggles a whitelisted `profile_id` in query/body (Issue #153).
# Path-bound profile sub-routes below these prefixes are explicitly excluded in `_is_path_bound_profile_route`.
_UNCONDITIONAL_GLOBAL_MUTATION_PREFIXES = (
    "/api/v1/proxies",
    "/api/v1/network",
    "/api/v1/groups",
    "/api/v1/schedules",
    "/api/v1/memory-pool",
    "/api/v1/agent",
    "/api/v1/extensions",
    "/api/v1/plugins",
    "/api/v1/tags",
    "/api/v1/bookmarks",
    "/api/v1/webhooks",
    "/api/v1/settings",
    "/api/v1/translate",
    "/api/v1/sync",
    "/api/v1/backup",
    "/api/v1/kernels",
    "/api/v1/system",
    "/api/v1/auth",
    "/api/v1/security",
    "/api/v1/agent-skills",
    "/api/v1/usage",
    "/api/v1/import",
    "/api/v1/import-local-dir",
    "/api/v1/export",
    "/api/v1/sms-inbox",
    "/api/v1/vault/import-from-profiles",
    "/api/v1/vault/import-csv",
)
# Path-bound single-profile routes nested beneath an otherwise-global prefix.
_PATH_BOUND_PROFILE_SUBPREFIXES = (
    "/api/v1/agent/memories/",
    "/api/v1/agent/preview/",
    "/api/v1/sync/profiles/",
)
# Multi-profile batch mutation routes: MUST bind target profile IDs strictly from the JSON body
# (never fooled by query-string smuggling like `?profile_id=pf_allowed`) and reject `all_profiles`.
_BATCH_BODY_PROFILE_ACL_ROUTES = frozenset({
    "/api/v1/profiles/clear-cache",
    "/api/v1/profiles/reorder",
    "/api/v1/profiles/batch",
    "/api/v1/profiles/batch-async",
    "/api/v1/profiles/batch-proxy",
    "/api/v1/profiles/daily-check/batch",
    "/api/v1/trash/profiles/purge",
    "/api/v1/trash/profiles/restore",
    "/api/v1/windows/arrange",
    "/api/v1/warmup/batch",
})


@dataclass(frozen=True)
class AuthContext:
    """Resolved authentication & authorization context for an API request."""

    is_master: bool
    token_id: str
    name: str
    scopes: frozenset[str]
    profile_ids: frozenset[str] = frozenset()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: datetime | None = None) -> str:
    return (dt or _utc_now()).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


_API_TOKENS_INIT_LOCK = threading.Lock()
_API_TOKENS_TABLE_READY: set[tuple[str, int, int]] = set()
_LAST_USED_TOUCH_LOCK = threading.Lock()
_LAST_USED_TOUCH: dict[str, float] = {}
_LAST_USED_TOUCH_INTERVAL_S = 60.0


def _db_identity_key() -> tuple[str, int, int]:
    try:
        st = config.DB_PATH.stat()
        return (str(config.DB_PATH.resolve()), int(st.st_dev), int(st.st_ino))
    except OSError:
        return (str(config.DB_PATH), 0, 0)


def ensure_api_tokens_table(conn) -> None:
    db_key = _db_identity_key()
    with _API_TOKENS_INIT_LOCK:
        if db_key[1] != 0 and db_key in _API_TOKENS_TABLE_READY:
            return
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_tokens (
            id            TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            token_prefix  TEXT NOT NULL,
            token_hash    TEXT NOT NULL UNIQUE,
            scopes        TEXT NOT NULL DEFAULT '["read-only"]',
            profile_ids   TEXT NOT NULL DEFAULT '[]',
            expires_at    TEXT,
            revoked_at    TEXT,
            last_used_at  TEXT,
            created_at    TEXT NOT NULL
        )
        """
    )
    db_key = _db_identity_key()
    if db_key[1] != 0:
        with _API_TOKENS_INIT_LOCK:
            _API_TOKENS_TABLE_READY.add(db_key)


def create_scoped_token(
    name: str,
    scopes: list[str],
    *,
    profile_ids: list[str] | None = None,
    expires_in_seconds: int | None = None,
) -> dict[str, Any]:
    """Mint a new short-lived / revocable scoped API token (plaintext returned once)."""
    clean_name = (name or "").strip()[:80]
    if not clean_name:
        raise ValueError("token 名称不能为空")
    norm_scopes = sorted({str(s).strip() for s in scopes if str(s).strip()})
    if not norm_scopes:
        raise ValueError("至少需要指定一个权限 scope")
    invalid = [s for s in norm_scopes if s not in VALID_SCOPES]
    if invalid:
        raise ValueError(f"不支持的权限 scope: {', '.join(invalid)}")
    norm_profiles = sorted({str(p).strip() for p in (profile_ids or []) if str(p).strip()})
    if expires_in_seconds is not None and expires_in_seconds <= 0:
        raise ValueError("expires_in_seconds 必须大于 0")

    now = _utc_now()
    expires_at = _utc_iso(now + timedelta(seconds=expires_in_seconds)) if expires_in_seconds else None
    created_at = _utc_iso(now)
    token_id = f"tok_{secrets.token_hex(6)}"
    raw_token = f"msk_{secrets.token_urlsafe(32)}"
    token_prefix = raw_token[:12]
    token_hash = _hash_token(raw_token)

    with db.session() as conn:
        ensure_api_tokens_table(conn)
        conn.execute(
            """
            INSERT INTO api_tokens(
                id, name, token_prefix, token_hash, scopes, profile_ids, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token_id,
                clean_name,
                token_prefix,
                token_hash,
                json.dumps(norm_scopes),
                json.dumps(norm_profiles),
                expires_at,
                created_at,
            ),
        )
    return {
        "id": token_id,
        "name": clean_name,
        "token": raw_token,
        "token_prefix": token_prefix,
        "scopes": norm_scopes,
        "profile_ids": norm_profiles,
        "expires_at": expires_at,
        "created_at": created_at,
    }


def list_scoped_tokens() -> list[dict[str, Any]]:
    """List issued scoped tokens without exposing plaintext or hashes."""
    with db.session() as conn:
        ensure_api_tokens_table(conn)
        rows = conn.execute(
            """
            SELECT id, name, token_prefix, scopes, profile_ids, expires_at, revoked_at, last_used_at, created_at
            FROM api_tokens
            ORDER BY created_at DESC
            """
        ).fetchall()
    now = _utc_now()
    out: list[dict[str, Any]] = []
    for row in rows:
        exp = _parse_iso(row["expires_at"])
        expired = bool(exp and exp <= now)
        revoked = bool(row["revoked_at"])
        out.append({
            "id": row["id"],
            "name": row["name"],
            "token_prefix": row["token_prefix"],
            "scopes": json.loads(row["scopes"] or "[]"),
            "profile_ids": json.loads(row["profile_ids"] or "[]"),
            "expires_at": row["expires_at"],
            "revoked_at": row["revoked_at"],
            "last_used_at": row["last_used_at"],
            "created_at": row["created_at"],
            "active": not revoked and not expired,
            "expired": expired,
        })
    return out


def revoke_scoped_token(token_id: str) -> bool:
    """Revoke a scoped token by id. Returns True if a token row was updated."""
    now_iso = _utc_iso()
    with db.session() as conn:
        ensure_api_tokens_table(conn)
        cur = conn.execute(
            "UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ?",
            (now_iso, token_id),
        )
        return cur.rowcount > 0


def mint_or_rotate_agent_mcp_token(
    agent_id: str,
    *,
    scopes: list[str],
    profile_ids: list[str] | None = None,
    expires_in_seconds: int | None = None,
) -> dict[str, Any]:
    """Revoke any previous active MCP token for ``agent_id`` and mint a fresh least-privilege ``msk_`` token."""
    clean_agent = re.sub(r"[^a-zA-Z0-9_-]+", "", str(agent_id or "").strip().lower()) or "mcp"
    tok_name = f"MCP · {clean_agent}"
    now_iso = _utc_iso()
    with db.session() as conn:
        ensure_api_tokens_table(conn)
        conn.execute(
            "UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE name = ? AND revoked_at IS NULL",
            (now_iso, tok_name),
        )
    return create_scoped_token(
        tok_name,
        scopes,
        profile_ids=profile_ids,
        expires_in_seconds=expires_in_seconds,
    )


_SECRET_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]{16,}?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bsk-(?:proj-|svcacct-|live-|test-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{32,45}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{15,}\b"),
    re.compile(r"\b(?:msk|mtr)_[A-Za-z0-9_.-]{20,}\b"),
    re.compile(r"\bBearer\s+eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
)


def redact_sensitive_text(text: str) -> tuple[str, int]:
    """Redact high-confidence API keys, private keys, and bearer tokens from untrusted page text."""
    if not text or not isinstance(text, str):
        return text, 0
    total = 0
    out = text
    for pat in _SECRET_TEXT_PATTERNS:
        out, n = pat.subn("[REDACTED_SECRET]", out)
        total += n
    return out, total


_SNAPSHOT_SKIP_REDACT_KEYS = frozenset({"target_id", "ref", "tag", "type", "role"})


def _redact_snapshot_value(value: Any, *, key: str = "", depth: int = 0) -> tuple[Any, int]:
    if depth > 12 or value is None:
        return value, 0
    if isinstance(value, str):
        if key in _SNAPSHOT_SKIP_REDACT_KEYS or not value:
            return value, 0
        return redact_sensitive_text(value)
    if isinstance(value, list):
        total = 0
        new_list: list[Any] = []
        for item in value:
            redacted_item, n = _redact_snapshot_value(item, depth=depth + 1)
            new_list.append(redacted_item)
            total += n
        return new_list, total
    if isinstance(value, dict):
        total = 0
        out: dict[str, Any] = {}
        is_password_el = str(value.get("type") or "").lower() == "password"
        for k, v in value.items():
            ks = str(k)
            if is_password_el and ks == "value":
                if v not in (None, "", "***"):
                    out[k] = "***"
                    total += 1
                else:
                    out[k] = v
                continue
            redacted_v, n = _redact_snapshot_value(v, key=ks, depth=depth + 1)
            out[k] = redacted_v
            total += n
        return out, total
    return value, 0


def redact_snapshot_payload(snap: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Return a copy of a page snapshot with password inputs masked and secret tokens recursively redacted."""
    if not isinstance(snap, dict):
        return snap, 0
    out, total = _redact_snapshot_value(snap)
    if isinstance(out, dict) and total > 0:
        out["secrets_redacted"] = total
    return out, total


def _path_matches_prefix(path: str, prefix: str) -> bool:
    clean = prefix.rstrip("/")
    return path == clean or path.startswith(clean + "/")


def is_external_secret_route(method: str, path: str) -> bool:
    """Identify high-sensitivity plaintext reveal, export, backup, key-rotation, and token-admin routes."""
    m = (method or "GET").upper()
    if m == "POST" and _path_matches_prefix(path, "/api/v1/vault") and path.endswith("/reveal"):
        return True
    if m == "GET" and _path_matches_prefix(path, "/api/v1/profiles") and (
        path.endswith("/credentials")
        or path.endswith("/cookies")
        or path.endswith("/cookies/export")
        or path.endswith("/totp")
    ):
        return True
    if _path_matches_prefix(path, "/api/v1/profiles") and (
        path.endswith("/autofill-email-otp")
        or path.endswith("/autofill-sms-otp")
        or "/email-oauth" in path
    ):
        return True
    if m == "GET" and _path_matches_prefix(path, "/api/v1/ext/ai-accounts/accounts") and path.endswith("/cookies"):
        return True
    if m == "POST" and path == "/api/v1/ai-web/export":
        return True
    if _path_matches_prefix(path, "/api/v1/export"):
        return True
    if _path_matches_prefix(path, "/api/v1/sync") and (
        path in ("/api/v1/sync/config", "/api/v1/sync/test", "/api/v1/sync/now")
        or _path_matches_prefix(path, "/api/v1/sync/invite")
        or path.endswith("/export-bundle")
        or path.endswith("/push")
    ):
        return True
    if path in ("/api/v1/sms-inbox/config", "/api/v1/sms-inbox/rotate-secret", "/api/v1/sms-inbox/messages"):
        return True
    if _path_matches_prefix(path, "/api/v1/backup"):
        return True
    if path in (
        "/api/v1/security/rotate-key",
        "/api/v1/security/reset-key",
        "/api/v1/security/ssh-host-keys/trust",
    ):
        return True
    if _path_matches_prefix(path, "/api/v1/auth/tokens") and m in ("POST", "DELETE"):
        return True
    if _path_matches_prefix(path, "/api/v1/agent-skills") and m in ("POST", "PUT", "PATCH", "DELETE"):
        return True
    if _path_matches_prefix(path, "/api/v1/agent/skills"):
        return True
    if _path_matches_prefix(path, "/api/v1/agent/providers") and m != "GET":
        return True
    if path in ("/api/v1/agent/test", "/api/v1/agent/fetch-models"):
        return True
    if path == "/api/v1/settings" and m in ("PUT", "PATCH"):
        return True
    return False


def blocked_ai_profile_ids() -> frozenset[str]:
    """Return profile IDs explicitly locked against external AI Agent access."""
    settings = db.get_settings({
        "ai_protect_default_browser": False,
        "ai_blocked_profile_ids": [],
    })
    raw_list = settings.get("ai_blocked_profile_ids")
    blocked: set[str] = set()
    if isinstance(raw_list, list):
        for item in raw_list:
            pid = str(item or "").strip()
            if pid:
                blocked.add(pid)
    if bool(settings.get("ai_protect_default_browser", False)):
        from . import default_browser

        blocked.add(default_browser.DEFAULT_BROWSER_ID)
        active_default = default_browser.get_default_browser_id()
        if active_default:
            blocked.add(active_default)
    return frozenset(blocked)


def is_external_ai_caller(auth_ctx: AuthContext | None, agent_header: str) -> bool:
    """Return True when a request comes from an external AI Agent (header or non-master scoped token)."""
    if (agent_header or "").strip():
        return True
    if auth_ctx is not None and not auth_ctx.is_master and "admin" not in auth_ctx.scopes:
        return True
    return False


def check_external_ai_guard(
    auth_ctx: AuthContext | None,
    agent_header: str,
    method: str,
    path: str,
    *,
    query_params: Mapping[str, Any] | None = None,
    json_body: Any = None,
) -> tuple[bool, str, str]:
    """Enforce high-sensitivity secret route block & per-profile AI protection lock for external AI callers."""
    if not is_external_ai_caller(auth_ctx, agent_header):
        return True, "", ""

    if bool(db.get_setting("ai_block_external_secret_routes", True)) and is_external_secret_route(method, path):
        # Programmatic scoped tokens (without X-Moltskin-Agent) rely on route-level scope & ACL checks
        # for explicit cookie reads and ai-web exports; external AI agents are strictly blocked.
        is_programmatic_scoped_exception = (
            not (agent_header or "").strip()
            and auth_ctx is not None
            and not auth_ctx.is_master
            and (
                (
                    (method or "GET").upper() == "GET"
                    and "cookies" in auth_ctx.scopes
                    and (
                        (_path_matches_prefix(path, "/api/v1/profiles") and path.endswith("/cookies"))
                        or (_path_matches_prefix(path, "/api/v1/ext/ai-accounts/accounts") and path.endswith("/cookies"))
                    )
                )
                or ((method or "GET").upper() == "POST" and path == "/api/v1/ai-web/export")
            )
        )
        if not is_programmatic_scoped_exception:
            return (
                False,
                "EXTERNAL_AI_SECRET_BLOCKED",
                "安全策略已阻止外部 AI 读取明文密码、导出明文 Cookie、备份数据或管理令牌，请在 Moltskin 桌面面板操作",
            )

    blocked = blocked_ai_profile_ids()
    if blocked:
        target_pids = extract_profile_ids_from_request_data(
            path,
            query_params=query_params,
            json_body=json_body,
        )
        from . import default_browser

        if path in ("/api/v1/default-browser", "/api/v1/default-browser/launch"):
            for def_pid in (default_browser.DEFAULT_BROWSER_ID, default_browser.get_default_browser_id()):
                if def_pid and def_pid not in target_pids:
                    target_pids.append(def_pid)
        for pid in target_pids:
            if pid in blocked:
                return (
                    False,
                    "AI_PROFILE_PROTECTED",
                    f"窗口 {pid} 已开启「禁止外部 AI 操控」保护锁，已拦截外部 AI 访问",
                )

    return True, "", ""


def resolve_bearer_token(auth_header: str) -> tuple[AuthContext | None, str | None]:
    """Validate Authorization: Bearer <token> against master token or scoped DB tokens."""
    raw_hdr = (auth_header or "").strip()
    if not raw_hdr.startswith("Bearer "):
        return None, "UNAUTHORIZED"
    provided = raw_hdr[7:].strip()
    if not provided:
        return None, "UNAUTHORIZED"

    expected_master = get_token()
    if verify_token_constant_time(provided, expected_master):
        return AuthContext(
            is_master=True,
            token_id="master",
            name="master",
            scopes=frozenset({"admin"}),
            profile_ids=frozenset(),
        ), None

    if not provided.startswith("msk_"):
        return None, "UNAUTHORIZED"

    token_hash = _hash_token(provided)
    try:
        with db.session() as conn:
            ensure_api_tokens_table(conn)
            row = conn.execute(
                """
                SELECT id, name, token_hash, scopes, profile_ids, expires_at, revoked_at
                FROM api_tokens
                WHERE token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None or not hmac.compare_digest(str(row["token_hash"]), token_hash):
                return None, "UNAUTHORIZED"
            if row["revoked_at"]:
                return None, "TOKEN_REVOKED"
            exp = _parse_iso(row["expires_at"])
            if exp and exp <= _utc_now():
                return None, "TOKEN_EXPIRED"
            tok_id = str(row["id"])
            now_mono = time.monotonic()
            should_touch = False
            with _LAST_USED_TOUCH_LOCK:
                last_t = _LAST_USED_TOUCH.get(tok_id, 0.0)
                if now_mono - last_t >= _LAST_USED_TOUCH_INTERVAL_S:
                    _LAST_USED_TOUCH[tok_id] = now_mono
                    should_touch = True
            if should_touch:
                conn.execute(
                    "UPDATE api_tokens SET last_used_at = ? WHERE id = ?",
                    (_utc_iso(), tok_id),
                )
    except Exception:  # noqa: BLE001
        return None, "UNAUTHORIZED"

    return AuthContext(
        is_master=False,
        token_id=str(row["id"]),
        name=str(row["name"]),
        scopes=frozenset(json.loads(row["scopes"] or "[]")),
        profile_ids=frozenset(json.loads(row["profile_ids"] or "[]")),
    ), None


def required_scope_for_request(method: str, path: str) -> str:
    """Map an API (method, path) to the minimum required scope (fail-closed -> 'admin')."""
    m = (method or "GET").upper()
    is_read = m in ("GET", "HEAD")

    # 1. Token management, agent-skills/MCP installation, provider secrets, built-in Side Agent
    #    execution/approval control, backup/restore, sensitive sync config/export,
    #    critical system lifecycle & arbitrary local filesystem reads -> admin only
    if (
        _path_matches_prefix(path, "/api/v1/auth/tokens")
        or _path_matches_prefix(path, "/api/v1/security")
        or _path_matches_prefix(path, "/api/v1/backup")
        or path in ("/api/v1/sync/config", "/api/v1/sync/test", "/api/v1/sync/now")
        or _path_matches_prefix(path, "/api/v1/sync/invite")
        or (_path_matches_prefix(path, "/api/v1/sync") and path.endswith("/export-bundle"))
        or (_path_matches_prefix(path, "/api/v1/agent-skills") and not is_read)
        or (
            _path_matches_prefix(path, "/api/v1/agent")
            and not _path_matches_prefix(path, "/api/v1/agent/memories")
            and not _path_matches_prefix(path, "/api/v1/agent/preview")
        )
        or path == "/api/v1/system/prepare-quit"
        or path == "/api/v1/system/pick-directory"
        or "/import-local-dir" in path
    ):
        return "admin"

    # 2. Updater & team-sync operations -> update
    if (
        _path_matches_prefix(path, "/api/v1/system/update")
        or _path_matches_prefix(path, "/api/v1/sync")
    ):
        return "update"

    # 3. Vault, credentials, TOTP, autofill, email/SMS OTP, email OAuth -> vault
    if (
        _path_matches_prefix(path, "/api/v1/vault")
        or _path_matches_prefix(path, "/api/v1/email-otp")
        or _path_matches_prefix(path, "/api/v1/sms-inbox")
        or "/credentials" in path
        or "/totp" in path
        or path.endswith("/autofill")
        or path.endswith("/autofill-email-otp")
        or path.endswith("/autofill-sms-otp")
        or "/email-oauth" in path
    ):
        return "vault"

    # 4. Cookies & session state sync -> cookies
    if (
        "/cookies" in path
        or "/sync-from/" in path
        or (path.startswith("/api/v1/profiles/") and (path.endswith("/state") or "/state/" in path))
        or path.endswith("/clear-session")
    ):
        return "cookies"

    # 5. Arbitrary JS evaluation & raw CDP commands/endpoints -> evaluate
    #    (Includes GET /profiles/{id}/cdp and POST /compat/bitbrowser/browser/open
    #    which return raw browser-level ws://127.0.0.1:<port>/devtools/browser/... URLs.)
    if (
        path.endswith("/pages/evaluate")
        or "/pages/evaluate/" in path
        or path.endswith("/page/evaluate")
        or "/page/evaluate/" in path
        or path.endswith("/pages/capture-network")
        or path.endswith("/pages/cdp")
        or "/pages/cdp/" in path
        or path.endswith("/cdp")
        or path == "/api/v1/compat/bitbrowser/browser/open"
        or path in (
            "/api/v1/compat/adspower/api/v1/browser/start",
            "/api/v1/compat/adspower/api/v1/browser/active",
        )
    ):
        return "evaluate"

    # 5b. BitBrowser / AdsPower compatibility endpoints (including AdsPower GET mutations like /browser/stop)
    if path.startswith("/api/v1/compat/bitbrowser/"):
        if path == "/api/v1/compat/bitbrowser/config":
            return "read-only" if is_read else "admin"
        if path == "/api/v1/compat/bitbrowser/status" and is_read:
            return "read-only"
        return "browser-control"

    if path.startswith("/api/v1/compat/adspower/"):
        if path == "/api/v1/compat/adspower/config":
            return "read-only" if is_read else "admin"
        if path == "/api/v1/compat/adspower/config-status" and is_read:
            return "read-only"
        return "browser-control"

    # 6. Read-only access to non-secret endpoints
    if is_read:
        if path.startswith("/api/v1/export/"):
            return "admin"
        return "read-only"

    # 7. Kernel mutations -> update
    if _path_matches_prefix(path, "/api/v1/kernels"):
        return "update"

    # 8. Browser control, social-ops, schedules, ai-web, ecommerce, proxies, groups
    if path == "/api/v1/default-browser/launch":
        return "browser-control"

    if any(
        _path_matches_prefix(path, prefix)
        for prefix in (
            "/api/v1/profiles",
            "/api/v1/chromium/fingerprint-preset",
            "/api/v1/social-ops",
            "/api/v1/sales-ops",
            "/api/v1/schedules",
            "/api/v1/ai-web",
            "/api/v1/ecommerce",
            "/api/v1/proxies",
            "/api/v1/groups",
            "/api/v1/memory-pool",
            "/api/v1/agent/memories",
            "/api/v1/agent/preview",
        )
    ):
        return "browser-control"

    from . import extensions_loader

    ext_prefixes = extensions_loader.allowed_extension_api_prefixes()
    if (
        ext_prefixes
        and any(path == p or path.startswith(p + "/") for p in ext_prefixes)
        and not path.endswith("/settings")
        and "/providers" not in path
    ):
        return "browser-control"

    # Default fail-closed for any other mutating route (settings, imports, plugins, etc.)
    return "admin"


def extract_profile_id_from_path(path: str) -> str | None:
    ids = extract_profile_ids_from_path(path)
    return ids[0] if ids else None


def extract_profile_ids_from_path(path: str) -> list[str]:
    """Return every profile identifier referenced anywhere in an API URL path."""
    raw = path or ""
    found: list[str] = []
    seen: set[str] = set()
    for pid in _ANY_PATH_PROFILE_ID_RE.findall(raw):
        if pid not in seen:
            seen.add(pid)
            found.append(pid)
    # Also capture direct /api/v1/profiles/{profile_id} even if custom non-pf_ ID
    if raw.startswith("/api/v1/profiles/"):
        rest = raw[len("/api/v1/profiles/"):].split("/", 1)[0].strip()
        if rest and rest not in _PROFILE_COLLECTION_SEGMENTS and rest not in seen:
            seen.add(rest)
            found.append(rest)
    return found


def _collect_profile_ids_from_value(
    value: Any,
    *,
    in_profile_key: bool,
    allow_generic_id_keys: bool,
    out: list[str],
    seen: set[str],
    depth: int = 0,
) -> None:
    if depth > 10 or value is None:
        return
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return
        if in_profile_key:
            # Handle comma-separated lists like ids=pf_1,pf_2
            parts = [p.strip() for p in text.split(",")] if "," in text else [text]
            for part in parts:
                if part and part not in seen:
                    seen.add(part)
                    out.append(part)
        elif _PROFILE_ID_TOKEN_RE.fullmatch(text) and text not in seen:
            seen.add(text)
            out.append(text)
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _collect_profile_ids_from_value(
                item,
                in_profile_key=in_profile_key,
                allow_generic_id_keys=allow_generic_id_keys,
                out=out,
                seen=seen,
                depth=depth + 1,
            )
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            key = str(k)
            is_target_key = key in _PROFILE_ID_KEYS or (allow_generic_id_keys and key in ("id", "ids"))
            _collect_profile_ids_from_value(
                v,
                in_profile_key=is_target_key,
                allow_generic_id_keys=allow_generic_id_keys,
                out=out,
                seen=seen,
                depth=depth + 1,
            )


def extract_profile_ids_from_request_data(
    path: str,
    *,
    query_params: Mapping[str, Any] | None = None,
    json_body: Any = None,
) -> list[str]:
    """Extract all profile IDs referenced in URL path, query params, or JSON body."""
    found = extract_profile_ids_from_path(path)
    seen = set(found)
    allow_generic = (path or "").startswith(_GENERIC_ID_ACL_PREFIXES)
    if query_params:
        _collect_profile_ids_from_value(
            query_params,
            in_profile_key=False,
            allow_generic_id_keys=allow_generic,
            out=found,
            seen=seen,
        )
    if json_body is not None:
        _collect_profile_ids_from_value(
            json_body,
            in_profile_key=False,
            allow_generic_id_keys=allow_generic,
            out=found,
            seen=seen,
        )
    return found


def allowed_profile_ids_for_auth(auth_ctx: AuthContext | None) -> frozenset[str] | None:
    """Return the restricted profile allowlist for ``auth_ctx``, or None if unrestricted."""
    if auth_ctx is None or auth_ctx.is_master or "admin" in auth_ctx.scopes:
        return None
    return auth_ctx.profile_ids or None


def check_profile_acl(
    auth_ctx: AuthContext | None,
    profile_ids: Iterable[str],
) -> tuple[bool, str, str]:
    """Verify every profile ID in ``profile_ids`` is permitted under ``auth_ctx``."""
    allowed = allowed_profile_ids_for_auth(auth_ctx)
    if not allowed:
        return True, "", ""
    for raw_pid in profile_ids:
        pid = str(raw_pid or "").strip()
        if pid and pid not in allowed:
            return (
                False,
                "PROFILE_ACL_DENIED",
                f"当前 token 无权访问环境 {pid}（受限范围：{len(allowed)} 个指定环境）",
            )
    return True, "", ""


def enforce_plugin_profile_acl(
    request: Any,
    *,
    profile_ids: Iterable[str | None] = (),
    require_unscoped: bool = False,
    require_nonempty_profiles: bool = False,
    require_scopes: Iterable[str] = (),
) -> frozenset[str] | None:
    """Unified per-profile ACL & extra-scope gate for loadable plugin FastAPI routes.

    Returns the caller's profile allowlist (``frozenset[str]``) when the token is
    profile-scoped, or ``None`` for master/admin/unscoped tokens.
    """
    from fastapi import HTTPException

    auth: AuthContext | None = getattr(getattr(request, "state", None), "auth", None)
    if auth is not None and not auth.is_master and "admin" not in auth.scopes:
        for req_scope in require_scopes:
            scope = str(req_scope or "").strip()
            if scope and scope not in auth.scopes:
                raise HTTPException(
                    403,
                    detail={"code": "SCOPE_DENIED", "message": f"当前 token 缺少所需权限 scope: {scope}"},
                )

    allowed = allowed_profile_ids_for_auth(auth)
    if allowed is None:
        return None

    if require_unscoped:
        raise HTTPException(
            403,
            detail={"code": "PROFILE_ACL_DENIED", "message": "当前受限环境白名单 token 不允许执行此全局操作"},
        )

    cleaned = [str(p or "").strip() for p in profile_ids if str(p or "").strip()]
    if require_nonempty_profiles and not cleaned:
        raise HTTPException(
            403,
            detail={"code": "PROFILE_ACL_DENIED", "message": "当前受限环境白名单 token 必须显式指定白名单内的目标环境"},
        )
    ok_acl, acl_code, acl_msg = check_profile_acl(auth, cleaned)
    if not ok_acl:
        raise HTTPException(403, detail={"code": acl_code, "message": acl_msg})
    return allowed


def require_bound_profile_acl(
    allowed: frozenset[str] | None,
    bound_profile_id: str | None,
    *,
    allow_unbound: bool = False,
) -> None:
    """Enforce that a DB resource's bound ``profile_id`` is within ``allowed``."""
    if allowed is None:
        return
    from fastapi import HTTPException

    pid = str(bound_profile_id or "").strip()
    if not pid:
        if allow_unbound:
            return
        raise HTTPException(
            403,
            detail={"code": "PROFILE_ACL_DENIED", "message": "当前受限环境白名单 token 无权操作未绑定环境的全局记录"},
        )
    if pid not in allowed:
        raise HTTPException(
            403,
            detail={"code": "PROFILE_ACL_DENIED", "message": f"当前 token 无权访问环境 {pid}"},
        )


def authorize_api_request(
    auth_ctx: AuthContext,
    method: str,
    path: str,
    *,
    query_params: Mapping[str, Any] | None = None,
    json_body: Any = None,
) -> tuple[bool, str, str, str]:
    """Enforce scope & per-profile ACL. Returns (allowed, code, message, required_scope)."""
    if auth_ctx.is_master or "admin" in auth_ctx.scopes:
        return True, "", "", ""

    m_upper = (method or "GET").upper()
    req_scope = required_scope_for_request(m_upper, path)
    has_scope = (
        req_scope in auth_ctx.scopes
        or (req_scope == "read-only" and "browser-control" in auth_ctx.scopes)
    )
    if not has_scope:
        return (
            False,
            "SCOPE_DENIED",
            f"当前 token 缺少所需权限 scope: {req_scope}",
            req_scope,
        )

    # Per-profile ACL check across path, query params, and JSON body
    if auth_ctx.profile_ids:
        if (m_upper, path) in _GLOBAL_ROUTES_DENIED_FOR_PROFILE_ACL:
            return (
                False,
                "PROFILE_ACL_DENIED",
                f"当前受限环境白名单 token 不允许执行全局操作 {m_upper} {path}",
                "profile-acl",
            )
        # 1. Unconditionally deny global-resource mutations regardless of smuggled query/body profile_id (Issue #153)
        # Also block cloning brand-new profiles via `/profiles/{id}/duplicate` under profile-scoped tokens.
        if m_upper == "POST" and path.startswith("/api/v1/profiles/") and path.endswith("/duplicate"):
            return (
                False,
                "PROFILE_ACL_DENIED",
                f"当前受限环境白名单 token 不允许克隆创建新环境 {m_upper} {path}",
                "profile-acl",
            )
        is_path_bound_sub = any(path.startswith(sp) for sp in _PATH_BOUND_PROFILE_SUBPREFIXES)
        if (
            m_upper not in ("GET", "HEAD")
            and not is_path_bound_sub
            and any(_path_matches_prefix(path, p) for p in _UNCONDITIONAL_GLOBAL_MUTATION_PREFIXES)
        ):
            return (
                False,
                "PROFILE_ACL_DENIED",
                f"当前受限环境白名单 token 不允许修改或删除全局资源 {m_upper} {path}",
                "profile-acl",
            )
        # 2. Multi-profile batch mutations: reject `all_profiles` and require non-empty targets strictly in JSON body
        if m_upper not in ("GET", "HEAD") and path in _BATCH_BODY_PROFILE_ACL_ROUTES:
            if isinstance(json_body, Mapping) and bool(json_body.get("all_profiles")):
                return (
                    False,
                    "PROFILE_ACL_DENIED",
                    f"当前受限环境白名单 token 不允许执行全局批量操作 {m_upper} {path}",
                    "profile-acl",
                )
            body_pids = extract_profile_ids_from_request_data(
                path,
                query_params=None,
                json_body=json_body,
            )
            if not body_pids:
                return (
                    False,
                    "PROFILE_ACL_DENIED",
                    f"当前受限环境白名单 token 必须在请求体中显式指定白名单内的目标环境 {m_upper} {path}",
                    "profile-acl",
                )
            ok_body_acl, body_acl_code, body_acl_msg = check_profile_acl(auth_ctx, body_pids)
            if not ok_body_acl:
                return False, body_acl_code, body_acl_msg, "profile-acl"

        target_pids = extract_profile_ids_from_request_data(
            path,
            query_params=query_params,
            json_body=json_body,
        )
        if _path_matches_prefix(path, "/api/v1/default-browser"):
            from . import default_browser

            if default_browser.DEFAULT_BROWSER_ID not in target_pids:
                target_pids.append(default_browser.DEFAULT_BROWSER_ID)
        ok_acl, acl_code, acl_msg = check_profile_acl(auth_ctx, target_pids)
        if not ok_acl:
            return False, acl_code, acl_msg, "profile-acl"

    return True, "", "", req_scope


def get_token() -> str:
    config.ensure_dirs()
    if config.TOKEN_PATH.exists():
        token = config.TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    config.TOKEN_PATH.write_text(token, encoding="utf-8")
    config.TOKEN_PATH.chmod(0o600)
    return token


def workbench_signature(session_id: str) -> str:
    message = ("moltskin:session-workbench:" + session_id).encode("utf-8")
    return hmac.digest(get_token().encode("utf-8"), message, "sha256").hex()


def extract_hostname(host_header: str) -> str:
    """Extract normalized lowercase hostname (without port or IPv6 brackets) from a Host header."""
    raw = (host_header or "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end > 1 else ""
    return raw.split(":", 1)[0]


def _extra_allowed_hosts() -> set[str]:
    raw = os.environ.get("MOLTSKIN_ALLOWED_HOSTS", "")
    return {
        extract_hostname(item)
        for item in raw.split(",")
        if item.strip()
    }


def _is_private_ip(hostname: str) -> bool:
    try:
        ip = ipaddress.ip_address(hostname)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def _lan_api_allowed() -> bool:
    """True when the operator opted into LAN access via the api_allow_lan setting (fail closed)."""
    try:
        raw = db.get_setting("api_allow_lan", False)
    except Exception:  # noqa: BLE001 - settings unavailable during early startup
        return False
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int):
        return raw != 0
    if isinstance(raw, str):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    return False


def is_allowed_host(host_header: str, *, authenticated_api: bool = False) -> bool:
    """Reject DNS Rebinding hostnames (e.g. ``evil.com:8765``).

    - Always allows loopback hosts (``127.0.0.1``, ``localhost``, ``::1``) and
      explicit ``MOLTSKIN_ALLOWED_HOSTS`` entries.
    - Allows Starlette ``testserver`` only under ``PYTEST_CURRENT_TEST``.
    - Allows private LAN IP literals on authenticated ``/api/v1/*`` calls so
      paired iOS/Android companions can connect over LAN without exposing
      unauthenticated ``GET /`` to arbitrary hostnames.
    - With ``api_allow_lan`` enabled, private LAN IP literals are allowed on all
      paths; panel HTML served off-loopback still never receives the injected
      master token.
    """
    hostname = extract_hostname(host_header)
    if not hostname:
        return False
    if hostname in LOOPBACK_HOSTS:
        return True
    if os.environ.get("PYTEST_CURRENT_TEST") and hostname == "testserver":
        return True
    if hostname in _extra_allowed_hosts():
        return True
    if _is_private_ip(hostname) and (authenticated_api or _lan_api_allowed()):
        return True
    return False


def is_allowed_origin(origin_header: str) -> bool:
    """Allow requests without Origin, loopback / explicitly allowed Origin, or private LAN IP origins when ``api_allow_lan`` is on."""
    raw = (origin_header or "").strip()
    if not raw:
        return True
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return False
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False
    if hostname in LOOPBACK_HOSTS:
        return True
    if os.environ.get("PYTEST_CURRENT_TEST") and hostname == "testserver":
        return True
    if _is_private_ip(hostname) and _lan_api_allowed():
        return True
    return hostname in _extra_allowed_hosts()


def verify_token_constant_time(provided: str, expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
