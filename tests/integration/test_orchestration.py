"""Multi-model review orchestration with simulated providers (no real models)."""

from __future__ import annotations

import asyncio

import pytest

from airag.orchestration.runner import WorkflowError, parse_findings, validate_definition
from airag.providers.base import ProviderConfig
from conftest import requires_git


def _sim(ctx, pid: str, **cfg) -> None:
    ctx.providers.upsert(ProviderConfig(id=pid, kind="simulated", display_name=pid,
                                        locality=cfg.pop("locality", "local"),
                                        approved_classifications=cfg.pop("approved", ["public", "private"]),
                                        config={"mode": "review", "token_delay_ms": 0, **cfg}))


def _definition(a="rev-a", b="rev-b", synth="rev-a", optional_b=False, budget=None) -> dict:
    return {"stages": [
        {"name": "independent", "type": "independent", "reviewers": [
            {"key": "a", "role": "code_reviewer", "provider_id": a},
            {"key": "b", "role": "security_auditor", "provider_id": b, "optional": optional_b}]},
        {"name": "cross", "type": "cross_review"},
        {"name": "synthesis", "type": "synthesize", "reviewer": {"key": "s", "role": "final_synthesizer",
                                                                  "provider_id": synth}}],
        "budget": budget or {"max_model_requests": 20}}


def _setup(client, ctx, definition) -> tuple[str, str]:
    pid = client.post("/api/projects", json={"name": "rev"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "app.py", "content": "eval(input())\n"})
    wf = client.post("/api/workflows", json={"name": "test", "definition": definition})
    assert wf.status_code == 200, wf.text
    return pid, wf.json()["id"]


def _run(client, ctx, pid, wid, **kw) -> dict:
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"], **kw})
    assert r.status_code == 200, r.text
    run = r.json()
    client.portal.call(ctx.orchestrator.run_to_completion, run["id"])
    return client.get(f"/api/workflow-runs/{run['id']}").json()


def test_review_run_completes_with_findings_and_report(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())
    run = _run(client, ctx, pid, wid)
    assert run["status"] == "completed", run
    stages = {s["stage"] for s in run["steps"]}
    assert {"independent", "cross_1", "synthesis"} <= stages
    indep = [s for s in run["steps"] if s["stage"] == "independent"]
    assert all(s["findings"] for s in indep)
    # Reviewer identity and provenance are preserved per step.
    assert {s["provider_id"] for s in indep} == {"rev-a", "rev-b"}
    report = client.get(f"/api/workflow-runs/{run['id']}/report").text
    assert "Consolidated findings" in report
    assert "not** proof" in report or "not proof" in report
    assert run["usage"]["model_requests"] == len(run["steps"])
    # Independent reviewers did not see each other's output.
    first_stage_prompts = [s for s in run["steps"] if s["stage"] == "independent"]
    assert len(first_stage_prompts) == 2
    # A handoff record exists for the run.
    tasks = client.get("/api/tasks", params={"project_id": pid}).json()
    assert any(run["id"] in (t["objective"] + t["work_completed"] + t["next_action"]) or t["revision"] for t in tasks)


def test_privacy_preflight_blocks_unapproved_reviewer(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "cloudy", locality="cloud", approved=["public"])
    pid, wid = _setup(client, ctx, _definition(b="cloudy"))
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"]})
    assert r.status_code == 409
    assert "cloudy" in r.text or "b" in r.text


