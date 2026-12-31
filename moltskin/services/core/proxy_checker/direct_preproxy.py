"""Host direct-IP probing with caching/warmup, system proxy checks, and local pre-proxy scanning."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import socket
from threading import Lock, Thread
import time
from typing import Any

import httpx

from .. import db, proxy_settings, ssh_known_hosts
from .google_geo import probe_google_geo
from .intel import _enrich_with_local_geo, _parse_probe_response, _probe_urls_for_channel
from .routing import _facade, _system_proxy_url

_DIRECT_CACHE_TTL_SEC = 300.0
_DIRECT_FAIL_CACHE_TTL_SEC = 30.0
_direct_cache_lock = Lock()
_direct_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_direct_warm_lock = Lock()
_direct_warm_inflight = False


def cached_direct_ip(*, max_age: float | None = None) -> dict[str, Any] | None:
    """Return the freshest non-expired cached direct-IP probe result without any network I/O."""
    ttl = _DIRECT_CACHE_TTL_SEC if max_age is None else max(0.0, float(max_age))
    now = time.monotonic()
    with _direct_cache_lock:
        best: tuple[float, dict[str, Any]] | None = None
        for ts, item in _direct_cache.values():
            is_ok = bool(item.get("ok")) or item.get("status") in ("ok", "slow")
            if (now - ts) < ttl and is_ok:
                if best is None or ts > best[0]:
                    best = (ts, item)
        return dict(best[1]) if best else None


def has_fresh_direct_ip_failure(
    *,
    channel: str = "ipinfo",
    max_age: float | None = None,
) -> bool:
    """Return True if a recent direct-IP probe for the current system proxy failed within cooldown."""
    chan = (channel or "ipinfo").strip().lower() or "ipinfo"
    sys_proxy = _facade("_system_proxy_url", _system_proxy_url)()
    cache_key = f"{chan}|{sys_proxy or 'direct'}"
    ttl = _DIRECT_FAIL_CACHE_TTL_SEC if max_age is None else max(0.0, float(max_age))
    now = time.monotonic()
    with _direct_cache_lock:
        cached = _direct_cache.get(cache_key)
        if not cached:
            return False
        ts, item = cached
        return item.get("status") == "failed" and (now - ts) < ttl


def warm_direct_ip_async(channel: str = "ipinfo") -> None:
    """Refresh the host direct-IP cache asynchronously in a single deduplicated daemon thread."""
    global _direct_warm_inflight
    if not bool(db.get_setting("direct_ip_probe_enabled", True)):
        return
    with _direct_warm_lock:
        if _direct_warm_inflight:
            return
        _direct_warm_inflight = True

    def _run() -> None:
        global _direct_warm_inflight
        try:
            _facade("check_direct_ip", check_direct_ip)(channel=channel, force_refresh=False, timeout=2.5)
        except Exception:  # noqa: BLE001 - best-effort background warmup
            pass
        finally:
            with _direct_warm_lock:
                _direct_warm_inflight = False

    Thread(target=_run, daemon=True, name="moltskin-direct-ip-warm").start()


def _race_direct_probe_urls(
    probe_urls: list[str] | tuple[str, ...],
    *,
    candidate_proxy: str | None,
    timeout: float,
) -> tuple[dict[str, Any] | None, int | None, str | None]:
    """Probe direct-IP endpoints concurrently and return the first valid parsed response."""
    httpx_mod = _facade("httpx", httpx)
    parse_fn = _facade("_parse_probe_response", _parse_probe_response)
    urls = list(probe_urls)
    if not urls:
        return None, None, "未配置探测地址"
    eff_timeout = max(0.8, float(timeout))

    def _probe_one(url: str) -> tuple[dict[str, Any], int]:
        client_kwargs: dict[str, Any] = {
            "timeout": eff_timeout,
            "trust_env": False,
            "follow_redirects": True,
            "headers": {"Accept": "application/json", "User-Agent": "curl/8.7.1"},
        }
        if candidate_proxy:
            client_kwargs["proxy"] = candidate_proxy
        started = time.perf_counter()
        with httpx_mod.Client(**client_kwargs) as client:
            resp = client.get(url)
            resp.raise_for_status()
            parsed = parse_fn(resp)
            latency_ms = int((time.perf_counter() - started) * 1000)
            return parsed, latency_ms

    if len(urls) == 1:
        try:
            parsed, latency_ms = _probe_one(urls[0])
            return parsed, latency_ms, None
        except Exception as exc:  # noqa: BLE001
            return None, None, str(exc)

    last_error: str | None = None
    fallback_result: tuple[dict[str, Any], int] | None = None
    pool = ThreadPoolExecutor(max_workers=min(4, len(urls)), thread_name_prefix="moltskin-ip-probe")
    futures = [pool.submit(_probe_one, u) for u in urls]
    try:
        for fut in as_completed(futures, timeout=eff_timeout + 0.5):
            try:
                parsed, latency_ms = fut.result()
                # Prefer geo-complete responses (country + timezone) so fast
                # IP-only endpoints like checkip.amazonaws.com / ipify do not
                # poison the 5-minute direct-IP cache with country=None.
                if parsed.get("country") and parsed.get("timezone"):
                    return parsed, latency_ms, None
                if fallback_result is None:
                    fallback_result = (parsed, latency_ms)
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
    except Exception as exc:  # noqa: BLE001 - TimeoutError or transient pool error
        last_error = last_error or str(exc)
    finally:
        for fut in futures:
            fut.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
    if fallback_result is not None:
        return fallback_result[0], fallback_result[1], None
    return None, None, last_error


def check_direct_ip(
    *,
    channel: str = "ipinfo",
    force_refresh: bool = False,
    timeout: float = 3.0,
    max_age: float | None = None,
    fail_max_age: float | None = None,
) -> dict[str, Any]:
    """Probe the host machine's system-network public exit IP & country (respecting OS system proxy).

    Caches both healthy responses (default 5 min) and failed probes (default 30s) per
    ``(channel, system_proxy)`` key and races endpoints concurrently so slow/offline
    networks never stall profile launch for 15-20s.
    """
    chan = (channel or "ipinfo").strip().lower() or "ipinfo"
    sys_proxy = _facade("_system_proxy_url", _system_proxy_url)()
    cache_key = f"{chan}|{sys_proxy or 'direct'}"
    ttl = _DIRECT_CACHE_TTL_SEC if max_age is None else max(0.0, float(max_age))
    fail_ttl = (
        min(ttl, _DIRECT_FAIL_CACHE_TTL_SEC)
        if fail_max_age is None
        else max(0.0, float(fail_max_age))
    )
    now = time.monotonic()
    if not force_refresh:
        with _direct_cache_lock:
            cached = _direct_cache.get(cache_key)
            if cached:
                ts, item = cached
                age = now - ts
                if item.get("status") == "failed":
                    if age < fail_ttl:
                        return dict(item)
                elif age < ttl:
                    return dict(item)

    probe_urls = _facade("_probe_urls_for_channel", _probe_urls_for_channel)(chan)
    race_fn = _facade("_race_direct_probe_urls", _race_direct_probe_urls)
    parsed: dict[str, Any] | None = None
    last_error: str | None = None
    latency_ms: int | None = None
    used_proxy: str | None = None
    proxy_candidates: list[str | None] = [sys_proxy, None] if sys_proxy else [None]

    for candidate_proxy in proxy_candidates:
        if parsed is not None:
            break
        p_res, p_lat, p_err = race_fn(
            probe_urls,
            candidate_proxy=candidate_proxy,
            timeout=timeout,
        )
        if p_res is not None and p_lat is not None:
            parsed, latency_ms, used_proxy = p_res, p_lat, candidate_proxy
            break
        if p_err:
            last_error = p_err

    if parsed is None or latency_ms is None:
        failed_result = {
            "status": "failed",
            "exit_ip": None,
            "country": None,
            "region": None,
            "city": None,
            "timezone": None,
            "locale": None,
            "latitude": None,
            "longitude": None,
            "latency_ms": None,
            "error": last_error or "无法探测本机公网出口 IP",
        }
        with _direct_cache_lock:
            _direct_cache[cache_key] = (time.monotonic(), dict(failed_result))
        return failed_result

    if chan == "google":
        google_fn = _facade("probe_google_geo", probe_google_geo)
        parsed = {**parsed, "google_geo": google_fn(used_proxy, timeout=max(4.0, float(timeout)))}

    result = _facade("_enrich_with_local_geo", _enrich_with_local_geo)(
        parsed, latency_ms, allow_external_intel=(chan != "ipify")
    )
    with _direct_cache_lock:
        if result["status"] in ("ok", "slow"):
            _direct_cache[cache_key] = (time.monotonic(), dict(result))
    return result


def check_system_proxy(*, channel: str = "ipinfo", timeout: float = 5.0) -> dict[str, Any]:
    """Inspect OS system proxy configuration and probe connectivity strictly through it."""
    sys_proxy = _facade("_system_proxy_url", _system_proxy_url)()
    redacted = proxy_settings.redact_proxy_url(sys_proxy)
    if not sys_proxy:
        return {
            "configured": False,
            "status": "unconfigured",
            "system_proxy": None,
            "exit_ip": None,
            "country": None,
            "region": None,
            "city": None,
            "timezone": None,
            "locale": None,
            "latency_ms": None,
            "error": "未检测到本机系统代理，请先在 Clash / Surge / v2rayN 等工具中开启系统代理",
        }
    chan = (channel or "ipinfo").strip().lower() or "ipinfo"
    probe_urls = _facade("_probe_urls_for_channel", _probe_urls_for_channel)(chan)
    parsed, latency_ms, last_error = _facade("_race_direct_probe_urls", _race_direct_probe_urls)(
        probe_urls,
        candidate_proxy=sys_proxy,
        timeout=timeout,
    )
    if parsed is None or latency_ms is None:
        return {
            "configured": True,
            "status": "failed",
            "system_proxy": redacted,
            "exit_ip": None,
            "country": None,
            "region": None,
            "city": None,
            "timezone": None,
            "locale": None,
            "latency_ms": None,
            "error": last_error or f"无法通过系统代理（{redacted}）访问外网",
        }
    if chan == "google":
        google_fn = _facade("probe_google_geo", probe_google_geo)
        parsed = {**parsed, "google_geo": google_fn(sys_proxy, timeout=max(4.0, float(timeout)))}
    result = _facade("_enrich_with_local_geo", _enrich_with_local_geo)(
        parsed,
        latency_ms,
        allow_external_intel=(chan != "ipify"),
        proxy_url=sys_proxy,
        require_proxy=True,
    )
    result["configured"] = True
    result["system_proxy"] = redacted
    return result


def probe_preproxy(
    relay_url: str | None = None,
    *,
    channel: str = "ipinfo",
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Probe connectivity through an explicit pre-proxy URL, saved custom pre-proxy, or OS system proxy."""
    explicit = str(relay_url or "").strip()
    if explicit:
        target_url = proxy_settings.validate_custom_relay_url(explicit)
        source = "custom"
    else:
        custom = proxy_settings.configured_relay_url()
        if custom:
            target_url = custom
            source = "custom"
        else:
            sys_url = _facade("_system_proxy_url", _system_proxy_url)()
            target_url = sys_url or ""
            source = "system" if sys_url else "none"

    redacted = proxy_settings.redact_proxy_url(target_url) if target_url else None
    if not target_url:
        return {
            "configured": False,
            "status": "unconfigured",
            "relay_source": "none",
            "relay_url": None,
            "system_proxy": None,
            "exit_ip": None,
            "country": None,
            "region": None,
            "city": None,
            "timezone": None,
            "locale": None,
            "latency_ms": None,
            "error": "未配置自定义前置代理，且未检测到本机系统代理（可直接填写如 127.0.0.1:7897）",
        }
    chan = (channel or "ipinfo").strip().lower() or "ipinfo"
    probe_urls = _facade("_probe_urls_for_channel", _probe_urls_for_channel)(chan)
    parsed_relay = proxy_settings.parse_relay_url(target_url)
    bridge = None
    eff_candidate = target_url
    try:
        if parsed_relay and parsed_relay["protocol"] in ("socks5-tls", "ssh"):
            from ..proxy_bridge import ProxyBridge

            bridge_cls = _facade("ProxyBridge", ProxyBridge)
            bridge = bridge_cls(parsed_relay, relay_mode="off").start()
            eff_candidate = bridge.url
        parsed, latency_ms, last_error = _facade("_race_direct_probe_urls", _race_direct_probe_urls)(
            probe_urls,
            candidate_proxy=eff_candidate,
            timeout=timeout,
        )
        if parsed is None and bridge is not None and bridge.last_error:
            last_error = bridge.last_error
        if parsed is None or latency_ms is None:
            return {
                "configured": True,
                "status": "failed",
                "relay_source": source,
                "relay_url": redacted,
                "system_proxy": redacted,
                "exit_ip": None,
                "country": None,
                "region": None,
                "city": None,
                "timezone": None,
                "locale": None,
                "latency_ms": None,
                "error": last_error or f"无法通过前置代理（{redacted}）访问外网",
                "ssh_host_key_change": ssh_known_hosts.refusal_in(last_error),
            }
        if chan == "google":
            google_fn = _facade("probe_google_geo", probe_google_geo)
            parsed = {**parsed, "google_geo": google_fn(eff_candidate, timeout=max(4.0, float(timeout)))}
        result = _facade("_enrich_with_local_geo", _enrich_with_local_geo)(
            parsed,
            latency_ms,
            allow_external_intel=(chan != "ipify"),
            proxy_url=eff_candidate,
            require_proxy=True,
        )
    finally:
        if bridge is not None:
            bridge.close()
    result["configured"] = True
    result["relay_source"] = source
    result["relay_url"] = redacted
    result["system_proxy"] = redacted
    return result


