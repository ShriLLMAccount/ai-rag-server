"""Findings of the engineering review of RC5 about evidence, interrupted decisions and recovery (docs/rc5/ENGINEERING_REVIEW.md).

Most of them began as an experiment of a reviewer who tried to break the state machine; the numbers in the names are theirs.
"""

# ruff: noqa: ASYNC240 - small files of the test itself
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from airag.agent import engine as engine_module
from airag.agent.service import AgentError
from airag.agent.states import State
from airag.core.context import build_context
from airag.ops.backup import create_backup, restore_backup
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, WRONG, Harness, until
from integration.test_agent_recovery import _restart

NAMED = "python -m pytest -v"
RUN = {"run_tests": True, "command": NAMED}
DONE = '<<<CALL report_done {"summary": "It already works."}>>>'
ASK = '<<<CALL report_blocker {"problem": "x", "question": "y?"}>>>'
MINE = CALC["calc/prices.py"].replace('"""Prices with discount."""', '"""My own words."""')


@pytest.fixture
async def h(settings):
    h = Harness(build_context(settings))
    h.agent.engine._loop_ref = asyncio.get_running_loop()  # set by start() in the application
    yield h


def two_steps() -> str:
    plan = json.loads(PLAN)
    plan["steps"].append({"title": "second", "description": "d", "kind": "code", "files": ["calc/prices.py"], "depends_on": []})
    return json.dumps(plan)


