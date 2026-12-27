"""Administrative status, health and audit endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from .. import __version__
from ..auth.service import User
from ..core import resources
from ..core.logging import RECENT_ERRORS
from ..db import loads
from ..db.migrate import current_version
from .deps import admin_user, get_ctx

router = APIRouter(tags=["admin"])


@router.get("/healthz")
def healthz(request: Request, response: Response) -> dict:
    """Unauthenticated liveness probe: reveals no data beyond ok/version. 503 when the database cannot be read."""
    ctx = get_ctx(request)
    try:
        ok = ctx.db.readable()
    except Exception:
        ok = False
    if not ok:
        response.status_code = 503
    return {"ok": ok, "version": __version__}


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
    storage = await asyncio.to_thread(resources.storage_usage, ctx.settings.data_dir)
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


@router.get("/api/admin/audit")
def audit_log(request: Request, limit: int = 200, user: User = Depends(admin_user)) -> list[dict]:
    ctx = get_ctx(request)
    rows = ctx.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 1000)),))
    out = []
    for r in rows:
        d = dict(r)
        d["details"] = loads(d.pop("details_json"), {})
        out.append(d)
    return out
