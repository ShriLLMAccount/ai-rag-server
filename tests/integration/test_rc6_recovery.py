"""RC6: restarts, broken answers, used-up limits and changed requirements in the new phases of a run (scripted models)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from airag.agent.service import AgentError
from airag.core.context import build_context
from airag.providers.base import ErrorCode, ProviderError
from fixtures.agent_harness import Harness, until
from integration.test_rc6_flow import (
    ACC,
    COMMAND,
    HALF,
    MUST_FAIL,
    REST,
    RIGHT,
    RUN,
    TASK,
    TESTS,
    new,
    point,
    states,
)


@pytest.fixture
async def h(settings: Any) -> Any:
    yield Harness(build_context(settings))


async def restart(h: Harness, *replies: Any, **kw: Any) -> Harness:
    for t in list(h.agent.engine._running.values()):
        t.cancel()
    h.ctx.db.close()
    ctx = build_context(h.ctx.settings)
    again = Harness(ctx)
    again.model(*replies, **kw)
    await ctx.startup(background=False)
    return again


# ---- restarts ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("steps", range(5))
async def test_a_restart_between_any_two_decisions_loses_nothing(h: Harness, steps: int) -> None:
    replies = [TESTS, RIGHT]
    h.model(*replies)
    run = await h.settle(new(h))
    for i in range(steps):
        run = await h.go(run, **(RUN if i in (1, 2) else {"command": COMMAND} if i == 0 else {}))
    before = (run["state"], states(run), run["completion"], run["strategy"])
    used = run["usage"]["requests"]
    h2 = await restart(h, *replies[used:] or ["none"])
    run = await h2.settle(run["id"])
    assert (run["state"], states(run), run["completion"], run["strategy"]) == before
    for i in range(steps, 4):
        run = await h2.go(run, **(RUN if i in (1, 2) else {"command": COMMAND} if i == 0 else {}))
    assert run["state"] == "COMPLETED" and run["completion"]["level"] == "verified" and run["usage"]["requests"] == 2


@pytest.mark.parametrize(("locality", "after"), [("local", "AWAITING_PATCH_APPROVAL"), ("cloud", "PAUSED")])
async def test_a_restart_while_the_tests_are_written(h: Harness, locality: str, after: str) -> None:
    m = h.model(TESTS, first_token_delay_s=30, locality=locality)
    run = await h.settle(new(h))
    h.decide(run, command=COMMAND)
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: m.requests)
    h2 = await restart(h, TESTS, locality=locality)
    task.cancel()
    run = await h2.settle(run["id"])
    assert run["state"] == after and (after == "PAUSED" or run["approval"]["data"]["role"] == "acceptance_author")


async def test_a_restart_while_the_tests_run_without_the_change(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    h.runner.gate = asyncio.Event()
    h.decide(run, **RUN)
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.runner.ran)
    h2 = await restart(h, RIGHT)
    task.cancel()
    run = await h2.settle(run["id"])
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL" and not h2.runner.ran, "nothing runs a second time by itself"
    run = await h2.go(run)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and states(run)["R3"] == "test_ready"
    run = await h2.go(run, **RUN)
    assert run["completion"]["level"] == "verified"


async def test_a_restart_between_the_run_with_and_the_run_without_the_change(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(run)  # the tests are accepted but not run now
    h.decide(run, **RUN)
    started = h.agent.engine._testing
    calls = []

    async def once(r: Any) -> None:
        calls.append(1)
        if len(calls) > 1:
            raise asyncio.CancelledError
        await started(r)

    h.agent.engine._testing = once  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await h.agent.engine.drive(run["id"])
    ran = len(h.runner.ran)
    h2 = await restart(h, "none")
    run = await h2.settle(run["id"])
    assert run["state"] in ("AWAITING_FINAL_APPROVAL", "AWAITING_EXECUTION_APPROVAL") and ran >= 1
    if run["state"] == "AWAITING_EXECUTION_APPROVAL":
        run = await h2.go(run)
    assert states(run)["R3"] == "verified" and {t["before"] for t in point(run, "R3")["tests"]} == {"failed"}


# ---- broken answers of the author of the tests ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad",
    [
        "",
        "I would test that it works.",
        TESTS[: TESTS.index("FILE>>>") - 60],  # cut off
        TESTS.replace("def test_r2", "def test_r2_a(:\n    pass\n\n\ndef test_r2"),
        TESTS.replace("test_r2", "test_a").replace("test_r3", "test_b"),
        TESTS + TESTS,
        '{"steps": []}',
    ],
)
async def test_a_broken_answer_of_the_author_never_becomes_a_file_unseen(h: Harness, bad: str) -> None:
    m = h.model(bad, TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and [f["path"] for f in run["approval"]["patch"]["files"]] == [ACC]
    text = run["approval"]["patch"]["diff_text"]
    assert text.count("def test_r2_ten_percent") == 1 and "def test_r3_too_much" in text
    assert len(m.requests) <= 2


async def test_a_request_that_is_too_long_leaves_the_examples_of_the_task(h: Harness) -> None:
    h.model(ProviderError(ErrorCode.CONTEXT_LENGTH, "too long", provider_id="coder"))
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and "test_r2_example_1" in run["approval"]["patch"]["diff_text"]
    assert "no_test" in {w["code"] for w in run["approval"]["data"]["warnings"]}, "what is not covered is said"


@pytest.mark.parametrize("code", [ErrorCode.TIMEOUT, ErrorCode.RATE_LIMITED, ErrorCode.UNAVAILABLE, ErrorCode.AUTH])
async def test_a_provider_that_fails_while_tests_are_written(h: Harness, code: ErrorCode) -> None:
    h.model(ProviderError(code, "no", provider_id="coder"))
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert run["state"] in ("BLOCKED", "PAUSED") and run["reason"] and run["next"], run["reason_code"]
    h.model(TESTS, name="other")
    run = await h.settle(h.agent.resume(h.user, run["id"], roles={"default": {"provider_id": "other"}}))
    assert run["state"] == "AWAITING_PATCH_APPROVAL", (run["reason_code"], run["reason"])


# ---- limits -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("limit", [1, 2, 3, 4])
async def test_a_limit_of_requests_is_never_exceeded(h: Harness, limit: int) -> None:
    m = h.model(TESTS, HALF, MUST_FAIL, REST)
    run = await h.settle(new(h, budget={"max_requests": limit}))
    for _ in range(6):
        if run["approval"] is None or run["state"] == "AWAITING_FINAL_APPROVAL":
            break
        run = await h.go(run, command=COMMAND) if run["approval"]["kind"] == "plan" else await h.go(run, **RUN)
    assert len(m.requests) <= limit
    if limit < 4:
        assert (run["state"], run["reason_code"]) == ("BLOCKED", "budget") and run["completion"]["level"] != "verified"
        run = await h.settle(h.agent.resume(h.user, run["id"], budget={"max_requests": 10}))
        for _ in range(4):
            if run["state"] == "AWAITING_PATCH_APPROVAL":
                run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] == "verified"


async def test_without_a_sandbox_nothing_is_called_verified(settings: Any) -> None:
    h = Harness(build_context(settings), sandbox=False)
    h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    for _ in range(3):
        if run["state"] != "AWAITING_FINAL_APPROVAL":
            run = await h.go(run)
        if run["approval"] and run["approval"]["kind"] == "execution":
            run = await h.go(run, "reject")
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run) == {"R1": "implemented", "R2": "implemented", "R3": "implemented", "R4": "verified"}
    assert run["completion"]["level"] == "partial" and "No test was run" in run["completion"]["text"], "comparing the definition of `total` needs no test"
    assert not run["result"]["verified"]


# ---- decisions about requirements ----------------------------------------------------------------------------------------------
def change(h: Harness, run: dict[str, Any], key: str, **kw: Any) -> dict[str, Any]:
    return h.agent.change_requirement(h.user, run["id"], key, **kw)


async def test_correcting_the_points_before_the_plan_is_approved(h: Harness) -> None:
    h.model(TESTS)
    run = await h.settle(new(h))
    old = run["approval"]["digest"]
    run = change(h, run, "R3", text="A percentage above 50 raises `ValueError`.")
    assert run["approval"]["digest"] != old
    with pytest.raises(AgentError):
        h.decide(run, digest=old)
    run = h.agent.add_requirement(h.user, run["id"], text="A negative percentage raises `ValueError`.")
    assert run["requirements"][-1]["key"] == "R5" and run["requirements"][-1]["source_name"] != "the task"
    assert run["plan"]["steps"][-1]["covers"][-1] == "R5"
    assert point(run, "R3")["quote"] == "A percentage above 100 raises `ValueError`.", "the words of the task stay"
    run = await h.go(run, command=COMMAND)
    asked = h.ctx.providers.get("coder").prompt_text(0)
    assert "above 50" in asked and "A negative percentage" in asked


async def test_a_changed_requirement_loses_its_evidence(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert states(run)["R3"] == "verified"
    run = change(h, run, "R3", text="A percentage above 50 raises `ValueError`.")
    assert states(run)["R3"] != "verified" and run["completion"]["level"] != "verified", point(run, "R3")["why"]
    run = change(h, run, "R3", decision="waived", decision_note="Later.")
    assert states(run)["R3"] == "waived" and run["completion"]["groups"]["waived"] == ["R3"]


async def test_a_confirmation_holds_for_what_the_person_saw(h: Harness) -> None:
    h.model(TESTS.replace("def test_r3", "def test_r2"), RIGHT, "SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\nraise ValueError(percent)\n=======\nraise ValueError(price)\n>>>>>>> REPLACE\nEDIT>>>\n")
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    with pytest.raises(AgentError, match="say why"):
        change(h, run, "R3", decision="waived")
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert states(run)["R3"] == "indirect"
    seen = {"rev": point(run, "R3")["rev"], "content": run["content"]}
    for wrong in ({}, {**seen, "rev": 7}, {**seen, "content": "x" * 64}):
        with pytest.raises(AgentError, match="look again"):
            change(h, run, "R3", decision="confirmed", decision_note="Tried it.", **wrong)
    run = change(h, run, "R3", decision="confirmed", decision_note="Tried it.", **seen)
    assert states(run)["R3"] == "confirmed" and run["completion"]["level"] == "verified"
    run = await h.go(run, "reject", note="Name the price in the error.")
    run = await h.go(run, **RUN)
    assert states(run)["R3"] != "confirmed", "the program is not the one that was looked at"


async def test_a_person_names_a_test_of_the_project(h: Harness) -> None:
    h.model(RIGHT)
    run = await h.go(await h.settle(new(h, acceptance_tests="never", add_tests=False)), command=COMMAND)
    with pytest.raises(AgentError):
        h.agent.name_test(h.user, run["id"], "R2", path="tests/test_prices.py", name="test_nothing")
    run = h.agent.name_test(h.user, run["id"], "R2", path="tests/test_prices.py", name="test_discounted")
    run = await h.go(run, **RUN)
    assert states(run)["R2"] == "verified" and states(run)["R3"] == "implemented"
    assert point(run, "R2")["tests"][0]["origin"] == "owner"


async def test_the_report_names_every_point_and_what_shows_it(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(await h.go(run, **RUN), **RUN)
    text = h.agent.report(h.user, run["id"])
    for part in ("## Requirements", "| R3 | A percentage above 100", "**verified**", "test_r3_too_much", ACC, "* [ ] Accepted by you", "Strategy: standard"):
        assert part in text, part


async def test_two_runs_have_their_own_points(h: Harness) -> None:
    h.model(TESTS)
    a, b = new(h), new(h, "`discounted(1, 1)` must be `0.99`.")
    a, b = await h.settle(a), await h.settle(b)
    change(h, a, "R1", decision="not_applicable", decision_note="x")
    assert states(h.agent.get(h.user, b["id"]))["R1"] != "not_applicable"
    h.agent.cancel(h.user, a["id"])
    h.agent.delete(h.user, a["id"])
    assert TASK and h.ctx.db.query("PRAGMA foreign_key_check") == []
