"""代理池管理、智能解析、测速探针与环境代理绑定 API 路由。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, Field

from ..core import db, geoip, launcher, profile_defaults, proxy_checker, proxy_parser, proxy_settings, security, social_accounts
from ..core.profile_helpers import get_profile_row, serialize_profile
from ..core.proxy_settings import chromium_proxy_server, normalize_host
from ..core.schemas import ProxyCreate, ProxyUpdate
from ..core.secret_store import decrypt, encrypt
from ..core.ssh_tunnel import validate_ssh_private_key
from .common import new_id

router = APIRouter(tags=["proxies"])


class ProxyParseRequest(BaseModel):
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=1, max_length=4096)


class ProxyTestRequest(BaseModel):
    model_config = {"extra": "forbid"}
    proxy_id: str | None = Field(default=None, max_length=80)
    text: str | None = Field(default=None, max_length=4096)
    protocol: str = "http"
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = None
    password: str | None = None
    ssh_private_key: str | None = Field(default=None, max_length=32768)
    ssh_passphrase: str | None = Field(default=None, max_length=1024)
    relay_mode: Literal["inherit", "auto", "always", "off"] | None = None
    relay_url: str | None = Field(default=None, max_length=1024)
    relay_proxy_id: str | None = Field(default=None, max_length=80)
    channel: Literal["ipinfo", "google", "decodo", "ipapi", "ipify"] = "ipinfo"
    exclude_profile_id: str | None = Field(default=None, max_length=80)


class ProfileProxyAssignRequest(BaseModel):
    model_config = {"extra": "forbid"}
    mode: Literal["direct", "pool", "custom"]
    proxy_id: str | None = None
    text: str | None = Field(default=None, max_length=4096)
    name: str | None = Field(default=None, max_length=80)
    group_name: str | None = Field(default=None, max_length=60)
    protocol: str = "http"
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = None
    password: str | None = None
    ssh_private_key: str | None = Field(default=None, max_length=32768)
    ssh_passphrase: str | None = Field(default=None, max_length=1024)
    relay_mode: Literal["inherit", "auto", "always", "off"] | None = None
    relay_url: str | None = Field(default=None, max_length=1024)
    relay_proxy_id: str | None = Field(default=None, max_length=80)
    refresh_url: str | None = Field(default=None, max_length=2048)
    auto_refresh: bool | None = None
    channel: Literal["ipinfo", "google", "decodo", "ipapi", "ipify"] = "ipinfo"
    auto_check: bool = True


class BatchProxyRelayRequest(BaseModel):
    model_config = {"extra": "forbid"}
    ids: list[str] = Field(min_length=1, max_length=500)
    relay_mode: Literal["inherit", "auto", "always", "off"] = "inherit"
    relay_url: str | None = Field(default=None, max_length=1024)
    relay_proxy_id: str | None = Field(default=None, max_length=80)


class BatchProxyGroupRequest(BaseModel):
    model_config = {"extra": "forbid"}
    ids: list[str] = Field(min_length=1, max_length=500)
    group_name: str = Field(default="", max_length=60)


class ProxyGroupRenameRequest(BaseModel):
    model_config = {"extra": "forbid"}
    old_name: str = Field(min_length=1, max_length=60)
    new_name: str = Field(default="", max_length=60)


def _clean_proxy_group_name(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("代理分组名称必须为文本")
    if re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", raw):
        raise ValueError("代理分组名称包含无效字符")
    return raw.strip()[:60]


class ProxyRefreshUrlRequest(BaseModel):
    model_config = {"extra": "forbid"}
    refresh_url: str = Field(min_length=1, max_length=2048)


class PreproxyProbeRequest(BaseModel):
    model_config = {"extra": "forbid"}
    relay_url: str | None = Field(default=None, max_length=1024)
    channel: Literal["ipinfo", "google", "decodo", "ipapi", "ipify"] = "ipinfo"


class BatchProxyAssignRequest(BaseModel):
    model_config = {"extra": "forbid"}
    profile_ids: list[str] = Field(min_length=1, max_length=2000)
    mode: Literal["one_to_one", "shared", "direct"]
    proxy_ids: list[str] | None = Field(default=None, max_length=2000)
    proxy_id: str | None = Field(default=None, max_length=80)
    proxy_text: str | None = Field(default=None, max_length=524288)
    default_protocol: Literal["http", "https", "socks5", "socks5-tls", "ssh"] = "http"


def _validate_ssh_credentials(
    protocol: str,
    username: str | None,
    password: str | None,
    ssh_private_key: str | None,
    ssh_passphrase: str | None,
) -> tuple[str, str]:
    """Validate SSH auth fields and return normalized ``(ssh_private_key, ssh_passphrase)``."""
    if protocol != "ssh":
        return "", ""
    clean_user = (username or "").strip()
    if not clean_user:
        raise HTTPException(
            422, detail={"code": "INVALID_PROXY", "message": "SSH 代理必须填写用户名（如 root / ubuntu）"}
        )
    clean_pass = password if (password is not None and str(password) != "") else ""
    clean_pp = str(ssh_passphrase) if (ssh_passphrase is not None and str(ssh_passphrase) != "") else ""
    try:
        clean_key = validate_ssh_private_key(ssh_private_key, clean_pp or None)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_SSH_KEY", "message": str(exc)}) from exc
    if not clean_key:
        clean_pp = ""
    if not clean_pass and not clean_key:
        raise HTTPException(
            422, detail={"code": "INVALID_PROXY", "message": "SSH 代理请填写密码或 SSH 私钥"}
        )
    return clean_key, clean_pp


def _can_read_proxy_secrets(request: Request | None) -> bool:
    if request is None:
        return True
    auth = getattr(getattr(request, "state", None), "auth", None)
    if auth is None:
        return False
    # External AI callers carrying X-Moltskin-Agent never receive plaintext proxy refresh_url
    if request.headers.get("x-moltskin-agent", "").strip():
        return False
    if auth.is_master:
        return True
    if auth.profile_ids:
        return False
    return bool({"admin", "vault"} & set(auth.scopes))


def _prepare_per_proxy_relay_fields(
    conn: sqlite3.Connection,
    *,
    proxy_id: str | None = None,
    relay_mode: str | None = None,
    relay_url: str | None = None,
    relay_proxy_id: str | None = None,
    existing_row: sqlite3.Row | None = None,
) -> dict[str, Any]:
    """Validate and normalize optional per-proxy pre-proxy columns for INSERT/UPDATE."""
    out: dict[str, Any] = {}
    if relay_mode is not None:
        clean_mode = str(relay_mode).strip().lower()
        if clean_mode not in proxy_settings.VALID_PER_PROXY_RELAY_MODES:
            raise HTTPException(
                422,
                detail={"code": "INVALID_PROXY_RELAY_MODE", "message": "单条代理前置策略须为 inherit / auto / always / off"},
            )
        out["relay_mode"] = clean_mode

    if relay_proxy_id is not None:
        clean_node = str(relay_proxy_id).strip()
        if not clean_node:
            out["relay_proxy_id"] = None
        else:
            if proxy_id and clean_node == proxy_id:
                raise HTTPException(
                    422,
                    detail={"code": "INVALID_PROXY_RELAY_NODE", "message": "不能将代理自身设为自己的前置代理"},
                )
            node_row = conn.execute(
                "SELECT id, protocol, relay_proxy_id FROM proxies WHERE id=?", (clean_node,)
            ).fetchone()
            if node_row is None:
                raise HTTPException(
                    422,
                    detail={"code": "INVALID_PROXY_RELAY_NODE", "message": "所选前置代理节点不存在"},
                )
            if str(node_row["protocol"] or "").strip().lower() not in proxy_settings.RELAY_PROXY_PROTOCOLS:
                raise HTTPException(
                    422,
                    detail={
                        "code": "INVALID_PROXY_RELAY_NODE",
                        "message": "所选前置代理节点协议不受支持，请选择 HTTP / HTTPS / SOCKS5 / SOCKS5-TLS / SSH 代理",
                    },
                )
            if proxy_id:
                cur_hop = str(node_row["relay_proxy_id"] or "").strip()
                visited = {proxy_id, clean_node}
                hops = 0
                while cur_hop and hops < 16:
                    if cur_hop in visited:
                        raise HTTPException(
                            422,
                            detail={"code": "PROXY_RELAY_CYCLE", "message": "检测到前置代理循环引用，请更换其他中转节点"},
                        )
                    visited.add(cur_hop)
                    next_row = conn.execute(
                        "SELECT relay_proxy_id FROM proxies WHERE id=?", (cur_hop,)
                    ).fetchone()
                    cur_hop = str(next_row["relay_proxy_id"] or "").strip() if next_row else ""
                    hops += 1
            out["relay_proxy_id"] = clean_node
            if relay_url is None or not str(relay_url).strip():
                out["relay_url"] = ""

    if relay_url is not None:
        raw_url = str(relay_url).strip()
        if not raw_url:
            out["relay_url"] = ""
        else:
            try:
                clean_url = proxy_settings.validate_custom_relay_url(raw_url)
            except ValueError as exc:
                raise HTTPException(422, detail={"code": "INVALID_PROXY_RELAY_URL", "message": str(exc)}) from exc
            parsed_new = proxy_settings.parse_relay_url(clean_url)
            existing_enc = (
                existing_row["relay_url"]
                if existing_row is not None and "relay_url" in existing_row.keys()
                else ""
            )
            existing_plain = proxy_settings.decrypt_relay_url(existing_enc)
            parsed_old = proxy_settings.parse_relay_url(existing_plain) if existing_plain else None
            if (
                parsed_new
                and parsed_old
                and not parsed_new.get("username")
                and parsed_new.get("password") is None
                and (parsed_old.get("username") or parsed_old.get("password"))
                and parsed_new["protocol"] == parsed_old["protocol"]
                and parsed_new["host"].lower() == parsed_old["host"].lower()
                and parsed_new["port"] == parsed_old["port"]
            ):
                out["relay_url"] = proxy_settings.encrypt_relay_url(existing_plain)
            else:
                out["relay_url"] = proxy_settings.encrypt_relay_url(clean_url)
            if not out.get("relay_proxy_id"):
                out["relay_proxy_id"] = None

    return out


def serialize_proxy(row: sqlite3.Row, *, include_refresh_url: bool = True) -> dict[str, Any]:
    try:
        chromium_proxy_server(row)
        compatible = True
    except ValueError:
        compatible = False
    row_keys = set(row.keys())
    ip_type = row["ip_type"] if "ip_type" in row_keys else None
    isp_org = row["isp_org"] if "isp_org" in row_keys else None
    purity_score = row["purity_score"] if "purity_score" in row_keys else None
    usage_label = row["usage_label"] if "usage_label" in row_keys else None
    google_country = row["google_country"] if "google_country" in row_keys else None
    google_status = row["google_status"] if "google_status" in row_keys else None
    raw_google_captcha = row["google_captcha"] if "google_captcha" in row_keys else None
    google_captcha = None if raw_google_captcha is None else bool(raw_google_captcha)
    google_label = proxy_checker.format_google_geo_label(google_status, google_country, row["country"])
    relay_mode = proxy_settings.normalize_per_proxy_relay_mode(
        row["relay_mode"] if "relay_mode" in row_keys else "inherit",
        default="inherit",
    )
    raw_relay_plain = proxy_settings.decrypt_relay_url(row["relay_url"] if "relay_url" in row_keys else "")
    parsed_relay = proxy_settings.parse_relay_url(raw_relay_plain) if raw_relay_plain else None
    relay_url_redacted = parsed_relay["url"] if parsed_relay else ""
    has_relay_auth = bool(parsed_relay and (parsed_relay.get("username") or parsed_relay.get("password")))
    relay_proxy_id = (str(row["relay_proxy_id"]).strip() or None) if "relay_proxy_id" in row_keys and row["relay_proxy_id"] else None
    relay_proxy_name = (str(row["relay_proxy_name"]).strip() or None) if "relay_proxy_name" in row_keys and row["relay_proxy_name"] else None
    return {
        "id": row["id"],
        "name": row["name"],
        "group_name": str(row["group_name"] or "").strip() if "group_name" in row_keys else "",
        "protocol": row["protocol"],
        "host": row["host"],
        "port": row["port"],
        "username": row["username"],
        "has_password": bool(row["password"]),
        "has_ssh_key": bool(row["ssh_private_key"]) if "ssh_private_key" in row_keys else False,
        "has_ssh_passphrase": bool(row["ssh_passphrase"]) if "ssh_passphrase" in row_keys else False,
        "chromium_compatible": compatible,
        "exit_ip": row["exit_ip"],
        "country": row["country"],
        "timezone": row["timezone"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "latency_ms": row["latency_ms"],
        "isp_org": isp_org,
        "ip_type": ip_type,
        "ip_type_label": proxy_checker.IP_TYPE_LABELS.get(ip_type or "", "") if ip_type else None,
        "purity_score": purity_score,
        "usage_label": usage_label,
        "google_country": google_country,
        "google_status": google_status,
        "google_captcha": google_captcha,
        "google_label": google_label,
        "relay_mode": relay_mode,
        "relay_url": relay_url_redacted,
        "has_relay_auth": has_relay_auth,
        "relay_proxy_id": relay_proxy_id,
        "relay_proxy_name": relay_proxy_name,
        "has_refresh_url": bool(proxy_checker.decrypt_refresh_url(row["refresh_url"] if "refresh_url" in row_keys else "")),
        "refresh_url": (
            proxy_checker.decrypt_refresh_url(row["refresh_url"] if "refresh_url" in row_keys else "")
            if include_refresh_url
            else ""
        ),
        "auto_refresh": bool(row["auto_refresh"]) if "auto_refresh" in row_keys else False,
        "status": row["status"],
        "last_checked_at": row["last_checked_at"],
        "created_at": row["created_at"],
    }


def _bulk_proxy_fields(item: Any) -> dict:
    if not isinstance(item, dict):
        raise ValueError("代理条目必须为对象")
    protocol = item.get("protocol", "http")
    if not isinstance(protocol, str):
        raise ValueError("协议必须是 HTTP、HTTPS、SOCKS5、SOCKS5-TLS 或 SSH")
    try:
        protocol = proxy_settings.normalize_proxy_protocol(protocol, "http")
    except ValueError as exc:
        raise ValueError("协议必须是 HTTP、HTTPS、SOCKS5、SOCKS5-TLS 或 SSH") from exc
    host = normalize_host(item.get("host"))
    port = item.get("port")
    if isinstance(port, str) and re.fullmatch(r"[0-9]{1,5}", port.strip()):
        port = int(port.strip())
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("端口应为 1 至 65535 的整数")
    name, username, password = (item.get(k) for k in ("name", "username", "password"))
    for value in (name, username, password):
        if value is not None and (not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)):
            raise ValueError("名称或凭据含无效字符")
    ssh_private_key = item.get("ssh_private_key")
    ssh_passphrase = item.get("ssh_passphrase")
    if ssh_private_key is not None and not isinstance(ssh_private_key, str):
        raise ValueError("SSH 私钥必须是文本")
    if ssh_passphrase is not None and not isinstance(ssh_passphrase, str):
        raise ValueError("SSH 私钥口令必须是文本")
    if password and not username:
        raise ValueError("提供密码时需要填写用户名")
    if username and ":" in username and protocol not in ("socks5", "socks5-tls", "ssh"):
        raise ValueError("HTTP 代理用户名不能包含冒号")
    clean_ssh_key = ""
    clean_ssh_pp = ""
    if protocol == "ssh":
        if not (username or "").strip():
            raise ValueError("SSH 代理必须填写用户名")
        clean_ssh_pp = ssh_passphrase or ""
        clean_ssh_key = validate_ssh_private_key(ssh_private_key, clean_ssh_pp or None)
        if not clean_ssh_key:
            clean_ssh_pp = ""
        if not password and not clean_ssh_key:
            raise ValueError("SSH 代理请填写密码或 SSH 私钥")
    group_name = _clean_proxy_group_name(item.get("group_name"))
    return {"name": name or f"{host}:{port}", "group_name": group_name, "protocol": protocol, "host": host,
            "port": port, "username": username or None, "password": password or None,
            "ssh_private_key": clean_ssh_key, "ssh_passphrase": clean_ssh_pp}


def _chromium_proxy_in_use(conn: sqlite3.Connection, proxy_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM profiles WHERE proxy_id=? UNION ALL "
        "SELECT 1 FROM trashed_profiles WHERE purge_started=0 "
        "AND json_extract(profile_json, '$.proxy_id')=? LIMIT 1", (proxy_id, proxy_id),
    ).fetchone() is not None


def _upsert_custom_proxy(
    conn: sqlite3.Connection,
    *,
    name: str | None,
    group_name: str | None = None,
    protocol: str,
    host: str,
    port: int,
    username: str | None,
    password: str | None,
    ssh_private_key: str | None = None,
    ssh_passphrase: str | None = None,
    relay_mode: str | None = None,
    relay_url: str | None = None,
    relay_proxy_id: str | None = None,
    refresh_url: str | None = None,
    auto_refresh: bool | None = None,
) -> str:
    try:
        clean_proto = proxy_settings.normalize_proxy_protocol(protocol, "http")
        clean_host = normalize_host(host)
        chromium_proxy_server({"protocol": clean_proto, "host": clean_host, "port": int(port)})
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_CHROMIUM_PROXY", "message": str(exc)}) from exc

    try:
        clean_refresh_url = proxy_checker.validate_refresh_url(refresh_url) if refresh_url is not None else None
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_REFRESH_URL", "message": str(exc)}) from exc

    clean_user = (username or "").strip() or None
    clean_pass = password if password else None
    if clean_pass and not clean_user:
        raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "提供代理密码时必须填写用户名"})
    if clean_user and ":" in clean_user and clean_proto not in ("socks5", "socks5-tls", "ssh"):
        raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "HTTP/HTTPS 代理用户名不能包含冒号"})
    clean_ssh_key, clean_ssh_pp = _validate_ssh_credentials(
        clean_proto, clean_user, clean_pass, ssh_private_key, ssh_passphrase
    )

    candidates = conn.execute(
        "SELECT * FROM proxies WHERE protocol=? AND LOWER(host)=? AND port=?",
        (clean_proto, clean_host.lower(), int(port)),
    ).fetchall()
    for row in candidates:
        row_user = row["username"] or None
        try:
            row_pass = decrypt(row["password"]) if row["password"] else None
        except ValueError:
            row_pass = None
        row_key = ""
        row_pp = ""
        if clean_proto == "ssh":
            try:
                row_key = (decrypt(row["ssh_private_key"]) or "") if "ssh_private_key" in row.keys() and row["ssh_private_key"] else ""
                row_pp = (decrypt(row["ssh_passphrase"]) or "") if "ssh_passphrase" in row.keys() and row["ssh_passphrase"] else ""
            except ValueError:
                row_key, row_pp = "", ""
        if row_user == clean_user and row_pass == clean_pass and (
            clean_proto != "ssh" or (row_key == clean_ssh_key and row_pp == clean_ssh_pp)
        ):
            updates: list[str] = []
            params: list[Any] = []
            if name and name.strip() and row["name"] == f"{clean_host}:{port}":
                updates.append("name=?")
                params.append(name.strip()[:80])
            if group_name is not None:
                try:
                    updates.append("group_name=?")
                    params.append(_clean_proxy_group_name(group_name))
                except ValueError as exc:
                    raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
            relay_updates = _prepare_per_proxy_relay_fields(
                conn,
                proxy_id=row["id"],
                relay_mode=relay_mode,
                relay_url=relay_url,
                relay_proxy_id=relay_proxy_id,
                existing_row=row,
            )
            for rk, rv in relay_updates.items():
                updates.append(f"{rk}=?")
                params.append(rv)
            if clean_refresh_url is not None:
                updates.append("refresh_url=?")
                params.append(proxy_checker.encrypt_refresh_url(clean_refresh_url))
            if auto_refresh is not None:
                updates.append("auto_refresh=?")
                params.append(int(bool(auto_refresh)))
            if updates:
                updates.append("updated_at=?")
                params.append(db.now())
                conn.execute(f"UPDATE proxies SET {', '.join(updates)} WHERE id=?", (*params, row["id"]))
                if relay_updates:
                    proxy_settings.clear_relay_hint(clean_host, int(port))
            return row["id"]

    proxy_id = new_id("px")
    relay_init = _prepare_per_proxy_relay_fields(
        conn,
        proxy_id=proxy_id,
        relay_mode=relay_mode or "inherit",
        relay_url=relay_url,
        relay_proxy_id=relay_proxy_id,
    )
    ts = db.now()
    final_name = (name or "").strip()[:80] or proxy_parser._build_smart_name("", clean_host, int(port), clean_user)
    try:
        final_group = _clean_proxy_group_name(group_name)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    conn.execute(
        "INSERT INTO proxies(id, name, group_name, protocol, host, port, username, password, "
        "ssh_private_key, ssh_passphrase, "
        "relay_mode, relay_url, relay_proxy_id, refresh_url, auto_refresh, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unchecked', ?, ?)",
        (
            proxy_id,
            final_name,
            final_group,
            clean_proto,
            clean_host,
            int(port),
            clean_user,
            encrypt(clean_pass),
            encrypt(clean_ssh_key) or "",
            encrypt(clean_ssh_pp) or "",
            relay_init.get("relay_mode", "inherit"),
            relay_init.get("relay_url", ""),
            relay_init.get("relay_proxy_id"),
            proxy_checker.encrypt_refresh_url(clean_refresh_url),
            int(bool(auto_refresh)),
            ts,
            ts,
        ),
    )
    return proxy_id


@router.get("/api/v1/proxies")
def list_proxies(request: Request):
    include_ref = _can_read_proxy_secrets(request)
    with db.session() as conn:
        rows = conn.execute(
            "SELECT px.*, rpx.name AS relay_proxy_name, "
            "(SELECT COUNT(*) FROM profiles p WHERE p.proxy_id = px.id) AS used_by "
            "FROM proxies px "
            "LEFT JOIN proxies rpx ON rpx.id = px.relay_proxy_id "
            "ORDER BY px.created_at DESC"
        ).fetchall()
    data = []
    for row in rows:
        item = serialize_proxy(row, include_refresh_url=include_ref)
        item["used_by"] = row["used_by"]
        data.append(item)
    return {"data": data}


@router.post("/api/v1/proxies", status_code=201)
def create_proxy(payload: ProxyCreate):
    try:
        clean_protocol = proxy_settings.normalize_proxy_protocol(payload.protocol, "http")
    except ValueError:
        raise HTTPException(
            422, detail={"code": "INVALID_PROXY", "message": "协议必须是 http/https/socks5/socks5-tls/ssh"}
        ) from None
    clean_ssh_key, clean_ssh_pp = _validate_ssh_credentials(
        clean_protocol,
        payload.username,
        payload.password,
        payload.ssh_private_key,
        payload.ssh_passphrase,
    )
    try:
        clean_refresh_url = proxy_checker.validate_refresh_url(payload.refresh_url)
        encrypted_refresh_url = proxy_checker.encrypt_refresh_url(clean_refresh_url)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_REFRESH_URL", "message": str(exc)}) from exc
    try:
        clean_group_name = _clean_proxy_group_name(payload.group_name)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "代理名称不能为空"})
    proxy_id = new_id("px")
    ts = db.now()
    with db.session() as conn:
        relay_fields = _prepare_per_proxy_relay_fields(
            conn,
            proxy_id=proxy_id,
            relay_mode=payload.relay_mode,
            relay_url=payload.relay_url or None,
            relay_proxy_id=payload.relay_proxy_id,
        )
        conn.execute(
            "INSERT INTO proxies(id, name, group_name, protocol, host, port, username, password, "
            "ssh_private_key, ssh_passphrase, "
            "relay_mode, relay_url, relay_proxy_id, refresh_url, auto_refresh, "
            "status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unchecked', ?, ?)",
            (
                proxy_id,
                clean_name,
                clean_group_name,
                clean_protocol,
                payload.host,
                payload.port,
                payload.username,
                encrypt(payload.password),
                encrypt(clean_ssh_key) or "",
                encrypt(clean_ssh_pp) or "",
                relay_fields.get("relay_mode", "inherit"),
                relay_fields.get("relay_url", ""),
                relay_fields.get("relay_proxy_id"),
                encrypted_refresh_url,
                int(bool(payload.auto_refresh)),
                ts,
                ts,
            ),
        )
    db.log("proxy.create", proxy_id, {"name": clean_name, "group_name": clean_group_name})
    redacted_relay = proxy_settings.redact_proxy_url(
        proxy_settings.decrypt_relay_url(relay_fields.get("relay_url", ""))
    ) or ""
    return {
        "data": {
            "id": proxy_id,
            "name": clean_name,
            "group_name": clean_group_name,
            "protocol": clean_protocol,
            "status": "unchecked",
            "has_ssh_key": bool(clean_ssh_key),
            "has_ssh_passphrase": bool(clean_ssh_pp),
            "relay_mode": relay_fields.get("relay_mode", "inherit"),
            "relay_url": redacted_relay,
            "relay_proxy_id": relay_fields.get("relay_proxy_id"),
            "has_refresh_url": bool(clean_refresh_url),
            "refresh_url": clean_refresh_url,
            "auto_refresh": bool(payload.auto_refresh),
        }
    }


@router.post("/api/v1/proxies/bulk")
def bulk_create_proxies(payload: Any = Body(default=None)):
    """Import up to 500 proxy rows and report individual failures without exposing credentials."""
    items = payload.get("proxies") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        raise HTTPException(422, detail={"code": "INVALID_PAYLOAD", "message": "proxies 不能为空"})
    if len(items) > 500:
        raise HTTPException(422, detail={"code": "PROXY_BATCH_LIMIT", "message": "每次最多导入 500 条代理"})
    try:
        default_group_name = _clean_proxy_group_name(payload.get("default_group_name") if isinstance(payload, dict) else "")
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    created, skipped = [], []
    ts = db.now()
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = set()
        for row in conn.execute("SELECT protocol, host, port FROM proxies"):
            try:
                host = normalize_host(row["host"])
            except ValueError:
                continue
            existing.add((row["protocol"], host, row["port"]))
        for index, item in enumerate(items, start=1):
            line = item.get("line") if isinstance(item, dict) else None
            if type(line) is not int or line < 1:
                line = index
            try:
                values = _bulk_proxy_fields(item)
            except ValueError as exc:
                skipped.append({"line": line, "status": "invalid", "reason": str(exc)})
                continue
            if not values["group_name"] and default_group_name:
                values["group_name"] = default_group_name
            key = (values["protocol"], values["host"], values["port"])
            if key in existing:
                skipped.append({"line": line, "status": "duplicate", "reason": "已存在"})
                continue
            proxy_id = new_id("px")
            conn.execute(
                "INSERT INTO proxies(id, name, group_name, protocol, host, port, username, password, "
                "ssh_private_key, ssh_passphrase, "
                "status, created_at, updated_at) VALUES (:id, :name, :group_name, :protocol, :host, :port, "
                ":username, :password, :ssh_private_key, :ssh_passphrase, 'unchecked', :ts, :ts)",
                {**values, "id": proxy_id, "ts": ts,
                 "password": encrypt(values["password"]),
                 "ssh_private_key": encrypt(values["ssh_private_key"]) or "",
                 "ssh_passphrase": encrypt(values["ssh_passphrase"]) or ""},
            )
            existing.add(key)
            created.append({"id": proxy_id, "name": values["name"], "group_name": values["group_name"], "line": line})
    if created:
        db.log("proxy.bulk_create", None, {"count": len(created)})
    return {"data": {"created": len(created), "items": created, "skipped": skipped}}


@router.patch("/api/v1/proxies/{proxy_id}")
def update_proxy(proxy_id: str, payload: ProxyUpdate):
    fields = payload.model_dump(exclude_unset=True)
    raw_relay_mode = fields.pop("relay_mode", None)
    raw_relay_url = fields.pop("relay_url", None)
    raw_relay_proxy_id = fields.pop("relay_proxy_id", None)
    has_relay_change = any(x is not None for x in (raw_relay_mode, raw_relay_url, raw_relay_proxy_id))
    has_password_field = "password" in fields
    raw_password = fields.get("password")
    has_ssh_key_field = "ssh_private_key" in fields
    raw_ssh_key = fields.get("ssh_private_key")
    has_ssh_pp_field = "ssh_passphrase" in fields
    raw_ssh_pp = fields.get("ssh_passphrase")
    if "name" in fields and fields["name"] is not None:
        clean_name = fields["name"].strip()
        if not clean_name:
            raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "代理名称不能为空"})
        fields["name"] = clean_name[:80]
    if "group_name" in fields:
        try:
            fields["group_name"] = _clean_proxy_group_name(fields["group_name"])
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    if "protocol" in fields and fields["protocol"] is not None:
        try:
            fields["protocol"] = proxy_settings.normalize_proxy_protocol(fields["protocol"], "http")
        except ValueError:
            raise HTTPException(
                422, detail={"code": "INVALID_PROXY", "message": "协议必须是 http/https/socks5/socks5-tls/ssh"}
            ) from None
    if "refresh_url" in fields:
        try:
            fields["refresh_url"] = proxy_checker.encrypt_refresh_url(fields["refresh_url"])
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_REFRESH_URL", "message": str(exc)}) from exc
    if "auto_refresh" in fields:
        fields["auto_refresh"] = int(bool(fields["auto_refresh"]))
    if fields or has_relay_change:
        with db.session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM proxies WHERE id=?", (proxy_id,)).fetchone()
            if row is None:
                raise HTTPException(404, detail={"code": "PROXY_NOT_FOUND", "message": "代理不存在"})
            eff_proto = str(fields.get("protocol") or row["protocol"]).strip().lower()
            eff_user = fields["username"] if "username" in fields else row["username"]
            try:
                eff_pass = raw_password if has_password_field else (decrypt(row["password"]) if row["password"] else None)
                eff_ssh_key = (
                    raw_ssh_key
                    if has_ssh_key_field
                    else (decrypt(row["ssh_private_key"]) if "ssh_private_key" in row.keys() and row["ssh_private_key"] else "")
                )
                eff_ssh_pp = (
                    raw_ssh_pp
                    if has_ssh_pp_field
                    else (decrypt(row["ssh_passphrase"]) if "ssh_passphrase" in row.keys() and row["ssh_passphrase"] else "")
                )
            except ValueError as exc:
                raise HTTPException(422, detail={"code": "PROXY_CREDENTIAL", "message": str(exc)}) from exc
            if has_ssh_key_field and not (raw_ssh_key or "").strip() and not has_ssh_pp_field:
                eff_ssh_pp = ""
                fields["ssh_passphrase"] = ""
            if eff_proto == "ssh":
                clean_key, clean_pp = _validate_ssh_credentials(
                    eff_proto, eff_user, eff_pass, eff_ssh_key, eff_ssh_pp
                )
                if has_ssh_key_field:
                    fields["ssh_private_key"] = encrypt(clean_key) or ""
                if has_ssh_pp_field or (has_ssh_key_field and not clean_key):
                    fields["ssh_passphrase"] = encrypt(clean_pp) or ""
            else:
                if has_ssh_key_field:
                    fields["ssh_private_key"] = ""
                if has_ssh_pp_field:
                    fields["ssh_passphrase"] = ""
            if has_password_field:
                fields["password"] = encrypt(raw_password)
            if has_relay_change:
                relay_updates = _prepare_per_proxy_relay_fields(
                    conn,
                    proxy_id=proxy_id,
                    relay_mode=raw_relay_mode,
                    relay_url=raw_relay_url,
                    relay_proxy_id=raw_relay_proxy_id,
                    existing_row=row,
                )
                fields.update(relay_updates)
            endpoint_changed = any(
                k in fields and fields[k] != (row[k] if k in row.keys() else None)
                for k in ("host", "port", "protocol", "username", "password", "ssh_private_key", "ssh_passphrase")
            )
            if endpoint_changed:
                fields["status"] = "unchecked"
                if _chromium_proxy_in_use(conn, proxy_id):
                    try:
                        chromium_proxy_server({**dict(row), **fields})
                    except ValueError as exc:
                        raise HTTPException(422, detail={"code": "INVALID_CHROMIUM_PROXY", "message": str(exc)}) from exc
                    if conn.execute(
                        "SELECT 1 FROM profiles WHERE proxy_id=? AND status='running'",
                        (proxy_id,),
                    ).fetchone():
                        raise HTTPException(409, detail={"code": "PROFILE_RUNNING", "message": "请先关闭使用此代理的浏览器窗口"})
            fields["updated_at"] = db.now()
            assignments = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE proxies SET {assignments} WHERE id=?", (*fields.values(), proxy_id))
            if has_relay_change:
                proxy_settings.clear_relay_hint(str(fields.get("host") or row["host"]), int(fields.get("port") or row["port"]))
    return {"data": {"id": proxy_id}}


@router.post("/api/v1/proxies/batch-relay")
def batch_update_proxy_relay(payload: BatchProxyRelayRequest):
    """Batch-assign a per-proxy pre-proxy rule (or bypass/inherit) across selected proxies."""
    clean_ids = list(dict.fromkeys(str(x).strip() for x in payload.ids if str(x).strip()))
    if not clean_ids:
        raise HTTPException(422, detail={"code": "EMPTY_PROXIES", "message": "请先选择至少一条代理"})
    updated = 0
    skipped: list[str] = []
    ts = db.now()
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for pid in clean_ids:
            row = conn.execute("SELECT * FROM proxies WHERE id=?", (pid,)).fetchone()
            if row is None:
                skipped.append(pid)
                continue
            if payload.relay_proxy_id and payload.relay_proxy_id.strip() == pid:
                skipped.append(pid)
                continue
            relay_updates = _prepare_per_proxy_relay_fields(
                conn,
                proxy_id=pid,
                relay_mode=payload.relay_mode,
                relay_url=payload.relay_url,
                relay_proxy_id=payload.relay_proxy_id,
                existing_row=row,
            )
            relay_updates["updated_at"] = ts
            assignments = ", ".join(f"{k}=?" for k in relay_updates)
            conn.execute(f"UPDATE proxies SET {assignments} WHERE id=?", (*relay_updates.values(), pid))
            proxy_settings.clear_relay_hint(str(row["host"]), int(row["port"]))
            updated += 1
    db.log("proxy.batch_relay", None, {"updated": updated, "relay_mode": payload.relay_mode})
    return {"data": {"updated": updated, "skipped": skipped}}


@router.post("/api/v1/proxies/batch-group")
def batch_update_proxy_group(payload: BatchProxyGroupRequest):
    """Batch-assign or clear ``group_name`` across selected proxy nodes without affecting check status."""
    clean_ids = list(dict.fromkeys(str(x).strip() for x in payload.ids if str(x).strip()))
    if not clean_ids:
        raise HTTPException(422, detail={"code": "EMPTY_PROXIES", "message": "请先选择至少一条代理"})
    try:
        clean_group = _clean_proxy_group_name(payload.group_name)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    ts = db.now()
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        placeholders = ",".join("?" for _ in clean_ids)
        cur = conn.execute(
            f"UPDATE proxies SET group_name=?, updated_at=? WHERE id IN ({placeholders})",
            (clean_group, ts, *clean_ids),
        )
        updated = cur.rowcount
    db.log("proxy.batch_group", None, {"updated": updated, "group_name": clean_group})
    return {"data": {"updated": updated, "group_name": clean_group}}


@router.post("/api/v1/proxies/groups/rename")
def rename_proxy_group(payload: ProxyGroupRenameRequest):
    """Rename, merge, or clear a proxy group across all proxies belonging to ``old_name``."""
    try:
        old_name = _clean_proxy_group_name(payload.old_name)
        new_name = _clean_proxy_group_name(payload.new_name)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": str(exc)}) from exc
    if not old_name:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_GROUP", "message": "原分组名称不能为空"})
    ts = db.now()
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE proxies SET group_name=?, updated_at=? WHERE group_name=?",
            (new_name, ts, old_name),
        )
        updated = cur.rowcount
    db.log("proxy.group_rename", None, {"old_name": old_name, "new_name": new_name, "updated": updated})
    return {"data": {"old_name": old_name, "new_name": new_name, "updated": updated}}


@router.delete("/api/v1/proxies/{proxy_id}")
def delete_proxy(proxy_id: str):
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _chromium_proxy_in_use(conn, proxy_id):
            raise HTTPException(409, detail={
                "code": "PROXY_IN_USE", "message": "请先解绑使用此代理的环境。回收站内的环境可先恢复后解绑。",
            })
        dep_rows = conn.execute(
            "SELECT name FROM proxies WHERE relay_proxy_id=? ORDER BY name LIMIT 4",
            (proxy_id,),
        ).fetchall()
        if dep_rows:
            names = "、".join(str(r["name"]) for r in dep_rows[:3])
            suffix = " 等" if len(dep_rows) > 3 else ""
            raise HTTPException(
                409,
                detail={
                    "code": "PROXY_IN_USE_AS_RELAY",
                    "message": f"该代理正被其他代理用作前置代理（{names}{suffix}），请先修改它们的前置配置再删除。",
                },
            )
        conn.execute("UPDATE profiles SET proxy_id=NULL WHERE proxy_id=?", (proxy_id,))
        conn.execute("DELETE FROM proxies WHERE id=?", (proxy_id,))
    return {"data": {"id": proxy_id, "deleted": True}}


def _exit_ip_usage(
    exit_ip: str | None,
    *,
    exclude_profile_id: str | None = None,
    exclude_proxy_id: str | None = None,
) -> dict[str, Any] | None:
    """Report whether an exit IP is already bound to active profiles or saved proxies."""
    clean_ip = str(exit_ip or "").strip()
    if not clean_ip:
        return None
    norm_ip = clean_ip.lower()
    exclude_pid = str(exclude_profile_id or "").strip()
    exclude_px = str(exclude_proxy_id or "").strip()
    with db.session() as conn:
        prof_rows = conn.execute(
            """
            SELECT DISTINCT p.id, p.name
            FROM profiles p
            LEFT JOIN proxies px ON px.id = p.proxy_id
            WHERE LOWER(TRIM(COALESCE(px.exit_ip, ''))) = ?
               OR LOWER(TRIM(COALESCE(p.bound_exit_ip, ''))) = ?
            ORDER BY p.name ASC
            """,
            (norm_ip, norm_ip),
        ).fetchall()
        proxy_rows = conn.execute(
            "SELECT id FROM proxies WHERE LOWER(TRIM(COALESCE(exit_ip, ''))) = ?",
            (norm_ip,),
        ).fetchall()

    used_by_self = False
    other_profiles: list[dict[str, str]] = []
    for row in prof_rows:
        if exclude_pid and row["id"] == exclude_pid:
            used_by_self = True
            continue
        other_profiles.append({"id": row["id"], "name": row["name"]})

    other_proxy_count = sum(1 for row in proxy_rows if not exclude_px or row["id"] != exclude_px)
    return {
        "exit_ip": clean_ip,
        "used": len(other_profiles) > 0,
        "profile_count": len(other_profiles),
        "profiles": other_profiles[:8],
        "used_by_self": used_by_self,
        "proxy_count": other_proxy_count,
    }


def _attach_exit_ip_usage(
    result: dict[str, Any] | None,
    *,
    exclude_profile_id: str | None = None,
    exclude_proxy_id: str | None = None,
) -> dict[str, Any] | None:
    if not isinstance(result, dict):
        return result
    if result.get("status") in ("ok", "slow") and result.get("exit_ip"):
        usage = _exit_ip_usage(
            result.get("exit_ip"),
            exclude_profile_id=exclude_profile_id,
            exclude_proxy_id=exclude_proxy_id,
        )
        if usage is not None:
            result = {**result, "exit_ip_usage": usage}
    return result


@router.post("/api/v1/proxies/{proxy_id}/check")
def check_proxy(proxy_id: str, channel: str | None = None, exclude_profile_id: str | None = None):
    with db.session() as conn:
        row = conn.execute("SELECT * FROM proxies WHERE id=?", (proxy_id,)).fetchone()
    if row is None:
        raise HTTPException(404, detail={"code": "PROXY_NOT_FOUND", "message": "代理不存在"})
    result = proxy_checker.check_and_save(dict(row), channel=channel)
    result = _attach_exit_ip_usage(
        result,
        exclude_profile_id=exclude_profile_id,
        exclude_proxy_id=proxy_id,
    )
    db.log("proxy.check", proxy_id, {"status": result["status"]})
    return {"data": result}


@router.post("/api/v1/proxies/{proxy_id}/refresh-ip")
def refresh_proxy_exit_ip(
    proxy_id: str,
    recheck: bool = True,
    channel: str | None = None,
    exclude_profile_id: str | None = None,
):
    with db.session() as conn:
        row = conn.execute("SELECT * FROM proxies WHERE id=?", (proxy_id,)).fetchone()
    if row is None:
        raise HTTPException(404, detail={"code": "PROXY_NOT_FOUND", "message": "代理不存在"})
    ref_url = (row["refresh_url"] if "refresh_url" in row.keys() else "") or ""
    if not ref_url.strip():
        raise HTTPException(422, detail={"code": "MISSING_REFRESH_URL", "message": "该代理尚未配置刷新 URL"})
    try:
        ref_res = proxy_checker.trigger_proxy_refresh(ref_url)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "PROXY_REFRESH_FAILED", "message": str(exc)}) from exc

    check_res: dict[str, Any] | None = None
    if recheck:
        check_res = proxy_checker.check_and_save(dict(row), channel=channel)
        check_res = _attach_exit_ip_usage(
            check_res,
            exclude_profile_id=exclude_profile_id,
            exclude_proxy_id=proxy_id,
        )
    db.log("proxy.refresh_ip", proxy_id, {"recheck": recheck, "exit_ip": check_res.get("exit_ip") if check_res else None})
    return {"data": {"refresh": ref_res, "check": check_res}}


@router.post("/api/v1/proxies/refresh-url")
def trigger_adhoc_refresh_url(payload: ProxyRefreshUrlRequest):
    try:
        ref_res = proxy_checker.trigger_proxy_refresh(payload.refresh_url)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "PROXY_REFRESH_FAILED", "message": str(exc)}) from exc
    return {"data": ref_res}


@router.post("/api/v1/proxies/parse")
def parse_proxy_input(payload: ProxyParseRequest):
    try:
        parsed = proxy_parser.parse_proxy_text(payload.text)
    except proxy_parser.ProxyParseError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_TEXT", "message": str(exc)}) from exc
    return {"data": parsed}


@router.post("/api/v1/proxies/test")
def test_proxy_endpoint(payload: ProxyTestRequest):
    saved_row: sqlite3.Row | None = None
    encrypted_password: str | None = None
    encrypted_ssh_key: str | None = None
    encrypted_ssh_pp: str | None = None
    if payload.proxy_id and payload.proxy_id.strip():
        with db.session() as conn:
            saved_row = conn.execute(
                "SELECT * FROM proxies WHERE id=?", (payload.proxy_id.strip(),)
            ).fetchone()
        if saved_row is None:
            raise HTTPException(404, detail={"code": "PROXY_NOT_FOUND", "message": "代理不存在"})
        protocol = saved_row["protocol"]
        host = saved_row["host"]
        port = int(saved_row["port"])
        username = saved_row["username"] or None
        encrypted_password = saved_row["password"]
        saved_keys = set(saved_row.keys())
        encrypted_ssh_key = saved_row["ssh_private_key"] if "ssh_private_key" in saved_keys else None
        encrypted_ssh_pp = saved_row["ssh_passphrase"] if "ssh_passphrase" in saved_keys else None
        if payload.ssh_private_key is not None and payload.ssh_private_key.strip():
            clean_key, clean_pp = _validate_ssh_credentials(
                protocol, username, None, payload.ssh_private_key, payload.ssh_passphrase
            )
            encrypted_ssh_key = encrypt(clean_key)
            encrypted_ssh_pp = encrypt(clean_pp) if clean_pp else None
    elif payload.text and payload.text.strip() and not payload.host:
        try:
            parsed = proxy_parser.parse_proxy_text(payload.text)
        except proxy_parser.ProxyParseError as exc:
            raise HTTPException(422, detail={"code": "INVALID_PROXY_TEXT", "message": str(exc)}) from exc
        protocol = parsed["protocol"]
        host = parsed["host"]
        port = parsed["port"]
        username = parsed["username"]
        encrypted_password = encrypt(parsed["password"]) if parsed["password"] else None
        if protocol == "ssh":
            clean_key, clean_pp = _validate_ssh_credentials(
                protocol, username, parsed["password"], payload.ssh_private_key, payload.ssh_passphrase
            )
            encrypted_ssh_key = encrypt(clean_key) if clean_key else None
            encrypted_ssh_pp = encrypt(clean_pp) if clean_pp else None
    else:
        if not payload.host or not payload.port:
            raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "请填写代理主机和端口"})
        try:
            protocol = proxy_settings.normalize_proxy_protocol(payload.protocol, "http")
        except ValueError:
            raise HTTPException(
                422, detail={"code": "INVALID_PROXY", "message": "协议必须是 http/https/socks5/socks5-tls/ssh"}
            ) from None
        try:
            host = normalize_host(payload.host)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": str(exc)}) from exc
        port = int(payload.port)
        username = (payload.username or "").strip() or None
        encrypted_password = encrypt(payload.password) if payload.password else None
        if protocol == "ssh":
            clean_key, clean_pp = _validate_ssh_credentials(
                protocol, username, payload.password, payload.ssh_private_key, payload.ssh_passphrase
            )
            encrypted_ssh_key = encrypt(clean_key) if clean_key else None
            encrypted_ssh_pp = encrypt(clean_pp) if clean_pp else None

    check_kw: dict[str, Any] = {"channel": payload.channel}
    if encrypted_ssh_key:
        check_kw["ssh_private_key"] = encrypted_ssh_key
    if encrypted_ssh_pp:
        check_kw["ssh_passphrase"] = encrypted_ssh_pp
    if saved_row is not None:
        check_kw["proxy_id"] = saved_row["id"]
    eff_mode = payload.relay_mode if payload.relay_mode is not None else (
        saved_row["relay_mode"] if saved_row is not None and "relay_mode" in saved_row.keys() else None
    )
    if eff_mode is not None:
        check_kw["relay_mode"] = eff_mode

    if payload.relay_proxy_id is not None:
        clean_node = payload.relay_proxy_id.strip()
        if clean_node:
            if saved_row is not None and clean_node == saved_row["id"]:
                raise HTTPException(422, detail={"code": "INVALID_PROXY_RELAY_NODE", "message": "不能将代理自身设为自己的前置代理"})
            check_kw["relay_proxy_id"] = clean_node
    elif saved_row is not None and payload.relay_url is None and "relay_proxy_id" in saved_row.keys() and saved_row["relay_proxy_id"]:
        check_kw["relay_proxy_id"] = str(saved_row["relay_proxy_id"])

    if payload.relay_url is not None and payload.relay_url.strip():
        try:
            clean_rurl = proxy_settings.validate_custom_relay_url(payload.relay_url)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_PROXY_RELAY_URL", "message": str(exc)}) from exc
        # Preserve stored relay credentials when testing a saved proxy with its redacted relay URL
        if saved_row is not None and "relay_url" in saved_row.keys() and saved_row["relay_url"]:
            old_plain = proxy_settings.decrypt_relay_url(saved_row["relay_url"])
            p_new = proxy_settings.parse_relay_url(clean_rurl)
            p_old = proxy_settings.parse_relay_url(old_plain) if old_plain else None
            if (
                p_new and p_old
                and not p_new.get("username") and p_new.get("password") is None
                and (p_old.get("username") or p_old.get("password"))
                and p_new["protocol"] == p_old["protocol"]
                and p_new["host"].lower() == p_old["host"].lower()
                and p_new["port"] == p_old["port"]
            ):
                clean_rurl = old_plain
        check_kw["relay_url"] = clean_rurl
    elif saved_row is not None and payload.relay_url is None and "relay_url" in saved_row.keys() and saved_row["relay_url"] and not check_kw.get("relay_proxy_id"):
        check_kw["relay_url"] = saved_row["relay_url"]

    result = proxy_checker.check_proxy(
        protocol,
        host,
        port,
        username,
        encrypted_password,
        **check_kw,
    )
    result = _attach_exit_ip_usage(
        result,
        exclude_profile_id=payload.exclude_profile_id,
        exclude_proxy_id=saved_row["id"] if saved_row is not None else None,
    )
    return {"data": result}


@router.get("/api/v1/network/direct-ip")
def get_direct_ip(refresh: bool = False, channel: str = "ipinfo"):
    if not refresh and not bool(db.get_setting("direct_ip_probe_enabled", True)):
        return {
            "data": {
                "status": "disabled",
                "disabled": True,
                "exit_ip": None,
                "country": None,
                "region": None,
                "city": None,
                "timezone": None,
                "locale": None,
                "latitude": None,
                "longitude": None,
                "latency_ms": None,
                "error": None,
            }
        }
    return {"data": proxy_checker.check_direct_ip(channel=channel, force_refresh=refresh)}


@router.get("/api/v1/network/system-proxy")
def get_system_proxy(probe: bool = False, channel: str = "ipinfo"):
    if probe:
        return {"data": proxy_checker.check_system_proxy(channel=channel)}
    sys_proxy = proxy_checker._system_proxy_url()
    from ..core import proxy_settings

    return {
        "data": {
            "configured": bool(sys_proxy),
            "system_proxy": proxy_settings.redact_proxy_url(sys_proxy),
        }
    }


@router.get("/api/v1/network/preproxy")
def get_preproxy_status():
    from ..core import proxy_settings

    mode = proxy_settings.normalize_relay_mode(db.get_setting("proxy_relay_mode", "auto"), default="auto")
    raw_custom = proxy_settings.configured_relay_url()
    parsed_custom = proxy_settings.parse_relay_url(raw_custom) if raw_custom else None
    custom_redacted = parsed_custom["url"] if parsed_custom else ""
    sys_redacted = proxy_settings.redact_proxy_url(proxy_checker._system_proxy_url())
    source = "custom" if custom_redacted else ("system" if sys_redacted else "none")
    effective = custom_redacted or sys_redacted
    return {
        "data": {
            "relay_mode": mode,
            "relay_source": source,
            "custom_relay_url": custom_redacted,
            "has_custom_relay_auth": bool(
                parsed_custom and (parsed_custom.get("username") or parsed_custom.get("password"))
            ),
            "system_proxy_url": sys_redacted,
            "effective_relay_url": effective,
            "configured": bool(effective),
        }
    }


@router.get("/api/v1/network/preproxy/detect")
def detect_local_preproxies():
    return {"data": proxy_checker.detect_local_preproxies()}


@router.post("/api/v1/proxies/preproxy/probe")
def probe_preproxy_endpoint(payload: PreproxyProbeRequest = Body(default_factory=PreproxyProbeRequest)):
    try:
        res = proxy_checker.probe_preproxy(payload.relay_url, channel=payload.channel)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PROXY_RELAY_URL", "message": str(exc)}) from exc
    return {"data": res}


def _proxy_binding_sync_fields(
    conn: sqlite3.Connection,
    profile_row: sqlite3.Row,
    target_proxy_id: str | None,
) -> dict[str, Any]:
    """Mirror PATCH /profiles/{id} WebRTC & locale_auto alignment when binding or unbinding a proxy."""
    updates: dict[str, Any] = {"proxy_id": target_proxy_id}
    prev_proxy_id = profile_row["proxy_id"] if "proxy_id" in profile_row.keys() else None
    cur_webrtc = str(profile_row["webrtc_policy"] or "standard") if "webrtc_policy" in profile_row.keys() else "standard"
    if target_proxy_id and cur_webrtc == "standard":
        updates["webrtc_policy"] = "proxy"
    elif not target_proxy_id and prev_proxy_id and cur_webrtc == "proxy":
        updates["webrtc_policy"] = "standard"

    row_locale_auto = (
        int(profile_row["locale_auto"])
        if "locale_auto" in profile_row.keys() and profile_row["locale_auto"] is not None
        else 1
    )
    if target_proxy_id != prev_proxy_id and row_locale_auto == 1:
        if target_proxy_id:
            p_geo = conn.execute(
                "SELECT timezone, country, exit_ip FROM proxies WHERE id=?",
                (target_proxy_id,),
            ).fetchone()
            if p_geo is not None:
                px_lang, px_tz = profile_defaults.resolve_ip_locale(
                    proxy_country=p_geo["country"] or "",
                    proxy_timezone=p_geo["timezone"] or "",
                    proxy_exit_ip=p_geo["exit_ip"] or "",
                    allow_cached_direct_ip=False,
                )
                updates["browser_timezone"] = px_tz
                updates["browser_language"] = px_lang
        else:
            updates["browser_timezone"] = ""
            updates["browser_language"] = ""
    return updates


@router.put("/api/v1/profiles/{profile_id}/proxy")
def assign_profile_proxy(profile_id: str, payload: ProfileProxyAssignRequest, request: Request):
    check_res: dict[str, Any] | None = None
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        profile = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(404, detail={"code": "PROFILE_NOT_FOUND", "message": "环境不存在"})
        if profile["status"] in ("starting", "running", "stopping") or launcher._active_session(conn, profile_id):
            raise HTTPException(409, detail={"code": "PROFILE_RUNNING", "message": "请先关闭该浏览器窗口再修改代理"})

        if payload.mode == "direct":
            target_proxy_id = None
        elif payload.mode == "pool":
            if not payload.proxy_id:
                target_proxy_id = None
            else:
                px = conn.execute("SELECT * FROM proxies WHERE id=?", (payload.proxy_id,)).fetchone()
                if px is None:
                    raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "所选代理不存在"})
                try:
                    chromium_proxy_server(px)
                except ValueError as exc:
                    raise HTTPException(422, detail={"code": "INVALID_CHROMIUM_PROXY", "message": str(exc)}) from exc
                has_pool_proxy_edits = any(
                    v is not None
                    for v in (
                        payload.refresh_url,
                        payload.auto_refresh,
                        payload.relay_mode,
                        payload.relay_url,
                        payload.relay_proxy_id,
                    )
                )
                if has_pool_proxy_edits:
                    allowed = security.allowed_profile_ids_for_auth(getattr(request.state, "auth", None))
                    if allowed is not None:
                        raise HTTPException(
                            403,
                            detail={
                                "code": "SCOPE_DENIED",
                                "message": "受限范围的访问令牌不允许修改全局代理池配置",
                                "required_scope": "admin",
                            },
                        )
                    upd_parts: list[str] = []
                    upd_vals: list[Any] = []
                    relay_upd = _prepare_per_proxy_relay_fields(
                        conn,
                        proxy_id=payload.proxy_id,
                        relay_mode=payload.relay_mode,
                        relay_url=payload.relay_url,
                        relay_proxy_id=payload.relay_proxy_id,
                        existing_row=px,
                    )
                    for rk, rv in relay_upd.items():
                        upd_parts.append(f"{rk}=?")
                        upd_vals.append(rv)
                    if payload.refresh_url is not None:
                        try:
                            upd_parts.append("refresh_url=?")
                            upd_vals.append(proxy_checker.encrypt_refresh_url(payload.refresh_url))
                        except ValueError as exc:
                            raise HTTPException(422, detail={"code": "INVALID_REFRESH_URL", "message": str(exc)}) from exc
                    if payload.auto_refresh is not None:
                        upd_parts.append("auto_refresh=?")
                        upd_vals.append(int(bool(payload.auto_refresh)))
                    if upd_parts:
                        upd_parts.append("updated_at=?")
                        upd_vals.append(db.now())
                        conn.execute(f"UPDATE proxies SET {', '.join(upd_parts)} WHERE id=?", (*upd_vals, payload.proxy_id))
                        if relay_upd:
                            proxy_settings.clear_relay_hint(str(px["host"]), int(px["port"]))
                target_proxy_id = payload.proxy_id
        else:
            if payload.text and payload.text.strip() and not payload.host:
                try:
                    parsed = proxy_parser.parse_proxy_text(payload.text)
                except proxy_parser.ProxyParseError as exc:
                    raise HTTPException(422, detail={"code": "INVALID_PROXY_TEXT", "message": str(exc)}) from exc
                target_proxy_id = _upsert_custom_proxy(
                    conn,
                    name=payload.name or parsed["name"],
                    group_name=payload.group_name,
                    protocol=parsed["protocol"],
                    host=parsed["host"],
                    port=parsed["port"],
                    username=parsed["username"],
                    password=parsed["password"],
                    ssh_private_key=payload.ssh_private_key,
                    ssh_passphrase=payload.ssh_passphrase,
                    relay_mode=payload.relay_mode,
                    relay_url=payload.relay_url,
                    relay_proxy_id=payload.relay_proxy_id,
                    refresh_url=payload.refresh_url,
                    auto_refresh=payload.auto_refresh,
                )
            else:
                if not payload.host or not payload.port:
                    raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "请填写代理主机和端口"})
                target_proxy_id = _upsert_custom_proxy(
                    conn,
                    name=payload.name,
                    group_name=payload.group_name,
                    protocol=payload.protocol,
                    host=payload.host,
                    port=int(payload.port),
                    username=payload.username,
                    password=payload.password,
                    ssh_private_key=payload.ssh_private_key,
                    ssh_passphrase=payload.ssh_passphrase,
                    relay_mode=payload.relay_mode,
                    relay_url=payload.relay_url,
                    relay_proxy_id=payload.relay_proxy_id,
                    refresh_url=payload.refresh_url,
                    auto_refresh=payload.auto_refresh,
                )

        sync_fields = _proxy_binding_sync_fields(conn, profile, target_proxy_id)
        sync_fields["updated_at"] = db.now()
        assignments = ", ".join(f"{col}=?" for col in sync_fields)
        conn.execute(
            f"UPDATE profiles SET {assignments} WHERE id=?",
            (*sync_fields.values(), profile_id),
        )

    has_relay_override = any(v is not None for v in (payload.relay_mode, payload.relay_url, payload.relay_proxy_id))
    if target_proxy_id and payload.auto_check:
        with db.session() as conn:
            px_row = conn.execute("SELECT * FROM proxies WHERE id=?", (target_proxy_id,)).fetchone()
        if px_row is not None and (payload.mode == "custom" or px_row["status"] == "unchecked" or has_relay_override):
            check_res = proxy_checker.check_and_save(dict(px_row), channel=payload.channel)
            check_res = _attach_exit_ip_usage(
                check_res,
                exclude_profile_id=profile_id,
                exclude_proxy_id=target_proxy_id,
            )

    db.log("profile.proxy_assign", profile_id, {"mode": payload.mode, "proxy_id": target_proxy_id})
    updated = get_profile_row(profile_id)
    return {"data": {"profile": serialize_profile(updated), "check": check_res}}


@router.post("/api/v1/profiles/batch-proxy")
def batch_assign_profile_proxies(payload: BatchProxyAssignRequest, request: Request):
    """Batch bind or unbind proxies across selected profiles with running-window & anti-reuse guards."""
    clean_pids = [pid for pid in dict.fromkeys(str(x).strip() for x in payload.profile_ids) if pid]
    if not clean_pids:
        raise HTTPException(422, detail={"code": "EMPTY_PROFILES", "message": "请先勾选至少一个浏览器环境"})
    ok_acl, acl_code, acl_msg = security.check_profile_acl(getattr(request.state, "auth", None), clean_pids)
    if not ok_acl:
        raise HTTPException(403, detail={"code": acl_code, "message": acl_msg, "required_scope": "profile-acl"})

    parsed_lines: list[dict[str, Any]] = []
    if payload.mode == "one_to_one":
        if payload.proxy_text and payload.proxy_text.strip():
            try:
                parsed_lines = proxy_parser.parse_proxy_lines(
                    payload.proxy_text, default_protocol=payload.default_protocol
                )
            except proxy_parser.ProxyParseError as exc:
                raise HTTPException(422, detail={"code": "INVALID_PROXY_TEXT", "message": str(exc)}) from exc
        elif not payload.proxy_ids:
            raise HTTPException(
                422,
                detail={"code": "MISSING_PROXIES", "message": "一对一分配请粘贴代理列表或从代理池勾选至少一条代理"},
            )
    elif payload.mode == "shared":
        if payload.proxy_text and payload.proxy_text.strip() and not payload.proxy_id:
            try:
                parsed_lines = [
                    proxy_parser.parse_proxy_text(payload.proxy_text, default_protocol=payload.default_protocol)
                ]
            except proxy_parser.ProxyParseError as exc:
                raise HTTPException(422, detail={"code": "INVALID_PROXY_TEXT", "message": str(exc)}) from exc
        elif not payload.proxy_id:
            raise HTTPException(
                422,
                detail={"code": "MISSING_PROXY", "message": "请选择或粘贴要共用的目标代理"},
            )

    results: list[dict[str, Any]] = []
    updated_count = 0
    skipped_running = 0
    skipped_unassigned = 0
    missing_profiles = 0
    assigned_proxy_ids: list[str] = []

    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if payload.mode == "one_to_one":
            seen_one_to_one_px: set[str] = set()
            if parsed_lines:
                for line_idx, item in enumerate(parsed_lines, start=1):
                    px_id = _upsert_custom_proxy(
                        conn,
                        name=item["name"],
                        protocol=item["protocol"],
                        host=item["host"],
                        port=int(item["port"]),
                        username=item["username"],
                        password=item["password"],
                    )
                    if px_id in seen_one_to_one_px:
                        raise HTTPException(
                            422,
                            detail={
                                "code": "DUPLICATE_PROXY_IN_ONE_TO_ONE",
                                "message": f"一对一独立分配模式下不允许重复的代理行（第 {line_idx} 行与前文重复），请去重后再试；如需共用请切换为「共用同一条代理」模式",
                            },
                        )
                    seen_one_to_one_px.add(px_id)
                    assigned_proxy_ids.append(px_id)
            else:
                for raw_entry in payload.proxy_ids or []:
                    raw_px_id = str(raw_entry).strip()
                    if not raw_px_id:
                        continue
                    if raw_px_id in seen_one_to_one_px:
                        raise HTTPException(
                            422,
                            detail={
                                "code": "DUPLICATE_PROXY_IN_ONE_TO_ONE",
                                "message": f"一对一独立分配模式下不允许重复传入同一代理 ID（{raw_px_id}）",
                            },
                        )
                    px_row = conn.execute("SELECT * FROM proxies WHERE id=?", (raw_px_id,)).fetchone()
                    if px_row is None:
                        raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": f"所选代理不存在：{raw_px_id}"})
                    try:
                        chromium_proxy_server(px_row)
                    except ValueError as exc:
                        raise HTTPException(422, detail={"code": "INVALID_CHROMIUM_PROXY", "message": str(exc)}) from exc
                    seen_one_to_one_px.add(raw_px_id)
                    assigned_proxy_ids.append(raw_px_id)
        elif payload.mode == "shared":
            if parsed_lines:
                item = parsed_lines[0]
                shared_px_id = _upsert_custom_proxy(
                    conn,
                    name=item["name"],
                    protocol=item["protocol"],
                    host=item["host"],
                    port=int(item["port"]),
                    username=item["username"],
                    password=item["password"],
                )
            else:
                shared_px_id = str(payload.proxy_id or "").strip()
                px_row = conn.execute("SELECT * FROM proxies WHERE id=?", (shared_px_id,)).fetchone()
                if px_row is None:
                    raise HTTPException(422, detail={"code": "INVALID_PROXY", "message": "所选代理不存在"})
                try:
                    chromium_proxy_server(px_row)
                except ValueError as exc:
                    raise HTTPException(422, detail={"code": "INVALID_CHROMIUM_PROXY", "message": str(exc)}) from exc
            assigned_proxy_ids = [shared_px_id]

        ts = db.now()
        proxy_cursor = 0
        for pid in clean_pids:
            prof = conn.execute(
                "SELECT id, name, status, proxy_id, webrtc_policy, locale_auto FROM profiles WHERE id=?",
                (pid,),
            ).fetchone()
            if prof is None:
                missing_profiles += 1
                results.append({"id": pid, "ok": False, "status": "not_found", "message": "环境不存在"})
                continue
            if prof["status"] in ("starting", "running", "stopping") or launcher._active_session(conn, pid):
                skipped_running += 1
                results.append({"id": pid, "ok": False, "status": "skipped_running", "message": "环境正在运行，已自动跳过"})
                continue

            if payload.mode == "direct":
                target_px: str | None = None
            elif payload.mode == "shared":
                target_px = assigned_proxy_ids[0]
            else:
                if proxy_cursor >= len(assigned_proxy_ids):
                    skipped_unassigned += 1
                    results.append({
                        "id": pid,
                        "ok": False,
                        "status": "skipped_no_proxy",
                        "message": "提供的代理数量不足，为防关联保持原代理未修改",
                    })
                    continue
                target_px = assigned_proxy_ids[proxy_cursor]
                proxy_cursor += 1

            sync_fields = _proxy_binding_sync_fields(conn, prof, target_px)
            sync_fields["updated_at"] = ts
            assignments = ", ".join(f"{col}=?" for col in sync_fields)
            conn.execute(
                f"UPDATE profiles SET {assignments} WHERE id=?",
                (*sync_fields.values(), pid),
            )
            updated_count += 1
            results.append({"id": pid, "ok": True, "status": "updated", "proxy_id": target_px})

    db.log(
        "profile.batch_proxy",
        None,
        {
            "mode": payload.mode,
            "selected": len(clean_pids),
            "updated": updated_count,
            "skipped_running": skipped_running,
            "skipped_unassigned": skipped_unassigned,
        },
    )
    return {
        "data": {
            "mode": payload.mode,
            "total_selected": len(clean_pids),
            "updated": updated_count,
            "skipped_running": skipped_running,
            "skipped_unassigned": skipped_unassigned,
            "missing_profiles": missing_profiles,
            "proxy_pool_count": len(assigned_proxy_ids),
            "results": results,
        }
    }


@router.post("/api/v1/profiles/{profile_id}/align-proxy")
def align_profile_proxy(profile_id: str):
    with db.session() as conn:
        profile = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
        if profile is None:
            raise HTTPException(404, detail={"code": "PROFILE_NOT_FOUND", "message": "环境不存在"})
        if not profile["proxy_id"]:
            raise HTTPException(422, detail={"code": "NO_PROXY", "message": "环境未绑定代理"})
        proxy = conn.execute("SELECT * FROM proxies WHERE id=?", (profile["proxy_id"],)).fetchone()
    if proxy is None:
        raise HTTPException(422, detail={"code": "PROXY_FAILED", "message": "绑定的代理不存在"})
    result = proxy_checker.check_and_save(dict(proxy))
    if result["status"] in ("failed", "mismatch"):
        raise HTTPException(422, detail={
            "code": "PROXY_UNAVAILABLE",
            "message": result.get("error") or "代理不可用",
        })
    timezone_val = result.get("timezone") or geoip.timezone_for_country(result.get("country"))
    language = geoip.locale_for_country(result.get("country"), result.get("locale"))
    if not timezone_val or not language:
        raise HTTPException(422, detail={
            "code": "GEOIP_UNAVAILABLE",
            "message": "代理出口地区缺少可用的时区或语言",
        })
    with db.session() as conn:
        conn.execute(
            "UPDATE profiles SET browser_timezone=?, browser_language=?, locale_auto=1, updated_at=? WHERE id=?",
            (timezone_val, language, db.now(), profile_id),
        )
    db.log("profile.align_proxy", profile_id,
           {"country": result.get("country"), "timezone": timezone_val, "language": language})
    return {"data": {
        "profile_id": profile_id,
        "country": result.get("country"),
        "exit_ip": result.get("exit_ip"),
        "latitude": result.get("latitude"),
        "longitude": result.get("longitude"),
        "browser_timezone": timezone_val,
        "browser_language": language,
    }}


@router.post("/api/v1/proxies/check-batch")
def check_proxies(payload: dict[str, Any]):
    ids = payload.get("ids") or []
    channel = str(payload.get("channel") or "").strip().lower() or None
    workers = int(db.get_setting("batch_concurrency", 5))

    def run(proxy_id: str) -> dict:
        with db.session() as conn:
            row = conn.execute("SELECT * FROM proxies WHERE id=?", (proxy_id,)).fetchone()
        if row is None:
            return {"id": proxy_id, "status": "failed", "error": "not found"}
        res = proxy_checker.check_and_save(dict(row), channel=channel)
        return _attach_exit_ip_usage(res, exclude_proxy_id=proxy_id) or res

    if not ids:
        return {"data": []}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return {"data": list(pool.map(run, ids))}


@router.get("/api/v1/proxies/conflicts")
def list_proxy_conflicts():
    """Detect same-platform profiles sharing a proxy or identical exit IP (anti-association guard)."""
    with db.session() as conn:
        proxy_rows = conn.execute("SELECT id, name, exit_ip FROM proxies").fetchall()
        proxies = {r["id"]: {"id": r["id"], "name": r["name"], "exit_ip": (r["exit_ip"] or "").strip()} for r in proxy_rows}
        profiles = conn.execute(
            "SELECT id, name, proxy_id, social_platform FROM profiles WHERE COALESCE(proxy_id, '') != ''"
        ).fetchall()

    # Group by (platform, ip_or_proxy_key)
    buckets: dict[tuple[str, str], list[dict[str, str]]] = {}
    for p in profiles:
        pid = p["proxy_id"]
        if pid not in proxies:
            continue
        raw_plats = [
            social_accounts.normalize_platform(x)
            for x in str(p["social_platform"] or "").split(",")
            if x.strip()
        ]
        plats = [x for x in raw_plats if x and x != "custom"]
        if not plats:
            continue
        exit_ip = proxies[pid]["exit_ip"]
        net_key = f"ip:{exit_ip}" if exit_ip else f"proxy:{pid}"
        for plat in plats:
            buckets.setdefault((plat, net_key), []).append(
                {"id": p["id"], "name": p["name"], "proxy_id": pid, "exit_ip": exit_ip}
            )

    conflicts: list[dict[str, Any]] = []
    by_proxy: dict[str, list[dict[str, Any]]] = {}
    for (plat, net_key), members in buckets.items():
        if len(members) < 2:
            continue
        proxy_ids = sorted({m["proxy_id"] for m in members})
        exit_ip = members[0]["exit_ip"]
        item = {
            "platform": plat,
            "platform_label": social_accounts.SOCIAL_PLATFORMS.get(plat, {}).get("label", plat),
            "net_key": net_key,
            "exit_ip": exit_ip,
            "proxy_ids": proxy_ids,
            "profiles": [{"id": m["id"], "name": m["name"], "proxy_id": m["proxy_id"]} for m in members],
        }
        conflicts.append(item)
        for px_id in proxy_ids:
            by_proxy.setdefault(px_id, []).append(item)
    return {"data": {"conflicts": conflicts, "by_proxy": by_proxy}}
