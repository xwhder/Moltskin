"""Behavioral biometrics humanization engine for stealth browser automation.

Synthesizes biomechanically grounded mouse trajectories, target hitbox sampling,
click press-hold dynamics, inertial momentum wheel scrolling, and human keystroke
cadence (dwell + digraph flight times) without external dependencies.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import math
import random
import threading
import time
from typing import Any


@dataclass
class MouseSample:
    """One discrete HID-rate cursor sample along a trajectory."""

    x: float
    y: float
    dt: float  # seconds to sleep before dispatching this sample


@dataclass
class KeyStep:
    """One atomic typing step (either a physical US keystroke or an IME text commit)."""

    kind: str  # "key" | "ime"
    text: str
    flight_sec: float  # pause before keyDown
    dwell_sec: float  # hold duration between keyDown and keyUp
    key: str = ""
    code: str = ""
    vk: int = 0
    shift: bool = False


# ---------------------------------------------------------------------------
# Per-tab cursor memory (prevents teleporting from (0, 0) on every action)
# ---------------------------------------------------------------------------

_CURSOR_LOCK = threading.Lock()
_CURSOR_MEMORY: "OrderedDict[tuple[str, str], tuple[float, float, float]]" = OrderedDict()
_MAX_CURSOR_ENTRIES = 256


def quantize_coord(val: float, dpr: float = 1.0) -> float:
    """Snap a CSS pixel coordinate to the target page's physical pixel grid.

    At devicePixelRatio <= 1 (100% display scaling), real mouse events only emit
    integer CSS pixels; at DPR > 1 (e.g. 1.25 / 1.5 / 2), coordinates fall on
    1 / DPR steps rather than arbitrary 0.1px fractions.
    """
    scale = float(dpr or 1.0)
    if not math.isfinite(scale) or scale <= 1.0001:
        return float(round(val))
    return round(round(val * scale) / scale, 4)


def get_or_seed_cursor(
    profile_key: str,
    target_id: str,
    viewport_w: float = 1280.0,
    viewport_h: float = 800.0,
    rng: random.Random | None = None,
    *,
    dpr: float = 1.0,
) -> tuple[float, float]:
    """Return last known cursor position for this tab, or seed an organic entry point."""
    r = rng or random
    key = (str(profile_key), str(target_id))
    now = time.monotonic()
    with _CURSOR_LOCK:
        if key in _CURSOR_MEMORY:
            x, y, _ = _CURSOR_MEMORY.pop(key)
            qx, qy = quantize_coord(x, dpr), quantize_coord(y, dpr)
            _CURSOR_MEMORY[key] = (qx, qy, now)
            return qx, qy
        vw = max(320.0, float(viewport_w or 1280.0))
        vh = max(240.0, float(viewport_h or 800.0))
        # Seed inside a natural idle reading zone rather than (0, 0)
        sx = quantize_coord(vw * r.uniform(0.22, 0.76), dpr)
        sy = quantize_coord(vh * r.uniform(0.14, 0.54), dpr)
        _CURSOR_MEMORY[key] = (sx, sy, now)
        while len(_CURSOR_MEMORY) > _MAX_CURSOR_ENTRIES:
            _CURSOR_MEMORY.popitem(last=False)
        return sx, sy


def update_cursor(profile_key: str, target_id: str, x: float, y: float) -> None:
    key = (str(profile_key), str(target_id))
    now = time.monotonic()
    with _CURSOR_LOCK:
        _CURSOR_MEMORY.pop(key, None)
        _CURSOR_MEMORY[key] = (float(x), float(y), now)
        while len(_CURSOR_MEMORY) > _MAX_CURSOR_ENTRIES:
            _CURSOR_MEMORY.popitem(last=False)


# ---------------------------------------------------------------------------
# Target Hitbox Sampling (Truncated 2D Gaussian + Reading Bias)
# ---------------------------------------------------------------------------


def sample_hitbox_point(
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    tag: str = "",
    input_type: str = "",
    dpr: float = 1.0,
    rng: random.Random | None = None,
) -> tuple[float, float]:
    """Sample a natural click/hover coordinate inside an element's bounding box.

    Avoids the robotic `(left + width/2, top + height/2)` dead-center signature:
    - Text inputs (`<input>`, `<textarea>`) bias horizontally toward 36% width where text starts.
    - Buttons/links use a truncated 2D Gaussian centered slightly off-center inside the middle 68% box.
    """
    r = rng or random
    w = max(1.0, float(width))
    h = max(1.0, float(height))
    if w <= 4.0 or h <= 4.0:
        return quantize_coord(left + w / 2.0, dpr), quantize_coord(top + h / 2.0, dpr)

    pad_x = max(1.5, min(w * 0.16, w * 0.4))
    pad_y = max(1.5, min(h * 0.18, h * 0.4))

    is_text_box = (
        tag in ("input", "textarea")
        and input_type not in ("submit", "button", "checkbox", "radio", "range", "color", "file")
        and w >= 110.0
    )
    mean_rx = 0.36 if is_text_box else r.uniform(0.46, 0.54)
    mean_ry = r.uniform(0.47, 0.54)
    sigma_x = w * (0.11 if is_text_box else 0.14)
    sigma_y = h * 0.14

    px = r.gauss(left + w * mean_rx, sigma_x)
    py = r.gauss(top + h * mean_ry, sigma_y)
    px = max(left + pad_x, min(left + w - pad_x, px))
    py = max(top + pad_y, min(top + h - pad_y, py))
    return quantize_coord(px, dpr), quantize_coord(py, dpr)


# ---------------------------------------------------------------------------
# Fitts's Law + Asymmetric Minimum-Jerk + Cubic Bézier + Sub-Movement Overshoot
# ---------------------------------------------------------------------------


def _min_jerk(u: float) -> float:
    """Flash & Hogan (1985) minimum-jerk trajectory profile s(u) = 10u^3 - 15u^4 + 6u^5."""
    u = max(0.0, min(1.0, u))
    return u * u * u * (10.0 + u * (-15.0 + 6.0 * u))


def _cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    s: float,
) -> tuple[float, float]:
    inv = 1.0 - s
    b0 = inv * inv * inv
    b1 = 3.0 * inv * inv * s
    b2 = 3.0 * inv * s * s
    b3 = s * s * s
    return (
        b0 * p0[0] + b1 * p1[0] + b2 * p2[0] + b3 * p3[0],
        b0 * p0[1] + b1 * p1[1] + b2 * p2[1] + b3 * p3[1],
    )


def _segment_samples(
    start: tuple[float, float],
    end: tuple[float, float],
    duration: float,
    *,
    arc_scale: float,
    tremor_px: float,
    dpr: float = 1.0,
    rng: random.Random,
) -> list[MouseSample]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)
    end_q = (quantize_coord(end[0], dpr), quantize_coord(end[1], dpr))
    if dist < 1.2:
        return [MouseSample(end_q[0], end_q[1], max(0.008, duration))]

    # Target ~95-120 Hz coalesced HID cadence (8.5ms - 13ms per sample)
    avg_dt = rng.uniform(0.009, 0.013)
    steps = max(5, min(52, int(round(duration / avg_dt))))

    # Unit tangent and perpendicular normal for natural forearm/wrist arc
    ux, uy = dx / dist, dy / dist
    nx, ny = -uy, ux

    bow_sign = rng.choice((-1.0, 1.0))
    bow1 = dist * arc_scale * bow_sign * rng.uniform(0.7, 1.25)
    # 75% C-arc (same side), 25% subtle S-inflection
    bow2 = dist * arc_scale * bow_sign * (rng.uniform(0.45, 1.05) if rng.random() < 0.75 else rng.uniform(-0.45, 0.25))

    t1 = rng.uniform(0.24, 0.38)
    t2 = rng.uniform(0.62, 0.78)
    p1 = (start[0] + dx * t1 + nx * bow1, start[1] + dy * t1 + ny * bow1)
    p2 = (start[0] + dx * t2 + nx * bow2, start[1] + dy * t2 + ny * bow2)

    # Slight ballistic skew (<1 peaks velocity around 42-45% of movement time)
    skew = rng.uniform(0.82, 0.92)
    tremor_freq = rng.uniform(7.5, 11.5) * 2.0 * math.pi * duration
    tremor_phase_x = rng.uniform(0.0, 2.0 * math.pi)
    tremor_phase_y = rng.uniform(0.0, 2.0 * math.pi)

    raw_dts = [max(0.005, rng.gauss(duration / steps, (duration / steps) * 0.14)) for _ in range(steps)]
    scale_dt = duration / sum(raw_dts)
    dts = [dt * scale_dt for dt in raw_dts]

    samples: list[MouseSample] = []
    elapsed = 0.0
    last_xy = (quantize_coord(start[0], dpr), quantize_coord(start[1], dpr))
    pending_dt = 0.0

    for idx, dt in enumerate(dts, start=1):
        elapsed += dt
        pending_dt += dt
        tau = 1.0 if idx == steps else min(1.0, elapsed / duration)
        s = _min_jerk(tau ** skew)
        bx, by = _cubic_bezier(start, p1, p2, end, s)

        if idx < steps and tremor_px > 0.0:
            envelope = math.sin(math.pi * tau) * (1.0 - 0.35 * tau)
            bx += tremor_px * envelope * math.sin(tremor_freq * tau + tremor_phase_x)
            by += tremor_px * envelope * math.cos(tremor_freq * 0.87 * tau + tremor_phase_y)
            xy = (quantize_coord(bx, dpr), quantize_coord(by, dpr))
        else:
            xy = end_q

        if xy == last_xy and idx < steps:
            continue
        samples.append(MouseSample(xy[0], xy[1], round(pending_dt, 4)))
        last_xy = xy
        pending_dt = 0.0

    if not samples or (samples[-1].x, samples[-1].y) != end_q:
        samples.append(MouseSample(end_q[0], end_q[1], max(0.006, round(pending_dt, 4))))
    return samples


def generate_mouse_trajectory(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    target_width: float = 36.0,
    speed: float = 1.0,
    allow_overshoot: bool = True,
    dpr: float = 1.0,
    rng: random.Random | None = None,
) -> list[MouseSample]:
    """Generate a humanized cursor trajectory from `start` to `end`.

    Incorporates:
    - Fitts's Law duration scaling (`MT = a + b * log2(1 + D / W)`)
    - Asymmetric minimum-jerk velocity bell curve
    - Forearm/wrist cubic Bézier curvature
    - Damped 8-12 Hz physiological tremor
    - Secondary corrective sub-movement overshoot on longer sweeps
    """
    r = rng or random
    spd = max(0.25, min(float(speed or 1.0), 4.0))
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)

    if dist < 2.0:
        return [
            MouseSample(
                quantize_coord(end[0], dpr),
                quantize_coord(end[1], dpr),
                r.uniform(0.012, 0.025) / spd,
            )
        ]

    eff_w = max(10.0, min(float(target_width or 36.0), 160.0))
    fitts_index = math.log2(1.0 + dist / eff_w)
    base_duration = (0.055 + 0.046 * fitts_index) * math.exp(r.gauss(0.0, 0.09))
    total_duration = max(0.065, min(0.55, base_duration)) / spd

    do_overshoot = allow_overshoot and dist >= 220.0 and r.random() < 0.38
    if not do_overshoot:
        return _segment_samples(
            start,
            end,
            total_duration,
            arc_scale=r.uniform(0.035, 0.115),
            tremor_px=min(1.15, max(0.25, dist * 0.0022)),
            dpr=dpr,
            rng=r,
        )

    # Primary ballistic sweep slightly overshoots along approach vector + slight lateral error
    ux, uy = dx / dist, dy / dist
    nx, ny = -uy, ux
    over_along = r.uniform(3.5, min(10.5, dist * 0.035))
    over_lat = r.uniform(-4.0, 4.0)
    overshoot_pt = (end[0] + ux * over_along + nx * over_lat, end[1] + uy * over_along + ny * over_lat)

    primary_dur = total_duration * r.uniform(0.76, 0.84)
    corrective_dur = max(0.038, (total_duration - primary_dur) * r.uniform(0.95, 1.25))

    part1 = _segment_samples(
        start,
        overshoot_pt,
        primary_dur,
        arc_scale=r.uniform(0.04, 0.12),
        tremor_px=min(1.2, max(0.3, dist * 0.0024)),
        dpr=dpr,
        rng=r,
    )
    part2 = _segment_samples(
        (part1[-1].x, part1[-1].y),
        end,
        corrective_dur,
        arc_scale=r.uniform(0.02, 0.06),
        tremor_px=0.2,
        dpr=dpr,
        rng=r,
    )
    # Brief visual recognition pause (~14-28ms) before corrective homing
    if part2:
        part2[0].dt += r.uniform(0.014, 0.028) / spd
    return part1 + part2


def sample_click_timings(
    *,
    speed: float = 1.0,
    dpr: float = 1.0,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Return realistic pre-press settle, press-hold dwell, micro-slip, and inter-click timings."""
    r = rng or random
    spd = max(0.25, min(float(speed or 1.0), 4.0))
    pre_press = max(0.012, min(0.065, r.gauss(0.028, 0.009))) / spd
    hold = max(0.038, min(0.135, math.exp(r.gauss(math.log(0.068), 0.18)))) / spd
    inter_click = max(0.075, min(0.165, r.gauss(0.108, 0.018))) / spd
    if r.random() < 0.28:
        scale = float(dpr or 1.0)
        if not math.isfinite(scale) or scale <= 1.0001:
            slip = (float(r.choice((-1, 1))), float(r.choice((-1, 0, 1))))
        else:
            slip = (
                quantize_coord(r.choice((-1.0, 1.0)) * r.uniform(0.4, 1.1), scale),
                quantize_coord(r.uniform(-0.8, 0.8), scale),
            )
    else:
        slip = (0.0, 0.0)
    return {
        "pre_press_sec": pre_press,
        "hold_sec": hold,
        "inter_click_sec": inter_click,
        "slip_dx": slip[0],
        "slip_dy": slip[1],
    }


