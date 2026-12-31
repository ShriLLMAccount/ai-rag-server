"""Batch jobs: list, read, download the job file, cancel, import the result file (owner only)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from ..auth.service import User
from ..core.audit import audit
from ..privacy import provider_allows
from ..providers.base import ProviderConfig
from ..workers import batch
from .deps import current_user, get_ctx

router = APIRouter(prefix="/api/batch", tags=["batch"])


def _err(exc: batch.BatchError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/jobs")
def list_jobs(request: Request, user: User = Depends(current_user)) -> list[dict[str, Any]]:
    ctx = get_ctx(request)
    rows = ctx.db.query("SELECT * FROM batch_jobs WHERE owner_id = ? ORDER BY created_at DESC LIMIT 100", (user.id,))
    return [batch.public_view(r) for r in rows]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    try:
        return batch.public_view(batch.get_job(ctx.db, user.id, job_id))
    except batch.BatchError as exc:
        raise _err(exc) from exc


@router.get("/jobs/{job_id}/content")
def job_content(job_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Everything that is in the job file, to read before it is carried anywhere."""
    ctx = get_ctx(request)
    try:
        d = batch.content(ctx.db, user.id, job_id)
    except batch.BatchError as exc:
        raise _err(exc) from exc
    cfg = ctx.providers.get_config(d["provider_id"])
    return {**d, "provider_name": cfg.display_name if cfg else d["provider_id"], "allowed": _may_leave(cfg, d["current_classification"])}


def _may_leave(cfg: ProviderConfig | None, classification: str) -> bool:
    """As the approvals are now: one can have been withdrawn since the job was prepared."""
    return cfg is not None and cfg.enabled and provider_allows(cfg.approved_classifications, cfg.locality, classification)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    try:
        d = batch.cancel(ctx.db, user.id, job_id)
    except batch.BatchError as exc:
        raise _err(exc) from exc
    audit(ctx.db, user.id, "batch_job_cancelled", "batch_job", job_id)
    return d


@router.get("/jobs/{job_id}/file")
def download_job(job_id: str, request: Request, user: User = Depends(current_user)) -> Response:
    """The job file: your prompt and any retrieved context. Contains no credentials."""
    ctx = get_ctx(request)
    try:
        row = batch.get_job(ctx.db, user.id, job_id)
    except batch.BatchError as exc:
        raise _err(exc) from exc
    if row["status"] != "exported" or row["expires_at"] <= batch.now():
        raise HTTPException(status_code=410, detail=f"job is {batch.public_view(row)['status']}")
    # The project can have become stricter since the job was prepared, and downloading is the moment at which the data leaves.
    cls, cfg = batch.current_classification(ctx.db, row), ctx.providers.get_config(row["provider_id"])
    if not _may_leave(cfg, cls):
        audit(ctx.db, user.id, "batch_job_refused", "batch_job", job_id, classification=cls)
        raise HTTPException(status_code=409, detail=f"the data of this job is {cls}, and {row['provider_id']} "
                            + ("no longer exists" if cfg is None else "is disabled" if not cfg.enabled else "is not approved for that"))
    if why := batch.missing(ctx.db, ctx.retrieval, row):
        audit(ctx.db, user.id, "batch_job_refused", "batch_job", job_id, reason="its sources were changed or deleted")
        raise HTTPException(status_code=409, detail=f"{why}. Cancel it and ask the question again")
    audit(ctx.db, user.id, "batch_job_downloaded", "batch_job", job_id, classification=row["classification"])
    return Response(row["job_json"], media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="{job_id}.job.json"', "Cache-Control": "no-store"})


@router.post("/jobs/{job_id}/result")
async def import_result(job_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Import the result file (raw JSON body). The result is untrusted data; it is validated, size-bounded and stored
    as the text of the assistant message. Nothing in it is executed or applied."""
    ctx = get_ctx(request)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > batch.MAX_RESULT_BYTES + 1:
            raise HTTPException(status_code=413, detail="result file is too large")
    try:
        # In a thread: checking a long answer against its sources takes a while.
        res = await asyncio.to_thread(batch.import_result, ctx.db, user.id, job_id, raw)
    except batch.BatchError as exc:
        audit(ctx.db, user.id, "batch_result_rejected", "batch_job", job_id, reason=exc.message[:120])
        raise _err(exc) from exc
    audit(ctx.db, user.id, "batch_result_imported", "batch_job", job_id, chars=res["chars"], other_model=res["other_model"])
    run = await asyncio.to_thread(ctx.agent.notebook_answered, user.id, job_id) if ctx.agent is not None else None
    return {**res, "agent_run_id": run}
