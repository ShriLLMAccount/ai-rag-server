"""Coding agent endpoints: runs, decisions, repository map, text search and project memory."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from ..agent import memory as mem
from ..agent import spec as specs
from ..agent.repomap import search_text
from ..agent.service import MAX_REQUEST, MAX_SPEC, AgentError
from ..agent.workcopy import SKIP_DIRS
from ..auth.service import User
from ..core.redaction import is_secret_path
from ..workspace import safefs
from ..workspace.service import WorkspaceError
from .deps import current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["agent"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _err(exc: Any) -> HTTPException:
    return HTTPException(status_code=getattr(exc, "status", 400), detail=getattr(exc, "message", str(exc)))


@router.get("/agent/config")
def config(request: Request, user: User = Depends(current_user)) -> dict:
    return get_ctx(request).agent.config()


@router.get("/agent/waiting")
def waiting(request: Request, user: User = Depends(current_user)) -> dict:
    return {"waiting": get_ctx(request).agent.waiting(user.id)}


class SpecBody(Strict):
    text: str = Field(max_length=MAX_SPEC)


@router.post("/agent/spec-preview")
def spec_preview(body: SpecBody, request: Request, user: User = Depends(current_user)) -> dict:
    """What the application reads out of a specification. Nothing is stored and no model is asked."""
    return specs.parse(body.text).to_dict()


# ---- runs -----------------------------------------------------------------------------------------------------------
class RoleModel(Strict):
    provider_id: str = Field(default="", max_length=64)
    model: str | None = Field(default=None, max_length=200)


class ReviewBody(Strict):
    enabled: bool = False
    reviewers: list[RoleModel] = Field(default_factory=list, max_length=4)


Item = str


class RunBody(Strict):
    request: str = Field(default="", max_length=MAX_REQUEST)
    title: str = Field(default="", max_length=200)
    kind: str = Field(default="feature", max_length=20)
    spec: str = Field(default="", max_length=MAX_SPEC)
    criteria: list[Item] = Field(default_factory=list, max_length=100)
    restrictions: list[Item] = Field(default_factory=list, max_length=100)
    files: list[str] = Field(default_factory=list, max_length=200)
    allowed_paths: list[str] = Field(default_factory=list, max_length=200)
    protected_paths: list[str] = Field(default_factory=list, max_length=200)
    test_command: str = Field(default="", max_length=2000)
    roles: dict[str, RoleModel] = Field(default_factory=dict, max_length=10)
    budget: dict[str, int | None] = Field(default_factory=dict, max_length=30)
    edit_format: Literal["auto", "whole", "blocks"] = "auto"
    skip_planning: bool = False
    add_tests: bool = True
    review: ReviewBody = Field(default_factory=ReviewBody)
    strategy: Literal["auto", "quick", "standard", "thorough"] = "auto"
    plan: Literal["auto", "always", "never"] = "auto"
    acceptance_tests: Literal["auto", "always", "never"] = "auto"
    part_id: str = Field(default="", max_length=64)  # the milestone of a specification that the run carries out
    key: str = Field(default="", max_length=64)  # the same key again returns the run that exists already


@router.post("/projects/{project_id}/agent/runs")
def create_run(project_id: str, body: RunBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    project = owned_project(ctx, user.id, project_id)
    try:
        return ctx.agent.create(user.id, project, **body.model_dump())
    except AgentError as exc:
        raise _err(exc) from exc


@router.get("/agent/runs")
def list_runs(
    request: Request,
    project_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=1_000_000_000),
    user: User = Depends(current_user),
) -> list[dict]:
    ctx = get_ctx(request)
    if project_id:
        owned_project(ctx, user.id, project_id)
    return ctx.agent.list_runs(user.id, project_id, limit=limit, offset=offset)


def _call(fn: Any, *args: Any, **kw: Any) -> Any:
    try:
        return fn(*args, **kw)
    except AgentError as exc:
        raise _err(exc) from exc


@router.get("/agent/runs/{run_id}")
def get_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.get, user.id, run_id)


@router.get("/agent/runs/{run_id}/state")
def run_state(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """The few numbers a page asks for again and again while a run works."""
    return _call(get_ctx(request).agent.brief, user.id, run_id)


@router.get("/agent/runs/{run_id}/events")
def run_events(
    run_id: str, request: Request, after: int = 0, before: int = 0, user: User = Depends(current_user)
) -> list[dict]:
    return _call(get_ctx(request).agent.events, user.id, run_id, after, before=before)


@router.get("/agent/runs/{run_id}/steps")
def run_steps(run_id: str, request: Request, user: User = Depends(current_user)) -> list[dict]:
    return _call(get_ctx(request).agent.steps, user.id, run_id)


@router.get("/agent/runs/{run_id}/steps/{step_id}")
def run_step(run_id: str, step_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.step, user.id, run_id, step_id)


@router.get("/agent/runs/{run_id}/diff")
def run_diff(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.diff, user.id, run_id)


@router.get("/agent/runs/{run_id}/proposed-file")
def proposed_file(run_id: str, path: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.proposed_text, user.id, run_id, path)


@router.get("/agent/runs/{run_id}/output")
def run_output(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.output, user.id, run_id)


@router.get("/agent/runs/{run_id}/spec")
def run_spec(run_id: str, request: Request, user: User = Depends(current_user)) -> PlainTextResponse:
    """The imported specification, exactly as it was given."""
    return PlainTextResponse(_call(get_ctx(request).agent.row, user.id, run_id)["spec_text"])


@router.get("/agent/runs/{run_id}/report")
def run_report(run_id: str, request: Request, user: User = Depends(current_user)) -> PlainTextResponse:
    text = _call(get_ctx(request).agent.report, user.id, run_id)
    return PlainTextResponse(
        text, media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{run_id}.md"'}
    )


class PlanStep(Strict):
    title: str = Field(max_length=200)
    description: str = Field(default="", max_length=6000)
    kind: Literal["code", "tests", "docs", "acceptance"] = "code"
    files: list[str] = Field(default_factory=list, max_length=50)
    covers: list[str] = Field(default_factory=list, max_length=300)
    depends_on: list[int] = Field(default_factory=list, max_length=20)


class DecisionBody(Strict):
    approval_id: str = Field(max_length=64)
    digest: str = Field(max_length=64)
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=4000)
    # plan
    steps: list[PlanStep] | None = Field(default=None, max_length=20)
    criteria: list[Item] | None = Field(default=None, max_length=100)
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    ignore_questions: bool = False
    strategy: Literal["auto", "quick", "standard", "thorough"] | None = None  # when rejecting: plan again like this
    run_baseline: bool = False
    # patch and execution
    command: str | None = Field(default=None, max_length=2000)
    run_tests: bool = False  # when rejecting the final result: only run the tests again
    acknowledge: bool = False
    leave_out: bool = False  # go on without the tests from the task
    paths: list[str] | None = Field(default=None, max_length=200)
    edits: dict[str, str] = Field(default_factory=dict, max_length=20)
    # final
    criteria_met: list[str] = Field(default_factory=list, max_length=200)
    propose_only: bool = False


@router.post("/agent/runs/{run_id}/decision")
def decide(run_id: str, body: DecisionBody, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.decide, user.id, run_id, **body.model_dump())


class RequirementBody(Strict):
    text: str = Field(min_length=1, max_length=4000)
    type: str = Field(default="functional", max_length=20)
    priority: str = Field(default="must", max_length=20)


class RequirementPatch(Strict):
    text: str | None = Field(default=None, max_length=4000)
    type: str | None = Field(default=None, max_length=20)
    priority: str | None = Field(default=None, max_length=20)
    answer: str | None = Field(default=None, max_length=4000)
    decision: Literal["", "confirmed", "waived", "not_applicable"] | None = None
    decision_note: str | None = Field(default=None, max_length=1000)
    rev: int | None = Field(default=None, ge=1)  # the wording that the person saw
    content: str | None = Field(default=None, max_length=64)  # the files that the person saw; needed to confirm something


class TestName(Strict):
    path: str = Field(min_length=1, max_length=400)
    name: str = Field(min_length=1, max_length=200)


@router.post("/agent/runs/{run_id}/requirements")
def add_requirement(run_id: str, body: RequirementBody, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.add_requirement, user.id, run_id, **body.model_dump())


@router.patch("/agent/runs/{run_id}/requirements/{key}")
def change_requirement(
    run_id: str, key: str, body: RequirementPatch, request: Request, user: User = Depends(current_user)
) -> dict:
    return _call(get_ctx(request).agent.change_requirement, user.id, run_id, key, **body.model_dump(exclude_none=True))


@router.post("/agent/runs/{run_id}/requirements/{key}/test")
def name_test(run_id: str, key: str, body: TestName, request: Request, user: User = Depends(current_user)) -> dict:
    """Say which existing test shows a requirement."""
    return _call(get_ctx(request).agent.name_test, user.id, run_id, key, **body.model_dump())


class PauseBody(Strict):
    immediately: bool = False


@router.post("/agent/runs/{run_id}/pause")
def pause(run_id: str, body: PauseBody, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.pause, user.id, run_id, immediately=body.immediately)


class ResumeBody(Strict):
    action: Literal["continue", "accept", "skip"] = "continue"
    budget: dict[str, int | None] = Field(default_factory=dict, max_length=30)
    roles: dict[str, RoleModel] = Field(default_factory=dict, max_length=10)
    note: str = Field(default="", max_length=4000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)


@router.post("/agent/runs/{run_id}/resume")
def resume(run_id: str, body: ResumeBody, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.resume, user.id, run_id, **body.model_dump())


@router.post("/agent/runs/{run_id}/cancel")
def cancel(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.cancel, user.id, run_id)


@router.post("/agent/runs/{run_id}/take-over")
def take_over(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.take_over, user.id, run_id)


@router.delete("/agent/runs/{run_id}")
def delete_run(run_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    _call(get_ctx(request).agent.delete, user.id, run_id)
    return {"ok": True}


# ---- repository map and search ---------------------------------------------------------------------------------------
@router.get("/projects/{project_id}/map")
def repo_map(project_id: str, request: Request, refresh: bool = True, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    stats = ctx.agent.repo.update(project_id) if refresh else {}
    return {"files": ctx.agent.repo.files(project_id), "update": stats}


@router.get("/projects/{project_id}/map/file")
def map_file(project_id: str, path: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Definitions in a file, what it imports, what imports it, and its tests."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    graph = ctx.agent.repo.graph(project_id)
    if path not in graph.role:
        raise HTTPException(status_code=404, detail="file is not in the repository map")
    return {
        "symbols": ctx.agent.repo.symbols(project_id, path),
        "imports": sorted(graph.imports[path]),
        "imported_by": sorted(graph.imported_by.get(path, ())),
        "tests": graph.tests_for(path),
    }


@router.get("/projects/{project_id}/map/symbol")
def map_symbol(
    project_id: str, request: Request, name: str = Query(min_length=1, max_length=200), user: User = Depends(current_user)
) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    return {"defined": ctx.agent.repo.find_symbol(project_id, name), "used": ctx.agent.repo.references(project_id, name)}


@router.get("/projects/{project_id}/find")
def find_text(
    project_id: str,
    request: Request,
    q: str = Query(min_length=1, max_length=400),
    path: str = Query(default="", max_length=1024),
    user: User = Depends(current_user),
) -> dict:
    """Plain text search in the files of a project, without an index."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    try:
        root = ctx.workspace.ensure(project_id)
        base = path.strip("/")
        names = [
            rel
            for rel, typ, _ in safefs.walk(root, max_entries=100_000, skip_dirs=SKIP_DIRS)
            if typ == "file" and not is_secret_path(rel) and (not base or rel == base or rel.startswith(base + "/"))
        ]
        hits, more = search_text(ctx.workspace, project_id, sorted(names), q, limit=200)
    except (WorkspaceError, safefs.PathError) as exc:
        raise _err(exc) from exc
    return {"hits": hits, "more": more}


