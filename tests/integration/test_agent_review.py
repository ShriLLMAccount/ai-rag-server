"""Independent review of an agent's change through the existing review workflows. Scripted models; no inference."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from airag.agent.review import AgentReview
from airag.agent.service import AgentError
from airag.core.context import build_context
from fixtures.agent_harness import FIX, PLAN, TEST_COMMAND, Harness, until


def findings(*items: dict[str, Any]) -> str:
    return "```json\n" + json.dumps({"findings": list(items), "summary": "x"}) + "\n```"


ROUNDING = {
    "title": "discounted returns a float for whole prices",
    "severity": "medium",
    "file": "calc/prices.py",
    "line": 6,
    "evidence": "return price - price * percent / 100",
    "remediation": "Round the result",
}
INVENTED = {
    "title": "SQL injection in the login form",
    "severity": "high",
    "file": "app/login.py",
    "line": 3,
    "evidence": "cursor.execute('SELECT ' + name)",
    "remediation": "Use parameters",
}


@pytest.fixture
async def h(ctx: Any):
    ctx.orchestrator.start()
    ctx.agent.engine._loop_ref = asyncio.get_running_loop()  # the tests drive the engine themselves
    yield Harness(ctx)
    await ctx.agent.aclose()
    await ctx.orchestrator.aclose()


async def to_final(h: Harness, reviewers: list[str], **kw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    project = h.project()
    run = await h.settle(
        h.create(project, review={"enabled": True, "reviewers": [{"provider_id": r} for r in reviewers]}, **kw)
    )
    run = await h.go(run, command=TEST_COMMAND)
    return project, await h.go(run, run_tests=True, command=TEST_COMMAND)


def found(run: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for n in run["notes"] if n["kind"] == "finding"]


async def test_two_models_review_independently_and_then_judge_each_other(h: Harness) -> None:
    h.model(PLAN, FIX)
    a = h.model(findings(ROUNDING), findings(), name="ann")
    b = h.model(findings(INVENTED), findings({**ROUNDING, "verdict": "confirmed"}), name="bob")
    _, run = await to_final(h, ["ann", "bob"])
    assert run["state"] == "AWAITING_FINAL_APPROVAL", run["reason"]
    first = [str(p.requests[0].messages) for p in (a, b)]
    assert all("return price - price * percent / 100" in t and "2 passed" in t for t in first)
    assert "returns a float" not in first[1] and "SQL injection" not in first[0]  # nobody saw the other's answer
    assert "returns a float" in str(b.requests[1].messages)
    by_title = {n["text"].split(": ", 1)[1].split(".")[0]: n["data"] for n in found(run)}
    assert by_title["discounted returns a float for whole prices"]["category"] == "confirmed"
    assert by_title["discounted returns a float for whole prices"]["confirmed_by"] == ["bob / scripted"]
    assert by_title["SQL injection in the login form"]["category"] == "no_evidence"
    assert run["usage"]["requests"] == 2 + 4  # the reviewers' requests count towards the limit of the run
    # The user decides: one finding goes back to the agent, and the next result is reviewed afresh.
    h.model(FIX.replace("return price - percent", "return price - price * percent / 100").replace("/ 100\n>", "// 100\n>"))
    run = await h.go(run, "reject", note="- discounted returns a float for whole prices")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["items"][-1]["title"].startswith("- discounted returns")


async def test_the_same_model_twice_is_not_called_independent(h: Harness) -> None:
    h.model(PLAN, FIX)
    a = h.model(findings(ROUNDING), findings(ROUNDING), name="ann")
    _, run = await to_final(h, ["ann", "ann"])
    assert len(a.requests) == 2  # no second look: a model cannot confirm itself
    assert "Only one model took part" in run["result"]["review"]["text"]
    assert [n["data"]["category"] for n in found(run)] == ["defect"] and found(run)[0]["data"]["confirmed_by"] == []


async def test_a_reviewer_that_does_not_answer_does_not_hold_up_the_run(h: Harness) -> None:
    from airag.providers.base import ErrorCode, ProviderError

    h.model(PLAN, FIX)
    h.model(findings(ROUNDING), findings(), name="ann")
    h.model(ProviderError(ErrorCode.UNAVAILABLE, "switched off", retryable=False), name="bob")
    _, run = await to_final(h, ["ann", "bob"])
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(found(run)) == 1
    assert "bob / scripted" in run["result"]["review"]["text"] and "gave no answer" in run["result"]["review"]["text"]


async def test_a_review_that_takes_too_long_is_stopped(h: Harness) -> None:
    h.model(PLAN, FIX)
    h.model(findings(ROUNDING), name="ann", first_token_delay_s=30)
    h.agent.engine.review = AgentReview(h.ctx.orchestrator, 1)
    h.agent.engine.review.timeout_s = 1
    _, run = await to_final(h, ["ann"])
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and "took too long" in run["result"]["review"]["text"]
    await until(lambda: h.ctx.db.scalar("SELECT status FROM workflow_runs WHERE title LIKE 'Agent:%'") == "cancelled")


async def test_cancelling_the_run_stops_the_review(h: Harness) -> None:
    h.model(PLAN, FIX)
    h.model(findings(ROUNDING), name="ann", first_token_delay_s=30)
    run = await h.settle(
        h.create(h.project(), review={"enabled": True, "reviewers": [{"provider_id": "ann"}]})
    )
    run = await h.go(run, command=TEST_COMMAND)
    run = h.decide(run, run_tests=True, command=TEST_COMMAND)
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.ctx.db.scalar("SELECT 1 FROM workflow_steps WHERE status='running'"))
    assert h.agent.get(h.user, run["id"])["state"] == "REVIEWING"
    h.agent.cancel(h.user, run["id"])
    await asyncio.wait_for(task, 10)
    await until(lambda: h.ctx.db.scalar("SELECT status FROM workflow_runs WHERE title LIKE 'Agent:%'") == "cancelled")


async def test_a_restart_during_the_review_finds_it_again(h: Harness, settings: Any) -> None:
    h.model(PLAN, FIX)
    h.model(findings(ROUNDING), name="ann", first_token_delay_s=30)
    run = await h.settle(
        h.create(h.project(), review={"enabled": True, "reviewers": [{"provider_id": "ann"}]})
    )
    run = await h.go(run, command=TEST_COMMAND)
    run = h.decide(run, run_tests=True, command=TEST_COMMAND)
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))
    await until(lambda: h.ctx.db.scalar("SELECT 1 FROM workflow_steps WHERE status='running'"))
    task.cancel()  # as if the process had ended here
    for t in list(h.ctx.orchestrator._running.values()):
        t.cancel()
    await asyncio.gather(task, *h.ctx.orchestrator._running.values(), return_exceptions=True)
    h.ctx.db.execute("UPDATE workflow_runs SET status='running' WHERE title LIKE 'Agent:%'")
    again = build_context(settings)
    try:
        again.orchestrator.recover_on_startup()
        again.agent.recover_on_startup()
        h2 = Harness(again)
        h2.model(findings(ROUNDING), name="ann")
        again.orchestrator.start()
        run = await h2.settle(run["id"])
        assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(found(run)) == 1
        assert again.db.scalar("SELECT COUNT(*) FROM workflow_runs WHERE title LIKE 'Agent:%'") == 1
        await again.orchestrator.aclose()
    finally:
        again.db.close()


async def test_a_review_task_changes_nothing(h: Harness) -> None:
    a = h.model(findings(ROUNDING | {"evidence": "return price - percent"}), name="ann")
    project = h.project()
    run = await h.settle(
        h.create(project, "Is the discount in calc/prices.py right?", kind="review", provider="ann")
    )
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and a.requests == []  # nothing is sent before it is approved
    assert "calc/prices.py" in run["plan"]["understanding"] and "ann" in run["plan"]["understanding"]
    run = await h.go(run, command="")
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and [n["data"]["category"] for n in found(run)] == ["defect"]
    assert "return price - percent" in str(a.requests[0].messages)
    run = h.decide(run)
    assert run["state"] == "COMPLETED" and not run["result"]["applied"]
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM patches") == 0
    assert "return price - percent" in h.agent.report(h.user, run["id"]) or found(run)


async def test_a_reviewer_must_be_allowed_to_see_the_data(h: Harness) -> None:
    h.model(PLAN)
    h.model(findings(), name="cloud", approved=["public"])
    with pytest.raises(AgentError, match="cannot be used for private data"):
        h.create(h.project(), review={"enabled": True, "reviewers": [{"provider_id": "cloud"}]})


async def test_no_review_when_the_requests_are_used_up(h: Harness) -> None:
    h.model(PLAN, FIX)
    a = h.model(findings(), name="ann")
    _, run = await to_final(h, ["ann"], budget={"max_requests": 2})
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and a.requests == []
    assert "not reviewed" in run["result"]["review"]["text"]
