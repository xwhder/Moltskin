"""System health, stats, engine capabilities, settings, mobile pairing & profile import/export routes."""

from __future__ import annotations

from contextlib import ExitStack
from html import unescape as html_unescape
import hmac
import json
import os
import re
import sqlite3
import sys
import time
from typing import Any
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError, model_validator

from moltskin._chromium import native as chromium_native
from moltskin import __version__
from moltskin._platforms import current as host_platform

from ..core import chromium, chromium_presets, config, db, default_browser, launcher, profile_defaults, profile_helpers, proxy_checker, proxy_settings, security, widevine
from ..core.profile_helpers import (
    _check_chromium_proxy,
    _check_engine_options,
    _normalize_modules,
    _set_profile_module,
    _validate_badge_color,
)
from ..core.proxy_settings import chromium_proxy_server
from ..core.schemas import ImportedProfile, PROFILE_FORMAT_VERSION
from ..core.security import (
    VALID_SCOPES,
    create_scoped_token,
    get_token,
    list_scoped_tokens,
    revoke_scoped_token,
)

router = APIRouter()


class ImportRequest(BaseModel):
    version: int = PROFILE_FORMAT_VERSION
    profiles: list[Any] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def read_file(cls, value: Any) -> Any:
        if isinstance(value, list):
            return {"profiles": value}
        if not isinstance(value, dict):
            raise HTTPException(422, detail={"code": "INVALID_PROFILE_FILE", "message": "配置文件应包含环境列表。"})
        envelopes = [value]
        if value.get("profiles") is None and isinstance(value.get("data"), dict):
            envelopes.append(value["data"])
        for envelope in envelopes:
            version = envelope.get("version", PROFILE_FORMAT_VERSION)
            if type(version) is not int:
                raise HTTPException(
                    422,
                    detail={
                        "code": "INVALID_PROFILE_FORMAT_VERSION",
                        "message": "配置文件的 version 必须是整数。",
                    },
                )
            if not 1 <= version <= PROFILE_FORMAT_VERSION:
                raise HTTPException(
                    422,
                    detail={
                        "code": "UNSUPPORTED_PROFILE_FORMAT_VERSION",
                        "message": f"此配置文件的格式版本为 {version}，当前支持 1 至 {PROFILE_FORMAT_VERSION}。此次未导入任何环境。",
                    },
                )
        data = envelopes[-1]
        if "profiles" in data and not isinstance(data["profiles"], list):
            raise HTTPException(422, detail={"code": "INVALID_PROFILE_FILE", "message": "配置文件中的 profiles 必须是列表。"})
        return data


class ProfileSelection(BaseModel):
    ids: list[str] = Field(min_length=1)


@router.get("/api/v1/health")
def health(panel_challenge: str | None = None):
    result = {"status": "ok", "version": __version__}
    if panel_challenge and re.fullmatch(r"[0-9a-f]{32}", panel_challenge):
        message = b"moltskin-panel-v1\x00" + panel_challenge.encode("ascii")
        result["panel_proof"] = hmac.digest(get_token().strip().encode(), message, "sha256").hex()
    return result


@router.get("/api/v1/export/profiles")
def export_profiles():
    return _profile_export()


@router.post("/api/v1/export/profiles")
def export_selected_profiles(selection: ProfileSelection):
    return _profile_export(selection.ids)


