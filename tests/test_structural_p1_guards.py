"""Regression tests for pragmatic structural P1 guards."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time

import pytest
from fastapi.testclient import TestClient

from moltskin.services.core import agent, agent_memory, db, jobs, main, memory_governor, scheduler, team_sync
from moltskin.services.core.scraper_ops import jobs as scraper_jobs
from moltskin.services.core.security import get_token


@pytest.fixture
def api(data_dir: Path):
    with TestClient(main.app, headers={"Authorization": f"Bearer {get_token()}"}) as client:
        yield client


def test_jobs_global_concurrency_cap_across_batches():
    active = 0
    peak = 0
    lock = threading.Lock()
    started = threading.Event()
    release = threading.Event()

    def work(_item_id: str) -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            if active >= jobs.GLOBAL_MAX_WORKERS:
                started.set()
        release.wait(timeout=3.0)
        with lock:
            active -= 1

    created = [
        jobs.create("test", [{"id": f"b{b}_{i}", "name": f"n{i}"} for i in range(4)], work, workers=4)
        for b in range(5)
    ]
    assert started.wait(timeout=3.0)
    time.sleep(0.08)
    release.set()

    deadline = time.time() + 5.0
    while time.time() < deadline:
        states = [jobs.get(j["id"])["state"] for j in created]
        if all(s == "finished" for s in states):
            break
        time.sleep(0.02)
    assert all(jobs.get(j["id"])["ok"] == 4 for j in created)
    assert peak == jobs.GLOBAL_MAX_WORKERS


def test_jobs_create_returns_detached_snapshot():
    entered = threading.Event()
    release = threading.Event()

    def work(_item_id: str) -> None:
        entered.set()
        release.wait(timeout=3.0)

    snapshot = jobs.create("snapshot-test", [{"id": "p1", "name": "n1"}], work, workers=1)
    try:
        assert entered.wait(timeout=3.0)
        snapshot["done"] = 999
        snapshot["items"][0]["state"] = "corrupted"
        live = jobs.get(snapshot["id"])
        assert live is not None
        assert live["done"] == 0
        assert live["items"][0]["state"] != "corrupted"
    finally:
        release.set()

    deadline = time.time() + 5.0
    while time.time() < deadline and jobs.get(snapshot["id"])["state"] != "finished":
        time.sleep(0.02)
    assert jobs.get(snapshot["id"])["state"] == "finished"


def test_table_import_commit_concurrency_capped_to_two(api, monkeypatch):
    from moltskin.services.core import table_import

    active = 0
    peak = 0
    lock = threading.Lock()
    two_running = threading.Event()
    release = threading.Event()

    def fake_commit(**kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            if active >= 2:
                two_running.set()
        release.wait(timeout=3.0)
        with lock:
            active -= 1
        return {"created": 0, "updated": 0, "skipped": 0, "errors": []}

    monkeypatch.setattr(table_import, "commit_table", fake_commit)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(api.post, "/api/v1/import/table/commit", json={"pasted_text": "name\na"})
            for _ in range(4)
        ]
        assert two_running.wait(timeout=3.0)
        time.sleep(0.08)
        release.set()
        for f in futs:
            assert f.result(timeout=5.0).status_code == 200
    assert peak == 2


def test_delete_schedule_returns_404_when_missing_and_409_when_running(api):
    assert api.delete("/api/v1/schedules/sch_does_not_exist").status_code == 404
    created = api.post(
        "/api/v1/schedules",
        json={"name": "s1", "mode": "once", "action": "launch", "run_at": "2099-01-01T00:00", "target_type": "all"},
    ).raise_for_status().json()["data"]
    sid = created["id"]
    with db.session() as conn:
        conn.execute("UPDATE schedules SET run_owner=999 WHERE id=?", (sid,))
    assert api.delete(f"/api/v1/schedules/{sid}").status_code == 409
    with db.session() as conn:
        conn.execute("UPDATE schedules SET run_owner=0 WHERE id=?", (sid,))
    assert api.delete(f"/api/v1/schedules/{sid}").status_code == 200


def test_run_schedule_clears_run_owner_when_finish_fails(api, monkeypatch):
    sid = api.post(
        "/api/v1/schedules",
        json={"name": "f1", "mode": "daily", "action": "launch", "time_of_day": "09:00", "target_type": "all"},
    ).raise_for_status().json()["data"]["id"]
    monkeypatch.setattr(scheduler, "_execute_schedule", lambda s: {"ok": 1, "failed": 0, "summary": "done"})
    monkeypatch.setattr(scheduler, "_finish_schedule", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("db blip")))
    with pytest.raises(RuntimeError, match="db blip"):
        scheduler.run_schedule({"id": sid, "version": 1})
    with db.session() as conn:
        row = conn.execute("SELECT enabled, run_owner FROM schedules WHERE id=?", (sid,)).fetchone()
    assert (row["enabled"], row["run_owner"]) == (0, 0)


def test_deleted_agent_session_is_not_resurrected_on_persist(data_dir: Path):
    db.init_db()
    orch = agent.orchestrator
    sess = orch.get_or_create_session("ag_del_guard")
    sess.messages.append({"role": "user", "content": "hello"})
    assert orch._persist_session(sess) is True

    agent_memory.delete_agent_thread("ag_del_guard")
    assert sess.deleted is True
    sess.messages.append({"role": "assistant", "content": "late reply"})
    assert orch._persist_session(sess) is True

    with db.session() as conn:
        assert conn.execute("SELECT 1 FROM agent_threads WHERE id='ag_del_guard'").fetchone() is None


def test_scraper_distinguishes_busy_lease_from_cooldown(api):
    pid = api.post("/api/v1/profiles", json={"name": "Scraper-Pool-1"}).raise_for_status().json()["data"]["id"]
    with db.session() as conn:
        conn.execute("INSERT OR REPLACE INTO profile_modules(profile_id, module) VALUES (?, 'scraper')", (pid,))
    job = scraper_jobs.create_job({
        "name": "busy-check",
        "template_key": "kol_contact",
        "target_urls": ["https://example.com/1"],
        "profile_ids": [pid],
    })
    scraper_jobs._window_cooldown_until.pop(pid, None)
    with memory_governor.WindowLease(pid, "other_task"):
        res = scraper_jobs.execute_scraper_job(job["id"])
    assert res["status"] == "paused_cooldown"
    assert res["pause_kind"] == "busy"
    assert "占用" in res["cooldown_reason"]


def test_team_sync_cross_os_scoped_approval_and_on_before_launch(api, tmp_path: Path, monkeypatch):
    shared = tmp_path / "sync_shared"
    shared.mkdir()
    other_os = "windows" if team_sync.host_platform.family != "windows" else "macos"
    api.put(
        "/api/v1/sync/config",
        json={
            "enabled": True,
            "provider": "local",
            "local_dir": str(shared),
            "passphrase": "StrongPassword!123",
            "member_name": "Alice",
            "warn_cross_os": True,
            "auto_lock_pull": True,
        },
    ).raise_for_status()

    p1 = api.post("/api/v1/profiles", json={"name": "Cross-1", "remark": "v1"}).raise_for_status().json()["data"]["id"]
    p2 = api.post("/api/v1/profiles", json={"name": "Cross-2"}).raise_for_status().json()["data"]["id"]
    with monkeypatch.context() as mp:
        mp.setattr(team_sync.host_platform, "family", other_os)
        team_sync.push_profile(p1)
        team_sync.push_profile(p2)
        with db.session() as conn:
            p1_rev1_hash = conn.execute("SELECT synced_hash FROM profile_sync_state WHERE profile_id=?", (p1,)).fetchone()["synced_hash"]
            p1_rev1_ts = conn.execute("SELECT updated_at FROM profiles WHERE id=?", (p1,)).fetchone()["updated_at"]
        api.patch(f"/api/v1/profiles/{p1}", json={"remark": "v2"}).raise_for_status()
        team_sync.push_profile(p1, force=True)

    # Remove p2 locally so sync_all tries to pull it; rewind p1 local state to clean rev 1 so on_before_launch pulls rev 2.
    with db.session() as conn:
        conn.execute("DELETE FROM profiles WHERE id=?", (p2,))
        conn.execute("DELETE FROM profile_sync_state WHERE profile_id=?", (p2,))
        conn.execute("UPDATE profiles SET remark='v1', updated_at=? WHERE id=?", (p1_rev1_ts, p1))
        conn.execute("UPDATE profile_sync_state SET remote_rev=1, synced_hash=? WHERE profile_id=?", (p1_rev1_hash, p1))

    # on_before_launch must block cross-OS when warn_cross_os is enabled.
    with pytest.raises(team_sync.TeamSyncError) as exc_info:
        team_sync.on_before_launch(p1)
    assert exc_info.value.code == "CROSS_OS_MISMATCH"

    # sync_all reports p1 and p2 pending; approving wrong rev or only p2 leaves others protected.
    res1 = api.post("/api/v1/sync/now", json={}).raise_for_status().json()["data"]
    pending_map = {x["profile_id"]: x["remote_rev"] for x in res1["cross_os_pending"]}
    assert set(pending_map) == {p1, p2}
    rev2 = pending_map[p2]

    res_wrong = api.post(
        "/api/v1/sync/now",
        json={"approved_cross_os": [{"profile_id": p2, "remote_rev": rev2 + 99}]},
    ).raise_for_status().json()["data"]
    assert res_wrong["pulled"] == 0
    assert set(x["profile_id"] for x in res_wrong["cross_os_pending"]) == {p1, p2}

    res_ok = api.post(
        "/api/v1/sync/now",
        json={"approved_cross_os": [{"profile_id": p2, "remote_rev": rev2}]},
    ).raise_for_status().json()["data"]
    assert res_ok["pulled"] == 1
    assert [x["profile_id"] for x in res_ok["cross_os_pending"]] == [p1]
    assert json.loads(json.dumps(res_ok))["pulled"] == 1


def test_ms15_backup_legacy_pointer_streams_without_read_bytes(data_dir: Path, monkeypatch):
    from moltskin.services.core import config

    db.init_db()
    with db.session() as conn:
        conn.execute("INSERT INTO groups(id, name, created_at, updated_at) VALUES ('g_b', 'B', ?, ?)", (db.now(), db.now()))

    # Remove any prior pre-migrate backups created by init_db so a fresh rotated + legacy pointer is written.
    for old in data_dir.glob(f"{config.DB_PATH.name}.pre-migrate.*"):
        old.unlink()

    real_read_bytes = Path.read_bytes

    def guarded_read_bytes(self: Path) -> bytes:
        if ".pre-migrate." in self.name:
            raise AssertionError(f"backup loaded whole file into memory: {self}")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)
    bak = db._backup_db_before_migration(required=True)
    assert bak is not None and bak.is_file()
    legacy = config.DB_PATH.with_name(config.DB_PATH.name + ".pre-migrate.bak")
    assert legacy.is_file()
    assert db._file_sha256(bak) == db._file_sha256(legacy)
    assert db.check_db_integrity(legacy, quick=True, allow_empty=False)[0] is True


def test_ms08_tick_once_dispatches_before_unreachable_probes_and_backs_off(api, monkeypatch):
    from moltskin.services.core import cdp, social_ops

    db.set_setting("memory_governor_enabled", True)
    db.set_setting("idle_hibernate_minutes", 1)
    old_iso = "2020-01-01T00:00:00Z"
    pids = []
    for i in range(6):
        pid = api.post("/api/v1/profiles", json={"name": f"Dead-{i}"}).raise_for_status().json()["data"]["id"]
        pids.append(pid)
        with db.session() as conn:
            conn.execute(
                "INSERT INTO sessions(id, profile_id, pid, state, started_at) VALUES (?, ?, ?, 'running', ?)",
                (f"sess_d_{i}", pid, 99000 + i, old_iso),
            )
            conn.execute("UPDATE profiles SET status='running', last_session_id=? WHERE id=?", (f"sess_d_{i}", pid))

    probe_calls: list[str] = []
    probe_lock = threading.Lock()
    dispatch_at: list[float] = []
    t0 = time.monotonic()

    def slow_fail(profile_dir: Path, timeout: float = 0.35):
        with probe_lock:
            probe_calls.append(profile_dir.name)
        time.sleep(min(timeout, 0.2))
        raise cdp.CDPError("CDP_UNAVAILABLE", "missing port", 409)

    monkeypatch.setattr(memory_governor, "_frontmost_os_pid", lambda: None)
    monkeypatch.setattr(memory_governor.cdp, "list_pages", slow_fail)
    monkeypatch.setattr(social_ops, "tick_due_timeslice_tasks", lambda: (dispatch_at.append(time.monotonic() - t0) or 1))
    monkeypatch.setattr(memory_governor, "hibernate_profile", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unreachable window must not hibernate")))
    try:
        res = memory_governor.tick_once()
        assert res["timeslice_dispatched"] == 1
        assert res["idle_hibernated"] == []
        assert dispatch_at and dispatch_at[0] < 0.25
        first_count = len(probe_calls)
        assert first_count == 6

        # Unreachable windows enter backoff so an immediate second patrol does not re-probe them.
        assert memory_governor.protection_reason({"id": pids[0], "pinned_resident": 0}) == "调试通道未就绪"
        memory_governor.patrol_once()
        assert len(probe_calls) == first_count
    finally:
        for pid in pids:
            memory_governor.touch_activity(pid)


def test_ms10_stop_dead_window_fast_fails_cdp_and_keeps_snapshot_pending(api, monkeypatch):
    from moltskin.services.core import chromium, launcher

    prof = api.post("/api/v1/profiles", json={"name": "DeadClose"}).raise_for_status().json()["data"]
    pid = prof["id"]
    sid = "sess_dead_close"
    with db.session() as conn:
        conn.execute(
            "INSERT INTO sessions(id, profile_id, pid, state, started_at) VALUES (?, ?, 88776, 'running', ?)",
            (sid, pid, db.now()),
        )
        conn.execute("INSERT INTO session_runtime(session_id, owner_pid, snapshot_pending) VALUES (?, 1, 0)", (sid,))
        conn.execute("UPDATE profiles SET status='running', last_session_id=? WHERE id=?", (sid, pid))

    alive = {"flag": True}
    stopped_pids: list[int] = []
    pending_at_stop: list[int] = []
    close_calls: list[Path] = []
    real_close = launcher.cdp.close_browser

    def spy_close(profile_dir, *a, **kw):
        close_calls.append(Path(profile_dir))
        return real_close(profile_dir, *a, **kw)

    def fake_send_stop(proc_pid: int, _engine: str) -> None:
        stopped_pids.append(proc_pid)
        with db.session() as conn:
            row = conn.execute("SELECT snapshot_pending FROM session_runtime WHERE session_id=?", (sid,)).fetchone()
            pending_at_stop.append(int(row[0]) if row is not None else -1)
        alive["flag"] = False

    monkeypatch.setattr(launcher, "_session_alive", lambda _s: alive["flag"])
    monkeypatch.setattr(chromium, "owns_lock", lambda _d, _p: True)
    monkeypatch.setattr(launcher.cdp, "close_browser", spy_close)
    monkeypatch.setattr(launcher.host_platform, "send_stop", fake_send_stop)

    t0 = time.monotonic()
    res = launcher.stop(sid, retry_snapshot=True)
    elapsed = time.monotonic() - t0
    assert res["state"] == "stopped"
    assert stopped_pids == [88776]
    assert close_calls == []
    assert elapsed < 1.5
    assert pending_at_stop == [1]


def test_ms16_routers_do_not_import_main_and_no_duplicate_pydantic_models():
    import ast
    from collections import defaultdict
    from moltskin.services.core import schemas
    from moltskin.services.routers import system_settings

    root = Path(__file__).resolve().parents[1] / "moltskin" / "services"
    bad_imports: list[str] = []
    for path in sorted((root / "routers").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("core"):
                if any(alias.name == "main" for alias in node.names):
                    bad_imports.append(f"{path.name}:{node.lineno}")
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("core.main"):
                bad_imports.append(f"{path.name}:{node.lineno}")
            elif isinstance(node, ast.Import):
                if any(alias.name.endswith("core.main") for alias in node.names):
                    bad_imports.append(f"{path.name}:{node.lineno}")
    assert bad_imports == []

    models: dict[str, list[str]] = defaultdict(list)
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and any("BaseModel" in ast.unparse(b) for b in node.bases):
                models[node.name].append(f"{path.relative_to(root)}:{node.lineno}")
    dupes = {k: v for k, v in models.items() if len(v) > 1}
    assert dupes == {}
    assert system_settings.PROFILE_FORMAT_VERSION == schemas.PROFILE_FORMAT_VERSION == main.PROFILE_FORMAT_VERSION
    assert main.app.openapi()["paths"]