# ---------------------------------------------------------------------------
# Inertial Wheel / Trackpad Momentum Scrolling
# ---------------------------------------------------------------------------


_PLATFORM_WHEEL_NOTCH_PX: dict[str, int] = {
    "windows": 100,
    "linux": 120,
    "macos": 40,
}


def wheel_notch_for_platform(os_family: str) -> int:
    """Return the discrete mouse-wheel notch step in CSS pixels for ``os_family``."""
    return _PLATFORM_WHEEL_NOTCH_PX.get(str(os_family or "").strip().lower(), 100)


def generate_wheel_steps(
    delta_x: float,
    delta_y: float,
    *,
    speed: float = 1.0,
    notch_px: int = 0,
    rng: random.Random | None = None,
) -> list[tuple[float, float, float]]:
    """Decompose `(delta_x, delta_y)` into integer `(step_dx, step_dy, sleep_sec)` frames.

    Returns an empty list when both deltas are zero (no empty `(0, 0)` wheel event).
    When ``notch_px > 0``, emits discrete whole-notch steps aligned with a real wheel.
    """
    r = rng or random
    spd = max(0.25, min(float(speed or 1.0), 4.0))
    dx = float(delta_x)
    dy = float(delta_y)
    if dx == 0.0 and dy == 0.0:
        return []
    mag = math.hypot(dx, dy)
    if notch_px and notch_px > 0:
        n_px = int(notch_px)
        nx = int(math.copysign(max(1, round(abs(dx) / n_px)), dx)) if dx != 0.0 else 0
        ny = int(math.copysign(max(1, round(abs(dy) / n_px)), dy)) if dy != 0.0 else 0
        count = max(abs(nx), abs(ny))
        steps: list[tuple[float, float, float]] = []
        rx, ry = abs(nx), abs(ny)
        sx_unit = float(n_px) if nx > 0 else -float(n_px)
        sy_unit = float(n_px) if ny > 0 else -float(n_px)
        for i in range(count):
            sx = sx_unit if rx > 0 else 0.0
            sy = sy_unit if ry > 0 else 0.0
            rx = max(0, rx - 1)
            ry = max(0, ry - 1)
            dt = max(0.014, r.gauss(0.028 + 0.002 * i, 0.006)) / spd
            steps.append((sx, sy, round(dt, 4)))
        return steps
    if mag < 4.0:
        return [(dx, dy, 0.012 / spd)]

    frames = max(5, min(14, int(round(5 + math.log1p(mag / 55.0) * 2.8))))
    # Impulse ramp-up (first 2 frames) + exponential momentum decay tail
    weights: list[float] = []
    for i in range(frames):
        if i == 0:
            w = 0.55
        elif i == 1:
            w = 1.0
        else:
            w = math.exp(-0.34 * (i - 1)) * r.uniform(0.88, 1.12)
        weights.append(w)
    w_sum = sum(weights)

    rem_x = float(round(dx))
    rem_y = float(round(dy))
    steps = []
    for i, w in enumerate(weights):
        if i == frames - 1:
            sx, sy = rem_x, rem_y
        else:
            sx = float(round(dx * (w / w_sum)))
            sy = float(round(dy * (w / w_sum)))
            rem_x -= sx
            rem_y -= sy
        if sx == 0.0 and sy == 0.0:
            continue
        dt = max(0.008, r.gauss(0.014 + 0.0008 * i, 0.0025)) / spd
        steps.append((sx, sy, round(dt, 4)))
    if not steps:
        return [(dx, dy, 0.012 / spd)]
    return steps