async def patched(h: Harness, *replies: Any, project: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    """A run that waits for a decision about its first change."""
    h.model(PLAN, *replies)
    return await h.go(await h.settle(h.create(project or h.project(), **kw)))


async def final(h: Harness, project: dict[str, Any]) -> dict[str, Any]:
    run = await h.go(await patched(h, FIX, project=project), **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]
    return run


class Crash(BaseException):
    """The process ends here: nothing in the application may catch it."""


# ---- what counts as verified --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["done", "skip"])
async def test_b2_tests_that_failed_before_are_not_verified_when_the_last_step_changes_nothing(h: Harness, how: str) -> None:
    p = h.project({**CALC, "tests/test_old.py": "def test_old():\n    assert False\n"})
    h.model(two_steps(), FIX, DONE if how == "done" else ASK)
    run = await h.go(await h.settle(h.create(p)), run_baseline=True, command=NAMED)
    run = await h.go(run, **RUN)
    if how == "skip":
        run = await h.settle(h.agent.resume(h.user, run["id"], action="skip"))
    assert not run["result"].get("verified"), run["result"]
    assert "1 failed" in h.agent.report(h.user, run["id"])


async def test_b3_evidence_is_dropped_when_the_content_changes(h: Harness) -> None:
    p = h.project()
    run = await final(h, p)
    h.ctx.workspace.write(p["id"], "calc/prices.py", CALC["calc/prices.py"].replace("sum(prices)", "sum(prices) + 1000"))
    run = await h.settle(h.agent.take_over(h.user, run["id"]))
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL" and not run["result"]["verified"]
    run = await h.go(run, "reject")  # the person does not want to run the tests
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and not run["result"]["verified"] and run["result"]["tests_text"] == "not tested"


async def test_b3_a_file_that_only_the_user_changed_counts_too(h: Harness) -> None:
    p = h.project()
    run = await final(h, p)
    ran = len(h.runner.ran)
    h.ctx.workspace.write(p["id"], "tests/test_mine.py", "def test_mine():\n    assert False\n")
    run = await h.settle(h.agent.take_over(h.user, run["id"]))
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL" and len(h.runner.ran) == ran
    run = await h.go(run)
    assert len(h.runner.ran) == ran + 1 and not run["result"]["verified"]


async def test_b7_a_failure_in_the_first_of_two_test_runs_counts(h: Harness) -> None:
    p = h.project({**CALC, "tests/test_old.py": "def test_old():\n    assert True\n"})
    h.model(PLAN, WRONG)
    command = f"python -m pytest -v tests/test_prices.py; {sys.executable} -m pytest -v tests/test_old.py"
    run = await h.go(await h.settle(h.create(p, budget={"max_repairs": 0})))
    run = await h.go(run, run_tests=True, command=command)
    assert run["state"] == "BLOCKED" and not run["result"].get("verified")
    assert run["items"][0]["evidence"]["result"]["failed"] == 1 and run["items"][0]["evidence"]["result"]["passed"] == 2


@pytest.mark.parametrize("command", ["python -m pytest --collect-only -q", "python -m pytest --version", "true"])
async def test_b8_a_command_that_runs_no_test_proves_nothing(h: Harness, command: str) -> None:
    run = await patched(h, WRONG, budget={"max_repairs": 0})
    run = await h.go(run, run_tests=True, command=command)
    assert not run["result"].get("verified")
    assert "tests passed" not in h.agent.report(h.user, run["id"])


@pytest.mark.parametrize("command", [TEST_COMMAND, NAMED])
async def test_b9_a_test_file_that_is_switched_off_is_noticed(h: Harness, command: str) -> None:
    change = FIX + "<<<FILE conftest.py\ncollect_ignore = ['tests/test_prices.py']\nFILE>>>\n" + "".join(
        f"<<<FILE tests/test_new{i}.py\ndef test_ok():\n    assert 1 + 1 == 2\nFILE>>>\n" for i in range(3))
    h.model(PLAN, change, change)
    run = await h.go(await h.settle(h.create(h.project(), budget={"max_repairs": 0})), run_baseline=True, command=command)
    assert [w["code"] for w in run["approval"]["data"]["warnings"] if w["code"] in run["approval"]["needs_confirmation"]]
    run = await h.go(run, run_tests=True, command=command, acknowledge=True)
    assert not run["result"].get("verified")


async def test_c2_skipping_a_whole_test_file_needs_confirmation_and_is_not_verified(h: Harness) -> None:
    skipped = CALC["tests/test_prices.py"].replace("\n\n\ndef test_total", '\nimport pytest\n\npytestmark = pytest.mark.skip(reason="later")\n\n\ndef test_total', 1)
    change = WRONG + f"<<<FILE tests/test_prices.py\n{skipped}FILE>>>\n<<<FILE tests/test_new.py\ndef test_a():\n    pass\n\n\ndef test_b():\n    pass\nFILE>>>\n"
    h.model(PLAN, change, change)
    run = await h.go(await h.settle(h.create(h.project(), budget={"max_repairs": 0})), run_baseline=True, command=TEST_COMMAND)
    assert "weakened_test" in run["approval"]["needs_confirmation"]
    with pytest.raises(AgentError):
        h.decide(run, **RUN)
    run = await h.go(run, run_tests=True, command=TEST_COMMAND, acknowledge=True)
    assert not run["result"].get("verified")


async def test_a_command_stays_exactly_as_a_person_wrote_it(h: Harness) -> None:
    """A form that names every test is offered next to it; nothing puts it in the place of the command."""
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project(), test_command=TEST_COMMAND))
    assert run["approval"]["data"]["command"] == TEST_COMMAND and run["approval"]["data"]["command_hint"].startswith("python -m pytest -v")
    run = await h.go(run, run_baseline=True, command="python -m pytest -q tests")
    assert h.runner.ran == ["python -m pytest -q tests"] and run["approval"]["data"]["command"] == "python -m pytest -q tests"
    run = await h.go(run, run_tests=True, command="python -m pytest -v tests")
    assert h.runner.ran[-1] == "python -m pytest -v tests" and "command_hint" not in run["approval"]["data"]


# ---- interrupted work ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("at", ["final", "blocked", "plan"])
async def test_b1_a_run_restored_without_workspaces_can_be_cancelled_and_the_server_starts_again(h: Harness, tmp_path, at: str) -> None:
    h.model(PLAN, FIX if at == "final" else ASK)
    run = await h.settle(h.create(h.project()))
    if at != "plan":
        run = await h.go(run)
    if at == "final":
        run = await h.go(run, **RUN)
    archive = create_backup(h.ctx.settings, tmp_path / "b.tar.gz", include_workspaces=False)
    h.ctx.db.close()
    restore_backup(archive, tmp_path / "restored")
    s = dataclasses.replace(h.ctx.settings, data_dir=tmp_path / "restored")
    s.ensure_dirs()
    for _ in range(2):
        ctx = build_context(s)
        await ctx.startup(background=False)
        other = Harness(ctx)
        if other.agent.get(other.user, run["id"])["state"] != "CANCELLED":
            other.agent.cancel(other.user, run["id"])
        assert other.agent.get(other.user, run["id"])["state"] == "CANCELLED"
        assert "Cancelled" in other.agent.report(other.user, run["id"]) or "cancelled" in other.agent.report(other.user, run["id"])
        ctx.db.close()


