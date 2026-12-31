"""Schema migrations, legacy credential cleanup, Widevine migration, and ``init_db`` bootstrap."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys

from .. import config
from .connection import session
from .health import (
    _backup_db_before_migration,
    _current_schema_signature,
    _db_migration_lock,
    _inspect_db_state,
    _repair_profiles,
)
from .modules import ensure_profile_modules
from .schema import SCHEMA, _SCHEMA_SIGNATURE_KEY, _STARTER_TOTP_DIGESTS, _db_attr
from .seeding import (
    backfill_starter_profile_fingerprints,
    ensure_default_email_window,
    ensure_default_groups,
    ensure_default_module_presets,
    ensure_default_social_profiles,
)


def clear_legacy_starter_totp(conn: sqlite3.Connection) -> int:
    """Remove only original starter credentials, within the caller's write transaction."""
    from ..secret_store import decrypt, is_encrypted

    if conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return 0
    user_configured = {row[0] for row in conn.execute(
        """SELECT target_id FROM logs
           WHERE action IN ('profile.create', 'profile.duplicate')
              OR (action='profile.update' AND detail LIKE '%"totp_secret"%')"""
    )}
    retry_needed = False

    def is_starter_secret(profile_id, created_at, stored):
        nonlocal retry_needed
        if not isinstance(profile_id, str) or not isinstance(created_at, str) or not isinstance(stored, str):
            return False
        if not stored or profile_id in user_configured:
            return False
        # Only the workspace seeder writes these slot IDs and whole-second UTC timestamps together.
        if not re.fullmatch(r"pf_[0-9]{2}[0-9a-f]{10}", profile_id):
            return False
        digest = _db_attr("_STARTER_TOTP_DIGESTS", _STARTER_TOTP_DIGESTS).get(profile_id[3:5])
        if not digest or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", created_at):
            return False
        try:
            raw = decrypt(stored) if is_encrypted(stored) else stored
        except (OSError, ValueError):
            retry_needed = True
            return False
        return hashlib.sha256(raw.encode("utf-8")).hexdigest() == digest

    cleared = 0
    for row in conn.execute("SELECT id, created_at, totp_secret FROM profiles WHERE totp_secret != ''").fetchall():
        if is_starter_secret(row["id"], row["created_at"], row["totp_secret"]):
            cleared += conn.execute(
                "UPDATE profiles SET totp_secret='' WHERE id=? AND totp_secret=?",
                (row["id"], row["totp_secret"]),
            ).rowcount
    for row in conn.execute("SELECT id, profile_json FROM trashed_profiles").fetchall():
        try:
            profile = json.loads(row["profile_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(profile, dict) or profile.get("id") != row["id"]:
            continue
        if is_starter_secret(row["id"], profile.get("created_at"), profile.get("totp_secret")):
            cleared += conn.execute(
                "UPDATE trashed_profiles SET profile_json=json_set(profile_json, '$.totp_secret', '') "
                "WHERE id=? AND profile_json=?",
                (row["id"], row["profile_json"]),
            ).rowcount
    if not retry_needed:
        conn.execute("PRAGMA user_version=1")
    return cleared


def _migrate_trashed_profiles_to_chromium(conn: sqlite3.Connection) -> None:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='trashed_profiles'"
    ).fetchone():
        return
    rows = conn.execute(
        "SELECT id, engine, profile_json FROM trashed_profiles WHERE engine != 'chromium'"
    ).fetchall()
    for row in rows:
        try:
            payload = json.loads(row["profile_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        payload["engine"] = "chromium"
        payload["os"] = "native"
        payload["fingerprint"] = "{}"
        conn.execute(
            "UPDATE trashed_profiles SET engine='chromium', profile_json=? WHERE id=?",
            (json.dumps(payload, ensure_ascii=False), row["id"]),
        )


def _migrate(conn: sqlite3.Connection) -> None:
    """给旧库补齐后加的列并平滑迁移到纯 Chromium 单内核，保持升级不丢数据。"""
    draft_columns = {row["name"] for row in conn.execute("PRAGMA table_info(profile_preset_drafts)")}
    if draft_columns and "selection_id" not in draft_columns:
        conn.execute("ALTER TABLE profile_preset_drafts ADD COLUMN selection_id TEXT")
    proxy_columns = {row["name"] for row in conn.execute("PRAGMA table_info(proxies)")}
    for name, ddl in (
        ("latitude", "REAL"),
        ("longitude", "REAL"),
        ("isp_org", "TEXT"),
        ("ip_type", "TEXT"),
        ("purity_score", "INTEGER"),
        ("usage_label", "TEXT"),
        ("refresh_url", "TEXT NOT NULL DEFAULT ''"),
        ("auto_refresh", "INTEGER NOT NULL DEFAULT 0 CHECK (auto_refresh IN (0,1))"),
    ):
        if proxy_columns and name not in proxy_columns:
            conn.execute(f"ALTER TABLE proxies ADD COLUMN {name} {ddl}")

    # 扩展 proxies.protocol 的 CHECK 约束以支持 socks5-tls，保持旧库无损升级
    proxy_ddl_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='proxies'"
    ).fetchone()
    proxy_ddl = proxy_ddl_row["sql"] if proxy_ddl_row else ""
    if proxy_ddl and "'socks5-tls'" not in proxy_ddl:
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE proxies__new (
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
                  refresh_url     TEXT NOT NULL DEFAULT '',
                  auto_refresh    INTEGER NOT NULL DEFAULT 0 CHECK (auto_refresh IN (0,1)),
                  status          TEXT NOT NULL DEFAULT 'unchecked',
                  last_checked_at TEXT,
                  created_at      TEXT NOT NULL,
                  updated_at      TEXT NOT NULL
                )
                """
            )
            copy_cols = (
                "id, name, protocol, host, port, username, password, exit_ip, country, timezone, "
                "latitude, longitude, latency_ms, isp_org, ip_type, purity_score, usage_label, "
                "refresh_url, auto_refresh, status, last_checked_at, created_at, updated_at"
            )
            conn.execute(f"INSERT INTO proxies__new ({copy_cols}) SELECT {copy_cols} FROM proxies")
            conn.execute("DROP TABLE proxies")
            conn.execute("ALTER TABLE proxies__new RENAME TO proxies")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    proxy_columns_after = {row["name"] for row in conn.execute("PRAGMA table_info(proxies)")}
    for name, ddl in (
        ("google_country", "TEXT"),
        ("google_status", "TEXT"),
        ("google_captcha", "INTEGER"),
        ("relay_mode", "TEXT NOT NULL DEFAULT 'inherit'"),
        ("relay_url", "TEXT NOT NULL DEFAULT ''"),
        ("relay_proxy_id", "TEXT REFERENCES proxies(id) ON DELETE SET NULL"),
        ("ssh_private_key", "TEXT NOT NULL DEFAULT ''"),
        ("ssh_passphrase", "TEXT NOT NULL DEFAULT ''"),
        ("group_name", "TEXT NOT NULL DEFAULT ''"),
    ):
        if proxy_columns_after and name not in proxy_columns_after:
            conn.execute(f"ALTER TABLE proxies ADD COLUMN {name} {ddl}")

    # 扩展 proxies.protocol 的 CHECK 约束以支持 ssh 动态转发代理，保持旧库无损升级
    proxy_ddl_row_ssh = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='proxies'"
    ).fetchone()
    proxy_ddl_ssh = proxy_ddl_row_ssh["sql"] if proxy_ddl_row_ssh else ""
    if proxy_ddl_ssh and "'ssh'" not in proxy_ddl_ssh:
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE proxies__ssh_new (
                  id              TEXT PRIMARY KEY,
                  name            TEXT NOT NULL,
                  group_name      TEXT NOT NULL DEFAULT '',
                  protocol        TEXT NOT NULL CHECK (protocol IN ('http','https','socks5','socks5-tls','ssh')),
                  host            TEXT NOT NULL,
                  port            INTEGER NOT NULL,
                  username        TEXT,
                  password        TEXT,
                  ssh_private_key TEXT NOT NULL DEFAULT '',
                  ssh_passphrase  TEXT NOT NULL DEFAULT '',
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
                  relay_mode      TEXT NOT NULL DEFAULT 'inherit',
                  relay_url       TEXT NOT NULL DEFAULT '',
                  relay_proxy_id  TEXT REFERENCES proxies(id) ON DELETE SET NULL,
                  refresh_url     TEXT NOT NULL DEFAULT '',
                  auto_refresh    INTEGER NOT NULL DEFAULT 0 CHECK (auto_refresh IN (0,1)),
                  status          TEXT NOT NULL DEFAULT 'unchecked',
                  last_checked_at TEXT,
                  created_at      TEXT NOT NULL,
                  updated_at      TEXT NOT NULL
                )
                """
            )
            copy_cols_ssh = (
                "id, name, group_name, protocol, host, port, username, password, ssh_private_key, ssh_passphrase, "
                "exit_ip, country, timezone, latitude, longitude, latency_ms, isp_org, ip_type, "
                "purity_score, usage_label, google_country, google_status, google_captcha, "
                "relay_mode, relay_url, relay_proxy_id, refresh_url, auto_refresh, status, "
                "last_checked_at, created_at, updated_at"
            )
            conn.execute(
                f"INSERT INTO proxies__ssh_new ({copy_cols_ssh}) SELECT {copy_cols_ssh} FROM proxies"
            )
            conn.execute("DROP TABLE proxies")
            conn.execute("ALTER TABLE proxies__ssh_new RENAME TO proxies")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    ext_columns = {row["name"] for row in conn.execute("PRAGMA table_info(extensions)")}
    if ext_columns and "auto_mount" not in ext_columns:
        conn.execute(
            "ALTER TABLE extensions ADD COLUMN auto_mount INTEGER NOT NULL DEFAULT 0 CHECK (auto_mount IN (0,1))"
        )

    # 升级 social_warmup_plans：从单窗唯一(UNIQUE profile_id)改为(profile_id, template_key)复合唯一，
    # 允许同一浏览器窗口并行运行多平台/多套养号模版，保留既有进度数据。
    wmp_ddl_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='social_warmup_plans'"
    ).fetchone()
    wmp_ddl = (wmp_ddl_row["sql"] if wmp_ddl_row else "") or ""
    if wmp_ddl and "unique(profile_id, template_key)" not in re.sub(r"\s+", " ", wmp_ddl.lower()):
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE social_warmup_plans__new (
                  id                TEXT PRIMARY KEY,
                  profile_id        TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                  platform          TEXT NOT NULL DEFAULT 'TikTok',
                  template_key      TEXT NOT NULL DEFAULT 'tiktok_7d',
                  total_days        INTEGER NOT NULL DEFAULT 7,
                  current_day       INTEGER NOT NULL DEFAULT 1,
                  stage             TEXT NOT NULL DEFAULT 'cold_start'
                                      CHECK (stage IN ('cold_start','engagement_build','post_ready','graduated')),
                  post_lock         INTEGER NOT NULL DEFAULT 1 CHECK (post_lock IN (0,1)),
                  niche_keywords    TEXT NOT NULL DEFAULT '',
                  daily_minutes     INTEGER NOT NULL DEFAULT 10,
                  trust_score       INTEGER NOT NULL DEFAULT 25,
                  progress_note     TEXT NOT NULL DEFAULT '',
                  runs_completed    INTEGER NOT NULL DEFAULT 0,
                  last_run_at       TEXT,
                  status            TEXT NOT NULL DEFAULT 'active'
                                      CHECK (status IN ('active','paused','completed')),
                  created_at        TEXT NOT NULL,
                  updated_at        TEXT NOT NULL,
                  UNIQUE(profile_id, template_key)
                )
                """
            )
            wmp_cols = (
                "id, profile_id, platform, template_key, total_days, current_day, stage, post_lock, "
                "niche_keywords, daily_minutes, trust_score, progress_note, runs_completed, last_run_at, "
                "status, created_at, updated_at"
            )
            conn.execute(
                f"INSERT INTO social_warmup_plans__new ({wmp_cols}) SELECT {wmp_cols} FROM social_warmup_plans"
            )
            conn.execute("DROP TABLE social_warmup_plans")
            conn.execute("ALTER TABLE social_warmup_plans__new RENAME TO social_warmup_plans")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_social_warmup_status ON social_warmup_plans(status, stage)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_social_warmup_profile ON social_warmup_plans(profile_id, template_key)"
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    thread_columns = {row["name"] for row in conn.execute("PRAGMA table_info(agent_threads)")}
    for name, ddl in (
        ("title_custom", "INTEGER NOT NULL DEFAULT 0 CHECK (title_custom IN (0,1))"),
        ("pinned", "INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0,1))"),
    ):
        if thread_columns and name not in thread_columns:
            conn.execute(f"ALTER TABLE agent_threads ADD COLUMN {name} {ddl}")
    # Old databases have no pinned column until the migration above.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_threads_pinned_updated ON agent_threads(pinned DESC, updated_at DESC)"
    )

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(profiles)")}
    additions = {
        "browser_version": "TEXT",
        "open_count": "INTEGER NOT NULL DEFAULT 0",
        "engine": "TEXT NOT NULL DEFAULT 'chromium' CHECK (engine IN ('chromium'))",
        "chromium_version": "TEXT NOT NULL DEFAULT ''",
        "chromium_user_agent": "TEXT NOT NULL DEFAULT ''",
        "preview_platform": "TEXT NOT NULL DEFAULT ''",
        "preview_platform_version": "TEXT NOT NULL DEFAULT ''",
        "preview_architecture": "TEXT NOT NULL DEFAULT ''",
        "local_fonts": "TEXT NOT NULL DEFAULT 'standard' CHECK (local_fonts IN ('standard','restricted'))",
        "media_capture": "TEXT NOT NULL DEFAULT 'standard' CHECK (media_capture IN ('standard','blocked'))",
        "geolocation": "TEXT NOT NULL DEFAULT 'standard' CHECK (geolocation IN ('standard','blocked','auto','custom'))",
        "geolocation_latitude": "REAL",
        "geolocation_longitude": "REAL",
        "geolocation_accuracy": "REAL NOT NULL DEFAULT 0",
        "webrtc_policy": "TEXT NOT NULL DEFAULT 'standard' CHECK (webrtc_policy IN ('standard','proxy','forward','local','disabled'))",
        "webrtc_public_ip": "TEXT NOT NULL DEFAULT ''",
        "hardware_reporting": "TEXT NOT NULL DEFAULT 'standard' CHECK (hardware_reporting IN ('standard','limited'))",
        "canvas_readback": "TEXT NOT NULL DEFAULT 'standard' CHECK (canvas_readback IN ('standard','blocked'))",
        "webgl_debug_info": "TEXT NOT NULL DEFAULT 'standard' CHECK (webgl_debug_info IN ('standard','blocked'))",
        "chromium_js_heap_mb": "INTEGER NOT NULL DEFAULT 0",
        "chromium_mute_audio": "INTEGER NOT NULL DEFAULT 0",
        "chromium_renderer_limit": "INTEGER NOT NULL DEFAULT 0",
        "chromium_hardware_concurrency": "INTEGER NOT NULL DEFAULT 0",
        "chromium_device_memory": "INTEGER NOT NULL DEFAULT 0",
        "chromium_screen": "TEXT NOT NULL DEFAULT ''",
        "chromium_platform": "TEXT NOT NULL DEFAULT ''",
        "chromium_webgl": "TEXT NOT NULL DEFAULT ''",
        "chromium_canvas_noise": "INTEGER NOT NULL DEFAULT 0 CHECK (chromium_canvas_noise IN (0,1))",
        "chromium_audio_noise": "INTEGER NOT NULL DEFAULT 0 CHECK (chromium_audio_noise IN (0,1))",
        "chromium_speech_factory_only": "INTEGER NOT NULL DEFAULT 0 CHECK (chromium_speech_factory_only IN (0,1))",
        "chromium_do_not_track": "TEXT NOT NULL DEFAULT 'default' CHECK (chromium_do_not_track IN ('default','on','off'))",
        "chromium_gpu_mode": "TEXT NOT NULL DEFAULT 'default' CHECK (chromium_gpu_mode IN ('default','enabled','disabled'))",
        "browser_language": "TEXT NOT NULL DEFAULT ''",
        "browser_timezone": "TEXT NOT NULL DEFAULT ''",
        "locale_auto": "INTEGER NOT NULL DEFAULT 1 CHECK (locale_auto IN (0,1))",
        "browser_window_size": "TEXT NOT NULL DEFAULT ''",
        "startup_page": "TEXT NOT NULL DEFAULT 'default' CHECK (startup_page IN ('default','dashboard','blank','restore','custom'))",
        "startup_urls": "TEXT NOT NULL DEFAULT '[]'",
        "block_images": "INTEGER NOT NULL DEFAULT 0 CHECK (block_images IN (0,1))",
        "social_platform": "TEXT NOT NULL DEFAULT ''",
        "account_username": "TEXT NOT NULL DEFAULT ''",
        "account_password": "TEXT NOT NULL DEFAULT ''",
        "totp_secret": "TEXT NOT NULL DEFAULT ''",
        "cookie_robot_warmed_at": "TEXT",
        "pinned_resident": "INTEGER NOT NULL DEFAULT 0 CHECK (pinned_resident IN (0,1))",
        "hibernated_tabs": "TEXT NOT NULL DEFAULT '[]'",
        "hibernated_at": "TEXT",
        "store_guard_enabled": "INTEGER NOT NULL DEFAULT 0 CHECK (store_guard_enabled IN (0,1))",
        "bound_exit_ip": "TEXT NOT NULL DEFAULT ''",
        "external_id": "TEXT NOT NULL DEFAULT ''",
        "sort_order": "INTEGER NOT NULL DEFAULT 0",
        "email_profile_id": "TEXT REFERENCES profiles(id) ON DELETE SET NULL",
        "email_otp_address": "TEXT NOT NULL DEFAULT ''",
        "email_oauth_enc": "TEXT NOT NULL DEFAULT ''",
        "sms_phone": "TEXT NOT NULL DEFAULT ''",
        "badge_text": "TEXT NOT NULL DEFAULT ''",
        "badge_color": "TEXT NOT NULL DEFAULT ''",
        "task_checked_at": "TEXT",
    }
    for name, ddl in additions.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE profiles ADD COLUMN {name} {ddl}")
    scraper_cols = {row["name"] for row in conn.execute("PRAGMA table_info(scraper_jobs)")}
    if scraper_cols and "options_json" not in scraper_cols:
        conn.execute("ALTER TABLE scraper_jobs ADD COLUMN options_json TEXT NOT NULL DEFAULT '{}'")

    profile_ddl_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='profiles'"
    ).fetchone()
    profile_ddl = (profile_ddl_row["sql"] if profile_ddl_row else "") or ""
    has_legacy_rows = bool(
        conn.execute(
            "SELECT 1 FROM profiles WHERE engine != 'chromium' OR os != 'native' LIMIT 1"
        ).fetchone()
    )
    if profile_ddl and (
        "camoufox" in profile_ddl
        or "'auto'" not in profile_ddl
        or "'restore'" not in profile_ddl
        or "'forward'" not in profile_ddl
        or "'local'" not in profile_ddl
        or "DEFAULT 'windows'" in profile_ddl
        or has_legacy_rows
    ):
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE profiles__new (
                  id               TEXT PRIMARY KEY,
                  name             TEXT NOT NULL UNIQUE,
                  group_id         TEXT REFERENCES groups(id) ON DELETE SET NULL,
                  proxy_id         TEXT REFERENCES proxies(id) ON DELETE SET NULL,
                  tags             TEXT NOT NULL DEFAULT '[]',
                  remark           TEXT NOT NULL DEFAULT '',
                  os               TEXT NOT NULL DEFAULT 'native',
                  engine           TEXT NOT NULL DEFAULT 'chromium' CHECK (engine IN ('chromium')),
                  chromium_version TEXT NOT NULL DEFAULT '',
                  chromium_user_agent TEXT NOT NULL DEFAULT '',
                  preview_platform TEXT NOT NULL DEFAULT '',
                  preview_platform_version TEXT NOT NULL DEFAULT '',
                  preview_architecture TEXT NOT NULL DEFAULT '',
                  local_fonts      TEXT NOT NULL DEFAULT 'standard' CHECK (local_fonts IN ('standard','restricted')),
                  media_capture    TEXT NOT NULL DEFAULT 'standard' CHECK (media_capture IN ('standard','blocked')),
                  geolocation      TEXT NOT NULL DEFAULT 'standard' CHECK (geolocation IN ('standard','blocked','auto','custom')),
                  geolocation_latitude REAL,
                  geolocation_longitude REAL,
                  geolocation_accuracy REAL NOT NULL DEFAULT 0,
                  webrtc_policy    TEXT NOT NULL DEFAULT 'standard' CHECK (webrtc_policy IN ('standard','proxy','forward','local','disabled')),
                  webrtc_public_ip TEXT NOT NULL DEFAULT '',
                  hardware_reporting TEXT NOT NULL DEFAULT 'standard' CHECK (hardware_reporting IN ('standard','limited')),
                  canvas_readback  TEXT NOT NULL DEFAULT 'standard' CHECK (canvas_readback IN ('standard','blocked')),
                  webgl_debug_info TEXT NOT NULL DEFAULT 'standard' CHECK (webgl_debug_info IN ('standard','blocked')),
                  chromium_js_heap_mb INTEGER NOT NULL DEFAULT 0,
                  chromium_mute_audio INTEGER NOT NULL DEFAULT 0,
                  chromium_renderer_limit INTEGER NOT NULL DEFAULT 0,
                  chromium_hardware_concurrency INTEGER NOT NULL DEFAULT 0,
                  chromium_device_memory INTEGER NOT NULL DEFAULT 0,
                  browser_language TEXT NOT NULL DEFAULT '',
                  browser_timezone TEXT NOT NULL DEFAULT '',
                  locale_auto      INTEGER NOT NULL DEFAULT 1 CHECK (locale_auto IN (0,1)),
                  browser_window_size TEXT NOT NULL DEFAULT '',
                  chromium_screen TEXT NOT NULL DEFAULT '',
                  chromium_platform TEXT NOT NULL DEFAULT '',
                  chromium_webgl TEXT NOT NULL DEFAULT '',
                  chromium_canvas_noise INTEGER NOT NULL DEFAULT 0 CHECK (chromium_canvas_noise IN (0,1)),
                  chromium_audio_noise INTEGER NOT NULL DEFAULT 0 CHECK (chromium_audio_noise IN (0,1)),
                  chromium_speech_factory_only INTEGER NOT NULL DEFAULT 0 CHECK (chromium_speech_factory_only IN (0,1)),
                  chromium_do_not_track TEXT NOT NULL DEFAULT 'default' CHECK (chromium_do_not_track IN ('default','on','off')),
                  chromium_gpu_mode TEXT NOT NULL DEFAULT 'default' CHECK (chromium_gpu_mode IN ('default','enabled','disabled')),
                  startup_page     TEXT NOT NULL DEFAULT 'default' CHECK (startup_page IN ('default','dashboard','blank','restore','custom')),
                  startup_urls     TEXT NOT NULL DEFAULT '[]',
                  block_images     INTEGER NOT NULL DEFAULT 0 CHECK (block_images IN (0,1)),
                  social_platform  TEXT NOT NULL DEFAULT '',
                  account_username TEXT NOT NULL DEFAULT '',
                  account_password TEXT NOT NULL DEFAULT '',
                  totp_secret      TEXT NOT NULL DEFAULT '',
                  email_profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
                  email_otp_address TEXT NOT NULL DEFAULT '',
                  email_oauth_enc  TEXT NOT NULL DEFAULT '',
                  sms_phone        TEXT NOT NULL DEFAULT '',
                  badge_text       TEXT NOT NULL DEFAULT '',
                  badge_color      TEXT NOT NULL DEFAULT '',
                  cookie_robot_warmed_at TEXT,
                  pinned_resident  INTEGER NOT NULL DEFAULT 0 CHECK (pinned_resident IN (0,1)),
                  hibernated_tabs  TEXT NOT NULL DEFAULT '[]',
                  hibernated_at    TEXT,
                  store_guard_enabled INTEGER NOT NULL DEFAULT 0 CHECK (store_guard_enabled IN (0,1)),
                  bound_exit_ip    TEXT NOT NULL DEFAULT '',
                  external_id      TEXT NOT NULL DEFAULT '',
                  sort_order       INTEGER NOT NULL DEFAULT 0,
                  browser_version  TEXT,
                  fingerprint      TEXT NOT NULL DEFAULT '{}',
                  user_data_dir    TEXT NOT NULL,
                  headless         INTEGER NOT NULL DEFAULT 0,
                  status           TEXT NOT NULL DEFAULT 'draft',
                  last_session_id  TEXT,
                  last_opened_at   TEXT,
                  task_checked_at  TEXT,
                  open_count       INTEGER NOT NULL DEFAULT 0,
                  created_at       TEXT NOT NULL,
                  updated_at       TEXT NOT NULL
                )
                """
            )
            existing_cols = [r["name"] for r in conn.execute("PRAGMA table_info(profiles)")]
            new_cols = {r["name"] for r in conn.execute("PRAGMA table_info(profiles__new)")}
            shared = [c for c in existing_cols if c in new_cols]
            quoted = ", ".join(f'"{c}"' for c in shared)
            select_exprs = []
            for col in shared:
                if col == "engine":
                    select_exprs.append("'chromium' AS \"engine\"")
                elif col == "os":
                    select_exprs.append("'native' AS \"os\"")
                elif col == "fingerprint":
                    select_exprs.append("CASE WHEN engine = 'chromium' THEN \"fingerprint\" ELSE '{}' END AS \"fingerprint\"")
                else:
                    select_exprs.append(f'"{col}"')
            conn.execute(
                f"INSERT INTO profiles__new ({quoted}) SELECT {', '.join(select_exprs)} FROM profiles"
            )
            conn.execute("DROP TABLE profiles")
            conn.execute("ALTER TABLE profiles__new RENAME TO profiles")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_profiles_status ON profiles(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_profiles_group  ON profiles(group_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_profiles_proxy  ON profiles(proxy_id)")
            _migrate_trashed_profiles_to_chromium(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")
    else:
        _migrate_trashed_profiles_to_chromium(conn)

    session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
    if "browser_version" not in session_columns:
        conn.execute("ALTER TABLE sessions ADD COLUMN browser_version TEXT")

    schedule_columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    schedule_additions = {
        "mode": "TEXT NOT NULL DEFAULT 'daily'",
        "interval_minutes": "INTEGER NOT NULL DEFAULT 60",
        "warmup_preset": "TEXT NOT NULL DEFAULT 'social_global'",
        "task_config": "TEXT NOT NULL DEFAULT '{}'",
        "permissions": "TEXT NOT NULL DEFAULT '{}'",
    }
    for name, ddl in schedule_additions.items():
        if schedule_columns and name not in schedule_columns:
            conn.execute(f"ALTER TABLE schedules ADD COLUMN {name} {ddl}")

    sch_master = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='schedules'"
    ).fetchone()
    if sch_master and sch_master["sql"] and "'ai_agent'" not in sch_master["sql"]:
        conn.execute("DROP TABLE IF EXISTS schedules__new")
        conn.execute(
            """
            CREATE TABLE schedules__new (
              id               TEXT PRIMARY KEY,
              name             TEXT NOT NULL,
              action           TEXT NOT NULL CHECK (action IN ('launch','stop','hibernate','warmup','social_warmup','custom_flow','ai_agent','proxy_check')),
              mode             TEXT NOT NULL DEFAULT 'daily',
              interval_minutes INTEGER NOT NULL DEFAULT 60,
              warmup_preset    TEXT NOT NULL DEFAULT 'social_global',
              time_of_day      TEXT NOT NULL,
              weekdays         TEXT NOT NULL DEFAULT '[1,2,3,4,5,6,7]',
              target_type      TEXT NOT NULL DEFAULT 'all',
              target_ids       TEXT NOT NULL DEFAULT '[]',
              task_config      TEXT NOT NULL DEFAULT '{}',
              permissions      TEXT NOT NULL DEFAULT '{}',
              enabled          INTEGER NOT NULL DEFAULT 1,
              last_run_at      TEXT,
              last_result      TEXT,
              created_at       TEXT NOT NULL,
              updated_at       TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO schedules__new (
              id, name, action, mode, interval_minutes, warmup_preset, time_of_day, weekdays,
              target_type, target_ids, task_config, permissions, enabled, last_run_at, last_result, created_at, updated_at
            )
            SELECT id, name, action, mode, interval_minutes, warmup_preset, time_of_day, weekdays,
                   target_type, target_ids, task_config, permissions, enabled, last_run_at, last_result, created_at, updated_at
            FROM schedules
            """
        )
        conn.execute("DROP TABLE schedules")
        conn.execute("ALTER TABLE schedules__new RENAME TO schedules")

    for table, fields in (
        ("schedules", (("version", 1), ("run_owner", 0))),
        ("ops_calendar_tasks", (("run_owner", 0), ("review_required", 0))),
    ):
        current = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, default in fields:
            if current and name not in current:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} INTEGER NOT NULL DEFAULT {default}")

    sch_cols_post = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
    if sch_cols_post and "retry_state" not in sch_cols_post:
        conn.execute("ALTER TABLE schedules ADD COLUMN retry_state TEXT NOT NULL DEFAULT '{}'")

    mem_columns = {row["name"] for row in conn.execute("PRAGMA table_info(agent_window_memories)")}
    mem_additions = {
        "sop_playbook": "TEXT NOT NULL DEFAULT ''",
        "sop_updated_at": "TEXT NOT NULL DEFAULT ''",
        "sop_runs_since": "INTEGER NOT NULL DEFAULT 0",
    }
    for name, ddl in mem_additions.items():
        if mem_columns and name not in mem_columns:
            conn.execute(f"ALTER TABLE agent_window_memories ADD COLUMN {name} {ddl}")

    ecom_store_cols = {row["name"] for row in conn.execute("PRAGMA table_info(ecommerce_stores)")}
    for name, ddl in (
        ("pending_payout", "REAL NOT NULL DEFAULT 0.0"),
        ("return_rate", "REAL NOT NULL DEFAULT 0.0"),
        ("acos", "REAL NOT NULL DEFAULT 0.0"),
    ):
        if ecom_store_cols and name not in ecom_store_cols:
            conn.execute(f"ALTER TABLE ecommerce_stores ADD COLUMN {name} {ddl}")

    ecom_lst_cols = {row["name"] for row in conn.execute("PRAGMA table_info(ecommerce_listing_monitors)")}
    for name, ddl in (
        ("hijacker_names", "TEXT NOT NULL DEFAULT ''"),
        ("review_count", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if ecom_lst_cols and name not in ecom_lst_cols:
            conn.execute(f"ALTER TABLE ecommerce_listing_monitors ADD COLUMN {name} {ddl}")

    cal_cols = {row["name"] for row in conn.execute("PRAGMA table_info(ops_calendar_tasks)")}
    if cal_cols and "publish_mode" not in cal_cols:
        conn.execute("ALTER TABLE ops_calendar_tasks ADD COLUMN publish_mode TEXT NOT NULL DEFAULT 'auto'")
    if cal_cols and "evidence_screenshot" not in cal_cols:
        conn.execute("ALTER TABLE ops_calendar_tasks ADD COLUMN evidence_screenshot TEXT NOT NULL DEFAULT ''")
    if cal_cols and "version" not in cal_cols:
        conn.execute("ALTER TABLE ops_calendar_tasks ADD COLUMN version INTEGER NOT NULL DEFAULT 1")

    if "locale_auto" not in columns:
        # Preserve manual overrides on pre-existing profiles whose timezone was set without matching their proxy.
        conn.execute(
            """
            UPDATE profiles
               SET locale_auto = 0
             WHERE COALESCE(browser_timezone, '') != ''
               AND (
                     proxy_id IS NULL
                     OR browser_timezone != COALESCE((SELECT timezone FROM proxies WHERE proxies.id = profiles.proxy_id), '')
                   )
            """
        )

    _migrate_widevine_default_off(conn)


def _migrate_widevine_default_off(conn: sqlite3.Connection) -> None:
    """One-time upgrade migration: flip legacy persisted ``widevine_cdm_mode='auto'`` to ``'off'``.

    Prior to v1.0.19 the default was ``auto``, so upgrading users who previously clicked Save
    in Settings still have ``"auto"`` persisted in SQLite and would silently hit Issue #110
    (unsigned Widevine CDM triggering FingerprintJS Pro ``anti_detect_browser: true``).
    Explicit ``custom`` paths are preserved, and once the marker is recorded any later user
    opt-in back to ``auto`` is respected across restarts.
    """
    marker_key = "_migration_widevine_default_off_v1"
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (marker_key,)).fetchone():
        return
    row = conn.execute("SELECT value FROM settings WHERE key = 'widevine_cdm_mode'").fetchone()
    if row is not None:
        try:
            current = json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            current = row["value"]
        if str(current or "").strip().lower() == "auto":
            conn.execute(
                "UPDATE settings SET value = ? WHERE key = 'widevine_cdm_mode'",
                (json.dumps("off"),),
            )
            conn.execute(
                "INSERT INTO settings(key, value) VALUES ('widevine_auto_migrated_notice', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(True),),
            )
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (marker_key, json.dumps(True)),
    )


def _migrate_windows_non_resident_default(conn: sqlite3.Connection) -> None:
    """Default Windows installs (which lack a system tray icon) to non-resident unless explicitly toggled (#384)."""
    if sys.platform != "win32":
        return
    marker_key = "_migrated_win_bg_resident_v1"
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (marker_key,)).fetchone():
        return
    explicit_flag = config.DATA_DIR / "background_resident"
    if not explicit_flag.is_file():
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('background_resident', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(False),),
        )
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (marker_key, json.dumps(True)),
    )