# ---------------------------------------------------------------------------
# Keystroke Dynamics (US Physical Scan Codes + Digraph Flight & Dwell Timing)
# ---------------------------------------------------------------------------

# Shifted US-QWERTY character -> (unshifted char, vk, code)
_SHIFTED_PUNCT: dict[str, tuple[int, str]] = {
    "!": (49, "Digit1"),
    "@": (50, "Digit2"),
    "#": (51, "Digit3"),
    "$": (52, "Digit4"),
    "%": (53, "Digit5"),
    "^": (54, "Digit6"),
    "&": (55, "Digit7"),
    "*": (56, "Digit8"),
    "(": (57, "Digit9"),
    ")": (48, "Digit0"),
    "_": (189, "Minus"),
    "+": (187, "Equal"),
    "{": (219, "BracketLeft"),
    "}": (221, "BracketRight"),
    "|": (220, "Backslash"),
    ":": (186, "Semicolon"),
    '"': (222, "Quote"),
    "<": (188, "Comma"),
    ">": (190, "Period"),
    "?": (191, "Slash"),
    "~": (192, "Backquote"),
}

_UNSHIFTED_PUNCT: dict[str, tuple[int, str]] = {
    "-": (189, "Minus"),
    "=": (187, "Equal"),
    "[": (219, "BracketLeft"),
    "]": (221, "BracketRight"),
    "\\": (220, "Backslash"),
    ";": (186, "Semicolon"),
    "'": (222, "Quote"),
    ",": (188, "Comma"),
    ".": (190, "Period"),
    "/": (191, "Slash"),
    "`": (192, "Backquote"),
    " ": (32, "Space"),
}

