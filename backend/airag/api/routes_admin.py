"""Administrative status, health and audit endpoints."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import __version__
from ..auth.service import User
from ..core import embedding, resources, start
from ..core.audit import audit
from ..core.context import AppContext
from ..core.logging import RECENT_ERRORS
from ..db import loads
from ..db.migrate import current_version
from ..ops import overview
from ..retrieval import reranking
from ..retrieval.embeddings import Embedder, ProviderEmbedder
from .deps import admin_user, get_ctx

router = APIRouter(tags=["admin"])


# Three questions, all without sign-in and each with an answer within a bounded time. None of them writes to the database or waits for whoever does.
@router.get("/livez")
async def livez() -> dict:
    """Does the process answer at all? Says nothing about the storage: restarting the application mends no full disk."""
    return {"alive": True}


@router.get("/healthz")
async def healthz(request: Request, response: Response) -> dict:
    """Can the database be read? 503 if not. Container and service supervision ask here. Reveals nothing beyond ok/version."""
    ok = await get_ctx(request).health.database() == "ok"
    if not ok:
        response.status_code = 503
    return {"ok": ok, "version": __version__}


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict:
    """Can work be done, that is, can something be stored? 503 with the reason if not. For monitoring: with a full disk the application still answers
    and shows what there is (``/healthz`` is 200), but changes are refused, and a person has to make room."""
    health = get_ctx(request).health
    database, storage = await asyncio.gather(health.database(), health.storage())
    ready = database == "ok" and storage in ("ok", "low")
    if not ready:
        response.status_code = 503
    return {"ready": ready, "database": database, "storage": storage}


@router.get("/api/admin/status")
async def status(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    db = ctx.db
    providers = []
    for cfg in ctx.providers.list_configs():
        a = ctx.providers.avail(cfg.id)
        u = ctx.providers.usage_today(cfg.id)
        avg = (u.get("total_latency_ms", 0) / u["requests"]) if u.get("requests") else None
        providers.append({"id": cfg.id, "kind": cfg.kind, "enabled": cfg.enabled, "locality": cfg.locality,
                          "approved": cfg.approved_classifications, "availability": a.to_dict(),
                          "usage_today": u, "avg_latency_ms": round(avg, 1) if avg else None})
    jobs = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM inference_jobs GROUP BY status")}
    execs = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM executions GROUP BY status")}
    runs = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM workflow_runs GROUP BY status")}
    workers = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM workers GROUP BY status")}
    indexing = [dict(r) for r in db.query(
        "SELECT i.project_id, p.name, i.status, i.version, i.last_indexed_at, i.error, i.progress_json"
        " FROM index_state i JOIN projects p ON p.id = i.project_id ORDER BY i.last_indexed_at DESC LIMIT 50")]
    for i in indexing:
        i["progress"] = loads(i.pop("progress_json"), {})
    storage = await asyncio.to_thread(ctx.operations.storage)
    return {
        "version": __version__,
        "schema_version": current_version(db),
        "process": {**resources.process_memory(), **resources.process_cpu()},
        "system": {**resources.system_memory(), "loadavg": resources.load_average(), "cpus": __import__("os").cpu_count()},
        "storage": storage,
        "providers": providers,
        "workers": workers,
        "inference_jobs": jobs,
        "executions": execs,
        "workflow_runs": runs,
        "active_generations": len(ctx.generations.active()),
        "indexing": indexing,
        "sandbox": {"backend": ctx.settings.sandbox.backend,
                    "available": bool(ctx.sandbox and await ctx.sandbox.available())} if ctx.sandbox else None,
        "recent_errors": list(RECENT_ERRORS.records)[-50:],
        "counts": {
            "users": db.scalar("SELECT COUNT(*) FROM users"),
            "projects": db.scalar("SELECT COUNT(*) FROM projects WHERE kind = 'user'"),
            "conversations": db.scalar("SELECT COUNT(*) FROM conversations"),
            "messages": db.scalar("SELECT COUNT(*) FROM messages"),
            "documents": db.scalar("SELECT COUNT(*) FROM documents"),
            "chunks": db.scalar("SELECT COUNT(*) FROM chunks"),
        },
    }


@router.post("/api/admin/demonstration")
def demonstration(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """The simulated provider answers the questions of the sample project with prepared, labelled answers from now on. No model, no network, no costs."""
    ctx = get_ctx(request)
    try:
        changed = start.demonstrate(ctx)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if changed:
        audit(ctx.db, user.id, "demonstration_on", "provider", start.DEMO)
    return {"provider_id": start.DEMO, "changed": changed}


@router.get("/api/admin/operations")
def operations(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """State of the installation: resources, storage, backups, checks, what waits for a person."""
    return overview.overview(get_ctx(request))


@router.post("/api/admin/backups", status_code=202)
def make_backup(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    try:
        job = ctx.operations.make_backup()
    except overview.Busy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit(ctx.db, user.id, "backup_started", "backup")
    return job


@router.post("/api/admin/backups/{name}/verify", status_code=202)
def check_backup(name: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    try:
        return ctx.operations.check_backup(name)
    except KeyError:
        raise HTTPException(status_code=404, detail="there is no backup with this name") from None
    except overview.Busy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/admin/audit")
def audit_log(request: Request, limit: int = 200, user: User = Depends(admin_user)) -> list[dict]:
    ctx = get_ctx(request)
    rows = ctx.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 1000)),))
    names = {u["id"]: u["username"] for u in ctx.db.query("SELECT id, username FROM users")}
    out = []
    for r in rows:
        d = dict(r)
        d["details"] = loads(d.pop("details_json"), {})
        d["actor_name"] = names.get(d["actor"], "")  # empty: the application itself, or somebody who was deleted
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# The optional second look at the order of passages
# ---------------------------------------------------------------------------
class RerankBody(BaseModel):
    kind: Literal["none", "words", "provider"]
    provider: str = Field(default="", max_length=64)
    model: str = Field(default="", max_length=200)
    passages: int = Field(default=12, ge=2, le=40)
    max_chars: int = Field(default=2000, ge=200, le=20_000)
    timeout_s: float = Field(default=20.0, ge=1, le=120)


def _rerank_choice(ctx: AppContext, body: RerankBody) -> reranking.RerankChoice:
    choice = reranking.RerankChoice(**body.model_dump())
    if why := choice.problem():
        raise HTTPException(status_code=400, detail=why)
    if choice.kind == "provider":
        cfg = ctx.providers.get_config(choice.provider)
        if cfg is None:
            raise HTTPException(status_code=404, detail="provider not found")
        if cfg.locality != "local":
            raise HTTPException(status_code=400, detail="passages are only ordered by a model on this computer: they would go to one more place with every question")
    return choice


def _rerank_view(ctx: AppContext) -> dict[str, Any]:
    r = ctx.retrieval.reranker
    return {"choice": asdict(reranking.chosen(ctx.db)), "name": r.name if r else "", "problem": r.unusable() if isinstance(r, reranking.ProviderReranker) else "",
            "providers": [{"id": c.id, "name": c.display_name or c.id} for c in ctx.providers.list_configs(include_disabled=False)
                          if c.locality == "local" and c.kind == "openai_compatible"]}


@router.get("/api/admin/reranking")
def get_reranking(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    return _rerank_view(get_ctx(request))


@router.post("/api/admin/reranking/preview")
async def try_reranking(body: RerankBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Three invented sentences go to the model. Changes nothing."""
    ctx = get_ctx(request)
    new = reranking.build(_rerank_choice(ctx, body), ctx.providers)
    test = await reranking.try_out(new) if new else {"ok": True, "ms": 0, "scores": []}
    audit(ctx.db, user.id, "reranking_tried", "provider", body.provider, model=body.model, ok=test["ok"])
    return test


