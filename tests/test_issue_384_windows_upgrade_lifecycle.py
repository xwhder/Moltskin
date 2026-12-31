"""Regression tests for Issue #384: Windows Inno Setup overwrite upgrade & headless pythonw.exe lifecycle."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

import httpx
import pytest

from chromium import open_panel
from moltskin._platforms import windows as win_platform
from moltskin.services.core import config, db, main, updater
from moltskin.services.core.db import migrations as db_migrations


def test_moltskin_setup_iss_stops_app_scoped_processes_before_restart_manager():
    iss_path = Path(__file__).resolve().parents[1] / "release" / "windows" / "MoltskinSetup.iss"
    src = iss_path.read_text(encoding="utf-8")

    assert "[Code]" in src
    assert "function PrepareToInstall(var NeedsRestart: Boolean): String;" in src
    assert "function InitializeUninstall(): Boolean;" in src
    assert "procedure StopRunningMoltskin(const AppDir: String);" in src
    # Graceful profile/cookie flush via open_panel.py --quit with bounded wait
    assert "\\chromium\\open_panel.py" in src
    assert "--quit" in src
    # Pure Win32 kernel32 process enumeration & termination strictly scoped to {app}\ prefix (zero PowerShell/WMI)
    assert "K32EnumProcesses@kernel32.dll" in src
    assert "QueryFullProcessImageNameW@kernel32.dll" in src
    assert "TerminateProcess@kernel32.dll" in src
    assert "RootPrefixLower := LowerCase(AddBackslash(CleanDir));" in src
    assert "Copy(ImgLower, 1, Length(RootPrefixLower)) = RootPrefixLower" in src


def test_ensure_service_win32_reuses_healthy_daemon_without_duplicate_spawn(tmp_path, monkeypatch):
    monkeypatch.setattr(open_panel.sys, "platform", "win32")
    monkeypatch.setattr(open_panel, "_restart_stale_version_service_if_idle", lambda port, data: None)
    monkeypatch.setattr(open_panel, "service_matches", lambda port, data: True)

    spawned: list[list[str]] = []
    monkeypatch.setattr(
        open_panel.subprocess,
        "Popen",
        lambda args, **kw: spawned.append(list(args)),
    )

    with (tmp_path / "panel.log").open("w", encoding="utf-8") as log:
        open_panel.ensure_service(8765, tmp_path, log)
    assert spawned == []


def test_ensure_service_win32_rejects_foreign_occupied_port_without_spawning(tmp_path, monkeypatch):
    monkeypatch.setattr(open_panel.sys, "platform", "win32")
    monkeypatch.setattr(open_panel, "_restart_stale_version_service_if_idle", lambda port, data: None)
    monkeypatch.setattr(open_panel, "service_matches", lambda port, data: False)
    monkeypatch.setattr(open_panel, "_port_is_free", lambda port: False)
    monkeypatch.setattr(open_panel.time, "sleep", lambda _s: None)

    ticks = [0.0]

    def _fast_monotonic():
        ticks[0] += 1.2
        return ticks[0]

    monkeypatch.setattr(open_panel.time, "monotonic", _fast_monotonic)
    spawned: list[list[str]] = []
    monkeypatch.setattr(
        open_panel.subprocess,
        "Popen",
        lambda args, **kw: spawned.append(list(args)),
    )

    with (tmp_path / "panel.log").open("w", encoding="utf-8") as log:
        with pytest.raises(RuntimeError, match="occupied by a different service"):
            open_panel.ensure_service(8765, tmp_path, log)
    assert spawned == []


def test_serve_refuses_to_clobber_existing_daemon_pid_when_port_occupied(tmp_path, monkeypatch):
    pid_file = tmp_path / "daemon.pid"
    pid_file.write_text("42424\n", encoding="utf-8")
    monkeypatch.setattr(open_panel, "_port_is_free", lambda port: False)

    rc = open_panel._serve(8765, listener=None, data=tmp_path)
    assert rc == 1
    assert pid_file.read_text(encoding="utf-8").strip() == "42424"


def test_terminate_pid_win32_avoids_posix_sigkill_and_uses_windows_adapter(monkeypatch):
    monkeypatch.setattr(open_panel.sys, "platform", "win32")
    monkeypatch.delattr(open_panel.signal, "SIGKILL", raising=False)
    monkeypatch.setattr(
        open_panel.os,
        "kill",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("os.kill must not be called on win32")),
    )

    events: list[str] = []
    alive_checks = [True, True, False]

    monkeypatch.setattr(
        win_platform.WindowsPlatform,
        "pid_alive",
        lambda self, pid: alive_checks.pop(0) if alive_checks else False,
    )
    monkeypatch.setattr(
        win_platform.WindowsPlatform,
        "send_stop",
        lambda self, pid, engine: events.append(f"stop:{pid}:{engine}"),
    )
    monkeypatch.setattr(
        win_platform.WindowsPlatform,
        "send_kill",
        lambda self, pid: events.append(f"kill:{pid}"),
    )
    monkeypatch.setattr(open_panel.time, "sleep", lambda _s: None)

    open_panel._terminate_pid(9999, timeout_sec=0.5)
    assert events == ["stop:9999:chromium"]


def test_sweep_bundle_residual_processes_win32_only_sweeps_bundled_python(tmp_path, monkeypatch):
    monkeypatch.setattr(open_panel.sys, "platform", "win32")
    fake_root = tmp_path / "MoltskinApp"
    (fake_root / "python").mkdir(parents=True)
    monkeypatch.setattr(open_panel, "ROOT", fake_root)

    swept: list[int] = []
    monkeypatch.setattr(open_panel, "_terminate_pid", lambda pid, timeout_sec=2.0: swept.append(pid))
    monkeypatch.setattr(
        win_platform.WindowsPlatform,
        "pids_under_directory",
        lambda self, root_dir, exclude_pids=None: [3101, 3102],
    )

    # External system Python (e.g. pytest runner) -> must NOT sweep
    ext_py = tmp_path / "ExternalPython" / "python.exe"
    monkeypatch.setattr(open_panel.sys, "executable", str(ext_py))
    open_panel._sweep_bundle_residual_processes()
    assert swept == []

    # Bundled portable Python inside {app}\python\pythonw.exe -> sweeps stragglers under {app}
    bundled_pyw = fake_root / "python" / "pythonw.exe"
    monkeypatch.setattr(open_panel.sys, "executable", str(bundled_pyw))
    open_panel._sweep_bundle_residual_processes()
    assert swept == [3101, 3102]


def test_windows_non_resident_default_migration_preserves_explicit_choice(tmp_path, monkeypatch):
    monkeypatch.setattr(db_migrations.sys, "platform", "win32")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO settings(key, value) VALUES ('background_resident', 'true')")

    # Case 1: legacy auto-seeded install without data/background_resident -> migrates once to false
    db_migrations._migrate_windows_non_resident_default(conn)
    val = json.loads(conn.execute("SELECT value FROM settings WHERE key='background_resident'").fetchone()[0])
    assert val is False

    # User later enables background_resident -> re-running migration must not overwrite
    conn.execute("UPDATE settings SET value='true' WHERE key='background_resident'")
    db_migrations._migrate_windows_non_resident_default(conn)
    val2 = json.loads(conn.execute("SELECT value FROM settings WHERE key='background_resident'").fetchone()[0])
    assert val2 is True

    # Case 2: fresh DB where user already wrote explicit data/background_resident = "1"
    conn2 = sqlite3.connect(":memory:")
    conn2.row_factory = sqlite3.Row
    conn2.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn2.execute("INSERT INTO settings(key, value) VALUES ('background_resident', 'true')")
    (tmp_path / "background_resident").write_text("1", encoding="utf-8")
    db_migrations._migrate_windows_non_resident_default(conn2)
    val3 = json.loads(conn2.execute("SELECT value FROM settings WHERE key='background_resident'").fetchone()[0])
    assert val3 is True


def test_should_auto_exit_non_resident_checks_panel_profiles_and_updater(data_dir, monkeypatch):
    db.init_db()
    db.set_setting("background_resident", False)
    monkeypatch.setattr(main.launcher, "reap_stale", lambda: 0)

    panel_open = [True]
    monkeypatch.setattr(main, "_is_control_panel_open", lambda: panel_open[0])

    # Before panel opened once or while panel is open -> do not exit
    assert main._should_auto_exit_non_resident(panel_opened_once=False) is False
    assert main._should_auto_exit_non_resident(panel_opened_once=True) is False

    # Panel closed, non-resident, zero sessions -> exit
    panel_open[0] = False
    assert main._should_auto_exit_non_resident(panel_opened_once=True) is True

    # background_resident=True -> stay resident
    db.set_setting("background_resident", True)
    assert main._should_auto_exit_non_resident(panel_opened_once=True) is False
    db.set_setting("background_resident", False)

    # Updater downloading -> do not interrupt
    monkeypatch.setattr(
        main.updater.manager,
        "current_info",
        lambda: {"job": {"state": "downloading"}},
    )
    assert main._should_auto_exit_non_resident(panel_opened_once=True) is False
    monkeypatch.setattr(
        main.updater.manager,
        "current_info",
        lambda: {"job": {"state": "idle"}},
    )

    # Active profile running -> stay alive until browser closes
    ts = db.now()
    with db.session() as conn:
        conn.execute(
            "INSERT INTO profiles(id, name, user_data_dir, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'running', ?, ?)",
            ("pf_win_live", "Live Window", str(data_dir / "pf_win_live"), ts, ts),
        )
    assert main._should_auto_exit_non_resident(panel_opened_once=True) is False


def test_windows_in_app_updater_flushes_profiles_before_launching_installer(data_dir, monkeypatch):
    payload = b"MZ-fake-moltskin-setup-payload"
    sha = hashlib.sha256(payload).hexdigest()

    def fake_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u.endswith(".exe"):
            return httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})
        if u.endswith("SHA256SUMS.txt"):
            return httpx.Response(200, text=f"{sha}  Moltskin-99.2.0-Setup-x64.exe\n")
        return httpx.Response(404)

    orig_client = httpx.Client
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(
        updater.httpx,
        "Client",
        lambda *args, **kwargs: orig_client(transport=httpx.MockTransport(fake_handler)),
    )

    events: list[str] = []
    monkeypatch.setattr(
        updater.launcher,
        "stop_all_active",
        lambda actor="": events.append(f"stop_all:{actor}") or {"stopped_count": 0},
    )
    monkeypatch.setattr(
        updater.os,
        "startfile",
        lambda path: events.append(f"startfile:{Path(path).name}"),
        raising=False,
    )

    mgr = updater.UpdateManager()
    info = {
        "latest_version": "99.2.0",
        "asset_name": "Moltskin-99.2.0-Setup-x64.exe",
        "asset_size": len(payload),
        "download_url": "https://example.com/Moltskin-99.2.0-Setup-x64.exe",
        "sha256_url": "https://example.com/SHA256SUMS.txt",
    }
    mgr._run_download_and_apply(info)
    job = mgr.current_info()["job"]
    assert job["state"] == "ready_manual"
    assert events == [
        "stop_all:self-update",
        "startfile:Moltskin-99.2.0-Setup-x64.exe",
    ]
