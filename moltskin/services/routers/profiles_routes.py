"""Browser profile CRUD, fingerprint presets, trash/recycle, reorder & batch action routes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
import re
import sqlite3
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException, Request

from moltskin._chromium import native as chromium_native

from ..core import (
    chromium_presets,
    config,
    db,
    launcher,
    memory_governor,
    profile_defaults,
    recycle,
    security,
    social_accounts,
    vault as secret_vault,
)
from ..core.profile_helpers import (
    _check_chromium_proxy,
    _check_engine_options,
    _normalize_modules,
    _preview_from_fields,
    _set_profile_module,
    _validate_badge_color,
    _validate_bound_email_profile,
    _validate_bound_sms_phone,
    get_profile_row,
    new_id,
    profile_query,
    serialize_profile,
)
from ..core.schemas import (
    BatchRequest,
    ChromiumPresetRequest,
    ChromiumWindowSettings,
    NewProfile,
    PresetPreviewRequest,
    ProfileReorderRequest,
    ProfileUpdate,
    TrashBatchRequest,
)
from ..core.secret_store import encrypt

router = APIRouter(tags=["profiles"])
MAX_PROFILE_PAGE_SIZE = 500

# ---------------------------------------------------------------------------
# 环境
# ---------------------------------------------------------------------------


@router.get("/api/v1/profiles")
def list_profiles(request: Request, q: str = "", status: str = "", group_id: str = "",
                  tag: str = "", opened: str = "", field: str = "all",
                  op: str = "contains", sort: str = "last_opened", order: str = "desc",
                  page: int = 1, page_size: int = 50, identity_only: bool = False, status_only: bool = False):
    """环境列表：支持关键词 + 字段/运算符、分组、标签、打开状态、排序与分页。"""
    # A single oversized page forces a full-table serialization over a 4-table
    # join. Clamp to the largest size used by our own SDK instead of trusting
    # the query parameter (keep negative values tolerated for compatibility).
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PROFILE_PAGE_SIZE)
    # Agent identity lookups only return id/name. Validate the selected process
    # at /status and each page action instead of polling every running window.
    if not status_only and (not identity_only or status or sort == "status"):
        launcher.reap_stale()
    where, params = [], []

    auth_ctx = getattr(request.state, "auth", None)
    if auth_ctx is not None and not auth_ctx.is_master and "admin" not in auth_ctx.scopes and auth_ctx.profile_ids:
        where.append("p.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(sorted(auth_ctx.profile_ids)))

    if q:
        like = f"%{q}%"
        if op == "equals":
            expr = "= ?"
            operand = q
        elif op == "not_contains":
            expr = "NOT LIKE ?"
            operand = like
        else:
            expr = "LIKE ?"
            operand = like
        if field == "name":
            where.append(f"p.name {expr}")
            params.append(operand)
        elif field == "remark":
            where.append(f"p.remark {expr}")
            params.append(operand)
        elif field == "proxy":
            where.append(f"COALESCE(px.exit_ip,'') {expr}")
            params.append(operand)
        elif field == "group":
            where.append(f"COALESCE(g.name,'') {expr}")
            params.append(operand)
        else:
            where.append(
                f"(p.name {expr} OR p.remark {expr} OR COALESCE(px.exit_ip,'') {expr} "
                f"OR COALESCE(g.name,'') {expr})"
            )
            params += [operand] * 4

    if status == "opened":
        where.append("p.last_opened_at IS NOT NULL")
    elif status == "unopened":
        where.append("p.last_opened_at IS NULL")
    elif status == "stopped":
        where.append("p.status <> 'running'")
    elif status:
        where.append("p.status = ?")
        params.append(status)

    if group_id == "__none__":
        where.append("p.group_id IS NULL")
    elif group_id:
        where.append("p.group_id = ?")
        params.append(group_id)

    if tag:
        where.append("EXISTS (SELECT 1 FROM json_each(p.tags) WHERE value = ?)")
        params.append(tag)

    clause = (" WHERE " + " AND ".join(where)) if where else ""
    offset = max(page - 1, 0) * page_size

    sort_map = {
        "seq": "p.created_at",
        "name": "p.name",
        "group": "COALESCE(g.name,'')",
        "proxy": "COALESCE(px.exit_ip,'')",
        "status": "p.status",
        "created_at": "p.created_at",
        "last_opened": "COALESCE(p.last_opened_at, p.created_at)",
        "open_count": "COALESCE(p.open_count, 0)",
    }
    order_sql = "DESC" if str(order).lower() != "asc" else "ASC"
    sort_sql = sort_map.get(sort, sort_map["last_opened"])
    if sort == "status":
        sort_sql = "(p.status = 'running')"

    filtered_profiles = (
        " FROM profiles p "
        "LEFT JOIN groups g ON g.id = p.group_id "
        "LEFT JOIN profile_modules pm ON pm.profile_id = p.id "
        "LEFT JOIN proxies px ON px.id = p.proxy_id" + clause
    )
    if status_only:
        listing = "SELECT p.id, p.status, p.updated_at" + filtered_profiles
    else:
        listing = "SELECT p.id, p.name" + filtered_profiles if identity_only else profile_query() + clause
    with db.session() as conn:
        total = conn.execute("SELECT COUNT(*) AS n" + filtered_profiles, params).fetchone()["n"]
        rows = conn.execute(
            listing + f" ORDER BY {sort_sql} {order_sql}, p.name ASC, p.id ASC LIMIT ? OFFSET ?",
            (*params, page_size, offset),
        ).fetchall()
        if not (identity_only or status_only):
            accounts = secret_vault.profile_platform_accounts_summaries(conn, rows)

    if identity_only or status_only:
        items = [dict(row) for row in rows]
    else:
        items = [serialize_profile(row, plat_accounts=accounts[row["id"]]) for row in rows]
    data: dict[str, Any] = {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
    }
    if status_only:
        running_ids = {row["id"] for row in rows if row["status"] == "running"}
        data["automation_active_ids"] = sorted(
            pid for pid in memory_governor.active_automation_profile_ids() if pid in running_ids
        )
    return {"data": data}


def _draft_cutoff() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()


@router.post("/api/v1/profile-preset-preview")
def preview_profile_preset(payload: PresetPreviewRequest):
    resolved_os = chromium_presets.resolve_os_family(payload.os)
    key = (str(payload.draft_id), resolved_os)
    with db.session() as conn:
        conn.execute("DELETE FROM profile_preset_drafts WHERE created_at < ?", (_draft_cutoff(),))
        row = conn.execute("SELECT * FROM profile_preset_drafts WHERE id=? AND os=?", key).fetchone()
        preset = json.loads(row["preset"]) if row else {}
        # The requested build is part of the snapshot. Old drafts without a
        # recorded version are regenerated when the user explicitly previews.
        if preset.get("chromium_version") != payload.chromium_version:
            existing_hw = chromium_presets.load_existing_hardware_signatures(conn)
            preset = chromium_presets.generate_chromium_preset(
                resolved_os,
                chromium_version=payload.chromium_version,
                exclude_signatures=existing_hw or None,
            )
            preset["chromium_version"] = payload.chromium_version
            conn.execute(
                "INSERT INTO profile_preset_drafts(id, os, preset, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id, os) DO UPDATE SET preset=excluded.preset, created_at=excluded.created_at",
                (*key, json.dumps(preset, ensure_ascii=False), db.now()),
            )
            row = None
        # Selecting a cached platform must also make it current. Keep the
        # original expiry time and let clients guard against a stale tab.
        selection_id = (row and row["selection_id"]) or str(uuid4())
        conn.execute(
            "UPDATE profile_preset_drafts SET selection_id=CASE WHEN os=? THEN ? END WHERE id=?",
            (resolved_os, selection_id, key[0]),
        )
    return {
        "data": {
            "draft_id": key[0],
            "preset": {**preset, "preset_selection_id": selection_id},
            "preview": _preview_from_fields(preset),
        }
    }


@router.post("/api/v1/chromium/fingerprint-preset")
def create_chromium_fingerprint_preset(payload: ChromiumPresetRequest = Body(default_factory=ChromiumPresetRequest)):
    px_country = ""
    px_timezone = ""
    px_exit_ip = ""
    exclude_counts: dict[str, int] = {}
    with db.session() as conn:
        if payload.proxy_id:
            p_geo = conn.execute("SELECT country, timezone, exit_ip FROM proxies WHERE id=?", (payload.proxy_id,)).fetchone()
            if p_geo is not None:
                px_country = p_geo["country"] or ""
                px_timezone = p_geo["timezone"] or ""
                px_exit_ip = p_geo["exit_ip"] or ""
        if payload.avoid_existing:
            exclude_counts = chromium_presets.load_existing_hardware_signatures(conn)
    for sig in payload.exclude_signatures:
        if sig:
            exclude_counts[sig] = exclude_counts.get(sig, 0) + 1
    try:
        preset = chromium_presets.generate_chromium_preset(
            payload.os_family,
            chromium_version=payload.chromium_version,
            seed=payload.seed,
            proxy_country=px_country,
            proxy_timezone=px_timezone,
            proxy_exit_ip=px_exit_ip,
            exclude_signatures=exclude_counts or None,
        )
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PRESET_REQUEST", "message": str(exc)}) from exc
    return {"data": preset}


def _clean_external_id(value: str | None) -> str:
    return re.sub(r"[\r\n\t\x00]+", " ", str(value or "")).strip()[:128]


def _profile_integrity_error(exc: sqlite3.IntegrityError) -> HTTPException:
    if "external_id" in str(exc).lower():
        return HTTPException(
            409,
            detail={"code": "EXTERNAL_ID_CONFLICT", "message": "外部编号已被其他窗口占用，请换一个或先清空原窗口"},
        )
    return HTTPException(409, detail={"code": "PROFILE_NAME_EXISTS", "message": "环境名称已存在"})


@router.post("/api/v1/profiles", status_code=201)
def create_profile(payload: NewProfile):
    if payload.preset_selection_id and not payload.preset_draft_id:
        raise HTTPException(422, detail={"code": "ENGINE_OPTIONS", "message": "预览选择必须提供对应的草稿编号"})
    if "os" in payload.model_fields_set and payload.os != "native":
        raise HTTPException(422, detail={"code": "ENGINE_OPTIONS", "message": "Chromium 使用本机操作系统"})
    if payload.preset_draft_id and payload.fingerprint:
        raise HTTPException(422, detail={
            "code": "ENGINE_OPTIONS", "message": "预览配置不能与旧版 fingerprint 对象同时传入",
        })

    effective = payload
    limit = int(db.get_setting("profile_limit", 200) or 0)
    profile_id = new_id("pf")
    user_data_dir = config.PROFILES_DIR / profile_id
    ts = db.now()
    with ExitStack() as cleanup:
        with db.session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if payload.preset_draft_id:
                draft_id = str(payload.preset_draft_id)
                drafts = conn.execute(
                    "SELECT preset, selection_id FROM profile_preset_drafts WHERE id=? AND created_at>=?",
                    (draft_id, _draft_cutoff()),
                ).fetchall()
                if not drafts:
                    raise HTTPException(409, detail={
                        "code": "PRESET_DRAFT_EXPIRED", "message": "这份预览已失效，请重新生成配置。",
                    })
                selected = [draft for draft in drafts if draft["selection_id"]]
                if len(selected) != 1 or (
                    payload.preset_selection_id and str(payload.preset_selection_id) != selected[0]["selection_id"]
                ):
                    raise HTTPException(409, detail={
                        "code": "PRESET_DRAFT_CHANGED", "message": "已选预览发生变化，请重新预览后再保存。",
                    })
                draft_row = selected[0]
                draft_bundle = json.loads(draft_row["preset"])
                if "chromium_version" in payload.model_fields_set and payload.chromium_version != draft_bundle["chromium_version"]:
                    raise HTTPException(409, detail={
                        "code": "PRESET_DRAFT_CHANGED", "message": "内核版本与预览不一致，请重新预览。",
                    })
                preset_updates = {
                    k: draft_bundle[k]
                    for k in (*chromium_presets.PRESET_FIELDS, "chromium_version")
                    if k in draft_bundle and k not in payload.model_fields_set
                }
                effective = payload.model_copy(update=preset_updates)
                conn.execute("DELETE FROM profile_preset_drafts WHERE id=?", (draft_id,))

            global_defs = profile_defaults.get_profile_defaults()
            existing_hw_sigs = (
                chromium_presets.load_existing_hardware_signatures(conn)
                if profile_defaults.hardware_random_os_family(global_defs)
                else None
            )
            effective, global_defs = profile_defaults.apply_defaults_to_new_profile(
                effective,
                global_defs,
                exclude_signatures=existing_hw_sigs or None,
            )

            if effective.startup_page == "custom" and not effective.startup_urls:
                raise HTTPException(422, detail={"code": "INVALID_STARTUP_URLS", "message": "自定义启动页模式请至少填写一个网址"})
            _check_engine_options(effective.engine, effective.local_fonts, effective.fingerprint, effective)
            if effective.proxy_id:
                _check_chromium_proxy(conn, effective.proxy_id)
            bound_email_id = _validate_bound_email_profile(conn, effective.email_profile_id, self_id=profile_id)
            bound_sms_phone = _validate_bound_sms_phone(effective.sms_phone)
            clean_badge_text = re.sub(r"[\r\n\t\x00]+", " ", str(effective.badge_text or "")).strip()[:24]
            clean_badge_color = _validate_badge_color(effective.badge_color)
            clean_external_id = _clean_external_id(effective.external_id)
            if limit > 0 and conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] >= limit:
                raise HTTPException(409, detail={
                    "code": "PROFILE_LIMIT", "message": f"环境数量已达上限（{limit}），可在设置中调整",
                })
            try:
                raw_sp = effective.social_platforms if effective.social_platforms is not None else effective.social_platform
                norm_plat = social_accounts.normalize_platform(raw_sp)
                clean_totp = ""
                if effective.totp_secret and effective.totp_secret.strip():
                    social_accounts.parse_totp_input(effective.totp_secret)
                    clean_totp = encrypt(effective.totp_secret.strip()) or ""
            except (ValueError, social_accounts.TOTPError) as exc:
                raise HTTPException(422, detail={"code": "INVALID_SOCIAL_ACCOUNT", "message": str(exc)}) from exc
            enc_acc_pwd = encrypt(effective.account_password) or "" if effective.account_password else ""
            can_auto_webrtc_ip = True
            try:
                cat_builds, cat_def, _ = chromium_native.build_catalog()
                sel_build = cat_builds.get(effective.chromium_version or cat_def or "")
                if sel_build is not None and chromium_native.WEBRTC_IP_CAPABILITY not in sel_build.capabilities:
                    can_auto_webrtc_ip = False
            except Exception:  # noqa: BLE001
                pass
            effective_webrtc = (
                "proxy"
                if (effective.proxy_id and effective.webrtc_policy == "standard" and can_auto_webrtc_ip)
                else effective.webrtc_policy
            )
            has_manual_locale = bool((effective.browser_timezone or "").strip() or (effective.browser_language or "").strip())
            locale_auto_val = 0 if (has_manual_locale or global_defs.get("language_mode") == "system") else 1
            eff_lang = effective.browser_language
            eff_tz = effective.browser_timezone
            if effective.proxy_id:
                p_geo = conn.execute("SELECT timezone, country, exit_ip FROM proxies WHERE id=?", (effective.proxy_id,)).fetchone()
                if p_geo is not None:
                    px_lang, px_tz = profile_defaults.resolve_ip_locale(
                        proxy_country=p_geo["country"] or "",
                        proxy_timezone=p_geo["timezone"] or "",
                        proxy_exit_ip=p_geo["exit_ip"] or "",
                        allow_cached_direct_ip=False,
                    )
                    if locale_auto_val == 1:
                        eff_tz = eff_tz or px_tz
                        eff_lang = eff_lang or px_lang
                    elif (not eff_tz or eff_tz == px_tz) and (not eff_lang or eff_lang == px_lang):
                        locale_auto_val = 1
            elif locale_auto_val == 1 and global_defs.get("language_mode", "auto_ip") == "auto_ip":
                ip_lang, ip_tz = profile_defaults.resolve_ip_locale(allow_cached_direct_ip=True)
                eff_lang = eff_lang or ip_lang
                eff_tz = eff_tz or ip_tz
            try:
                conn.execute(
                    "INSERT INTO profiles(id, name, group_id, proxy_id, tags, remark, os, "
                    "fingerprint, user_data_dir, headless, status, created_at, updated_at, "
                    "engine, chromium_version, local_fonts, media_capture, geolocation, "
                    "geolocation_latitude, geolocation_longitude, geolocation_accuracy, webrtc_policy, "
                    "startup_page, startup_urls, block_images, "
                    "social_platform, account_username, account_password, totp_secret, email_profile_id, sms_phone, badge_text, badge_color, "
                    "chromium_js_heap_mb, chromium_mute_audio, chromium_renderer_limit, "
                    "chromium_hardware_concurrency, chromium_device_memory, "
                    "browser_language, browser_timezone, locale_auto, browser_window_size, chromium_screen, chromium_platform, chromium_webgl, chromium_canvas_noise, chromium_audio_noise, chromium_user_agent, "
                    "preview_platform, preview_platform_version, preview_architecture, canvas_readback, webgl_debug_info, hardware_reporting, external_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (profile_id, effective.name.strip(), effective.group_id or None, effective.proxy_id or None,
                     json.dumps(effective.tags, ensure_ascii=False), effective.remark,
                     "native",
                     "{}", str(user_data_dir), int(effective.headless),
                     ts, ts, "chromium", effective.chromium_version, effective.local_fonts, effective.media_capture, effective.geolocation,
                     effective.geolocation_latitude, effective.geolocation_longitude, float(effective.geolocation_accuracy or 0), effective_webrtc,
                     effective.startup_page, json.dumps(effective.startup_urls, ensure_ascii=False), int(effective.block_images),
                     norm_plat, (effective.account_username or "").strip(), enc_acc_pwd, clean_totp, bound_email_id, bound_sms_phone, clean_badge_text, clean_badge_color,
                     effective.chromium_js_heap_mb,
                     int(effective.chromium_mute_audio), effective.chromium_renderer_limit,
                     effective.chromium_hardware_concurrency, effective.chromium_device_memory,
                     eff_lang,
                     eff_tz, locale_auto_val, effective.browser_window_size, effective.chromium_screen, effective.chromium_platform, effective.chromium_webgl, int(effective.chromium_canvas_noise), int(effective.chromium_audio_noise), effective.chromium_user_agent,
                     effective.preview_platform, effective.preview_platform_version, effective.preview_architecture,
                     effective.canvas_readback, effective.webgl_debug_info, effective.hardware_reporting, clean_external_id),
                )
            except sqlite3.IntegrityError as exc:
                raise _profile_integrity_error(exc) from exc
            user_data_dir.mkdir(mode=0o700)
            cleanup.callback(user_data_dir.rmdir)
        cleanup.pop_all()
    if effective.platform_credentials:
        try:
            secret_vault.sync_profile_platform_credentials(
                profile_id, effective.name.strip(), effective.platform_credentials
            )
        except (ValueError, social_accounts.TOTPError) as exc:
            raise HTTPException(422, detail={"code": "INVALID_SOCIAL_ACCOUNT", "message": str(exc)}) from exc
    with db.session() as conn:  # always write a row so the one-time inference never overrides this choice
        _set_profile_module(conn, profile_id, _normalize_modules(effective.modules, effective.module))
        next_ord = int(conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM profiles").fetchone()[0])
        conn.execute("UPDATE profiles SET sort_order=? WHERE id=?", (next_ord, profile_id))
    db.log("profile.create", profile_id, {"name": effective.name})
    return {"data": serialize_profile(get_profile_row(profile_id))}


@router.get("/api/v1/profiles/{profile_id}")
def get_profile(profile_id: str):
    return {"data": serialize_profile(get_profile_row(profile_id))}


_RUNTIME_FIELDS = (*ChromiumWindowSettings.model_fields, "local_fonts")


def _check_merged_window(row: sqlite3.Row, changes: dict[str, Any], fingerprint: Any = None) -> None:
    # PATCH inputs have already passed Pydantic validation. SQLite stores
    # boolean fields as integers, so keep the existing values as read.
    window = ChromiumWindowSettings.model_construct(**{
        key: changes.get(key, row[key]) for key in ChromiumWindowSettings.model_fields
    })
    _check_engine_options(
        row["engine"], changes.get("local_fonts", row["local_fonts"]), fingerprint, window, previous=row,
    )


@router.patch("/api/v1/profiles/{profile_id}")
def update_profile(profile_id: str, payload: ProfileUpdate):
    row = get_profile_row(profile_id)
    provided = payload.model_dump(exclude_unset=True)
    if "engine" in provided and provided["engine"] != row["engine"]:
        raise HTTPException(409, detail={"code": "ENGINE_IMMUTABLE", "message": "环境创建后不能更换内核"})
    effective_startup_page = provided.get("startup_page", row["startup_page"])
    effective_startup_urls = (
        provided["startup_urls"]
        if "startup_urls" in provided and provided["startup_urls"] is not None
        else json.loads(row["startup_urls"] or "[]")
    )
    if effective_startup_page == "custom" and not effective_startup_urls:
        raise HTTPException(422, detail={"code": "INVALID_STARTUP_URLS", "message": "自定义启动页模式请至少填写一个网址"})
    if "os" in provided and provided["os"] != "native":
        raise HTTPException(422, detail={"code": "ENGINE_OPTIONS", "message": "Chromium 使用本机操作系统"})
    fields: dict[str, Any] = {}
    for key in _RUNTIME_FIELDS:
        if key in provided and provided[key] != row[key]:
            fields[key] = provided[key]
    for key in ("name", "group_id", "proxy_id", "remark", "os", "headless", "startup_page", "block_images"):
        if key in provided:
            value = provided[key]
            if key in ("group_id", "proxy_id") and value == "":
                value = None
            fields[key] = value
    if fields.get("proxy_id") and "webrtc_policy" not in provided and row["webrtc_policy"] == "standard":
        fields["webrtc_policy"] = "proxy"
    row_locale_auto = int(row["locale_auto"]) if "locale_auto" in row.keys() and row["locale_auto"] is not None else 1
    if "browser_timezone" in fields or "browser_language" in fields:
        next_tz = fields.get("browser_timezone", row["browser_timezone"]) or ""
        next_lang = fields.get("browser_language", row["browser_language"]) or ""
        fields["locale_auto"] = 1 if (not next_tz and not next_lang) else 0
    elif "proxy_id" in fields and fields["proxy_id"] != row["proxy_id"] and row_locale_auto == 1:
        if fields["proxy_id"]:
            with db.session() as conn:
                p_geo = conn.execute("SELECT timezone, country, exit_ip FROM proxies WHERE id=?", (fields["proxy_id"],)).fetchone()
            if p_geo is not None:
                px_lang, px_tz = profile_defaults.resolve_ip_locale(
                    proxy_country=p_geo["country"] or "",
                    proxy_timezone=p_geo["timezone"] or "",
                    proxy_exit_ip=p_geo["exit_ip"] or "",
                    allow_cached_direct_ip=False,
                )
                fields["browser_timezone"] = px_tz
                fields["browser_language"] = px_lang
        else:
            fields["browser_timezone"] = ""
            fields["browser_language"] = ""
    runtime_changed = bool(fields.keys() & _RUNTIME_FIELDS)
    if runtime_changed or payload.fingerprint:
        _check_merged_window(row, fields, payload.fingerprint)
    if ("social_platforms" in provided and provided["social_platforms"] is not None) or (
        "social_platform" in provided and provided["social_platform"] is not None
    ):
        try:
            raw_sp = provided["social_platforms"] if provided.get("social_platforms") is not None else provided["social_platform"]
            fields["social_platform"] = social_accounts.normalize_platform(raw_sp)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "INVALID_SOCIAL_ACCOUNT", "message": str(exc)}) from exc
    if "account_username" in provided and provided["account_username"] is not None:
        fields["account_username"] = provided["account_username"].strip()
    if "account_password" in provided and provided["account_password"] is not None:
        raw_pwd = provided["account_password"]
        fields["account_password"] = (encrypt(raw_pwd) or "") if raw_pwd else ""
    if "totp_secret" in provided and provided["totp_secret"] is not None:
        raw_totp = provided["totp_secret"].strip()
        if raw_totp:
            try:
                social_accounts.parse_totp_input(raw_totp)
            except social_accounts.TOTPError as exc:
                raise HTTPException(422, detail={"code": "INVALID_TOTP_SECRET", "message": str(exc)}) from exc
            fields["totp_secret"] = encrypt(raw_totp) or ""
        else:
            fields["totp_secret"] = ""
    if "email_profile_id" in provided:
        with db.session() as conn:
            fields["email_profile_id"] = _validate_bound_email_profile(
                conn, provided["email_profile_id"], self_id=profile_id
            )
    if "sms_phone" in provided:
        fields["sms_phone"] = _validate_bound_sms_phone(provided["sms_phone"])
    if "badge_text" in provided:
        fields["badge_text"] = re.sub(r"[\r\n\t\x00]+", " ", str(provided["badge_text"] or "")).strip()[:24]
    if "badge_color" in provided:
        fields["badge_color"] = _validate_badge_color(provided["badge_color"])
    if "external_id" in provided:
        fields["external_id"] = _clean_external_id(provided["external_id"])
    if "startup_urls" in provided and payload.startup_urls is not None:
        fields["startup_urls"] = json.dumps(payload.startup_urls, ensure_ascii=False)
    if "tags" in provided and payload.tags is not None:
        fields["tags"] = json.dumps(payload.tags, ensure_ascii=False)
    if payload.fingerprint is not None:
        if row["status"] == "running":
            raise HTTPException(
                409, detail={"code": "PROFILE_RUNNING", "message": "运行中的环境不能修改指纹"}
            )
        fields["fingerprint"] = json.dumps(payload.fingerprint, ensure_ascii=False)
    has_plat_creds = "platform_credentials" in provided and payload.platform_credentials is not None
    if has_plat_creds:
        try:
            for item in payload.platform_credentials or []:
                if isinstance(item, dict) and str(item.get("totp_secret") or "").strip():
                    social_accounts.parse_totp_input(str(item["totp_secret"]))
        except (ValueError, social_accounts.TOTPError) as exc:
            raise HTTPException(422, detail={"code": "INVALID_TOTP_SECRET", "message": str(exc)}) from exc

    module_changed = (
        ("modules" in provided and provided["modules"] is not None)
        or ("module" in provided and provided["module"] is not None)
    )
    if not fields and not module_changed and not has_plat_creds:
        return {"data": serialize_profile(get_profile_row(profile_id))}

    if fields or module_changed:
        fields["updated_at"] = db.now()
        assignments = ", ".join(f"{key}=?" for key in fields)
        try:
            with db.session() as conn:
                conn.execute("BEGIN IMMEDIATE")
                needs_stopped_profile = runtime_changed
                if "proxy_id" in fields:
                    if fields["proxy_id"]:
                        _check_chromium_proxy(conn, fields["proxy_id"])
                    current = conn.execute("SELECT proxy_id FROM profiles WHERE id=?", (profile_id,)).fetchone()
                    if current and current["proxy_id"] != fields["proxy_id"]:
                        needs_stopped_profile = True
                if needs_stopped_profile and launcher._active_session(conn, profile_id):
                    raise HTTPException(409, detail={"code": "PROFILE_RUNNING", "message": "请先关闭环境再修改内核设置"})
                where = "id=?"
                expected = [profile_id]
                if runtime_changed or "proxy_id" in fields:
                    # A second PATCH must not invalidate the combination just
                    # checked. IS handles nullable coordinates as well.
                    for key in (*_RUNTIME_FIELDS, "proxy_id", "locale_auto"):
                        where += f" AND {key} IS ?"
                        expected.append(row[key])
                if "startup_page" in fields or "startup_urls" in fields:
                    where += " AND startup_page IS ? AND startup_urls IS ?"
                    expected.extend((row["startup_page"], row["startup_urls"]))
                if conn.execute(f"UPDATE profiles SET {assignments} WHERE {where}",
                                (*fields.values(), *expected)).rowcount == 0:
                    raise HTTPException(409, detail={"code": "PROFILE_CHANGED", "message": "环境设置已变更，请刷新后重试。"})
                if module_changed:
                    _set_profile_module(conn, profile_id, _normalize_modules(provided.get("modules"), provided.get("module")))
        except sqlite3.IntegrityError as exc:
            raise _profile_integrity_error(exc) from exc

    if has_plat_creds:
        eff_name = str(fields.get("name") or row["name"]).strip()
        secret_vault.sync_profile_platform_credentials(
            profile_id, eff_name, payload.platform_credentials or []
        )
    db.log("profile.update", profile_id, {"fields": list(fields) + (["platform_credentials"] if has_plat_creds else []) + (["module"] if module_changed else [])})
    return {"data": serialize_profile(get_profile_row(profile_id))}


@router.post("/api/v1/profiles/{profile_id}/randomize-chromium")
def randomize_chromium_profile(
    profile_id: str,
    payload: ChromiumPresetRequest = Body(default_factory=ChromiumPresetRequest),
):
    row = get_profile_row(profile_id)
    px_country = ""
    px_timezone = ""
    px_exit_ip = ""
    bound_proxy_id = payload.proxy_id or row["proxy_id"]
    if bound_proxy_id:
        with db.session() as conn:
            p_geo = conn.execute("SELECT country, timezone, exit_ip FROM proxies WHERE id=?", (bound_proxy_id,)).fetchone()
        if p_geo is not None:
            px_country = p_geo["country"] or ""
            px_timezone = p_geo["timezone"] or ""
            px_exit_ip = p_geo["exit_ip"] or ""
    try:
        preset = chromium_presets.generate_chromium_preset(
            payload.os_family,
            chromium_version=row["chromium_version"],
            seed=payload.seed,
            proxy_country=px_country,
            proxy_timezone=px_timezone,
            proxy_exit_ip=px_exit_ip,
        )
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "INVALID_PRESET_REQUEST", "message": str(exc)}) from exc
    changes = {k: preset[k] for k in chromium_presets.PRESET_FIELDS}
    _check_merged_window(row, changes)
    with db.session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if row["status"] == "running" or launcher._active_session(conn, profile_id):
            raise HTTPException(409, detail={"code": "PROFILE_RUNNING", "message": "请先关闭环境再重新生成画像"})
        changes.update(locale_auto=1, updated_at=db.now())
        assignments = ", ".join(f"{key}=?" for key in changes)
        if conn.execute(
            f"UPDATE profiles SET {assignments} WHERE id=? AND updated_at=?",
            (*changes.values(), profile_id, row["updated_at"]),
        ).rowcount == 0:
            raise HTTPException(409, detail={"code": "PROFILE_CHANGED", "message": "环境设置已变更，请刷新后重试。"})
    db.log("profile.randomize_chromium", profile_id, {"template": preset["template_label"]})
    return {"data": serialize_profile(get_profile_row(profile_id))}


@router.post("/api/v1/profiles/{profile_id}/reset-fingerprint")
def reset_fingerprint(
    profile_id: str,
    payload: ChromiumPresetRequest = Body(default_factory=ChromiumPresetRequest),
):
    """重新生成 Moltskin Chromium 自洽指纹画像（Cookie 与登录态保留）。"""
    return randomize_chromium_profile(profile_id, payload)


@router.get("/api/v1/trash/profiles")
def list_trashed_profiles(request: Request):
    items = recycle.list_profiles()
    allowed = security.allowed_profile_ids_for_auth(getattr(request.state, "auth", None))
    if allowed is not None:
        items = [item for item in items if str(item.get("id") or "") in allowed]
    return {"data": items}


@router.delete("/api/v1/trash/profiles")
def empty_trashed_profiles():
    """一键清空回收站全部已删除环境及其本地数据目录。"""
    return {"data": recycle.purge_many(None)}


@router.post("/api/v1/trash/profiles/purge")
def purge_trashed_profiles_batch(payload: TrashBatchRequest = Body(default_factory=TrashBatchRequest)):
    """批量永久删除指定回收站环境（ids 为空时清空全部）。"""
    return {"data": recycle.purge_many(payload.ids)}


@router.post("/api/v1/trash/profiles/restore")
def restore_trashed_profiles_batch(payload: TrashBatchRequest):
    """批量恢复回收站中的指定环境。"""
    if not payload.ids:
        raise HTTPException(422, detail={"code": "EMPTY_IDS", "message": "请至少选择 1 个回收站环境"})
    return {"data": recycle.restore_many(payload.ids)}


@router.post("/api/v1/profiles/{profile_id}/trash")
def trash_profile(profile_id: str):
    return {"data": recycle.archive(profile_id)}


@router.post("/api/v1/trash/profiles/{profile_id}/restore")
def restore_trashed_profile(profile_id: str):
    recycle.restore(profile_id)
    return {"data": serialize_profile(get_profile_row(profile_id))}


@router.delete("/api/v1/trash/profiles/{profile_id}")
def purge_trashed_profile(profile_id: str):
    recycle.purge(profile_id)
    return {"data": {"id": profile_id, "deleted": True}}


@router.get("/api/v1/trash/profile-cleanups")
def list_profile_cleanups(request: Request):
    allowed = security.allowed_profile_ids_for_auth(getattr(request.state, "auth", None))
    return {"data": recycle.list_cleanups(allowed)}


@router.post("/api/v1/profiles/{profile_id}/cleanup/{cleanup_id}")
def retry_profile_cleanup(profile_id: str, cleanup_id: str):
    recycle.finish_cleanup(profile_id, cleanup_id)
    return {"data": {"id": profile_id, "cleaned": True}}


@router.delete("/api/v1/profiles/{profile_id}")
def delete_profile(profile_id: str, delete_data: bool = False):
    result = recycle.delete_profiles([profile_id], delete_data)[0]
    if not result["ok"]:
        raise HTTPException(result["status_code"], detail=result["error"])
    db.log("profile.delete", profile_id, {"delete_data": delete_data})
    return {"data": {"id": profile_id, "deleted": True}}


@router.post("/api/v1/profiles/{profile_id}/duplicate")
def duplicate_profile(profile_id: str):
    new_profile_id = new_id("pf")
    user_data_dir = config.PROFILES_DIR / new_profile_id
    ts = db.now()
    with ExitStack() as cleanup:
        with db.session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
            if row is None:
                raise HTTPException(404, detail={"code": "PROFILE_NOT_FOUND", "message": "环境不存在"})
            if error := chromium_presets.compatibility_error(
                row["chromium_platform"],
                row["chromium_webgl"],
                hardware_concurrency=int(row["chromium_hardware_concurrency"] or 0),
                user_agent=row["chromium_user_agent"] or "",
            ):
                raise HTTPException(422, detail={"code": "INCOMPATIBLE_PRESET", "message": error})
            name = db.available_profile_name(conn, row["name"], " 副本")
            conn.execute(
                "INSERT INTO profiles(id, name, group_id, proxy_id, tags, remark, os, "
                "fingerprint, user_data_dir, headless, status, created_at, updated_at, engine, chromium_version, local_fonts, media_capture, "
                "geolocation, geolocation_latitude, geolocation_longitude, geolocation_accuracy, webrtc_policy, "
                "startup_page, startup_urls, block_images, chromium_js_heap_mb, chromium_mute_audio, chromium_renderer_limit, "
                "chromium_hardware_concurrency, chromium_device_memory, "
                "browser_language, browser_timezone, browser_window_size, chromium_screen, chromium_platform, chromium_webgl, chromium_canvas_noise, chromium_audio_noise, chromium_user_agent, "
                "preview_platform, preview_platform_version, preview_architecture, canvas_readback, webgl_debug_info, hardware_reporting, badge_text, badge_color) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (new_profile_id, name, row["group_id"], row["proxy_id"], row["tags"], row["remark"], "native",
                 "{}", str(user_data_dir), row["headless"], ts, ts,
                 "chromium", row["chromium_version"], row["local_fonts"], row["media_capture"], row["geolocation"],
                 row["geolocation_latitude"], row["geolocation_longitude"], row["geolocation_accuracy"], row["webrtc_policy"],
                 row["startup_page"], row["startup_urls"], row["block_images"], row["chromium_js_heap_mb"], row["chromium_mute_audio"],
                 row["chromium_renderer_limit"], row["chromium_hardware_concurrency"], row["chromium_device_memory"],
                 row["browser_language"], row["browser_timezone"], row["browser_window_size"],
                 row["chromium_screen"], row["chromium_platform"], row["chromium_webgl"], row["chromium_canvas_noise"], row["chromium_audio_noise"], row["chromium_user_agent"], row["preview_platform"], row["preview_platform_version"], row["preview_architecture"],
                 row["canvas_readback"], row["webgl_debug_info"], row["hardware_reporting"],
                 row["badge_text"] if "badge_text" in row.keys() else "",
                 row["badge_color"] if "badge_color" in row.keys() else ""),
            )
            user_data_dir.mkdir(mode=0o700)
            cleanup.callback(user_data_dir.rmdir)
        cleanup.pop_all()
    with db.session() as conn:
        src = conn.execute("SELECT module FROM profile_modules WHERE profile_id=?", (profile_id,)).fetchone()
        _set_profile_module(conn, new_profile_id, src["module"] if src else "")
        next_ord = int(conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM profiles").fetchone()[0])
        conn.execute("UPDATE profiles SET sort_order=? WHERE id=?", (next_ord, new_profile_id))
    db.log("profile.duplicate", new_profile_id, {"from": profile_id})
    return {"data": serialize_profile(get_profile_row(new_profile_id))}


@router.post("/api/v1/profiles/reorder")
def reorder_profiles(payload: ProfileReorderRequest, request: Request):
    """Persist custom display order (序号) for profiles; supports reordering either all or a visible subset."""
    ok_acl, acl_code, acl_msg = security.check_profile_acl(getattr(request.state, "auth", None), payload.ids)
    if not ok_acl:
        raise HTTPException(403, detail={"code": acl_code, "message": acl_msg, "required_scope": "profile-acl"})
    with db.session() as conn:
        rows = conn.execute(
            "SELECT id FROM profiles "
            "ORDER BY CASE WHEN sort_order > 0 THEN 0 ELSE 1 END, sort_order ASC, created_at ASC, id ASC"
        ).fetchall()
        current_order = [str(r["id"]) for r in rows]
        existing_set = set(current_order)
        requested: list[str] = []
        seen: set[str] = set()
        for pid in payload.ids:
            pid_s = str(pid).strip()
            if pid_s in existing_set and pid_s not in seen:
                seen.add(pid_s)
                requested.append(pid_s)
        if not requested:
            return {"data": {"order": current_order}}
        # Replace only the slots occupied by `requested` so filtered/paginated drags keep other rows in place.
        req_set = set(requested)
        req_iter = iter(requested)
        new_order = [next(req_iter) if pid in req_set else pid for pid in current_order]
        for idx, pid in enumerate(new_order, start=1):
            conn.execute("UPDATE profiles SET sort_order=? WHERE id=?", (idx, pid))
    db.log("profile.reorder", None, {"count": len(requested)})
    return {"data": {"order": new_order}}


@router.post("/api/v1/profiles/batch")
def batch_profiles(payload: BatchRequest, request: Request):
    ok_acl, acl_code, acl_msg = security.check_profile_acl(getattr(request.state, "auth", None), payload.ids)
    if not ok_acl:
        raise HTTPException(403, detail={"code": acl_code, "message": acl_msg, "required_scope": "profile-acl"})
    action = payload.action
    if action not in ("launch", "stop", "delete", "trash", "move", "module", "tag"):
        raise HTTPException(422, detail={"code": "INVALID_ACTION", "message": "不支持的操作"})
    max_batch = 500 if action in ("launch", "stop") else 5000
    if len(payload.ids) > max_batch:
        raise HTTPException(422, detail={"code": "BATCH_TOO_LARGE", "message": f"一次最多操作 {max_batch} 个环境"})

    results: list[dict[str, Any]] = []

    if action == "launch":
        workers = max(1, int(db.get_setting("batch_concurrency", 5)))

        def run(profile_id: str) -> dict[str, Any]:
            try:
                launcher.launch(profile_id)
                return {"id": profile_id, "ok": True}
            except launcher.LaunchError as exc:
                return {"id": profile_id, "ok": False, "error": {"code": exc.code, "message": exc.message}}
            except Exception as exc:  # noqa: BLE001
                return {"id": profile_id, "ok": False, "error": {"code": "INTERNAL", "message": str(exc)}}

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run, payload.ids))

    elif action == "stop":
        for profile_id in payload.ids:
            with db.session() as conn:
                session = conn.execute(
                    "SELECT id FROM sessions WHERE profile_id=? AND state IN ('starting','running','stopping') "
                    "ORDER BY started_at DESC LIMIT 1",
                    (profile_id,),
                ).fetchone()
            if session is None:
                results.append({"id": profile_id, "ok": False,
                                "error": {"code": "NOT_RUNNING", "message": "该环境未在运行"}})
                continue
            try:
                launcher.stop(session["id"])
                results.append({"id": profile_id, "ok": True})
            except launcher.LaunchError as exc:
                results.append({"id": profile_id, "ok": False,
                                "error": {"code": exc.code, "message": exc.message}})

    elif action == "move":
        target_gid = (payload.group_id or "").strip() or None
        with db.session() as conn:
            if target_gid and not conn.execute("SELECT 1 FROM groups WHERE id=?", (target_gid,)).fetchone():
                raise HTTPException(404, detail={"code": "GROUP_NOT_FOUND", "message": "目标分组不存在"})
            for profile_id in payload.ids:
                cur = conn.execute(
                    "UPDATE profiles SET group_id=?, updated_at=? WHERE id=?",
                    (target_gid, db.now(), profile_id),
                )
                if cur.rowcount > 0:
                    results.append({"id": profile_id, "ok": True, "affected": cur.rowcount})
                else:
                    results.append({
                        "id": profile_id,
                        "ok": False,
                        "affected": 0,
                        "error": {"code": "PROFILE_NOT_FOUND", "message": "环境不存在或已移除"},
                    })

    elif action == "module":
        target_module = _normalize_modules(payload.modules, payload.module)
        with db.session() as conn:
            for profile_id in payload.ids:
                exists = conn.execute("SELECT 1 FROM profiles WHERE id=?", (profile_id,)).fetchone()
                if exists is None:
                    results.append({
                        "id": profile_id,
                        "ok": False,
                        "affected": 0,
                        "error": {"code": "PROFILE_NOT_FOUND", "message": "环境不存在或已移除"},
                    })
                    continue
                _set_profile_module(conn, profile_id, target_module)
                results.append({"id": profile_id, "ok": True, "affected": 1})

    elif action == "tag":
        with db.session() as conn:
            for profile_id in payload.ids:
                cur = conn.execute(
                    "UPDATE profiles SET tags=?, updated_at=? WHERE id=?",
                    (json.dumps(payload.tags or [], ensure_ascii=False), db.now(), profile_id),
                )
                if cur.rowcount > 0:
                    results.append({"id": profile_id, "ok": True, "affected": cur.rowcount})
                else:
                    results.append({
                        "id": profile_id,
                        "ok": False,
                        "affected": 0,
                        "error": {"code": "PROFILE_NOT_FOUND", "message": "环境不存在或已移除"},
                    })

    elif action == "trash":
        for profile_id in payload.ids:
            try:
                recycle.archive(profile_id)
            except HTTPException as exc:
                results.append({"id": profile_id, "ok": False, "error": exc.detail})
            else:
                results.append({"id": profile_id, "ok": True})

    elif action == "delete":
        results = recycle.delete_profiles(payload.ids, payload.delete_data)

    ok_count = sum(1 for r in results if r["ok"])
    failed_items = [r for r in results if not r["ok"]]
    db.log("profiles.batch", None, {"action": action, "count": len(payload.ids), "ok": ok_count, "failed": len(failed_items)})
    return {
        "data": {
            "results": results,
            "ok": ok_count,
            "affected": ok_count,
            "failed": len(failed_items),
            "failed_ids": [r["id"] for r in failed_items],
        }
    }


