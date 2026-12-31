"""Start or reuse the local service and open the desktop environment manager."""
from __future__ import annotations

import argparse
import contextlib
import errno
import hmac
import http.client
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:  # POSIX advisory locking
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

if __package__:
    from . import macos_bundle, native
else:
    import macos_bundle
    import native

from moltskin._platforms import locks as file_locks
ACTIVATE_MANAGER = """
ObjC.import('AppKit')
ObjC.import('CoreGraphics')
function isManagerWindow(window, pid) {
    // Chromium also owns layer-zero menu strips and small accessory surfaces.
    const bounds = window.kCGWindowBounds
    return window.kCGWindowOwnerPID === pid && window.kCGWindowLayer === 0 &&
        bounds && bounds.Width >= 200 && bounds.Height >= 120
}
function run(args) {
    const pid = Number(args[0])
    const until = Date.now() + Number(args[1] || 0)
    do {
        const windows = $.CGWindowListCopyWindowInfo($.kCGWindowListExcludeDesktopElements, 0)
        const rows = ObjC.deepUnwrap(ObjC.castRefToObject(windows))
        if (rows.some(w => isManagerWindow(w, pid))) {
            const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid)
            return app && app.activateWithOptions(3) ? 'yes' : 'no'
        }
        if (Date.now() >= until) return 'no'
        $.NSThread.sleepForTimeInterval(0.1)
    } while (true)
}
"""

HAS_MANAGER_WINDOW = """
ObjC.import('CoreGraphics')
function isManagerWindow(window, pid) {
    const bounds = window.kCGWindowBounds
    return window.kCGWindowOwnerPID === pid && window.kCGWindowLayer === 0 &&
        bounds && bounds.Width >= 200 && bounds.Height >= 120
}
function run(args) {
    const pid = Number(args[0])
    const windows = $.CGWindowListCopyWindowInfo($.kCGWindowListExcludeDesktopElements, 0)
    const rows = ObjC.deepUnwrap(ObjC.castRefToObject(windows))
    return rows.some(w => isManagerWindow(w, pid)) ? 'yes' : 'no'
}
"""


def _detached_kwargs() -> dict:
    """Start a child that outlives this launcher on either platform."""
    if sys.platform == "win32":
        # CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        return {"creationflags": 0x00000200 | 0x00000008}
    return {"start_new_session": True}


@contextlib.contextmanager
def _exclusive_lock(handle):
    """Cross-platform exclusive lock for ``data/panel.lock``."""
    with file_locks.exclusive(handle):
        yield


