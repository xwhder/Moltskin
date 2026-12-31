"""Locate the Moltskin Chromium build and inspect its native capabilities."""

from __future__ import annotations

from functools import lru_cache
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple


_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2] if _HERE.parent.name == '_chromium' else _HERE.parents[1]

from moltskin._platforms import current as host_platform

CAPABILITY = "moltskin-disable-local-font-access"
MEDIA_CAPTURE_CAPABILITY = "moltskin-block-media-capture"
GEOLOCATION_CAPABILITY = "moltskin-block-geolocation"
GEOLOCATION_SPOOF_CAPABILITY = "moltskin-geolocation"
WEBGL_DEBUG_INFO_CAPABILITY = "moltskin-block-webgl-debug-info"
CANVAS_READBACK_CAPABILITY = "moltskin-block-canvas-readback"
HARDWARE_REPORTING_CAPABILITY = "moltskin-limit-hardware-reporting"
WEBDRIVER_CAPABILITY = "moltskin-hide-webdriver"
CDP_STEALTH_CAPABILITY = "moltskin-cdp-stealth"
RUNTIME_ENABLE_STEALTH_CAPABILITY = "moltskin-runtime-enable-stealth"
SCREEN_METRICS_CAPABILITY = "moltskin-screen-metrics"
SCREEN_AVAIL_CAPABILITY = "moltskin-screen-avail"
PLATFORM_CAPABILITY = "moltskin-platform"
WEBGL_INFO_CAPABILITY = "moltskin-webgl-info"
WEBGL_PARAMS_CAPABILITY = "moltskin-webgl-params"
WEBGL_GPU_FAMILIES_CAPABILITY = "moltskin-webgl-gpu-families"
CANVAS_NOISE_CAPABILITY = "moltskin-canvas-noise"
CLIENT_RECTS_NOISE_CAPABILITY = "moltskin-client-rects-noise"
AUDIO_NOISE_CAPABILITY = "moltskin-audio-noise"
LOCALE_CAPABILITY = "moltskin-locale"
SPEECH_VOICES_CAPABILITY = "moltskin-speech-voices"
SPEECH_FACTORY_ONLY_CAPABILITY = "moltskin-speech-factory-only"
FONT_FILTER_CAPABILITY = "moltskin-font-filter"
FONT_FILTER_PROFILES_CAPABILITY = "moltskin-font-filter-profiles"
CROSS_OS_FONTS_CAPABILITY = "moltskin-cross-os-fonts"
CROSS_OS_FONTS_DIR_SWITCH = "moltskin-cross-os-fonts-dir"
BRAND_CAPABILITY = "moltskin-brand"
WEBGPU_CAPABILITY = "moltskin-webgpu"
WEBGPU_LIMITS_CAPABILITY = "moltskin-webgpu-limits"
WEBRTC_IP_CAPABILITY = "moltskin-webrtc-public-ip"
WEBRTC_IPV6_RELAY_CAPABILITY = "moltskin-webrtc-ipv6-relay"
WEBRTC_NATIVE_STATS_CAPABILITY = "moltskin-webrtc-native-stats"
HARDWARE_PROFILE_CAPABILITY = "moltskin-hardware-profile"
MEDIA_DEVICES_CAPABILITY = "moltskin-media-devices"
DOCK_BADGE_CAPABILITY = "moltskin-dock-badge"
PANEL_WCO_CAPABILITY = "moltskin-panel-wco"
QUIT_ON_LAST_WINDOW_CLOSE_CAPABILITY = "moltskin-quit-on-last-window-close"
PROFILE_BADGE_CAPABILITY = "moltskin-profile-badge"
PORT_SCAN_PROTECTION_CAPABILITY = "moltskin-port-scan-protection"
MOBILE_CAPABILITY = "moltskin-mobile"
WIDEVINE_CDM_PATH_CAPABILITY = "moltskin-widevine-cdm-path"
CANVAS_READBACK_SWITCH = CANVAS_READBACK_CAPABILITY
DESKTOP_CAPABILITIES = frozenset({CAPABILITY, MEDIA_CAPTURE_CAPABILITY, GEOLOCATION_CAPABILITY, GEOLOCATION_SPOOF_CAPABILITY,
                                  WEBGL_DEBUG_INFO_CAPABILITY, CANVAS_READBACK_CAPABILITY, HARDWARE_REPORTING_CAPABILITY,
                                  WEBDRIVER_CAPABILITY, CDP_STEALTH_CAPABILITY, SCREEN_METRICS_CAPABILITY, SCREEN_AVAIL_CAPABILITY, PLATFORM_CAPABILITY,
                                  WEBGL_INFO_CAPABILITY, WEBGL_PARAMS_CAPABILITY, CANVAS_NOISE_CAPABILITY, CLIENT_RECTS_NOISE_CAPABILITY, AUDIO_NOISE_CAPABILITY, LOCALE_CAPABILITY,
                                  SPEECH_VOICES_CAPABILITY, FONT_FILTER_CAPABILITY, BRAND_CAPABILITY, WEBGPU_CAPABILITY, WEBRTC_IP_CAPABILITY,
                                  HARDWARE_PROFILE_CAPABILITY, WEBRTC_IPV6_RELAY_CAPABILITY, PORT_SCAN_PROTECTION_CAPABILITY, MOBILE_CAPABILITY,
                                  "moltskin-panel", "moltskin-toolbar"})


