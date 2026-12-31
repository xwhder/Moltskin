"""Shared Bookmark Manager (Chromium Default/Bookmarks injection) & Cookie Robot warm-up."""

from __future__ import annotations

import html
import json
from pathlib import Path
import random
import re
import time
from typing import Any
from urllib.parse import urlparse
import uuid

from . import cdp, db

WARMUP_PRESETS: dict[str, list[str]] = {
    "social_global": [
        "https://en.wikipedia.org/wiki/Main_Page",
        "https://www.bbc.com/news",
        "https://www.reddit.com/",
        "https://www.youtube.com/",
        "https://www.imdb.com/",
    ],
    "ecommerce_us": [
        "https://www.wikipedia.org/",
        "https://www.nytimes.com/",
        "https://www.amazon.com/",
        "https://www.ebay.com/",
        "https://www.bestbuy.com/",
    ],
    "tech_creator": [
        "https://news.ycombinator.com/",
        "https://github.com/explore",
        "https://stackoverflow.com/questions",
        "https://medium.com/",
        "https://dev.to/",
    ],
}

_HTML_BOOKMARK_RE = re.compile(
    r'<A\b[^>]*HREF=["\']([^"\']+)["\'][^>]*>(.*?)</A>',
    re.IGNORECASE | re.DOTALL,
)


def validate_bookmark_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"书签地址必须以 http:// 或 https:// 开头：{raw_url}")
    return url


def parse_bookmarks_import(raw_text: str) -> list[dict[str, str]]:
    """Parse Netscape `bookmarks.html` OR line-separated `Title | https://...` / plain URLs."""
    text = (raw_text or "").strip()
    if not text:
        return []
    items: list[dict[str, str]] = []
    seen: set[str] = set()

    html_matches = _HTML_BOOKMARK_RE.findall(text)
    if html_matches:
        for href, raw_title in html_matches:
            try:
                url = validate_bookmark_url(html.unescape(href))
            except ValueError:
                continue
            if url in seen:
                continue
            seen.add(url)
            clean_title = re.sub(r"<[^>]+>", "", html.unescape(raw_title)).strip()
            items.append({"title": (clean_title or urlparse(url).netloc)[:80], "url": url})
        return items[:200]

    for line in text.splitlines():
        row = line.strip()
        if not row or row.startswith("#"):
            continue
        title = ""
        url_candidate = row
        for sep in ("|", "\t", " - ", " — "):
            if sep in row:
                left, right = row.split(sep, 1)
                if right.strip().lower().startswith(("http://", "https://")):
                    title = left.strip()
                    url_candidate = right.strip()
                    break
                if left.strip().lower().startswith(("http://", "https://")):
                    url_candidate = left.strip()
                    title = right.strip()
                    break
        try:
            url = validate_bookmark_url(url_candidate)
        except ValueError:
            continue
        if url in seen:
            continue
        seen.add(url)
        items.append({"title": (title or urlparse(url).netloc)[:80], "url": url})
        if len(items) >= 200:
            break
    return items


def _chrome_timestamp_now() -> str:
    """Chromium Bookmarks timestamps are microseconds since 1601-01-01 UTC."""
    unix_us = int(time.time() * 1_000_000)
    return str(unix_us + 11_644_473_600_000_000)


def _is_managed_node(node: Any) -> bool:
    return isinstance(node, dict) and (node.get("meta_info") or {}).get("moltskin_managed") == "1"


def _managed_folder_guid(folder_name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"moltskin-folder:{folder_name}"))


def _demote_managed_folder(folder: dict[str, Any], children: list[dict[str, Any]], ts: str) -> dict[str, Any]:
    demoted = dict(folder)
    raw_meta = demoted.get("meta_info")
    meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
    meta.pop("moltskin_managed", None)
    if meta:
        demoted["meta_info"] = meta
    else:
        demoted.pop("meta_info", None)
    demoted["children"] = children
    demoted["date_modified"] = ts
    return demoted


