"""Target proxy probing (direct and relay-bridge fallback) and SQLite persistence."""

from __future__ import annotations

import time
from typing import Any

import httpx

from .. import db, geoip, proxy_settings, ssh_known_hosts
from ..proxy_bridge import ProxyBridge
from ..proxy_settings import normalize_host
from ..secret_store import decrypt
from ..ssh_tunnel import validate_ssh_private_key
from .google_geo import probe_google_geo
from .intel import _enrich_with_local_geo, _parse_probe_response, _probe_urls_for_channel
from .routing import _facade, _proxy_url, _system_proxy_url


def _is_proxy_auth_error(exc_or_text: Any) -> bool:
    text = str(exc_or_text or "").lower()
    return any(
        needle in text
        for needle in (
            "invalid username/password",
            "407",
            "proxy authentication required",
            "认证失败",
            "不支持所选认证方式",
            "凭据过长",
            "ssh 私钥",
            "ssh 代理缺少用户名",
            "permission denied",
            "主机密钥已变更",
        )
    )


def _is_proxy_connect_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionRefusedError, ConnectionResetError)):
        return True
    if isinstance(exc, httpx.ProxyError) and not _is_proxy_auth_error(exc):
        text = str(exc).lower()
        return any(
            needle in text
            for needle in (
                "connection refused",
                "errno 61",
                "10061",
                "timed out",
                "reset by peer",
                "network is unreachable",
                "host is unreachable",
            )
        )
    text = str(exc).lower()
    return any(
        needle in text
        for needle in (
            "connection refused",
            "errno 61",
            "10061",
            "errno 51",
            "errno 65",
            "errno 54",
            "reset by peer",
            "timed out",
        )
    )


def _friendly_proxy_error(
    raw_error: str | None,
    *,
    relay_mode: str,
    sys_proxy: str | None,
    tried_relay: bool,
    can_relay: bool,
) -> str:
    msg = (raw_error or "代理探测失败").strip()
    low = msg.lower()
    if _is_proxy_auth_error(msg):
        if msg.startswith("前置 SSH 隧道"):
            return msg
        suffix = "（已通过前置代理中转连上目标节点）" if tried_relay else ""
        if "认证失败" in msg:
            return f"{msg}{suffix}"
        return f"代理账号或密码验证失败{suffix}：{msg}"
    if any(k in low for k in ("connection refused", "errno 61", "10061")):
        if relay_mode == "off" and sys_proxy and can_relay:
            return (
                f"{msg}（目标端口未开放或该海外代理禁止国内直连；检测到本机系统代理 "
                f"{proxy_settings.redact_proxy_url(sys_proxy)}，可在「设置 → 代理与安全」开启「使用系统代理连接代理」）"
            )
        if not tried_relay and not sys_proxy:
            return (
                f"{msg}（目标端口未开放，或该海外代理禁止国内直连；"
                "若使用海外住宅/静态代理，请先开启本机代理软件的系统代理或 TUN 模式后重试）"
            )
    if tried_relay and "拒绝中转连接" in msg:
        return (
            f"{msg}（当前前置代理可能未开放该落地代理端口；可在该代理的「前置」配置中切换其他前置代理，或改为「强制直连（跳过全局前置）」）"
        )
    return msg


def _probe_via_direct_client(
    proxy_url: str,
    probe_urls: list[str],
    *,
    connect_timeout: float = 12.0,
    include_google: bool = False,
) -> tuple[dict[str, Any] | None, int | None, str | None, bool, bool]:
    """Return ``(parsed, latency_ms, last_error, is_auth_err, is_connect_err)``."""
    httpx_mod = _facade("httpx", httpx)
    parse_fn = _facade("_parse_probe_response", _parse_probe_response)
    parsed: dict[str, Any] | None = None
    last_error: str | None = None
    latency_ms: int | None = None
    is_auth_err = False
    is_connect_err = False
    timeout = httpx_mod.Timeout(12.0, connect=connect_timeout)
    try:
        with httpx_mod.Client(
            proxy=proxy_url,
            timeout=timeout,
            trust_env=False,
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": "curl/8.7.1"},
        ) as client:
            for url in probe_urls:
                started = time.perf_counter()
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    parsed = parse_fn(resp)
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    break
                except Exception as exc:  # noqa: BLE001
                    last_error = str(exc)
                    if _is_proxy_auth_error(exc):
                        is_auth_err = True
                        break
                    if _is_proxy_connect_error(exc):
                        is_connect_err = True
                        break
    except Exception as exc:  # noqa: BLE001
        last_error = str(exc)
        is_auth_err = _is_proxy_auth_error(exc)
        is_connect_err = (not is_auth_err) and _is_proxy_connect_error(exc)
    if parsed is not None and include_google:
        google_fn = _facade("probe_google_geo", probe_google_geo)
        parsed = {**parsed, "google_geo": google_fn(proxy_url, timeout=6.0)}
    return parsed, latency_ms, last_error, is_auth_err, is_connect_err