_FAST_BIGRAMS = frozenset({
    "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd", "ti", "es",
    "or", "te", "of", "ed", "is", "it", "al", "ar", "st", "to", "nt", "ng",
    "co", "om", "ma", "ai", "il", "ht", "tp", "ps", ".c", "ww", "lo", "og",
})


def _map_physical_char(ch: str) -> tuple[str, str, int, bool] | None:
    """Map an ASCII printable char to `(key, code, windowsVirtualKeyCode, shift)`."""
    if "a" <= ch <= "z":
        upper = ch.upper()
        return ch, f"Key{upper}", ord(upper), False
    if "A" <= ch <= "Z":
        return ch, f"Key{ch}", ord(ch), True
    if "0" <= ch <= "9":
        return ch, f"Digit{ch}", ord(ch), False
    if ch in _UNSHIFTED_PUNCT:
        vk, code = _UNSHIFTED_PUNCT[ch]
        return ch, code, vk, False
    if ch in _SHIFTED_PUNCT:
        vk, code = _SHIFTED_PUNCT[ch]
        return ch, code, vk, True
    if ch == "\n":
        return "Enter", "Enter", 13, False
    if ch == "\t":
        return "Tab", "Tab", 9, False
    return None


def generate_typing_plan(
    text: str,
    *,
    speed: float = 1.0,
    rng: random.Random | None = None,
    long_text_threshold: int = 240,
) -> list[KeyStep]:
    """Create a realistic typing sequence with digraph flight times and key-hold dwell.

    For short inputs (``<= long_text_threshold`` chars), emits per-character physical
    keystrokes and 1–2 char CJK/emoji IME commits. For long-form bodies (articles,
    multi-paragraph drafts), types an authentic physical lead-in (10–18 chars) followed
    by grapheme-safe sentence/paragraph composition bursts and physical Enter keys so
    1,500–10,000+ char drafts complete in ~2–3.5s without clipboard pollution or timeouts.
    """
    r = rng or random
    spd = max(0.25, min(float(speed or 1.0), 4.0))
    # Normalize CRLF/CR to LF so Windows line endings never produce double newlines.
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    steps: list[KeyStep] = []
    prev_ch = ""
    prev_shift = False

    def _is_cluster_extender(ch: str) -> bool:
        cp = ord(ch)
        return (
            cp == 0x200D  # ZWJ
            or 0xFE00 <= cp <= 0xFE0F  # variation selectors
            or 0x1F3FB <= cp <= 0x1F3FF  # emoji skin tone modifiers
            or 0x0300 <= cp <= 0x036F  # combining diacritics
            or cp == 0x20E3  # combining enclosing keycap
        )

    def _next_grapheme_end(s: str, start: int) -> int:
        end = start + 1
        slen = len(s)
        # Regional indicator flag pairs (two consecutive U+1F1E6..U+1F1FF)
        if 0x1F1E6 <= ord(s[start]) <= 0x1F1FF and end < slen and 0x1F1E6 <= ord(s[end]) <= 0x1F1FF:
            end += 1
        while end < slen:
            ch_next = s[end]
            if _is_cluster_extender(ch_next):
                end += 1
                if ord(ch_next) == 0x200D and end < slen:
                    end += 1
                continue
            break
        return end

    n = len(text)
    is_long = long_text_threshold > 0 and n > long_text_threshold
    # Determine grapheme-safe lead-in boundary (10–18 chars) when adaptive long-text mode is active.
    lead_limit = n
    if is_long:
        probe = 0
        target_lead = min(18, max(10, long_text_threshold // 12))
        while probe < n and probe < target_lead:
            probe = _next_grapheme_end(text, probe)
        lead_limit = probe

    i = 0
    while i < lead_limit:
        ch = text[i]
        mapped = _map_physical_char(ch)
        if mapped is not None:
            key, code, vk, shift = mapped
            pair = (prev_ch + ch).lower()
            if is_long:
                # Keep adaptive long-form articles comfortably within latency budget while retaining keystrokes.
                if i == 0:
                    flight = r.uniform(0.035, 0.075)
                elif pair in _FAST_BIGRAMS and not shift:
                    flight = r.gauss(0.042, 0.010)
                elif prev_ch == ch:
                    flight = r.gauss(0.068, 0.014)
                elif ch in " ./-@_:" or shift != prev_shift:
                    flight = r.gauss(0.088, 0.022)
                elif ch.isdigit():
                    flight = r.gauss(0.076, 0.018)
                else:
                    flight = r.gauss(0.058, 0.016)
                dwell = max(0.024, min(0.092, r.gauss(0.048, 0.012))) / spd
            else:
                # Short-input dwell/flight tuned closer to measured human keystroke distributions (~85ms hold).
                if i == 0:
                    flight = r.uniform(0.045, 0.095)
                elif pair in _FAST_BIGRAMS and not shift:
                    flight = r.gauss(0.058, 0.014)
                elif prev_ch == ch:
                    flight = r.gauss(0.092, 0.018)
                elif ch in " ./-@_:" or shift != prev_shift:
                    flight = r.gauss(0.115, 0.026)
                elif ch.isdigit():
                    flight = r.gauss(0.095, 0.022)
                else:
                    flight = r.gauss(0.078, 0.020)
                dwell = max(0.042, min(0.160, r.gauss(0.085, 0.018))) / spd

            # Occasional cognitive micro-hesitation (~5% probability)
            if i > 0 and r.random() < 0.05:
                flight += r.uniform(0.095, 0.185)

            flight = max(0.016, min(0.32, flight)) / spd
            steps.append(
                KeyStep(
                    kind="key",
                    text="\r" if ch == "\n" else ch,
                    flight_sec=round(flight, 4),
                    dwell_sec=round(dwell, 4),
                    key=key,
                    code=code,
                    vk=vk,
                    shift=shift,
                )
            )
            prev_ch = ch
            prev_shift = shift
            i += 1
        else:
            # Non-ASCII (e.g. CJK / emoji): preserve full grapheme/ZWJ emoji clusters
            g1_end = _next_grapheme_end(text, i)
            end = g1_end
            if (
                g1_end < lead_limit
                and g1_end - i == 1
                and _map_physical_char(text[g1_end]) is None
                and r.random() < 0.55
            ):
                g2_end = _next_grapheme_end(text, g1_end)
                if g2_end - g1_end == 1:
                    end = g2_end
            chunk = text[i:end]
            flight = max(0.045, r.gauss(0.092, 0.024)) / spd
            steps.append(
                KeyStep(
                    kind="ime",
                    text=chunk,
                    flight_sec=round(flight, 4),
                    dwell_sec=0.0,
                )
            )
            prev_ch = chunk[-1]
            prev_shift = False
            i = end

    if i >= n:
        return steps

    # Long-form adaptive composition bursts: preserve physical Enter keys when paragraph
    # count is moderate (so Draft.js / ProseMirror / Lexical contenteditable editors create
    # genuine paragraph blocks), and scale chunk size so total duration stays ~1.8–3.2s.
    rem_len = n - i
    rem_newlines = text.count("\n", i)
    physical_newlines = rem_newlines <= 120
    target_bursts = 24
    base_chunk_size = max(72, (rem_len + target_bursts - 1) // target_bursts)
    punct_breaks = frozenset("。！？；.!?;，,、 ")

    # Scale per-burst and newline cadence so total burst-phase delay stays bounded (~1.4–2.8s / spd)
    nl_count = rem_newlines if physical_newlines else 0
    est_bursts = max(1, (rem_len // base_chunk_size) + nl_count)
    per_burst_mean = min(0.058, max(0.008, 1.15 / est_bursts))
    nl_dwell_mean = 0.022 if nl_count <= 24 else max(0.006, min(0.016, 0.55 / max(1, nl_count)))
    nl_flight_mean = 0.020 if nl_count <= 24 else max(0.006, min(0.016, 0.55 / max(1, nl_count)))

    while i < n:
        if physical_newlines and text[i] == "\n":
            flight = max(0.006, r.gauss(nl_flight_mean, nl_flight_mean * 0.22)) / spd
            dwell = max(0.006, min(0.042, r.gauss(nl_dwell_mean, nl_dwell_mean * 0.22))) / spd
            steps.append(
                KeyStep(
                    kind="key",
                    text="\r",
                    flight_sec=round(flight, 4),
                    dwell_sec=round(dwell, 4),
                    key="Enter",
                    code="Enter",
                    vk=13,
                    shift=False,
                )
            )
            i += 1
            continue

        jitter_span = int(base_chunk_size * r.uniform(0.75, 1.28))
        raw_end = min(n, i + max(32, jitter_span))
        if physical_newlines:
            nl_pos = text.find("\n", i)
            if 0 <= nl_pos < raw_end:
                raw_end = nl_pos

        # Snap near natural punctuation/space boundary if available in the last 30% of the burst,
        # then advance to a clean grapheme cluster boundary.
        if raw_end < n and (not physical_newlines or text[raw_end] != "\n"):
            search_floor = i + max(16, int((raw_end - i) * 0.68))
            probe_idx = raw_end
            while probe_idx > search_floor:
                if text[probe_idx - 1] in punct_breaks:
                    raw_end = probe_idx
                    break
                probe_idx -= 1

        end = i
        while end < raw_end:
            nxt = _next_grapheme_end(text, end)
            if physical_newlines and nxt > i and "\n" in text[end:nxt]:
                nl_off = text.find("\n", end, nxt)
                if nl_off > i:
                    end = nl_off
                break
            end = nxt
        if end <= i:
            end = _next_grapheme_end(text, i)

        chunk = text[i:end]
        flight = max(0.006, r.gauss(per_burst_mean, per_burst_mean * 0.25)) / spd
        steps.append(
            KeyStep(
                kind="ime",
                text=chunk,
                flight_sec=round(flight, 4),
                dwell_sec=0.0,
            )
        )
        i = end

    return steps