def _profile_export(ids: list[str] | None = None):
    query = """
        SELECT p.*, g.name AS group_name, px.name AS proxy_name,
               COALESCE(pm.module, '') AS module_key,
               px.protocol, px.host, px.port, px.username
        FROM profiles p
        LEFT JOIN groups g ON g.id = p.group_id
        LEFT JOIN proxies px ON px.id = p.proxy_id
        LEFT JOIN profile_modules pm ON pm.profile_id = p.id
    """
    params: tuple[Any, ...] = ()
    if ids is not None:
        query += " WHERE p.id IN (SELECT value FROM json_each(?))"
        params = (json.dumps(ids),)
    else:
        query += " WHERE p.id != ?"
        params = (default_browser.DEFAULT_BROWSER_ID,)
    with db.session() as conn:
        rows = conn.execute(query + " ORDER BY p.created_at, p.id", params).fetchall()
    if ids is not None:
        missing = sorted(set(ids) - {row["id"] for row in rows})
        if missing:
            raise HTTPException(
                409,
                detail={
                    "code": "PROFILE_SELECTION_CHANGED",
                    "missing_ids": missing,
                    "message": f"选中的环境有 {len(missing)} 个已不存在，请刷新后重新选择",
                },
            )
    items = []
    for row in rows:
        fingerprint = json.loads(row["fingerprint"] or "{}")
        items.append(
            {
                "name": row["name"],
                "engine": row["engine"],
                "chromium_version": row["chromium_version"],
                "chromium_user_agent": row["chromium_user_agent"],
                "preview_platform": row["preview_platform"],
                "preview_platform_version": row["preview_platform_version"],
                "preview_architecture": row["preview_architecture"],
                "local_fonts": row["local_fonts"],
                "media_capture": row["media_capture"],
                "geolocation": row["geolocation"],
                "geolocation_latitude": row["geolocation_latitude"],
                "geolocation_longitude": row["geolocation_longitude"],
                "geolocation_accuracy": float(row["geolocation_accuracy"] or 0),
                "webrtc_policy": row["webrtc_policy"],
                "webrtc_public_ip": (
                    str(row["webrtc_public_ip"] or "")
                    if "webrtc_public_ip" in row.keys()
                    else ""
                ),
                "hardware_reporting": row["hardware_reporting"],
                "canvas_readback": row["canvas_readback"],
                "webgl_debug_info": row["webgl_debug_info"],
                "chromium_js_heap_mb": row["chromium_js_heap_mb"],
                "chromium_mute_audio": bool(row["chromium_mute_audio"]),
                "chromium_renderer_limit": row["chromium_renderer_limit"],
                "chromium_hardware_concurrency": row["chromium_hardware_concurrency"],
                "chromium_device_memory": row["chromium_device_memory"],
                "browser_language": row["browser_language"],
                "browser_timezone": row["browser_timezone"],
                "browser_window_size": row["browser_window_size"],
                "chromium_screen": row["chromium_screen"],
                "chromium_platform": row["chromium_platform"],
                "chromium_webgl": row["chromium_webgl"],
                "chromium_canvas_noise": bool(row["chromium_canvas_noise"]),
                "chromium_audio_noise": bool(row["chromium_audio_noise"]),
                "chromium_speech_factory_only": (
                    bool(row["chromium_speech_factory_only"])
                    if "chromium_speech_factory_only" in row.keys()
                    else False
                ),
                "chromium_do_not_track": (
                    str(row["chromium_do_not_track"] or "default")
                    if "chromium_do_not_track" in row.keys()
                    else "default"
                ),
                "chromium_gpu_mode": (
                    str(row["chromium_gpu_mode"] or "default")
                    if "chromium_gpu_mode" in row.keys()
                    else "default"
                ),
                "startup_page": row["startup_page"],
                "startup_urls": json.loads(row["startup_urls"] or "[]"),
                "block_images": bool(row["block_images"]),
                "module": db.format_profile_modules(row["module_key"]),
                "modules": db.parse_profile_modules(row["module_key"]),
                "badge_text": row["badge_text"] if "badge_text" in row.keys() else "",
                "badge_color": row["badge_color"] if "badge_color" in row.keys() else "",
                "external_id": (row["external_id"] if "external_id" in row.keys() else "") or "",
                "group": row["group_name"],
                "tags": json.loads(row["tags"] or "[]"),
                "remark": row["remark"],
                "os": row["os"],
                "headless": bool(row["headless"]),
                "fingerprint": fingerprint,
                "proxy": {
                    "name": row["proxy_name"],
                    "protocol": row["protocol"],
                    "host": row["host"],
                    "port": row["port"],
                    "username": row["username"],
                }
                if row["proxy_name"] is not None
                else None,
            }
        )
    version = 1
    if any(
        item["chromium_do_not_track"] != "default"
        or item["chromium_gpu_mode"] != "default"
        for item in items
    ):
        version = 19
    elif any(
        item["webrtc_policy"] in ("forward", "local")
        or item["webrtc_public_ip"]
        for item in items
    ):
        version = 18
    elif any(
        item["geolocation"] in ("auto", "custom")
        or item["geolocation_latitude"] is not None
        or item["geolocation_longitude"] is not None
        or item["geolocation_accuracy"]
        or item["webrtc_policy"] != "standard"
        or item["startup_page"] in ("restore", "custom")
        or item["startup_urls"]
        for item in items
    ):
        version = 17
    elif any(item["chromium_hardware_concurrency"] or item["chromium_device_memory"] for item in items):
        version = 16
    elif any(item["chromium_audio_noise"] for item in items):
        version = 15
    elif any(item["chromium_canvas_noise"] for item in items):
        version = 14
    elif any(item["chromium_webgl"] for item in items):
        version = 13
    elif any(item["chromium_platform"] for item in items):
        version = 12
    elif any(item["chromium_screen"] for item in items):
        version = 11
    elif any(item["hardware_reporting"] == "limited" for item in items):
        version = 10
    elif any(item["canvas_readback"] == "blocked" or item["webgl_debug_info"] == "blocked" for item in items):
        version = 9
    elif any(item["proxy"] for item in items):
        version = 8
    elif any(
        item["preview_platform"] or item["preview_platform_version"] or item["preview_architecture"]
        for item in items
    ):
        version = 7
    elif any(item["chromium_user_agent"] for item in items):
        version = 6
    elif any(
        item["chromium_mute_audio"]
        or item["chromium_renderer_limit"]
        or item["chromium_js_heap_mb"]
        or item["chromium_version"]
        for item in items
    ):
        version = 5
    elif any(item["browser_language"] or item["browser_timezone"] or item["browser_window_size"] for item in items):
        version = 4
    elif any(item["geolocation"] == "blocked" for item in items):
        version = 3
    elif any(item["media_capture"] == "blocked" for item in items):
        version = 2
    payload = {"version": version, "exported_at": db.now(), "profiles": items}
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="moltskin-profiles.json"'},
    )


def _read_import_profile(raw: Any):
    item = ImportedProfile.model_validate(raw)
    item.name = item.name.strip()
    if not item.name:
        raise ValueError("名称为空")
    if item.startup_page == "custom" and not item.startup_urls:
        raise ValueError("自定义启动页模式请至少填写一个网址")
    _check_engine_options(item.engine, item.local_fonts, item.fingerprint, item)
    if item.proxy:
        chromium_proxy_server({**item.proxy.model_dump(), "password": item.proxy.password})
    elif item.proxy_id:
        raise ValueError("导入 Chromium 代理需要包含代理的协议、主机和端口")
    if "os" in item.model_fields_set and item.os != "native":
        raise ValueError("Chromium 使用本机操作系统")
    item.os = "native"
    return item


