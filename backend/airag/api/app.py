"""ASGI application factories: the main UI/API app and the separate worker API app."""

from __future__ import annotations

import contextlib
import errno
import logging
import os
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..core.context import AppContext
from .middleware import (
    BodyLimitMiddleware,
    HostAllowlistMiddleware,
    SecurityHeadersMiddleware,
    effective_allowed_hosts,
)

log = logging.getLogger("airag.app")

_FULL = "the server's storage is full; free disk space and retry (nothing was partially saved)"
_NOT_WRITABLE = "the server's storage cannot be written; the administrator must look at it"
_BUSY = "the database is busy; try again in a moment"
_DAMAGED = "the database cannot be read; the administrator must look at it"
# By SQLite's primary result code: status, message, seconds until a repetition makes sense.
_DATABASE = {5: (503, _BUSY, 2), 6: (503, _BUSY, 2), 8: (503, _NOT_WRITABLE, 0), 10: (503, _NOT_WRITABLE, 0), 11: (503, _DAMAGED, 0),
             13: (507, _FULL, 0), 14: (503, _DAMAGED, 0), 26: (503, _DAMAGED, 0)}


def static_dir() -> Path | None:
    env = os.environ.get("AIRAG_STATIC_DIR")
    candidates = [Path(env)] if env else []
    here = Path(__file__).resolve()
    candidates += [here.parents[3] / "frontend" / "static", Path("/app/frontend/static")]
    for c in candidates:
        if (c / "index.html").is_file():
            return c
    return None


def _common(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Do not echo submitted values (could contain secrets); report locations only.
        errs = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()][:20]
        return JSONResponse(status_code=422, content={"detail": errs})

    @app.exception_handler(OSError)
    async def _os_error(request: Request, exc: OSError) -> JSONResponse:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            # Disk full / quota: a clear, retryable condition for the operator, not an anonymous crash.
            log.error("storage full on %s %s", request.method, request.url.path)
            return JSONResponse(status_code=507, content={"detail": _FULL})
        if exc.errno in (errno.EROFS, errno.EIO):
            log.error("storage error (%s) on %s %s", exc.strerror, request.method, request.url.path)
            return JSONResponse(status_code=503, content={"detail": _NOT_WRITABLE})
        log.exception("unhandled OS error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "internal server error"})

    @app.exception_handler(sqlite3.Error)
    async def _database_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        status, detail, retry = _DATABASE.get(getattr(exc, "sqlite_errorcode", 0) & 0xFF, (500, "internal server error", 0))
        if status == 500:
            log.exception("unhandled database error on %s %s", request.method, request.url.path)
        else:
            log.error("database: %s on %s %s", exc, request.method, request.url.path)
        return JSONResponse(status_code=status, content={"detail": detail}, headers={"Retry-After": str(retry)} if retry else None)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "internal server error"})


def create_app(ctx: AppContext, *, manage_lifecycle: bool = True, background: bool = True) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if manage_lifecycle:
            await ctx.startup(background=background)
        yield
        if manage_lifecycle:
            await ctx.shutdown()

    # The OpenAPI schema is not served: it would be reachable without authentication.
    app = FastAPI(title="ai-rag-server", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.ctx = ctx
    _common(app)

    from . import (
        routes_activity,
        routes_admin,
        routes_agent,
        routes_auth,
        routes_batch,
        routes_chat,
        routes_code,
        routes_documents,
        routes_evaluations,
        routes_providers,
        routes_research,
        routes_roadmaps,
        routes_workflows,
    )

    app.include_router(routes_auth.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_providers.router)
    app.include_router(routes_batch.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_code.router)
    app.include_router(routes_documents.router)
    app.include_router(routes_workflows.router)
    app.include_router(routes_roadmaps.router)
    app.include_router(routes_activity.router)
    app.include_router(routes_evaluations.router)
    app.include_router(routes_research.router)
    app.include_router(routes_agent.router)
    if ctx.settings.worker_api_on_main:
        from . import routes_worker

        app.include_router(routes_worker.router)

    sd = static_dir()
    if sd is not None:
        app.mount("/static", StaticFiles(directory=sd), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(sd / "index.html", headers={"Cache-Control": "no-cache"})
    else:
        @app.get("/", include_in_schema=False)
        def index_missing() -> JSONResponse:
            return JSONResponse({"detail": "frontend not found; set AIRAG_STATIC_DIR"}, status_code=503)

    max_body = ctx.settings.max_request_body_mb * 1024 * 1024
    app.add_middleware(BodyLimitMiddleware, max_bytes=max_body,
                       per_path={"/api/auth/": 64 * 1024, "/worker-api/": 4 * 1024 * 1024})
    app.add_middleware(SecurityHeadersMiddleware, hsts=ctx.settings.secure_cookies)
    hosts = effective_allowed_hosts(ctx.settings.allowed_hosts, ctx.settings.public_base_url)
    if hosts is not None:
        app.add_middleware(HostAllowlistMiddleware, allowed=hosts)  # outermost: runs first
    return app


def create_worker_app(ctx: AppContext) -> FastAPI:
    """Worker-only API: no UI, no user endpoints. Bind/expose separately."""
    app = FastAPI(title="ai-rag-server worker API", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.ctx = ctx
    _common(app)
    from . import routes_worker

    app.include_router(routes_worker.router)
    app.add_middleware(BodyLimitMiddleware, max_bytes=4 * 1024 * 1024)
    app.add_middleware(SecurityHeadersMiddleware, hsts=ctx.settings.require_https_for_workers)
    return app
