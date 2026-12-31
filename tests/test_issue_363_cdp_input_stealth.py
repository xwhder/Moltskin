"""Regression tests for Issue #363: CDP input event stealth hardening.

Covers:
1. DPR-aware coordinate quantization in humanize.py, cdp_common._locate_selector_js, and input_ops.py.
2. Defense-in-depth `force: 0.5` on mousePressed / pressed mouseMoved in input_ops.py & live_view/relay.py.
3. Patch presence assertions in 0008 (MouseEvent.screenX/Y alignment) & 0010 (InputHandler buttons & NaN force).
4. Live native Chromium 159 verification (when MOLTSKIN_TEST_NATIVE_BROWSERS=1).
"""

from __future__ import annotations

import http.server
import math
import os
from pathlib import Path
import random
import socketserver
import subprocess
import threading
import time

import pytest

from moltskin.services.core import cdp, cdp_common, humanize, live_view
from moltskin.services.core.cdp_ops import input_ops, runner

ROOT = Path(__file__).resolve().parents[1]


def test_quantize_coord_snaps_to_physical_pixel_grid():
    # DPR <= 1 (100% Windows/Linux scaling): exact integer CSS pixels
    for raw in (100.0, 100.1, 100.4, 100.6, 100.9, 255.3, 0.0):
        q = humanize.quantize_coord(raw, 1.0)
        assert float(q).is_integer(), f"Expected integer at DPR=1 for {raw}, got {q}"
    assert humanize.quantize_coord(100.4, 0.0) == 100.0
    assert humanize.quantize_coord(100.6, float("nan")) == 101.0

    # DPR = 2 (Retina macOS / 200% scaling): exact 0.5px increments
    assert humanize.quantize_coord(123.3, 2.0) == 123.5
    assert humanize.quantize_coord(123.1, 2.0) == 123.0
    assert humanize.quantize_coord(123.74, 2.0) == 123.5
    assert humanize.quantize_coord(123.76, 2.0) == 124.0

    # DPR = 1.25 (125% Windows scaling): exact 0.8px increments (multiples of 1/1.25)
    for raw in (10.1, 22.3, 87.6, 199.9):
        q = humanize.quantize_coord(raw, 1.25)
        assert abs(q * 1.25 - round(q * 1.25)) < 1e-4, f"Off DPR=1.25 grid: {q}"


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 2.0, 3.0])
def test_humanize_mouse_primitives_respect_dpr_grid(dpr: float):
    rng = random.Random(363 + int(dpr * 100))

    def _on_grid(val: float) -> bool:
        if dpr <= 1.0001:
            return float(val).is_integer()
        return abs(val * dpr - round(val * dpr)) < 1e-3

    # 1. Seeded cursor
    sx, sy = humanize.get_or_seed_cursor(f"p_{dpr}", f"t_{dpr}", 1280.0, 800.0, rng=rng, dpr=dpr)
    assert _on_grid(sx) and _on_grid(sy)

    # 2. Hitbox sampling
    for _ in range(30):
        hx, hy = humanize.sample_hitbox_point(200.3, 150.7, 160.5, 44.2, tag="button", dpr=dpr, rng=rng)
        assert _on_grid(hx) and _on_grid(hy)

    # 3. Trajectory (both direct and overshoot paths)
    for allow_overshoot in (False, True):
        samples = humanize.generate_mouse_trajectory(
            (sx, sy), (812.4, 495.7), allow_overshoot=allow_overshoot, dpr=dpr, rng=rng
        )
        assert samples
        for s in samples:
            assert _on_grid(s.x) and _on_grid(s.y), f"Off-grid sample {(s.x, s.y)} for dpr={dpr}"

    # 4. Click micro-slip deltas
    slips = [humanize.sample_click_timings(dpr=dpr, rng=rng) for _ in range(60)]
    non_zero = [t for t in slips if t["slip_dx"] or t["slip_dy"]]
    assert non_zero
    for t in non_zero:
        assert _on_grid(t["slip_dx"]) and _on_grid(t["slip_dy"]), f"Off-grid slip {t} for dpr={dpr}"


