"""Worker API (separate listener). Used only by inference workers.

Authentication: ``Authorization: Bearer <token>``. Registration uses a
short-lived enrollment token; every other call uses the per-worker token.
Workers can only see and modify jobs leased to them.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..workers.broker import JobConflict, WorkerAuthError, WorkerIdentity
from .deps import get_ctx, request_ip

router = APIRouter(prefix="/worker-api/v1", tags=["worker"])


def _bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="bearer token required")
    return h[7:].strip()


def _check_transport(request: Request) -> None:
    ctx = get_ctx(request)
    if not ctx.settings.require_https_for_workers:
        return
    scheme = request.url.scheme
    if ctx.settings.trusted_proxies and request.headers.get("x-forwarded-proto"):
        scheme = request.headers["x-forwarded-proto"].split(",")[0].strip()
    if scheme != "https":
        raise HTTPException(status_code=403, detail="HTTPS required for worker connections")


def _rate(request: Request, key: str) -> None:
    ctx = get_ctx(request)
    if not ctx.worker_limiter.check_and_hit(key):
        raise HTTPException(status_code=429, detail="rate limit exceeded")


def _auth_guard(request: Request) -> str:
    ctx = get_ctx(request)
    ip = request_ip(request)
    if ctx.worker_auth_limiter.blocked(f"ip:{ip}"):
        raise HTTPException(status_code=429, detail="too many failed worker authentications",
                            headers={"Retry-After": str(ctx.worker_auth_limiter.retry_after(f"ip:{ip}"))})
    return ip


def _worker(request: Request) -> WorkerIdentity:
    _check_transport(request)
    ctx = get_ctx(request)
    ip = _auth_guard(request)
    try:
        w = ctx.broker.authenticate(_bearer(request))
    except (WorkerAuthError, HTTPException) as exc:
        ctx.worker_auth_limiter.hit(f"ip:{ip}")
        raise HTTPException(status_code=401, detail=str(getattr(exc, "detail", exc))) from exc
    _rate(request, f"worker:{w.id}")
    return w


class RegisterBody(BaseModel):
    name: str = Field(default="worker", max_length=100)
    models: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    capabilities: dict[str, Any] = Field(default_factory=dict)


class ClaimBody(BaseModel):
    wait_s: float = Field(default=20, ge=0, le=30)


class EventsBody(BaseModel):
    lease_id: str = Field(min_length=8, max_length=64)
    seq: int = Field(ge=0)
    chunks: list[str] = Field(default_factory=list, max_length=2000)
    usage: dict[str, Any] | None = None


class CompleteBody(EventsBody):
    finish_reason: str = Field(default="stop", max_length=32)


class FailBody(BaseModel):
    lease_id: str = Field(min_length=8, max_length=64)
    error: str = Field(default="worker error", max_length=2000)
    retryable: bool = False


@router.post("/register")
def register(body: RegisterBody, request: Request) -> dict:
    _check_transport(request)
    ctx = get_ctx(request)
    ip = _auth_guard(request)
    _rate(request, f"register:{ip}")
    try:
        wid, token, expires = ctx.broker.register(_bearer(request), name=body.name, models=body.models,
                                                  capabilities=body.capabilities, client_ip=ip)
    except (WorkerAuthError, HTTPException) as exc:
        ctx.worker_auth_limiter.hit(f"ip:{ip}")
        raise HTTPException(status_code=401, detail=str(getattr(exc, "detail", exc))) from exc
    return {"worker_id": wid, "token": token, "expires_at": expires,
            "heartbeat_interval_s": max(5, ctx.settings.worker_heartbeat_timeout_s // 3),
            "lease_s": ctx.settings.worker_lease_s}


@router.post("/heartbeat")
def heartbeat(request: Request) -> dict:
    w = _worker(request)
    return get_ctx(request).broker.heartbeat(w)


@router.post("/deregister")
def deregister(request: Request) -> dict:
    w = _worker(request)
    get_ctx(request).broker.deregister(w)
    return {"ok": True}


@router.post("/jobs/claim")
async def claim(body: ClaimBody, request: Request) -> Any:
    w = _worker(request)
    job = await get_ctx(request).broker.claim(w, body.wait_s)
    if job is None:
        return Response(status_code=204)
    return {"job": job}


def _bounded(body: EventsBody, request: Request) -> None:
    total = sum(len(c) for c in body.chunks)
    if total > get_ctx(request).settings.worker_max_event_bytes:
        raise HTTPException(status_code=413, detail="event payload too large")


@router.post("/jobs/{job_id}/events")
def events(job_id: str, body: EventsBody, request: Request) -> dict:
    w = _worker(request)
    _bounded(body, request)
    try:
        return get_ctx(request).broker.append(w, job_id, body.lease_id, body.seq, body.chunks, body.usage)
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/complete")
def complete(job_id: str, body: CompleteBody, request: Request) -> dict:
    w = _worker(request)
    _bounded(body, request)
    try:
        return get_ctx(request).broker.complete(w, job_id, body.lease_id, body.seq, body.chunks, body.usage,
                                                body.finish_reason)
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/fail")
def fail(job_id: str, body: FailBody, request: Request) -> dict:
    w = _worker(request)
    try:
        return get_ctx(request).broker.fail(w, job_id, body.lease_id, body.error, body.retryable)
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/health")
def worker_api_health() -> dict:
    return {"ok": True}
