"""Shared CDP pointer, keyboard, click, hover, drag, scroll & control-locator operations."""

from __future__ import annotations

import time
from typing import Any

from moltskin.input_mode import InputModeDecision, resolve_input_mode

from .. import frame_controls, humanize
from ..cdp_common import (
    CDPError,
    _KEY_DEFS,
    _button_mask,
    _emit_cursor,
    _locate_selector_js,
)
from .runner import (
    attach_page,
    call,
    eval_isolated,
    frame_op,
    page_targets,
    profile_dir,
    send_async,
    sleep,
    watch_input_dialogs,
)


def resolve_target_input_mode(target: dict[str, Any] | None, humanize_input: bool | str | None) -> InputModeDecision:
    """Resolve explicit/auto input mode against the attached CDP target URL."""
    url = str(target.get("url") or "") if isinstance(target, dict) else ""
    try:
        return resolve_input_mode(url, mode=humanize_input, default="auto")
    except ValueError as exc:
        raise CDPError("INVALID_INPUT_MODE", str(exc), 422) from exc


def locate_control_op(
    sid: str,
    target_id: str,
    selector: str,
    *,
    jitter: bool,
    check_occlusion: bool = True,
    check_disabled: bool = True,
    check_readonly: bool = False,
):
    if selector.startswith(frame_controls.PREFIX):
        return (yield frame_op(frame_controls.locate(sid, target_id, selector)))
    return (
        yield eval_isolated(
            sid,
            _locate_selector_js(
                selector,
                jitter=jitter,
                check_occlusion=check_occlusion,
                check_disabled=check_disabled,
                check_readonly=check_readonly,
            ),
        )
    )


def raise_if_locate_invalid(pos: dict[str, Any] | None, selector: str, *, kind: str = "目标元素") -> dict[str, Any]:
    if pos is None:
        raise CDPError("ELEMENT_NOT_FOUND", f"未找到匹配{kind}：{selector}", 404)
    if pos.get("stale"):
        raise CDPError("STALE_ELEMENT_REF", f"页面已变化或{kind}引用已失效（{selector}），请重新获取快照后再操作", 409)
    if pos.get("hidden"):
        raise CDPError("ELEMENT_HIDDEN", f"{kind}不可见：{selector}", 422)
    if pos.get("disabled"):
        raise CDPError("ELEMENT_DISABLED", f"{kind}已禁用，无法操作：{selector}", 422)
    if pos.get("readonly"):
        raise CDPError("NOT_EDITABLE", f"{kind}为只读状态：{selector}", 422)
    if pos.get("occluded"):
        raise CDPError("ELEMENT_OCCLUDED", f"{kind}被其他元素或弹窗遮挡（{selector}），请先处理遮挡或重新获取快照", 409)
    return pos


_VIEWPORT_DPR_EXPR = (
    "({w: Math.max(1, window.innerWidth || 1280), "
    "h: Math.max(1, window.innerHeight || 800), "
    "dpr: Number(window.devicePixelRatio || 1)})"
)


def _read_viewport_dpr_op(sid: str):
    vp = (yield eval_isolated(sid, _VIEWPORT_DPR_EXPR)) or {}
    if not isinstance(vp, dict):
        vp = {}
    return (
        float(vp.get("w") or 1280.0),
        float(vp.get("h") or 800.0),
        float(vp.get("dpr") or 1.0),
    )