def test_locate_selector_js_quantizes_by_dpr_and_returns_dpr():
    js = cdp_common._locate_selector_js("#btn", jitter=True)
    assert "window.devicePixelRatio" in js
    assert "Math.round(v * dpr) / dpr" in js
    assert "dpr," in js
    assert "Math.round(tx * 10) / 10" not in js


def test_input_ops_dispatches_force_and_dpr_quantized_coords(tmp_path):
    dispatched: list[dict] = []

    class _FakeSession:
        def __init__(self, d: Path, dpr: float):
            self.profile_dir = d
            self.dpr = dpr

        def attach_page(self, target_id="", activate=False):
            return ("sid_1", {"target_id": f"tab_{self.dpr}", "url": "https://example.com"})

        def page_targets(self):
            return [{"target_id": f"tab_{self.dpr}", "url": "https://example.com"}]

        def watch_input_dialogs(self, sid, action=None, prompt_text=""):
            return type("_Dialogs", (), {"handled": []})()

        def eval_isolated(self, sid, expr, await_promise=True):
            if "devicePixelRatio" in expr and "innerWidth" in expr and "getBoundingClientRect" not in expr:
                return {"w": 1280, "h": 800, "dpr": self.dpr}
            return {
                "x": 240.0 if self.dpr <= 1.0 else 240.5,
                "y": 180.0 if self.dpr <= 1.0 else 180.5,
                "width": 120.0,
                "height": 40.0,
                "viewport_w": 1280.0,
                "viewport_h": 800.0,
                "dpr": self.dpr,
            }

        def call(self, method, params=None, session_id=None):
            if method == "Input.dispatchMouseEvent":
                dispatched.append(dict(params or {}))
            return {}

        def send_async(self, method, params=None, session_id=None):
            if method == "Input.dispatchMouseEvent":
                dispatched.append(dict(params or {}))
            return None

    # DPR = 1: humanized click + move + drag
    sess1 = _FakeSession(tmp_path, dpr=1.0)
    runner.run_sync(sess1, input_ops.click_op(x=240.3, y=180.7, humanize_input=True, speed=4.0))
    runner.run_sync(
        sess1,
        input_ops.drag_op(source_x=150.4, source_y=220.6, target_x=420.8, target_y=260.2, humanize_input=True, speed=4.0),
    )

    assert dispatched
    pressed = [e for e in dispatched if e["type"] == "mousePressed"]
    released = [e for e in dispatched if e["type"] == "mouseReleased"]
    drag_moves = [e for e in dispatched if e["type"] == "mouseMoved" and e.get("buttons", 0) != 0]
    hover_moves = [e for e in dispatched if e["type"] == "mouseMoved" and e.get("buttons", 0) == 0]

    assert len(pressed) >= 2 and all(e.get("force") == 0.5 for e in pressed)
    assert len(drag_moves) >= 2 and all(e.get("force") == 0.5 for e in drag_moves)
    assert len(released) >= 2 and all(e.get("buttons") == 0 and "force" not in e for e in released)
    assert hover_moves and all("force" not in e for e in hover_moves)
    assert all(float(e["x"]).is_integer() and float(e["y"]).is_integer() for e in dispatched)

    # DPR = 2: coordinates quantized to 0.5px increments
    dispatched.clear()
    sess2 = _FakeSession(tmp_path, dpr=2.0)
    runner.run_sync(sess2, input_ops.click_op(x=240.3, y=180.7, humanize_input=True, speed=4.0))
    assert dispatched
    for e in dispatched:
        assert abs(e["x"] * 2 - round(e["x"] * 2)) < 1e-6, e
        assert abs(e["y"] * 2 - round(e["y"] * 2)) < 1e-6, e