async def test_b4_a_missing_copy_never_looks_like_deleted_files(h: Harness) -> None:
    p = h.project()
    run = await h.go(await patched(h, FIX, project=p))
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL"
    root = h.ctx.workspace.root(h.agent.row(h.user, run["id"])["copy_id"])
    shutil.rmtree(root)
    for decision in ("approve", "reject", "approve", "approve"):  # each may be refused, none may touch the project
        try:
            run = await h.settle(h.decide(h.agent.get(h.user, run["id"]), decision))
        except (AgentError, AssertionError, TypeError):
            continue
    assert h.text(p, "calc/prices.py") == CALC["calc/prices.py"]
    assert h.agent.get(h.user, run["id"])["state"] != "COMPLETED" and not os.path.isdir(root)


@pytest.mark.parametrize("purpose", ["baseline", "step"])
async def test_b5_a_crash_before_a_result_is_judged_is_no_dead_end(h: Harness, monkeypatch, purpose: str) -> None:
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project()))
    if purpose == "step":
        run = await h.go(run)
    run = h.decide(run, **({"run_baseline": True, "command": NAMED} if purpose == "baseline" else RUN))

    async def crash(*a: Any, **k: Any) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(h.agent.engine, "_judge", crash)
    with pytest.raises(asyncio.CancelledError):
        await h.agent.engine.drive(run["id"])
    h2 = await _restart(h, FIX)
    run = await h2.settle(run["id"])
    if run["state"] in ("PAUSED", "BLOCKED"):
        run = await h2.settle(h2.agent.resume(h2.user, run["id"]))
    if run["state"] == "AWAITING_EXECUTION_APPROVAL":
        run = await h2.go(run)
    assert run["state"] == ("AWAITING_PATCH_APPROVAL" if purpose == "baseline" else "AWAITING_FINAL_APPROVAL"), run["reason"]


async def test_b5_a_locked_database_while_judging_is_no_dead_end(h: Harness, monkeypatch) -> None:
    run = await patched(h, FIX)
    real = h.agent.engine._judge

    async def broken(*a: Any, **k: Any) -> None:
        monkeypatch.setattr(h.agent.engine, "_judge", real)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(h.agent.engine, "_judge", broken)
    run = await h.go(run, **RUN)
    for _ in range(3):
        if run["state"] == "AWAITING_FINAL_APPROVAL":
            break
        run = await h.settle(h.agent.resume(h.user, run["id"])) if run["state"] in ("PAUSED", "BLOCKED") else await h.go(run)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]


@pytest.mark.parametrize("where", ["before_apply", "before_the_end"])
async def test_b11_a_crash_in_a_partial_accept_leaves_a_decision_that_can_be_made(h: Harness, monkeypatch, where: str) -> None:
    run = await patched(h, FIX + "<<<FILE notes.txt\nhello\nFILE>>>\n")

    def crash(*a: Any, **k: Any) -> None:
        raise Crash

    if where == "before_apply":
        monkeypatch.setattr(h.ctx.patches, "apply", crash)
    else:
        monkeypatch.setattr(h.agent, "_say", crash)
    with pytest.raises(Crash):
        h.decide(run, paths=["calc/prices.py"], **RUN)
    h2 = await _restart(h, FIX)
    run = await h2.settle(run["id"])
    if run["state"] in ("PAUSED", "BLOCKED"):
        run = await h2.settle(h2.agent.resume(h2.user, run["id"]))
    if run["state"] == "AWAITING_PATCH_APPROVAL":
        assert run["approval"]["patch"]["status"] == "proposed"
        run = await h2.go(run, **RUN)
    if run["state"] == "AWAITING_EXECUTION_APPROVAL":
        run = await h2.go(run)
    assert run["state"] == "AWAITING_FINAL_APPROVAL", (run["state"], run["reason"])


