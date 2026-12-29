"""A small server with OpenAI's interface for browser tests: prepared answers, made-up vectors, and faults on request.

No model runs here. What it proves is the way through the application, never the quality of an answer.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

FAULTS = {
    "down": (503, {}, "the server is being restarted"),
    "limited": (429, {"Retry-After": "41"}, "too many requests"),
    "key": (401, {}, "invalid api key"),
}


def make_model_server() -> FastAPI:
    app = FastAPI()
    app.state.fault = ""
    app.state.asked = []      # the messages of every chat request
    app.state.embedded = []   # every text that was sent for embedding

    @app.post("/fault/{name}")
    async def fault(name: str) -> dict[str, str]:
        app.state.fault = "" if name == "none" else name
        return {"fault": app.state.fault}

    @app.get("/seen")
    async def seen() -> dict[str, int]:
        return {"asked": len(app.state.asked), "embedded": len(app.state.embedded), "messages": len(app.state.asked[-1]) if app.state.asked else 0}

    def refused() -> JSONResponse | None:
        if app.state.fault not in FAULTS:
            return None
        status, headers, text = FAULTS[app.state.fault]
        return JSONResponse({"error": {"message": text}}, status_code=status, headers=headers)

    @app.get("/v1/models")
    async def models() -> Any:
        return refused() or {"data": [{"id": "small-chat", "context_length": 16384}, {"id": "nomic-embed-text"}]}

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> Any:
        if (r := refused()) is not None:
            return r
        body = await request.json()
        if body.get("model") != "nomic-embed-text":
            return JSONResponse({"error": {"message": "This model does not support embeddings"}}, status_code=501)
        app.state.embedded.extend(body["input"])
        return {"data": [{"index": i, "embedding": [(b + 1) / 256 for b in hashlib.sha256(t.encode()).digest()[:16]]}
                         for i, t in enumerate(body["input"])]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Any:
        if (r := refused()) is not None:
            return r
        body = await request.json()
        app.state.asked.append(body["messages"])
        slow = "slowly" in str(body["messages"][-1]["content"])
        words = ["A ", "ticket ", "for ", "an ", "adult ", "costs ", "12.50 ", "crowns ", "[1]."] * (40 if slow else 1)

        async def events() -> AsyncIterator[str]:
            for w in words:
                yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {"content": w}}]}) + "\n\n"
                await asyncio.sleep(0.05 if slow else 0.002)
            yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": len(words)}}) + "\n\ndata: [DONE]\n\n"

        if not body.get("stream"):
            return {"choices": [{"index": 0, "message": {"role": "assistant", "content": "".join(words)}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": len(words)}}
        return StreamingResponse(events(), media_type="text/event-stream")

    return app
