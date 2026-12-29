"""LIVE: the application with real ``llama-server`` processes that this test starts, kills and starts again (0.1.0rc8).

    AIRAG_LIVE_LLAMA_SERVER=/path/to/llama-server AIRAG_LIVE_GGUF=/path/to/chat-model.gguf \\
    AIRAG_LIVE_EMBED_GGUF=/path/to/embedding-model.gguf [AIRAG_LIVE_EMBED_GGUF_2=/path/to/another.gguf] \\
        pytest tests/live/test_live_rc8_real_servers.py -q -s

The last test needs a running Ollama that has both models: AIRAG_LIVE_OLLAMA_URL, AIRAG_LIVE_OLLAMA_MODEL, AIRAG_LIVE_OLLAMA_EMBED_MODEL.
The models and the servers are real, the machine has no GPU. What a small model writes is not judged here.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from airag import sample
from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.diagnostics import diagnose
from airag.providers.ollama import OllamaProvider
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.servers import free_port

from .conftest import env_or_skip

pytestmark = pytest.mark.live
ROOT = Path(__file__).resolve().parents[2]


class Llama:
    def __init__(self, model: str, *args: str) -> None:
        self.binary, self.model, self.args, self.port = env_or_skip("AIRAG_LIVE_LLAMA_SERVER")[0], model, args, free_port()
        self.proc: subprocess.Popen[bytes] | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self) -> Llama:
        env = {**os.environ, "LD_LIBRARY_PATH": str(Path(self.binary).parent)}
        self.proc = subprocess.Popen([self.binary, "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port), "-np", "1", *self.args],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(600):
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=2, trust_env=False).status_code == 200:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError("llama-server did not start")

    def kill(self) -> None:
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()
            self.proc = None


@pytest.fixture
def servers() -> Iterator[Any]:
    started: list[Llama] = []

    def start(model: str, *args: str) -> Llama:
        started.append(Llama(model, *args).start())
        return started[-1]

    yield start
    for s in started:
        s.kill()


@pytest.fixture
def app(tmp_path: Path) -> Iterator[tuple[TestClient, Any]]:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
        login(client)
        yield client, ctx


def add(ctx: Any, pid: str, url: str, model: str, context: int) -> None:
    ctx.providers.upsert(ProviderConfig(
        id=pid, kind="openai_compatible", display_name=pid, locality="local", base_url=url, approved_classifications=["public", "private"],
        config={"preset": "llama_cpp", "trust_env_proxy": False, "default_model": model, "models": [{"id": model, "context_length": context}],
                "max_retries": 0}))


def ask(c: TestClient, cid: str, text: str, **more: Any) -> dict[str, Any]:
    r = c.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **more})
    assert r.status_code == 200, r.text
    return c.get(f"/api/conversations/{cid}").json()["messages"][-1]


def note(name: str, **facts: Any) -> None:
    print(f"\n[real] {name}: " + json.dumps(facts, ensure_ascii=False), flush=True)


def test_the_server_dies_in_the_middle_of_an_answer_and_comes_back(app: Any, servers: Any) -> None:
    c, ctx = app
    llm = servers(env_or_skip("AIRAG_LIVE_GGUF")[0], "-c", "4096", "--alias", "chat")
    add(ctx, "llm", llm.url, "chat", 4096)
    cid = c.post("/api/conversations", json={"provider_id": "llm", "settings": {"grounding": "general"}}).json()["id"]
    first = ask(c, cid, "Remember the number 7341. Answer only: noted.")
    assert first["status"] == "complete"
    threading.Timer(2.0, llm.kill).start()
    m = ask(c, cid, "Write a very long story, at least 2000 words, about a ferry that is late. Do not stop early.")
    note("killed while answering", status=m["status"], error=m["error"], characters=len(m["content"]))
    assert m["status"] == "interrupted" and m["content"] and m["error"]
    t0 = time.monotonic()
    m = ask(c, cid, "Are you there?")
    note("asked while it is off", status=m["status"], error=m["error"], seconds=round(time.monotonic() - t0, 2))
    assert m["status"] == "error" and time.monotonic() - t0 < 15
    llm.start()
    ctx.providers.avail("llm").circuit_open_until = 0.0
    m = ask(c, cid, "Which number did I ask you to remember? Answer with the number.")
    note("asked after the restart", status=m["status"], answer=m["content"][:200], prompt_tokens=[first["usage"]["prompt_tokens"], m["usage"]["prompt_tokens"]])
    # The conversation is still there and was sent along. Whether so small a model can use it is not the question here.
    assert m["status"] == "complete" and m["usage"]["prompt_tokens"] > first["usage"]["prompt_tokens"] + 60


def test_diagnosis_with_all_tests(app: Any, servers: Any) -> None:
    c, ctx = app
    llm = servers(env_or_skip("AIRAG_LIVE_GGUF")[0], "-c", "4096", "--alias", "chat")
    add(ctx, "llm", llm.url, "chat", 4096)
    r = c.post("/api/providers/llm/diagnose", json={"generate": True, "extended": True}).json()
    note("diagnosis", steps={s["name"]: [s["status"], s["detail"]] for s in r["steps"]}, state=r["status"]["state"])
    assert r["summary"]["inference_verified"] and r["status"]["state"] == "verified" and r["summary"]["extended"]["cancellation"] == "ok"


def test_a_job_file_is_answered_by_the_real_notebook_script(app: Any, servers: Any, tmp_path: Path) -> None:
    c, ctx = app
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="cloud",
                                        approved_classifications=["public"], config={"default_model": "chat"}))
    p = c.post("/api/projects/sample").json()
    c.post(f"/api/projects/{p['id']}/index")
    cid = c.post("/api/conversations", json={"project_id": p["id"], "provider_id": "nb", "classification": "public"}).json()["id"]
    job = ask(c, cid, p["questions"][1])["grounding"]["job_id"]
    f = tmp_path / "x.job.json"
    f.write_bytes(c.get(f"/api/batch/jobs/{job}/file").content)
    llm = servers(env_or_skip("AIRAG_LIVE_GGUF")[0], "-c", "8192", "--alias", "chat")
    out = tmp_path / "x.result.json"
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, str(ROOT / "workers/common/airag_batch.py"), "--job", str(f), "--inference-url", llm.url, "--model", "chat",
                        "--ran", "chat", "--out", str(out)], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    seconds = round(time.monotonic() - t0, 1)
    got = c.post(f"/api/batch/jobs/{job}/result", content=out.read_bytes())
    m = c.get(f"/api/conversations/{cid}").json()["messages"][-1]
    note("job carried by hand", seconds=seconds, question=p["questions"][1], answer=m["content"], sources=[x["path"] for x in m["citations"]],
         other_model=got.json()["other_model"])
    assert got.status_code == 200 and m["status"] == "complete" and "docs/operations.md" in [x["path"] for x in m["citations"]]


def test_another_embedding_model_and_a_document_that_is_too_long_for_it(app: Any, servers: Any) -> None:
    c, ctx = app
    first, second = env_or_skip("AIRAG_LIVE_EMBED_GGUF", "AIRAG_LIVE_EMBED_GGUF_2")
    small = servers(first, "--embedding", "-c", "512", "-b", "512", "-ub", "512", "--alias", "one")
    other = servers(second, "--embedding", "-c", "2048", "-b", "2048", "-ub", "2048", "--alias", "two")
    add(ctx, "one", small.url, "one", 512)
    add(ctx, "two", other.url, "two", 2048)
    tried = c.post("/api/admin/embedding/preview", json={"kind": "provider", "provider": "one", "model": "one"}).json()["test"]
    assert c.put("/api/admin/embedding", json={"kind": "provider", "provider": "one", "model": "one", "doc_prefix": "search_document: ",
                                               "query_prefix": "search_query: "}).status_code == 200
    pid = c.post("/api/projects/sample").json()["id"]
    # Numbers need about one token per digit, so these 1400 characters are far more than 512 tokens.
    c.put(f"/api/projects/{pid}/files/content", json={"path": "docs/tide.md", "content": "Tide readings " + " ".join(str(i * 7919) for i in range(230))})
    t0 = time.monotonic()
    e = c.post(f"/api/projects/{pid}/index").json()["embedding"]
    note("first model", test=tried, embedded=e["embedded"], refused=e["refused"], waiting=e["waiting"], error=e["error"], seconds=round(time.monotonic() - t0, 1))
    assert e["refused"] == 1 and e["waiting"] == 0 and e["embedded"] == len(sample.files())
    found = c.post(f"/api/projects/{pid}/search", json={"query": "What happens to things that passengers leave behind?", "mode": "vector"}).json()
    assert found["info"]["vector"] and found["results"][0]["path"] == "docs/operations.md"
    r = c.put("/api/admin/embedding", json={"kind": "provider", "provider": "two", "model": "two", "query_prefix": "Instruct: Given a question, retrieve"
                                            " passages that answer it\nQuery:"})
    assert r.status_code == 200, r.text
    off = c.post(f"/api/projects/{pid}/search", json={"query": "lost property", "mode": "hybrid"}).json()
    assert off["info"]["vector"] is False and off["results"]
    t0 = time.monotonic()
    e = c.post(f"/api/projects/{pid}/index").json()["embedding"]
    dims = {r["dim"] for r in ctx.db.query("SELECT DISTINCT dim FROM embeddings")}
    found = c.post(f"/api/projects/{pid}/search", json={"query": "What happens to things that passengers leave behind?", "mode": "vector"}).json()
    note("second model", embedded=e["embedded"], refused=e["refused"], dimensions=sorted(dims), first_hit=found["results"][0]["path"],
         seconds=round(time.monotonic() - t0, 1))
    assert len(dims) == 1 and e["waiting"] == 0 and found["results"][0]["path"] == "docs/operations.md"
    small.kill()  # the first computer is off: nobody misses it
    assert c.post(f"/api/projects/{pid}/search", json={"query": "Petrel", "mode": "hybrid"}).json()["info"]["vector"] is True


async def test_ollama_neither_misses_a_model_nor_drops_what_is_too_long() -> None:
    url, chat, emb = env_or_skip("AIRAG_LIVE_OLLAMA_URL", "AIRAG_LIVE_OLLAMA_MODEL", "AIRAG_LIVE_OLLAMA_EMBED_MODEL")
    models = [{"id": chat, "context_length": 1024}]
    p = OllamaProvider(ProviderConfig(id="o", kind="ollama", display_name="o", locality="local", base_url=url,
                                      config={"trust_env_proxy": False, "max_retries": 0, "models": models}))
    try:
        steps = {s.name: [s.status, s.detail] for s in await diagnose(p, model=chat, embed_model=emb, generate=True, timeout_s=90)}
        note("ollama", steps=steps)
        assert all(steps[n][0] == "ok" for n in ("model_availability", "generation", "context", "embedding"))
        filler = " ".join(f"line{i}" for i in range(900))
        messages = [{"role": "user", "content": "The secret word is walrus."}, {"role": "assistant", "content": "ok"}, {"role": "user", "content": filler}]
        with pytest.raises(ProviderError) as ei:
            [e async for e in p.stream_chat(ChatRequest(messages=messages, model=chat, params=GenerationParams(max_tokens=10)), asyncio.Event())]
        assert ei.value.code == ErrorCode.CONTEXT_LENGTH
        with pytest.raises(ProviderError) as ei:
            await p.embed([" ".join(str(i) for i in range(12000))], emb)
        assert ei.value.code == ErrorCode.CONTEXT_LENGTH
    finally:
        await p.aclose()
