"""Sandbox execution broker.

A small, separately deployed process that is the ONLY component with access
to the Docker socket. It exposes a narrow HTTP API to the application:

* ``POST /v1/run``      – run a validated :class:`RunSpec`, stream NDJSON events
* ``POST /v1/kill/{id}`` – kill a running execution
* ``POST /v1/cleanup``  – remove orphaned sandbox containers
* ``GET  /v1/health``   – Docker + sandbox image availability

Privilege model: the broker is root-equivalent on the host (Docker socket).
It accepts requests only with a shared bearer token, only from the internal
Compose network, re-validates every spec against its own configuration
(limits, image allow-list, network policy) and never runs arbitrary images,
privileged containers, host mounts other than the project workspace, or the
host network. Sandboxed code cannot reach the broker: sandbox containers run
with ``NetworkMode=none`` by default and are never attached to the internal
broker network.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import signal
from collections.abc import AsyncIterator
from typing import Any

# Imported at module level on purpose: with postponed annotations FastAPI resolves parameter
# annotations from module globals, so a function-local import would turn `request: Request`
# into a required query parameter.
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..config import Settings
from .backends import DockerSandbox
from .spec import RunSpec, SpecError, validate_spec

log = logging.getLogger("airag.broker")


def create_broker_app(settings: Settings, sandbox: DockerSandbox, token: str) -> FastAPI:
    if len(token) < 32:
        raise SystemExit("broker token must be at least 32 characters")
    app = FastAPI(title="airag sandbox broker", docs_url=None, redoc_url=None, openapi_url=None)

    def auth(request: Request) -> None:
        h = request.headers.get("authorization", "")
        if not h.startswith("Bearer ") or not secrets.compare_digest(h[7:].encode(), token.encode()):
            raise HTTPException(status_code=401, detail="unauthorized")

    @app.get("/v1/health")
    async def health(request: Request) -> dict[str, Any]:
        auth(request)
        docker_ok = await sandbox.engine.ping()
        image_ok = docker_ok and await sandbox.engine.image_exists(settings.sandbox.image)
        return {"docker": docker_ok, "image": image_ok, "ready": docker_ok and image_ok,
                "image_name": settings.sandbox.image}

    @app.post("/v1/run")
    async def run(request: Request) -> StreamingResponse:
        auth(request)
        try:
            raw = await request.json()
            spec = RunSpec(**{k: raw[k] for k in RunSpec.__dataclass_fields__ if k in raw})
            # The broker's own settings are authoritative for limits and image.
            spec.timeout_s = min(spec.timeout_s, settings.sandbox.max_timeout_s)
            spec.memory_mb = min(spec.memory_mb, settings.sandbox.max_memory_mb)
            spec.cpus = min(spec.cpus, settings.sandbox.max_cpus)
            spec.max_output_bytes = min(spec.max_output_bytes, settings.sandbox.max_output_bytes)
            validate_spec(spec, settings.sandbox)
        except (SpecError, TypeError, KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"invalid spec: {exc}") from exc

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for ev in sandbox.run(spec):
                    yield (json.dumps(ev) + "\n").encode()
            except (SpecError, Exception) as exc:
                log.warning("execution failed: %s", type(exc).__name__)
                yield (json.dumps({"type": "exit", "status": "failed", "exit_code": None,
                                   "error": f"{type(exc).__name__}: {str(exc)[:300]}"}) + "\n").encode()

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.post("/v1/kill/{execution_id}")
    async def kill(execution_id: str, request: Request) -> dict[str, bool]:
        auth(request)
        if not execution_id.startswith("x_") or len(execution_id) != 34:
            raise HTTPException(status_code=400, detail="invalid id")
        await sandbox.kill(execution_id)
        return {"ok": True}

    @app.post("/v1/cleanup")
    async def cleanup(request: Request) -> dict[str, int]:
        auth(request)
        return {"removed": await sandbox.cleanup_orphans()}

    return app


def run_broker(settings: Settings, host: str, port: int) -> int:
    import asyncio

    import uvicorn

    token = os.environ.get(settings.sandbox.broker_token_env, "")
    sandbox = DockerSandbox(settings.sandbox, str(settings.workspaces_dir))
    app = create_broker_app(settings, sandbox, token)

    class Server(uvicorn.Server):
        """At the signal to stop, the commands end first: the web server waits for their output."""

        def handle_exit(self, sig: int, frame: Any) -> None:
            super().handle_exit(sig, frame)
            loop.call_soon_threadsafe(lambda: stopping.append(loop.create_task(sandbox.stop_all())))

    stopping: list[asyncio.Task[None]] = []
    loop: asyncio.AbstractEventLoop

    async def main() -> None:
        nonlocal loop
        loop = asyncio.get_running_loop()
        removed = await sandbox.cleanup_orphans()
        if removed:
            log.warning("removed %d orphaned sandbox container(s)", removed)
        server = Server(uvicorn.Config(app, host=host, port=port, log_config=None, server_header=False, timeout_graceful_shutdown=10))
        # When it has stopped, the web server sends itself the signal once more, which would end the process before the last
        # containers are removed.
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: None)
        await server.serve()
        await sandbox.aclose()

    asyncio.run(main())
    return 0