def move_cursor_op(
    sid: str,
    target_id: str,
    end_x: float,
    end_y: float,
    *,
    humanized: bool = True,
    speed: float = 1.0,
    target_width: float = 36.0,
    viewport_w: float = 1280.0,
    viewport_h: float = 800.0,
    dpr: float = 1.0,
    buttons: int = 0,
    button_name: str = "none",
):
    """Move cursor to `(end_x, end_y)`, optionally streaming a humanized Bézier/Fitts trajectory."""
    pdir = yield profile_dir()
    profile_key = str(pdir)
    if not humanized:
        params: dict[str, Any] = {
            "type": "mouseMoved",
            "x": end_x,
            "y": end_y,
            "button": button_name,
            "buttons": buttons,
        }
        if buttons != 0:
            params["force"] = 0.5
        yield call("Input.dispatchMouseEvent", params, session_id=sid)
        humanize.update_cursor(profile_key, target_id, end_x, end_y)
        _emit_cursor(profile_key, end_x, end_y, viewport_w, viewport_h, pressed=(buttons != 0))
        return 1

    end_x = humanize.quantize_coord(end_x, dpr)
    end_y = humanize.quantize_coord(end_y, dpr)
    start_x, start_y = humanize.get_or_seed_cursor(profile_key, target_id, viewport_w, viewport_h, dpr=dpr)
    samples = humanize.generate_mouse_trajectory(
        (start_x, start_y),
        (end_x, end_y),
        target_width=target_width,
        speed=speed,
        allow_overshoot=(buttons == 0),
        dpr=dpr,
    )
    start_params: dict[str, Any] = {
        "type": "mouseMoved",
        "x": start_x,
        "y": start_y,
        "button": button_name,
        "buttons": buttons,
    }
    if buttons != 0:
        start_params["force"] = 0.5
    yield send_async("Input.dispatchMouseEvent", start_params, session_id=sid)
    _emit_cursor(profile_key, start_x, start_y, viewport_w, viewport_h, pressed=(buttons != 0))
    last_idx = len(samples) - 1
    for idx, sample in enumerate(samples):
        if sample.dt > 0:
            yield sleep(sample.dt)
        params = {"type": "mouseMoved", "x": sample.x, "y": sample.y, "button": button_name, "buttons": buttons}
        if buttons != 0:
            params["force"] = 0.5
        if idx < last_idx:
            yield send_async("Input.dispatchMouseEvent", params, session_id=sid)
        else:
            yield call("Input.dispatchMouseEvent", params, session_id=sid)
        _emit_cursor(profile_key, sample.x, sample.y, viewport_w, viewport_h, pressed=(buttons != 0))
    humanize.update_cursor(profile_key, target_id, end_x, end_y)
    return len(samples) + 1


def dispatch_click_op(
    sid: str,
    target_id: str,
    x: float,
    y: float,
    *,
    button: str = "left",
    click_count: int = 1,
    humanized: bool = True,
    speed: float = 1.0,
    target_width: float = 36.0,
    viewport_w: float = 1280.0,
    viewport_h: float = 800.0,
    dpr: float = 1.0,
):
    btn, mask = _button_mask(button)
    if humanized:
        x = humanize.quantize_coord(x, dpr)
        y = humanize.quantize_coord(y, dpr)
    moves = yield from move_cursor_op(
        sid,
        target_id,
        x,
        y,
        humanized=humanized,
        speed=speed,
        target_width=target_width,
        viewport_w=viewport_w,
        viewport_h=viewport_h,
        dpr=dpr,
    )
    clicks = max(1, min(int(click_count), 3))
    if not humanized:
        pdir = yield profile_dir()
        _emit_cursor(pdir, x, y, viewport_w, viewport_h, pressed=True)
        try:
            for idx in range(1, clicks + 1):
                released = False
                yield call(
                    "Input.dispatchMouseEvent",
                    {
                        "type": "mousePressed",
                        "x": x,
                        "y": y,
                        "button": btn,
                        "buttons": mask,
                        "clickCount": idx,
                        "force": 0.5,
                    },
                    session_id=sid,
                )
                try:
                    yield call(
                        "Input.dispatchMouseEvent",
                        {"type": "mouseReleased", "x": x, "y": y, "button": btn, "buttons": 0, "clickCount": idx},
                        session_id=sid,
                    )
                    released = True
                finally:
                    if not released:
                        try:
                            yield call(
                                "Input.dispatchMouseEvent",
                                {"type": "mouseReleased", "x": x, "y": y, "button": btn, "buttons": 0, "clickCount": idx},
                                session_id=sid,
                            )
                        except Exception:  # noqa: BLE001
                            pass
        finally:
            _emit_cursor(pdir, x, y, viewport_w, viewport_h, pressed=False)
        return moves

    pdir = yield profile_dir()
    timings = humanize.sample_click_timings(speed=speed, dpr=dpr)
    yield sleep(timings["pre_press_sec"])
    cur_x, cur_y = x, y
    for idx in range(1, clicks + 1):
        _emit_cursor(pdir, cur_x, cur_y, viewport_w, viewport_h, pressed=True)
        released = False
        try:
            yield call(
                "Input.dispatchMouseEvent",
                {
                    "type": "mousePressed",
                    "x": cur_x,
                    "y": cur_y,
                    "button": btn,
                    "buttons": mask,
                    "clickCount": idx,
                    "force": 0.5,
                },
                session_id=sid,
            )
            try:
                if idx == 1 and (timings["slip_dx"] or timings["slip_dy"]):
                    yield sleep(timings["hold_sec"] * 0.45)
                    cur_x = humanize.quantize_coord(cur_x + timings["slip_dx"], dpr)
                    cur_y = humanize.quantize_coord(cur_y + timings["slip_dy"], dpr)
                    yield call(
                        "Input.dispatchMouseEvent",
                        {
                            "type": "mouseMoved",
                            "x": cur_x,
                            "y": cur_y,
                            "button": btn,
                            "buttons": mask,
                            "force": 0.5,
                        },
                        session_id=sid,
                    )
                    _emit_cursor(pdir, cur_x, cur_y, viewport_w, viewport_h, pressed=True)
                    moves += 1
                    yield sleep(timings["hold_sec"] * 0.55)
                else:
                    yield sleep(timings["hold_sec"])
                yield call(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseReleased", "x": cur_x, "y": cur_y, "button": btn, "buttons": 0, "clickCount": idx},
                    session_id=sid,
                )
                released = True
            finally:
                if not released:
                    try:
                        yield call(
                            "Input.dispatchMouseEvent",
                            {"type": "mouseReleased", "x": cur_x, "y": cur_y, "button": btn, "buttons": 0, "clickCount": idx},
                            session_id=sid,
                        )
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            _emit_cursor(pdir, cur_x, cur_y, viewport_w, viewport_h, pressed=False)
        if idx < clicks:
            yield sleep(timings["inter_click_sec"])
    humanize.update_cursor(str(pdir), target_id, cur_x, cur_y)
    return moves


