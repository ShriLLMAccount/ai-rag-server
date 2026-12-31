"""Workflow (multi-model review) and agent-handoff task record endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .. import __version__, privacy
from ..auth.service import User
from ..db import dumps, loads, new_id, now
from ..orchestration.runner import WorkflowError, handoff_markdown, validate_definition
from .deps import current_user, get_ctx

router = APIRouter(prefix="/api", tags=["workflows"])


def _err(exc: WorkflowError | ValueError) -> HTTPException:
    return HTTPException(status_code=getattr(exc, "status", 400), detail=str(getattr(exc, "message", exc)))


@router.get("/workflows")
def list_workflows(request: Request, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    ctx.orchestrator.ensure_builtin()
    rows = ctx.db.query("SELECT * FROM workflows WHERE (owner_id = ? OR builtin = 1) AND hidden_at IS NULL ORDER BY builtin DESC, name",
                        (user.id,))
    out = []
    for r in rows:
        d = dict(r)
        d["definition"] = loads(d.pop("definition_json"), {})
        out.append(d)
    return out


class WorkflowBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    definition: dict[str, Any]


def _definition(d: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_definition(d)
    except (WorkflowError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=str(getattr(exc, "message", exc))) from exc


@router.post("/workflows")
def create_workflow(body: WorkflowBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx, d = get_ctx(request), _definition(body.definition)
    wid = new_id("wf_")
    t = now()
    ctx.db.execute("INSERT INTO workflows(id, owner_id, name, description, definition_json, builtin, created_at,"
                   " updated_at) VALUES (?,?,?,?,?,0,?,?)", (wid, user.id, body.name, body.description, dumps(d), t, t))
    return {"id": wid, "name": body.name, "definition": d}


@router.put("/workflows/{workflow_id}")
def update_workflow(workflow_id: str, body: WorkflowBody, request: Request, user: User = Depends(current_user)) -> dict:
    """Reviews that were started with it keep the definition that they were started with."""
    ctx, d = get_ctx(request), _definition(body.definition)
    if ctx.db.execute("UPDATE workflows SET name=?, description=?, definition_json=?, updated_at=? WHERE id=? AND owner_id=? AND builtin=0 AND hidden_at IS NULL",
                      (body.name, body.description, dumps(d), now(), workflow_id, user.id)).rowcount == 0:
        raise HTTPException(status_code=404, detail="workflow not found")
    return {"id": workflow_id, "name": body.name, "definition": d}


@router.delete("/workflows/{workflow_id}")
def delete_workflow(workflow_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """It is not offered any more. The reviews that used it stay, so the row stays too."""
    if get_ctx(request).db.execute("UPDATE workflows SET hidden_at=? WHERE id=? AND owner_id=? AND builtin=0 AND hidden_at IS NULL",
                                   (now(), workflow_id, user.id)).rowcount == 0:
        raise HTTPException(status_code=404, detail="workflow not found")
    return {"ok": True}


class RunBody(BaseModel):
    workflow_id: str = ""  # empty: ``definition`` says all
    definition: dict[str, Any] | None = None  # stages for this review only
    project_id: str | None = None
    title: str = Field(default="Review", max_length=200)
    paths: list[str] = Field(default_factory=list, max_length=200)
    text: str = Field(default="", max_length=2_000_000)
    patch_id: str | None = None
    instructions: str = Field(default="", max_length=5000)
    budget: dict[str, Any] | None = None
    classification: str | None = None


def _wanted(ctx: Any, body: RunBody) -> dict[str, Any]:
    if not body.workflow_id and body.definition is None:
        raise HTTPException(status_code=400, detail="choose a workflow or reviewers")
    return {"workflow_id": body.workflow_id or ctx.orchestrator.ensure_builtin(), "project_id": body.project_id,
            "target": {"paths": body.paths, "text": body.text, "patch_id": body.patch_id}, "budget": body.budget,
            "classification": body.classification, "definition": _definition(body.definition) if body.definition is not None else None}


@router.post("/workflow-runs")
def create_run(body: RunBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.create_run(user.id, title=body.title, instructions=body.instructions, **_wanted(ctx, body))
    except (WorkflowError, privacy.ClassificationError) as exc:
        raise _err(exc) from exc


@router.post("/workflow-runs/check")
def check_run(body: RunBody, request: Request, user: User = Depends(current_user)) -> dict:
    """What would be sent to whom, before anything is sent."""
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.check(user.id, **_wanted(ctx, body))
    except (WorkflowError, privacy.ClassificationError) as exc:
        raise _err(exc) from exc


@router.get("/workflow-runs")
def list_runs(request: Request, project_id: str | None = None, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql = ("SELECT id, workflow_id, project_id, title, status, classification, usage_json, budget_json, error,"
           " created_at, finished_at, (SELECT COUNT(*) FROM review_findings f WHERE f.run_id = workflow_runs.id) AS findings,"
           " (SELECT COUNT(*) FROM review_findings f WHERE f.run_id = workflow_runs.id AND f.status = 'open') AS open,"
           " json_extract(input_json, '$.spans') IS NOT NULL AS joined FROM workflow_runs WHERE owner_id = ?")
    params: list[Any] = [user.id]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    out = []
    for r in ctx.db.query(sql + " ORDER BY created_at DESC LIMIT 200", params):
        d = dict(r)
        d["usage"] = loads(d.pop("usage_json"), {})
        d["budget"] = loads(d.pop("budget_json"), {})
        d["counted"] = bool(d["findings"] or d.pop("joined"))  # a review of an earlier version is only counted when somebody opens it
        d.pop("joined", None)
        out.append(d)
    return out


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.overview(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/workflow-runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.cancel(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc


class OtherReviewer(BaseModel):
    provider_id: str = Field(min_length=1, max_length=100)
    model: str = Field(default="", max_length=200)


class ResumeBody(BaseModel):
    budget: dict[str, Any] | None = None
    without: list[str] = Field(default_factory=list, max_length=10)              # reviewers to go on without
    replace: dict[str, OtherReviewer] = Field(default_factory=dict, max_length=10)  # reviewers that another provider takes over


@router.post("/workflow-runs/{run_id}/resume")
def resume_run(run_id: str, body: ResumeBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.resume(user.id, run_id, body.budget, body.without, {k: v.model_dump() for k, v in body.replace.items()})
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/workflow-runs/{run_id}/again")
def run_again(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.again(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc


class DecisionBody(BaseModel):
    status: str = Field(pattern="^(open|confirmed|rejected|fixed)$")
    note: str = Field(default="", max_length=2000)


@router.put("/workflow-runs/{run_id}/findings/{finding_id}")
def decide_finding(run_id: str, finding_id: str, body: DecisionBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.decide(user.id, run_id, finding_id, body.status, body.note)
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/workflow-runs/{run_id}/report")
def run_report(run_id: str, request: Request, format: str = "markdown", user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    try:
        if format == "json":  # without the material and the raw answers: what was found, by whom, and what became of it
            run = ctx.orchestrator.overview(user.id, run_id)
            keep = ("id", "title", "status", "classification", "created_at", "finished_at", "error", "usage", "budget", "cost", "independence", "joined", "earlier", "again_of")
            return {"format": "airag-review/1", "app_version": __version__, **{k: run.get(k) for k in keep}, "revision": run["input"].get("revision", ""),
                    "files": run["input"].get("files", []), "steps": [{k: st.get(k) for k in ("stage", "reviewer_key", "role", "provider_id", "model", "optional", "status", "error",
                                                                                             "started_at", "finished_at", "info", "findings")} for st in run["steps"]]}
        text = ctx.orchestrator.report(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc
    return PlainTextResponse(text or "(report not available yet)", media_type="text/markdown")


# ---------------------------------------------------------------------------
# Task records (agent handoff)
# ---------------------------------------------------------------------------
class TaskBody(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    project_id: str | None = None
    revision: str = Field(default="", max_length=200)
    planned_changes: str = Field(default="", max_length=20000)
    files: list[str] = Field(default_factory=list, max_length=500)
    work_completed: str = Field(default="", max_length=20000)
    tests_executed: str = Field(default="", max_length=20000)
    remaining_issues: str = Field(default="", max_length=20000)
    next_action: str = Field(default="", max_length=5000)
    last_agent: str = Field(default="", max_length=200)
    status: str = Field(default="open", pattern="^(open|closed|blocked)$")


def _task_out(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["files"] = loads(d.pop("files_json"), [])
    return d


@router.get("/tasks")
def list_tasks(request: Request, project_id: str | None = None, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql, params = "SELECT * FROM task_records WHERE owner_id = ?", [user.id]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    return [_task_out(r) for r in ctx.db.query(sql + " ORDER BY updated_at DESC LIMIT 200", params)]


@router.post("/tasks")
def create_task(body: TaskBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    if body.project_id and not ctx.db.one("SELECT 1 FROM projects WHERE id=? AND owner_id=? AND kind='user'",
                                          (body.project_id, user.id)):
        raise HTTPException(status_code=404, detail="project not found")
    tid = new_id("tr_")
    t = now()
    ctx.db.execute(
        "INSERT INTO task_records(id, owner_id, project_id, objective, revision, planned_changes, files_json,"
        " work_completed, tests_executed, remaining_issues, next_action, last_agent, status, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, user.id, body.project_id, body.objective, body.revision, body.planned_changes, dumps(body.files),
         body.work_completed, body.tests_executed, body.remaining_issues, body.next_action, body.last_agent,
         body.status, t, t))
    return _task_out(ctx.db.one("SELECT * FROM task_records WHERE id=?", (tid,)))


@router.put("/tasks/{task_id}")
def update_task(task_id: str, body: TaskBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    cur = ctx.db.execute(
        "UPDATE task_records SET objective=?, revision=?, planned_changes=?, files_json=?, work_completed=?,"
        " tests_executed=?, remaining_issues=?, next_action=?, last_agent=?, status=?, updated_at=?"
        " WHERE id=? AND owner_id=?",
        (body.objective, body.revision, body.planned_changes, dumps(body.files), body.work_completed,
         body.tests_executed, body.remaining_issues, body.next_action, body.last_agent, body.status, now(), task_id,
         user.id))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="task not found")
    return _task_out(ctx.db.one("SELECT * FROM task_records WHERE id=?", (task_id,)))


@router.get("/tasks/{task_id}/handoff.md")
def task_markdown(task_id: str, request: Request, user: User = Depends(current_user)) -> PlainTextResponse:
    ctx = get_ctx(request)
    r = ctx.db.one("SELECT * FROM task_records WHERE id=? AND owner_id=?", (task_id, user.id))
    if r is None:
        raise HTTPException(status_code=404, detail="task not found")
    return PlainTextResponse(handoff_markdown(_task_out(r)), media_type="text/markdown")