def _store_import_profile(item: Any) -> str:
    ts = db.now()
    profile_id = profile_helpers.new_id("pf")
    user_data_dir = config.PROFILES_DIR / profile_id
    with ExitStack() as cleanup:
        with db.session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            name = db.available_profile_name(conn, item.name)

            group_id = None
            group_name = (item.group or "").strip()
            if group_name:
                group = conn.execute("SELECT id FROM groups WHERE name=?", (group_name,)).fetchone()
                if group:
                    group_id = group["id"]
                else:
                    group_id = profile_helpers.new_id("grp")
                    conn.execute(
                        "INSERT INTO groups(id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (group_id, group_name, ts, ts),
                    )

            proxy_id = None
            proxy = item.proxy
            if proxy is not None:
                match = conn.execute(
                    "SELECT id FROM proxies WHERE protocol=? AND host=? AND port=? AND COALESCE(username,'')=? "
                    "ORDER BY (name=?) DESC, id LIMIT 1",
                    (proxy.protocol, proxy.host, proxy.port, proxy.username or "", proxy.name or proxy.host),
                ).fetchone()
                if match:
                    proxy_id = match["id"]
                else:
                    proxy_id = profile_helpers.new_id("px")
                    conn.execute(
                        "INSERT INTO proxies(id, name, protocol, host, port, username, password, status, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, '', 'unchecked', ?, ?)",
                        (proxy_id, proxy.name or proxy.host, proxy.protocol, proxy.host, proxy.port, proxy.username, ts, ts),
                    )

            if proxy_id:
                _check_chromium_proxy(conn, proxy_id)
            has_manual_locale = bool(
                (item.browser_language or "").strip() or (item.browser_timezone or "").strip()
            )
            locale_auto_val = 0 if has_manual_locale else 1
            conn.execute(
                "INSERT INTO profiles(id, name, group_id, proxy_id, tags, remark, os, fingerprint, "
                "user_data_dir, headless, status, created_at, updated_at, engine, chromium_version, local_fonts, media_capture, "
                "geolocation, geolocation_latitude, geolocation_longitude, geolocation_accuracy, webrtc_policy, webrtc_public_ip, "
                "startup_page, startup_urls, block_images, chromium_js_heap_mb, chromium_mute_audio, chromium_renderer_limit, "
                "chromium_hardware_concurrency, chromium_device_memory, "
                "browser_language, browser_timezone, locale_auto, browser_window_size, chromium_screen, chromium_platform, chromium_webgl, chromium_canvas_noise, chromium_audio_noise, chromium_speech_factory_only, chromium_do_not_track, chromium_gpu_mode, chromium_user_agent, "
                "preview_platform, preview_platform_version, preview_architecture, canvas_readback, webgl_debug_info, hardware_reporting, badge_text, badge_color) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    profile_id,
                    name,
                    group_id,
                    proxy_id,
                    json.dumps(item.tags, ensure_ascii=False),
                    item.remark,
                    "native",
                    json.dumps(item.fingerprint, ensure_ascii=False),
                    str(user_data_dir),
                    int(item.headless),
                    ts,
                    ts,
                    "chromium",
                    item.chromium_version,
                    item.local_fonts,
                    item.media_capture,
                    item.geolocation,
                    item.geolocation_latitude,
                    item.geolocation_longitude,
                    float(item.geolocation_accuracy or 0),
                    item.webrtc_policy,
                    item.webrtc_public_ip,
                    item.startup_page,
                    json.dumps(item.startup_urls, ensure_ascii=False),
                    int(item.block_images),
                    item.chromium_js_heap_mb,
                    int(item.chromium_mute_audio),
                    item.chromium_renderer_limit,
                    item.chromium_hardware_concurrency,
                    item.chromium_device_memory,
                    item.browser_language,
                    item.browser_timezone,
                    locale_auto_val,
                    item.browser_window_size,
                    item.chromium_screen,
                    item.chromium_platform,
                    item.chromium_webgl,
                    int(item.chromium_canvas_noise),
                    int(item.chromium_audio_noise),
                    int(item.chromium_speech_factory_only),
                    item.chromium_do_not_track,
                    item.chromium_gpu_mode,
                    item.chromium_user_agent,
                    item.preview_platform,
                    item.preview_platform_version,
                    item.preview_architecture,
                    item.canvas_readback,
                    item.webgl_debug_info,
                    item.hardware_reporting,
                    str(item.badge_text or "").strip()[:32],
                    _validate_badge_color(item.badge_color),
                ),
            )
            _set_profile_module(
                conn, profile_id, _normalize_modules(item.modules, item.module)
            )
            db.mount_default_extensions(conn, profile_id)
            user_data_dir.mkdir(mode=0o700)
            cleanup.callback(user_data_dir.rmdir)
        cleanup.pop_all()
    return name


@router.post("/api/v1/import/profiles")
def import_profiles(payload: ImportRequest):
    if not payload.profiles:
        raise HTTPException(422, detail={"code": "NOTHING_TO_IMPORT", "message": "没有可导入的环境"})
    created = 0
    renamed = []
    skipped = []
    for index, raw in enumerate(payload.profiles, start=1):
        try:
            item = _read_import_profile(raw)
            name = _store_import_profile(item)
        except ValidationError as exc:
            fields = [".".join(map(str, err["loc"])) or "环境" for err in exc.errors()]
            reason = f"格式不正确的字段：{'、'.join(fields)}"
        except HTTPException as exc:
            reason = exc.detail["message"]
        except ValueError as exc:
            reason = str(exc)
        except (OSError, sqlite3.Error) as exc:
            reason = f"无法保存环境：{exc}"
        else:
            created += 1
            if name != item.name:
                renamed.append({"from": item.name, "to": name})
            continue
        label = raw.get("name") if isinstance(raw, dict) else None
        skipped.append({"row": index, "name": label if isinstance(label, str) else "", "reason": reason})

    db.log("profiles.import", None, {"created": created, "renamed": len(renamed), "skipped": len(skipped)})
    return {"data": {"created": created, "renamed": renamed, "skipped": skipped}}


