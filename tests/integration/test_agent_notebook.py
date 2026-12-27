"""An agent run whose model is served by hand: job file out, result file in. No inference; the results are made here."""

from __future__ import annotations

import json
from typing import Any

import pytest

from airag.agent.service import AgentError
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from airag.workers import batch
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, Harness


def notebook(ctx: Any, approved: list[str] | None = None) -> None:
    ctx.providers.upsert(
        ProviderConfig(
            id="nb",
            kind="batch_export",
            display_name="Notebook",
            locality="cloud",
            approved_classifications=approved or ["public", "private"],
            config={"default_model": "m", "export_ttl_hours": 1, "models": [{"id": "m", "context_length": 16000}]},
        )
    )


def result_of(ctx: Any, job_id: str, text: str) -> bytes:
    job = json.loads(ctx.db.scalar("SELECT job_json FROM batch_jobs WHERE id=?", (job_id,)))
    out, usage = {"text": text, "finish_reason": "stop"}, {"prompt_tokens": 900, "completion_tokens": 80}
    return json.dumps(
        {
            "format": batch.RESULT_FORMAT,
            "job_id": job_id,
            "input_digest": job["input_digest"],
            "nonce": job["result_nonce"],
            "output": out,
            "usage": usage,
            "result_digest": batch.result_digest(job_id, job["input_digest"], job["result_nonce"], out, usage),
        }
    ).encode()


async def answer(h: Harness, run: dict[str, Any], text: str) -> dict[str, Any]:
    job = run["notebook"]["id"]
    batch.import_result(h.ctx.db, h.user, job, result_of(h.ctx, job, text))
    assert h.agent.notebook_answered(h.user, job) == run["id"]
    return await h.settle(run["id"])


async def test_a_whole_run_through_a_notebook(ctx: Any, settings: Any) -> None:
    h = Harness(ctx)
    notebook(ctx)
    project = h.project()
    run = await h.settle(h.create(project, provider="nb"))
    assert (run["state"], run["reason_code"]) == ("BLOCKED", "notebook")
    first = run["notebook"]["id"]
    sent = ctx.db.scalar("SELECT job_json FROM batch_jobs WHERE id=?", (first,))
    assert "discounted(200, 10) must be 180" in sent and "calc/prices.py" in sent
    # Continuing without a result asks for the same job again and costs nothing.
    run = await h.settle(h.agent.resume(h.user, run["id"]))
    assert run["notebook"]["id"] == first and run["usage"]["requests"] == 1
    # An unusable answer leads to one more job; the first answer is remembered, not asked for again.
    run = await answer(h, run, "I would change the file.")
    assert run["reason_code"] == "notebook" and run["notebook"]["id"] != first
    assert "This plan cannot be used" in ctx.db.scalar("SELECT job_json FROM batch_jobs WHERE id=?", (run["notebook"]["id"],))
    # The application is restarted while the notebook works.
    again = build_context(settings)
    try:
        again.agent.recover_on_startup()
        h = Harness(again)
        run = await answer(h, h.agent.get(h.user, run["id"]), PLAN)
        assert run["state"] == "AWAITING_PLAN_APPROVAL" and run["plan"]["source"] == "model"
        assert run["usage"]["requests"] == 2 and run["usage"]["measured_input_tokens"] == 1800
        run = await h.go(run, command=TEST_COMMAND)
        assert run["reason_code"] == "notebook"
        run = await answer(h, run, FIX)
        assert run["state"] == "AWAITING_PATCH_APPROVAL"
        run = await h.go(run, run_tests=True, command=TEST_COMMAND)
        assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]
        run = h.decide(run)
        assert run["state"] == "COMPLETED" and "price * percent / 100" in h.text(project, "calc/prices.py")
        steps = again.db.query("SELECT status FROM agent_steps WHERE run_id=? AND kind='model'", (run["id"],))
        assert [s["status"] for s in steps] == ["done"] * 3
        # Nothing of this appears among the conversations, and it goes away with the run.
        assert again.db.scalar("SELECT COUNT(*) FROM conversations WHERE mode='agent'") == 1
        h.agent.delete(h.user, run["id"])
        assert again.db.scalar("SELECT COUNT(*) FROM conversations") == 0
        assert again.db.scalar("SELECT COUNT(*) FROM batch_jobs") == 0
    finally:
        again.db.close()


async def test_another_model_can_take_over_and_the_old_job_is_withdrawn(ctx: Any) -> None:
    h = Harness(ctx)
    notebook(ctx)
    h.model(PLAN)
    run = await h.settle(h.create(h.project(), provider="nb"))
    job = run["notebook"]["id"]
    late = result_of(ctx, job, PLAN)
    run = await h.settle(h.agent.resume(h.user, run["id"], roles={"default": {"provider_id": "coder"}}))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and run["notebook"] is None
    with pytest.raises(batch.BatchError, match="cancelled"):
        batch.import_result(ctx.db, h.user, job, late)


async def test_an_expired_job_is_replaced(ctx: Any) -> None:
    h = Harness(ctx)
    notebook(ctx)
    run = await h.settle(h.create(h.project(), provider="nb"))
    job = run["notebook"]["id"]
    ctx.db.execute("UPDATE batch_jobs SET expires_at=1 WHERE id=?", (job,))
    run = await h.settle(h.agent.resume(h.user, run["id"]))
    assert run["reason_code"] == "notebook" and run["notebook"]["id"] != job and run["usage"]["requests"] == 2


async def test_a_cancelled_run_takes_no_result(ctx: Any) -> None:
    h = Harness(ctx)
    notebook(ctx)
    project = h.project()
    run = await h.settle(h.create(project, provider="nb"))
    job = run["notebook"]["id"]
    h.agent.cancel(h.user, run["id"])
    with pytest.raises(batch.BatchError, match="cancelled"):
        batch.import_result(ctx.db, h.user, job, result_of(ctx, job, PLAN))
    assert h.text(project, "calc/prices.py") == CALC["calc/prices.py"]


async def test_privacy_rules_hold_for_notebooks(ctx: Any) -> None:
    h = Harness(ctx)
    notebook(ctx, ["public"])
    with pytest.raises(AgentError, match="cannot be used for private data"):
        h.create(h.project(), provider="nb")
    notebook(ctx, ["public", "private"])
    with pytest.raises(AgentError):
        h.create(h.project(classification="local_only"), provider="nb")
    with pytest.raises(AgentError, match="served by hand"):
        h.create(h.project(), provider="nb", review={"enabled": True, "reviewers": []})


def test_the_import_route_continues_the_run(app_ctx: Any) -> None:
    client, ctx = app_ctx
    notebook(ctx)
    pid = client.post("/api/projects", json={"name": "calc", "classification": "private"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "x = 1\n"})
    body = {"request": "Set x to 2", "plan": "always", "roles": {"default": {"provider_id": "nb"}}}
    rid = client.post(f"/api/projects/{pid}/agent/runs", json=body).json()["id"]
    client.portal.call(ctx.agent.engine.drive, rid)
    job = client.get(f"/api/agent/runs/{rid}").json()["notebook"]["id"]
    text = PLAN.replace("calc/prices.py", "a.py")
    r = client.post(f"/api/batch/jobs/{job}/result", content=result_of(ctx, job, text))
    assert r.status_code == 200 and r.json()["agent_run_id"] == rid
    client.portal.call(ctx.agent.engine.drive, rid)
    assert client.get(f"/api/agent/runs/{rid}").json()["state"] == "AWAITING_PLAN_APPROVAL"
    assert client.get("/api/conversations").json() == []
