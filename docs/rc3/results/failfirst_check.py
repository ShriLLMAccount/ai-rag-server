"""Cross-check: do the RC3 fixes show up as failing tests on the RC2 baseline?

Not part of the suite (it lives under docs/). To reproduce: check out the tree under test, copy this file to
``tests/integration/test_failfirst_check.py`` (it needs that tree's ``tests/conftest.py`` and ``tests/fixtures``) and run
``pytest -q tests/integration/test_failfirst_check.py``. Uses only APIs that exist in RC2 and RC3. Result recorded in
docs/rc3/RC3_READINESS_REPORT.md.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.openai_compatible import OpenAICompatibleProvider
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.servers import LiveServer


def _provider(handler: Any, **cfg: Any) -> OpenAICompatibleProvider:
    c = ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="local",
                       base_url="http://127.0.0.1:9/v1", config={"trust_env_proxy": False, **cfg})
    return OpenAICompatibleProvider(c, transport=httpx.MockTransport(handler))


async def _error(p: OpenAICompatibleProvider) -> ProviderError:
    import asyncio

    req = ChatRequest(messages=[{"role": "user", "content": "x"}], model="m", params=GenerationParams())
    with pytest.raises(ProviderError) as ei:
        [e async for e in p.stream_chat(req, asyncio.Event())]
    return ei.value


async def test_llamacpp_context_overflow_is_a_context_length_error() -> None:
    body = {"error": {"code": 400, "type": "exceed_context_size_error", "n_prompt_tokens": 20554, "n_ctx": 4096,
                      "message": "request (20554 tokens) exceeds the available context size (4096 tokens), try increasing it"}}
    e = await _error(_provider(lambda r: httpx.Response(400, json=body)))
    assert e.code == ErrorCode.CONTEXT_LENGTH


def test_models_given_as_bare_strings_are_usable() -> None:
    p = _provider(lambda r: httpx.Response(200, json={}), models=["example-coder-7b-q4"])
    assert [m.id for m in p.configured_models()] == ["example-coder-7b-q4"]
    assert p.cfg.default_model == "example-coder-7b-q4"


def test_configuration_cannot_claim_tool_calling() -> None:
    p = _provider(lambda r: httpx.Response(200, json={}), capabilities={"tools": True, "json_mode": True})
    assert p.capabilities().tools is False and p.capabilities().json_mode is False


async def test_retry_after_is_parsed() -> None:
    e = await _error(_provider(lambda r: httpx.Response(429, json={"error": {"message": "slow"}},
                                                         headers={"Retry-After": "12"})))
    assert getattr(e, "retry_after_s", None) == 12.0


def _fake_embeddings() -> FastAPI:
    app = FastAPI()
    app.state.dim = 8
    app.state.fail = False

    @app.post("/v1/embeddings")
    async def emb(request: Request) -> Any:
        if app.state.fail:
            return JSONResponse({"error": {"message": "boom"}}, status_code=500)
        texts = (await request.json())["input"]
        return {"data": [{"index": i, "embedding": [(b + 1) / 256 for b in hashlib.sha256(t.encode()).digest()[:app.state.dim]]}
                         for i, t in enumerate(texts)]}

    return app


def _stack(tmp_path: Any, url: str) -> Any:
    prov = tmp_path / "providers.toml"
    prov.write_text('[[providers]]\nid = "emb"\nkind = "openai_compatible"\ndisplay_name = "emb"\nlocality = "local"\n'
                    f'base_url = "{url}/v1"\napproved_classifications = ["public", "private"]\n'
                    '[providers.config]\ndefault_model = "emb-m"\ntrust_env_proxy = false\nmax_retries = 0\n')
    s = make_settings(tmp_path, providers_file=str(prov), RETRIEVAL__EMBEDDER="openai_compatible",
                      RETRIEVAL__EMBEDDING_PROVIDER="emb", RETRIEVAL__EMBEDDING_MODEL="emb-m")
    ctx = build_context(s)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    return ctx, create_app(ctx, background=False)


def _put(c: TestClient, pid: str, name: str, text: str) -> None:
    assert c.put(f"/api/projects/{pid}/files/content", json={"path": name, "content": text}).status_code == 200


def test_vectors_of_a_different_dimension_are_never_stored_beside_existing_ones(tmp_path: Any) -> None:
    fake = _fake_embeddings()
    with LiveServer(fake) as srv:
        ctx, app = _stack(tmp_path, srv.url)
        with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as c:
            login(c)
            pid = c.post("/api/projects", json={"name": "p", "classification": "private"}).json()["id"]
            _put(c, pid, "a.md", "alpha document")
            c.post(f"/api/projects/{pid}/index")
            fake.state.dim = 4                                   # the model behind the alias was swapped
            _put(c, pid, "b.md", "bravo document")
            c.post(f"/api/projects/{pid}/index")
            dims = {r["dim"] for r in ctx.db.query("SELECT DISTINCT dim FROM embeddings")}
            assert dims == {8}, f"mixed dimensions stored: {sorted(dims)}"


def test_an_embedding_failure_during_indexing_is_a_clear_resumable_error_not_an_internal_500(tmp_path: Any) -> None:
    fake = _fake_embeddings()
    fake.state.fail = True
    with LiveServer(fake) as srv:
        ctx, app = _stack(tmp_path, srv.url)
        with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as c:
            login(c)
            pid = c.post("/api/projects", json={"name": "p", "classification": "private"}).json()["id"]
            _put(c, pid, "a.md", "alpha document")
            r = c.post(f"/api/projects/{pid}/index")
            assert r.status_code == 502 and "resumable" in json.dumps(r.json())