def _probe_via_direct_bridge(
    proxy_cfg: dict[str, Any],
    probe_urls: list[str],
    *,
    connect_timeout: float = 12.0,
    include_google: bool = False,
) -> tuple[dict[str, Any] | None, int | None, str | None, bool, bool]:
    """对 httpx 不原生支持的协议（如 socks5-tls、ssh）通过本地直连 ProxyBridge 执行探测。"""
    httpx_mod = _facade("httpx", httpx)
    bridge_cls = _facade("ProxyBridge", ProxyBridge)
    parse_fn = _facade("_parse_probe_response", _parse_probe_response)
    bridge = bridge_cls(proxy_cfg, relay_mode="off")
    parsed: dict[str, Any] | None = None
    last_error: str | None = None
    latency_ms: int | None = None
    is_auth_err = False
    is_connect_err = False
    timeout = httpx_mod.Timeout(12.0, connect=connect_timeout)
    try:
        bridge.start()
        with httpx_mod.Client(
            proxy=bridge.url,
            timeout=timeout,
            trust_env=False,
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": "curl/8.7.1"},
        ) as client:
            for url in probe_urls:
                bridge.last_error = None
                started = time.perf_counter()
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    parsed = parse_fn(resp)
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    break
                except Exception as exc:  # noqa: BLE001
                    bridge_err = bridge.last_error
                    last_error = bridge_err or str(exc)
                    if _is_proxy_auth_error(last_error):
                        is_auth_err = True
                        break
                    if (bridge_err and "连接上游代理失败" in bridge_err) or _is_proxy_connect_error(exc):
                        is_connect_err = True
                        break
        if parsed is not None and include_google:
            google_fn = _facade("probe_google_geo", probe_google_geo)
            parsed = {**parsed, "google_geo": google_fn(bridge.url, timeout=6.0)}
    except Exception as exc:  # noqa: BLE001
        last_error = bridge.last_error or str(exc)
        is_auth_err = _is_proxy_auth_error(last_error)
        is_connect_err = (not is_auth_err) and (
            ("连接上游代理失败" in last_error) or _is_proxy_connect_error(exc)
        )
    finally:
        bridge.close()
    return parsed, latency_ms, last_error, is_auth_err, is_connect_err


