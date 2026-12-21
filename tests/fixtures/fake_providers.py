"""Loopback fake servers speaking the Gemini and Ollama wire formats (synthetic output only).

They exist so the adapters can be exercised over *real sockets*: connection close on cancellation, redirects, header
inspection, slow streams. The wire shapes follow the public API documentation as remembered by the author (see
``tests/fixtures/provider_protocols.py``); they are NOT captures of the real services.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from fixtures import provider_protocols as fx

GOOD_KEY = "synthetic-gemini-key-value"


class Observed:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.disconnects = 0
        self.fail_next: list[tuple[int, Any, dict[str, str]]] = []   # (status, body, headers), consumed in order


def make_fake_gemini(*, words: int = 6, delay_s: float = 0.0, endless: bool = False) -> tuple[FastAPI, Observed]:
    app = FastAPI()
    obs = Observed()

    @app.get("/v1beta/models")
    async def models(request: Request) -> Any:
        obs.requests.append({"path": "/models", "key": request.headers.get("x-goog-api-key")})
        if request.headers.get("x-goog-api-key") != GOOD_KEY:
            return JSONResponse(fx.GEMINI_KEY_INVALID, status_code=400)
        return fx.gemini_models_page()

    @app.post("/v1beta/models/{model}:streamGenerateContent")
    async def stream(model: str, request: Request) -> Any:
        body = await request.json()
        obs.requests.append({"path": f"/models/{model}", "key": request.headers.get("x-goog-api-key"), "body": body,
                             "query": dict(request.query_params)})
        if request.headers.get("x-goog-api-key") != GOOD_KEY:
            return JSONResponse(fx.GEMINI_KEY_INVALID, status_code=400)
        if obs.fail_next:
            status, payload, headers = obs.fail_next.pop(0)
            return JSONResponse(payload, status_code=status, headers=headers)

        async def gen() -> Any:
            # Starlette cancels this generator when the client closes the socket: count an early exit.
            done = False
            try:
                i = 0
                while endless or i < words:
                    yield fx.sse(fx.gemini_chunk(f"w{i} "))
                    i += 1
                    await asyncio.sleep(delay_s)
                yield fx.sse(fx.gemini_chunk("", finish="STOP", usage=fx.GEMINI_USAGE))
                done = True
            finally:
                if not done:
                    obs.disconnects += 1

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/v1beta/models/{model}:batchEmbedContents")
    async def embed(model: str, request: Request) -> Any:
        body = await request.json()
        return {"embeddings": [{"values": [0.5, 0.5]} for _ in body["requests"]]}

    return app, obs


def make_fake_ollama(*, words: int = 6, delay_s: float = 0.0, endless: bool = False) -> tuple[FastAPI, Observed]:
    app = FastAPI()
    obs = Observed()

    @app.get("/api/tags")
    async def tags() -> Any:
        return fx.OLLAMA_TAGS

    @app.post("/api/show")
    async def show() -> Any:
        return fx.OLLAMA_SHOW

    @app.post("/api/chat")
    async def chat(request: Request) -> Any:
        body = await request.json()
        obs.requests.append({"path": "/api/chat", "body": body, "auth": request.headers.get("authorization")})
        if obs.fail_next:
            status, payload, headers = obs.fail_next.pop(0)
            return JSONResponse(payload, status_code=status, headers=headers)

        async def gen() -> Any:
            done = False
            try:
                i = 0
                while endless or i < words:
                    yield fx.ndjson(fx.ollama_chunk(f"w{i} "))
                    i += 1
                    await asyncio.sleep(delay_s)
                yield fx.ndjson(fx.ollama_chunk("", done=True))
                done = True
            finally:
                if not done:
                    obs.disconnects += 1

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    return app, obs


def make_redirector(target: str) -> FastAPI:
    """Answers every request with a 307 to ``target`` (to prove credentials are never forwarded)."""
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def go(path: str, request: Request) -> Any:
        return RedirectResponse(f"{target}/{path}", status_code=307)

    return app


def make_header_recorder() -> tuple[FastAPI, list[dict[str, str]]]:
    app = FastAPI()
    seen: list[dict[str, str]] = []

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def rec(path: str, request: Request) -> Any:
        seen.append(dict(request.headers))
        return JSONResponse(json.loads('{"ok": true}'))

    return app, seen