def _current_app_version() -> str:
    try:
        from moltskin import __version__
        return str(__version__ or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _probe_service_health(port: int, data: Path) -> dict | None:
    challenge = secrets.token_hex(16)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        token = (data / "api.token").read_text(encoding="utf-8").strip()
        if not token:
            return None
        conn.request("GET", f"/api/v1/health?panel_challenge={challenge}")
        response = conn.getresponse()
        if response.status != 200:
            return None
        health = json.loads(response.read(4096))
        expected = hmac.digest(token.encode(), b"moltskin-panel-v1\0" + challenge.encode(), "sha256").hex()
        if not isinstance(health, dict):
            return None
        proof = health.get("panel_proof")
        if not (isinstance(proof, str) and hmac.compare_digest(proof.encode(), expected.encode())):
            return None
        return health
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def service_matches(port: int, data: Path) -> bool:
    return _probe_service_health(port, data) is not None


def _close_manager_windows(port: int, data: Path) -> None:
    """Terminate any running Control Panel Chromium window so the next open reloads cleanly."""
    saved_port = data / "manager-port"
    for prof_name in ("manager-desktop", "manager-browser"):
        prof = data / prof_name
        if prof.is_dir() and native.chromium_owns_directory(prof):
            try:
                pid_str = manager_pid(prof, port, saved_port)
                if pid_str and pid_str.isdigit():
                    _terminate_pid(int(pid_str), timeout_sec=4.0)
            except Exception:  # noqa: BLE001
                pass


def _restart_stale_version_service_if_idle(port: int, data: Path) -> None:
    """When the user upgrades Moltskin.app in place while an older daemon is resident,
    restart the old daemon and stale Control Panel window cleanly if no browser profiles are running."""
    current_ver = _current_app_version()
    if not current_ver:
        return
    health = _probe_service_health(port, data)
    if not health:
        return
    running_ver = str(health.get("version") or "").strip()
    if not running_ver or running_ver == current_ver:
        return
    # Never disrupt active user browser sessions during an in-place app launch.
    running_profiles = 0
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        token = (data / "api.token").read_text(encoding="utf-8").strip()
        conn.request("GET", "/api/v1/stats", headers={"Authorization": f"Bearer {token}"})
        resp = conn.getresponse()
        if resp.status == 200:
            payload = json.loads(resp.read(8192))
            stats = payload.get("data", payload) if isinstance(payload, dict) else {}
            running_profiles = int(stats.get("profiles_running", stats.get("running", 0)) or 0)
    except (OSError, ValueError, http.client.HTTPException):
        return
    finally:
        conn.close()
    if running_profiles > 0:
        return
    # Stop the idle outdated daemon and close any stale Control Panel window so
    # ensure_service/open_manager launch the updated version and reload fresh UI assets.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        token = (data / "api.token").read_text(encoding="utf-8").strip()
        conn.request(
            "POST",
            "/api/v1/system/prepare-quit",
            headers={"Authorization": f"Bearer {token}", "X-Moltskin-Shutdown": "1"},
        )
        conn.getresponse().read(4096)
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    _close_manager_windows(port, data)
    pid_file = data / "daemon.pid"
    if pid_file.is_file():
        try:
            daemon_pid = int(pid_file.read_text(encoding="utf-8").strip())
            _terminate_pid(daemon_pid, timeout_sec=4.0)
        except (OSError, ValueError):
            pass
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not _port_is_free(port):
        time.sleep(0.1)


def _service_env(port: int, data: Path) -> dict[str, str]:
    return dict(os.environ, MOLTSKIN_PORT=str(port), MOLTSKIN_HOST="127.0.0.1",
                MOLTSKIN_DATA_DIR=str(data), MOLTSKIN_MANAGER_URL=f"http://127.0.0.1:{port}")


def _read_panel_ui_mode(data: Path) -> str:
    try:
        raw = (data / "panel_ui_mode").read_text(encoding="utf-8").strip().lower()
        if raw in ("light", "dark"):
            return raw
    except OSError:
        pass
    return "light"


def _ensure_panel_preferences(profile: Path, data: Path | None = None) -> None:
    """Disable Chromium's built-in password manager & sync panel color scheme."""
    try:
        default_dir = profile / "Default"
        default_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        prefs_path = default_dir / "Preferences"
        prefs: dict = {}
        if prefs_path.is_file():
            try:
                loaded = json.loads(prefs_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    prefs = loaded
            except (OSError, ValueError):
                prefs = {}
        prefs["credentials_enable_service"] = False
        prof_section = prefs.setdefault("profile", {})
        if isinstance(prof_section, dict):
            prof_section["password_manager_enabled"] = False
            prof_section["password_manager_leak_detection"] = False
        autofill_section = prefs.setdefault("autofill", {})
        if isinstance(autofill_section, dict):
            autofill_section["profile_enabled"] = False
        if data is not None:
            mode = _read_panel_ui_mode(data)
            browser_section = prefs.setdefault("browser", {})
            if isinstance(browser_section, dict):
                theme_section = browser_section.setdefault("theme", {})
                if isinstance(theme_section, dict):
                    theme_section["color_scheme2"] = 2 if mode == "dark" else 1
        tmp_path = default_dir / "Preferences.tmp"
        tmp_path.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(prefs_path)
    except OSError:
        pass


def ensure_service(port: int, data: Path, log) -> None:
    _restart_stale_version_service_if_idle(port, data)
    if service_matches(port, data):
        return
    child = None
    if sys.platform == "win32":
        # Windows cannot pass the listening socket to a child by file
        # descriptor, so the child binds the port itself. Check port readiness
        # before spawning so reopening Moltskin never launches a duplicate
        # headless pythonw.exe --serve that clobbers data/daemon.pid (#384).
        if not _port_is_free(port):
            wait_until = time.monotonic() + 3.0
            while time.monotonic() < wait_until:
                if service_matches(port, data):
                    return
                if _port_is_free(port):
                    break
                time.sleep(0.15)
            else:
                raise RuntimeError(f"Port {port} is occupied by a different service or data directory.")
        try:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--serve"],
                cwd=ROOT, env=_service_env(port, data), stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, **_detached_kwargs(),
            )
        except OSError as exc:
            raise RuntimeError(f"The local Moltskin service could not be started: {exc}") from exc
        deadline = time.monotonic() + 25
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
                listener.listen()
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE:
                    raise
            else:
                fd = listener.fileno()
                child = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--serve-fd", str(fd)],
                    cwd=ROOT, env=_service_env(port, data), pass_fds=(fd,), start_new_session=True,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                )
        deadline = time.monotonic() + (25 if child else 3)
    while time.monotonic() < deadline:
        if service_matches(port, data):
            return
        if child and child.poll() is not None:
            break
        time.sleep(0.15)
    if child is None:
        raise RuntimeError(f"Port {port} is occupied by a different service or data directory.")
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
    raise RuntimeError(f"The local Moltskin service did not start. See {log.name}.")


