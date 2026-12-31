"""Lossless in-app software update checker, verifier, and installer.

User data (`MOLTSKIN_DATA_DIR`, e.g. `~/Library/Application Support/Moltskin` on macOS
or `%LOCALAPPDATA%\\Moltskin` on Windows) is strictly separated from the application
binary bundle (`/Applications/Moltskin.app`). Updating the application replaces only
the app bundle and preserves 100% of profiles, Cookies, LocalStorage, proxies,
encrypted credentials, extensions, and AI memories.
"""

from __future__ import annotations

import hashlib
from html import unescape as html_unescape
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import subprocess
import sys
import threading
import time
from typing import Any
from xml.etree import ElementTree as ET

import httpx

from moltskin import __version__
from . import config, launcher

GITHUB_REPO = "yushui2022/Moltskin-Browser"
GITHUB_RELEASES_WEB = f"https://github.com/{GITHUB_REPO}/releases"
GITHUB_RELEASES_ATOM = f"https://github.com/{GITHUB_REPO}/releases.atom"
GITHUB_RELEASES_API = os.environ.get(
    "MOLTSKIN_UPDATE_API_URL",
    f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=10",
)
EXPECTED_APPLE_TEAM_ID = "XB63DYMB2Y"
DEFAULT_OSS_BUNDLE_ID = "org.moltskin.app"
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety ceiling for installer downloads
_CUSTOM_CHANNEL_BLOCK_MSG = (
    "当前为带扩展的定制/Pro 版本，尚未配置独立更新源；已自动屏蔽公开开源版更新，防止覆盖已安装的扩展功能。"
)

_STAGE_WEIGHT = {
    "dev": 0,
    "alpha": 1,
    "a": 1,
    "beta": 2,
    "b": 2,
    "rc": 3,
    "pre": 3,
}

_SEMVER_RE = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:[-.]?([a-zA-Z]+)[-.]?(\d+)?)?$"
)


def parse_version_key(raw: str) -> tuple[int, int, int, int, int]:
    """Convert semantic version (including `-alpha.N` / `-beta.N`) into a comparable tuple."""
    s = (raw or "").strip()
    m = _SEMVER_RE.match(s)
    if not m:
        nums = [int(x) for x in re.findall(r"\d+", s)[:3]]
        while len(nums) < 3:
            nums.append(0)
        return (nums[0], nums[1], nums[2], 0, 0)
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre_tag = (m.group(4) or "").lower()
    pre_num = int(m.group(5) or 0)
    if not pre_tag:
        return (major, minor, patch, 99, 0)
    return (major, minor, patch, _STAGE_WEIGHT.get(pre_tag, 1), pre_num)


def detect_enclosing_app_bundle(path: Path | None = None) -> Path | None:
    """Return `/path/to/Moltskin.app` when running from inside a standalone macOS `.app` bundle."""
    if sys.platform != "darwin":
        return None
    target = (path or Path(__file__)).resolve()
    for parent in target.parents:
        if parent.suffix == ".app" and (parent / "Contents" / "Info.plist").is_file():
            # Ensure we return the outermost .app (not a nested helper)
            outer = detect_enclosing_app_bundle(parent.parent)
            return outer or parent
    return None


def read_app_bundle_id(app_bundle: Path | None) -> str:
    """Read `CFBundleIdentifier` from a macOS `.app` bundle's `Info.plist` (empty if absent)."""
    if app_bundle is None:
        return ""
    plist_path = app_bundle / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return ""
    try:
        with plist_path.open("rb") as fh:
            data = plistlib.load(fh)
        return str(data.get("CFBundleIdentifier") or "").strip() if isinstance(data, dict) else ""
    except Exception:  # noqa: BLE001
        return ""


def _bundled_extension_ids(app_bundle: Path | None) -> set[str]:
    """Return subdirectory names bundled under `Contents/Resources/app/extensions/`."""
    if app_bundle is None:
        return set()
    ext_root = app_bundle / "Contents" / "Resources" / "app" / "extensions"
    if not ext_root.is_dir():
        return set()
    try:
        return {p.name for p in ext_root.iterdir() if p.is_dir() and not p.name.startswith(".")}
    except OSError:
        return set()