@router.get("/api/v1/stats")
def stats():
    launcher.reap_stale()
    today_start = db.today_start_utc()
    with db.session() as conn:
        total, running, crashed, opened = conn.execute(
            """SELECT COUNT(*), COUNT(CASE WHEN status='running' THEN 1 END),
                      COUNT(CASE WHEN status='crashed' THEN 1 END), COUNT(last_opened_at)
               FROM profiles WHERE id != ?""",
            (default_browser.DEFAULT_BROWSER_ID,),
        ).fetchone()
        limits = db.get_settings({"max_concurrent": 10, "profile_limit": 200, "daily_open_limit": 20000}, conn=conn)
        today_opened = db.count_launches_since(conn, today_start)
        proxy_rows = conn.execute("SELECT status, COUNT(*) AS n FROM proxies GROUP BY status").fetchall()
        groups = conn.execute("SELECT COUNT(*) AS n FROM groups").fetchone()["n"]
        tags = conn.execute(
            "SELECT COUNT(DISTINCT value) AS n FROM profiles, json_each(profiles.tags) WHERE profiles.id != ?",
            (default_browser.DEFAULT_BROWSER_ID,),
        ).fetchone()["n"]
        trashed = conn.execute("SELECT COUNT(*) AS n FROM trashed_profiles").fetchone()["n"]
        pending_cleanups = conn.execute("SELECT COUNT(*) FROM pending_profile_cleanups").fetchone()[0]
    proxy_stats = {"ok": 0, "slow": 0, "failed": 0, "unchecked": 0}
    for row in proxy_rows:
        if row["status"] in proxy_stats:
            proxy_stats[row["status"]] = row["n"]
    proxy_total = sum(proxy_stats.values())
    return {
        "data": {
            "profiles_total": total,
            "profiles_running": running,
            "profiles_crashed": crashed,
            "profiles_opened": opened,
            "trashed_total": trashed,
            "pending_cleanup_total": pending_cleanups,
            "today_opened": today_opened,
            **limits,
            "groups_total": groups,
            "tags_total": tags,
            "proxies_total": proxy_total,
            "proxies_ok": proxy_stats["ok"] + proxy_stats["slow"],
            "proxies_failed": proxy_stats["failed"],
        }
    }


def _host_os_label() -> str:
    return host_platform.host_os_label()


def _chromium_policy_support(capabilities: frozenset[str]) -> dict[str, bool]:
    return {
        **{
            f"supports_{key}": flag in capabilities
            for key, (flag, _) in chromium.PRESET_CAPABILITIES.items()
        },
        "supports_media_capture_policy": chromium_native.MEDIA_CAPTURE_CAPABILITY in capabilities,
        "supports_geolocation_policy": chromium_native.GEOLOCATION_CAPABILITY in capabilities,
        "supports_geolocation_spoof_policy": chromium_native.GEOLOCATION_SPOOF_CAPABILITY in capabilities,
        "supports_webrtc_ip_policy": chromium_native.WEBRTC_IP_CAPABILITY in capabilities,
        "supports_webgl_debug_info_policy": chromium_native.WEBGL_DEBUG_INFO_CAPABILITY in capabilities,
        "supports_hardware_reporting_policy": chromium_native.HARDWARE_REPORTING_CAPABILITY in capabilities,
        "supports_canvas_readback_policy": chromium_native.CANVAS_READBACK_CAPABILITY in capabilities,
        "supports_canvas_noise_policy": chromium_native.CANVAS_NOISE_CAPABILITY in capabilities,
        "supports_audio_noise_policy": chromium_native.AUDIO_NOISE_CAPABILITY in capabilities,
        "supports_speech_factory_only_policy": chromium_native.SPEECH_FACTORY_ONLY_CAPABILITY in capabilities,
    }


@router.get("/api/v1/engine")
def engine():
    """Report installed Moltskin Chromium builds and supported capabilities."""
    builds, chromium_version, problem = chromium_native.build_catalog()
    installed_versions = [
        {"version": build.version, **_chromium_policy_support(build.capabilities)}
        for build in builds.values()
    ]
    default_capabilities = builds[chromium_version].capabilities if chromium_version else frozenset()
    return {
        "data": {
            "dashboard_startup_available": config.OPEN_MANAGER,
            "chromium": {
                "available": bool(builds),
                "version": chromium_version,
                "message": problem,
                "installed_versions": installed_versions,
                "supports_custom_user_agent": True,
                "supports_session_workbench": True,
                "preview_platforms": config.PREVIEW_PLATFORMS,
                "preview_architectures": config.PREVIEW_ARCHITECTURES,
                "chromium_js_heap_limits": config.CHROMIUM_JS_HEAP_LIMITS,
                "chromium_renderer_limits": config.CHROMIUM_RENDERER_LIMITS,
                "chromium_hardware_concurrency_values": config.CHROMIUM_HARDWARE_CONCURRENCY_VALUES,
                "chromium_device_memory_values": config.CHROMIUM_DEVICE_MEMORY_VALUES,
                "browser_languages": config.CHROMIUM_BROWSER_LANGUAGES,
                "host_os": _host_os_label(),
                "host_os_family": host_platform.family,
                "host_arch": host_platform.host_arch(),
                "browser_timezones": config.CHROMIUM_BROWSER_TIMEZONES,
                "browser_window_sizes": config.CHROMIUM_BROWSER_WINDOW_SIZES,
                "chromium_screen_presets": config.CHROMIUM_SCREEN_PRESETS,
                "chromium_platform_presets": config.CHROMIUM_PLATFORM_PRESETS,
                "chromium_webgl_presets": config.CHROMIUM_WEBGL_PRESETS,
                "incompatible_presets": [
                    {"platform": platform, "webgl": webgl, "message": reason}
                    for platform in config.CHROMIUM_PLATFORM_PRESETS
                    for webgl in config.CHROMIUM_WEBGL_PRESETS
                    if (reason := chromium_presets.compatibility_error(platform, webgl))
                ],
                "apple_silicon_valid_cores": {
                    chip: list(cores)
                    for chip, cores in chromium_presets.APPLE_SILICON_VALID_CORES.items()
                },
                "apple_silicon_min_macos": {
                    chip: ".".join(str(x) for x in ver)
                    for chip, ver in chromium_presets.APPLE_SILICON_MIN_MACOS.items()
                },
                **_chromium_policy_support(default_capabilities),
            },
        }
    }