def _extract_personal_subtree(
    raw_children: Any, ts: str, seen_guids: set[str], active_folder_by_guid: dict[str, str]
) -> tuple[list[dict[str, Any]], bool]:
    """Recursively retain unmanaged descendants and demote revoked managed folders that hold personal entries."""
    if not isinstance(raw_children, list):
        return [], False
    kept: list[dict[str, Any]] = []
    saw_managed = False
    for item in raw_children:
        if not isinstance(item, dict):
            continue
        if _is_managed_node(item):
            saw_managed = True
            if item.get("type") == "folder":
                sub_kept, _ = _extract_personal_subtree(item.get("children"), ts, seen_guids, active_folder_by_guid)
                if sub_kept:
                    guid = str(item.get("guid") or "")
                    if guid:
                        if guid in seen_guids:
                            kept.extend(sub_kept)
                            continue
                        seen_guids.add(guid)
                    kept.append(_demote_managed_folder(item, sub_kept, ts))
            continue

        guid = str(item.get("guid") or "")
        if item.get("type") == "folder" and guid in active_folder_by_guid:
            # A demoted folder moved below the bar is now independent of the
            # restored top-level folder. Only the latter keeps the managed GUID.
            guid = str(uuid.uuid4())
            item = dict(item, guid=guid)
        if guid:
            if guid in seen_guids:
                continue
            seen_guids.add(guid)
        if item.get("type") == "folder" and isinstance(item.get("children"), list):
            sub_kept, sub_managed = _extract_personal_subtree(item["children"], ts, seen_guids, active_folder_by_guid)
            saw_managed = saw_managed or sub_managed
            item = dict(item, children=sub_kept)
        kept.append(item)
    return kept, saw_managed