_MODIFIER_DEFS: dict[str, tuple[int, int, str, str]] = {
    "alt": (1, 18, "Alt", "AltLeft"),
    "option": (1, 18, "Alt", "AltLeft"),
    "control": (2, 17, "Control", "ControlLeft"),
    "ctrl": (2, 17, "Control", "ControlLeft"),
    "meta": (4, 91, "Meta", "MetaLeft"),
    "cmd": (4, 91, "Meta", "MetaLeft"),
    "command": (4, 91, "Meta", "MetaLeft"),
    "shift": (8, 16, "Shift", "ShiftLeft"),
}


def dispatch_key_op(sid: str, key: str, *, humanized: bool = True, speed: float = 1.0):
    dwell = (0.048 / max(0.25, min(float(speed or 1.0), 4.0))) if humanized else 0.0
    raw = str(key or "").strip()
    mod_bits = 0
    pressed_mods: list[tuple[int, str, str]] = []
    base_key = raw
    if "+" in raw and len(raw) > 1:
        parts = [p.strip() for p in raw.split("+") if p.strip()]
        if len(parts) >= 2 and all(p.lower() in _MODIFIER_DEFS for p in parts[:-1]):
            base_key = parts[-1]
            for mod_name in parts[:-1]:
                bit, m_vk, m_key, m_code = _MODIFIER_DEFS[mod_name.lower()]
                if not (mod_bits & bit):
                    mod_bits |= bit
                    pressed_mods.append((m_vk, m_key, m_code))

    # Press modifier keys before base key inside try so failures still release held modifiers.
    cur_mods = 0
    held_mods: list[tuple[int, str, str]] = []
    try:
        for m_vk, m_key, m_code in pressed_mods:
            bit = _MODIFIER_DEFS[m_key.lower()][0]
            cur_mods |= bit
            yield call(
                "Input.dispatchKeyEvent",
                {
                    "type": "rawKeyDown",
                    "windowsVirtualKeyCode": m_vk,
                    "key": m_key,
                    "code": m_code,
                    "modifiers": cur_mods,
                },
                session_id=sid,
            )
            held_mods.append((m_vk, m_key, m_code))

        if base_key in _KEY_DEFS:
            vk, k_val, code = _KEY_DEFS[base_key]
            is_text_key = base_key in ("Enter", "Space") and not (mod_bits & (1 | 2 | 4))
            down_params: dict[str, Any] = {
                "type": "keyDown" if is_text_key else "rawKeyDown",
                "windowsVirtualKeyCode": vk,
                "key": k_val,
                "code": code,
                "modifiers": mod_bits,
            }
            if is_text_key and base_key == "Enter":
                down_params["text"] = "\r"
                down_params["unmodifiedText"] = "\r"
            elif is_text_key and base_key == "Space":
                down_params["text"] = " "
                down_params["unmodifiedText"] = " "
            yield call("Input.dispatchKeyEvent", down_params, session_id=sid)
            if dwell > 0:
                yield sleep(dwell)
            yield call(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "windowsVirtualKeyCode": vk, "key": k_val, "code": code, "modifiers": mod_bits},
                session_id=sid,
            )
        elif len(base_key) == 1:
            mapped = humanize._map_physical_char(base_key)
            if mapped is not None:
                m_key, m_code, m_vk, _m_shift = mapped
                is_chord = bool(mod_bits & (1 | 2 | 4))
                down_params = {
                    "type": "rawKeyDown" if is_chord else "keyDown",
                    "windowsVirtualKeyCode": m_vk,
                    "key": base_key,
                    "code": m_code,
                    "modifiers": mod_bits,
                }
                if not is_chord:
                    down_params["text"] = base_key
                    down_params["unmodifiedText"] = base_key.lower() if base_key.isalpha() else base_key
                yield call("Input.dispatchKeyEvent", down_params, session_id=sid)
                if dwell > 0:
                    yield sleep(dwell)
                yield call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "windowsVirtualKeyCode": m_vk,
                        "key": base_key,
                        "code": m_code,
                        "modifiers": mod_bits,
                    },
                    session_id=sid,
                )
            else:
                vk = ord(base_key.upper()) if base_key.isalnum() else 0
                down_params = {
                    "type": "rawKeyDown" if (mod_bits & (1 | 2 | 4)) else "keyDown",
                    "key": base_key,
                    "windowsVirtualKeyCode": vk,
                    "modifiers": mod_bits,
                }
                if not (mod_bits & (1 | 2 | 4)):
                    down_params["text"] = base_key
                    down_params["unmodifiedText"] = base_key
                yield call("Input.dispatchKeyEvent", down_params, session_id=sid)
                if dwell > 0:
                    yield sleep(dwell)
                yield call(
                    "Input.dispatchKeyEvent",
                    {"type": "keyUp", "key": base_key, "windowsVirtualKeyCode": vk, "modifiers": mod_bits},
                    session_id=sid,
                )
        else:
            raise CDPError("UNSUPPORTED_KEY", f"不支持的按键名称：{key}", 422)
    finally:
        # Always release actually-pressed modifier keys in reverse order without masking original errors.
        for m_vk, m_key, m_code in reversed(held_mods):
            bit = _MODIFIER_DEFS[m_key.lower()][0]
            cur_mods &= ~bit
            try:
                yield call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "windowsVirtualKeyCode": m_vk,
                        "key": m_key,
                        "code": m_code,
                        "modifiers": cur_mods,
                    },
                    session_id=sid,
                )
            except Exception:  # noqa: BLE001
                break