# `agent_*` keys are reserved for the internal Side Agent vault namespace and must never leak
# via GET /settings; agent_mcp_servers entries may carry URL-query credentials / stdio env secrets,
# so it is writable via PUT (config.DEFAULTS) but deliberately excluded from the public read allowlist.
_PUBLIC_SETTINGS_KEYS = (frozenset(config.DEFAULTS) | {"widevine_auto_migrated_notice"}) - {"agent_mcp_servers"}


def _can_read_admin_settings_secrets(request: Request | None) -> bool:
    if request is None:
        return False
    auth = getattr(getattr(request, "state", None), "auth", None)
    if auth is None:
        return False
    agent_hdr = request.headers.get("x-moltskin-agent", "").strip()
    if security.is_external_ai_caller(auth, agent_hdr):
        return False
    return bool(auth.is_master or "admin" in auth.scopes)


@router.get("/api/v1/settings")
def get_settings(request: Request):
    with db.session() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    # Explicit allowlist prevents internal subsystem tables (e.g., sms_gateway_config with
    # plaintext webhook_secret, team_sync_config, agent_* vaults) from leaking via /settings.
    data = {
        row["key"]: json.loads(row["value"])
        for row in rows
        if row["key"] in _PUBLIC_SETTINGS_KEYS
    }
    data.setdefault("background_resident", sys.platform != "win32")
    data.setdefault("quit_on_last_window_close", True)
    data.setdefault("keep_background_windows_active", False)
    data.setdefault("direct_ip_probe_enabled", True)
    data.setdefault("proxy_external_intel_enabled", False)
    data.setdefault("ai_block_external_secret_routes", True)
    data.setdefault("ai_redact_page_secrets", True)
    data.setdefault("ai_protect_default_browser", False)
    data.setdefault("ai_blocked_profile_ids", [])
    allowed_ids = security.allowed_profile_ids_for_auth(getattr(request.state, "auth", None))
    if allowed_ids is not None and isinstance(data.get("ai_blocked_profile_ids"), list):
        data["ai_blocked_profile_ids"] = [
            pid for pid in data["ai_blocked_profile_ids"] if str(pid) in allowed_ids
        ]
    data.setdefault("proxy_relay_mode", "auto")
    raw_custom_relay = proxy_settings.decrypt_relay_url(data.get("proxy_relay_url"))
    parsed_custom_relay = proxy_settings.parse_relay_url(raw_custom_relay) if raw_custom_relay else None
    redacted_custom_relay = parsed_custom_relay["url"] if parsed_custom_relay else ""
    redacted_sys_proxy = proxy_settings.redact_proxy_url(proxy_checker._system_proxy_url())
    data["proxy_relay_url"] = redacted_custom_relay
    data["has_proxy_relay_auth"] = bool(
        parsed_custom_relay and (parsed_custom_relay.get("username") or parsed_custom_relay.get("password"))
    )
    data["system_proxy_url"] = redacted_sys_proxy
    data["proxy_relay_source"] = "custom" if redacted_custom_relay else ("system" if redacted_sys_proxy else "none")
    data["effective_relay_url"] = redacted_custom_relay or redacted_sys_proxy
    data.setdefault("widevine_cdm_mode", "off")
    data.setdefault("widevine_cdm_path", "")
    data.setdefault("widevine_auto_migrated_notice", False)
    data.setdefault("ui_mode", "light")
    data.setdefault("social_notify_desktop", True)
    data.setdefault("social_notify_on_success", False)
    raw_webhook = str(data.setdefault("social_notify_webhook_url", "") or "").strip()
    data["has_social_notify_webhook"] = bool(raw_webhook)
    if not _can_read_admin_settings_secrets(request):
        data["social_notify_webhook_url"] = ""
    data.setdefault("social_missed_grace_minutes", 60)
    data["profile_defaults"] = profile_defaults.get_profile_defaults()
    data["data_dir"] = str(config.DATA_DIR)
    try:
        _, _, caps = chromium.resolve_build("")
    except Exception:  # noqa: BLE001
        caps = frozenset()
    data["widevine_status"] = widevine.get_status(
        mode=str(data["widevine_cdm_mode"] or "off"),
        custom_path=str(data["widevine_cdm_path"] or ""),
        capabilities=caps,
    )
    return {"data": data}


def _sync_background_resident_flag(enabled: bool) -> None:
    try:
        flag_path = config.DATA_DIR / "background_resident"
        flag_path.write_text("1" if enabled else "0", encoding="utf-8")
    except OSError:
        pass


def _post_macos_panel_theme_notification() -> None:
    if sys.platform != "darwin":
        return
    try:
        import ctypes

        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFNotificationCenterGetDistributedCenter.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFNotificationCenterPostNotification.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool
        ]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        center = cf.CFNotificationCenterGetDistributedCenter()
        name = cf.CFStringCreateWithCString(None, b"com.moltskin.panel.themeChanged", 0x08000100)
        if center and name:
            cf.CFNotificationCenterPostNotification(center, name, None, None, True)
            cf.CFRelease(name)
    except Exception:  # noqa: BLE001
        pass


