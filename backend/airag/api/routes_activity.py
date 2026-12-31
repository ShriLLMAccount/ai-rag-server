"""One list of everything that works, waits, stopped or ended."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from ..auth.service import User
from ..core import activity
from .deps import current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["activity"])


@router.get("/activity")
def listing(
    request: Request,
    project_id: str | None = None,
    kind: Literal["answer", "agent", "review", "index", "command", "patch", "notebook", "backup"] | None = None,
    limit: int = Query(default=40, ge=1, le=200),
    user: User = Depends(current_user),
) -> dict:
    ctx = get_ctx(request)
    if project_id:
        owned_project(ctx, user.id, project_id)
    return {"kinds": activity.KINDS, "entries": activity.entries(ctx, user, project_id=project_id or None, kind=kind, limit=limit)}


@router.get("/activity/waiting")
def waiting(request: Request, user: User = Depends(current_user)) -> dict:
    return activity.waiting(get_ctx(request), user.id)