def trusted_clear_focused_op(sid: str, *, humanized: bool = True):
    """Clear the focused input/textarea/contenteditable using trusted hardware key commands."""
    yield call(
        "Input.dispatchKeyEvent",
        {
            "type": "rawKeyDown",
            "windowsVirtualKeyCode": 65,
            "key": "a",
            "code": "KeyA",
            "commands": ["selectAll"],
        },
        session_id=sid,
    )
    yield call(
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "windowsVirtualKeyCode": 65, "key": "a", "code": "KeyA"},
        session_id=sid,
    )
    if humanized:
        yield sleep(0.025)
    yield from dispatch_key_op(sid, "Backspace", humanized=humanized)


def dispatch_typing_plan_op(sid: str, value: str, *, speed: float = 1.0):
    plan = humanize.generate_typing_plan(str(value), speed=speed)
    for step in plan:
        if step.flight_sec > 0:
            yield sleep(step.flight_sec)
        if step.kind == "key":
            modifiers = 8 if step.shift else 0
            shift_held = False
            try:
                if step.shift:
                    yield call(
                        "Input.dispatchKeyEvent",
                        {
                            "type": "rawKeyDown",
                            "windowsVirtualKeyCode": 16,
                            "key": "Shift",
                            "code": "ShiftLeft",
                            "modifiers": 8,
                        },
                        session_id=sid,
                    )
                    shift_held = True
                down_type = "rawKeyDown" if step.key == "Tab" else "keyDown"
                down_params: dict[str, Any] = {
                    "type": down_type,
                    "windowsVirtualKeyCode": step.vk,
                    "key": step.key,
                    "code": step.code,
                    "modifiers": modifiers,
                }
                if step.key != "Tab":
                    down_params["text"] = step.text
                    down_params["unmodifiedText"] = step.text.lower() if step.shift and step.text.isalpha() else step.text
                yield call("Input.dispatchKeyEvent", down_params, session_id=sid)
                if step.dwell_sec > 0:
                    yield sleep(step.dwell_sec)
                yield call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "windowsVirtualKeyCode": step.vk,
                        "key": step.key,
                        "code": step.code,
                        "modifiers": modifiers,
                    },
                    session_id=sid,
                )
            finally:
                if shift_held:
                    try:
                        yield call(
                            "Input.dispatchKeyEvent",
                            {
                                "type": "keyUp",
                                "windowsVirtualKeyCode": 16,
                                "key": "Shift",
                                "code": "ShiftLeft",
                                "modifiers": 0,
                            },
                            session_id=sid,
                        )
                    except Exception:  # noqa: BLE001
                        pass
        else:
            yield call("Input.insertText", {"text": step.text}, session_id=sid)
    return len(plan)