def _probe_via_relay_bridge(
    proxy_cfg: dict[str, Any],
    probe_urls: list[str],
    *,
    relay_url: str,
    relay_config: dict[str, Any] | None = None,
    allow_local_relay: bool = False,
    include_google: bool = False,
) -> tuple[dict[str, Any] | None, int | None, str | None, bool]:
    """Probe target proxy chained through ``relay_url`` / ``relay_config`` via an ephemeral ProxyBridge.

    Returns ``(parsed, latency_ms, last_error, relay_hop_failed)``.
    """
    httpx_mod = _facade("httpx", httpx)
    bridge_cls = _facade("ProxyBridge", ProxyBridge)
    parse_fn = _facade("_parse_probe_response", _parse_probe_response)
    bridge_kw: dict[str, Any] = {
        "relay_mode": "always",
        "relay_url": relay_url,
        "allow_local_relay": allow_local_relay,
    }
    if relay_config is not None:
        bridge_kw["relay_config"] = relay_config
    bridge = bridge_cls(proxy_cfg, **bridge_kw)
    parsed: dict[str, Any] | None = None
    last_error: str | None = None
    latency_ms: int | None = None
    relay_hop_failed = False
    try:
        bridge.start()
        with httpx_mod.Client(
            proxy=bridge.url,
            timeout=12.0,
            trust_env=False,
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": "curl/8.7.1"},
        ) as client:
            for url in probe_urls:
                bridge.last_error = None
                started = time.perf_counter()
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    parsed = parse_fn(resp)
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    break
                except Exception as exc:  # noqa: BLE001
                    bridge_err = bridge.last_error
                    last_error = bridge_err or str(exc)
                    if bridge_err and (
                        bridge_err.startswith("连接系统代理")
                        or bridge_err.startswith("连接前置 SSH 隧道")
                    ):
                        relay_hop_failed = True
                        break
                    if _is_proxy_auth_error(last_error) or (
                        bridge_err
                        and (
                            "系统代理拒绝" in bridge_err
                            or "连接上游代理失败" in bridge_err
                            or "前置 SSH 隧道" in bridge_err
                        )
                    ):
                        break
        if parsed is not None and include_google:
            google_fn = _facade("probe_google_geo", probe_google_geo)
            parsed = {**parsed, "google_geo": google_fn(bridge.url, timeout=6.0)}
    except Exception as exc:  # noqa: BLE001
        last_error = bridge.last_error or str(exc)
        if last_error.startswith("连接系统代理") or last_error.startswith("连接前置 SSH 隧道"):
            relay_hop_failed = True
    finally:
        bridge.close()
    return parsed, latency_ms, last_error, relay_hop_failed


