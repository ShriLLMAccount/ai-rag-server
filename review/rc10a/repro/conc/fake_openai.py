"""A small OpenAI-compatible server that is slow on purpose and COUNTS what it is asked (synthetic answers, no model).

Run: python fake_openai.py PORT LOGFILE     (started by harness.py; not a test in itself)

Every request is appended to LOGFILE (one JSON line, flushed) before it is answered: {"n", "path", "last", "t"}.
POST /control {..} sets: first (s before the first piece), piece (s between pieces), pieces (number), hold (answers begin, give two pieces and then
wait until hold is false), gate (nothing is sent until gate is false), text (the answer), embed (s per embedding request), dim, egate (embeddings wait).
GET /count, GET /wait?n=N (answers when N chat requests have arrived), GET /open (streams that are open now, and how many were closed by the client).
"""
import asyncio, json, sys, time
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
S: dict[str, Any] = {"first": 0.0, "piece": 0.0, "pieces": 10, "hold": False, "gate": False, "text": "", "embed": 0.0, "dim": 16, "status": 200, "usage": True, "egate": False}
C = {"chat": 0, "embed": 0, "open": 0, "closed_early": 0, "done": 0}
LOG = ""


def note(path: str, last: str, **more: Any) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"n": C["chat"] + C["embed"], "path": path, "last": last[-400:], "t": time.time(), **more}) + "\n")


@app.post("/control")
async def control(r: Request) -> dict:
    S.update(await r.json())
    return S


@app.get("/count")
async def count() -> dict:
    return C


@app.get("/wait")
async def wait(n: int, what: str = "chat", timeout: float = 30) -> dict:
    end = time.monotonic() + timeout
    while C[what] < n and time.monotonic() < end:
        await asyncio.sleep(0.005)
    return C


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [{"id": "m", "object": "model", "context_length": 32000, "pricing": {"prompt": "0.001", "completion": "0.001"}},
                                       {"id": "emb", "object": "model"}]}


@app.post("/v1/embeddings")
async def emb(r: Request) -> dict:
    b = await r.json()
    C["embed"] += 1
    note("embeddings", str(b["input"][-1] if isinstance(b["input"], list) else b["input"]))
    while S["egate"]:
        await asyncio.sleep(0.005)
    await asyncio.sleep(S["embed"])
    n = len(b["input"]) if isinstance(b["input"], list) else 1
    return {"object": "list", "data": [{"index": i, "embedding": [1.0 + i % 3] + [0.5] * (S["dim"] - 1)} for i in range(n)], "usage": {"prompt_tokens": 5, "total_tokens": 5}}


@app.post("/v1/chat/completions")
async def chat(r: Request) -> Any:
    b = await r.json()
    C["chat"] += 1
    note("chat", str(b["messages"][-1]["content"]), max_tokens=b.get("max_tokens") or b.get("max_completion_tokens"))
    if S["status"] != 200:
        return JSONResponse({"error": {"message": "scripted refusal"}}, status_code=S["status"])
    s = dict(S)

    async def gen():
        C["open"] += 1
        done = False
        try:
            while S["gate"]:
                await asyncio.sleep(0.005)
            await asyncio.sleep(s["first"])
            parts = [s["text"][i:i + 20] for i in range(0, len(s["text"]), 20)] if s["text"] else [f"piece{i} " for i in range(s["pieces"])]
            for i, w in enumerate(parts):
                yield "data: " + json.dumps({"id": "x", "model": "m", "choices": [{"index": 0, "delta": {"content": w}, "finish_reason": None}]}) + "\n\n"
                while i == 1 and S["hold"]:
                    await asyncio.sleep(0.005)
                if s["piece"]:
                    await asyncio.sleep(s["piece"])
            f: dict[str, Any] = {"model": "m", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            if s["usage"]:
                f["usage"] = {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}
            yield "data: " + json.dumps(f) + "\n\ndata: [DONE]\n\n"
            done = True
        finally:
            C["open"] -= 1
            C["done" if done else "closed_early"] += 1

    return StreamingResponse(gen(), media_type="text/event-stream")


if __name__ == "__main__":
    LOG = sys.argv[2]
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="error")