@router.put("/api/admin/reranking")
async def put_reranking(body: RerankBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    choice = _rerank_choice(ctx, body)
    new = reranking.build(choice, ctx.providers)
    if new is not None and not (test := await reranking.try_out(new))["ok"]:
        raise HTTPException(status_code=409, detail=f"Nothing was changed, because the model could not be used: {test['error']}")
    reranking.store(ctx.db, choice)
    ctx.retrieval.reranker = new
    audit(ctx.db, user.id, "reranking_changed", "provider", choice.provider, kind=choice.kind, model=choice.model)
    return _rerank_view(ctx)


# ---------------------------------------------------------------------------
# The embedding model
# ---------------------------------------------------------------------------
class EmbeddingBody(BaseModel):
    kind: Literal["hash", "provider", "none"]
    provider: str = Field(default="", max_length=64)
    model: str = Field(default="", max_length=200)
    revision: str = Field(default="", max_length=200)
    doc_prefix: str = Field(default="", max_length=200)
    query_prefix: str = Field(default="", max_length=200)
    dim: int = Field(default=0, ge=0, le=100_000)
    max_chars: int = Field(default=6000, ge=200, le=100_000)


def _embedding_view(ctx: AppContext) -> dict[str, Any]:
    chosen = embedding.chosen(ctx.db)
    active = ctx.retrieval.embedder
    where = active.destination() if isinstance(active, ProviderEmbedder) else {}
    return {"source": "interface" if chosen else "configuration file",
            "choice": asdict(chosen or embedding.configured(ctx.settings.retrieval)),
            "configured": asdict(embedding.configured(ctx.settings.retrieval)),
            "destination": {k: v for k, v in where.items() if k != "address"},
            "problem": active.unusable() if isinstance(active, ProviderEmbedder) else ""}


async def _embedder_of(ctx: AppContext, body: EmbeddingBody) -> tuple[embedding.EmbeddingChoice, Embedder | None]:
    choice = embedding.EmbeddingChoice(**body.model_dump())
    if why := choice.problem():
        raise HTTPException(status_code=400, detail=why)
    if choice.kind == "provider" and ctx.providers.get_config(choice.provider) is None:
        raise HTTPException(status_code=404, detail="provider not found")
    return choice, embedding.build(choice, ctx.providers, ctx.settings.retrieval)


@router.get("/api/admin/embedding")
def get_embedding(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    return _embedding_view(get_ctx(request))


@router.post("/api/admin/embedding/preview")
async def preview_embedding(body: EmbeddingBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Try the model with sentences of our own and say what choosing it would mean. Changes nothing."""
    ctx = get_ctx(request)
    choice, new = await _embedder_of(ctx, body)
    if new is None:
        return {"test": None, "impact": {"to_embed": [], "ready": 0}, "destination": {}, "outside": False}
    test = await embedding.try_out(new) if choice.kind == "provider" else None
    where = new.destination() if isinstance(new, ProviderEmbedder) else {}
    if test:
        audit(ctx.db, user.id, "embedding_tried", "provider", choice.provider, model=choice.model, ok=test["ok"])
    return {"test": test, "impact": await asyncio.to_thread(ctx.retrieval.impact, new), "outside": bool(where.get("address")),
            "destination": {k: v for k, v in where.items() if k != "address"}}


@router.put("/api/admin/embedding")
async def put_embedding(body: EmbeddingBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Use this embedder from now on. No document is sent anywhere by this: that happens when a project is indexed."""
    ctx = get_ctx(request)
    choice, new = await _embedder_of(ctx, body)
    if choice.kind == "provider" and new is not None:
        test = await embedding.try_out(new)
        if not test["ok"]:
            raise HTTPException(status_code=409, detail=f"Nothing was changed, because the model could not be used: {test['error']}")
    embedding.store(ctx.db, choice)
    ctx.retrieval.embedder = new
    ctx.retrieval.settle_consent()
    audit(ctx.db, user.id, "embedding_changed", "provider", choice.provider, kind=choice.kind, model=choice.model)
    return _embedding_view(ctx)


@router.delete("/api/admin/embedding")
def reset_embedding(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Back to the configuration file."""
    ctx = get_ctx(request)
    embedding.store(ctx.db, None)
    ctx.retrieval.embedder = embedding.build(embedding.configured(ctx.settings.retrieval), ctx.providers, ctx.settings.retrieval)
    ctx.retrieval.settle_consent()
    audit(ctx.db, user.id, "embedding_changed", "provider", "", kind="configuration file", model="")
    return _embedding_view(ctx)