def click_op(
    selector: str | None = None,
    *,
    x: float | None = None,
    y: float | None = None,
    target_id: str = "",
    button: str = "left",
    click_count: int = 1,
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
    dialog: str | None = None,
    prompt_text: str = "",
):
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    tw, vw, vh, dpr = 36.0, 1280.0, 800.0, 1.0
    opens_new_tab = False
    is_combobox = False
    if selector:
        pos = raise_if_locate_invalid(
            (yield from locate_control_op(sid, target["target_id"], selector, jitter=use_human)),
            selector,
            kind="元素",
        )
        cx, cy = float(pos["x"]), float(pos["y"])
        tw = min(float(pos.get("width") or 36.0), float(pos.get("height") or 36.0))
        vw = float(pos.get("viewport_w") or 1280.0)
        vh = float(pos.get("viewport_h") or 800.0)
        if pos.get("dpr") is not None:
            dpr = float(pos["dpr"])
        elif use_human:
            _, _, dpr = yield from _read_viewport_dpr_op(sid)
        opens_new_tab = bool(pos.get("opens_new_tab"))
        is_combobox = bool(pos.get("is_combobox"))
    elif x is not None and y is not None:
        cx, cy = float(x), float(y)
        if use_human:
            vw, vh, dpr = yield from _read_viewport_dpr_op(sid)
    else:
        raise CDPError("MISSING_TARGET", "click 需要提供 selector 或 (x, y) 坐标", 422)
    if use_human:
        cx = humanize.quantize_coord(cx, dpr)
        cy = humanize.quantize_coord(cy, dpr)
    before_pages = yield page_targets()
    before_ids = {p["target_id"] for p in before_pages}
    dialogs = yield watch_input_dialogs(sid, dialog, str(prompt_text or ""))
    moves = yield from dispatch_click_op(
        sid,
        target["target_id"],
        cx,
        cy,
        button=button,
        click_count=max(1, int(click_count)),
        humanized=use_human,
        speed=speed,
        target_width=tw,
        viewport_w=vw,
        viewport_h=vh,
        dpr=dpr,
    )
    after_pages = yield page_targets()
    popups = [p for p in after_pages if p["target_id"] not in before_ids]
    if opens_new_tab and not popups:
        yield sleep(0.1)
        after_pages = yield page_targets()
        popups = [p for p in after_pages if p["target_id"] not in before_ids]
    result: dict[str, Any] = {
        "target_id": target["target_id"],
        "clicked": True,
        "x": cx if use_human else round(cx, 1),
        "y": cy if use_human else round(cy, 1),
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
        "trajectory_steps": moves,
    }
    if is_combobox:
        result["is_combobox"] = True
    if popups:
        result["popups"] = popups
    if dialogs.handled:
        result["dialogs"] = dialogs.handled
    return result


def move_mouse_op(
    x: float,
    y: float,
    *,
    target_id: str = "",
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
):
    cx, cy = float(x), float(y)
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    vw, vh, dpr = yield from _read_viewport_dpr_op(sid)
    if use_human:
        cx = humanize.quantize_coord(cx, dpr)
        cy = humanize.quantize_coord(cy, dpr)
    steps = yield from move_cursor_op(
        sid,
        target["target_id"],
        cx,
        cy,
        humanized=use_human,
        speed=speed,
        viewport_w=vw,
        viewport_h=vh,
        dpr=dpr,
    )
    return {
        "target_id": target["target_id"],
        "moved": True,
        "x": cx if use_human else round(cx, 1),
        "y": cy if use_human else round(cy, 1),
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
        "trajectory_steps": steps,
    }


