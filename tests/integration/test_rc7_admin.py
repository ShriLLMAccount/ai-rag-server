"""The administration page's data, and backups that are started there."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import pytest

from airag.core import resources
from airag.ops import backup, overview
from conftest import TEST_PASSWORD, login


def wait(c: Any, seconds: float = 20) -> dict[str, Any]:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        b = c.get("/api/admin/operations").json()["backups"]
        if b["running"] is None:
            return dict(b)
        time.sleep(0.05)
    raise AssertionError("still running")


def test_only_administrators(app_ctx: Any) -> None:
    c, ctx = app_ctx
    ctx.auth.create_user("bob", TEST_PASSWORD)
    c.post("/api/auth/logout")
    asked = (("GET", "/api/admin/operations"), ("POST", "/api/admin/backups"), ("POST", "/api/admin/backups/x/verify"))
    assert [c.request(m, u).status_code for m, u in asked] == [401, 401, 401]
    login(c, "bob")
    assert [c.request(m, u).status_code for m, u in asked] == [403, 403, 403]
    c.post("/api/auth/logout")
    login(c)
    token = c.headers.pop("X-CSRF-Token")
    assert c.post("/api/admin/backups").status_code == 403, "a foreign page cannot start one"
    c.headers["X-CSRF-Token"] = token
    assert not list(ctx.settings.backups_dir.glob("*.gz"))


def test_a_backup_from_the_page_is_made_checked_and_shown(app_ctx: Any) -> None:
    c, ctx = app_ctx
    first = c.get("/api/admin/operations").json()
    assert first["backups"]["files"] == [] and first["backups"]["last"] is None and first["database_ok"]
    assert any(x["name"] == "backup" and x["status"] == "warn" for x in first["checks"])
    assert c.post("/api/admin/backups").status_code == 202
    b = wait(c)
    assert b["last_result"]["ok"] and b["last"]["verified"] and len(b["files"]) == 1 and b["files"][0]["check"]["ok"]
    name = b["files"][0]["name"]
    assert backup.verify_backup(ctx.settings.backups_dir / name)["ok"]
    assert c.get("/api/admin/operations").json()["storage"]["backups_bytes"] >= b["files"][0]["bytes"], "measured again"
    assert c.post(f"/api/admin/backups/{name}/verify").status_code == 202
    assert wait(c)["last_result"] | {"since": 0, "until": 0} == {"what": "check", "since": 0, "until": 0, "ok": True, "name": name, "restorable_here": True, "problems": 0,
                                                                        "state": "healthy", "missing": 0, "damaged": 0}
    archive = ctx.settings.backups_dir / name
    archive.write_bytes(archive.read_bytes()[:-200])
    c.post(f"/api/admin/backups/{name}/verify")
    r = wait(c)["last_result"]
    assert r["ok"] is False and "damaged" in r["error"]
    assert [x["action"] for x in c.get("/api/admin/audit").json()].count("backup_started") == 1


@pytest.mark.parametrize("name", ["..%2F..%2Fairag.db", "airag.db", "airag-backup-20200101T000000Z.tar.gz", "%2Fetc%2Fpasswd"])
def test_only_known_backups_can_be_checked(app_ctx: Any, name: str) -> None:
    c, _ = app_ctx
    assert c.post(f"/api/admin/backups/{name}/verify").status_code in (404, 405)


def test_one_at_a_time_and_failures_are_told(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = app_ctx
    go = []

    def slow(settings: Any) -> dict[str, Any]:
        while not go:
            time.sleep(0.01)
        raise backup.BackupError("not enough free space: synthetic")

    monkeypatch.setattr(overview.backup, "run_backup", slow)
    assert c.post("/api/admin/backups").status_code == 202
    second = c.post("/api/admin/backups")
    assert second.status_code == 409 and "still running" in second.json()["detail"]
    assert c.get("/api/admin/operations").json()["backups"]["running"]["what"] == "backup"
    go.append(1)
    r = wait(c)["last_result"]
    assert r["ok"] is False and "free space" in r["error"]


def test_a_backup_on_the_command_line_and_one_on_the_page_exclude_each_other(app_ctx: Any) -> None:
    from airag.ops import datadir

    c, ctx = app_ctx
    with datadir.operation(ctx.settings.data_dir, "backup"):
        c.post("/api/admin/backups")
        r = wait(c)["last_result"]
    assert r["ok"] is False and "backup" in r["error"]


def test_it_is_honest_about_what_it_cannot_measure(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = app_ctx
    monkeypatch.setattr(resources, "limits", lambda: {"container": False, "memory_limit_bytes": None, "cpu_limit": None, "machine_memory_bytes": None, "machine_cpus": 2})
    monkeypatch.setattr(resources, "system_memory", dict)
    monkeypatch.setattr(resources, "process_memory", dict)
    monkeypatch.setattr(resources, "load_average", list)
    o = c.get("/api/admin/operations").json()
    assert o["application"]["memory_bytes"] is None and o["application"]["container_memory_bytes"] is None
    assert o["machine"] == {"memory_bytes": None, "available_bytes": None, "cpus": 2, "load": []}


def test_what_waits_for_a_person_is_counted_and_no_credential_is_shown(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, ctx = app_ctx
    monkeypatch.setenv("AIRAG_KEY_SYNTHETIC", "synthetic-key-value-0123456789")
    c.put("/api/providers/p1", json={"id": "p1", "kind": "openai_compatible", "display_name": "x", "locality": "cloud", "base_url": "https://api.example.invalid/v1",
                                     "approved_classifications": ["public"], "config": {"api_key_ref": "env:AIRAG_KEY_SYNTHETIC"}}).raise_for_status()
    pid = c.post("/api/projects", json={"name": "demo"}).json()["id"]
    ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, limits_json, created_at) VALUES ('x_1', ?, '{}', 'pending_approval', 'model', '{}', 1)", (pid,))
    r = c.get("/api/admin/operations")
    assert r.json()["waiting"]["commands"] == 1
    everything = r.text + c.get("/api/admin/status").text
    assert "synthetic-key-value" not in everything and "scrypt" not in everything and not re.search(r"\"password", everything)
    assert json.loads(r.text)["upgrade"]["ready"] in (True, False)


def test_reasons_against_an_upgrade(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = app_ctx
    real = overview.checks.preflight
    monkeypatch.setattr(overview.checks, "preflight", lambda s, **k: [*(x for x in real(s, **k) if x["name"] != "free space"), {"name": "free space", "status": "warn", "message": "700 MB free"}])
    up = c.get("/api/admin/operations").json()["upgrade"]
    assert up == {"ready": False, "reasons": ["700 MB free"]}


def test_a_check_that_ends_while_the_overview_is_made_is_not_shown_with_its_old_result(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """As soon as nothing is running the page asks only every 15 seconds, so "nothing is running" has to come with the newest result."""
    c, ctx = app_ctx
    c.post("/api/admin/backups")
    name = wait(c)["files"][0]["name"]
    backup.note_check(ctx.settings, name, False)
    ctx.operations.running = {"what": "check", "name": name}
    read = overview.datadir.read_state

    def the_check_ends_after_this(data_dir: Any) -> Any:
        state = read(data_dir)
        monkeypatch.setattr(overview.datadir, "read_state", read)
        backup.note_check(ctx.settings, name, True)
        ctx.operations.running = None
        return state

    monkeypatch.setattr(overview.datadir, "read_state", the_check_ends_after_this)
    first = overview._backups(ctx)
    assert first["running"] is not None or first["files"][0]["check"]["ok"] is True
    assert overview._backups(ctx)["running"] is None and wait(c)["files"][0]["check"]["ok"] is True
