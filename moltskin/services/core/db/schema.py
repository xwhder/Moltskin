"""SQLite schema DDL, database exception types, and facade hook helper."""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any


def _db_attr(name: str, fallback: Any) -> Any:
    """Resolve an attribute via the ``moltskin.services.core.db`` package so test monkeypatches apply."""
    mod = sys.modules.get("moltskin.services.core.db")
    return getattr(mod, name, fallback) if mod is not None else fallback


_INIT_DB_THREAD_LOCK = threading.RLock()

# SHA-256 of the retired starter values, keyed by the slot in the seeded profile ID.
_STARTER_TOTP_DIGESTS = {
    "01": "8be5d113c0871ce1a122d68a7dff940ab7b09ad8dfcfd9a85aa5c1acc026279e",
    "02": "815c3a93caaf7cbc9ac8ed6021be7406b223d0430b583f0a785564422b755e84",
    "03": "9e367822f85a52f630d3b9960506e52c55a2cd27b68672520b2a7115a69c232e",
    "04": "8d1478bb1b55dc665ed5df4586efc93a089539e0da78f9a0acdbb41aea0b6658",
    "05": "05204c4279b75b8390a2f2582e9feb9b19105bc2076fc8ec8baa112b241a5383",
    "07": "ac2670558485d46a702471b5b04b2f8c179b9224d66d5453c7f78e58ee90878d",
}

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS groups (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  parent_id   TEXT REFERENCES groups(id) ON DELETE SET NULL,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_modules (
  profile_id  TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
  module      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS profile_compat_meta (
  profile_id    TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
  adspower_json TEXT NOT NULL DEFAULT '{}',
  updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proxies (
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
);

CREATE TABLE IF NOT EXISTS ssh_known_hosts (
  endpoint   TEXT PRIMARY KEY,
  host_key   TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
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
);

CREATE INDEX IF NOT EXISTS idx_profiles_status ON profiles(status);
CREATE INDEX IF NOT EXISTS idx_profiles_group  ON profiles(group_id);
CREATE INDEX IF NOT EXISTS idx_profiles_proxy  ON profiles(proxy_id);

CREATE TABLE IF NOT EXISTS pending_profile_cleanups (
  id TEXT PRIMARY KEY,
  profile_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  directory TEXT NOT NULL,
  identity TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trashed_profiles (
  id              TEXT PRIMARY KEY,
  name            TEXT NOT NULL,
  engine          TEXT NOT NULL,
  trashed_at      TEXT NOT NULL,
  purge_started   INTEGER NOT NULL DEFAULT 0 CHECK (purge_started IN (0,1)),
  profile_json    TEXT NOT NULL,
  sessions_json   TEXT NOT NULL,
  extensions_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_preset_drafts (
  id          TEXT NOT NULL,
  os          TEXT NOT NULL,
  preset      TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  selection_id TEXT,
  PRIMARY KEY (id, os)
);

CREATE TABLE IF NOT EXISTS pending_cookie_imports (
  profile_id TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
  batch_id TEXT NOT NULL,
  row_num INTEGER NOT NULL,
  external_id TEXT NOT NULL,
  source_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (batch_id, row_num)
);

CREATE TABLE IF NOT EXISTS sessions (
  id            TEXT PRIMARY KEY,
  profile_id    TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  browser_version TEXT,
  pid           INTEGER,
  state         TEXT NOT NULL,
  error_code    TEXT,
  error_message TEXT,
  started_at    TEXT NOT NULL,
  ended_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_sessions_profile ON sessions(profile_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_state   ON sessions(state);

-- Local recovery hints only. A hash ties a lease to one launch without
-- copying the bearer token or proxy credentials into session history.
CREATE TABLE IF NOT EXISTS session_runtime (
  session_id    TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
  owner_pid     INTEGER NOT NULL,
  lease_hash    TEXT NOT NULL DEFAULT '',
  bridge_port   INTEGER NOT NULL DEFAULT 0,
  proxy_hash    TEXT NOT NULL DEFAULT '',
  snapshot_pending INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS logs (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  actor      TEXT,
  action     TEXT NOT NULL,
  target_id  TEXT,
  detail     TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extensions (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  version     TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  filename    TEXT NOT NULL DEFAULT '',
  size        INTEGER NOT NULL DEFAULT 0,
  enabled     INTEGER NOT NULL DEFAULT 1,
  auto_mount  INTEGER NOT NULL DEFAULT 0 CHECK (auto_mount IN (0,1)),
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_extensions (
  profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  ext_id     TEXT NOT NULL REFERENCES extensions(id) ON DELETE CASCADE,
  PRIMARY KEY (profile_id, ext_id)
);

CREATE TABLE IF NOT EXISTS schedules (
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
  retry_state      TEXT NOT NULL DEFAULT '{}',
  version          INTEGER NOT NULL DEFAULT 1,
  run_owner        INTEGER NOT NULL DEFAULT 0,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_profile_runs (
  schedule_id TEXT NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
  profile_id  TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  last_run_at TEXT NOT NULL,
  PRIMARY KEY (schedule_id, profile_id)
);

CREATE TABLE IF NOT EXISTS bookmarks (
  id          TEXT PRIMARY KEY,
  title       TEXT NOT NULL,
  url         TEXT NOT NULL,
  folder      TEXT NOT NULL DEFAULT '',
  group_id    TEXT REFERENCES groups(id) ON DELETE CASCADE,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bookmarks_group ON bookmarks(group_id, sort_order);

CREATE TABLE IF NOT EXISTS ai_web_guards (
  profile_id     TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
  platform       TEXT NOT NULL DEFAULT 'chatgpt',
  fp_mode        TEXT NOT NULL DEFAULT 'pure_native' CHECK (fp_mode IN ('pure_native','isolated_persona')),
  ip_lock        INTEGER NOT NULL DEFAULT 0 CHECK (ip_lock IN (0,1)),
  locked_exit_ip TEXT NOT NULL DEFAULT '',
  hardware_label TEXT NOT NULL DEFAULT '',
  updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_window_memories (
  profile_id     TEXT PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
  persona        TEXT NOT NULL DEFAULT '',
  sop_playbook   TEXT NOT NULL DEFAULT '',
  sop_updated_at TEXT NOT NULL DEFAULT '',
  sop_runs_since INTEGER NOT NULL DEFAULT 0,
  facts_json     TEXT NOT NULL DEFAULT '[]',
  recent_json    TEXT NOT NULL DEFAULT '[]',
  last_url       TEXT NOT NULL DEFAULT '',
  updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_threads (
  id              TEXT PRIMARY KEY,
  title           TEXT NOT NULL DEFAULT '新对话',
  title_custom    INTEGER NOT NULL DEFAULT 0 CHECK (title_custom IN (0,1)),
  pinned          INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0,1)),
  scope_profiles  TEXT NOT NULL DEFAULT '[]',
  messages_json   TEXT NOT NULL DEFAULT '[]',
  ui_events_json  TEXT NOT NULL DEFAULT '[]',
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS ops_calendar_tasks (
  id                 TEXT PRIMARY KEY,
  domain             TEXT NOT NULL DEFAULT 'social' CHECK (domain IN ('social','ecommerce','scraper')),
  profile_id         TEXT REFERENCES profiles(id) ON DELETE CASCADE,
  platform           TEXT NOT NULL DEFAULT '',
  task_type          TEXT NOT NULL CHECK (task_type IN ('post','warmup','inspect','interact')),
  title              TEXT NOT NULL,
  content_body       TEXT NOT NULL DEFAULT '',
  media_urls         TEXT NOT NULL DEFAULT '[]',
  target_url         TEXT NOT NULL DEFAULT '',
  scheduled_at       TEXT NOT NULL,
  timezone           TEXT NOT NULL DEFAULT '',
  jitter_minutes     INTEGER NOT NULL DEFAULT 10,
  slice_duration_min INTEGER NOT NULL DEFAULT 8,
  swap_out_after     INTEGER NOT NULL DEFAULT 1 CHECK (swap_out_after IN (0,1)),
  publish_mode       TEXT NOT NULL DEFAULT 'auto' CHECK (publish_mode IN ('auto','draft')),
  status             TEXT NOT NULL DEFAULT 'scheduled'
                       CHECK (status IN ('draft','pending_approval','scheduled','running','completed','failed','cancelled')),
  last_run_at        TEXT,
  result_summary     TEXT NOT NULL DEFAULT '',
  evidence_screenshot TEXT NOT NULL DEFAULT '',
  version            INTEGER NOT NULL DEFAULT 1,
  run_owner          INTEGER NOT NULL DEFAULT 0,
  review_required    INTEGER NOT NULL DEFAULT 0,
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ops_cal_sched ON ops_calendar_tasks(domain, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_ops_cal_status ON ops_calendar_tasks(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_ops_cal_profile ON ops_calendar_tasks(profile_id);

CREATE TABLE IF NOT EXISTS social_account_snapshots (
  id               TEXT PRIMARY KEY,
  profile_id       TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  platform         TEXT NOT NULL DEFAULT '',
  handle           TEXT NOT NULL DEFAULT '',
  followers        INTEGER NOT NULL DEFAULT 0,
  followers_delta  INTEGER NOT NULL DEFAULT 0,
  following        INTEGER NOT NULL DEFAULT 0,
  posts_count      INTEGER NOT NULL DEFAULT 0,
  views_7d         INTEGER NOT NULL DEFAULT 0,
  likes_7d         INTEGER NOT NULL DEFAULT 0,
  comments_7d      INTEGER NOT NULL DEFAULT 0,
  shares_7d        INTEGER NOT NULL DEFAULT 0,
  engagement_rate  REAL NOT NULL DEFAULT 0.0,
  zero_view_streak INTEGER NOT NULL DEFAULT 0,
  health_status    TEXT NOT NULL DEFAULT 'healthy'
                     CHECK (health_status IN ('healthy','warning','shadowban_risk','auth_expired','proxy_issue')),
  health_notes     TEXT NOT NULL DEFAULT '[]',
  source           TEXT NOT NULL DEFAULT 'auto',
  captured_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_snap_prof ON social_account_snapshots(profile_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS social_competitors (
  id                 TEXT PRIMARY KEY,
  platform           TEXT NOT NULL,
  handle             TEXT NOT NULL,
  display_name       TEXT NOT NULL DEFAULT '',
  profile_url        TEXT NOT NULL DEFAULT '',
  scout_profile_id   TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  category           TEXT NOT NULL DEFAULT '',
  followers          INTEGER NOT NULL DEFAULT 0,
  followers_delta    INTEGER NOT NULL DEFAULT 0,
  posts_per_week     REAL NOT NULL DEFAULT 0.0,
  avg_views          INTEGER NOT NULL DEFAULT 0,
  engagement_rate    REAL NOT NULL DEFAULT 0.0,
  viral_alert        INTEGER NOT NULL DEFAULT 0 CHECK (viral_alert IN (0,1)),
  latest_viral_title TEXT NOT NULL DEFAULT '',
  latest_viral_views INTEGER NOT NULL DEFAULT 0,
  latest_viral_url   TEXT NOT NULL DEFAULT '',
  last_checked_at    TEXT,
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_comp_plat ON social_competitors(platform, viral_alert DESC);

CREATE TABLE IF NOT EXISTS social_signals (
  id                 TEXT PRIMARY KEY,
  platform           TEXT NOT NULL,
  profile_id         TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  signal_type        TEXT NOT NULL DEFAULT 'lead'
                       CHECK (signal_type IN ('lead','mention','comment','competitor_viral','negative_alert')),
  sentiment          TEXT NOT NULL DEFAULT 'positive'
                       CHECK (sentiment IN ('high_intent','positive','neutral','negative')),
  author_handle      TEXT NOT NULL DEFAULT '',
  keyword_matched    TEXT NOT NULL DEFAULT '',
  content            TEXT NOT NULL,
  source_url         TEXT NOT NULL DEFAULT '',
  ai_suggested_reply TEXT NOT NULL DEFAULT '',
  status             TEXT NOT NULL DEFAULT 'unread'
                       CHECK (status IN ('unread','replied','followed_up','archived')),
  captured_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_social_sig_status ON social_signals(status, captured_at DESC);

CREATE TABLE IF NOT EXISTS social_warmup_plans (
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
);

CREATE INDEX IF NOT EXISTS idx_social_warmup_status ON social_warmup_plans(status, stage);
CREATE INDEX IF NOT EXISTS idx_social_warmup_profile ON social_warmup_plans(profile_id, template_key);

CREATE TABLE IF NOT EXISTS social_warmup_templates (
  key              TEXT PRIMARY KEY,
  label            TEXT NOT NULL,
  platform         TEXT NOT NULL DEFAULT 'Web',
  icon             TEXT NOT NULL DEFAULT 'custom',
  summary          TEXT NOT NULL DEFAULT '',
  target_urls      TEXT NOT NULL DEFAULT '[]',
  default_keywords TEXT NOT NULL DEFAULT '',
  total_days       INTEGER NOT NULL DEFAULT 7,
  cold_start_days  INTEGER NOT NULL DEFAULT 3,
  default_minutes  INTEGER NOT NULL DEFAULT 10,
  scroll_steps     INTEGER NOT NULL DEFAULT 3,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scraper_jobs (
  id                   TEXT PRIMARY KEY,
  name                 TEXT NOT NULL,
  template_key         TEXT NOT NULL DEFAULT 'kol_contact',
  schema_fields        TEXT NOT NULL DEFAULT '[]',
  target_urls          TEXT NOT NULL DEFAULT '[]',
  pool_profile_ids     TEXT NOT NULL DEFAULT '[]',
  max_parallel_windows INTEGER NOT NULL DEFAULT 2,
  rotate_every_n_urls  INTEGER NOT NULL DEFAULT 10,
  scroll_rounds        INTEGER NOT NULL DEFAULT 2,
  swap_out_after       INTEGER NOT NULL DEFAULT 1 CHECK (swap_out_after IN (0,1)),
  webhook_url          TEXT NOT NULL DEFAULT '',
  options_json         TEXT NOT NULL DEFAULT '{}',
  status               TEXT NOT NULL DEFAULT 'ready'
                         CHECK (status IN ('ready','running','paused_cooldown','completed','failed')),
  progress_done        INTEGER NOT NULL DEFAULT 0,
  progress_total       INTEGER NOT NULL DEFAULT 0,
  cooldown_reason      TEXT NOT NULL DEFAULT '',
  last_run_at          TEXT,
  created_at           TEXT NOT NULL,
  updated_at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scraper_jobs_status ON scraper_jobs(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS scraper_records (
  id                 TEXT PRIMARY KEY,
  job_id             TEXT NOT NULL REFERENCES scraper_jobs(id) ON DELETE CASCADE,
  source_url         TEXT NOT NULL,
  profile_id         TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  data_json          TEXT NOT NULL DEFAULT '{}',
  exported_to_social INTEGER NOT NULL DEFAULT 0 CHECK (exported_to_social IN (0,1)),
  captured_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scraper_rec_job ON scraper_records(job_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS ecommerce_stores (
  id                  TEXT PRIMARY KEY,
  profile_id          TEXT NOT NULL UNIQUE REFERENCES profiles(id) ON DELETE CASCADE,
  platform            TEXT NOT NULL DEFAULT 'TikTok Shop',
  store_name          TEXT NOT NULL,
  seller_url          TEXT NOT NULL DEFAULT '',
  region              TEXT NOT NULL DEFAULT 'US',
  account_health_score REAL NOT NULL DEFAULT 100.0,
  health_status       TEXT NOT NULL DEFAULT 'healthy'
                        CHECK (health_status IN ('healthy','ip_conflict','risk_warning','urgent_action')),
  orders_today        INTEGER NOT NULL DEFAULT 0,
  gmv_today           REAL NOT NULL DEFAULT 0.0,
  pending_payout      REAL NOT NULL DEFAULT 0.0,
  return_rate         REAL NOT NULL DEFAULT 0.0,
  acos                REAL NOT NULL DEFAULT 0.0,
  unshipped_urgent    INTEGER NOT NULL DEFAULT 0,
  low_stock_skus      INTEGER NOT NULL DEFAULT 0,
  negative_reviews_7d INTEGER NOT NULL DEFAULT 0,
  unread_tickets      INTEGER NOT NULL DEFAULT 0,
  guard_notes         TEXT NOT NULL DEFAULT '[]',
  last_patrol_at      TEXT,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ecom_stores_plat ON ecommerce_stores(platform, health_status);

CREATE TABLE IF NOT EXISTS ecommerce_listing_monitors (
  id               TEXT PRIMARY KEY,
  platform         TEXT NOT NULL DEFAULT 'Amazon',
  sku_or_asin      TEXT NOT NULL,
  product_title    TEXT NOT NULL,
  product_url      TEXT NOT NULL DEFAULT '',
  scout_profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  our_price        REAL NOT NULL DEFAULT 0.0,
  buybox_price     REAL NOT NULL DEFAULT 0.0,
  seller_count     INTEGER NOT NULL DEFAULT 1,
  hijack_alert     INTEGER NOT NULL DEFAULT 0 CHECK (hijack_alert IN (0,1)),
  hijacker_names   TEXT NOT NULL DEFAULT '',
  bsr_rank         INTEGER NOT NULL DEFAULT 0,
  rating           REAL NOT NULL DEFAULT 5.0,
  review_count     INTEGER NOT NULL DEFAULT 0,
  last_checked_at  TEXT,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ecom_listings_alert ON ecommerce_listing_monitors(hijack_alert DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS ecommerce_profit_models (
  id                  TEXT PRIMARY KEY,
  sku_name            TEXT NOT NULL,
  platform            TEXT NOT NULL DEFAULT 'Amazon',
  currency            TEXT NOT NULL DEFAULT 'USD',
  fx_rate             REAL NOT NULL DEFAULT 7.20,
  sale_price          REAL NOT NULL DEFAULT 0.0,
  cogs_cny            REAL NOT NULL DEFAULT 0.0,
  first_leg_cny       REAL NOT NULL DEFAULT 0.0,
  fulfillment_fee     REAL NOT NULL DEFAULT 0.0,
  platform_fee_pct    REAL NOT NULL DEFAULT 15.0,
  affiliate_or_ad_pct REAL NOT NULL DEFAULT 12.0,
  return_rate_pct     REAL NOT NULL DEFAULT 4.0,
  other_cost          REAL NOT NULL DEFAULT 0.0,
  net_profit_usd      REAL NOT NULL DEFAULT 0.0,
  margin_pct          REAL NOT NULL DEFAULT 0.0,
  roi_pct             REAL NOT NULL DEFAULT 0.0,
  breakeven_price     REAL NOT NULL DEFAULT 0.0,
  breakeven_roas      REAL NOT NULL DEFAULT 0.0,
  stage               TEXT NOT NULL DEFAULT 'evaluating'
                        CHECK (stage IN ('evaluating','sampling','launched','dropped')),
  notes               TEXT NOT NULL DEFAULT '',
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ecom_profit_stage ON ecommerce_profit_models(stage, updated_at DESC);

CREATE TABLE IF NOT EXISTS ecommerce_voc_tickets (
  id              TEXT PRIMARY KEY,
  profile_id      TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  store_name      TEXT NOT NULL DEFAULT '',
  platform        TEXT NOT NULL DEFAULT 'Amazon',
  ticket_type     TEXT NOT NULL DEFAULT 'negative_review'
                    CHECK (ticket_type IN ('negative_review','buyer_message','return_dispute','policy_warning')),
  severity        TEXT NOT NULL DEFAULT 'high'
                    CHECK (severity IN ('urgent_sla','high','normal')),
  order_or_asin   TEXT NOT NULL DEFAULT '',
  buyer_handle    TEXT NOT NULL DEFAULT '',
  rating          INTEGER NOT NULL DEFAULT 1,
  content         TEXT NOT NULL,
  compliant_reply TEXT NOT NULL DEFAULT '',
  sla_due_at      TEXT,
  status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','replied','resolved')),
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ecom_voc_status ON ecommerce_voc_tickets(status, severity, created_at DESC);

CREATE TABLE IF NOT EXISTS ecommerce_affiliate_seeds (
  id                 TEXT PRIMARY KEY,
  store_profile_id   TEXT REFERENCES profiles(id) ON DELETE SET NULL,
  platform           TEXT NOT NULL DEFAULT 'TikTok Shop',
  creator_handle     TEXT NOT NULL,
  product_sku        TEXT NOT NULL,
  commission_pct     REAL NOT NULL DEFAULT 15.0,
  sample_tracking_no TEXT NOT NULL DEFAULT '',
  stage              TEXT NOT NULL DEFAULT 'outreach'
                       CHECK (stage IN ('outreach','shipped','delivered','posted','converting')),
  video_url          TEXT NOT NULL DEFAULT '',
  orders_driven      INTEGER NOT NULL DEFAULT 0,
  gmv_driven         REAL NOT NULL DEFAULT 0.0,
  notes              TEXT NOT NULL DEFAULT '',
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ecom_aff_stage ON ecommerce_affiliate_seeds(stage, updated_at DESC);

CREATE TABLE IF NOT EXISTS sms_inbox_messages (
  id          TEXT PRIMARY KEY,
  phone       TEXT NOT NULL,
  phone_norm  TEXT NOT NULL,
  sender      TEXT NOT NULL DEFAULT '',
  body        TEXT NOT NULL,
  code        TEXT NOT NULL DEFAULT '',
  source      TEXT NOT NULL DEFAULT 'webhook',
  received_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sms_inbox_phone ON sms_inbox_messages(phone_norm, received_at DESC);
"""



PRE_MIGRATE_BACKUP_KEEP = 5


class DatabaseCorruptionError(RuntimeError):
    """Raised when SQLite integrity_check fails on an existing database at startup."""

    def __init__(self, db_path: str, detail: str, healthy_backups: list[str] | None = None):
        self.db_path = db_path
        self.detail = detail
        self.healthy_backups = list(healthy_backups or [])
        if self.healthy_backups:
            msg = (
                f"检测到数据库损坏（{db_path}）：{detail}。"
                f"已阻止覆盖历史备份。可从最近完好备份恢复：{self.healthy_backups[0]}"
                f"（共 {len(self.healthy_backups)} 份完好备份）"
            )
        else:
            msg = (
                f"检测到数据库损坏（{db_path}）：{detail}。"
                "当前未找到可用的自动预迁移备份，请通过「备份与恢复」从最近归档恢复。"
            )
        super().__init__(msg)


_log = logging.getLogger(__name__)
_MIGRATION_REVISION = "2026-12-30-per-proxy-preproxy"
_SCHEMA_SIGNATURE_KEY = "_db_schema_signature"


class DatabaseBackupError(RuntimeError):
    """Raised when a required pre-migration SQLite backup cannot be created or verified."""

    def __init__(self, db_path: str, detail: str, healthy_backups: list[str] | None = None):
        self.db_path = db_path
        self.detail = detail
        self.healthy_backups = list(healthy_backups or [])
        msg = f"数据库升级前无法创建有效恢复点（{db_path}）：{detail}。已中止迁移，原数据库未被修改。"
        super().__init__(msg)