def hover_op(
    selector: str | None = None,
    *,
    x: float | None = None,
    y: float | None = None,
    target_id: str = "",
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
):
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    tw, vw, vh, dpr = 36.0, 1280.0, 800.0, 1.0
    if selector:
        pos = raise_if_locate_invalid(
            (
                yield from locate_control_op(
                    sid,
                    target["target_id"],
                    selector,
                    jitter=use_human,
                    check_occlusion=False,
                    check_disabled=False,
                )
            ),
            selector,
            kind="元素",
        )
        cx, cy = float(pos["x"]), float(pos["y"])
        tw = min(float(pos.get("width") or 36.0), float(pos.get("height") or 36.0))
        vw = float(pos.get("viewport_w") or 1280.0)
        vh = float(pos.get("viewport_h") or 800.0)
        if pos.get("dpr") is not None:
            dpr = float(pos["dpr"])
        elif use_human:
            _, _, dpr = yield from _read_viewport_dpr_op(sid)
    elif x is not None and y is not None:
        cx, cy = float(x), float(y)
        if use_human:
            vw, vh, dpr = yield from _read_viewport_dpr_op(sid)
    else:
        raise CDPError("MISSING_TARGET", "hover 需要提供 selector 或 (x, y) 坐标", 422)
    if use_human:
        cx = humanize.quantize_coord(cx, dpr)
        cy = humanize.quantize_coord(cy, dpr)
    steps = yield from move_cursor_op(
        sid,
        target["target_id"],
        cx,
        cy,
        humanized=use_human,
        speed=speed,
        target_width=tw,
        viewport_w=vw,
        viewport_h=vh,
        dpr=dpr,
    )
    return {
        "target_id": target["target_id"],
        "hovered": True,
        "x": cx if use_human else round(cx, 1),
        "y": cy if use_human else round(cy, 1),
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
        "trajectory_steps": steps,
    }


def drag_op(
    *,
    source_selector: str | None = None,
    target_selector: str | None = None,
    source_x: float | None = None,
    source_y: float | None = None,
    target_x: float | None = None,
    target_y: float | None = None,
    target_id: str = "",
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
):
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    vw, vh, dpr = 1280.0, 800.0, 1.0
    got_dpr = False
    if source_selector:
        s_pos = raise_if_locate_invalid(
            (
                yield from locate_control_op(
                    sid,
                    target["target_id"],
                    source_selector,
                    jitter=use_human,
                )
            ),
            source_selector,
            kind="拖拽起点元素",
        )
        sx, sy = float(s_pos["x"]), float(s_pos["y"])
        vw = float(s_pos.get("viewport_w") or 1280.0)
        vh = float(s_pos.get("viewport_h") or 800.0)
        if s_pos.get("dpr") is not None:
            dpr = float(s_pos["dpr"])
            got_dpr = True
    elif source_x is not None and source_y is not None:
        sx, sy = float(source_x), float(source_y)
    else:
        raise CDPError("MISSING_SOURCE", "drag 需要提供 source_selector 或 (source_x, source_y)", 422)

    if target_selector:
        t_pos = raise_if_locate_invalid(
            (
                yield from locate_control_op(
                    sid,
                    target["target_id"],
                    target_selector,
                    jitter=use_human,
                    check_disabled=False,
                )
            ),
            target_selector,
            kind="拖拽目标元素",
        )
        tx, ty = float(t_pos["x"]), float(t_pos["y"])
        if not got_dpr and t_pos.get("dpr") is not None:
            dpr = float(t_pos["dpr"])
            got_dpr = True
    elif target_x is not None and target_y is not None:
        tx, ty = float(target_x), float(target_y)
    else:
        raise CDPError("MISSING_TARGET", "drag 需要提供 target_selector 或 (target_x, target_y)", 422)

    if use_human and not got_dpr:
        vw, vh, dpr = yield from _read_viewport_dpr_op(sid)
    if use_human:
        sx = humanize.quantize_coord(sx, dpr)
        sy = humanize.quantize_coord(sy, dpr)
        tx = humanize.quantize_coord(tx, dpr)
        ty = humanize.quantize_coord(ty, dpr)

    spd = max(0.25, min(float(speed or 1.0), 4.0))
    pdir = yield profile_dir()
    yield watch_input_dialogs(sid)
    s1 = yield from move_cursor_op(
        sid, target["target_id"], sx, sy, humanized=use_human, speed=spd, viewport_w=vw, viewport_h=vh, dpr=dpr
    )
    if use_human:
        yield sleep(0.045 / spd)
    _emit_cursor(pdir, sx, sy, vw, vh, pressed=True)
    yield call(
        "Input.dispatchMouseEvent",
        {
            "type": "mousePressed",
            "x": sx,
            "y": sy,
            "button": "left",
            "buttons": 1,
            "clickCount": 1,
            "force": 0.5,
        },
        session_id=sid,
    )
    s2 = 0
    released = False
    try:
        if use_human:
            yield sleep(0.075 / spd)
        s2 = yield from move_cursor_op(
            sid,
            target["target_id"],
            tx,
            ty,
            humanized=use_human,
            speed=spd * 0.72,
            viewport_w=vw,
            viewport_h=vh,
            dpr=dpr,
            buttons=1,
            button_name="left",
        )
        if use_human:
            yield sleep(0.055 / spd)
        yield call(
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": tx, "y": ty, "button": "left", "buttons": 0, "clickCount": 1},
            session_id=sid,
        )
        released = True
    finally:
        if not released:
            try:
                yield call(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseReleased", "x": tx, "y": ty, "button": "left", "buttons": 0, "clickCount": 1},
                    session_id=sid,
                )
            except Exception:
                pass
        _emit_cursor(pdir, tx, ty, vw, vh, pressed=False)
    return {
        "target_id": target["target_id"],
        "dragged": True,
        "from": {"x": sx if use_human else round(sx, 1), "y": sy if use_human else round(sy, 1)},
        "to": {"x": tx if use_human else round(tx, 1), "y": ty if use_human else round(ty, 1)},
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
        "trajectory_steps": s1 + s2,
    }


