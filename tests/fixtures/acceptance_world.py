"""The surroundings of the acceptance test: an installation as a process of its own that can be killed, and servers that speak the protocol of models.

What the servers answer is fixed here. The test shows the way through the application, never the quality of a model.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from airag.evaluation import datasets
from fixtures.servers import free_port
from integration.test_rc6_flow import RIGHT, TESTS
from integration.test_rc7_data_safety import CLI, env_for
from integration.test_rc9_evaluation import reader
from integration.test_rc9_reviews import DIVISION, INJECTION, INVENTED, answer


class Installation:
    """``airag serve`` on one address, also after it was killed."""

    def __init__(self, data: Path, **env: str) -> None:
        self.data, self.port = data, free_port()
        self.env = env_for(data, AIRAG_PORT=str(self.port), AIRAG_WORKER_PORT=str(free_port()), AIRAG_LOG_LEVEL="INFO", **env)
        self.url, self.log = f"http://127.0.0.1:{self.port}", data.parent / f"serve-{data.name}.log"
        self.p: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        with open(self.log, "ab") as out:
            self.p = subprocess.Popen([*CLI, "serve"], env=self.env, stdout=out, stderr=out)
        end = time.monotonic() + 40
        while time.monotonic() < end and self.p.poll() is None:
            try:
                if httpx.get(self.url + "/healthz", timeout=1, trust_env=False).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.05)
        raise RuntimeError("the application did not start:\n" + self.log.read_text()[-3000:])

    def end(self, sig: int = signal.SIGKILL) -> None:
        if self.p is not None and self.p.poll() is None:
            self.p.send_signal(sig)
            self.p.wait(timeout=30)


def make_model(name: str) -> FastAPI:
    """A server with OpenAI's interface that plays one model called ``name``. ``/mode/hold``: it takes a request and does not answer."""
    app = FastAPI()
    app.state.mode, app.state.chats, app.state.embedded = "", [], []

    @app.post("/mode/{mode}")
    async def mode(mode: str) -> dict[str, str]:
        app.state.mode = "" if mode == "normal" else mode
        return {"mode": app.state.mode}

    @app.get("/seen")
    async def seen() -> dict[str, Any]:
        last = app.state.chats[-1] if app.state.chats else []
        return {"chats": len(app.state.chats), "embedded": len(app.state.embedded), "last": [m["role"] for m in last], "text": "\n".join(str(m["content"]) for m in last)}

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {"data": [{"id": f"{name}-model", "context_length": 32768}]}

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> Any:
        body = await request.json()
        app.state.embedded.extend(body["input"])
        return {"data": [{"index": i, "embedding": [(b + 1) / 256 for b in hashlib.sha256(t.encode()).digest()[:16]]} for i, t in enumerate(body["input"])]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Any:
        body = await request.json()
        app.state.chats.append(body["messages"])
        if app.state.mode == "quota":
            return JSONResponse({"error": {"message": "Rate limit reached for requests per day"}}, status_code=429, headers={"Retry-After": "3600"})
        while app.state.mode == "hold":  # noqa: ASYNC110 - the end comes with another request, or never
            await asyncio.sleep(0.05)
        text = says(name, body["messages"])
        usage = {"prompt_tokens": 100, "completion_tokens": 20}
        if not body.get("stream"):
            return {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": usage}

        async def events() -> Any:
            for i in range(0, len(text), 60):
                yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {"content": text[i : i + 60]}}]}) + "\n\n"
            yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage}) + "\n\ndata: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


def says(name: str, messages: list[dict[str, Any]]) -> str:
    system, everything, last = str(messages[0]["content"]), "\n".join(str(m["content"]) for m in messages), str(messages[-1]["content"])
    if system.startswith("You write acceptance tests"):
        return TESTS
    if system.startswith("You are a careful programmer"):
        return RIGHT
    if '"verdicts"' in everything and "findings" in everything:  # the second look of a review: "Ada" (A) sees the findings of "Bea" (B) and the other way round
        ids = sorted(set(re.findall(r"\b[A-Z]\d+\b", last)))
        return answer(verdicts=[{"id": i, "verdict": "confirmed" if name == "ada" else "disputed", "reason": f"{name} looked at the line"} for i in ids])
    if '"findings"' in everything:
        return answer(DIVISION, INVENTED) if name == "ada" else answer(DIVISION, INJECTION)
    if any(c["question"] in last for c in datasets.built_in()["harbour-development"].cases):  # an evaluation: one quotes the right line, the other gives up
        return reader(SimpleNamespace(messages=messages)) if name == "ada" else "The documents do not say this."
    if m := re.search(r"([^.\n|>]*\b(?:Heron|389)\b[^.\n|<]*)", (last.rpartition("Question:")[0] or last).replace("\\n", "\n")):
        return f"{m[1].strip()} [1]."
    return f"This is {name}, and this is question number {sum(m['role'] == 'user' for m in messages)} that I see."


def make_control(app: Installation) -> FastAPI:
    """What a person would do at the machine: pull the plug and switch it on again."""
    control = FastAPI()

    @control.post("/kill")
    def kill() -> dict[str, bool]:
        app.end()
        return {"ok": True}

    @control.post("/start")
    def start() -> dict[str, bool]:
        app.start()
        return {"ok": True}

    return control


def unpack_as_installation(archive: Path, target: Path) -> None:
    """The data directory as the old version left it: the files of its backup, without what restoring would do to them."""
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "xzf", str(archive), "-C", str(target.parent), "--no-same-owner", "data"], check=True)
    if target.name != "data":
        os.rename(target.parent / "data", target)