@pytest.mark.parametrize("how", ["propose_only", "nothing"])
async def test_b11_a_crash_while_a_run_is_closed_does_not_leave_it_without_a_decision(h: Harness, monkeypatch, how: str) -> None:
    run = await patched(h, FIX if how == "propose_only" else DONE)
    if how == "propose_only":
        run = await h.go(run, **RUN)

    def crash(*a: Any, **k: Any) -> None:
        raise Crash

    monkeypatch.setattr(h.agent, "_after_final", crash)
    with pytest.raises(Crash):
        h.decide(run, propose_only=how == "propose_only")
    h2 = await _restart(h, FIX)
    run = h2.agent.get(h2.user, run["id"])
    if run["state"] != "COMPLETED":
        run = await h2.go(run, propose_only=how == "propose_only")
    assert run["state"] == "COMPLETED"


async def test_b11_a_database_error_after_the_files_were_written_is_not_reported_as_unchanged(h: Harness, monkeypatch) -> None:
    p = h.project()
    run = await final(h, p)
    real, hit = h.agent._after_final, []

    def fails_once(*a: Any, **k: Any) -> Any:
        if not hit:
            hit.append(1)
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)

    monkeypatch.setattr(h.agent, "_after_final", fails_once)
    try:
        h.decide(run)
    except (sqlite3.Error, AgentError):
        pass
    if "/ 100" in (h.text(p, "calc/prices.py") or ""):
        run = h.agent.get(h.user, run["id"])
        try:
            run = h.agent.cancel(h.user, run["id"])
        except AgentError:
            pass
        assert run["state"] == "COMPLETED" and run["result"]["applied"]


async def test_b18_a_crash_does_not_count_as_an_attempt(h: Harness, monkeypatch) -> None:
    run = h.decide(await patched(h, WRONG), **RUN)
    real = engine_module.transition

    def crash(db: Any, r: Any, to: Any, **k: Any) -> Any:
        if to == State.REPAIRING:
            raise asyncio.CancelledError
        return real(db, r, to, **k)

    monkeypatch.setattr(engine_module, "transition", crash)
    with pytest.raises(asyncio.CancelledError):
        await h.agent.engine.drive(run["id"])
    monkeypatch.setattr(engine_module, "transition", real)
    h2 = await _restart(h, FIX.replace("return price - percent", "return price * percent"))
    run = await h2.settle(run["id"])
    if run["state"] in ("PAUSED", "BLOCKED"):
        run = await h2.settle(h2.agent.resume(h2.user, run["id"]))
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert sum(n["kind"] == "failed_attempt" for n in run["notes"]) == 1


# ---- the user's own files -------------------------------------------------------------------------------------------------
async def test_b6_a_file_saved_at_the_last_moment_is_not_overwritten(h: Harness, monkeypatch) -> None:
    p = h.project()
    run = await final(h, p)
    real, mine = h.agent.copies.drift, CALC["calc/prices.py"] + "\n\ndef mine():\n    return 1\n"

    def drift(r: Any, paths: Any = None) -> Any:
        out = real(r, paths)
        if paths is not None and not out:
            h.ctx.workspace.write(p["id"], "calc/prices.py", mine)
        return out

    monkeypatch.setattr(h.agent.copies, "drift", drift)
    with pytest.raises(AgentError):
        h.decide(run)
    assert h.text(p, "calc/prices.py") == mine


async def test_b10_a_step_that_is_left_out_leaves_nothing_behind(h: Harness) -> None:
    p = h.project()
    h.model(two_steps(), WRONG, "SUMMARY: s\n<<<FILE n.txt\nx\nFILE>>>\n")
    run = await h.go(await h.settle(h.create(p, budget={"max_repairs": 0})))
    run = await h.go(run, **RUN)
    assert run["state"] == "BLOCKED" and run["can_leave_step"]
    run = await h.settle(h.agent.resume(h.user, run["id"], action="skip"))
    run = await h.go(await h.go(run), "reject")
    assert [f["path"] for f in run["approval"]["data"]["files"]] == ["n.txt"]
    await h.go(run)
    assert h.text(p, "calc/prices.py") == CALC["calc/prices.py"]


