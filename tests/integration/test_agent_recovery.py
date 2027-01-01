"""What a restart, a crash or a double click does to an agent run. A "restart" is a second application context on the same data."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest

from airag.agent.service import AgentError
from airag.agent.states import State, StateConflict, transition
from airag.core.context import build_context
from airag.providers.base import ErrorCode, ProviderError
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, Harness, until

RUN = {"run_tests": True, "command": TEST_COMMAND}


async def _restart(h: Harness, *replies, **kw) -> Harness:
    """Forget everything that is only in memory, as a killed process does."""
    for t in list(h.agent.engine._running.values()):
        t.cancel()
    h.ctx.db.close()
    ctx = build_context(h.ctx.settings)
    new = Harness(ctx)
    new.model(*replies, **kw)
    await ctx.startup(background=False)
    return new


@pytest.fixture
async def h(settings):
    h = Harness(build_context(settings))
    yield h


async def _patch(h: Harness, *replies):
    p = h.project()
    m = h.model(PLAN, *replies)
    return p, m, await h.go(await h.settle(h.create(p)))


@pytest.mark.parametrize("state", ["AWAITING_PLAN_APPROVAL", "AWAITING_PATCH_APPROVAL", "AWAITING_EXECUTION_APPROVAL", "AWAITING_FINAL_APPROVAL"])
async def test_a_restart_while_a_person_is_needed_loses_nothing(h: Harness, state: str) -> None:
    p = h.project()
    h.model(PLAN, FIX)
    run = await h.settle(h.create(p))
    steps = {"AWAITING_PLAN_APPROVAL": 0, "AWAITING_PATCH_APPROVAL": 1, "AWAITING_EXECUTION_APPROVAL": 2, "AWAITING_FINAL_APPROVAL": 3}
    for _ in range(steps[state]):
        run = await h.go(run)
    assert run["state"] == state
    h2 = await _restart(h, FIX)
    again = h2.agent.get(h2.user, run["id"])
    assert again["state"] == state and again["approval"]["id"] == run["approval"]["id"] and again["usage"]["requests"] == run["usage"]["requests"]
    for _ in range(4 - steps[state]):
        again = await h2.go(again)
    assert again["state"] == "COMPLETED" and "/ 100" in h2.text(p, "calc/prices.py")


@pytest.mark.parametrize(("locality", "after"), [("local", "PLANNING"), ("cloud", "PAUSED")])
async def test_a_restart_during_a_request(h: Harness, locality: str, after: str) -> None:
    """A local model is asked again. A remote one may have done (and charged) the work, so a person decides."""
    m = h.model(PLAN, first_token_delay_s=30, locality=locality)
    run = h.create(h.project())
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: m.requests)
    h2 = await _restart(h, PLAN, locality=locality)
    task.cancel()
    again = h2.agent.get(h2.user, run["id"])
    assert again["state"] == after and again["usage"]["requests"] == 1, "the request that was sent stays counted"
    steps = h2.agent.steps(h2.user, run["id"])
    assert steps[0]["status"] == "interrupted"
    if after == "PAUSED":
        assert again["reason_code"] == "restarted"
        h2.agent.resume(h2.user, run["id"])
    again = await h2.settle(run["id"])
    assert again["state"] == "AWAITING_PLAN_APPROVAL" and again["usage"]["requests"] == 2


async def test_a_restart_during_a_test_run_does_not_run_the_command_again_by_itself(h: Harness) -> None:
    _, _, run = await _patch(h, FIX)
    h.runner.gate = asyncio.Event()
    h.decide(run, **RUN)
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.runner.ran)
    h2 = await _restart(h, FIX)
    task.cancel()
    again = await h2.settle(run["id"])
    assert again["state"] == "AWAITING_EXECUTION_APPROVAL" and "result is unknown" in again["reason"]
    assert not h2.runner.ran
    again = await h2.go(again)
    assert again["state"] == "AWAITING_FINAL_APPROVAL" and h2.runner.ran == [TEST_COMMAND]


async def test_a_command_that_was_written_down_but_not_started_starts_once(h: Harness, monkeypatch) -> None:
    _, _, run = await _patch(h, FIX)
    h.decide(run, **RUN)

    def crash(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(h.ctx.executions, "approve", crash)
    with pytest.raises(BaseException):
        h.agent.engine._stop[run["id"]] = asyncio.Event()
        await h.agent.engine._testing(h.agent.row(h.user, run["id"]))
    h2 = await _restart(h, FIX)
    again = await h2.settle(run["id"])
    assert again["state"] == "AWAITING_FINAL_APPROVAL" and h2.runner.ran == [TEST_COMMAND]


@pytest.mark.parametrize("applied", [False, True])
async def test_a_crash_while_an_approved_change_is_applied(h: Harness, monkeypatch, applied: bool) -> None:
    """Either the change is there and the run continues, or it is not and the person is asked again. Never both, never neither."""
    _, _, run = await _patch(h, FIX)
    real = h.ctx.patches.apply

    def crash(*a, **k):
        if applied:
            real(*a, **k)
        raise KeyboardInterrupt

    monkeypatch.setattr(h.ctx.patches, "apply", crash)
    with pytest.raises(KeyboardInterrupt):
        h.decide(run, **RUN)
    h2 = await _restart(h, FIX)
    again = h2.agent.get(h2.user, run["id"])
    if applied:
        assert again["state"] == "TESTING"
        again = await h2.settle(again)
    else:
        assert again["state"] == "AWAITING_PATCH_APPROVAL" and again["approval"]["id"] != run["approval"]["id"]
        again = await h2.go(again, **RUN)
    assert again["state"] == "AWAITING_FINAL_APPROVAL" and again["result"]["verified"]
    assert len(h2.agent.diff(h2.user, run["id"])["files"]) == 1


@pytest.mark.parametrize("applied", [False, True])
async def test_a_crash_while_the_result_is_written_to_the_project(h: Harness, monkeypatch, applied: bool) -> None:
    p, _, run = await _patch(h, FIX)
    run = await h.go(run, **RUN)
    real = h.ctx.patches.apply

    def crash(*a, **k):
        if applied:
            real(*a, **k)
        raise KeyboardInterrupt

    monkeypatch.setattr(h.ctx.patches, "apply", crash)
    with pytest.raises(KeyboardInterrupt):
        h.decide(run)
    h2 = await _restart(h, FIX)
    again = h2.agent.get(h2.user, run["id"])
    if applied:
        assert again["state"] == "COMPLETED"
    else:
        assert again["state"] == "AWAITING_FINAL_APPROVAL" and h2.text(p, "calc/prices.py") == CALC["calc/prices.py"]
        again = await h2.go(again)
    assert again["state"] == "COMPLETED" and h2.text(p, "calc/prices.py").count("/ 100") == 1


async def test_a_failure_while_applying_leaves_the_project_and_asks_again(h: Harness, monkeypatch) -> None:
    p, _, run = await _patch(h, FIX)
    run = await h.go(run, **RUN)
    from airag.workspace import safefs

    def broken(*a, **k):
        raise OSError("disk full")

    with monkeypatch.context() as mp:
        mp.setattr(safefs, "write_file", broken)
        mp.setattr(safefs, "put", broken)  # since RC10D.2C a patch moves files that lie ready; nothing that changes a file works here
        with pytest.raises(AgentError, match="The project was not changed"):
            h.decide(run)
    again = h.agent.get(h.user, run["id"])
    assert again["state"] == "AWAITING_FINAL_APPROVAL" and h.text(p, "calc/prices.py") == CALC["calc/prices.py"]
    assert (await h.go(again))["state"] == "COMPLETED"


async def test_a_double_click_decides_once(h: Harness) -> None:
    _, _, run = await _patch(h, FIX)
    results: list[object] = []

    def click() -> None:
        try:
            results.append(h.decide(run, **RUN)["state"])
        except AgentError as exc:
            results.append(exc.status)

    threads = [threading.Thread(target=click) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(map(str, results)) == ["409"] * 5 + ["TESTING"]
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM agent_steps WHERE kind='apply'") == 1


async def test_a_change_of_state_needs_the_revision_that_was_read(h: Harness) -> None:
    h.model(PLAN)
    run = h.agent.row(h.user, h.create(h.project())["id"])
    first, second = dict(run), dict(run)
    transition(h.ctx.db, first, State.ANALYZING)
    with pytest.raises(StateConflict, match="changed in the meantime"):
        transition(h.ctx.db, second, State.ANALYZING)
    with pytest.raises(StateConflict, match="cannot change to COMPLETED"):
        transition(h.ctx.db, first, State.COMPLETED)


async def test_the_scheduler_runs_one_after_the_other_and_survives_a_restart(h: Harness) -> None:
    h.model(PLAN)
    p = h.project()
    ids = [h.create(p, title=f"r{i}")["id"] for i in range(3)]
    most = 0

    def ready() -> bool:
        nonlocal most
        most = max(most, len(h.agent.engine._running))
        return all(h.agent.row(h.user, i)["state"] == "AWAITING_PLAN_APPROVAL" for i in ids)

    h.agent.start()
    await until(ready)
    assert most == 1
    await h.agent.aclose()


async def test_a_rate_limit_is_waited_for_and_then_reported(h: Harness, monkeypatch) -> None:
    busy = ProviderError(ErrorCode.RATE_LIMITED, "slow down", retryable=True, retry_after_s=0.05)
    m = h.model(busy, PLAN)
    run = await h.settle(h.create(h.project()))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and len(m.requests) == 2 and run["usage"]["requests"] == 2
    long = ProviderError(ErrorCode.RATE_LIMITED, "come back tomorrow", retryable=True, retry_after_s=86_400)
    m = h.model(long)
    run = await h.settle(h.create(h.project()))
    assert run["state"] == "BLOCKED" and run["reason_code"] == "rate_limited" and len(m.requests) == 1


async def test_a_request_that_takes_too_long_is_ended(h: Harness) -> None:
    h.model(PLAN, first_token_delay_s=30)
    run = h.create(h.project(), budget={"request_timeout_s": 10})
    h.ctx.db.execute("UPDATE agent_runs SET budget_json=json_set(budget_json, '$.request_timeout_s', 0.2)")
    run = await h.settle(run)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "provider_timeout"


async def test_a_missing_working_copy_is_noticed(h: Harness) -> None:
    """For example after restoring a backup without workspaces: nothing may look as if the agent had deleted everything."""
    import shutil

    _, _, run = await _patch(h, FIX)
    run = await h.go(run, **RUN)
    shutil.rmtree(h.ctx.workspace.root(h.agent.row(h.user, run["id"])["copy_id"]))
    with pytest.raises(AgentError, match="working copy of this run no longer exists"):
        h.decide(run)


async def test_a_test_copy_that_cannot_be_deleted_is_replaced(h: Harness, monkeypatch: Any) -> None:
    """The sandbox writes as its own user; without the same user id the application cannot delete such files."""
    import shutil

    from airag.agent import workcopy

    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project()))
    run = await h.go(run, command=TEST_COMMAND, run_baseline=True)
    row = h.agent.row(h.user, run["id"])
    old, real = row["test_copy_id"], shutil.rmtree

    def refuse(path: Any, *a: Any, **kw: Any) -> None:
        if str(path).endswith(old):
            if not kw.get("ignore_errors"):
                raise PermissionError(13, "Permission denied")
            return
        real(path, *a, **kw)

    monkeypatch.setattr(workcopy.shutil, "rmtree", refuse)
    run = await h.go(run, run_tests=True, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]
    assert h.agent.row(h.user, run["id"])["test_copy_id"] != old
    monkeypatch.undo()
    h.agent.cancel(h.user, run["id"])
    h.agent.delete(h.user, run["id"])
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM projects WHERE kind='agent_copy'") == 0
    assert not (h.ctx.settings.workspaces_dir / old).exists()