def get_update_channel_info(
    *,
    api_url: str | None = None,
    app_bundle: Path | None = None,
) -> dict[str, Any]:
    """Describe the active update channel and whether public OSS updates must be blocked.

    Non-OSS bundles (``CFBundleIdentifier != org.moltskin.app``) or runtimes with bundled/loaded
    extensions never poll or install from the public open-source release feed unless an explicit
    custom update feed (``MOLTSKIN_UPDATE_API_URL``) is configured.
    """
    bundle = app_bundle if app_bundle is not None else detect_enclosing_app_bundle()
    bundle_id = read_app_bundle_id(bundle)
    bundled_exts = _bundled_extension_ids(bundle)
    loaded_ext_ids: set[str] = set()
    try:
        from . import extensions_loader

        records = extensions_loader.discover_all_records()
        loaded_ext_ids = {
            str(getattr(ext, "id", "") or "")
            for ext in extensions_loader.loaded_extensions()
            if str(getattr(records.get(getattr(ext, "id", "")), "source", "") or "") != "builtin"
        }
        loaded_ext_ids.discard("")
    except Exception:  # noqa: BLE001
        loaded_ext_ids = set()

    custom_edition = bool(
        loaded_ext_ids
        or bundled_exts
        or (bundle_id and bundle_id != DEFAULT_OSS_BUNDLE_ID)
    )
    custom_api_url = (api_url or os.environ.get("MOLTSKIN_UPDATE_API_URL") or "").strip()
    channel_isolated = bool(custom_edition and not custom_api_url)
    return {
        "bundle": bundle,
        "bundle_id": bundle_id or DEFAULT_OSS_BUNDLE_ID,
        "bundled_extensions": sorted(bundled_exts),
        "loaded_extensions": sorted(loaded_ext_ids),
        "update_channel": "custom" if custom_edition else "oss",
        "custom_api_url": custom_api_url,
        "channel_isolated": channel_isolated,
        "message": _CUSTOM_CHANNEL_BLOCK_MSG if channel_isolated else "",
    }