async def test_b14_the_executable_bit_survives_change_and_revert(h: Harness) -> None:
    p = h.project({**CALC, "run.sh": "#!/bin/sh\necho hi\n"})
    path = Path(h.ctx.workspace.root(p["id"]), "run.sh")
    path.chmod(0o755)
    h.model(PLAN, "SUMMARY: s\n<<<EDIT run.sh\n<<<<<<< SEARCH\necho hi\n=======\necho hello\n>>>>>>> REPLACE\nEDIT>>>\n")
    run = await h.go(await h.settle(h.create(p)))
    run = await h.go(await h.go(run), "reject")
    run = await h.go(run)
    assert "hello" in path.read_text() and path.stat().st_mode & 0o111
    h.ctx.patches.revert(p["id"], run["result"]["patch_id"], h.user)
    assert "hello" not in path.read_text() and path.stat().st_mode & 0o111


async def test_b15_take_over_with_windows_line_ends_a_large_file_and_a_crash(h: Harness, monkeypatch) -> None:
    from airag.workspace import safefs

    p = h.project()
    crlf = CALC["calc/prices.py"].replace("\n", "\r\n")
    h.ctx.workspace.write(p["id"], "calc/prices.py", crlf)
    Path(h.ctx.workspace.root(p["id"]), "data.bin").write_bytes(b"\1" * (21 * 1024 * 1024))
    run = await final(h, p)
    assert h.agent.copies.drift(h.agent.row(h.user, run["id"])) == []  # nobody changed anything
    h.ctx.workspace.write(p["id"], "calc/prices.py", crlf.replace('"""Prices with discount."""', '"""My own words."""'))
    real = safefs.write_file

    def crash(*a: Any, **k: Any) -> None:
        real(*a, **k)
        raise Crash

    with monkeypatch.context() as mp:
        mp.setattr(safefs, "write_file", crash)
        with pytest.raises(Crash):
            h.agent.take_over(h.user, run["id"])
    h2 = await _restart(h, FIX)
    run = await h2.settle(run["id"])  # finished at the start, without being asked again
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL" and not run["result"]["verified"]
    run = await h2.go(await h2.go(run))
    text = h2.ctx.workspace.read(p["id"], "calc/prices.py")["content"]
    assert run["state"] == "COMPLETED" and "My own words" in text and "/ 100" in text and "\n" not in text.replace("\r\n", "")


# ---- limits, pauses, notebooks ----------------------------------------------------------------------------------------------
async def test_b12_the_time_limit_holds_inside_a_step(h: Harness) -> None:
    m = h.model(PLAN, *[f'<<<CALL search_text {{"query": "q{i}"}}>>>' for i in range(6)], FIX, first_token_delay_s=0.3)
    run = await h.settle(h.create(h.project(), budget={"max_minutes": 1}))
    h.ctx.db.execute("UPDATE agent_runs SET usage_json=json_set(usage_json,'$.active_s', 59.9) WHERE id=?", (run["id"],))
    before = len(m.requests)
    run = await h.go(run)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "budget" and len(m.requests) - before <= 2


async def test_b19_a_pause_that_came_too_late_does_not_stop_the_next_decision(h: Harness) -> None:
    m = h.model(PLAN, FIX, first_token_delay_s=0.2)
    run = h.create(h.project())
    t = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: m.requests)
    h.agent.pause(h.user, run["id"])
    await t
    run = h.agent.get(h.user, run["id"])
    if run["state"] == "PAUSED":  # stopped as asked: also right
        run = await h.settle(h.agent.resume(h.user, run["id"]))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and not run["pause_requested"]
    assert (await h.go(run))["state"] == "AWAITING_PATCH_APPROVAL"


async def test_b20_a_stopped_test_step_is_not_shown_as_running(h: Harness) -> None:
    run = await patched(h, FIX)
    h.runner.gate = asyncio.Event()
    h.decide(run, **RUN)
    t = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.runner.ran)
    h.agent.pause(h.user, run["id"], immediately=True)
    await t
    assert h.agent.get(h.user, run["id"])["state"] == "PAUSED"
    assert not [s for s in h.agent.steps(h.user, run["id"]) if s["status"] == "running"]
    assert not h.agent.output(h.user, run["id"])["running"]