def init_db() -> None:
    config.ensure_dirs()
    with _db_migration_lock(config.DB_PATH):
        state = _inspect_db_state(config.DB_PATH)
        if state != "new":
            _backup_db_before_migration(required=state in ("needs_migration", "needs_repair"))
        with _db_attr("session", session)() as conn:
            if state in ("new", "needs_migration"):
                conn.executescript(SCHEMA)
                _migrate(conn)
                clear_legacy_starter_totp(conn)
                from ..secret_store import encrypt, is_encrypted
                for row in conn.execute(
                        "SELECT id, password FROM proxies WHERE password IS NOT NULL AND password != ''"):
                    if not is_encrypted(row["password"]):
                        conn.execute("UPDATE proxies SET password=? WHERE id=?",
                                     (encrypt(row["password"]), row["id"]))
                for col in ("account_password", "totp_secret", "email_oauth_enc"):
                    for row in conn.execute(
                        f"SELECT id, {col} AS val FROM profiles WHERE {col} IS NOT NULL AND {col} != ''"
                    ):
                        if not is_encrypted(row["val"]):
                            conn.execute(
                                f"UPDATE profiles SET {col}=? WHERE id=?",
                                (encrypt(row["val"]), row["id"]),
                            )
            if state != "up_to_date":
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                _repair_profiles(conn)
            _migrate_widevine_default_off(conn)
            for key, value in config.DEFAULTS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )
            _migrate_windows_non_resident_default(conn)
            ensure_default_groups(conn)
            ensure_default_social_profiles(conn)
            ensure_profile_modules(conn)
            ensure_default_email_window(conn)
            ensure_default_module_presets(conn)
            backfill_starter_profile_fingerprints(conn)
            if state in ("new", "needs_migration"):
                user_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
                if user_ver >= 1:
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (_SCHEMA_SIGNATURE_KEY, json.dumps(_current_schema_signature())),
                    )

