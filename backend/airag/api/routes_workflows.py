"""Workflow (multi-model review) and agent-handoff task record endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..auth.service import User
from ..db import dumps, loads, new_id, now
from ..orchestration.runner import WorkflowError, handoff_markdown, validate_definition
from .deps import current_user, get_ctx

router = APIRouter(prefix="/api", tags=["workflows"])


def _err(exc: WorkflowError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/workflows")
def list_workflows(request: Request, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    ctx.orchestrator.ensure_builtin()
    rows = ctx.db.query("SELECT * FROM workflows WHERE owner_id = ? OR builtin = 1 ORDER BY builtin DESC, name",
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


@router.post("/workflows")
def create_workflow(body: WorkflowBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        d = validate_definition(body.definition)
    except (WorkflowError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(getattr(exc, "message", exc))) from exc
    wid = new_id("wf_")
    t = now()
    ctx.db.execute("INSERT INTO workflows(id, owner_id, name, description, definition_json, builtin, created_at,"
                   " updated_at) VALUES (?,?,?,?,?,0,?,?)", (wid, user.id, body.name, body.description, dumps(d), t, t))
    return {"id": wid, "name": body.name, "definition": d}


class RunBody(BaseModel):
    workflow_id: str
    project_id: str | None = None
    title: str = Field(default="Review", max_length=200)
    paths: list[str] = Field(default_factory=list, max_length=200)
    text: str = Field(default="", max_length=2_000_000)
    patch_id: str | None = None
    instructions: str = Field(default="", max_length=5000)
    budget: dict[str, Any] | None = None
    classification: str | None = None


@router.post("/workflow-runs")
def create_run(body: RunBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.create_run(
            user.id, body.workflow_id, project_id=body.project_id, title=body.title,
            target={"paths": body.paths, "text": body.text, "patch_id": body.patch_id},
            instructions=body.instructions, budget=body.budget, classification=body.classification)
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/workflow-runs")
def list_runs(request: Request, project_id: str | None = None, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql = ("SELECT id, workflow_id, project_id, title, status, classification, usage_json, budget_json, error,"
           " created_at, finished_at FROM workflow_runs WHERE owner_id = ?")
    params: list[Any] = [user.id]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    out = []
    for r in ctx.db.query(sql + " ORDER BY created_at DESC LIMIT 200", params):
        d = dict(r)
        d["usage"] = loads(d.pop("usage_json"), {})
        d["budget"] = loads(d.pop("budget_json"), {})
        out.append(d)
    return out


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.get_run(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/workflow-runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.cancel(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc


class ResumeBody(BaseModel):
    budget: dict[str, Any] | None = None


@router.post("/workflow-runs/{run_id}/resume")
def resume_run(run_id: str, body: ResumeBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        return ctx.orchestrator.resume(user.id, run_id, body.budget)
    except WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/workflow-runs/{run_id}/report")
def run_report(run_id: str, request: Request, user: User = Depends(current_user)) -> PlainTextResponse:
    ctx = get_ctx(request)
    try:
        run = ctx.orchestrator.get_run(user.id, run_id)
    except WorkflowError as exc:
        raise _err(exc) from exc
    return PlainTextResponse(run.get("final_report") or "(report not available yet)", media_type="text/markdown")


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