async def test_b21_a_waiting_change_is_not_dropped_by_the_choices_for_a_stopped_step(h: Harness) -> None:
    run = await patched(h, FIX)
    h.agent.pause(h.user, run["id"])
    assert not h.agent.get(h.user, run["id"])["can_leave_step"]
    for action in ("accept", "skip"):
        with pytest.raises(AgentError):
            h.agent.resume(h.user, run["id"], action=action)
    run = await h.settle(h.agent.resume(h.user, run["id"]))
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["patch"]["files"]


async def test_b17_a_file_in_another_encoding_is_refused_with_a_reason(h: Harness) -> None:
    p = h.project()
    old = CALC["calc/prices.py"].replace("Prices", "Pr\xe9is").encode("latin-1")
    h.ctx.workspace.write(p["id"], "calc/prices.py", old)
    run = await patched(h, FIX, FIX, FIX, project=p)
    assert run["state"] == "BLOCKED" and run["reason_code"] != "internal_error" and "UTF-8" in run["reason"]


async def test_b23_a_project_with_too_many_directories_is_not_copied_partly(h: Harness) -> None:
    p = h.project()
    for i in range(40):
        os.makedirs(os.path.join(h.ctx.workspace.root(p["id"]), f"empty{i}"))
    h.agent.copies.max_files = 8
    h.model(PLAN)
    run = await h.settle(h.create(p))
    assert run["state"] == "BLOCKED" and run["reason_code"] == "copy_failed"


async def test_c16_a_cleared_test_command_does_not_come_back(h: Harness) -> None:
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project()))
    assert run["approval"]["data"]["command"]  # suggested by the application
    run = await h.go(run, command="")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["data"]["command"] == ""


async def test_the_first_tests_of_a_project_bring_a_command_with_them(h: Harness) -> None:
    files = {k: v for k, v in CALC.items() if not k.startswith("tests/")}
    tests = CALC["tests/test_prices.py"]
    h.model(PLAN, FIX + f"<<<FILE tests/test_prices.py\n{tests}FILE>>>\n")
    run = await h.settle(h.create(h.project(files)))
    assert run["approval"]["data"]["command"] == ""  # nothing to run yet
    run = await h.go(run, command="")
    command = run["approval"]["data"]["command"]
    assert command.startswith("python -m pytest -v")
    run = await h.go(run, run_tests=True, command=command)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]


async def test_c15_an_edit_in_the_browser_keeps_windows_line_ends(h: Harness) -> None:
    h.model(PLAN, FIX)
    p = h.project({**CALC, "calc/prices.py": CALC["calc/prices.py"].replace("\n", "\r\n")})
    run = await h.go(await h.settle(h.create(p)))
    typed = h.agent.proposed_text(h.user, run["id"], "calc/prices.py")["content"].replace("\r\n", "\n").replace("/ 100", "/ 100.0")
    run = h.decide(run, edits={"calc/prices.py": typed}, run_tests=False)
    d = h.agent.diff(h.user, run["id"])["files"][0]
    assert list(d["lines"]) == [1, 1] and "/ 100.0" in d["diff"]
    text = h.agent.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py") or ""
    assert "\n" not in text.replace("\r\n", "")


async def test_c9_a_role_can_be_given_back_to_the_main_model(h: Harness) -> None:
    from airag.providers.base import ErrorCode, ProviderError

    main = h.model(PLAN, FIX)
    other = h.model(ProviderError(ErrorCode.BAD_REQUEST, "down", provider_id="other"), name="other")
    run = await h.settle(h.create(h.project(), roles={"default": {"provider_id": "coder"}, "planner": {"provider_id": "other"}}))
    assert run["state"] == "BLOCKED"
    run = await h.settle(h.agent.resume(h.user, run["id"], roles={"planner": {"provider_id": ""}}))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and len(main.requests) == 1 and len(other.requests) == 1
    assert run["options"]["roles"] == {"default": run["options"]["roles"]["default"]}