def default_binary() -> Path:
    return host_platform.default_chromium_binary()


def resolve_cross_os_fonts_dir(binary: Path | None = None) -> Path | None:
    """Locate the bundled SIL OFL cross-OS substitute fonts directory for a Chromium binary.

    On macOS, returns only bundle-internal paths (`<App>.app/Contents/Resources/cross_os_fonts`)
    so the renderer stays strictly within its standard `bundle-path` sandbox allowlist.
    """
    candidates: list[Path] = []
    if binary is not None:
        resolved = Path(binary).expanduser()
        if resolved.suffix == ".app":
            candidates.append(resolved / "Contents" / "Resources" / "cross_os_fonts")
        elif (
            len(resolved.parts) >= 4
            and resolved.parent.name == "MacOS"
            and resolved.parent.parent.name == "Contents"
            and resolved.parent.parent.parent.suffix == ".app"
        ):
            candidates.append(resolved.parent.parent / "Resources" / "cross_os_fonts")
        else:
            candidates.append(resolved.parent / "cross_os_fonts")
    if host_platform.family != "macos":
        candidates.append(_ROOT / "chromium" / "cross_os_fonts")
    for cand in candidates:
        if (cand / "windows" / "selawik-regular.ttf").is_file():
            return cand
    return None


def probe_capabilities(path: Path) -> tuple[Path, str, frozenset[str]]:
    path = host_platform.resolve_chromium_binary(path.expanduser().resolve())
    result = subprocess.run(
        [path, "--version", "--moltskin-capabilities"], capture_output=True,
        timeout=15, check=True, text=True, errors="replace",
    )
    lines = result.stdout.splitlines()
    capabilities = frozenset(lines[1:])
    if CAPABILITY not in capabilities:
        raise ValueError(f"this binary does not report the Moltskin Local Font Access capability: {path}")
    version = re.search(r"\b\d+(?:\.\d+){3}\b", lines[0])
    return path, version.group() if version else lines[0].strip(), capabilities


VERSION_PATTERN = r"[0-9]{1,9}(?:\.[0-9]{1,9}){3}"


class InstalledBuild(NamedTuple):
    binary: Path
    version: str
    capabilities: frozenset[str]


def _probe_build(path: Path) -> InstalledBuild:
    build = InstalledBuild(*probe_capabilities(path))
    if not re.fullmatch(VERSION_PATTERN, build.version):
        raise ValueError("开发包没有报告有效的 Chromium 版本号")
    return build