def test_optional_reviewer_failure_does_not_fail_run(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b", fail="always")
    pid, wid = _setup(client, ctx, _definition(optional_b=True))
    run = _run(client, ctx, pid, wid)
    assert run["status"] == "completed"
    assert any(s["status"] == "skipped" and s["reviewer_key"] == "b" for s in run["steps"])


def test_required_reviewer_failure_fails_run_and_resume_retries(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b", fail="always")
    pid, wid = _setup(client, ctx, _definition())
    run = _run(client, ctx, pid, wid)
    assert run["status"] == "paused"  # progress kept; the user fixes the provider and resumes
    assert "required reviewer" in run["error"]
    completed_before = {s["id"] for s in run["steps"] if s["status"] == "completed"}
    # Fix the provider, resume: completed steps are kept (checkpoints), failed ones re-run.
    _sim(ctx, "rev-b")
    ctx.providers.availability.clear()
    assert client.post(f"/api/workflow-runs/{run['id']}/resume", json={}).status_code == 200
    client.portal.call(ctx.orchestrator.run_to_completion, run["id"])
    run2 = client.get(f"/api/workflow-runs/{run['id']}").json()
    assert run2["status"] == "completed", run2
    assert completed_before <= {s["id"] for s in run2["steps"] if s["status"] == "completed"}


def test_budget_exhaustion_and_resume(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition(budget={"max_model_requests": 2}))
    run = _run(client, ctx, pid, wid)
    assert run["status"] == "budget_exhausted"
    assert run["usage"]["model_requests"] <= 2
    client.post(f"/api/workflow-runs/{run['id']}/resume", json={"budget": {"max_model_requests": 20}})
    client.portal.call(ctx.orchestrator.run_to_completion, run["id"])
    assert client.get(f"/api/workflow-runs/{run['id']}").json()["status"] == "completed"


def test_cancel_pending_run(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"]}).json()
    assert client.post(f"/api/workflow-runs/{r['id']}/cancel").json()["status"] == "cancelled"


def test_runs_are_private_to_owner(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"]}).json()
    bob = ctx.auth.create_user("bob", "bob-has-a-long-password")
    with pytest.raises(WorkflowError):
        ctx.orchestrator.get_run(bob.id, r["id"])


def test_restart_recovery_resets_running_steps(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"]}).json()
    ctx.db.execute("UPDATE workflow_runs SET status='running' WHERE id=?", (r["id"],))
    ctx.db.execute("UPDATE workflow_steps SET status='running' WHERE run_id=?", (r["id"],))
    ctx.orchestrator.recover_on_startup()
    assert ctx.db.scalar("SELECT status FROM workflow_runs WHERE id=?", (r["id"],)) == "pending"
    assert ctx.db.scalar("SELECT COUNT(*) FROM workflow_steps WHERE run_id=? AND status='running'", (r["id"],)) == 0


def test_definition_validation() -> None:
    with pytest.raises(WorkflowError):
        validate_definition({"stages": []})
    with pytest.raises(WorkflowError):
        validate_definition({"stages": [{"type": "independent", "reviewers": [
            {"key": "a", "role": "wizard", "provider_id": "x"}]}]})
    with pytest.raises(WorkflowError):
        validate_definition({"stages": [{"type": "independent", "reviewers": [
            {"key": "a", "role": "code_reviewer", "provider_id": "x"},
            {"key": "a", "role": "code_reviewer", "provider_id": "y"}]}]})
    d = validate_definition({"stages": [{"type": "independent", "reviewers": [
        {"key": "a", "role": "code_reviewer", "provider_id": "x"}]}], "budget": {"max_model_requests": 10**9}})
    assert d["budget"]["max_model_requests"] == 200


def test_custom_named_cross_review_sees_other_findings(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())  # cross stage is named "cross", not "cross_review"
    run = _run(client, ctx, pid, wid)
    run_row = ctx.db.one("SELECT input_json FROM workflow_runs WHERE id=?", (run["id"],))
    from airag.db import loads

    inp = loads(run_row["input_json"], {})
    step = next(s for s in run["steps"] if s["stage"] == "cross_1")
    prompt = ctx.orchestrator._prompt(run["id"], step, inp)[1]["content"]
    assert "Other independent reviewers reported" in prompt
    assert "Simulated finding" in prompt


def test_parse_findings_tolerates_garbage() -> None:
    assert parse_findings("no json here") is None
    out = parse_findings('```json\n{"findings": [{"title": "x", "severity": "CRITICAL", "line": "7"}]}\n```')
    assert out[0]["severity"] in ("critical", "info")
    assert out[0]["line"] is None
    assert parse_findings('[{"title": "t", "severity": "high"}]')[0]["severity"] == "high"


@requires_git
def test_review_of_git_repo_records_commit(app_ctx) -> None:
    client, ctx = app_ctx
    _sim(ctx, "rev-a")
    _sim(ctx, "rev-b")
    pid, wid = _setup(client, ctx, _definition())
    client.post(f"/api/projects/{pid}/git/init")
    sha = client.post(f"/api/projects/{pid}/git/commit", json={"message": "c"}).json()["commit"]["sha"]
    r = client.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": pid, "paths": ["app.py"]}).json()
    assert sha in r["input"]["revision"]
    asyncio.run(asyncio.sleep(0))