def _write_json_atomic(target: Path, payload: dict[str, Any], *, indent: int | None = None) -> None:
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent), encoding="utf-8")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def sync_bookmarks_to_chromium_profile(profile_dir: str | Path, bookmarks: list[dict[str, Any]]) -> int:
    """Non-destructively sync managed bookmarks into `<profile_dir>/Default/Bookmarks`.

    Preserves any bookmarks manually added by the user inside the browser while keeping
    Moltskin-managed bookmarks (`meta_info.moltskin_managed == "1"`) up to date and
    enabling the Chromium bookmark bar when bookmarks exist.
    """
    default_dir = Path(profile_dir) / "Default"
    default_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    bm_path = default_dir / "Bookmarks"

    data: dict[str, Any]
    if bm_path.is_file():
        try:
            data = json.loads(bm_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
    else:
        data = {}

    if not isinstance(data, dict) or "roots" not in data or not isinstance(data.get("roots"), dict):
        ts = _chrome_timestamp_now()
        data = {
            "version": 1,
            "roots": {
                "bookmark_bar": {
                    "children": [],
                    "date_added": ts,
                    "date_last_used": "0",
                    "date_modified": ts,
                    "guid": str(uuid.uuid4()),
                    "id": "1",
                    "name": "书签栏",
                    "type": "folder",
                },
                "other": {
                    "children": [],
                    "date_added": ts,
                    "date_last_used": "0",
                    "date_modified": ts,
                    "guid": str(uuid.uuid4()),
                    "id": "2",
                    "name": "其他书签",
                    "type": "folder",
                },
                "synced": {
                    "children": [],
                    "date_added": ts,
                    "date_last_used": "0",
                    "date_modified": ts,
                    "guid": str(uuid.uuid4()),
                    "id": "3",
                    "name": "移动设备书签",
                    "type": "folder",
                },
            },
        }

    bar = data["roots"].setdefault("bookmark_bar", {"children": [], "id": "1", "name": "书签栏", "type": "folder"})
    existing_children = bar.get("children") if isinstance(bar.get("children"), list) else []

    ts = _chrome_timestamp_now()
    active_folder_names: set[str] = set()
    active_folder_by_guid: dict[str, str] = {}
    for bm in bookmarks:
        fn = str(bm.get("folder") or "").strip()
        if fn and fn not in active_folder_names:
            active_folder_names.add(fn)
            active_folder_by_guid[_managed_folder_guid(fn)] = fn

    seen_guids: set[str] = set(active_folder_by_guid.keys())
    user_children: list[dict[str, Any]] = []
    preserved_by_folder: dict[str, list[dict[str, Any]]] = {}
    existing_managed_folders: dict[str, dict[str, Any]] = {}
    had_managed = False

    for child in existing_children:
        if not isinstance(child, dict):
            continue
        child_guid = str(child.get("guid") or "")
        child_is_folder = child.get("type") == "folder"
        if _is_managed_node(child):
            had_managed = True
            if not child_is_folder:
                continue
            personal_items, _ = _extract_personal_subtree(child.get("children"), ts, seen_guids, active_folder_by_guid)
            matched_folder = active_folder_by_guid.get(child_guid)
            if matched_folder is None:
                raw_name = str(child.get("name") or "").strip()
                if raw_name in active_folder_names:
                    matched_folder = raw_name
            if matched_folder is not None:
                existing_managed_folders.setdefault(matched_folder, child)
                if personal_items:
                    preserved_by_folder.setdefault(matched_folder, []).extend(personal_items)
            elif personal_items:
                if child_guid:
                    if child_guid in seen_guids:
                        user_children.extend(personal_items)
                        continue
                    seen_guids.add(child_guid)
                user_children.append(_demote_managed_folder(child, personal_items, ts))
            continue

        if child_is_folder and child_guid in active_folder_by_guid:
            matched_folder = active_folder_by_guid[child_guid]
            personal_items, _ = _extract_personal_subtree(child.get("children"), ts, seen_guids, active_folder_by_guid)
            existing_managed_folders.setdefault(matched_folder, child)
            if personal_items:
                preserved_by_folder.setdefault(matched_folder, []).extend(personal_items)
            continue

        if child_guid:
            if child_guid in seen_guids:
                continue
            seen_guids.add(child_guid)
        if child_is_folder and isinstance(child.get("children"), list):
            sub_kept, sub_managed = _extract_personal_subtree(child["children"], ts, seen_guids, active_folder_by_guid)
            had_managed = had_managed or sub_managed
            child = dict(child, children=sub_kept)
        user_children.append(child)

    if not bookmarks and not had_managed:
        return 0

    # Find highest numeric bookmark ID across all roots so new IDs never collide
    max_id = 3
    def _scan_ids(node: Any) -> None:
        nonlocal max_id
        if isinstance(node, dict):
            raw_id = str(node.get("id") or "")
            if raw_id.isdigit():
                max_id = max(max_id, int(raw_id))
            for ch in node.get("children") or []:
                _scan_ids(ch)

    for root_node in data["roots"].values():
        _scan_ids(root_node)

    used_ids: set[str] = {"1", "2", "3"}
    def _collect_ids(nodes: list[dict[str, Any]]) -> None:
        for n in nodes:
            rid = str(n.get("id") or "")
            if rid:
                used_ids.add(rid)
            if isinstance(n.get("children"), list):
                _collect_ids(n["children"])

    _collect_ids(user_children)
    for items in preserved_by_folder.values():
        _collect_ids(items)

    managed_nodes: list[dict[str, Any]] = []
    folders: dict[str, dict[str, Any]] = {}

    for bm in bookmarks:
        bm_guid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"moltskin-bm:{bm['id']}"))
        if bm_guid in seen_guids:
            continue
        seen_guids.add(bm_guid)
        max_id += 1
        leaf = {
            "date_added": ts,
            "date_last_used": "0",
            "guid": bm_guid,
            "id": str(max_id),
            "meta_info": {"moltskin_managed": "1"},
            "name": str(bm["title"]),
            "type": "url",
            "url": str(bm["url"]),
        }
        folder_name = str(bm.get("folder") or "").strip()
        if folder_name:
            folder_node = folders.get(folder_name)
            if folder_node is None:
                prev_folder = existing_managed_folders.get(folder_name)
                prev_id = str((prev_folder or {}).get("id") or "")
                if prev_id.isdigit() and prev_id not in used_ids:
                    folder_id = prev_id
                else:
                    max_id += 1
                    folder_id = str(max_id)
                used_ids.add(folder_id)
                prev_added = str((prev_folder or {}).get("date_added") or "") or ts
                folder_node = {
                    "children": [],
                    "date_added": prev_added,
                    "date_last_used": "0",
                    "date_modified": ts,
                    "guid": _managed_folder_guid(folder_name),
                    "id": folder_id,
                    "meta_info": {"moltskin_managed": "1"},
                    "name": folder_name,
                    "type": "folder",
                }
                folders[folder_name] = folder_node
                managed_nodes.append(folder_node)
            folder_node["children"].append(leaf)
        else:
            managed_nodes.append(leaf)

    for folder_name, folder_node in folders.items():
        preserved = preserved_by_folder.get(folder_name)
        if preserved:
            folder_node["children"].extend(preserved)

    bar["children"] = managed_nodes + user_children
    bar["date_modified"] = ts
    # Remove checksum so Chromium recalculates it cleanly on startup
    data.pop("checksum", None)
    _write_json_atomic(bm_path, data, indent=2)

    # Show the bookmark bar automatically when managed bookmarks are present
    if bookmarks:
        prefs_path = default_dir / "Preferences"
        prefs: dict[str, Any] = {}
        if prefs_path.is_file():
            try:
                prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                prefs = {}
        if isinstance(prefs, dict):
            bm_bar_pref = prefs.setdefault("bookmark_bar", {})
            if isinstance(bm_bar_pref, dict):
                bm_bar_pref["show_on_all_tabs"] = True
            _write_json_atomic(prefs_path, prefs)

    return len(bookmarks)