@lru_cache(maxsize=16)
def _cached_build(binary: Path, stamp: tuple[tuple[int, ...], ...]) -> InstalledBuild:
    # Only successful, version-validated results are retained. Explicit probes
    # (install verification and diagnostics) always run against the actual file.
    return _probe_build(binary)


def _read_build(path: Path) -> InstalledBuild:
    binary = host_platform.resolve_chromium_binary(path.expanduser().resolve())
    try:
        # Wrapper scripts can dispatch to a different build based on the
        # environment even when the script itself hasn't changed.
        with binary.open("rb") as stream:
            dynamic = stream.read(2) == b"#!" or binary.suffix.lower() in (".cmd", ".bat")
        # Chromium creates temporary hard links to its executable on macOS.
        # They change ctime on every launch without changing the executable.
        stamp = tuple(
            (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns)
            for s in (part.stat() for part in host_platform.chromium_build_files(binary))
        )
    except OSError:
        return _probe_build(binary)
    if dynamic:
        return _probe_build(binary)
    return _cached_build(binary, stamp)


def build_catalog() -> tuple[dict[str, InstalledBuild], str | None, str | None]:
    """Discover the default and explicitly registered, host-managed packages only."""
    builds: dict[str, InstalledBuild] = {}
    default = None
    problem = None
    if not host_platform.supports_chromium:
        return builds, default, host_platform.unsupported_chromium_message
    try:
        build = _read_build(default_binary())
        default = build.version
        builds[default] = build
    except FileNotFoundError:
        problem = "未找到默认 Moltskin Chromium，可通过 MOLTSKIN_CHROMIUM_BINARY 指定开发包。"
    except ValueError:
        problem = "默认 Chromium 未报告有效的 Moltskin 补丁或版本号。"
    except (OSError, subprocess.SubprocessError):
        problem = "无法执行默认 Moltskin Chromium，请检查开发包路径和执行权限。"

    scan_roots: list[Path] = []
    directory = os.environ.get("MOLTSKIN_CHROMIUM_BUILDS_DIR")
    if directory:
        scan_roots.append(Path(directory).expanduser().resolve())
    try:
        from moltskin.services.core import config as _core_config

        managed_kernels = (_core_config.DATA_DIR / "kernels").resolve()
        if managed_kernels.is_dir() and managed_kernels not in scan_roots:
            scan_roots.append(managed_kernels)
    except Exception:  # noqa: BLE001
        pass

    glob_pattern = host_platform.chromium_catalog_glob()
    extra_globs = [glob_pattern, f"*/{glob_pattern}"]
    if getattr(host_platform, "family", "") == "macos":
        extra_globs.extend([
            "*/Moltskin Browser.app/Contents/MacOS/Chromium",
            "Moltskin Browser.app/Contents/MacOS/Chromium",
            "Chromium.app/Contents/MacOS/Chromium",
        ])
    elif getattr(host_platform, "family", "") == "windows":
        extra_globs.extend(["*/*/chrome.exe", "chrome.exe"])
    else:
        extra_globs.extend(["*/*/chrome", "chrome"])
    for root in scan_roots:
        if not root.is_dir():
            continue
        candidates: list[Path] = []
        for pat in extra_globs:
            candidates.extend(root.glob(pat))
        for candidate in sorted(set(candidates)):
            try:
                rel_parts = candidate.relative_to(root).parts
                if any(part.startswith((".staging-", ".backup-")) for part in rel_parts):
                    continue
                binary = candidate.resolve(strict=True)
                if not binary.is_relative_to(root) or not binary.is_file():
                    continue
                build = _read_build(binary)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
                continue
            builds.setdefault(build.version, build)
    return builds, default, problem