def _pick_platform_asset(
    assets: list[dict[str, Any]],
    *,
    sys_platform: str | None = None,
    machine: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    plat = sys_platform or sys.platform
    arch = (machine or platform.machine()).lower()
    if arch in ("aarch64", "arm64"):
        arch_tokens = ("arm64", "aarch64", "universal")
    else:
        arch_tokens = ("x86_64", "x64", "amd64", "universal")

    valid_assets = [a for a in assets if isinstance(a, dict) and a.get("browser_download_url") and a.get("name")]
    by_name = {str(a["name"]): a for a in valid_assets}

    candidates: list[tuple[int, dict[str, Any]]] = []
    for a in valid_assets:
        name = str(a["name"])
        low = name.lower()
        if low.endswith((".sha256", ".sig", ".asc", ".blockmap")):
            continue
        score = 0
        if plat == "darwin":
            if low.endswith(".dmg"):
                score += 100
            elif low.endswith(".zip") and ("macos" in low or "darwin" in low):
                score += 60
            else:
                continue
            if any(tok in low for tok in arch_tokens):
                score += 20
        elif plat == "win32":
            if low.endswith((".exe", ".msi")):
                score += 100
            elif low.endswith(".zip") and ("win" in low or "windows" in low):
                score += 60
            else:
                continue
            if any(tok in low for tok in arch_tokens):
                score += 20
        else:
            if low.endswith((".appimage", ".tar.gz", ".deb")):
                score += 100
            elif low.endswith(".zip") and "linux" in low:
                score += 60
            else:
                continue
            if any(tok in low for tok in arch_tokens):
                score += 20
        candidates.append((score, a))

    if not candidates:
        return None, None
    candidates.sort(key=lambda item: item[0], reverse=True)
    chosen = candidates[0][1]
    sha_asset = by_name.get(f"{chosen['name']}.sha256")
    if sha_asset is None:
        for cand_name, cand_obj in by_name.items():
            if cand_name.lower() in ("sha256sums.txt", "sha256sums", "checksums.txt"):
                sha_asset = cand_obj
                break
    return chosen, sha_asset


def _parse_expected_sha256(text: str, asset_name: str) -> str:
    """Extract the 64-hex SHA-256 digest matching `asset_name` from `.sha256` or `SHA256SUMS.txt`."""
    target = Path(asset_name).name.lower()
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    matched = ""
    bare_hashes: list[str] = []
    for ln in lines:
        m = re.match(r"^([a-fA-F0-9]{64})(?:\s+\*?(.+))?$", ln)
        if not m:
            continue
        digest = m.group(1).lower()
        fname_raw = (m.group(2) or "").strip()
        if fname_raw:
            fname = Path(fname_raw.replace("\\", "/")).name.lower()
            if fname == target:
                matched = digest
                break
        else:
            bare_hashes.append(digest)
    if matched:
        return matched
    if len(lines) == 1 and len(bare_hashes) == 1:
        return bare_hashes[0]
    return ""


def _summarize_release_body(body: str, max_lines: int = 8) -> str:
    if not body:
        return ""
    lines: list[str] = []
    for raw in body.splitlines():
        s = raw.strip()
        if not s or s.startswith("![") or s.startswith("<img") or s.startswith("```"):
            continue
        if s.startswith(">"):
            s = s.lstrip("> ").strip()
        if s.startswith("#"):
            s = s.lstrip("# ").strip()
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        if any(skip in s for skip in ("shasum -a 256", "SHA-256：", "校验附件：")):
            continue
        lines.append(s)
        if len(lines) >= max_lines:
            break
    return "\n".join(lines)


class UpdateManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_check: dict[str, Any] | None = None
        self._job: dict[str, Any] = {
            "state": "idle",  # idle | downloading | verifying | applying | ready_manual | error
            "percent": 0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "target_version": "",
            "message": "",
            "error": "",
            "saved_path": "",
            "updated_at": 0.0,
        }

    def current_info(self) -> dict[str, Any]:
        ch = get_update_channel_info()
        app_bundle = ch["bundle"]
        can_auto = bool(
            not ch["channel_isolated"]
            and app_bundle is not None
            and os.access(app_bundle.parent, os.W_OK)
        )
        with self._lock:
            return {
                "current_version": __version__,
                "platform": sys.platform,
                "arch": platform.machine(),
                "app_bundle": str(app_bundle) if app_bundle else "",
                "bundle_id": ch["bundle_id"],
                "update_channel": ch["update_channel"],
                "channel_isolated": ch["channel_isolated"],
                "can_auto_replace": can_auto,
                "data_dir": str(config.DATA_DIR),
                "last_check": self._last_check,
                "job": dict(self._job),
            }

    def _fetch_releases_via_web_fallback(self, client: httpx.Client) -> list[dict[str, Any]]:
        """Zero-rate-limit fallback using GitHub's public Atom feed + expanded_assets HTML."""
        headers = {"User-Agent": f"Moltskin-Updater/{__version__}"}
        atom_resp = client.get(GITHUB_RELEASES_ATOM, headers={**headers, "Accept": "application/atom+xml, application/xml"})
        atom_resp.raise_for_status()
        root = ET.fromstring(atom_resp.content)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        releases: list[dict[str, Any]] = []
        for entry in root.findall("a:entry", ns):
            link_el = entry.find("a:link", ns)
            href = (link_el.attrib.get("href") or "").strip() if link_el is not None else ""
            tag = href.rsplit("/tag/", 1)[-1].strip() if "/tag/" in href else ""
            if not tag:
                id_text = (entry.findtext("a:id", "", ns) or "").strip()
                tag = id_text.rsplit("/", 1)[-1]
            if not tag:
                continue
            title = (entry.findtext("a:title", "", ns) or tag).strip()
            updated = (entry.findtext("a:updated", "", ns) or "").strip()
            raw_html = entry.findtext("a:content", "", ns) or ""
            plain = re.sub(r"<[^>]+>", "\n", html_unescape(raw_html))
            releases.append(
                {
                    "tag_name": tag,
                    "name": title,
                    "draft": False,
                    "html_url": href or f"{GITHUB_RELEASES_WEB}/tag/{tag}",
                    "published_at": updated,
                    "body": plain.strip(),
                    "assets": [],
                }
            )
        if not releases:
            return []

        # Resolve downloadable assets for the newest eligible release tag via expanded_assets (zero API rate limit)
        allow_pre = parse_version_key(__version__)[3] < 99
        eligible = [
            r for r in releases
            if allow_pre or parse_version_key(str(r.get("tag_name") or "").lstrip("vV"))[3] >= 99
        ] or releases
        best = max(eligible, key=lambda r: parse_version_key(str(r.get("tag_name") or "").lstrip("vV")))
        best_tag = str(best.get("tag_name") or "").strip()
        try:
            ea_url = f"{GITHUB_RELEASES_WEB}/expanded_assets/{best_tag}"
            ea_resp = client.get(ea_url, headers=headers)
            if ea_resp.status_code == 200:
                seen_paths: set[str] = set()
                assets: list[dict[str, Any]] = []
                for m in re.finditer(r'href="(/' + re.escape(GITHUB_REPO) + r'/releases/download/[^"]+)"', ea_resp.text):
                    rel_path = html_unescape(m.group(1))
                    if rel_path in seen_paths:
                        continue
                    seen_paths.add(rel_path)
                    fname = rel_path.rsplit("/", 1)[-1]
                    assets.append(
                        {
                            "name": fname,
                            "browser_download_url": f"https://github.com{rel_path}",
                            "size": 0,
                        }
                    )
                best["assets"] = assets
        except Exception:  # noqa: BLE001
            pass
        return releases

    def check_for_updates(self, *, api_url: str | None = None) -> dict[str, Any]:
        ch = get_update_channel_info(api_url=api_url)
        if ch["channel_isolated"]:
            result = {
                "current_version": __version__,
                "latest_version": __version__,
                "has_update": False,
                "release_name": "",
                "published_at": "",
                "html_url": "",
                "download_url": "",
                "sha256_url": "",
                "asset_name": "",
                "asset_size": 0,
                "notes_summary": "",
                "can_auto_install": False,
                "bundle_id": ch["bundle_id"],
                "update_channel": ch["update_channel"],
                "channel_isolated": True,
                "message": ch["message"],
                "data_dir": str(config.DATA_DIR),
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            with self._lock:
                self._last_check = result
            return result

        custom_api_url = ch["custom_api_url"]
        url = custom_api_url or GITHUB_RELEASES_API
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Moltskin-Updater/{__version__}",
        }
        gh_token = (os.environ.get("GITHUB_TOKEN") or "").strip()
        if gh_token:
            headers["Authorization"] = f"Bearer {gh_token}"

        releases: list[dict[str, Any]] = []
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            api_err: Exception | None = None
            try:
                resp = client.get(url, headers=headers)
                resp.raise_for_status()
                payload = resp.json()
                releases = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
            except Exception as exc:  # noqa: BLE001
                api_err = exc
            # Never fall back to the public OSS Atom feed when a custom update feed is configured.
            if not releases and not custom_api_url:
                try:
                    releases = self._fetch_releases_via_web_fallback(client)
                except Exception:  # noqa: BLE001
                    if api_err is not None:
                        raise api_err
                    raise
            elif not releases and api_err is not None:
                raise api_err
        cur_key = parse_version_key(__version__)

        best_rel: dict[str, Any] | None = None
        best_key = cur_key
        best_any_rel: dict[str, Any] | None = None
        best_any_key: tuple[int, int, int, int, int] = (0, 0, 0, 0, 0)

        allow_prerelease = cur_key[3] < 99
        for rel in releases:
            if not isinstance(rel, dict) or rel.get("draft"):
                continue
            if not allow_prerelease and rel.get("prerelease"):
                continue
            tag = str(rel.get("tag_name") or "").strip()
            if not tag:
                continue
            ver = tag[1:] if tag.lower().startswith("v") else tag
            vkey = parse_version_key(ver)
            if not allow_prerelease and vkey[3] < 99:
                continue
            if vkey > best_any_key:
                best_any_key = vkey
                best_any_rel = rel
            if vkey > best_key:
                best_key = vkey
                best_rel = rel

        target_rel = best_rel or best_any_rel
        if not target_rel:
            result = {
                "current_version": __version__,
                "latest_version": __version__,
                "has_update": False,
                "release_name": "",
                "published_at": "",
                "html_url": GITHUB_RELEASES_WEB,
                "download_url": "",
                "sha256_url": "",
                "asset_name": "",
                "asset_size": 0,
                "notes_summary": "",
                "can_auto_install": False,
                "data_dir": str(config.DATA_DIR),
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            with self._lock:
                self._last_check = result
            return result

        raw_tag = str(target_rel.get("tag_name") or "").strip()
        latest_ver = raw_tag[1:] if raw_tag.lower().startswith("v") else raw_tag
        has_update = parse_version_key(latest_ver) > cur_key
        asset, sha_asset = _pick_platform_asset(target_rel.get("assets") or [])
        app_bundle = detect_enclosing_app_bundle()
        can_auto = bool(
            has_update
            and asset is not None
            and str(asset.get("name", "")).lower().endswith(".dmg")
            and app_bundle is not None
            and os.access(app_bundle.parent, os.W_OK)
        )

        result = {
            "current_version": __version__,
            "latest_version": latest_ver,
            "has_update": has_update,
            "release_name": str(target_rel.get("name") or raw_tag),
            "published_at": str(target_rel.get("published_at") or ""),
            "html_url": str(target_rel.get("html_url") or GITHUB_RELEASES_WEB),
            "download_url": str(asset.get("browser_download_url") or "") if asset else "",
            "sha256_url": str(sha_asset.get("browser_download_url") or "") if sha_asset else "",
            "asset_name": str(asset.get("name") or "") if asset else "",
            "asset_size": int(asset.get("size") or 0) if asset else 0,
            "notes_summary": _summarize_release_body(str(target_rel.get("body") or "")),
            "can_auto_install": can_auto,
            "data_dir": str(config.DATA_DIR),
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with self._lock:
            self._last_check = result
        return result

    def _set_job(self, **kwargs: Any) -> None:
        with self._lock:
            self._job.update(kwargs)
            self._job["updated_at"] = time.time()

    def start_install(self) -> dict[str, Any]:
        ch = get_update_channel_info()
        if ch["channel_isolated"]:
            raise ValueError(ch["message"])
        with self._lock:
            if self._job["state"] in ("checking", "downloading", "verifying", "applying"):
                return dict(self._job)
            check = self._last_check
            # Claim the slot atomically under lock so concurrent callers cannot race and spawn
            # two download threads writing the same `.part` file.
            self._job.update(
                state="checking" if not check else "downloading",
                percent=0,
                downloaded_bytes=0,
                total_bytes=int((check or {}).get("asset_size") or 0),
                target_version=str((check or {}).get("latest_version") or ""),
                message="正在检查最新版本…" if not check else "正在连接下载服务器…",
                error="",
                saved_path="",
                updated_at=time.time(),
            )

        try:
            if not check:
                check = self.check_for_updates()
            if not check.get("has_update"):
                raise ValueError("当前已是最新版本，无需更新")
            if not check.get("download_url") or not check.get("asset_name"):
                raise ValueError("未找到适用于当前系统的安装包附件，请前往 GitHub Releases 手动下载")
            with self._lock:
                self._job.update(
                    state="downloading",
                    percent=0,
                    downloaded_bytes=0,
                    total_bytes=int(check.get("asset_size") or 0),
                    target_version=str(check.get("latest_version") or ""),
                    message="正在连接下载服务器…",
                    error="",
                    saved_path="",
                    updated_at=time.time(),
                )
                snapshot = dict(self._job)
            t = threading.Thread(target=self._run_download_and_apply, args=(dict(check),), daemon=True)
            t.start()
            return snapshot
        except Exception:
            self._set_job(state="idle", message="", error="")
            raise

    def _run_download_and_apply(self, info: dict[str, Any]) -> None:
        updates_dir = config.DATA_DIR / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        asset_name = Path(str(info["asset_name"])).name
        dest_file = updates_dir / asset_name
        part_file = updates_dir / f"{asset_name}.part"

        try:
            expected_sha = ""
            sha_url = str(info.get("sha256_url") or "").strip()
            headers = {"User-Agent": f"Moltskin-Updater/{__version__}"}
            if not sha_url:
                raise RuntimeError("该发行版缺少安装包 SHA-256 校验文件，为保障安全已中止自动更新")
            with httpx.Client(timeout=12.0, follow_redirects=True) as client:
                s_resp = client.get(sha_url, headers=headers)
                if s_resp.status_code != 200:
                    raise RuntimeError(f"无法获取安装包 SHA-256 校验文件（HTTP {s_resp.status_code}），已中止更新")
                expected_sha = _parse_expected_sha256(s_resp.text, asset_name)
            if not expected_sha:
                raise RuntimeError(f"校验文件中未找到 {asset_name} 对应的 SHA-256 摘要，已安全中止更新")

            hasher = hashlib.sha256()
            downloaded = 0
            total = int(info.get("asset_size") or 0)

            with httpx.Client(timeout=httpx.Timeout(25.0, read=120.0), follow_redirects=True) as client:
                with client.stream("GET", str(info["download_url"]), headers=headers) as resp:
                    resp.raise_for_status()
                    cl = int(resp.headers.get("content-length") or 0)
                    if cl > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError(
                            f"安装包体积超过安全上限（{MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB），已中止下载"
                        )
                    if cl > 0:
                        total = cl
                    with part_file.open("wb") as out:
                        for chunk in resp.iter_bytes(chunk_size=262144):
                            if not chunk:
                                continue
                            downloaded += len(chunk)
                            if downloaded > MAX_DOWNLOAD_BYTES:
                                raise RuntimeError(
                                    f"安装包下载体积超过安全上限（{MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB），已中止下载"
                                )
                            out.write(chunk)
                            hasher.update(chunk)
                            pct = min(99, int(downloaded * 100 / total)) if total > 0 else 50
                            self._set_job(
                                state="downloading",
                                percent=pct,
                                downloaded_bytes=downloaded,
                                total_bytes=total,
                                message=f"正在下载 v{info['latest_version']} 安装包（{downloaded // (1024 * 1024)} / {max(1, total // (1024 * 1024))} MB）…",
                            )

            self._set_job(state="verifying", percent=99, message="正在校验安装包完整性与数字签名…")
            actual_sha = hasher.hexdigest().lower()
            if not expected_sha or actual_sha != expected_sha:
                part_file.unlink(missing_ok=True)
                raise RuntimeError("安装包 SHA-256 校验不一致，已拦截不完整文件，请重试")

            os.replace(part_file, dest_file)

            app_bundle = detect_enclosing_app_bundle()
            if (
                sys.platform == "darwin"
                and dest_file.suffix.lower() == ".dmg"
                and app_bundle is not None
                and os.access(app_bundle.parent, os.W_OK)
            ):
                self._apply_macos_dmg_update(dest_file, app_bundle, str(info["latest_version"]))
                return

            # Fallback for source checkouts / Windows installer handoff: reveal or open verified installer
            is_win_installer = sys.platform == "win32" and dest_file.suffix.lower() in (".exe", ".msi")
            if sys.platform == "darwin":
                subprocess.Popen(["/usr/bin/open", str(dest_file)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ready_message = (
                    f"v{info['latest_version']} 安装包已校验通过并为您打开，拖入 Applications 覆盖即可"
                    "（本地窗口数据与登录态 100% 保留）。"
                )
            elif sys.platform == "win32":
                if is_win_installer:
                    try:
                        launcher.stop_all_active(actor="self-update")
                    except Exception:  # noqa: BLE001
                        pass
                os.startfile(str(dest_file))  # type: ignore[attr-defined]
                ready_message = (
                    f"v{info['latest_version']} 安装程序已校验通过并启动，正在自动退出当前后台服务以完成无缝覆盖"
                    "（本地窗口数据与登录态将保留）。"
                )
            else:
                ready_message = (
                    f"v{info['latest_version']} 安装包已校验通过，请在本地完成安装"
                    "（本地窗口数据与登录态将保留）。"
                )
            self._set_job(
                state="ready_manual",
                percent=100,
                saved_path=str(dest_file),
                message=ready_message,
            )
            if is_win_installer and not os.environ.get("PYTEST_CURRENT_TEST"):
                self._schedule_windows_installer_handoff_exit()
        except Exception as exc:  # noqa: BLE001
            part_file.unlink(missing_ok=True)
            self._set_job(
                state="error",
                error=str(exc) or "下载更新失败",
                message="",
            )

    def _schedule_windows_installer_handoff_exit(self) -> None:
        """Close the Windows Control Panel window and shut down the headless daemon after spawning Setup.exe (#384)."""
        def _worker() -> None:
            time.sleep(0.8)
            try:
                from moltskin._platforms.windows import WindowsPlatform, find_process_for_user_data

                win = WindowsPlatform()
                for prof_name in ("manager-desktop", "manager-browser"):
                    prof = config.DATA_DIR / prof_name
                    if prof.is_dir() and win.chromium_owns_directory(prof):
                        pid = find_process_for_user_data(prof)
                        if pid:
                            win.send_stop(pid, "chromium")
            except Exception:  # noqa: BLE001
                pass
            try:
                from . import main as core_main

                core_main.request_daemon_shutdown(delay_sec=0.25)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_macos_dmg_update(self, dmg_path: Path, target_app: Path, version: str) -> None:
        """Mount verified DMG, check signature, spawn detached atomic replacer, and relaunch."""
        attach = subprocess.run(
            ["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", str(dmg_path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        mount_dir = ""
        for line in attach.stdout.splitlines():
            if "/Volumes/" in line:
                mount_dir = line.split("\t")[-1].strip()
                break
        if not mount_dir:
            raise RuntimeError("更新镜像挂载失败，无法读取安装包")

        staged_in_dmg = Path(mount_dir) / target_app.name
        try:
            if not staged_in_dmg.is_dir():
                raise RuntimeError(f"更新镜像中未找到 {target_app.name}，已拦截跨版本覆盖")
            cur_bid = read_app_bundle_id(target_app)
            new_bid = read_app_bundle_id(staged_in_dmg)
            if not cur_bid or not new_bid or cur_bid != new_bid:
                raise RuntimeError(
                    f"更新包 Bundle ID 不匹配（当前 {cur_bid or '未知'}，新包 {new_bid or '未知'}），已拦截跨版本覆盖"
                )
            cur_exts = _bundled_extension_ids(target_app)
            new_exts = _bundled_extension_ids(staged_in_dmg)
            missing_exts = sorted(cur_exts - new_exts)
            if missing_exts:
                raise RuntimeError(
                    f"更新包缺少当前已安装的扩展（{', '.join(missing_exts)}），已拦截覆盖以防功能丢失"
                )
            verify = subprocess.run(
                ["/usr/bin/codesign", "--verify", "--strict", str(staged_in_dmg)],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if verify.returncode != 0:
                raise RuntimeError("新版本签名校验未通过，已安全中止替换")
            dv = subprocess.run(
                ["/usr/bin/codesign", "-dv", str(staged_in_dmg)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            cur_dv = subprocess.run(
                ["/usr/bin/codesign", "-dv", str(target_app)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            expected_team_line = f"TeamIdentifier={EXPECTED_APPLE_TEAM_ID}"
            cur_lines = {ln.strip() for ln in cur_dv.stderr.splitlines()}
            new_lines = {ln.strip() for ln in dv.stderr.splitlines()}
            if expected_team_line in cur_lines:
                if expected_team_line not in new_lines:
                    raise RuntimeError("更新包开发者签名主体不匹配，已拦截替换")
        except Exception:
            subprocess.run(["/usr/bin/hdiutil", "detach", mount_dir, "-force", "-quiet"], check=False)
            raise

        self._set_job(
            state="applying",
            percent=100,
            saved_path=str(dmg_path),
            message=f"签名校验通过，正在安全保存窗口状态并升级至 v{version}（即将自动重启面板）…",
        )

        # Flush & gracefully close any active fingerprint browser windows so Cookies are persisted
        try:
            launcher.stop_all_active(actor="self-update")
        except Exception:  # noqa: BLE001
            pass

        updater_sh = config.DATA_DIR / "updates" / "apply_update.sh"
        daemon_pid = os.getpid()
        app_parent = target_app.parent
        tmp_swap = app_parent / f".Moltskin.app.update-{daemon_pid}"
        backup_swap = app_parent / f".Moltskin.app.backup-{daemon_pid}"
        panel_copy = config.DATA_DIR / "Moltskin.app"

        script = f"""#!/bin/bash
set -euo pipefail
MNT={shlex.quote(mount_dir)}
STAGED_APP={shlex.quote(str(staged_in_dmg))}
DMG={shlex.quote(str(dmg_path))}
TARGET={shlex.quote(str(target_app))}
TMP_APP={shlex.quote(str(tmp_swap))}
BACKUP_APP={shlex.quote(str(backup_swap))}
PANEL_CACHE={shlex.quote(str(panel_copy))}
DAEMON_PID={daemon_pid}

cleanup() {{
  rm -rf "$TMP_APP" 2>/dev/null || true
  /usr/bin/hdiutil detach "$MNT" -quiet 2>/dev/null || /usr/bin/hdiutil detach "$MNT" -force -quiet 2>/dev/null || true
}}
trap cleanup EXIT

# Stage and verify the new app bundle BEFORE terminating the running app so a
# disk-full or codesign failure leaves the current installation completely intact.
rm -rf "$TMP_APP" "$BACKUP_APP"
/usr/bin/ditto "$STAGED_APP" "$TMP_APP"
/usr/bin/xattr -cr "$TMP_APP" 2>/dev/null || true
/usr/bin/codesign --verify --strict "$TMP_APP"

sleep 0.4
/usr/bin/pkill -TERM -f "$TARGET/Contents/MacOS/Moltskin" 2>/dev/null || true
/usr/bin/pkill -TERM -f "$PANEL_CACHE/Contents/MacOS/" 2>/dev/null || true
kill -TERM "$DAEMON_PID" 2>/dev/null || true
for _i in 1 2 3 4 5 6 7 8 9 10; do
  kill -0 "$DAEMON_PID" 2>/dev/null || break
  sleep 0.4
done

if [[ -d "$TARGET" ]]; then
  mv "$TARGET" "$BACKUP_APP"
fi
if ! mv "$TMP_APP" "$TARGET"; then
  if [[ -d "$BACKUP_APP" && ! -d "$TARGET" ]]; then
    mv "$BACKUP_APP" "$TARGET" || true
  fi
  rm -rf "$TMP_APP"
  if [[ -d "$TARGET" ]]; then
    /usr/bin/open "$TARGET" || true
  fi
  exit 1
fi
rm -rf "$BACKUP_APP" "$PANEL_CACHE" "$DMG"
/usr/bin/open "$TARGET"
"""
        updater_sh.write_text(script, encoding="utf-8")
        updater_sh.chmod(0o700)
        subprocess.Popen(
            ["/bin/bash", str(updater_sh)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


manager = UpdateManager()