def _sync_panel_ui_mode(mode: str) -> None:
    norm = "dark" if str(mode or "").strip().lower() == "dark" else "light"
    try:
        (config.DATA_DIR / "panel_ui_mode").write_text(norm, encoding="utf-8")
    except OSError:
        pass
    _post_macos_panel_theme_notification()


@router.put("/api/v1/settings")
def put_settings(request: Request, payload: dict[str, Any]):
    # Validate before writing any other setting in the same request. Reading a
    # legacy template remains lossless so the user can still open and fix it.
    if "profile_defaults" in payload:
        try:
            defaults = profile_defaults.normalize_profile_defaults(payload["profile_defaults"])
            if error := chromium_presets.compatibility_error(
                defaults["chromium_platform"],
                defaults["chromium_webgl"],
                user_agent=defaults.get("chromium_user_agent", ""),
            ):
                raise ValueError(error)
            if defaults["startup_page"] == "custom" and not defaults["startup_urls"]:
                raise ValueError("自定义启动页模式请至少填写一个网址")
            payload["profile_defaults"] = defaults
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_PROFILE_DEFAULTS", "message": str(exc)}) from exc
    if "widevine_cdm_mode" in payload:
        raw_wv_mode = str(payload["widevine_cdm_mode"] or "").strip().lower()
        if raw_wv_mode not in widevine.VALID_MODES:
            raise HTTPException(
                422,
                detail={"code": "INVALID_WIDEVINE_MODE", "message": "Widevine CDM 模式无效，仅支持 auto / custom / off"},
            )
        payload["widevine_cdm_mode"] = raw_wv_mode
    if "proxy_relay_mode" in payload:
        raw_relay_mode = str(payload["proxy_relay_mode"] or "").strip().lower()
        if raw_relay_mode not in proxy_settings.VALID_PROXY_RELAY_MODES:
            raise HTTPException(
                422,
                detail={"code": "INVALID_PROXY_RELAY_MODE", "message": "前置代理中转模式无效，仅支持 auto / always / off"},
            )
        payload["proxy_relay_mode"] = raw_relay_mode
    if "proxy_relay_url" in payload:
        raw_relay_url = str(payload["proxy_relay_url"] or "").strip()
        if not raw_relay_url:
            payload["proxy_relay_url"] = ""
        else:
            try:
                clean_relay_url = proxy_settings.validate_custom_relay_url(raw_relay_url)
            except ValueError as exc:
                raise HTTPException(
                    422,
                    detail={"code": "INVALID_PROXY_RELAY_URL", "message": str(exc)},
                ) from exc
            new_parsed = proxy_settings.parse_relay_url(clean_relay_url)
            existing_plain = proxy_settings.decrypt_relay_url(db.get_setting("proxy_relay_url", ""))
            existing_redacted = proxy_settings.redact_proxy_url(existing_plain) if existing_plain else ""
            # Preserve existing saved credentials when the UI submits back the redacted URL unchanged.
            if (
                existing_plain
                and new_parsed
                and not new_parsed.get("username")
                and not new_parsed.get("password")
                and new_parsed["url"] == existing_redacted
                and not payload.get("clear_proxy_relay_auth")
            ):
                payload["proxy_relay_url"] = proxy_settings.encrypt_relay_url(existing_plain)
            else:
                payload["proxy_relay_url"] = proxy_settings.encrypt_relay_url(clean_relay_url)
    if "widevine_cdm_path" in payload:
        payload["widevine_cdm_path"] = widevine.sanitize_custom_path(payload["widevine_cdm_path"])
    if "widevine_cdm_mode" in payload or "widevine_cdm_path" in payload:
        eff_wv_mode = payload.get("widevine_cdm_mode", db.get_setting("widevine_cdm_mode", "off"))
        eff_wv_path = payload.get("widevine_cdm_path", db.get_setting("widevine_cdm_path", ""))
        if eff_wv_mode == "custom" and eff_wv_path and widevine.validate_cdm_dir(eff_wv_path) is None:
            raise HTTPException(
                422,
                detail={
                    "code": "INVALID_WIDEVINE_PATH",
                    "message": "自定义 Widevine CDM 目录无效（需包含 manifest.json 与当前架构的 _platform_specific 动态库）",
                },
            )
    if "api_allow_lan" in payload:
        raw_lan = payload["api_allow_lan"]
        if isinstance(raw_lan, bool):
            payload["api_allow_lan"] = raw_lan
        elif isinstance(raw_lan, int) and raw_lan in (0, 1):
            payload["api_allow_lan"] = bool(raw_lan)
        elif isinstance(raw_lan, str) and raw_lan.strip().lower() in ("true", "1", "yes", "on", "false", "0", "no", "off"):
            payload["api_allow_lan"] = raw_lan.strip().lower() in ("true", "1", "yes", "on")
        else:
            raise HTTPException(
                422,
                detail={"code": "INVALID_API_ALLOW_LAN", "message": "api_allow_lan 必须为布尔值（true / false）"},
            )
    if "agent_mcp_servers" in payload:
        from ..core import agent_mcp

        try:
            payload["agent_mcp_servers"] = agent_mcp.validate_and_encrypt_servers(payload["agent_mcp_servers"])
        except ValueError as exc:
            raise HTTPException(
                422,
                detail={"code": "INVALID_AGENT_MCP_SERVERS", "message": str(exc)},
            ) from exc
    allowed = set(config.DEFAULTS)
    for key, value in payload.items():
        if key in allowed:
            if key in (
                "quit_on_last_window_close",
                "keep_background_windows_active",
                "direct_ip_probe_enabled",
                "proxy_external_intel_enabled",
                "ai_block_external_secret_routes",
                "ai_redact_page_secrets",
                "ai_protect_default_browser",
                "auto_open_default_browser",
            ):
                value = bool(value)
            elif key == "ai_blocked_profile_ids":
                if not isinstance(value, list):
                    raise HTTPException(
                        422,
                        detail={"code": "INVALID_AI_BLOCKED_PROFILES", "message": "ai_blocked_profile_ids 必须是窗口 ID 数组"},
                    )
                value = sorted({str(pid).strip() for pid in value if str(pid or "").strip()})
            elif key == "ui_mode":
                value = "dark" if str(value or "").strip().lower() == "dark" else "light"
            db.set_setting(key, value)
            if key in ("proxy_relay_mode", "proxy_relay_url"):
                proxy_settings.clear_all_relay_hints()
            elif key == "agent_mcp_servers":
                from ..core import agent_mcp

                agent_mcp.clear_schema_cache()
            if key == "widevine_cdm_mode":
                db.set_setting("widevine_auto_migrated_notice", False)
            elif key == "background_resident":
                _sync_background_resident_flag(bool(value))
            elif key == "ui_mode":
                _sync_panel_ui_mode(str(value))
    return get_settings(request)