def _pick_managed_default(builds: dict[str, InstalledBuild]) -> InstalledBuild | None:
    if not builds:
        return None
    preferred = ""
    upstream_file = Path(__file__).resolve().parent / "upstream.json"
    if upstream_file.is_file():
        try:
            import json as _json

            preferred = str(_json.loads(upstream_file.read_text(encoding="utf-8")).get("version") or "").strip()
        except Exception:  # noqa: BLE001
            preferred = ""
    if preferred and preferred in builds:
        return builds[preferred]
    newest = max(builds, key=lambda v: tuple(int(p) for p in v.split(".")))
    return builds[newest]


def resolve_build(version: str) -> InstalledBuild:
    if not version:
        try:
            return _read_build(default_binary())
        except FileNotFoundError:
            builds, default, _ = build_catalog()
            if default and default in builds:
                return builds[default]
            fallback = _pick_managed_default(builds)
            if fallback is not None:
                return fallback
            raise
    builds, _, _ = build_catalog()
    if version not in builds:
        raise ValueError(f"本机未安装所选 Chromium {version}，请安装该版本或重新选择内核。")
    return builds[version]


def resolve_executable(explicit: Path | str | None = None) -> Path:
    """Resolve an explicit --binary path, or fall back from default_binary() to managed data/kernels/."""
    if explicit:
        path = host_platform.resolve_chromium_binary(Path(explicit).expanduser().resolve())
        if not path.is_file():
            raise FileNotFoundError(f"Moltskin Chromium binary not found: {path}")
        return path
    try:
        return resolve_build("").binary.resolve()
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            "Could not locate Moltskin Chromium binary. "
            "Run `moltskin install`, set MOLTSKIN_CHROMIUM_BINARY, or pass --binary."
        ) from exc


def check_access_policies(capabilities: frozenset[str], media_capture: str, geolocation: str,
                          webgl_debug_info: str = "standard", canvas_readback: str = "standard",
                          hardware_reporting: str = "standard", webrtc_policy: str = "standard") -> None:
    if media_capture == "blocked" and MEDIA_CAPTURE_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {MEDIA_CAPTURE_CAPABILITY} 补丁，请更新内核以阻止摄像头与麦克风访问")
    if geolocation == "blocked" and GEOLOCATION_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {GEOLOCATION_CAPABILITY} 补丁，请更新内核以阻止地理位置访问")
    if geolocation in ("auto", "custom") and GEOLOCATION_SPOOF_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {GEOLOCATION_SPOOF_CAPABILITY} 补丁，请更新内核以使用地理位置拟真")
    if webrtc_policy == "proxy" and WEBRTC_IP_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {WEBRTC_IP_CAPABILITY} 补丁，请更新内核以使用 WebRTC 公网 IP 替换")
    if webgl_debug_info == "blocked" and WEBGL_DEBUG_INFO_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {WEBGL_DEBUG_INFO_CAPABILITY} 补丁，请更新内核以限制 WebGL 显卡信息")
    if canvas_readback == "blocked" and CANVAS_READBACK_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {CANVAS_READBACK_CAPABILITY} 补丁，请更新内核以限制 Canvas 2D 读取")
    if hardware_reporting == "limited" and HARDWARE_REPORTING_CAPABILITY not in capabilities:
        raise ValueError(f"当前内核缺少 {HARDWARE_REPORTING_CAPABILITY} 补丁，请更新内核以限制硬件信息")


def probe(path: Path, *, capability: str = CAPABILITY) -> tuple[Path, str]:
    path, version, capabilities = probe_capabilities(path)
    if capability not in capabilities:
        raise ValueError(f"this binary does not report the {capability} capability: {path}")
    return path, version


def chromium_owns_directory(user_data: Path) -> bool:
    return host_platform.chromium_owns_directory(user_data)


def cleanup_stale_chromium_lock(user_data: Path) -> bool:
    return host_platform.cleanup_stale_chromium_lock(user_data)