def scroll_op(
    *,
    delta_x: float = 0.0,
    delta_y: float = 600.0,
    selector: str | None = None,
    x: float | None = None,
    y: float | None = None,
    target_id: str = "",
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
):
    dx, dy = float(delta_x), float(delta_y)
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    vw, vh, dpr = yield from _read_viewport_dpr_op(sid)

    if selector:
        pos = raise_if_locate_invalid(
            (
                yield from locate_control_op(
                    sid,
                    target["target_id"],
                    selector,
                    jitter=use_human,
                    check_occlusion=False,
                    check_disabled=False,
                )
            ),
            selector,
            kind="滚动容器",
        )
        cx, cy = float(pos["x"]), float(pos["y"])
        if pos.get("dpr") is not None:
            dpr = float(pos["dpr"])
        if use_human:
            cx = humanize.quantize_coord(cx, dpr)
            cy = humanize.quantize_coord(cy, dpr)
        yield from move_cursor_op(
            sid, target["target_id"], cx, cy, humanized=use_human, speed=speed, viewport_w=vw, viewport_h=vh, dpr=dpr
        )
    elif x is not None and y is not None:
        cx, cy = float(x), float(y)
        if use_human:
            cx = humanize.quantize_coord(cx, dpr)
            cy = humanize.quantize_coord(cy, dpr)
        yield from move_cursor_op(
            sid, target["target_id"], cx, cy, humanized=use_human, speed=speed, viewport_w=vw, viewport_h=vh, dpr=dpr
        )
    else:
        pdir = yield profile_dir()
        cx, cy = humanize.get_or_seed_cursor(str(pdir), target["target_id"], vw, vh, dpr=dpr)
        if not (8.0 <= cx <= vw - 8.0 and 8.0 <= cy <= vh - 8.0):
            cx, cy = humanize.quantize_coord(vw / 2.0, dpr), humanize.quantize_coord(vh / 2.0, dpr)
        humanize.update_cursor(str(pdir), target["target_id"], cx, cy)
        _emit_cursor(pdir, cx, cy, vw, vh, pressed=False)

    if selector:
        from ..cdp_common import _find_element_iife as _scroll_find_el

        _scroll_find = _scroll_find_el(selector)
        scroll_read_js = f"""
        (() => {{
          const el = {_scroll_find};
          let sc = el;
          while (sc && sc !== document.body && sc !== document.documentElement) {{
            if ((sc.scrollHeight > sc.clientHeight + 1) || (sc.scrollWidth > sc.clientWidth + 1)) {{
              return {{ x: Math.round(sc.scrollLeft || 0), y: Math.round(sc.scrollTop || 0), container: true }};
            }}
            sc = sc.parentElement;
          }}
          return {{ x: Math.round(window.scrollX), y: Math.round(window.scrollY), container: false }};
        }})()
        """
    else:
        scroll_read_js = "({x: Math.round(window.scrollX), y: Math.round(window.scrollY)})"

    before = (yield eval_isolated(sid, scroll_read_js)) or {"x": 0, "y": 0}

    if use_human:
        wheel_steps = humanize.generate_wheel_steps(dx, dy, speed=speed)
        last_w = len(wheel_steps) - 1
        for idx, (s_dx, s_dy, s_dt) in enumerate(wheel_steps):
            params = {"type": "mouseWheel", "x": cx, "y": cy, "deltaX": s_dx, "deltaY": s_dy}
            if idx < last_w:
                yield send_async("Input.dispatchMouseEvent", params, session_id=sid)
                yield sleep(s_dt)
            else:
                yield call("Input.dispatchMouseEvent", params, session_id=sid)
        ticks = len(wheel_steps)
    elif dx != 0.0 or dy != 0.0:
        yield call(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": cx, "y": cy, "deltaX": dx, "deltaY": dy},
            session_id=sid,
        )
        ticks = 1
    else:
        ticks = 0

    after = before
    deadline = time.monotonic() + (0.22 if use_human else 0.14)
    poll_step = 0.035 if use_human else 0.015
    while time.monotonic() < deadline:
        yield sleep(poll_step)
        after = (yield eval_isolated(sid, scroll_read_js)) or after
        if after.get("x") != before.get("x") or after.get("y") != before.get("y"):
            break
    return {
        "target_id": target["target_id"],
        "scrolled": True,
        "delta_x": dx,
        "delta_y": dy,
        "scroll_x": after.get("x", 0),
        "scroll_y": after.get("y", 0),
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
        "wheel_ticks": ticks,
    }