def _process_command(pid: int) -> str:
    if sys.platform == "win32":
        from moltskin._platforms import current as host_platform

        return host_platform.process_command(pid) or ""
    try:
        command = subprocess.run(
            ["ps", "-ww", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, errors="replace", timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return command.stdout if command.returncode == 0 else ""


def manager_pid(profile: Path, port: int, saved_port: Path) -> str | None:
    if not native.chromium_owns_directory(profile):
        return None
    if not saved_port.is_file() or saved_port.read_text().strip() != str(port):
        raise RuntimeError("Close the existing Moltskin manager window before changing its port.")
    if sys.platform == "win32":
        from moltskin._platforms.windows import find_process_for_user_data

        pid = find_process_for_user_data(profile)
        if pid is None:
            raise RuntimeError("The manager profile is in use by another browser.")
        return str(pid)
    host, _, pid = os.readlink(profile / "SingletonLock").rpartition("-")
    if host != socket.gethostname() or not pid.isascii() or not pid.isdigit():
        raise RuntimeError("The manager profile is in use by another browser.")
    return pid


def _ensure_panel_dock_shim(data: Path) -> Path | None:
    """Return a macOS panel dock shim dylib, compiling from panel_dock_shim.m on demand."""
    if sys.platform != "darwin":
        return None
    here = Path(__file__).resolve().parent
    prebuilt = here / "libmoltskin_panel_dock.dylib"
    if prebuilt.is_file():
        return prebuilt
    source = here / "panel_dock_shim.m"
    if not source.is_file():
        return None
    cache_dir = data / "cache"
    cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    cached = cache_dir / "libmoltskin_panel_dock.dylib"
    try:
        if cached.is_file() and cached.stat().st_mtime >= source.stat().st_mtime:
            return cached
        clang = shutil.which("clang")
        if not clang:
            return None
        tmp_out = cache_dir / f".libmoltskin_panel_dock.{os.getpid()}.dylib"
        proc = subprocess.run(
            [
                clang,
                "-dynamiclib",
                "-O2",
                "-framework",
                "Cocoa",
                "-o",
                str(tmp_out),
                str(source),
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode == 0 and tmp_out.is_file():
            tmp_out.replace(cached)
            return cached
        tmp_out.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        return cached if cached.is_file() else None
    return None


def open_manager(port: int, data: Path) -> None:
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (data / "panel.lock").open("a") as lock, (data / "panel.log").open("a") as log:
        with _exclusive_lock(lock):
            ensure_service(port, data, log)
            saved_port = data / "manager-port"
            saved_version = data / "manager-version"
            current_ver = _current_app_version()
            app_switch = f"--app=http://127.0.0.1:{port}/#/windows"
            profile = data / "manager-desktop"
            previous = data / "manager-browser"
            if not profile.exists() and previous.is_dir():
                # Reuse the prior manager's display preferences on a cold upgrade.
                # A still-open tabbed manager keeps its process and all its tabs.
                pid = manager_pid(previous, port, saved_port)
                if pid is None:
                    profile = previous
                elif app_switch in _process_command(int(pid)).split():
                    profile = previous
            profile.mkdir(mode=0o700, exist_ok=True)
            _ensure_panel_preferences(profile, data)
            pid = manager_pid(profile, port, saved_port)
            if pid and current_ver and saved_version.is_file():
                try:
                    panel_ver = saved_version.read_text(encoding="utf-8").strip()
                except OSError:
                    panel_ver = ""
                if panel_ver and panel_ver != current_ver:
                    health = _probe_service_health(port, data)
                    live_ver = str((health or {}).get("version") or "").strip()
                    if live_ver == current_ver:
                        _close_manager_windows(port, data)
                        pid = manager_pid(profile, port, saved_port)
            if pid and sys.platform == "win32":
                from moltskin._platforms.windows import bring_process_to_front

                # A double click can arrive after the Chromium lock but before
                # its first window exists.
                if bring_process_to_front(int(pid), timeout=3.0):
                    return
            if pid and sys.platform == "darwin":
                # A double click can arrive after the Chromium lock but before its first window.
                result = subprocess.run(
                    ["/usr/bin/osascript", "-l", "JavaScript", "-e", ACTIVATE_MANAGER, pid, "3000"],
                    capture_output=True, text=True, errors="replace", timeout=5, check=False,
                )
                if result.returncode == 0 and result.stdout.strip() == "yes":
                    return
            # A closed app window may still have a live Chromium singleton. Reopen
            # using its existing bundle without changing files beneath that process.
            panel_app = data / f"{macos_bundle.resolve_panel_branding()[0]}.app"
            existing_panel = native.host_platform.resolve_chromium_binary(panel_app)
            busy_panel = bool(pid) or (profile != previous and native.chromium_owns_directory(previous))
            if sys.platform == "darwin" and not busy_panel and existing_panel.is_file():
                # LaunchServices can launch the app directly using a different
                # profile. Its main process and helpers also need the old bundle.
                processes = subprocess.run(
                    ["/bin/ps", "-axww", "-o", "comm="],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=True,
                )
                prefix = str(panel_app.resolve() / "Contents") + "/"
                busy_panel = any(line.lstrip().startswith(prefix) for line in processes.stdout.splitlines())
            if sys.platform == "darwin" and busy_panel and existing_panel.is_file():
                panel_binary = existing_panel
            else:
                try:
                    panel_binary, _ = native.probe(native.default_binary(), capability="moltskin-panel")
                except FileNotFoundError:
                    panel_binary, _ = native.probe(native.resolve_build("").binary, capability="moltskin-panel")
                if sys.platform == "darwin" and not busy_panel:
                    panel_binary = macos_bundle.ensure_panel_app(panel_binary, data)
            saved_port.write_text(str(port), encoding="utf-8")
            if current_ver:
                saved_version.write_text(current_ver, encoding="utf-8")
            panel_url = f"http://127.0.0.1:{port}/#/windows"
            args = [str(panel_binary), f"--user-data-dir={profile}", f"--moltskin-panel-port={port}",
                    "--no-first-run", "--no-default-browser-check",
                    "--disable-backgrounding-occluded-windows",
                    "--window-size=1680,980", f"--app={panel_url}"]
            if sys.platform == "darwin" and not _read_background_resident_flag(data):
                try:
                    _, _, panel_caps = native.probe_capabilities(Path(panel_binary))
                    if native.QUIT_ON_LAST_WINDOW_CLOSE_CAPABILITY in panel_caps:
                        args.append("--" + native.QUIT_ON_LAST_WINDOW_CLOSE_CAPABILITY)
                except Exception:  # noqa: BLE001
                    pass
            if sys.platform == "win32" and os.environ.get("MOLTSKIN_DISABLE_PANEL_WCO") != "1":
                try:
                    _, _, panel_caps = native.probe_capabilities(Path(panel_binary))
                    if native.PANEL_WCO_CAPABILITY in panel_caps:
                        args.append("--" + native.PANEL_WCO_CAPABILITY)
                except Exception:  # noqa: BLE001
                    pass
            if sys.platform.startswith("linux"):
                args.extend(["--class=moltskin", "--password-store=basic"])
                if Path("/sys/module/nouveau").is_dir() and not os.environ.get("MOLTSKIN_LINUX_FORCE_GPU"):
                    args.append("--disable-gpu")
            panel_env = os.environ.copy()
            if sys.platform == "darwin":
                dock_shim = _ensure_panel_dock_shim(data)
                if dock_shim and dock_shim.is_file():
                    panel_env["DYLD_INSERT_LIBRARIES"] = str(dock_shim)
                    panel_env["MOLTSKIN_PANEL_UDD"] = str(profile)
                    panel_env["MOLTSKIN_PANEL_APP_URL"] = panel_url
                    panel_env["MOLTSKIN_PANEL_THEME_FILE"] = str(data / "panel_ui_mode")
            child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     env=panel_env, **_detached_kwargs())
            # Release the launch lock once Chromium owns its user-data directory.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if native.chromium_owns_directory(profile):
                    return
                if child.poll() is not None:
                    raise RuntimeError(f"The Chromium manager exited during startup. See {log.name}.")
                time.sleep(0.1)
            raise RuntimeError(f"Chromium has not opened the manager yet. See {log.name}.")


def _serve(port: int, listener: socket.socket | None = None, data: Path | None = None) -> int:
    sys.path.insert(0, str(ROOT))
    if listener is None and not _port_is_free(port):
        # Refuse to clobber or unlink an active owner's daemon.pid if the port is already bound.
        return 1
    pid_file = None
    if data is not None:
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        pid_file = data / "daemon.pid"
        pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
    try:
        import uvicorn
        from moltskin.services.core import main as core_main

        server = uvicorn.Server(uvicorn.Config("moltskin.services.core.main:app", host="127.0.0.1",
                                               port=port, access_log=False))
        core_main.register_daemon_shutdown_hook(lambda: setattr(server, "should_exit", True))
        try:
            server.run(sockets=[listener] if listener is not None else None)
        finally:
            core_main.register_daemon_shutdown_hook(None)
    finally:
        if pid_file is not None:
            try:
                if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    pid_file.unlink(missing_ok=True)
            except OSError:
                pass
    return 0


def _read_background_resident_flag(data: Path) -> bool:
    default_resident = sys.platform != "win32"
    flag = data / "background_resident"
    if not flag.is_file():
        return default_resident
    try:
        return flag.read_text(encoding="utf-8").strip() != "0"
    except OSError:
        return default_resident


def _has_visible_macos_window(pid: int) -> bool:
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", HAS_MANAGER_WINDOW, str(pid)],
            capture_output=True, text=True, errors="replace", timeout=2.5, check=False,
        )
        if result.returncode == 0:
            return result.stdout.strip() == "yes"
    except (OSError, subprocess.SubprocessError):
        pass
    return True


def _is_manager_panel_open(data: Path) -> bool:
    for prof_name in ("manager-desktop", "manager-browser"):
        prof = data / prof_name
        if prof.is_dir() and native.chromium_owns_directory(prof):
            if sys.platform != "darwin":
                return True
            try:
                host, _, pid_str = os.readlink(prof / "SingletonLock").rpartition("-")
                if host == socket.gethostname() and pid_str.isascii() and pid_str.isdigit():
                    if _has_visible_macos_window(int(pid_str)):
                        return True
                    continue
            except OSError:
                pass
            return True
    return False


def _sweep_bundle_residual_processes() -> None:
    """Terminate any lingering processes executed from inside the current packaged bundle/install root."""
    if sys.platform == "win32":
        from moltskin._platforms.windows import WindowsPlatform, normalized_path

        win = WindowsPlatform()
        exe_norm = normalized_path(sys.executable)
        root_prefix = normalized_path(ROOT).rstrip("\\/") + os.sep
        if not exe_norm.startswith(root_prefix):
            return
        for pid in win.pids_under_directory(ROOT, exclude_pids={os.getpid(), os.getppid()}):
            _terminate_pid(pid, timeout_sec=2.0)
        return
    if sys.platform != "darwin":
        return
    exe = os.path.realpath(sys.executable)
    marker = ".app/Contents/"
    idx = exe.find(marker)
    if idx < 0:
        return
    bundle_prefix = exe[: idx + len(marker)]
    my_pid = os.getpid()
    parent_pid = os.getppid()
    try:
        out = subprocess.check_output(
            ["/bin/ps", "-axo", "pid=,command="],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3.0,
        )
    except Exception:  # noqa: BLE001
        return
    stragglers: list[int] = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        pid = int(parts[0])
        cmd = parts[1]
        if pid in (my_pid, parent_pid) or pid <= 1:
            continue
        if bundle_prefix in cmd:
            stragglers.append(pid)
    for pid in stragglers:
        _terminate_pid(pid, timeout_sec=2.0)


def service_status(port: int, data: Path) -> dict:
    panel_open = _is_manager_panel_open(data)
    bg_resident = _read_background_resident_flag(data)
    if not service_matches(port, data):
        return {
            "online": False,
            "running_profiles": 0,
            "panel_open": panel_open,
            "background_resident": bg_resident,
            "port": port,
        }
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        token = (data / "api.token").read_text(encoding="utf-8").strip()
        conn.request("GET", "/api/v1/stats", headers={"Authorization": f"Bearer {token}"})
        resp = conn.getresponse()
        if resp.status == 200:
            payload = json.loads(resp.read(8192))
            stats = payload.get("data", payload) if isinstance(payload, dict) else {}
            return {
                "online": True,
                "running_profiles": int(stats.get("profiles_running", stats.get("running", 0)) or 0),
                "total_profiles": int(stats.get("profiles_total", stats.get("profiles", 0)) or 0),
                "panel_open": panel_open,
                "background_resident": bg_resident,
                "port": port,
            }
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return {
        "online": True,
        "running_profiles": 0,
        "panel_open": panel_open,
        "background_resident": bg_resident,
        "port": port,
    }


def _terminate_pid(pid: int, timeout_sec: float = 4.0) -> None:
    if pid <= 1:
        return
    if sys.platform == "win32":
        from moltskin._platforms.windows import WindowsPlatform

        win = WindowsPlatform()
        if not win.pid_alive(pid):
            return
        win.send_stop(pid, "chromium")
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if not win.pid_alive(pid):
                return
            time.sleep(0.1)
        win.send_kill(pid)
        kill_deadline = time.monotonic() + 2.0
        while time.monotonic() < kill_deadline and win.pid_alive(pid):
            time.sleep(0.05)
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)
    if hasattr(signal, "SIGKILL"):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def quit_manager(port: int, data: Path) -> None:
    """Gracefully flush & close active browser profiles, Control Panel window, and local daemon."""
    if service_matches(port, data):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
        try:
            token = (data / "api.token").read_text(encoding="utf-8").strip()
            conn.request(
                "POST",
                "/api/v1/system/prepare-quit",
                headers={"Authorization": f"Bearer {token}", "X-Moltskin-Shutdown": "1"},
            )
            conn.getresponse().read(4096)
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            conn.close()

    _close_manager_windows(port, data)

    pid_file = data / "daemon.pid"
    if pid_file.is_file():
        try:
            daemon_pid = int(pid_file.read_text(encoding="utf-8").strip())
            # Give Uvicorn's clean shutdown hook a brief window to finish lifespan teardown first.
            grace_deadline = time.monotonic() + 2.0
            while time.monotonic() < grace_deadline and not _port_is_free(port):
                time.sleep(0.1)
            _terminate_pid(daemon_pid, timeout_sec=5.0)
        except (OSError, ValueError):
            pass
        try:
            pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    # Sweep any lingering child processes inside Moltskin.app / Windows {app} so uninstall/upgrade never locks files
    _sweep_bundle_residual_processes()


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if sys.platform == "win32":
            excl_opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if excl_opt is not None:
                with contextlib.suppress(OSError):
                    probe.setsockopt(socket.SOL_SOCKET, excl_opt, 1)
        else:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def resolve_panel_port(data: Path) -> int:
    explicit = os.environ.get("MOLTSKIN_PORT", "").strip()
    if explicit:
        port = int(explicit)
        if not 1 <= port <= 65535:
            raise ValueError("MOLTSKIN_PORT must be between 1 and 65535")
        return port

    saved_port_file = data / "manager-port"
    saved: int | None = None
    if saved_port_file.is_file():
        try:
            cand_saved = int(saved_port_file.read_text(encoding="utf-8").strip())
            if 1 <= cand_saved <= 65535:
                saved = cand_saved
        except (OSError, ValueError):
            saved = None

    if saved is not None and service_matches(saved, data):
        return saved

    candidates = [8765] + [p for p in range(8766, 8799) if p != saved]
    if saved is not None and saved != 8765:
        for prof_name in ("manager-desktop", "manager-browser"):
            if (data / prof_name).is_dir() and native.chromium_owns_directory(data / prof_name):
                candidates = [saved, 8765] + [p for p in range(8766, 8799) if p != saved]
                break

    for cand in candidates:
        if service_matches(cand, data):
            return cand
    for cand in candidates:
        if _port_is_free(cand):
            return cand
    return saved or 8765


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve-fd", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--show-errors", action="store_true", help="show a native alert if launch fails")
    parser.add_argument("--status", action="store_true", help="print JSON daemon status and exit")
    parser.add_argument("--quit", action="store_true", help="gracefully stop running profiles, panel, and daemon")
    args = parser.parse_args()
    try:
        data = Path(os.environ.get("MOLTSKIN_DATA_DIR", ROOT / "data")).expanduser().resolve()
        port = resolve_panel_port(data)
        if args.serve_fd is not None:
            with socket.socket(fileno=args.serve_fd) as listener:
                return _serve(port, listener, data)
        if args.serve:
            return _serve(port, data=data)
        if args.status:
            print(json.dumps(service_status(port, data), ensure_ascii=False))
            return 0
        if args.quit:
            quit_manager(port, data)
            return 0
        open_manager(port, data)
        return 0
    except Exception as exc:  # noqa: BLE001
        message = str(exc) or exc.__class__.__name__
        err_log_path = None
        try:
            err_dir = Path(os.environ.get("MOLTSKIN_DATA_DIR", ROOT / "data")).expanduser().resolve()
            err_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            err_log_path = err_dir / "startup-error.log"
            err_log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            err_log_path = None
        if sys.stderr is not None:
            try:
                print(message, file=sys.stderr)
            except OSError:
                pass
        display_msg = f"{message}\n\nLog: {err_log_path}" if err_log_path else message
        if args.show_errors and sys.platform == "darwin":
            alert = 'on run argv\n display alert "Moltskin" message (item 1 of argv) as critical\nend run'
            subprocess.run(["/usr/bin/osascript", "-e", alert, display_msg], check=False)
        elif args.show_errors and sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, display_msg, "Moltskin", 0x00000010)
        return 1


if __name__ == "__main__":
    sys.exit(main())
