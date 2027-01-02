"""ASGI application factories: the main UI/API app and the separate worker API app."""

from __future__ import annotations

import contextlib
import logging
import os
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__, outcome
from ..core.context import AppContext
from .deps import Told
from .middleware import (
    BodyLimitMiddleware,
    HostAllowlistMiddleware,
    KnownBeforeBodyMiddleware,
    OutcomeMiddleware,
    SecurityHeadersMiddleware,
    cookie,
    effective_allowed_hosts,
)

log = logging.getLogger("airag.app")

WORKER_BODIES = {"/worker-api/v1/register": 256 * 1024, "/worker-api/": 4 * 1024 * 1024}  # the first that fits counts

# What happened to the storage (``outcome.storage_trouble``): status, what is said first, seconds until a repetition makes sense.
_TROUBLE = {
    outcome.FULL: (507, "the server's storage is full", 0),
    outcome.NOT_WRITABLE: (503, "the server's storage cannot be written; the administrator must look at it", 0),
    outcome.BUSY: (503, "the database is busy", 2),
    outcome.DAMAGED: (503, "the database cannot be read; the administrator must look at it", 0),
}
_LAST_BYTES = 1 << 20


def _nothing_free(data_dir: Path) -> bool:
    """SQLite says "disk I/O error" if the disk is so full that it cannot even make room for the index of its write-ahead log."""
    try:
        st = os.statvfs(data_dir)
    except OSError:
        return False
    return st.f_bavail * st.f_frsize < _LAST_BYTES or (st.f_files > 0 and st.f_favail == 0)


def storage_answer(kind: str, noted: outcome.Outcome | None) -> JSONResponse:
    """What is said of a request that the storage has stopped. That nothing was changed is claimed only if nothing was noted, and a repetition is
    recommended only then: otherwise it could do a part of the work twice."""
    status, said, retry = _TROUBLE[kind]
    how = noted.kind() if noted is not None else outcome.UNKNOWN
    content: dict[str, Any] = {"outcome": how}
    if how == outcome.REJECTED:
        then = {outcome.FULL: "Nothing was changed. Free disk space, then repeat this", outcome.BUSY: "Nothing was changed; try again in a moment"}
        said += ". " + then.get(kind, "Nothing was changed")
    elif how == outcome.PARTIAL and noted is not None:
        retry, files = 0, list(dict.fromkeys(noted.files))
        done = [f"{k} {i}" for k, i in noted.made.items()] + files[:5] + ([f"{len(files) - 5} more"] if len(files) > 5 else [])
        said += ". A part of this was done before" + (f" ({'; '.join(done)})" if done else "") + ". Look at what is there before you repeat it: a repetition could do that part twice"
        content |= {"made": noted.made, "files": files[:200]}
    else:
        retry = 0
        said += ". It cannot be said whether this was stored. Look at what is there before you repeat it: otherwise it could be done twice"
    return JSONResponse(status_code=status, content={"detail": said, **content}, headers={"Retry-After": str(retry)} if retry else None)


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

    @app.exception_handler(Told)
    async def _told(request: Request, exc: Told) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, **exc.more})

    @app.exception_handler(OSError)
    @app.exception_handler(sqlite3.Error)
    async def _storage_error(request: Request, exc: Exception) -> JSONResponse:
        kind, noted = outcome.storage_trouble(exc), outcome.current()
        if not kind:
            log.exception("unhandled %s on %s %s", "database error" if isinstance(exc, sqlite3.Error) else "OS error", request.method, request.url.path)
            return JSONResponse(status_code=500, content={"detail": "internal server error"})
        if kind == outcome.NOT_WRITABLE and _nothing_free(app.state.ctx.settings.data_dir):
            kind = outcome.FULL
        log.error("storage: %s (%s) on %s %s; outcome: %s", kind, exc, request.method, request.url.path, noted.kind() if noted else outcome.UNKNOWN)
        return storage_answer(kind, noted)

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

    app.add_middleware(OutcomeMiddleware)
    app.add_middleware(KnownBeforeBodyMiddleware, known=lambda headers: ctx.auth.peek(cookie(headers, ctx.settings.cookie_name)), prefix="/api/")
    if ctx.settings.worker_api_on_main:
        app.add_middleware(KnownBeforeBodyMiddleware, known=ctx.broker.known, prefix="/worker-api/")
    max_body = ctx.settings.max_request_body_mb * 1024 * 1024
    app.add_middleware(BodyLimitMiddleware, max_bytes=max_body,
                       per_path={"/api/auth/": 64 * 1024, **WORKER_BODIES})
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
    app.add_middleware(OutcomeMiddleware)
    app.add_middleware(KnownBeforeBodyMiddleware, known=ctx.broker.known, prefix="/worker-api/")
    app.add_middleware(BodyLimitMiddleware, max_bytes=4 * 1024 * 1024, per_path=WORKER_BODIES)
    app.add_middleware(SecurityHeadersMiddleware, hsts=ctx.settings.require_https_for_workers)
    return app