def check_proxy(
    protocol: str,
    host: str,
    port: int,
    username: str | None = None,
    password: str | None = None,
    *,
    ssh_private_key: str | None = None,
    ssh_passphrase: str | None = None,
    channel: str | None = None,
    relay_mode: str | None = None,
    relay_url: str | None = None,
    relay_proxy_id: str | None = None,
    proxy_id: str | None = None,
    allow_local_relay: bool = False,
) -> dict[str, Any]:
    failed: dict[str, Any] = {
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
        "via_system_proxy": False,
        "system_proxy": None,
        "error": None,
    }
    proxy_url_fn = _facade("_proxy_url", _proxy_url)
    sys_proxy_fn = _facade("_system_proxy_url", _system_proxy_url)
    urls_fn = _facade("_probe_urls_for_channel", _probe_urls_for_channel)
    direct_fn = _facade("_probe_via_direct_client", _probe_via_direct_client)
    relay_fn = _facade("_probe_via_relay_bridge", _probe_via_relay_bridge)
    enrich_fn = _facade("_enrich_with_local_geo", _enrich_with_local_geo)

    try:
        plain_password = decrypt(password)
        plain_ssh_key = decrypt(ssh_private_key) or ""
        plain_ssh_passphrase = decrypt(ssh_passphrase) or ""
        proxy_url = proxy_url_fn(protocol, host, int(port), username or None, plain_password)
        clean_host = normalize_host(host)
        scheme = proxy_settings.normalize_proxy_protocol(protocol, "http")
        if scheme == "ssh":
            if not (username or "").strip():
                raise ValueError("SSH 代理必须填写用户名（如 root / ubuntu）")
            if plain_ssh_key:
                plain_ssh_key = validate_ssh_private_key(plain_ssh_key, plain_ssh_passphrase)
            if not plain_password and not plain_ssh_key:
                raise ValueError("SSH 代理请填写密码或 SSH 私钥")
        preproxy_port = proxy_settings.socks5_preproxy_port(scheme, clean_host)
    except ValueError as exc:
        failed["error"] = str(exc)
        return failed

    relay_source = "none"
    sys_proxy_cfg: dict[str, Any] | None = None
    if preproxy_port is not None:
        eff_relay_mode = "always"
        sys_proxy = f"http://127.0.0.1:{preproxy_port}"
        can_relay = True
        allow_local_relay = True
    else:
        eff_relay_mode, sys_proxy_cfg, relay_source = proxy_settings.resolve_proxy_relay_config(
            {"id": proxy_id} if proxy_id else None,
            relay_mode_override=relay_mode,
            relay_url_override=relay_url,
            relay_proxy_id_override=relay_proxy_id,
            system_proxy_override=sys_proxy_fn(),
        )
        sys_proxy = proxy_settings.relay_config_to_url(sys_proxy_cfg)
        can_relay = proxy_settings.can_relay_target(
            clean_host, int(port), sys_proxy_cfg or sys_proxy, allow_local=allow_local_relay
        )
    proxy_cfg = {
        "protocol": scheme,
        "host": clean_host,
        "port": int(port),
        "username": username or None,
        "password": plain_password,
        "ssh_private_key": plain_ssh_key,
        "ssh_passphrase": plain_ssh_passphrase,
    }

    probe_urls = urls_fn(channel)
    include_google = (channel or "").strip().lower() == "google"
    parsed: dict[str, Any] | None = None
    last_error: str | None = None
    latency_ms: int | None = None
    via_system_proxy = False
    tried_relay = False

    def _call_direct(p_url: str, urls: list[str], *, c_timeout: float | None = None):
        kw: dict[str, Any] = {}
        if c_timeout is not None:
            kw["connect_timeout"] = c_timeout
        if include_google:
            kw["include_google"] = True
        return direct_fn(p_url, urls, **kw)

    def _call_relay(p_cfg: dict[str, Any], urls: list[str], *, r_url: str, allow_loc: bool):
        kw: dict[str, Any] = {"relay_url": r_url, "allow_local_relay": allow_loc}
        if sys_proxy_cfg is not None and sys_proxy_cfg.get("protocol") == "ssh":
            kw["relay_config"] = sys_proxy_cfg
        if include_google:
            kw["include_google"] = True
        return relay_fn(p_cfg, urls, **kw)

    explicit_always = (
        proxy_settings.normalize_per_proxy_relay_mode(relay_mode, default="inherit") == "always"
    )
    inherited_local_direct = (
        eff_relay_mode == "always"
        and not explicit_always
        and relay_source not in ("proxy_node", "proxy_custom", "proxy_node_missing", "proxy_custom_invalid")
        and proxy_settings.is_local_or_non_global_host(clean_host)
        and not allow_local_relay
    )

    if eff_relay_mode == "always" and not inherited_local_direct:
        if not (can_relay and sys_proxy):
            if relay_source == "proxy_node_missing":
                last_error = "专属前置代理节点不存在或无法解析（always 策略拒绝静默直连）"
            elif relay_source == "proxy_custom_invalid":
                last_error = "专属前置代理地址无效（always 策略拒绝静默直连）"
            elif sys_proxy and not can_relay:
                last_error = "目标代理无法经指定前置代理中转（可能指向回环/本地或与前置地址相同，always 策略拒绝静默直连）"
            else:
                last_error = "已配置始终经前置代理中转，但当前未检测到可用前置代理（always 策略拒绝静默直连）"
        else:
            tried_relay = True
            parsed, latency_ms, last_error, _ = _call_relay(
                proxy_cfg, probe_urls, r_url=sys_proxy, allow_loc=allow_local_relay
            )
            if parsed is not None:
                via_system_proxy = True
                proxy_settings.mark_relay_hint(clean_host, int(port))
    elif eff_relay_mode == "auto" and can_relay and sys_proxy and proxy_settings.has_relay_hint(clean_host, int(port)):
        tried_relay = True
        parsed, latency_ms, last_error, relay_hop_failed = _call_relay(
            proxy_cfg, probe_urls, r_url=sys_proxy, allow_loc=allow_local_relay
        )
        if parsed is not None:
            via_system_proxy = True
            proxy_settings.mark_relay_hint(clean_host, int(port))
        elif relay_hop_failed:
            # System proxy appears unreachable now; fall back to direct once.
            proxy_settings.clear_relay_hint(clean_host, int(port))
            tried_relay = False
            if scheme in ("socks5-tls", "ssh"):
                parsed, latency_ms, last_error, _, _ = _probe_via_direct_bridge(
                    proxy_cfg, probe_urls, include_google=include_google
                )
            else:
                parsed, latency_ms, last_error, _, _ = _call_direct(proxy_url, probe_urls)
    else:
        connect_timeout = 5.0 if (eff_relay_mode == "auto" and can_relay and sys_proxy) else 12.0
        if scheme in ("socks5-tls", "ssh"):
            parsed, latency_ms, last_error, is_auth_err, is_connect_err = _probe_via_direct_bridge(
                proxy_cfg, probe_urls, connect_timeout=connect_timeout, include_google=include_google
            )
        else:
            parsed, latency_ms, last_error, is_auth_err, is_connect_err = _call_direct(
                proxy_url, probe_urls, c_timeout=connect_timeout
            )
        if parsed is None and eff_relay_mode == "auto" and can_relay and sys_proxy and not is_auth_err and is_connect_err:
            tried_relay = True
            r_parsed, r_lat, r_err, relay_hop_failed = _call_relay(
                proxy_cfg, probe_urls, r_url=sys_proxy, allow_loc=allow_local_relay
            )
            if r_parsed is not None:
                parsed, latency_ms = r_parsed, r_lat
                via_system_proxy = True
                proxy_settings.mark_relay_hint(clean_host, int(port))
            elif r_err and not relay_hop_failed:
                # Surface the real target-proxy error reached through relay (e.g. wrong password)
                last_error = r_err

    if parsed is None or latency_ms is None:
        diag_sys_proxy = sys_proxy
        diag_can_relay = can_relay
        if eff_relay_mode == "off" and not diag_sys_proxy:
            diag_sys_proxy = (
                (relay_url if relay_url else None)
                or proxy_settings.configured_relay_url()
                or sys_proxy_fn()
            )
            diag_can_relay = proxy_settings.can_relay_target(
                clean_host, int(port), diag_sys_proxy, allow_local=allow_local_relay
            )
        failed["error"] = _friendly_proxy_error(
            last_error,
            relay_mode=eff_relay_mode,
            sys_proxy=diag_sys_proxy,
            tried_relay=tried_relay,
            can_relay=diag_can_relay,
        )
        if refusal := ssh_known_hosts.refusal_in(last_error):
            failed["error"] = last_error
            failed["ssh_host_key_change"] = refusal
        return failed

    result = enrich_fn(
        parsed,
        latency_ms,
        allow_external_intel=(channel or "").strip().lower() != "ipify",
        proxy_url=proxy_url,
        require_proxy=True,
    )
    result["via_system_proxy"] = via_system_proxy
    result["system_proxy"] = proxy_settings.redact_proxy_url(sys_proxy) if via_system_proxy else None
    result["relay_source"] = (
        ("custom" if preproxy_port is not None else relay_source) if via_system_proxy else None
    )
    return result