_GITHUB_RELEASES_API = "https://api.github.com/repos/yushui2022/Moltskin-Browser/releases?per_page=12"
_GITHUB_RELEASES_ATOM = "https://github.com/yushui2022/Moltskin-Browser/releases.atom"
_GITHUB_RELEASES_WEB = "https://github.com/yushui2022/Moltskin-Browser/releases"
_UPDATE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_UPDATE_CACHE_TTL = 600.0


def _parse_semver(raw: str) -> tuple[int, int, int, int, int]:
    """Compare tags like v0.13.0-beta < v0.13.0 < v0.14.0-alpha.1 < v0.14.0-beta.2 < v0.14.0."""
    s = (raw or "").strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?(?:-([a-zA-Z]+)(?:\.?(\d+))?)?", s)
    if not m:
        return (0, 0, 0, 0, 0)
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    pre = (m.group(4) or "").lower()
    pre_num = int(m.group(5) or 0)
    pre_rank = 3 if not pre else (2 if pre.startswith("rc") else (1 if pre.startswith("beta") else 0))
    return (major, minor, patch, pre_rank, pre_num)


def _fetch_releases_from_atom() -> list[dict[str, Any]]:
    """Fetch releases from GitHub's public Atom feed (no 60 req/hr IP rate limit)."""
    req = urllib.request.Request(
        _GITHUB_RELEASES_ATOM,
        headers={"Accept": "application/atom+xml, application/xml", "User-Agent": f"Moltskin/{__version__}"},
    )
    with urllib.request.urlopen(req, timeout=6.0) as resp:
        xml_bytes = resp.read()
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", ns):
        link_el = entry.find("a:link", ns)
        href = (link_el.attrib.get("href") or "").strip() if link_el is not None else ""
        tag = href.rsplit("/tag/", 1)[-1].strip() if "/tag/" in href else ""
        if not tag:
            id_text = (entry.findtext("a:id", "", ns) or "").strip()
            tag = id_text.rsplit("/", 1)[-1]
        title = (entry.findtext("a:title", "", ns) or tag).strip()
        updated = (entry.findtext("a:updated", "", ns) or "").strip()
        raw_html = entry.findtext("a:content", "", ns) or ""
        plain = re.sub(r"<[^>]+>", " ", html_unescape(raw_html))
        plain = re.sub(r"[ \t]+", " ", plain)
        out.append(
            {
                "tag_name": tag,
                "name": title,
                "draft": False,
                "html_url": href or f"{_GITHUB_RELEASES_WEB}/tag/{tag}",
                "published_at": updated,
                "body": plain.strip(),
                "assets": [],
            }
        )
    return out


def _fetch_github_releases() -> list[dict[str, Any]]:
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    if token:
        try:
            req = urllib.request.Request(
                _GITHUB_RELEASES_API,
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "User-Agent": f"Moltskin/{__version__}",
                },
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(raw, list):
                return raw
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            pass
    return _fetch_releases_from_atom()


def _pick_asset_url(assets: list[dict[str, Any]], fallback_url: str) -> str:
    fam = (getattr(host_platform, "family", "") or "").lower()
    exts = (".dmg", ".pkg") if fam == "macos" else ((".exe", ".msi", ".zip") if fam == "windows" else (".AppImage", ".deb", ".tar.gz"))
    for ext in exts:
        for a in assets:
            name = str(a.get("name") or "")
            url = str(a.get("browser_download_url") or "")
            if url and name.lower().endswith(ext.lower()) and "kernel" not in name.lower():
                return url
    return fallback_url


