"""Specifications with several milestones: divide, follow, correct, hand over. The work itself is done by runs of the agent."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from ..agent.roadmap import MAX_PARTS, RoadmapError
from ..agent.service import MAX_SPEC
from ..auth.service import User
from ..core.redaction import is_secret_path
from ..workspace.service import WorkspaceError
from .deps import current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["specifications"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Text(Strict):
    text: str = Field(min_length=1, max_length=MAX_SPEC)
    title: str = Field(default="", max_length=200)
    starts: list[int] | None = Field(default=None, max_length=MAX_PARTS)  # lines of the headings at which a milestone begins


class PartBody(Strict):
    title: str | None = Field(default=None, max_length=200)
    text: str | None = Field(default=None, max_length=MAX_SPEC)
    status: Literal["open", "done", "skipped"] | None = None
    note: str | None = Field(default=None, max_length=2000)


def _call(fn: Any, *args: Any, **kw: Any) -> Any:
    try:
        return fn(*args, **kw)
    except RoadmapError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


def _files(ctx: Any, project_id: str) -> set[str]:
    try:
        return {f["path"] for f in ctx.workspace.tree(project_id, max_entries=20_000) if f["type"] == "file" and not is_secret_path(f["path"])}
    except WorkspaceError:  # a project without files yet
        return set()


@router.post("/projects/{project_id}/specifications/preview")
def preview(project_id: str, body: Text, request: Request, user: User = Depends(current_user)) -> dict:
    """How the document would be divided, and what is missing or unclear in it. Nothing is stored and no model is asked."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    return _call(ctx.agent.roadmaps.preview, body.text, body.starts, _files(ctx, project_id))


@router.post("/projects/{project_id}/specifications")
def create(project_id: str, body: Text, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    return _call(ctx.agent.roadmaps.create, user.id, project_id, body.title, body.text, body.starts)


@router.get("/specifications")
def listing(request: Request, project_id: str | None = None, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    if project_id:
        owned_project(ctx, user.id, project_id)
    return ctx.agent.roadmaps.list(user.id, project_id)


@router.get("/specifications/{spec_id}")
def one(spec_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.roadmaps.get, user.id, spec_id)


@router.delete("/specifications/{spec_id}")
def delete(spec_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """The runs of the agent stay."""
    _call(get_ctx(request).agent.roadmaps.delete, user.id, spec_id)
    return {"ok": True}


@router.get("/specifications/{spec_id}/report")
def report(spec_id: str, request: Request, user: User = Depends(current_user)) -> PlainTextResponse:
    return PlainTextResponse(_call(get_ctx(request).agent.roadmaps.report, user.id, spec_id), media_type="text/markdown; charset=utf-8")


@router.patch("/specifications/{spec_id}/milestones/{part_id}")
def change(spec_id: str, part_id: str, body: PartBody, request: Request, user: User = Depends(current_user)) -> dict:
    return _call(get_ctx(request).agent.roadmaps.change, user.id, spec_id, part_id, **body.model_dump())


@router.get("/specifications/{spec_id}/milestones/{part_id}/task")
def task(spec_id: str, part_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """The form of a new run for this milestone, filled in. Nothing is started."""
    ctx = get_ctx(request)
    maps = ctx.agent.roadmaps
    m = _call(maps.get, user.id, spec_id)
    project, part = m["project_id"], next((p for p in m["parts"] if p["id"] == part_id), None)
    if part is None:
        raise HTTPException(status_code=404, detail="milestone not found")
    ctx.agent.repo.update(project)
    ranked = [p for p, _, _ in ctx.agent.repo.graph(project).rank(f"{part['title']}\n{part['text']}"[:20_000], 8)]
    return _call(maps.task, user.id, spec_id, part_id, _files(ctx, project), ranked)