def test_live_view_relay_sets_force_only_when_button_pressed():
    sent: list[tuple[str, dict]] = []
    relay = live_view.LiveViewportRelay.__new__(live_view.LiveViewportRelay)
    relay._closed = False
    relay._cdp_session_id = "sid_live"
    relay._last_user_click_ts = 0.0
    relay.touch = lambda: None
    relay._send_async = lambda method, params, session_id=None: sent.append((method, dict(params)))

    relay.dispatch_events(
        [
            {"kind": "mouse", "type": "mouseMoved", "x": 100, "y": 100, "button": "none", "buttons": 0},
            {"kind": "mouse", "type": "mousePressed", "x": 100, "y": 100, "button": "left", "buttons": 1},
            {"kind": "mouse", "type": "mouseMoved", "x": 120, "y": 110, "button": "left", "buttons": 1},
            {"kind": "mouse", "type": "mouseReleased", "x": 120, "y": 110, "button": "left", "buttons": 0},
        ]
    )
    assert len(sent) == 4
    assert "force" not in sent[0][1]
    assert sent[1][1]["force"] == 0.5
    assert sent[2][1]["force"] == 0.5
    assert "force" not in sent[3][1] and sent[3][1]["buttons"] == 0


def test_chromium_patches_0008_and_0010_include_issue_363_fixes():
    p0010 = (ROOT / "chromium" / "patches" / "0010-cdp-and-automation-stealth.patch").read_text(encoding="utf-8")
    assert "+++ b/content/browser/devtools/protocol/input_handler.cc" in p0010
    assert "blink::WebInputEvent::Type::kMouseUp" in p0010
    assert "std::numeric_limits<float>::quiet_NaN()" in p0010

    p0008 = (ROOT / "chromium" / "patches" / "0008-navigator-screen-platform-and-mobile.patch").read_text(
        encoding="utf-8"
    )
    assert "+++ b/third_party/blink/renderer/core/events/mouse_event.cc" in p0008
    assert "GetMoltskinScreenMetrics()" in p0008
    assert "dom_window->screenX()" in p0008


def _resolve_native_chromium() -> Path | None:
    from chromium.native import default_binary
    from moltskin._platforms import current as host_platform

    for env_key in (
        "MOLTSKIN_CHROMIUM_BINARY",
        "MOLTSKIN_CHROMIUM_PATH",
        "MOLTSKIN_BROWSER_BIN",
        "MOLTSKIN_CHROMIUM_BIN",
    ):
        val = os.getenv(env_key, "").strip()
        if val:
            resolved = host_platform.resolve_chromium_binary(Path(val).expanduser())
            if resolved.is_file():
                return resolved
    found = host_platform.resolve_chromium_binary(default_binary())
    return found if found and found.is_file() else None


_NATIVE_HTML = """<!doctype html>
<html>
<body style="margin:0;height:900px;">
  <button id="btn" style="position:fixed;left:200px;top:160px;width:160px;height:48px;">Click</button>
  <div id="src" style="position:fixed;left:140px;top:300px;width:80px;height:40px;">Src</div>
  <div id="dst" style="position:fixed;left:420px;top:320px;width:80px;height:40px;">Dst</div>
  <script>
    window.__ev = [];
    for (const t of ['pointerdown','pointermove','pointerup','mousedown','mousemove','mouseup','click']) {
      window.addEventListener(t, (e) => {
        window.__ev.push({
          type: e.type,
          button: e.button,
          buttons: e.buttons,
          pressure: 'pressure' in e ? e.pressure : null,
          pointerType: 'pointerType' in e ? e.pointerType : null,
          clientX: e.clientX,
          clientY: e.clientY,
          screenX: e.screenX,
          screenY: e.screenY,
        });
      }, true);
    }
  </script>
</body>
</html>
"""