@router.get("/api/v1/system/update-check")
def check_system_update(force: bool = False):
    """Check GitHub Releases for a newer Moltskin application version."""
    from ..core import updater as _updater

    cur_ver = str(__version__).strip()
    ch = _updater.get_update_channel_info()
    if ch["channel_isolated"] or ch["custom_api_url"]:
        # Custom/Pro editions never poll the public open-source Atom feed passively.
        return {
            "data": {
                "current_version": cur_ver,
                "latest_version": cur_ver,
                "has_update": False,
                "release_url": "",
                "download_url": "",
                "release_name": "",
                "published_at": "",
                "notes": "",
                "update_channel": ch["update_channel"],
                "channel_isolated": ch["channel_isolated"],
                "message": ch["message"],
            }
        }

    now_ts = time.time()
    if not force and _UPDATE_CACHE["data"] is not None and (now_ts - float(_UPDATE_CACHE["ts"])) < _UPDATE_CACHE_TTL:
        return {"data": _UPDATE_CACHE["data"]}

    cur_tuple = _parse_semver(cur_ver)
    try:
        releases = _fetch_github_releases()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {
            "data": {
                "current_version": cur_ver,
                "latest_version": cur_ver,
                "has_update": False,
                "release_url": _GITHUB_RELEASES_WEB,
                "download_url": _GITHUB_RELEASES_WEB,
                "release_name": "",
                "published_at": "",
                "notes": "",
                "error": f"无法连接 GitHub 检查更新：{exc}",
            }
        }

    app_releases = [
        r
        for r in releases
        if isinstance(r, dict)
        and not r.get("draft")
        and re.match(r"^v?\d+\.\d+", str(r.get("tag_name") or "").strip())
    ]
    if not app_releases:
        result = {
            "current_version": cur_ver,
            "latest_version": cur_ver,
            "has_update": False,
            "release_url": _GITHUB_RELEASES_WEB,
            "download_url": _GITHUB_RELEASES_WEB,
            "release_name": "",
            "published_at": "",
            "notes": "",
        }
    else:
        latest = max(app_releases, key=lambda r: _parse_semver(str(r.get("tag_name") or "")))
        latest_tag = str(latest.get("tag_name") or "").strip()
        latest_ver = latest_tag.lstrip("vV")
        rel_url = str(latest.get("html_url") or _GITHUB_RELEASES_WEB)
        assets = latest.get("assets") if isinstance(latest.get("assets"), list) else []
        body_lines = [ln.strip() for ln in str(latest.get("body") or "").splitlines() if ln.strip()][:8]
        result = {
            "current_version": cur_ver,
            "latest_version": latest_ver,
            "has_update": _parse_semver(latest_ver) > cur_tuple,
            "release_name": str(latest.get("name") or latest_tag),
            "release_url": rel_url,
            "download_url": _pick_asset_url(assets, rel_url),
            "published_at": str(latest.get("published_at") or ""),
            "notes": "\n".join(body_lines)[:480],
        }
    _UPDATE_CACHE["ts"] = now_ts
    _UPDATE_CACHE["data"] = result
    return {"data": result}


class ScopedTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1)
    profile_ids: list[str] = Field(default_factory=list)
    expires_in_seconds: int | None = Field(default=None, gt=0, le=31536000)


@router.get("/api/v1/auth/tokens")
def list_api_tokens():
    """List issued scoped API tokens (admin-only; never exposes raw tokens)."""
    return {
        "data": {
            "valid_scopes": sorted(VALID_SCOPES),
            "tokens": list_scoped_tokens(),
        }
    }


@router.post("/api/v1/auth/tokens", status_code=201)
def create_api_token(payload: ScopedTokenCreate):
    """Mint a short-lived / revocable scoped token with optional per-profile ACL."""
    try:
        item = create_scoped_token(
            payload.name,
            payload.scopes,
            profile_ids=payload.profile_ids,
            expires_in_seconds=payload.expires_in_seconds,
        )
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_TOKEN_REQUEST", "message": str(exc)}) from exc
    return {"data": item}


@router.delete("/api/v1/auth/tokens/{token_id}")
def delete_api_token(token_id: str):
    """Revoke an issued scoped API token immediately."""
    if not revoke_scoped_token(token_id):
        raise HTTPException(404, detail={"code": "TOKEN_NOT_FOUND", "message": "未找到对应 token"})
    return {"data": {"id": token_id, "revoked": True}}


@router.get("/api/v1/security/key-status")
def get_master_key_status():
    """Return non-destructive master key health status (admin-only)."""
    from ..core import secret_store

    return {"data": secret_store.master_key_health()}


@router.get("/api/v1/security/db-status")
def get_database_health_status():
    """Return non-destructive SQLite integrity status and available healthy pre-migrate backups (admin-only)."""
    return {"data": db.db_health_status()}


@router.post("/api/v1/security/rotate-key")
def rotate_master_encryption_key():
    """Rotate the Fernet master key and re-encrypt all stored database secrets (admin-only)."""
    from ..core import secret_store

    try:
        result = secret_store.rotate_master_key()
    except ValueError as exc:
        raise HTTPException(409, detail={"code": "KEY_ROTATION_FAILED", "message": str(exc)}) from exc
    return {"data": result}


class SshHostKeyTrustRequest(BaseModel):
    model_config = {"extra": "forbid"}
    endpoint: str = Field(min_length=1, max_length=600)
    fingerprint: str = Field(min_length=1, max_length=80)


@router.post("/api/v1/security/ssh-host-keys/trust")
def trust_ssh_host_key(payload: SshHostKeyTrustRequest):
    """Accept the changed host key of an SSH server after the user compared its fingerprint (admin-only)."""
    from ..core import ssh_known_hosts

    if not ssh_known_hosts.trust(payload.endpoint, payload.fingerprint):
        raise HTTPException(
            409, detail={"code": "SSH_HOST_KEY_STALE", "message": "主机密钥已再次变化或已处理，请重新检测代理"}
        )
    return {"data": payload.model_dump()}


@router.post("/api/v1/security/reset-key")
def reset_master_encryption_key(payload: dict[str, Any]):
    """Explicitly reset an unrecoverable master key after user confirmation of ciphertext loss (admin-only)."""
    from ..core import secret_store

    confirm = bool(payload.get("confirm_data_loss")) if isinstance(payload, dict) else False
    try:
        result = secret_store.reset_master_key(confirm_data_loss=confirm)
    except ValueError as exc:
        raise HTTPException(400, detail={"code": "CONFIRMATION_REQUIRED", "message": str(exc)}) from exc
    return {"data": result}