class WarmupFailed(ValueError):
    """No completed visit or the window no longer exists."""


def record_successful_warmup(profile_id: str, report: dict[str, Any]) -> str:
    if not report.get("succeeded"):
        raise WarmupFailed("没有成功访问任何页面，未更新预热记录")
    ts = db.now()
    with db.session() as conn:
        saved = conn.execute(
            "UPDATE profiles SET cookie_robot_warmed_at=?, updated_at=? WHERE id=?", (ts, ts, profile_id)
        )
        if saved.rowcount != 1:
            raise WarmupFailed("窗口已变化，未能保存预热记录")
    return ts


def warmup_window(
    profile_id: str, urls: list[str], *, directory: Path | None,
    dwell_seconds: float, scroll_rounds: int, source: str = "panel",
) -> dict[str, Any]:
    """Run under the caller's lease. Close only the exact session we started."""
    from . import launcher
    from .profile_helpers import _running_chromium_dir

    session_id = ""
    try:
        if directory is None:
            session_id = launcher.launch(profile_id, background=True, temporary_headless=True)["session_id"]
            directory = _running_chromium_dir(profile_id)
        report = run_cookie_robot_on_directory(directory, urls, dwell_seconds=dwell_seconds, scroll_rounds=scroll_rounds)
    finally:
        if session_id:
            launcher.stop(session_id)
    ts = record_successful_warmup(profile_id, report)
    db.log("profile.warmup", profile_id, {"visited": report["visited_total"], "ok": report["succeeded"], "source": source})
    return {"profile_id": profile_id, "warmed_at": ts, **report}


def run_cookie_robot_on_directory(
    profile_dir: str | Path,
    urls: list[str],
    *,
    dwell_seconds: float = 2.2,
    scroll_rounds: int = 2,
) -> dict[str, Any]:
    """Browse `urls` inside a running Chromium profile with humanized scroll & dwell."""
    visited: list[dict[str, Any]] = []
    rng = random.Random()
    base_dwell = max(0.3, min(float(dwell_seconds), 20.0))
    rounds = max(1, min(int(scroll_rounds), 6))

    for raw_url in urls[:15]:
        url = validate_bookmark_url(raw_url)
        try:
            nav = cdp.navigate(profile_dir, url, wait_until="domcontentloaded", timeout=22.0)
            time.sleep(base_dwell * rng.uniform(0.55, 0.95))
            for r_idx in range(rounds):
                dy = rng.uniform(280.0, 620.0)
                cdp.scroll(profile_dir, delta_y=dy, humanize_input=True, speed=1.25)
                time.sleep(base_dwell * rng.uniform(0.35, 0.7))
                if r_idx == rounds - 1 and rng.random() < 0.45:
                    cdp.scroll(profile_dir, delta_y=-rng.uniform(120.0, 260.0), humanize_input=True, speed=1.35)
            try:
                cdp.hover(profile_dir, selector="a[href]", humanize_input=True, speed=1.4)
            except Exception:  # noqa: BLE001
                pass
            visited.append({"url": nav.get("url", url), "title": nav.get("title", ""), "ok": True})
        except Exception as exc:  # noqa: BLE001
            visited.append({"url": url, "ok": False, "error": str(exc)})

    return {
        "visited_total": len(visited),
        "succeeded": sum(1 for v in visited if v.get("ok")),
        "sites": visited,
    }
