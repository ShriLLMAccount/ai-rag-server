"""The OpenAI-compatible adapter (llama.cpp, Ollama, vLLM, OpenRouter, Gemini compatibility endpoint, ...).

Two layers, both without any real model or external service:

* protocol details through ``httpx.MockTransport`` (request shape, SSE parsing, usage, error mapping,
  cancellation, timeouts, discovery, embeddings, redirects);
* the full path registry -> adapter -> real HTTP -> chat API against the local fake server in
  ``tests/fixtures/fake_inference.py`` (loopback only).

These tests pin our side of the protocol. They do not show that any particular server or hosted API
behaves this way today; see docs/PROVIDER_COMPATIBILITY.md.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.openai_compatible import OpenAICompatibleProvider, validate_base_url
from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer


def _cfg(**kw: Any) -> ProviderConfig:
    base = {"id": "oc", "kind": "openai_compatible", "display_name": "OC", "locality": "local",
            "base_url": "http://127.0.0.1:9/v1", "config": {}}
    base.update(kw)
    return ProviderConfig(**base)


def _sse(*chunks: Any) -> bytes:
    out = []
    for c in chunks:
        out.append("data: " + (c if isinstance(c, str) else json.dumps(c)) + "\n\n")
    return "".join(out).encode()


def _delta(text: str, finish: str | None = None) -> dict:
    return {"choices": [{"index": 0, "delta": {"content": text} if text else {}, "finish_reason": finish}]}


async def _collect(p: OpenAICompatibleProvider, req: ChatRequest, cancel: asyncio.Event | None = None) -> list:
    events = []
    async for ev in p.stream_chat(req, cancel or asyncio.Event()):
        events.append(ev)
    return events


def _req(**kw: Any) -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": "hello"}], model=kw.pop("model", "m1"), **kw)


async def test_streaming_request_shape_usage_and_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OC_TEST_KEY", "synthetic-key-value")
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["attribution"] = request.headers.get("x-title")
        seen["body"] = json.loads(request.content)
        body = _sse(_delta("Hel"), _delta("lo"), _delta("", "stop"),
                    {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}},
                    "[DONE]")
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    cfg = _cfg(config={"api_key_ref": "env:OC_TEST_KEY",
                       "extra_headers": {"X-Title": "airag", "Authorization": "Bearer attacker"},
                       "models": [{"id": "m1", "max_output_tokens": 64, "generation": {"repeat_penalty": 1.1}}]})
    p = OpenAICompatibleProvider(cfg, transport=httpx.MockTransport(handler))
    events = await _collect(p, _req(params=GenerationParams(max_tokens=4096, seed=7)))
    await p.aclose()

    assert [e.text for e in events if e.type == "delta"] == ["Hel", "lo"]
    assert [e.usage for e in events if e.type == "usage"] == [{"prompt_tokens": 3, "completion_tokens": 2,
                                                              "total_tokens": 5}]
    assert events[-1].type == "done" and events[-1].finish_reason == "stop"
    assert seen["url"] == "http://127.0.0.1:9/v1/chat/completions"
    # The key comes from the secret reference; configured extra headers cannot replace it.
    assert seen["auth"] == "Bearer synthetic-key-value"
    assert seen["attribution"] == "airag"
    body = seen["body"]
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
    assert body["max_tokens"] == 64            # clamped to the model's configured output limit
    assert body["seed"] == 7 and body["repeat_penalty"] == 1.1


@pytest.mark.parametrize("status,body,code,retryable", [
    (401, "unauthorized", ErrorCode.AUTH, False),
    (403, "forbidden", ErrorCode.AUTH, False),
    (429, "slow down", ErrorCode.RATE_LIMITED, True),
    (400, "This model's maximum context length is 8192 tokens", ErrorCode.CONTEXT_LENGTH, False),
    (404, "no such model", ErrorCode.BAD_REQUEST, False),
    (503, "overloaded", ErrorCode.UNAVAILABLE, True),
    (500, "boom", ErrorCode.INTERNAL, True),
    (302, "", ErrorCode.INTERNAL, False),   # redirects are not followed (the API key must not travel elsewhere)
])
async def test_http_errors_are_mapped(status: int, body: str, code: ErrorCode, retryable: bool) -> None:
    headers = {"location": "https://elsewhere.example.invalid/"} if status == 302 else {}
    p = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(
        lambda r: httpx.Response(status, text=body, headers=headers)))
    with pytest.raises(ProviderError) as ei:
        await _collect(p, _req())
    await p.aclose()
    assert ei.value.code == code
    assert ei.value.retryable == retryable
    assert ei.value.started_output is False


async def test_error_inside_stream_after_output_is_not_retryable() -> None:
    body = _sse(_delta("partial "), {"error": {"message": "backend crashed"}})
    p = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})))
    with pytest.raises(ProviderError) as ei:
        await _collect(p, _req())
    await p.aclose()
    assert ei.value.code == ErrorCode.INTERNAL
    assert ei.value.started_output is True and ei.value.retryable is False
    assert "backend crashed" in ei.value.message


async def test_cancellation_and_timeout() -> None:
    cancel = asyncio.Event()
    body = _sse(*[_delta(f"t{i} ") for i in range(20)], "[DONE]")
    p = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})))
    got = []
    with pytest.raises(ProviderError) as ei:
        async for ev in p.stream_chat(_req(), cancel):
            got.append(ev)
            cancel.set()
    assert ei.value.code == ErrorCode.CANCELLED and ei.value.started_output is True
    assert len(got) == 1

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated", request=request)

    p2 = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(slow))
    with pytest.raises(ProviderError) as ei:
        await _collect(p2, _req())
    assert ei.value.code == ErrorCode.TIMEOUT and ei.value.retryable

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("simulated", request=request)

    p3 = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(refused))
    with pytest.raises(ProviderError) as ei:
        await _collect(p3, _req())
    assert ei.value.code == ErrorCode.UNAVAILABLE
    for x in (p, p2, p3):
        await x.aclose()


async def test_model_discovery_health_and_ollama_tags() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m1"}, {"id": "m2", "context_length": 32768}]})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen-local:latest"}]})
        return httpx.Response(404)

    p = OpenAICompatibleProvider(_cfg(config={"models": [{"id": "m1", "context_length": 8192}]}),
                                 transport=httpx.MockTransport(handler))
    models = await p.list_models()
    assert [(m.id, m.context_length, m.source) for m in models] == [
        ("m1", 8192, "config"), ("m2", 32768, "discovered")]
    health = await p.health()
    assert health.ok and {m.id for m in health.models} == {"m1", "m2"}
    await p.aclose()

    ollama = OpenAICompatibleProvider(_cfg(base_url="http://127.0.0.1:11434/v1", config={"native_tags": True}),
                                      transport=httpx.MockTransport(handler))
    assert [m.id for m in await ollama.list_models()] == ["qwen-local:latest"]
    assert "/api/tags" in calls
    await ollama.aclose()

    down = OpenAICompatibleProvider(_cfg(config={"models": [{"id": "m1"}]}), transport=httpx.MockTransport(
        lambda r: httpx.Response(503)))
    assert [m.id for m in await down.list_models()] == ["m1"]   # configured models survive discovery failure
    assert not (await down.health()).ok
    await down.aclose()


async def test_embeddings_order_and_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["input"]
        data = [{"index": i, "embedding": [float(i), 1.0]} for i in range(len(texts))]
        return httpx.Response(200, json={"data": list(reversed(data))})

    p = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(handler))
    assert await p.embed(["a", "b", "c"], "emb") == [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0]]
    await p.aclose()

    short = OpenAICompatibleProvider(_cfg(), transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})))
    with pytest.raises(ProviderError):
        await short.embed(["a", "b"], "emb")
    await short.aclose()


def test_base_url_validation() -> None:
    assert validate_base_url("http://127.0.0.1:8080/v1/", "local") == "http://127.0.0.1:8080/v1"
    for url, loc in [("https://user:pw@api.example.invalid/v1", "cloud"), ("http://api.example.invalid/v1", "cloud"),
                     ("ftp://api.example.invalid", "local"), ("not a url", "local")]:
        with pytest.raises(ValueError):
            validate_base_url(url, loc)


def test_chat_api_through_registry_over_real_http(app_ctx) -> None:
    client, ctx = app_ctx
    fake = make_fake_inference(model="fake-local", tokens=5)
    with LiveServer(fake) as srv:
        r = client.put("/api/providers/local-oc", json={
            "id": "local-oc", "kind": "openai_compatible", "display_name": "Local OC", "locality": "local",
            "base_url": f"{srv.url}/v1", "approved_classifications": ["public", "private", "local_only"],
            "config": {"default_model": "fake-local", "trust_env_proxy": False}})
        assert r.status_code == 200, r.text
        health = client.post("/api/providers/local-oc/health").json()
        assert health["healthy"], health
        conv = client.post("/api/conversations", json={"title": "oc", "provider_id": "local-oc",
                                                       "classification": "local_only"}).json()
        body = client.post(f"/api/conversations/{conv['id']}/messages",
                           json={"content": "hi there", "stream": False, "use_retrieval": False}).json()
    assert body["status"] == "complete", body
    msg = ctx.db.one("SELECT content, provider_id, model FROM messages WHERE id=?", (body["message_id"],))
    assert msg["content"] == "tok0 tok1 tok2 tok3 tok4 "
    assert (msg["provider_id"], msg["model"]) == ("local-oc", "fake-local")
    assert fake.state.requests and fake.state.requests[0]["model"] == "fake-local"
    assert ctx.providers.usage_today("local-oc")["requests"] >= 1


@pytest.mark.parametrize("max_retries,expected_status,expected_calls", [(1, "complete", 2), (0, "error", 1)])
def test_chat_retries_are_bounded_and_only_before_output(app_ctx, max_retries: int, expected_status: str,
                                                         expected_calls: int) -> None:
    client, ctx = app_ctx
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="warming up")
        return httpx.Response(200, content=_sse(_delta("ok"), _delta("", "stop"), "[DONE]"),
                              headers={"content-type": "text/event-stream"})

    r = client.put("/api/providers/flaky", json={
        "id": "flaky", "kind": "openai_compatible", "display_name": "Flaky", "locality": "local",
        "base_url": "http://127.0.0.1:9/v1", "approved_classifications": ["private"],
        "config": {"default_model": "m1", "max_retries": max_retries}})
    assert r.status_code == 200, r.text
    ctx.providers.get("flaky")._transport = httpx.MockTransport(flaky)  # built lazily; swap before first use
    conv = client.post("/api/conversations", json={"title": "r", "provider_id": "flaky"}).json()
    body = client.post(f"/api/conversations/{conv['id']}/messages",
                       json={"content": "hi", "stream": False, "use_retrieval": False}).json()
    assert body["status"] == expected_status, body
    assert calls["n"] == expected_calls


def test_no_retry_after_partial_output(app_ctx) -> None:
    client, ctx = app_ctx
    calls = {"n": 0}

    def breaks_midway(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, content=_sse(_delta("partial "), {"error": {"message": "gpu fell over"}}),
                              headers={"content-type": "text/event-stream"})

    client.put("/api/providers/midway", json={
        "id": "midway", "kind": "openai_compatible", "display_name": "Midway", "locality": "local",
        "base_url": "http://127.0.0.1:9/v1", "approved_classifications": ["private"],
        "config": {"default_model": "m1", "max_retries": 3}})
    ctx.providers.get("midway")._transport = httpx.MockTransport(breaks_midway)
    conv = client.post("/api/conversations", json={"title": "m", "provider_id": "midway"}).json()
    body = client.post(f"/api/conversations/{conv['id']}/messages",
                       json={"content": "hi", "stream": False, "use_retrieval": False}).json()
    assert calls["n"] == 1                      # never re-sent once output had started
    assert body["status"] in ("error", "interrupted"), body
    msg = ctx.db.one("SELECT content FROM messages WHERE id=?", (body["message_id"],))
    assert msg["content"].startswith("partial")  # what was received is kept, not silently replaced


PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082")


def _register_capturing(client, ctx, pid: str, vision: bool, seen: list) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=_sse(_delta("seen"), _delta("", "stop"), "[DONE]"),
                              headers={"content-type": "text/event-stream"})

    caps = {"vision": True} if vision else {}
    r = client.put(f"/api/providers/{pid}", json={
        "id": pid, "kind": "openai_compatible", "display_name": pid, "locality": "local",
        "base_url": "http://127.0.0.1:9/v1", "approved_classifications": ["private"],
        "config": {"default_model": "m1", "capabilities": caps}})
    assert r.status_code == 200, r.text
    ctx.providers.get(pid)._transport = httpx.MockTransport(handler)


def test_image_attachments_reach_vision_models_only(app_ctx) -> None:
    client, ctx = app_ctx
    seen_vision: list = []
    seen_text: list = []
    _register_capturing(client, ctx, "vision-oc", True, seen_vision)
    _register_capturing(client, ctx, "text-oc", False, seen_text)

    def send(provider_id: str) -> httpx.Response:
        conv = client.post("/api/conversations", json={"title": "img", "provider_id": provider_id}).json()
        f = client.post("/api/files", files={"file": ("shot.png", PNG_1X1, "image/png")},
                        data={"conversation_id": conv["id"], "kind": "attachment"})
        assert f.status_code == 200, f.text
        return client.post(f"/api/conversations/{conv['id']}/messages",
                           json={"content": "what is in this screenshot?", "stream": False,
                                 "use_retrieval": False, "attachment_ids": [f.json()["id"]]})

    body = send("vision-oc").json()
    assert body["status"] == "complete", body
    parts = seen_vision[0]["messages"][-1]["content"]
    images = [p for p in parts if isinstance(p, dict) and p.get("type") == "image_url"]
    assert len(images) == 1 and images[0]["image_url"]["url"].startswith("data:image/png;base64,")

    # A provider that does not declare vision is never sent the image: routing refuses up front.
    r = send("text-oc")
    assert r.status_code >= 400, r.text
    assert "vision" in r.text
    assert seen_text == []
