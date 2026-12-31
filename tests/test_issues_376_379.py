"""Regression tests for Issues #377, #378, and #379."""

from __future__ import annotations

import random

from moltskin.services.core import config, geoip, humanize
from moltskin.services.core.cdp_ops import input_ops, runner


def test_issue377_wheel_empty_integer_deltas_and_platform_notches(tmp_path):
    assert humanize.wheel_notch_for_platform("windows") == 100
    assert humanize.wheel_notch_for_platform("linux") == 120
    assert humanize.wheel_notch_for_platform("macos") == 40
    assert humanize.generate_wheel_steps(0.0, 0.0) == []

    rng = random.Random(377)
    steps = humanize.generate_wheel_steps(0.0, 540.0, rng=rng)
    assert len(steps) >= 6
    assert sum(dy for _, dy, _ in steps) == 540.0
    assert all(dx == 0.0 for dx, _, _ in steps)
    assert all(float(dx).is_integer() and float(dy).is_integer() for dx, dy, _ in steps)

    # Discrete whole-notch mode for Windows wheel (100px per notch)
    notches = humanize.generate_wheel_steps(0.0, 320.0, notch_px=100, rng=rng)
    assert len(notches) == 3
    assert all(dx == 0.0 and dy == 100.0 for dx, dy, _ in notches)
    neg_notches = humanize.generate_wheel_steps(-120.0, 0.0, notch_px=120, rng=rng)
    assert len(neg_notches) == 1 and neg_notches[0][0] == -120.0 and neg_notches[0][1] == 0.0

    # scroll_op skips dispatching mouseWheel on zero delta
    dispatched: list[dict] = []

    class _FakeSession:
        profile_dir = tmp_path

        def attach_page(self, target_id="", activate=False):
            return ("sid_1", {"target_id": "tab_1", "url": "https://example.com"})

        def eval_isolated(self, sid, expr, await_promise=True):
            return {"w": 1280, "h": 800, "dpr": 1.0, "x": 0, "y": 0}

        def call(self, method, params=None, session_id=None):
            if method == "Input.dispatchMouseEvent":
                dispatched.append(dict(params or {}))
            return {}

        def send_async(self, method, params=None, session_id=None):
            if method == "Input.dispatchMouseEvent":
                dispatched.append(dict(params or {}))
            return None

    for h_mode in (True, False):
        dispatched.clear()
        res = runner.run_sync(_FakeSession(), input_ops.scroll_op(delta_x=0, delta_y=0, humanize_input=h_mode))
        assert res["wheel_ticks"] == 0
        assert not [e for e in dispatched if e.get("type") == "mouseWheel"]


def test_issue378_short_input_typing_dwell_closer_to_human_baseline():
    rng = random.Random(378)
    dwells: list[float] = []
    for _ in range(25):
        plan = humanize.generate_typing_plan("hello world test", speed=1.0, rng=rng)
        dwells.extend(step.dwell_sec for step in plan if step.kind == "key")
    mean_dwell = sum(dwells) / len(dwells)
    assert 0.068 <= mean_dwell <= 0.105, f"unexpected mean dwell: {mean_dwell:.4f}s"
    assert all(0.042 <= d <= 0.160 for d in dwells)


def test_issue379_geoip_expanded_iso_coverage_all_valid():
    assert len(geoip._COUNTRY_LANGUAGES) >= 130
    assert len(geoip._COUNTRY_TIMEZONES) >= 130
    assert set(geoip._COUNTRY_LANGUAGES) == set(geoip._COUNTRY_TIMEZONES)

    for code, lang in geoip._COUNTRY_LANGUAGES.items():
        assert lang in config.CHROMIUM_BROWSER_LANGUAGES, f"{code}: invalid locale {lang!r}"
        assert geoip.locale_for_country(code) == lang

    for code, tz in geoip._COUNTRY_TIMEZONES.items():
        assert config.valid_browser_timezone(tz), f"{code}: invalid timezone {tz!r}"
        assert geoip.timezone_for_country(code) == tz

    for sample_cc, sample_tz in (
        ("SC", "Indian/Mahe"),
        ("MU", "Indian/Mauritius"),
        ("NP", "Asia/Kathmandu"),
        ("MM", "Asia/Yangon"),
        ("KH", "Asia/Phnom_Penh"),
        ("IR", "Asia/Tehran"),
        ("GH", "Africa/Accra"),
        ("JM", "America/Jamaica"),
        ("FJ", "Pacific/Fiji"),
    ):
        assert geoip.timezone_for_country(sample_cc) == sample_tz
        assert geoip.locale_for_country(sample_cc) in config.CHROMIUM_BROWSER_LANGUAGES

    assert geoip.locale_for_country("ZZ") == ""
    assert geoip.timezone_for_country("ZZ") == ""
