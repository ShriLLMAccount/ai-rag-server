"""After a restore nothing continues by itself, and what was approved before is asked for again.

Tests whose name begins with ``test_defect_`` fail on 0.1.0rc6.
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path
from typing import Any

import pytest

from airag.agent.service import AgentError
from airag.core.context import build_context
from airag.db import dumps, new_id, now
from airag.ops.backup import create_backup, restore_backup
from fixtures.agent_harness import FIX, PLAN, TEST_COMMAND, Harness, until

RUN = {"run_tests": True, "command": TEST_COMMAND}


class Crash(BaseException):
    pass


@pytest.fixture
async def h(settings):
    h = Harness(build_context(settings))
    h.agent.engine._loop_ref = asyncio.get_running_loop()
    yield h
    h.ctx.db.close()


async def moved(h: Harness, tmp_path: Path, *replies: Any, seconds: float = 0.4) -> Harness:
    """Back up, restore elsewhere, start there with everything that runs in the background, and wait a moment."""
    archive = create_backup(h.ctx.settings, tmp_path / f"{new_id()}.tar.gz")
    target = tmp_path / new_id("host_")
    restore_backup(archive, target)
    s = dataclasses.replace(h.ctx.settings, data_dir=target)
    s.ensure_dirs()
    new = Harness(build_context(s))
    new.model(*replies)
    await new.ctx.startup()
    await asyncio.sleep(seconds)
    return new


async def patched(h: Harness) -> dict[str, Any]:
    h.model(PLAN, FIX)
    return await h.go(await h.settle(h.create(h.project())))


async def test_defect_a_command_that_was_approved_before_the_backup_is_asked_for_again(h: Harness, tmp_path: Path) -> None:
    run = await patched(h)
    run = h.decide(run, **RUN)  # approved, and the backup is made before it starts
    assert run["state"] == "TESTING" and not h.runner.ran
    new = await moved(h, tmp_path)
    try:
        run = new.agent.get(new.user, run["id"])
        assert new.runner.ran == [], "a command ran by itself after a restore"
        assert run["state"] == "PAUSED" and "restored from a backup" in run["reason"]
        new.agent.resume(new.user, run["id"])
        await until(lambda: new.agent.row(new.user, run["id"])["state"] == "AWAITING_EXECUTION_APPROVAL")
        assert new.runner.ran == []
        new.decide(new.agent.get(new.user, run["id"]))
        await until(lambda: new.agent.row(new.user, run["id"])["state"] == "AWAITING_FINAL_APPROVAL")
        assert new.runner.ran == [TEST_COMMAND] and new.agent.get(new.user, run["id"])["result"]["verified"]
    finally:
        await new.ctx.shutdown()


async def test_defect_a_decision_that_was_being_carried_out_starts_no_command(h: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = await patched(h)

    def crash(*a: Any) -> None:
        raise Crash

    monkeypatch.setattr(h.agent, "_after_patch", crash)
    with pytest.raises(Crash):
        h.decide(run, **RUN)
    new = await moved(h, tmp_path)
    try:
        assert new.runner.ran == []
        run = new.agent.get(new.user, run["id"])
        assert run["state"] == "PAUSED"
        new.agent.resume(new.user, run["id"])
        await until(lambda: new.agent.row(new.user, run["id"])["state"] == "AWAITING_EXECUTION_APPROVAL")
        assert new.runner.ran == []
    finally:
        await new.ctx.shutdown()


async def test_a_command_that_was_running_is_asked_for_again(h: Harness, tmp_path: Path) -> None:
    run = await patched(h)
    h.runner.gate = asyncio.Event()
    h.decide(run, **RUN)
    drive = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.runner.ran)
    new = await moved(h, tmp_path)
    try:
        assert new.runner.ran == [] and new.agent.get(new.user, run["id"])["state"] == "PAUSED"
        new.agent.resume(new.user, run["id"])
        await until(lambda: new.agent.row(new.user, run["id"])["state"] == "AWAITING_EXECUTION_APPROVAL")
    finally:
        await new.ctx.shutdown()
        h.runner.gate.set()
        await drive


async def test_defect_a_run_that_was_about_to_ask_a_model_waits(h: Harness, tmp_path: Path) -> None:
    h.model(PLAN)
    run = h.create(h.project())
    assert run["state"] == "CREATED"
    new = await moved(h, tmp_path, PLAN)
    try:
        assert new.agent.get(new.user, run["id"])["state"] == "PAUSED" and new.ctx.providers.get("coder").requests == []
        new.agent.resume(new.user, run["id"])
        await until(lambda: new.agent.row(new.user, run["id"])["state"] == "AWAITING_PLAN_APPROVAL")
        # Held once, not at every start.
        await new.ctx.shutdown()
        again = Harness(build_context(new.ctx.settings))
        await again.ctx.startup()
        assert again.agent.get(again.user, run["id"])["state"] == "AWAITING_PLAN_APPROVAL"
        await again.ctx.shutdown()
    finally:
        await new.ctx.shutdown()


@pytest.mark.parametrize("what", ["patch", "execution", "final"])
async def test_a_pending_approval_moves_along_and_a_stale_one_authorizes_nothing(h: Harness, tmp_path: Path, what: str) -> None:
    run = await patched(h)
    if what == "execution":
        run = await h.go(run)
    elif what == "final":
        run = await h.go(run, **RUN)
    old = run["approval"]
    new = await moved(h, tmp_path)
    try:
        got = new.agent.get(new.user, run["id"])
        assert (got["state"], got["approval"]["id"], got["approval"]["digest"]) == (run["state"], old["id"], old["digest"])
        with pytest.raises(AgentError):
            new.agent.decide(new.user, run["id"], old["id"], decision="approve", digest="0" * 64)
        copy = new.agent.row(new.user, run["id"])["copy_id"]
        project = new.agent.row(new.user, run["id"])["project_id"]
        before = new.ctx.workspace.read(project, "calc/prices.py")["content"]
        new.ctx.workspace.write(copy, "calc/prices.py", "def discounted(price, percent):\n    return 'changed after the approval was shown'\n")
        try:
            new.decide(got, **(RUN if what == "patch" else {}))
        except AgentError as exc:
            assert exc.status == 409, exc.message
        await asyncio.sleep(0.2)
        assert new.runner.ran == [] and new.ctx.workspace.read(project, "calc/prices.py")["content"] == before
        assert new.agent.get(new.user, run["id"])["state"] != "COMPLETED"
    finally:
        await new.ctx.shutdown()


async def test_defect_workflow_runs_wait_and_can_be_continued(h: Harness, tmp_path: Path) -> None:
    db, t = h.ctx.db, now()
    db.execute("INSERT INTO workflows(id, name, definition_json, created_at, updated_at) VALUES ('w1','x',?,?,?)", (dumps({"stages": []}), t, t))
    for rid, status in (("r1", "pending"), ("r2", "running"), ("r3", "completed")):
        db.execute("INSERT INTO workflow_runs(id, workflow_id, owner_id, status, input_json, budget_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                   (rid, "w1", h.user, status, "{}", "{}", t, t))
    new = await moved(h, tmp_path)
    try:
        rows = {r["id"]: r["status"] for r in new.ctx.db.query("SELECT id, status FROM workflow_runs")}
        assert rows == {"r1": "paused", "r2": "paused", "r3": "completed"}
        assert "restored" in new.ctx.db.scalar("SELECT error FROM workflow_runs WHERE id='r1'")
        assert new.ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='restore.first_start'") == 1
    finally:
        await new.ctx.shutdown()


async def test_a_command_of_a_user_is_interrupted_or_still_waits(h: Harness, tmp_path: Path) -> None:
    p = h.project()
    waiting = h.ctx.executions.request(p["id"], command="python --version", origin="model", user_id=h.user)
    queued = h.ctx.executions.request(p["id"], command="python -c pass", origin="user", user_id=h.user)
    h.ctx.db.execute("UPDATE executions SET status='queued', approved_by=? WHERE id=?", (h.user, queued["id"]))
    new = await moved(h, tmp_path)
    try:
        assert new.runner.ran == []
        assert new.ctx.executions.get(p["id"], waiting["id"])["status"] == "pending_approval"
        assert new.ctx.executions.get(p["id"], queued["id"])["status"] == "interrupted"
    finally:
        await new.ctx.shutdown()