def check_and_save(
    proxy: dict[str, Any],
    *,
    channel: str | None = None,
    exclude_profile_id: str | None = None,
    save_on_failure: bool = True,
) -> dict[str, Any]:
    check_fn = _facade("check_proxy", check_proxy)
    check_kwargs: dict[str, Any] = {"channel": channel}
    px_relay_mode = proxy_settings.normalize_per_proxy_relay_mode(proxy.get("relay_mode"), default="inherit")
    px_relay_url = str(proxy.get("relay_url") or "").strip()
    px_relay_node = str(proxy.get("relay_proxy_id") or "").strip()
    if px_relay_mode != "inherit" or px_relay_url or px_relay_node:
        check_kwargs["relay_mode"] = px_relay_mode
        if px_relay_url:
            check_kwargs["relay_url"] = px_relay_url
        if px_relay_node:
            check_kwargs["relay_proxy_id"] = px_relay_node
        if proxy.get("id"):
            check_kwargs["proxy_id"] = proxy["id"]
    if proxy.get("ssh_private_key"):
        check_kwargs["ssh_private_key"] = proxy.get("ssh_private_key")
    if proxy.get("ssh_passphrase"):
        check_kwargs["ssh_passphrase"] = proxy.get("ssh_passphrase")
    result = check_fn(
        proxy["protocol"],
        proxy["host"],
        proxy["port"],
        proxy.get("username"),
        proxy.get("password"),
        **check_kwargs,
    )
    is_ok = result["status"] in ("ok", "slow")
    if is_ok and not result.get("timezone") and result.get("country"):
        result["timezone"] = geoip.timezone_for_country(result.get("country")) or None
    language = geoip.locale_for_country(result.get("country"), result.get("locale"))
    if is_ok or save_on_failure:
        has_google = "google_status" in result
        prev_exit_ip = (proxy.get("exit_ip") or "").strip()
        new_exit_ip = (result.get("exit_ip") or "").strip()
        ip_rotated = bool(is_ok and prev_exit_ip and new_exit_ip and prev_exit_ip != new_exit_ip)
        with db.session() as conn:
            if has_google:
                raw_cap = result.get("google_captcha")
                cap_int = None if raw_cap is None else (1 if raw_cap else 0)
                conn.execute(
                    "UPDATE proxies SET status=?, exit_ip=?, country=?, timezone=?, latitude=?, longitude=?, "
                    "latency_ms=?, isp_org=?, ip_type=?, purity_score=?, usage_label=?, "
                    "google_country=?, google_status=?, google_captcha=?, last_checked_at=?, updated_at=? WHERE id=?",
                    (
                        result["status"],
                        result["exit_ip"],
                        result["country"],
                        result["timezone"],
                        result["latitude"],
                        result["longitude"],
                        result["latency_ms"],
                        result.get("isp_org"),
                        result.get("ip_type"),
                        result.get("purity_score"),
                        result.get("usage_label"),
                        result.get("google_country"),
                        result.get("google_status"),
                        cap_int,
                        db.now(),
                        db.now(),
                        proxy["id"],
                    ),
                )
            elif ip_rotated:
                conn.execute(
                    "UPDATE proxies SET status=?, exit_ip=?, country=?, timezone=?, latitude=?, longitude=?, "
                    "latency_ms=?, isp_org=?, ip_type=?, purity_score=?, usage_label=?, "
                    "google_country=NULL, google_status=NULL, google_captcha=NULL, last_checked_at=?, updated_at=? WHERE id=?",
                    (
                        result["status"],
                        result["exit_ip"],
                        result["country"],
                        result["timezone"],
                        result["latitude"],
                        result["longitude"],
                        result["latency_ms"],
                        result.get("isp_org"),
                        result.get("ip_type"),
                        result.get("purity_score"),
                        result.get("usage_label"),
                        db.now(),
                        db.now(),
                        proxy["id"],
                    ),
                )
            else:
                conn.execute(
                    "UPDATE proxies SET status=?, exit_ip=?, country=?, timezone=?, latitude=?, longitude=?, "
                    "latency_ms=?, isp_org=?, ip_type=?, purity_score=?, usage_label=?, last_checked_at=?, updated_at=? WHERE id=?",
                    (
                        result["status"],
                        result["exit_ip"],
                        result["country"],
                        result["timezone"],
                        result["latitude"],
                        result["longitude"],
                        result["latency_ms"],
                        result.get("isp_org"),
                        result.get("ip_type"),
                        result.get("purity_score"),
                        result.get("usage_label"),
                        db.now(),
                        db.now(),
                        proxy["id"],
                    ),
                )
            # Keep auto-following profiles (`locale_auto = 1`) synchronized whenever the proxy's
            # exit region changes (e.g. rotating residential or switched upstream node), while
            # preserving explicit operator overrides (`locale_auto = 0`) and avoiding mutating
            # a profile mid-launch (`exclude_profile_id`).
            if is_ok and (result.get("timezone") or language):
                params: list[Any] = [
                    result.get("timezone") or "",
                    result.get("timezone") or "",
                    language or "",
                    language or "",
                    db.now(),
                    proxy["id"],
                ]
                extra_where = ""
                if exclude_profile_id:
                    extra_where = " AND id != ?"
                    params.append(exclude_profile_id)
                conn.execute(
                    "UPDATE profiles SET "
                    "browser_timezone = CASE WHEN ? != '' THEN ? ELSE browser_timezone END, "
                    "browser_language = CASE WHEN ? != '' THEN ? ELSE browser_language END, "
                    "updated_at = ? "
                    f"WHERE proxy_id = ? AND engine = 'chromium' AND COALESCE(locale_auto, 1) = 1{extra_where}",
                    tuple(params),
                )
    result["id"] = proxy["id"]
    return result
