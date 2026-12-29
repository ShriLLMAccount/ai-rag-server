"""A tiny fake OpenAI-compatible inference server for worker tests (synthetic output only)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse


def make_fake_inference(model: str = "fake-coder", *, delay_s: float = 0.0, fail: bool = False,
                        tokens: int = 12, hold_after: int | None = None) -> FastAPI:
    """``hold_after``: later answers begin and do not end, so that a test can interrupt one at a known point."""
    app = FastAPI()
    app.state.requests = []

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {"object": "list", "data": [{"id": model, "object": "model"}]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Any:
        body = await request.json()
        app.state.requests.append(body)
        if fail:
            return JSONResponse({"error": {"message": "simulated inference failure"}}, status_code=500)
        last = body["messages"][-1]["content"]
        words = [f"tok{i} " for i in range(tokens)]

        async def gen():
            for w in words:
                if hold_after is not None and len(app.state.requests) > hold_after:
                    await asyncio.Event().wait()
                if delay_s:
                    await asyncio.sleep(delay_s)
                chunk = {"choices": [{"index": 0, "delta": {"content": w}, "finish_reason": None}]}
                yield f"data: {json.dumps(chunk)}\n\n"
            final = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": len(str(last).split()), "completion_tokens": len(words),
                               "total_tokens": len(words) + 1}}
            yield f"data: {json.dumps(final)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app


def scripted(events: list[str], *, status: int = 200, error: str = "") -> FastAPI:
    """Sends exactly these ``data:`` lines (one that starts with ``!`` as it is), whatever is asked."""
    app = FastAPI()
    app.state.requests = []

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {"object": "list", "data": [{"id": "m", "object": "model"}]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Any:
        app.state.requests.append(await request.json())
        if status != 200:
            return JSONResponse({"error": {"message": error}}, status_code=status)

        async def gen():
            for e in events:
                yield f"{e[1:]}\n\n" if e.startswith("!") else f"data: {e}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app