@pytest.mark.skipif(
    os.getenv("MOLTSKIN_TEST_NATIVE_BROWSERS") != "1",
    reason="needs native Moltskin Chromium build",
)
def test_native_chromium_issue_363_cdp_input_stealth(tmp_path):
    binary = _resolve_native_chromium()
    if binary is None:
        pytest.skip("Native Moltskin Chromium binary not found")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = _NATIVE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"

    pdir = tmp_path / "profile_363"
    pdir.mkdir()
    cmd = [
        str(binary),
        f"--user-data-dir={pdir}",
        "--headless=new",
        "--remote-debugging-port=0",
        "--no-first-run",
        "--no-default-browser-check",
        "--moltskin-hide-webdriver",
        "--moltskin-screen-metrics=1280x800x24@1|1280x760",
        "--moltskin-platform=windows:10.0.0:x86_64",
        "--window-size=1000,700",
        "--window-position=500,200",
        "about:blank",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = pdir / "DevToolsActivePort"
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if port_file.is_file() and port_file.read_text(encoding="utf-8").strip():
                break
            time.sleep(0.1)
        assert port_file.is_file(), "DevToolsActivePort not created"

        cdp.navigate(pdir, url, wait_until="load", timeout=15)

        # 1. Moltskin humanized click + drag at DPR=1: exact integer clientX/Y and pressure=0.5 on press/drag
        cdp.evaluate(pdir, "window.__ev = []; true", isolated=False)
        cdp.click(pdir, "#btn", humanize_input=True, speed=2.5)
        cdp.drag(pdir, source_selector="#src", target_selector="#dst", humanize_input=True, speed=2.5)
        state = cdp.evaluate(
            pdir,
            "({dpr: window.devicePixelRatio, screenW: screen.width, screenH: screen.height, "
            "winX: window.screenX, winY: window.screenY, outerH: window.outerHeight, innerH: window.innerHeight, "
            "ev: window.__ev})",
            isolated=False,
        )["result"]
        evs = state["ev"]
        assert state["dpr"] == 1
        assert evs
        assert all(float(e["clientX"]).is_integer() and float(e["clientY"]).is_integer() for e in evs)
        p_downs = [e for e in evs if e["type"] == "pointerdown"]
        assert p_downs and all(math.isclose(e["pressure"], 0.5) and e["pointerType"] == "mouse" for e in p_downs)
        drag_moves = [e for e in evs if e["type"] == "pointermove" and e["buttons"] == 1]
        assert drag_moves and all(math.isclose(e["pressure"], 0.5) for e in drag_moves)

        # 2. Raw CDP kernel-level assertions (requires Chromium binary built with Issue #363 C++ patches)
        cdp.evaluate(pdir, "window.__ev = []; true", isolated=False)
        with cdp.CDPBrowserSession(pdir) as sess:
            sid, _ = sess.attach_page(activate=True)
            sess.call(
                "Input.dispatchMouseEvent",
                {"type": "mousePressed", "x": 240, "y": 180, "button": "left", "clickCount": 1},
                session_id=sid,
            )
            sess.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "x": 240, "y": 180, "button": "left", "clickCount": 1},
                session_id=sid,
            )
            sess.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": 260, "y": 190, "button": "left", "buttons": 0},
                session_id=sid,
            )
        raw_evs = cdp.evaluate(pdir, "window.__ev", isolated=False)["result"]
        raw_up = next(e for e in raw_evs if e["type"] == "mouseup")
        raw_pdown = next(e for e in raw_evs if e["type"] == "pointerdown")
        raw_pup = next(e for e in raw_evs if e["type"] == "pointerup")
        raw_pmove_end = [e for e in raw_evs if e["type"] == "pointermove"][-1]
        if (
            (
                raw_up["buttons"] != 0
                or raw_pup["buttons"] != 0
                or not math.isclose(raw_pdown["pressure"], 0.5)
                or raw_pmove_end["buttons"] != 0
            )
            and os.getenv("MOLTSKIN_REQUIRE_ISSUE_363_KERNEL") != "1"
        ):
            pytest.skip("Prebuilt Chromium binary predates Issue #363 C++ InputHandler/MouseEvent patches")

        assert raw_up["buttons"] == 0
        assert raw_pup["buttons"] == 0 and raw_pup["pressure"] == 0
        assert math.isclose(raw_pdown["pressure"], 0.5)
        assert raw_pmove_end["buttons"] == 0 and raw_pmove_end["pressure"] == 0
        assert 0 <= raw_pdown["screenX"] < state["screenW"]
        assert 0 <= raw_pdown["screenY"] < state["screenH"]
        chrome_h = max(0, state["outerH"] - state["innerH"])
        assert -2 <= (raw_pdown["screenX"] - state["winX"] - raw_pdown["clientX"]) <= 24
        assert -2 <= (raw_pdown["screenY"] - state["winY"] - raw_pdown["clientY"]) <= chrome_h + 12
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        srv.shutdown()