# ---- memory ------------------------------------------------------------------------------------------------------------
class MemoryBody(Strict):
    kind: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=mem.MAX_TEXT)


class MemoryPatch(Strict):
    text: str | None = Field(default=None, max_length=mem.MAX_TEXT)
    status: Literal["active", "retired"] | None = None
    confirm: bool = False


@router.get("/projects/{project_id}/memory")
def list_memory(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    ctx.agent.briefing.refresh_memory(project_id)
    return {
        "items": ctx.agent.memory.list(project_id, include_retired=True),
        "kinds": mem.KINDS,
        "provenance": mem.PROVENANCE,
        "trusted": mem.TRUSTED,
    }


@router.post("/projects/{project_id}/memory")
def add_memory(project_id: str, body: MemoryBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    try:
        return ctx.agent.memory.add(project_id, body.kind, body.text, "user", created_by=user.id)
    except mem.MemoryStoreError as exc:
        raise _err(exc) from exc


@router.patch("/projects/{project_id}/memory/{entry_id}")
def edit_memory(
    project_id: str, entry_id: str, body: MemoryPatch, request: Request, user: User = Depends(current_user)
) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    try:
        return ctx.agent.memory.update(project_id, entry_id, **body.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="entry not found") from exc
    except mem.MemoryStoreError as exc:
        raise _err(exc) from exc


@router.delete("/projects/{project_id}/memory/{entry_id}")
def delete_memory(project_id: str, entry_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    try:
        ctx.agent.memory.delete(project_id, entry_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="entry not found") from exc
    return {"ok": True}