def require_origin_op(sid: str, expected_origin: str):
    if expected_origin and (yield eval_isolated(sid, "location.origin")) != expected_origin:
        raise CDPError("CREDENTIAL_ORIGIN_CHANGED", "页面已跳转，已停止填入。请检查当前网站。", 409)


def press_key_op(
    key: str,
    *,
    target_id: str = "",
    humanize_input: bool | str | None = True,
    speed: float = 1.0,
    expected_origin: str = "",
    dialog: str | None = None,
    prompt_text: str = "",
):
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    dialogs = yield watch_input_dialogs(sid, dialog, str(prompt_text or ""))
    yield from require_origin_op(sid, expected_origin)
    yield from dispatch_key_op(sid, key, humanized=use_human, speed=speed)
    out: dict[str, Any] = {
        "target_id": target["target_id"],
        "pressed": key,
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
    }
    if dialogs.handled:
        out["dialogs"] = dialogs.handled
    return out


def type_focused_op(
    text: str,
    *,
    clear: bool = False,
    submit: bool = False,
    target_id: str = "",
    speed: float = 1.15,
    humanize_input: bool | str | None = True,
    dialog: str | None = None,
    prompt_text: str = "",
):
    """Type into the currently focused element without clipboard paste events."""
    sid, target = yield attach_page(target_id, activate=True)
    decision = resolve_target_input_mode(target, humanize_input)
    use_human = decision.humanized
    dialogs = yield watch_input_dialogs(sid, dialog, str(prompt_text or ""))
    if clear:
        yield from trusted_clear_focused_op(sid, humanized=use_human)
    if not use_human:
        yield call("Input.insertText", {"text": text}, session_id=sid)
        keystrokes = 1
    elif len(text) <= 400:
        keystrokes = yield from dispatch_typing_plan_op(sid, text, speed=speed)
    else:
        keystrokes = 0
        for idx in range(0, len(text), 120):
            chunk = text[idx : idx + 120]
            keystrokes += yield from dispatch_typing_plan_op(sid, chunk, speed=max(speed, 1.8))
    if submit:
        if use_human:
            yield sleep(0.05)
        yield from dispatch_key_op(sid, "Enter", humanized=use_human, speed=speed)
    out: dict[str, Any] = {
        "target_id": target["target_id"],
        "typed": True,
        "length": len(text),
        "keystrokes": keystrokes,
        "humanized": use_human,
        "input_mode": decision.mode,
        "input_mode_reason": decision.reason,
    }
    if dialogs.handled:
        out["dialogs"] = dialogs.handled
    return out
