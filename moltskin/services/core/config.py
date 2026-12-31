"""Moltskin 配置与路径。"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path, PureWindowsPath
import stat
import sys
from typing import Literal, get_args
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from platformdirs import user_data_dir

# moltskin/services/core/config.py -> 项目根目录（源码检出）或 site-packages（pip 安装）
ROOT = Path(__file__).resolve().parents[3]


def _default_data_dir() -> Path:
    explicit = os.environ.get("MOLTSKIN_DATA_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    # Keep repo-local data/ for source checkouts & desktop app bundles; use OS user data dir for pip installs.
    if (ROOT / "run.py").is_file() or (ROOT / ".git").exists():
        return ROOT / "data"
    return Path(user_data_dir("Moltskin", appauthor=False))


DATA_DIR = _default_data_dir()
DB_PATH = DATA_DIR / "moltskin.db"
PROFILES_DIR = DATA_DIR / "profiles"
RUN_DIR = DATA_DIR / "run"
LOG_DIR = DATA_DIR / "logs"
SELFTEST_DIR = DATA_DIR / "selftest"
TOKEN_PATH = DATA_DIR / "api.token"
WEB_DIR = ROOT / "web"

HOST = "127.0.0.1"
PORT = int(os.environ.get("MOLTSKIN_PORT", "8765"))
MANAGER_URL = os.environ.get("MOLTSKIN_MANAGER_URL", f"http://127.0.0.1:{PORT}")

CHROMIUM_JS_HEAP_LIMITS = (256, 512, 1024)
CHROMIUM_RENDERER_LIMITS = (2, 4, 8)
CHROMIUM_HARDWARE_CONCURRENCY_VALUES = (4, 6, 8, 10, 11, 12, 14, 16, 18)
CHROMIUM_DEVICE_MEMORY_VALUES = (2, 4, 8)
CHROMIUM_WEBRTC_POLICIES = ("standard", "proxy", "forward", "local", "disabled")
CHROMIUM_DO_NOT_TRACK_VALUES = ("default", "on", "off")
CHROMIUM_GPU_MODES = ("default", "enabled", "disabled")
MAX_UA_VERSION_POOL_ITEMS = 32
PreviewPlatform = Literal["Windows", "macOS", "Linux"]
PreviewArchitecture = Literal["arm64", "x86_64"]
PREVIEW_PLATFORMS = get_args(PreviewPlatform)
PREVIEW_ARCHITECTURES = get_args(PreviewArchitecture)
CHROMIUM_BROWSER_LANGUAGES = (
    "zh-CN", "zh-TW", "en-US", "en-GB", "ja-JP", "ko-KR",
    "de-DE", "fr-FR", "es-ES", "pt-BR", "it-IT", "ru-RU",
    "nl-NL", "pl-PL", "tr-TR", "vi-VN", "th-TH", "id-ID", "ar-SA",
)
CHROMIUM_BROWSER_WINDOW_SIZES = (
    "360x780", "390x844", "393x852", "412x915", "430x932",
    "1024x768", "1152x720", "1200x760", "1240x780",
    "1280x720", "1280x760", "1280x800", "1320x820",
    "1360x840", "1400x860", "1440x840", "1440x900",
    "1520x900", "1600x920", "1680x960", "1720x1000",
    "1920x1080",
)
CHROMIUM_SCREEN_PRESETS = (
    "360x780x24@3",
    "390x844x24@3",
    "393x852x24@3",
    "412x915x24@2.625",
    "430x932x24@3",
    "1280x720x24@1",
    "1280x800x24@1.5",
    "1280x800x24@2",
    "1280x832x24@2",
    "1352x878x24@2",
    "1366x768x24@1",
    "1440x900x24@1",
    "1440x900x24@2",
    "1470x956x24@2",
    "1496x967x24@2",
    "1512x982x24@2",
    "1536x864x24@1.25",
    "1536x960x24@1.25",
    "1600x900x24@1",
    "1680x1050x24@2",
    "1707x960x24@1.5",
    "1710x1112x24@2",
    "1728x1117x24@2",
    "1800x1169x24@2",
    "1920x1080x24@1",
    "1920x1080x24@1.25",
    "1920x1080x24@2",
    "2048x1152x24@1.25",
    "2048x1280x24@2",
    "2304x1296x24@2",
    "2560x1440x24@1",
    "2560x1440x24@1.25",
    "2560x1440x24@2",
    "2560x1600x24@1.5",
    "3008x1692x24@2",
    "3840x2160x24@1.5",
)
# Desktop work areas differ by platform: Windows/Linux taskbar vs. macOS menu
# bar and Dock.
_CHROMIUM_SCREEN_AVAIL_DESKTOP = {
    "1280x720x24@1": "1280x680",
    "1280x800x24@1.5": "1280x760",
    "1280x800x24@2": "1280x760",
    "1280x832x24@2": "1280x792",
    "1352x878x24@2": "1352x838",
    "1366x768x24@1": "1366x728",
    "1440x900x24@1": "1440x860",
    "1440x900x24@2": "1440x860",
    "1470x956x24@2": "1470x916",
    "1496x967x24@2": "1496x927",
    "1512x982x24@2": "1512x942",
    "1536x864x24@1.25": "1536x824",
    "1536x960x24@1.25": "1536x920",
    "1600x900x24@1": "1600x860",
    "1680x1050x24@2": "1680x1010",
    "1707x960x24@1.5": "1707x920",
    "1710x1112x24@2": "1710x1072",
    "1728x1117x24@2": "1728x1077",
    "1800x1169x24@2": "1800x1129",
    "1920x1080x24@1": "1920x1040",
    "1920x1080x24@1.25": "1920x1040",
    "1920x1080x24@2": "1920x1040",
    "2048x1152x24@1.25": "2048x1112",
    "2048x1280x24@2": "2048x1240",
    "2304x1296x24@2": "2304x1256",
    "2560x1440x24@1": "2560x1400",
    "2560x1440x24@1.25": "2560x1400",
    "2560x1440x24@2": "2560x1400",
    "2560x1600x24@1.5": "2560x1560",
    "3008x1692x24@2": "3008x1652",
    "3840x2160x24@1.5": "3840x2120",
}
_CHROMIUM_SCREEN_AVAIL_MACOS = {
    "1280x720x24@1": "1280x640",
    "1280x800x24@1.5": "1280x720",
    "1280x800x24@2": "1280x720",
    "1280x832x24@2": "1280x752",
    "1352x878x24@2": "1352x798",
    "1366x768x24@1": "1366x688",
    "1440x900x24@1": "1440x820",
    "1440x900x24@2": "1440x820",
    "1470x956x24@2": "1470x876",
    "1496x967x24@2": "1496x887",
    "1512x982x24@2": "1512x902",
    "1536x864x24@1.25": "1536x784",
    "1536x960x24@1.25": "1536x880",
    "1600x900x24@1": "1600x820",
    "1680x1050x24@2": "1680x970",
    "1707x960x24@1.5": "1707x880",
    "1710x1112x24@2": "1710x1032",
    "1728x1117x24@2": "1728x1037",
    "1800x1169x24@2": "1800x1089",
    "1920x1080x24@1": "1920x1000",
    "1920x1080x24@1.25": "1920x1000",
    "1920x1080x24@2": "1920x1000",
    "2048x1152x24@1.25": "2048x1072",
    "2048x1280x24@2": "2048x1200",
    "2304x1296x24@2": "2304x1216",
    "2560x1440x24@1": "2560x1360",
    "2560x1440x24@1.25": "2560x1360",
    "2560x1440x24@2": "2560x1360",
    "2560x1600x24@1.5": "2560x1520",
    "3008x1692x24@2": "3008x1612",
    "3840x2160x24@1.5": "3840x2080",
}
_CHROMIUM_SCREEN_AVAIL_MOBILE = {
    "360x780x24@3": "360x780",
    "390x844x24@3": "390x844",
    "393x852x24@3": "393x852",
    "412x915x24@2.625": "412x915",
    "430x932x24@3": "430x932",
}
CHROMIUM_SCREEN_AVAIL = {
    "windows": _CHROMIUM_SCREEN_AVAIL_DESKTOP,
    "linux": _CHROMIUM_SCREEN_AVAIL_DESKTOP,
    "macos": _CHROMIUM_SCREEN_AVAIL_MACOS,
    "android": _CHROMIUM_SCREEN_AVAIL_MOBILE,
    "ios": _CHROMIUM_SCREEN_AVAIL_MOBILE,
}
CHROMIUM_PLATFORM_PRESETS = (
    "windows:10.0.0:x86_64",
    "windows:13.0.0:x86_64",
    "windows:14.0.0:x86_64",
    "windows:15.0.0:x86_64",
    "windows:19.0.0:x86_64",
    "windows:10.0.0:arm64",
    "windows:14.0.0:arm64",
    "windows:15.0.0:arm64",
    "windows:19.0.0:arm64",
    "macos:14.5.0:arm64",
    "macos:14.6.0:arm64",
    "macos:14.7.1:arm64",
    "macos:15.1.1:arm64",
    "macos:15.2.0:arm64",
    "macos:15.3.2:arm64",
    "macos:15.4.1:arm64",
    "macos:15.5.0:arm64",
    "macos:26.1.0:arm64",
    "macos:26.2.0:arm64",
    "macos:26.3.0:arm64",
    "macos:26.4.0:arm64",
    "macos:27.0.1:arm64",
    "macos:27.1.0:arm64",
    "macos:27.2.1:arm64",
    "macos:14.6.0:x86_64",
    "macos:15.5.0:x86_64",
    "linux:6.8.0:x86_64",
    "linux:6.8.0:arm64",
    "android:14.0.0:arm64",
    "android:14.0.0:arm64:SM-S921B",
    "android:15.0.0:arm64",
    "android:15.0.0:arm64:Pixel 9",
    "ios:17.6:arm64",
    "ios:18.2:arm64",
)
# label|unmasked vendor|unmasked renderer
CHROMIUM_WEBGL_PRESETS = (
    "Apple M1|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
    "Apple M1 Pro|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)",
    "Apple M1 Max|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Max, Unspecified Version)",
    "Apple M2|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)",
    "Apple M2 Pro|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M2 Pro, Unspecified Version)",
    "Apple M2 Max|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M2 Max, Unspecified Version)",
    "Apple M3|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M3, Unspecified Version)",
    "Apple M3 Pro|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Pro, Unspecified Version)",
    "Apple M3 Max|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Max, Unspecified Version)",
    "Apple M4|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M4, Unspecified Version)",
    "Apple M4 Pro|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M4 Pro, Unspecified Version)",
    "Apple M4 Max|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M4 Max, Unspecified Version)",
    "Apple M5|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M5, Unspecified Version)",
    "Apple M5 Pro|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)",
    "Apple M5 Max|Google Inc. (Apple)|ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Max, Unspecified Version)",
    "Intel UHD 630|Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E9B) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Intel UHD 730|Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 730 (0x00004692) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Intel UHD 770|Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 770 (0x00004680) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Intel Iris Xe|Google Inc. (Intel)|ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x00009A49) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Intel Arc Graphics|Google Inc. (Intel)|ANGLE (Intel, Intel(R) Arc(TM) Graphics (0x00007D55) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce GTX 1650|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 (0x00001F82) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce GTX 1660 SUPER|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER (0x000021C4) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce RTX 2060|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 2060 (0x00001F08) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce RTX 3060|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce RTX 4060|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 (0x00002882) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "NVIDIA GeForce RTX 4070|Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "AMD Radeon RX 6600|Google Inc. (AMD)|ANGLE (AMD, AMD Radeon RX 6600 (0x00000073) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "AMD Radeon 780M|Google Inc. (AMD)|ANGLE (AMD, AMD Radeon 780M Graphics (0x000015BF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "AMD Radeon 780M (1900)|Google Inc. (AMD)|ANGLE (AMD, AMD Radeon 780M Graphics (0x00001900) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "AMD Radeon RX 7600|Google Inc. (AMD)|ANGLE (AMD, AMD Radeon RX 7600 (0x00007480) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Qualcomm Adreno 740|Qualcomm|Adreno (TM) 740",
    "ARM Mali-G715|ARM|Mali-G715",
    "Apple GPU (iOS)|Apple Inc.|Apple GPU",
)
CHROMIUM_BROWSER_TIMEZONES = (
    "Asia/Shanghai", "Asia/Singapore", "Asia/Tokyo", "Asia/Seoul", "Asia/Hong_Kong", "Asia/Taipei",
    "Europe/London", "Europe/Berlin", "Europe/Paris", "Europe/Moscow",
    "America/New_York", "America/Chicago", "America/Los_Angeles", "America/Toronto", "America/Sao_Paulo",
    "Australia/Sydney", "UTC",
)
_IANA_TIMEZONES = frozenset(available_timezones()) | frozenset(CHROMIUM_BROWSER_TIMEZONES)


def valid_browser_timezone(value: str) -> bool:
    return value in _IANA_TIMEZONES

# Docker / server 部署：强制无头、不自动打开管理页
FORCE_HEADLESS = os.environ.get("MOLTSKIN_HEADLESS", "").strip().lower() in ("1", "true", "yes", "on")
OPEN_MANAGER = os.environ.get("MOLTSKIN_OPEN_MANAGER", "1").strip().lower() not in ("0", "false", "no", "off")

# 运行时默认值，可被 settings 表覆盖
DEFAULTS = {
    "max_concurrent": 10,
    "batch_concurrency": 5,
    "launch_timeout_sec": 30,
    "stop_timeout_sec": 8,
    "proxy_check_url": "https://ipinfo.io/json",
    "require_proxy_ok": False,
    "direct_ip_probe_enabled": True,
    "proxy_external_intel_enabled": False,
    "ai_block_external_secret_routes": True,
    "ai_redact_page_secrets": True,
    "ai_protect_default_browser": False,
    "ai_blocked_profile_ids": [],
    "proxy_relay_mode": "auto",
    "proxy_relay_url": "",
    "headless": False,
    "open_manager_on_launch": True,
    "proxy_health_check_minutes": 30,
    "manager_button": True,
    "profile_limit": 200,
    "daily_open_limit": 20000,
    "api_allow_lan": False,
    "agent_mcp_servers": [],
    "port_scan_protection": True,
    "port_scan_allowlist": "",
    "widevine_cdm_mode": "off",
    "widevine_cdm_path": "",
    "memory_governor_enabled": True,
    "idle_hibernate_minutes": 20,
    "auto_swap_on_cap": True,
    "timeslice_concurrency": 3,
    "default_special_workspace": "social",
    "default_browser_profile_id": "",
    "auto_open_default_browser": False,
    "background_resident": sys.platform != "win32",
    "quit_on_last_window_close": True,
    "keep_background_windows_active": False,
    "ui_mode": "light",
    "social_notify_desktop": True,
    "social_notify_on_success": False,
    "social_notify_webhook_url": "",
    "social_missed_grace_minutes": 60,
    "profile_defaults": {
        "language_mode": "auto_ip",
        "browser_language": "",
        "browser_timezone": "",
        "startup_page": "default",
        "startup_urls": [],
        "hardware_mode": "random_auto",
        "chromium_platform": "",
        "chromium_user_agent": "",
        "browser_window_size": "",
        "chromium_screen": "",
        "chromium_webgl": "",
        "webrtc_policy": "standard",
        "geolocation": "standard",
        "local_fonts": "restricted",
        "block_images": False,
        "chromium_mute_audio": False,
        "chromium_canvas_noise": False,
        "chromium_audio_noise": False,
        "show_bookmark_bar": True,
    },
}


def local_dashboard_url() -> str:
    return f"http://127.0.0.1:{PORT}/#/windows"


def validate_chromium_user_agent(value: str) -> str:
    if (not isinstance(value, str) or len(value) > 512 or not value.isascii()
            or not value.isprintable() or value != value.strip()):
        raise ValueError("User-Agent 可留空，或填写最多 512 个可打印 ASCII 字符，首尾不能有空格。")
    return value


def validate_webrtc_public_ip(value: str) -> str:
    """Validate and canonicalize an optional custom IPv4/IPv6 address for WebRTC proxy mode."""
    if not isinstance(value, str):
        raise ValueError("WebRTC 公网 IP 格式无效")
    raw = value.strip()
    if not raw:
        return ""
    try:
        address = ipaddress.ip_address(raw)
        if isinstance(address, ipaddress.IPv6Address) and address.scope_id:
            raise ValueError("scoped address")
        return str(address)
    except ValueError as exc:
        raise ValueError("WebRTC 公网 IP 格式无效") from exc


def normalize_ua_versions(raw: object) -> list[str]:
    """Validate and normalize a list of Chrome major versions for UA randomization."""
    if raw is None:
        return []
    if isinstance(raw, (str, int)):
        items = [p.strip() for p in str(raw).split(",") if p.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        raise ValueError("ua_versions 必须是版本号数组。")
    cleaned: list[str] = []
    seen: set[str] = set()
    for entry in items:
        if isinstance(entry, bool):
            raise ValueError("ua_versions 不能包含布尔值。")
        text = str(entry or "").strip()
        if not text:
            continue
        parts = text.split(".")
        if len(parts) > 4 or not all(p.isdigit() for p in parts):
            raise ValueError(f"无效的 UA 版本号：{text}")
        major_num = int(parts[0])
        if not 80 <= major_num <= 299:
            raise ValueError(f"UA 主版本号超出支持范围（80–299）：{major_num}")
        major = str(major_num)
        if major not in seen:
            seen.add(major)
            cleaned.append(major)
    if len(cleaned) > MAX_UA_VERSION_POOL_ITEMS:
        raise ValueError(f"ua_versions 最多支持 {MAX_UA_VERSION_POOL_ITEMS} 个版本。")
    return cleaned


MAX_STARTUP_URLS = 10


def validate_startup_urls(value: list[str]) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("自定义启动网址必须是列表。")
    cleaned: list[str] = []
    for raw in value:
        if not isinstance(raw, str):
            raise ValueError("启动网址必须是字符串。")
        url = raw.strip()
        if not url:
            continue
        if (len(url) > 1024 or not url.isascii() or not url.isprintable()
                or any(ch.isspace() for ch in url) or url.startswith("-")):
            raise ValueError("启动网址仅支持最长 1024 字符的 HTTP/HTTPS 网址或 about:blank，且不能包含空白字符。")
        if url.lower() == "about:blank":
            cleaned.append("about:blank")
            continue
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("启动网址必须以 http:// 或 https:// 开头并包含有效域名（或使用 about:blank）。")
        cleaned.append(url)
    if len(cleaned) > MAX_STARTUP_URLS:
        raise ValueError(f"自定义启动网址最多支持 {MAX_STARTUP_URLS} 个标签页。")
    return cleaned


def profile_directory(profile_id: str) -> Path:
    """Return a direct child of the data root that can safely hold a profile."""
    if (not isinstance(profile_id, str) or not profile_id or profile_id in (".", "..")
            or "/" in profile_id or "\\" in profile_id or "\x00" in profile_id
            or PureWindowsPath(profile_id).drive):
        raise ValueError("环境 ID 无效")
    path = PROFILES_DIR.resolve() / profile_id
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError("存储位置已有同名文件或环境目录链接")
    return path


def stored_profile_directory(profile_id: str, saved: str | None) -> Path:
    """Check a managed profile's recorded path against the directory assigned to its ID."""
    path = profile_directory(profile_id)
    if not isinstance(saved, str) or Path(saved).absolute() not in (path, (PROFILES_DIR / profile_id).absolute()):
        raise ValueError("环境记录的目录与环境 ID 不匹配")
    return path


def profile_directory_identity(path: Path) -> str:
    """Identify a local profile directory independently of its name and contents."""
    try:
        st = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return ""
    return f"{st.st_dev}:{st.st_ino}:{getattr(st, 'st_birthtime_ns', getattr(st, 'st_birthtime', ''))}"


def ensure_dirs() -> None:
    """Create private runtime directories.

    The database holds proxy credentials and the token unlocks the local API,
    so the data root must not be readable by other local accounts. New
    directories are created with 0700 and existing ones are tightened on
    startup; a directory owned by another account is left untouched.
    """
    for path in (DATA_DIR, PROFILES_DIR, RUN_DIR, LOG_DIR, SELFTEST_DIR):
        # This runs on every SQLite connection. Avoid changing directory
        # metadata on reads while still repairing missing or loosened paths.
        try:
            mode = path.stat().st_mode
            if stat.S_ISDIR(mode) and stat.S_IMODE(mode) == 0o700:
                continue
        except FileNotFoundError:
            pass
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            path.chmod(0o700)
        except OSError:
            pass
