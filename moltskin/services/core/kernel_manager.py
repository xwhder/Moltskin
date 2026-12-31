"""Multi-version Moltskin Chromium kernel catalog, verified download/install & uninstall manager."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import tarfile
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from moltskin._chromium import native as chromium_native
from moltskin._platforms import current as host_platform, locks as platform_locks

from . import config, db

REPO_ROOT = Path(__file__).resolve().parents[3]
_PACKAGED_CATALOG = Path(__file__).resolve().parents[2] / "_chromium" / "kernels_catalog.json"
BUNDLED_CATALOG_PATH = _PACKAGED_CATALOG if _PACKAGED_CATALOG.is_file() else (REPO_ROOT / "chromium" / "kernels_catalog.json")
VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){3}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety ceiling
MAX_ARCHIVE_MEMBERS = 50_000                  # Archive entry count ceiling
_ZIP_CHUNK_BYTES = 256 * 1024                 # 256 KiB streaming zip copy buffer
MAX_DOWNLOAD_BYTES = 1 * 1024 * 1024 * 1024   # 1 GiB download ceiling
MAX_DOWNLOAD_REDIRECTS = 5

_OFFICIAL_KERNEL_EXACT_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})
_OFFICIAL_KERNEL_HOST_SUFFIXES = (
    ".githubusercontent.com",
)
_BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
})
_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".home.arpa",
)
_PRIVATE_DNS_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fc00::/7"),
)


class KernelError(ValueError):
    """Raised on invalid kernel operation or verification failure."""


_LOCK = threading.Lock()
_INSTALL_TASKS: dict[str, dict[str, Any]] = {}


def kernels_dir() -> Path:
    return (config.DATA_DIR / "kernels").resolve()


def platform_key() -> str:
    fam = getattr(host_platform, "family", "")
    arch = host_platform.host_arch()
    if fam == "macos":
        return "macos_arm64" if arch == "arm64" else "macos_x64"
    if fam == "windows":
        return "windows_x64"
    return "linux_x86_64"


def _dir_size_mb(path: Path) -> float:
    total = 0
    if not path.exists():
        return 0.0
    if path.is_file():
        return round(path.stat().st_size / (1024 * 1024), 1)
    for root, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += (Path(root) / fn).stat().st_size
            except OSError:
                pass
    return round(total / (1024 * 1024), 1)


def load_catalog() -> list[dict[str, Any]]:
    """Load bundled kernel catalog (optionally overridden by MOLTSKIN_KERNELS_CATALOG_PATH)."""
    override = os.environ.get("MOLTSKIN_KERNELS_CATALOG_PATH", "").strip()
    path = Path(override) if override else BUNDLED_CATALOG_PATH
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("kernels") or []
    return [dict(item) for item in items if isinstance(item, dict) and item.get("version")]


def _profile_usage_by_version(*, strict: bool = False) -> dict[str, dict[str, int]]:
    usage: dict[str, dict[str, int]] = {}
    try:
        with db.session() as conn:
            rows = conn.execute(
                "SELECT COALESCE(chromium_version, '') AS ver, status FROM profiles"
            ).fetchall()
        for r in rows:
            ver = str(r["ver"] or "").strip()
            if not ver:
                continue
            slot = usage.setdefault(ver, {"profiles": 0, "running": 0})
            slot["profiles"] += 1
            if r["status"] == "running":
                slot["running"] += 1
    except Exception as exc:  # noqa: BLE001
        if strict:
            raise KernelError(f"无法确认内核占用状态（数据库查询失败）：{exc}") from exc
    return usage


def list_kernels() -> dict[str, Any]:
    """Return merged view of installed builds, downloadable catalog entries, and active tasks."""
    builds, default_ver, problem = chromium_native.build_catalog()
    pkey = platform_key()
    kdir = kernels_dir()
    usage = _profile_usage_by_version()
    catalog = load_catalog()

    with _LOCK:
        tasks_snapshot = {k: dict(v) for k, v in _INSTALL_TASKS.items()}

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in catalog:
        ver = str(item["version"])
        seen.add(ver)
        dl_meta = (item.get("downloads") or {}).get(pkey) or {}
        dl_url = str(dl_meta.get("url") or "").strip()
        dl_sha = str(dl_meta.get("sha256") or "").strip().lower()
        dl_size_mb = float(dl_meta.get("size_mb") or 0)

        installed_build = builds.get(ver)
        managed_path = kdir / ver
        is_managed = managed_path.is_dir() and installed_build is not None
        is_default = ver == default_ver
        task = tasks_snapshot.get(ver)

        entries.append(
            {
                "version": ver,
                "major": int(item.get("major") or int(ver.split(".")[0])),
                "channel": str(item.get("channel") or "stable"),
                "channel_label": str(item.get("channel_label") or "Stable"),
                "channel_label_zh": str(item.get("channel_label_zh") or "稳定版"),
                "commit": str(item.get("commit") or ""),
                "patch_rev": str(item.get("patch_rev") or ""),
                "recommended": bool(item.get("recommended", False)),
                "legacy": bool(item.get("legacy", False)),
                "legacy_notice": str(item.get("legacy_notice") or ""),
                "legacy_notice_zh": str(item.get("legacy_notice_zh") or ""),
                "description": str(item.get("description") or ""),
                "description_zh": str(item.get("description_zh") or ""),
                "installed": installed_build is not None,
                "is_default": is_default,
                "can_uninstall": is_managed and not is_default,
                "binary_path": str(installed_build.binary) if installed_build else "",
                "capabilities_count": len(installed_build.capabilities) if installed_build else 0,
                "installed_size_mb": _dir_size_mb(managed_path) if is_managed else 0.0,
                "download_available": bool(dl_url and SHA256_RE.fullmatch(dl_sha)),
                "download_url": dl_url,
                "download_sha256": dl_sha,
                "download_size_mb": dl_size_mb,
                "profiles_count": usage.get(ver, {}).get("profiles", 0),
                "running_count": usage.get(ver, {}).get("running", 0),
                "task": task,
            }
        )

    # Also surface any custom/local installed builds not listed in the curated catalog
    for ver, build in sorted(builds.items(), reverse=True):
        if ver in seen:
            continue
        managed_path = kdir / ver
        is_managed = managed_path.is_dir()
        is_default = ver == default_ver
        entries.append(
            {
                "version": ver,
                "major": int(ver.split(".")[0]),
                "channel": "custom",
                "channel_label": "Local / Custom",
                "channel_label_zh": "本地自编译内核",
                "commit": "",
                "patch_rev": "",
                "recommended": is_default,
                "legacy": False,
                "legacy_notice": "",
                "legacy_notice_zh": "",
                "description": "Detected locally installed Moltskin Chromium build.",
                "description_zh": "本机探测到的已安装 Moltskin Chromium 内核。",
                "installed": True,
                "is_default": is_default,
                "can_uninstall": is_managed and not is_default,
                "binary_path": str(build.binary),
                "capabilities_count": len(build.capabilities),
                "installed_size_mb": _dir_size_mb(managed_path) if is_managed else 0.0,
                "download_available": False,
                "download_url": "",
                "download_sha256": "",
                "download_size_mb": 0.0,
                "profiles_count": usage.get(ver, {}).get("profiles", 0),
                "running_count": usage.get(ver, {}).get("running", 0),
                "task": tasks_snapshot.get(ver),
            }
        )

    return {
        "platform": pkey,
        "default_version": default_ver,
        "kernels_dir": str(kdir),
        "problem": problem,
        "kernels": entries,
    }


# ---------------------------------------------------------------------------
# Safe archive extraction (blocks traversal, absolute paths, symlink escapes)
# ---------------------------------------------------------------------------


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    total_bytes = 0
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        if len(members) > MAX_ARCHIVE_MEMBERS:
            raise KernelError("Kernel archive exceeds maximum allowed entry count")
        for member in members:
            member_path = Path(member.name)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise KernelError(f"Unsafe archive member path blocked: {member.name!r}")
            target = (dest_resolved / member_path).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise KernelError(f"Archive member escapes target directory: {member.name!r}")
            if member.issym() or member.islnk():
                link_target = Path(member.linkname)
                if link_target.is_absolute() or link_target.root:
                    raise KernelError(f"Absolute symlink blocked in kernel archive: {member.name!r} -> {member.linkname!r}")
                resolved_link = (target.parent / link_target).resolve()
                if resolved_link != dest_resolved and dest_resolved not in resolved_link.parents:
                    raise KernelError(f"Symlink escape blocked in kernel archive: {member.name!r}")
            if member.isfile():
                total_bytes += int(member.size or 0)
                if total_bytes > MAX_EXTRACTED_BYTES:
                    raise KernelError("Kernel archive exceeds maximum allowed uncompressed size")
        tf.extractall(dest_resolved, filter="tar")


def _safe_extract_zip(archive_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    total_declared = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_MEMBERS:
            raise KernelError("Kernel archive exceeds maximum allowed entry count")
        validated: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in infos:
            raw_name = info.filename
            if not raw_name or "\x00" in raw_name:
                raise KernelError(f"Unsafe zip entry path blocked: {raw_name!r}")
            if info.flag_bits & 0x1:
                raise KernelError(f"Encrypted zip entry blocked in kernel archive: {raw_name!r}")
            norm_name = raw_name.replace("\\", "/")
            if norm_name.startswith("/") or (len(norm_name) >= 2 and norm_name[1] == ":" and norm_name[0].isalpha()):
                raise KernelError(f"Unsafe zip entry path blocked: {raw_name!r}")
            member_path = Path(norm_name)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise KernelError(f"Unsafe zip entry path blocked: {raw_name!r}")
            target = (dest_resolved / member_path).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise KernelError(f"Zip entry escapes target directory: {raw_name!r}")
            # Block zip symlinks (Unix mode 0120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise KernelError(f"Symlink blocked in zip kernel archive: {raw_name!r}")
            total_declared += max(0, int(info.file_size or 0))
            if total_declared > MAX_EXTRACTED_BYTES:
                raise KernelError("Kernel archive exceeds maximum allowed uncompressed size")
            validated.append((info, target))

        # Stream-extract and count ACTUAL decompressed bytes to defeat spoofed zip headers (CWE-409)
        actual_written = 0
        for info, target in validated:
            if info.is_dir() or info.filename.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            exceeded = False
            try:
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    while True:
                        remaining = MAX_EXTRACTED_BYTES - actual_written
                        chunk = src.read(min(_ZIP_CHUNK_BYTES, remaining + 1))
                        if not chunk:
                            break
                        actual_written += len(chunk)
                        if actual_written > MAX_EXTRACTED_BYTES:
                            exceeded = True
                            break
                        dst.write(chunk)
            except (zipfile.BadZipFile, EOFError) as exc:
                target.unlink(missing_ok=True)
                raise KernelError(f"Corrupt or tampered zip kernel archive: {exc}") from exc
            if exceeded:
                target.unlink(missing_ok=True)
                raise KernelError("Kernel archive exceeds maximum allowed uncompressed size")
            # Preserve executable permission bit on POSIX without allowing setuid/setgid/world-write
            if os.name != "nt":
                unix_perm = (info.external_attr >> 16) & 0o777
                if unix_perm & 0o111:
                    os.chmod(target, unix_perm & 0o755)


def extract_kernel_archive(archive_path: Path, dest_dir: Path) -> None:
    name = archive_path.name.lower()
    if name.endswith(".zip"):
        _safe_extract_zip(archive_path, dest_dir)
    elif name.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar")):
        _safe_extract_tar(archive_path, dest_dir)
    else:
        raise KernelError(f"Unsupported kernel archive format: {archive_path.name}")


def _set_task(version: str, **updates: Any) -> dict[str, Any]:
    with _LOCK:
        cur = _INSTALL_TASKS.setdefault(version, {"version": version, "started_at": time.time()})
        cur.update(updates)
        cur["updated_at"] = time.time()
        return dict(cur)


def _find_extracted_binary(stage_dir: Path) -> Path | None:
    glob_pattern = host_platform.chromium_catalog_glob()
    patterns = [glob_pattern, f"*/{glob_pattern}"]
    if getattr(host_platform, "family", "") == "macos":
        patterns.extend([
            "Moltskin Browser.app/Contents/MacOS/Chromium",
            "*/Moltskin Browser.app/Contents/MacOS/Chromium",
            "Chromium.app/Contents/MacOS/Chromium",
        ])
    elif getattr(host_platform, "family", "") == "windows":
        patterns.extend(["Browser/chrome.exe", "chrome.exe"])
    else:
        patterns.extend(["chrome/chrome", "chrome"])
    for pat in patterns:
        for cand in sorted(stage_dir.glob(pat)):
            if cand.is_file():
                return cand
    return None


def _is_official_kernel_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if h in _OFFICIAL_KERNEL_EXACT_HOSTS:
        return True
    return any(h.endswith(suffix) for suffix in _OFFICIAL_KERNEL_HOST_SUFFIXES)


def _unwrap_ip(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_blocked_resolved_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return True
    return any(ip in net for net in _PRIVATE_DNS_NETS)


def validate_download_url(url: str, *, official_only: bool = False) -> str:
    """Validate that a kernel download URL is strict HTTPS and SSRF-safe."""
    clean = (url or "").strip()
    if not clean:
        raise KernelError("Kernel download URL cannot be empty")
    parsed = urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    if scheme != "https":
        raise KernelError(f"Unsupported kernel download scheme: {scheme or '<empty>'} (only https:// is allowed)")
    if parsed.username or parsed.password:
        raise KernelError("Kernel download URL must not embed credentials")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise KernelError("Kernel download URL is missing a valid host")
    if host in _BLOCKED_HOSTNAMES or any(host.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES):
        raise KernelError(f"Kernel download host is not allowed: {host}")

    if official_only:
        if not _is_official_kernel_host(host):
            raise KernelError(f"Official kernel download host is not allowed: {host}")
        return clean

    literal_ip = _unwrap_ip(host)
    if literal_ip is not None:
        if not literal_ip.is_global:
            raise KernelError(f"Kernel download target IP must be publicly routable: {host}")
        return clean

    port = parsed.port or 443
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        # Leave DNS resolution errors to the HTTP client (e.g. when routing through an upstream proxy).
        return clean
    for info in infos:
        addr = info[4][0]
        resolved_ip = _unwrap_ip(addr)
        if resolved_ip is not None and _is_blocked_resolved_ip(resolved_ip):
            raise KernelError(f"Kernel download host {host} resolved to a blocked non-public IP ({addr})")
    return clean


def _download_kernel_archive(
    version: str,
    url: str,
    archive_path: Path,
    *,
    official_only: bool = False,
    on_progress: Any = None,
) -> str:
    """Stream-download a kernel archive over HTTPS with per-hop redirect validation. Returns SHA-256 hex."""
    current_url = validate_download_url(url, official_only=official_only)
    h = hashlib.sha256()
    headers = {"User-Agent": "Moltskin-Kernel-Manager/1.0"}

    with httpx.Client(follow_redirects=False, timeout=httpx.Timeout(60.0, connect=30.0)) as client:
        for _hop in range(MAX_DOWNLOAD_REDIRECTS + 1):
            with client.stream("GET", current_url, headers=headers) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = (resp.headers.get("Location") or "").strip()
                    if not location:
                        raise KernelError("Kernel download redirect missing Location header")
                    next_url = urljoin(current_url, location)
                    current_url = validate_download_url(next_url, official_only=official_only)
                    continue
                if resp.status_code >= 400:
                    raise KernelError(f"Kernel download failed with HTTP {resp.status_code}")

                total = int(resp.headers.get("Content-Length") or 0)
                if total > MAX_DOWNLOAD_BYTES:
                    raise KernelError("Kernel archive exceeds maximum allowed download size")
                downloaded = 0
                with archive_path.open("wb") as out:
                    for chunk in resp.iter_bytes(chunk_size=512 * 1024):
                        if not chunk:
                            continue
                        downloaded += len(chunk)
                        if downloaded > MAX_DOWNLOAD_BYTES:
                            raise KernelError("Kernel archive exceeds maximum allowed download size")
                        out.write(chunk)
                        h.update(chunk)
                        pct = round((downloaded / total) * 100, 1) if total > 0 else 0.0
                        _set_task(
                            version,
                            state="downloading",
                            progress_pct=min(pct, 99.0),
                            downloaded_bytes=downloaded,
                            total_bytes=total,
                        )
                        if on_progress is not None:
                            try:
                                on_progress("downloading", downloaded, total, min(pct, 99.0))
                            except Exception:  # noqa: BLE001
                                pass
                return h.hexdigest().lower()
    raise KernelError(f"Kernel download exceeded maximum redirects ({MAX_DOWNLOAD_REDIRECTS})")


def _atomic_swap_directory(stage_dir: Path, target_dir: Path) -> None:
    """Replace ``target_dir`` with ``stage_dir`` on the same filesystem with rollback on failure."""
    parent = target_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    backup_dir = parent / f".backup-{target_dir.name}-{os.getpid()}-{uuid.uuid4().hex[:12]}"
    had_existing = target_dir.exists()
    if had_existing:
        os.replace(target_dir, backup_dir)
    try:
        os.replace(stage_dir, target_dir)
    except BaseException:
        if had_existing and backup_dir.exists() and not target_dir.exists():
            try:
                os.replace(backup_dir, target_dir)
            except OSError:
                pass
        raise
    if had_existing:
        shutil.rmtree(backup_dir, ignore_errors=True)


def _run_install_worker(
    version: str,
    url: str,
    expected_sha256: str,
    on_progress: Any = None,
    *,
    official_only: bool = False,
) -> None:
    try:
        validated_url = validate_download_url(url, official_only=official_only)
    except KernelError as exc:
        _set_task(version, state="failed", error=str(exc))
        return

    parsed = urlparse(validated_url)
    filename = Path(parsed.path).name or f"moltskin-kernel-{version}.tar.gz"
    kdir = kernels_dir()
    kdir.mkdir(parents=True, exist_ok=True)
    lock_path = kdir / f".install-{version}.lock"
    stage_dir: Path | None = None
    try:
        with lock_path.open("a+b") as lock_fh, platform_locks.exclusive(lock_fh, blocking=True):
            with tempfile.TemporaryDirectory(prefix=f"moltskin-kernel-{version}-") as tmp:
                tmp_path = Path(tmp)
                archive_path = tmp_path / filename
                # Stage on the same filesystem as kernels_dir() so os.replace() stays atomic.
                stage_dir = kdir / f".staging-{version}-{os.getpid()}-{uuid.uuid4().hex[:12]}"
                stage_dir.mkdir(parents=True, exist_ok=True)

                _set_task(version, state="downloading", progress_pct=0, downloaded_bytes=0, total_bytes=0, error="")
                actual_sha = _download_kernel_archive(
                    version,
                    validated_url,
                    archive_path,
                    official_only=official_only,
                    on_progress=on_progress,
                )

                _set_task(version, state="verifying", progress_pct=99.0)
                if on_progress is not None:
                    try:
                        total_bytes = archive_path.stat().st_size if archive_path.is_file() else 0
                        on_progress("verifying", total_bytes, total_bytes, 99.0)
                    except Exception:  # noqa: BLE001
                        pass
                if actual_sha != expected_sha256.lower():
                    raise KernelError(
                        f"SHA-256 mismatch for {version}: expected {expected_sha256[:12]}..., got {actual_sha[:12]}..."
                    )

                _set_task(version, state="extracting", progress_pct=99.5)
                if on_progress is not None:
                    try:
                        total_bytes = archive_path.stat().st_size if archive_path.is_file() else 0
                        on_progress("extracting", total_bytes, total_bytes, 99.5)
                    except Exception:  # noqa: BLE001
                        pass
                extract_kernel_archive(archive_path, stage_dir)

                binary = _find_extracted_binary(stage_dir)
                if binary is None:
                    raise KernelError("Extracted archive did not contain a Moltskin Chromium executable")

                _, probed_ver, caps = chromium_native.probe_capabilities(binary)
                if probed_ver != version:
                    raise KernelError(f"Kernel binary version mismatch: expected {version}, probed {probed_ver}")
                if chromium_native.CAPABILITY not in caps:
                    raise KernelError("Extracted Chromium binary is missing Moltskin patches")

                target_dir = kdir / version
                _atomic_swap_directory(stage_dir, target_dir)
                stage_dir = None

                try:
                    db.log("kernel.install", version, {"sha256": actual_sha, "capabilities": len(caps)})
                except Exception:  # noqa: BLE001
                    pass
                _set_task(version, state="installed", progress_pct=100.0, error="")
                if on_progress is not None:
                    try:
                        total_bytes = archive_path.stat().st_size if archive_path.is_file() else 0
                        on_progress("installed", total_bytes, total_bytes, 100.0)
                    except Exception:  # noqa: BLE001
                        pass
    except (KernelError, httpx.HTTPError, OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        _set_task(version, state="failed", error=str(exc))
    finally:
        if stage_dir is not None and stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def start_install(
    version: str,
    *,
    download_url: str = "",
    sha256: str = "",
    allow_custom_source: bool = False,
    sync: bool = False,
    on_progress: Any = None,
) -> dict[str, Any]:
    ver = version.strip()
    if not VERSION_RE.fullmatch(ver):
        raise KernelError(f"Invalid Chromium version format: {version!r}")

    with _LOCK:
        existing = _INSTALL_TASKS.get(ver)
        if existing and existing.get("state") in ("downloading", "verifying", "extracting"):
            return dict(existing)

    raw_url = download_url.strip()
    raw_sha = sha256.strip().lower()
    has_custom = bool(raw_url or raw_sha)
    if has_custom and not allow_custom_source:
        raise KernelError("Custom kernel download_url/sha256 overrides require admin authorization")

    official_only = False
    if has_custom:
        if not raw_url or not raw_sha:
            raise KernelError("Custom kernel installs must supply both download_url and a 64-char sha256 digest")
        url = raw_url
        expected_sha = raw_sha
    else:
        pkey = platform_key()
        match = next((it for it in load_catalog() if it.get("version") == ver), None)
        if match is None:
            raise KernelError(f"Chromium {ver} is not in the kernel catalog")
        dl_meta = (match.get("downloads") or {}).get(pkey) or {}
        url = str(dl_meta.get("url") or "").strip()
        expected_sha = str(dl_meta.get("sha256") or "").strip().lower()
        official_only = not bool(os.environ.get("MOLTSKIN_KERNELS_CATALOG_PATH", "").strip())

    if not url:
        raise KernelError(f"No prebuilt kernel download URL is published yet for {ver} on {platform_key()}")
    if not SHA256_RE.fullmatch(expected_sha):
        raise KernelError("A valid 64-char SHA-256 digest is required to install a kernel package")
    url = validate_download_url(url, official_only=official_only)

    task = _set_task(ver, state="downloading", progress_pct=0.0, downloaded_bytes=0, total_bytes=0, error="")
    if sync:
        _run_install_worker(ver, url, expected_sha, on_progress=on_progress, official_only=official_only)
        with _LOCK:
            return dict(_INSTALL_TASKS[ver])

    t = threading.Thread(
        target=_run_install_worker,
        args=(ver, url, expected_sha, on_progress),
        kwargs={"official_only": official_only},
        daemon=True,
    )
    t.start()
    return task


def uninstall_kernel(version: str) -> dict[str, Any]:
    ver = version.strip()
    if not VERSION_RE.fullmatch(ver):
        raise KernelError(f"Invalid Chromium version format: {version!r}")

    _builds, default_ver, _ = chromium_native.build_catalog()
    if ver == default_ver:
        raise KernelError(f"Cannot uninstall the built-in default Chromium kernel ({ver})")

    usage = _profile_usage_by_version(strict=True).get(ver, {})
    if usage.get("running", 0) > 0:
        raise KernelError(f"Chromium {ver} is currently used by {usage['running']} running window(s); stop them first")

    target_dir = (kernels_dir() / ver).resolve()
    if not target_dir.is_relative_to(kernels_dir()) or not target_dir.is_dir():
        raise KernelError(f"Managed kernel {ver} is not installed under data/kernels/")

    shutil.rmtree(target_dir)
    with _LOCK:
        _INSTALL_TASKS.pop(ver, None)
    db.log("kernel.uninstall", ver, {})
    return {"version": ver, "uninstalled": True}