def _is_loopback_port_open(port: int, timeout: float = 0.15) -> bool:
    sock_mod = _facade("socket", socket)
    try:
        with sock_mod.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def detect_local_preproxies(*, timeout: float = 0.15) -> dict[str, Any]:
    """Fast loopback-only scan for listening local proxy ports (Clash Verge / Clash / Surge / v2rayN)."""
    sys_url = _facade("_system_proxy_url", _system_proxy_url)()
    port_open_fn = _facade("_is_loopback_port_open", _is_loopback_port_open)
    sys_parsed = proxy_settings.parse_relay_url(sys_url) if sys_url else None
    found: list[dict[str, Any]] = []
    seen_ports: set[int] = set()

    if sys_parsed and sys_parsed["host"].strip("[]").lower() in ("127.0.0.1", "localhost", "::1"):
        sp = int(sys_parsed["port"])
        if port_open_fn(sp, timeout=timeout):
            seen_ports.add(sp)
            found.append({
                "url": f"{sys_parsed['protocol']}://127.0.0.1:{sp}",
                "protocol": sys_parsed["protocol"],
                "host": "127.0.0.1",
                "port": sp,
                "label": "当前系统代理",
                "is_system_proxy": True,
            })

    candidates = [c for c in proxy_settings.LOCAL_PREPROXY_CANDIDATES if c[0] not in seen_ports]
    open_ports: set[int] = set()
    if candidates:
        with ThreadPoolExecutor(max_workers=min(12, len(candidates))) as pool:
            futs = {pool.submit(port_open_fn, port, timeout): port for port, _, _ in candidates}
            for fut in as_completed(futs):
                try:
                    if fut.result():
                        open_ports.add(futs[fut])
                except Exception:  # noqa: BLE001
                    pass

    for port, proto, label in candidates:
        if port in open_ports:
            found.append({
                "url": f"{proto}://127.0.0.1:{port}",
                "protocol": proto,
                "host": "127.0.0.1",
                "port": port,
                "label": label,
                "is_system_proxy": False,
            })

    return {
        "system_proxy_url": proxy_settings.redact_proxy_url(sys_url),
        "candidates": found,
    }
