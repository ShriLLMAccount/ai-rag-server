"""Protocol-variant tolerance of the OpenAI-compatible adapter (llama.cpp, Ollama, vLLM, OpenRouter, Gemini).

EVIDENCE LEVEL: mocked. Each fixture reproduces a *shape* that the named server family is documented or commonly
reported to emit, written from public API knowledge. None of this was verified against a live server (see
docs/audit/PROVIDER_VALIDATION.md); it shows the adapter does not choke on the variants, not that a given server
behaves this way today.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.openai_compatible import OpenAICompatibleProvider


def _provider(handler: Any, **cfg: Any) -> OpenAICompatibleProvider:
    c = ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="local",
                       base_url="http://127.0.0.1:9/v1", config={"trust_env_proxy": False, **cfg})
    return OpenAICompatibleProvider(c, transport=httpx.MockTransport(handler))


def _chunk(**delta: Any) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}


def _sse(*parts: Any) -> bytes:
    return "".join(p if isinstance(p, str) else "data: " + json.dumps(p) + "\n\n" for p in parts).encode()


async def _run(p: OpenAICompatibleProvider) -> list[Any]:
    req = ChatRequest(messages=[{"role": "user", "content": "x"}], model="m", params=GenerationParams())
    return [e async for e in p.stream_chat(req, asyncio.Event())]


def _stream(body: bytes):
    return lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


async def test_sse_comments_event_lines_and_role_only_first_chunk_are_ignored() -> None:
    """OpenRouter sends ': OPENROUTER PROCESSING' comments; several servers send a role-only first delta."""
    body = _sse(": OPENROUTER PROCESSING\n\n", "event: message\n", _chunk(role="assistant", content=""),
                _chunk(content="Hel"), ": keep-alive\n\n", _chunk(content="lo"),
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}, "data: [DONE]\n\n")
    events = await _run(_provider(_stream(body)))
    assert "".join(e.text for e in events if e.type == "delta") == "Hello"


async def test_reasoning_content_and_tool_call_deltas_are_not_shown_as_answer_text() -> None:
    """vLLM/llama.cpp reasoning models emit reasoning_content; tool-call deltas carry content=null."""
    body = _sse(_chunk(reasoning_content="thinking about it"), _chunk(content=None, tool_calls=[{"index": 0}]),
                _chunk(content="Answer"), {"choices": [{"delta": {}, "finish_reason": "stop"}]}, "data: [DONE]\n\n")
    events = await _run(_provider(_stream(body)))
    assert "".join(e.text for e in events if e.type == "delta") == "Answer"


async def test_usage_chunk_with_empty_choices_and_extra_fields_is_accepted() -> None:
    usage = {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12, "cost": 0.0001,
                                      "prompt_tokens_details": {"cached_tokens": 1}}}
    body = _sse(_chunk(content="ok"), {"choices": [{"delta": {}, "finish_reason": "stop"}]}, usage, "data: [DONE]\n\n")
    events = await _run(_provider(_stream(body)))
    assert [e.usage for e in events if e.type == "usage"] == [usage["usage"]]


@pytest.mark.parametrize("body,code", [
    ('[{"error": {"code": 400, "message": "API key not valid", "status": "INVALID_ARGUMENT"}}]', ErrorCode.BAD_REQUEST),
    ('{"error": {"message": "No endpoints found for this model", "code": 404}}', ErrorCode.BAD_REQUEST),
    ("<html><body>502 Bad Gateway</body></html>", ErrorCode.INTERNAL),
    ("", ErrorCode.INTERNAL),
])
async def test_error_body_shapes_do_not_crash_error_mapping(body: str, code: ErrorCode) -> None:
    status = 502 if "html" in body else (500 if body == "" else 400)
    if status == 502:
        code = ErrorCode.UNAVAILABLE
    p = _provider(lambda r: httpx.Response(status, content=body.encode(), headers={"content-type": "text/plain"}),
                  max_retries=0)
    with pytest.raises(ProviderError) as ei:
        await _run(p)
    assert ei.value.code == code


async def test_in_stream_error_object_is_reported_with_started_output() -> None:
    """OpenRouter-style mid-stream failure: an error object in a data line, after some output."""
    body = _sse(_chunk(content="partial"), {"error": {"message": "upstream timeout", "code": 504}})
    with pytest.raises(ProviderError) as ei:
        await _run(_provider(_stream(body)))
    assert ei.value.started_output is True


async def test_model_discovery_shapes() -> None:
    """Different servers list models differently (OpenAI list, Gemini 'models/' ids, llama.cpp extra keys)."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": "qwen2.5-coder:7b", "size": 1}, {"nope": 1}]})
        return httpx.Response(200, json={"object": "list", "models": [{"model": "ignored"}], "data": [
            {"id": "models/gemini-2.0-flash", "object": "model", "owned_by": "google"},
            {"id": "qwen2.5-coder-7b-instruct-q4_k_m.gguf", "meta": {"n_ctx_train": 32768}},
            {"id": ""}, "junk", 7, {"object": "model"}]})

    models = await _provider(handler).list_models()
    assert {m.id for m in models} == {"models/gemini-2.0-flash", "qwen2.5-coder-7b-instruct-q4_k_m.gguf"}
    tags = await _provider(handler, native_tags=True).list_models()
    assert "qwen2.5-coder:7b" in {m.id for m in tags}


async def test_discovery_with_non_object_json_is_an_empty_list_not_a_crash() -> None:
    for payload in ([], "text", None, 5, {"data": "nope"}, {"data": None}):
        p = _provider(lambda r, pl=payload: httpx.Response(200, json=pl))
        assert (await p.health()).ok in (True, False)  # must return, not raise
        assert await p.list_models() == []


async def test_embeddings_wrong_shapes_become_provider_errors() -> None:
    for payload in ({"data": [{"index": 0}]}, {"data": [{"index": 0, "embedding": ["a"]}]}, {"data": "x"}, []):
        p = _provider(lambda r, pl=payload: httpx.Response(200, json=pl))
        with pytest.raises(ProviderError):
            await p.embed(["one"], "m")
