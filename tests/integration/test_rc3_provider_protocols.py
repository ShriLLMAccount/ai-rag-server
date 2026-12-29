"""RC3 provider-protocol tests: llama.cpp, OpenRouter, Gemini (native) and Ollama (native).

EVIDENCE LEVEL: **mocked HTTP** (``httpx.MockTransport``). The llama.cpp fixtures are bytes captured from a real
``llama-server``; the Gemini, Ollama and OpenRouter fixtures follow the public API shape and were NOT captured from
the live services (see ``tests/fixtures/provider_protocols.py``). A pass here says the adapter handles that shape,
not that the service was contacted. Real-socket tests are in ``test_rc3_provider_loopback.py``; opt-in live tests in
``tests/live``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest

from airag.providers.base import (
    ChatRequest,
    ErrorCode,
    GenerationParams,
    ProviderConfig,
    ProviderError,
    retry_delay,
)
from airag.providers.gemini import GeminiProvider, encode_image
from airag.providers.http_common import parse_duration_s, parse_retry_after
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider
from fixtures import provider_protocols as fx

Handler = Callable[[httpx.Request], httpx.Response]


def mk(cls: type, handler: Handler, *, kind: str, locality: str = "local", base_url: str = "",
       **cfg: Any) -> Any:
    c = ProviderConfig(id="p", kind=kind, display_name="p", locality=locality, base_url=base_url,
                       config={"trust_env_proxy": False, **cfg})
    return cls(c, transport=httpx.MockTransport(handler))


def oai(handler: Handler, **cfg: Any) -> OpenAICompatibleProvider:
    return mk(OpenAICompatibleProvider, handler, kind="openai_compatible", base_url="http://127.0.0.1:9/v1", **cfg)


def gem(handler: Handler, **cfg: Any) -> GeminiProvider:
    return mk(GeminiProvider, handler, kind="gemini", locality="cloud",
              base_url="https://generativelanguage.googleapis.com/v1beta", api_key_ref="env:TEST_GEMINI_KEY", **cfg)


def with_tags(handler: Handler, models: list[dict[str, Any]] | None = None) -> Handler:
    """Every Ollama can list its models, and since RC8 the adapter asks before it sends anything, and only uses a model from this list
    (the server may pass requests on to ollama.com). A real server always writes the tag."""
    listed = models or [{"name": f"{n}:latest"} for n in ("m", "example-embed")] + [{"name": "example-chat:3b"}]
    return lambda r: json_resp(200, {"models": listed}) if r.url.path == "/api/tags" else handler(r)


def oll(handler: Handler, **cfg: Any) -> OllamaProvider:
    return mk(OllamaProvider, with_tags(handler), kind="ollama", base_url="http://127.0.0.1:11434", **cfg)


def req(content: Any = "hi", *, model: str = "m", system: str | None = None, **params: Any) -> ChatRequest:
    msgs: list[dict[str, Any]] = ([{"role": "system", "content": system}] if system else [])
    msgs.append({"role": "user", "content": content})
    return ChatRequest(messages=msgs, model=model, params=GenerationParams(**params))


async def run(p: Any, r: ChatRequest | None = None, cancel: asyncio.Event | None = None) -> list[Any]:
    return [e async for e in p.stream_chat(r or req(), cancel or asyncio.Event())]


def text(events: list[Any]) -> str:
    return "".join(e.text for e in events if e.type == "delta")


async def err_of(p: Any, r: ChatRequest | None = None) -> ProviderError:
    with pytest.raises(ProviderError) as ei:
        await run(p, r)
    return ei.value


def json_resp(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_GEMINI_KEY", "synthetic-gemini-key-value")


# =============================================================================================================
# Shared helpers
# =============================================================================================================
def test_parse_retry_after_forms() -> None:
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after("2.5") == 2.5
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=40), usegmt=True)
    assert 30 <= (parse_retry_after(future) or 0) <= 41
    past = format_datetime(datetime.now(UTC) - timedelta(seconds=40), usegmt=True)
    assert parse_retry_after(past) == 0.0
    for junk in (None, "", "soon", "-5", "1e999", "NaN", "7 seconds"):
        assert parse_retry_after(junk) is None


def test_parse_duration_forms() -> None:
    assert parse_duration_s("33s") == 33.0
    assert parse_duration_s("0.5s") == 0.5
    assert parse_duration_s("33") is None and parse_duration_s(33) is None and parse_duration_s("-1s") is None


def test_retry_delay_honours_hint_and_gives_up_on_long_waits() -> None:
    assert retry_delay(ProviderError(ErrorCode.RATE_LIMITED, "x")) == 1.0               # no hint: fixed pause
    assert retry_delay(ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=7)) == 7.0
    assert retry_delay(ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=0)) == 0.0
    assert retry_delay(ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=3600)) is None  # fail fast
    assert ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=float("nan")).retry_after_s is None
    assert ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=-3).retry_after_s is None
    assert ProviderError(ErrorCode.RATE_LIMITED, "x", retry_after_s=9).to_dict()["retry_after_s"] == 9


# =============================================================================================================
# llama.cpp (fixtures captured from a real server)
# =============================================================================================================
async def test_llamacpp_discovery_reports_served_context_not_trained_context() -> None:
    p = oai(lambda r: json_resp(200, fx.LLAMACPP_MODELS))
    hs = await p.health()
    assert hs.ok
    m = hs.models[0]
    assert m.id == "smollm2-1.7b-instruct-q4km"
    assert m.context_length == 4096            # meta.n_ctx (served), not n_ctx_train (8192)
    assert m.capabilities["vision"] is False   # architecture.input_modalities == ["text"]
    assert p.context_length_for("smollm2-1.7b-instruct-q4km") == 4096
    assert p.model_vision("smollm2-1.7b-instruct-q4km") is False


async def test_llamacpp_context_overflow_is_classified_as_context_length() -> None:
    """Regression: the real server's wording has no "length"; it was mapped to a generic bad_request before RC3."""
    p = oai(lambda r: json_resp(400, fx.LLAMACPP_CONTEXT_OVERFLOW_400))
    e = await err_of(p)
    assert e.code == ErrorCode.CONTEXT_LENGTH and not e.retryable


async def test_llamacpp_wrong_key_is_auth() -> None:
    e = await err_of(oai(lambda r: json_resp(401, fx.LLAMACPP_UNAUTHORIZED_401)))
    assert e.code == ErrorCode.AUTH and not e.retryable


@pytest.mark.parametrize("body", [
    {"error": {"message": "This model's maximum context length is 8192 tokens", "code": "context_length_exceeded"}},
    {"error": {"message": "prompt is too long: 9000 tokens > 8192 maximum"}},
    {"error": {"message": "Input token count exceeds the limit"}},
    {"error": {"message": "the context window is 2048"}},
])
async def test_context_overflow_wordings_of_other_servers(body: dict[str, Any]) -> None:
    e = await err_of(oai(lambda r: json_resp(400, body)))
    assert e.code == ErrorCode.CONTEXT_LENGTH


async def test_unrelated_400_is_not_context_length() -> None:
    e = await err_of(oai(lambda r: json_resp(400, {"error": {"message": "temperature must be a number"}})))
    assert e.code == ErrorCode.BAD_REQUEST


# =============================================================================================================
# OpenAI-compatible: status mapping and Retry-After
# =============================================================================================================
@pytest.mark.parametrize(("status", "body", "headers", "code", "retryable", "retry_after"), [
    (429, {"error": {"message": "slow down"}}, {"Retry-After": "12"}, ErrorCode.RATE_LIMITED, True, 12.0),
    (429, {"error": {"message": "slow down"}}, {}, ErrorCode.RATE_LIMITED, True, None),
    (429, fx.OPENROUTER_429, {}, ErrorCode.RATE_LIMITED, True, 7.0),
    (429, {"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}, {},
     ErrorCode.POLICY, False, None),
    (402, fx.OPENROUTER_402, {}, ErrorCode.POLICY, False, None),
    (408, {"error": "timeout"}, {}, ErrorCode.TIMEOUT, True, None),
    (503, {"error": "busy"}, {"Retry-After": "3"}, ErrorCode.UNAVAILABLE, True, 3.0),
    (529, {"error": "overloaded"}, {}, ErrorCode.UNAVAILABLE, True, None),
    (500, {"error": "boom"}, {}, ErrorCode.INTERNAL, True, None),
    (404, {"error": {"message": "model not found"}}, {}, ErrorCode.BAD_REQUEST, False, None),
])
async def test_status_mapping(status: int, body: Any, headers: dict[str, str], code: ErrorCode, retryable: bool,
                              retry_after: float | None) -> None:
    e = await err_of(oai(lambda r: json_resp(status, body, headers)))
    assert (e.code, e.retryable, e.retry_after_s) == (code, retryable, retry_after)


async def test_payment_required_is_never_retryable_even_with_retries_configured() -> None:
    e = await err_of(oai(lambda r: json_resp(402, fx.OPENROUTER_402), max_retries=3))
    assert not e.retryable and e.code == ErrorCode.POLICY


async def test_error_object_inside_stream_is_classified_by_its_code_and_not_retried() -> None:
    body = fx.sse({"choices": [{"index": 0, "delta": {"content": "Hel"}, "finish_reason": None}]},
                  {"error": {"code": 429, "message": "upstream rate limit"}})
    e = await err_of(oai(lambda r: httpx.Response(200, content=body)))
    assert e.code == ErrorCode.RATE_LIMITED and e.started_output and not e.retryable


@pytest.mark.parametrize(("finish", "code"), [("error", ErrorCode.INTERNAL), ("content_filter", ErrorCode.POLICY)])
async def test_failed_or_filtered_finish_is_never_a_complete_answer(finish: str, code: ErrorCode) -> None:
    """OpenRouter and other servers can end a stream this way without an error object."""
    body = fx.sse({"choices": [{"index": 0, "delta": {"content": "Hel"}, "finish_reason": None}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}) + b"data: [DONE]\n\n"
    e = await err_of(oai(lambda r: httpx.Response(200, content=body)))
    assert e.code == code and e.started_output and not e.retryable


# =============================================================================================================
# OpenRouter: discovery, free-only guard
# =============================================================================================================
async def test_openrouter_discovery_marks_free_models_and_modalities() -> None:
    p = oai(lambda r: json_resp(200, fx.OPENROUTER_MODELS))
    hs = await p.health()
    by = {m.id: m for m in hs.models}
    assert by["example/free-model:free"].free is True
    assert by["example/free-model:free"].context_length == 65536
    assert by["example/free-model:free"].max_output_tokens == 8192
    assert by["example/paid-model"].free is False
    assert by["example/paid-model"].capabilities["vision"] is True
    assert by["example/no-pricing"].free is None
    assert by["example/free-model:free"].capabilities["server_reports_tools"] is True


async def test_free_only_refuses_paid_unknown_and_unpriced_models_before_any_request() -> None:
    seen: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.url.path)
        return json_resp(200, fx.OPENROUTER_MODELS)

    p = oai(handler, free_only=True)
    await p.health()
    seen.clear()
    for model in ("example/paid-model", "example/no-pricing", "example/never-listed"):
        e = await err_of(p, req(model=model))
        assert e.code == ErrorCode.POLICY and not e.retryable, model
    assert seen == []   # nothing was sent to the provider


async def test_free_only_allows_a_model_the_provider_lists_as_free_and_no_other() -> None:
    """Up to RC7 a name that ends in ``:free`` was enough if the list did not contain it. A name is not a price."""
    stream = fx.sse({"choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}]}, "data: [DONE]\n\n")
    posted: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return json_resp(200, fx.OPENROUTER_MODELS)
        posted.append(json.loads(r.content))
        return httpx.Response(200, content=stream)

    p = oai(handler, free_only=True)
    await p.health()
    assert text(await run(p, req(model="example/free-model:free"))) == "ok"
    p2 = oai(handler, free_only=True)  # no list yet: it is fetched first
    e = await err_of(p2, req(model="other/unlisted-model:free"))
    assert e.code == ErrorCode.POLICY and "does not contain it" in e.message and not e.retryable
    assert text(await run(p2, req(model="example/free-model:free"))) == "ok"
    assert [b["model"] for b in posted] == ["example/free-model:free"] * 2


async def test_free_only_strips_routing_fields_that_could_substitute_a_paid_model() -> None:
    posted: list[dict[str, Any]] = []
    stream = fx.sse({"choices": [{"index": 0, "delta": {"content": "x"}, "finish_reason": "stop"}]}, "data: [DONE]\n\n")

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return json_resp(200, fx.OPENROUTER_MODELS)
        posted.append(json.loads(r.content))
        return httpx.Response(200, content=stream)

    cfg = {"free_only": True, "models": [{"id": "example/free-model:free",
                                          "generation": {"models": ["example/paid-model"], "route": "fallback",
                                                         "top_k": 5}}]}
    p = oai(handler, **cfg)
    await p.health()
    await run(p, req(model="example/free-model:free"))
    assert "models" not in posted[0] and "route" not in posted[0]
    assert posted[0]["top_k"] == 5          # harmless generation settings still pass


# =============================================================================================================
# Capabilities are honest
# =============================================================================================================
def test_capabilities_cannot_claim_unimplemented_features() -> None:
    p = oai(lambda r: json_resp(200, {}), capabilities={"tools": True, "json_mode": True, "sources": {"x": "y"},
                                                        "vision": True, "embeddings": True})
    caps = p.capabilities()
    assert caps.tools is False and caps.json_mode is False and "x" not in caps.sources
    assert caps.vision is True and caps.sources["vision"] == "configured"
    rep = caps.report()
    assert rep["tools"] == {"supported": False, "source": "not_implemented",
                            "detail": rep["tools"]["detail"]}
    assert rep["json_mode"]["supported"] is False
    assert rep["embeddings"]["source"] == "configured" and rep["streaming"]["supported"] is True


def test_default_capabilities_do_not_advertise_embeddings_or_vision() -> None:
    caps = oai(lambda r: json_resp(200, {})).capabilities()
    assert caps.embeddings is False and caps.vision is False and caps.model_discovery is True
    assert caps.usage_reporting is True and caps.sources["usage_reporting"] == "adapter"


def test_models_accept_bare_strings_and_ignore_junk() -> None:
    cfg = ProviderConfig(id="x", kind="openai_compatible", display_name="x", locality="local",
                         base_url="http://127.0.0.1:1/v1", config={"models": ["a", {"id": "b"}, 7, {}, None, ""]})
    assert [m["id"] for m in cfg.models] == ["a", "b"] and cfg.default_model == "a"


# =============================================================================================================
# Gemini native API (fixtures follow the documented shape; not captured from the live service)
# =============================================================================================================
async def test_gemini_discovery_pages_limits_and_junk() -> None:
    pages = {"": fx.gemini_models_page("tok2"), "tok2": {"models": [
        {"name": "models/gemini-example-pro", "inputTokenLimit": 2000000, "outputTokenLimit": 65536,
         "supportedGenerationMethods": ["generateContent"]}]}}
    urls: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        urls.append(str(r.url))
        assert r.headers["x-goog-api-key"] == "synthetic-gemini-key-value"
        return json_resp(200, pages[r.url.params.get("pageToken", "")])

    p = gem(handler)
    hs = await p.health()
    by = {m.id: m for m in hs.models}
    assert set(by) == {"gemini-example-flash", "embedding-example", "gemini-example-pro"}
    assert by["gemini-example-flash"].context_length == 1048576 and by["gemini-example-flash"].max_output_tokens == 8192
    assert by["embedding-example"].capabilities["embeddings"] is True
    assert "embeddings" not in by["gemini-example-flash"].capabilities
    assert not any("synthetic-gemini-key-value" in u for u in urls)   # the key is never in a URL


async def test_gemini_streaming_request_shape_and_text() -> None:
    sent: list[httpx.Request] = []
    body = fx.sse(fx.gemini_chunk("Hel"), fx.gemini_chunk("lo ", thought=True), fx.gemini_chunk("there"),
                  fx.gemini_chunk("!", finish="STOP", usage={**fx.GEMINI_USAGE, "thoughtsTokenCount": 4}))

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(r)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    p = gem(handler)
    r = ChatRequest(model="models/gemini-2.0-example-flash", params=GenerationParams(  # one that takes all of these settings and does not think
        max_tokens=100, temperature=0.3, top_p=0.9, stop=list("abcdefg"), seed=5), messages=[
        {"role": "system", "content": "Be brief."}, {"role": "user", "content": "one"},
        {"role": "assistant", "content": "two"}, {"role": "user", "content": "three"},
        {"role": "user", "content": "four"}])
    events = await run(p, r)
    assert text(events) == "Helthere!"   # the part flagged ``thought`` is not shown as answer text
    usage = next(e.usage for e in events if e.type == "usage")
    assert usage == {"prompt_tokens": 11, "completion_tokens": 9, "total_tokens": 16}
    assert events[-1].type == "done" and events[-1].finish_reason == "stop"
    req_ = sent[0]
    assert req_.method == "POST" and req_.url.path.endswith("/models/gemini-2.0-example-flash:streamGenerateContent")
    assert req_.url.params["alt"] == "sse" and "key" not in req_.url.params
    assert req_.headers["x-goog-api-key"] == "synthetic-gemini-key-value" and "authorization" not in req_.headers
    payload = json.loads(req_.content)
    assert payload["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert [c["role"] for c in payload["contents"]] == ["user", "model", "user"]       # consecutive user turns merged
    assert [p_["text"] for p_ in payload["contents"][2]["parts"]] == ["three", "four"]
    gc = payload["generationConfig"]
    assert gc["maxOutputTokens"] == 100 and gc["temperature"] == 0.3 and gc["topP"] == 0.9 and gc["seed"] == 5
    assert gc["stopSequences"] == list("abcde")                                         # at most five


async def test_gemini_max_output_is_clamped_to_the_discovered_limit() -> None:
    posted: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return json_resp(200, fx.gemini_models_page())
        posted.append(json.loads(r.content))
        return httpx.Response(200, content=fx.sse(fx.gemini_chunk("x", finish="STOP")))

    p = gem(handler)
    await p.health()
    await run(p, req(model="gemini-example-flash", max_tokens=30000))
    assert posted[0]["generationConfig"]["maxOutputTokens"] == 8192
    assert p.context_length_for("gemini-example-flash") == 1048576


async def test_gemini_max_tokens_finish_maps_to_length() -> None:
    body = fx.sse(fx.gemini_chunk("cut", finish="MAX_TOKENS", usage=fx.GEMINI_USAGE))
    events = await run(gem(lambda r: httpx.Response(200, content=body)))
    assert events[-1].finish_reason == "length"


@pytest.mark.parametrize("finish", ["SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "OTHER"])
async def test_gemini_filtered_finish_is_never_a_complete_answer(finish: str) -> None:
    body = fx.sse(fx.gemini_chunk("partial"), fx.gemini_chunk("", finish=finish))
    e = await err_of(gem(lambda r: httpx.Response(200, content=body)))
    assert e.code == ErrorCode.POLICY and e.started_output and not e.retryable
    body2 = fx.sse(fx.gemini_chunk("", finish=finish))
    e2 = await err_of(gem(lambda r: httpx.Response(200, content=body2)))
    assert e2.code == ErrorCode.POLICY and not e2.started_output


async def test_gemini_finish_reasons_that_are_neither_a_filter_nor_complete() -> None:
    """CONTINUATION (the limit of one request was reached) was reported as a policy block, and so were failures."""
    body = fx.sse(fx.gemini_chunk("cut", finish="CONTINUATION", usage=fx.GEMINI_USAGE))
    events = await run(gem(lambda r: httpx.Response(200, content=body)))
    assert events[-1].finish_reason == "length"
    body2 = fx.sse(fx.gemini_chunk("x", finish="MALFORMED_RESPONSE"))
    e = await err_of(gem(lambda r: httpx.Response(200, content=body2)))
    assert e.code == ErrorCode.INTERNAL and not e.retryable and "MALFORMED_RESPONSE" in e.message


async def test_gemini_blocked_prompt_is_a_policy_error() -> None:
    body = fx.sse({"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 3}})
    e = await err_of(gem(lambda r: httpx.Response(200, content=body)))
    assert e.code == ErrorCode.POLICY and "blocked" in e.message


@pytest.mark.parametrize(("status", "body", "headers", "code", "retryable", "retry_after"), [
    (429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric", fx.GEMINI_RETRY_INFO), {},
     ErrorCode.RATE_LIMITED, True, 33.0),
    (429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded", fx.GEMINI_QUOTA_PER_DAY), {},
     ErrorCode.RATE_LIMITED, False, None),
    (429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "slow"), {"Retry-After": "9"}, ErrorCode.RATE_LIMITED, True, 9.0),
    (400, fx.GEMINI_KEY_INVALID, {}, ErrorCode.AUTH, False, None),
    (400, fx.GEMINI_KEY_EXPIRED, {}, ErrorCode.AUTH, False, None),
    (403, fx.gemini_error(403, "PERMISSION_DENIED", "denied"), {}, ErrorCode.AUTH, False, None),
    (400, fx.GEMINI_TOO_LONG, {}, ErrorCode.CONTEXT_LENGTH, False, None),
    (400, fx.gemini_error(400, "INVALID_ARGUMENT", "Unknown name \"foo\""), {}, ErrorCode.BAD_REQUEST, False, None),
    (404, fx.GEMINI_MODEL_NOT_FOUND, {}, ErrorCode.BAD_REQUEST, False, None),
    (503, fx.GEMINI_OVERLOADED, {}, ErrorCode.UNAVAILABLE, True, None),
    (504, fx.gemini_error(504, "DEADLINE_EXCEEDED", "deadline"), {}, ErrorCode.TIMEOUT, True, None),
    (500, fx.gemini_error(500, "INTERNAL", "internal"), {}, ErrorCode.INTERNAL, True, None),
])
async def test_gemini_error_mapping(status: int, body: Any, headers: dict[str, str], code: ErrorCode,
                                    retryable: bool, retry_after: float | None) -> None:
    e = await err_of(gem(lambda r: json_resp(status, body, headers)))
    assert (e.code, e.retryable, e.retry_after_s) == (code, retryable, retry_after)
    assert "synthetic-gemini-key-value" not in e.message


async def test_gemini_non_json_error_bodies_do_not_crash() -> None:
    for resp in (httpx.Response(502, text="<html>Bad gateway</html>"), httpx.Response(503, content=b""),
                 httpx.Response(429, json=[fx.gemini_error(429, "RESOURCE_EXHAUSTED", "x", fx.GEMINI_RETRY_INFO)])):
        e = await err_of(gem(lambda r, resp=resp: resp))
        assert isinstance(e, ProviderError) and e.retryable


async def test_gemini_error_delivered_inside_the_stream_after_output() -> None:
    body = fx.sse(fx.gemini_chunk("part"), fx.gemini_error(503, "UNAVAILABLE", "overloaded"))
    e = await err_of(gem(lambda r: httpx.Response(200, content=body)))
    assert e.code == ErrorCode.UNAVAILABLE and e.started_output


async def test_gemini_stream_without_a_finish_reason_is_an_error_not_a_complete_answer() -> None:
    e = await err_of(gem(lambda r: httpx.Response(200, content=fx.sse(fx.gemini_chunk("Hel")))))
    assert e.code == ErrorCode.UNAVAILABLE and e.started_output and not e.retryable
    e2 = await err_of(gem(lambda r: httpx.Response(200, content=b"")))
    assert e2.retryable and not e2.started_output


@pytest.mark.parametrize("junk", [b"data: {not json\n\n", b"data: [1,2]\n\n", b'data: {"candidates": ["x"]}\n\n'])
async def test_gemini_unreadable_events_end_the_answer_with_an_error(junk: bytes) -> None:
    """Up to RC7 they were skipped, and an answer with a gap was stored as a complete one."""
    body = fx.sse(fx.gemini_chunk("a")) + b": comment\n\n" + junk + fx.sse(fx.gemini_chunk("c", finish="STOP"))
    e = await err_of(gem(lambda r: httpx.Response(200, content=body)))
    assert e.code == ErrorCode.INTERNAL and e.started_output and not e.retryable


async def test_gemini_missing_fields_do_not_crash() -> None:
    body = fx.sse({"candidates": [{}]}, {"candidates": [{"content": {}}]}, {"candidates": [{"content": {
        "parts": [{"inlineData": {}}, "junk", {"text": "ok"}]}, "finishReason": "STOP"}]}, {"usageMetadata": "bad"})
    assert text(await run(gem(lambda r: httpx.Response(200, content=body)))) == "ok"


async def test_gemini_cancellation_stops_the_stream() -> None:
    cancel = asyncio.Event()
    body = fx.sse(fx.gemini_chunk("a"), fx.gemini_chunk("b"), fx.gemini_chunk("c", finish="STOP"))
    p = gem(lambda r: httpx.Response(200, content=body))
    got: list[Any] = []
    with pytest.raises(ProviderError) as ei:
        async for ev in p.stream_chat(req(), cancel):
            got.append(ev)
            cancel.set()
    assert ei.value.code == ErrorCode.CANCELLED and len(got) == 1


async def test_gemini_images_are_inline_data_and_remote_urls_are_refused_without_a_request() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(200, content=fx.sse(fx.gemini_chunk("seen", finish="STOP")))

    p = gem(handler)
    content = [{"type": "text", "text": "what is this"},
               {"type": "image_url", "image_url": {"url": encode_image(b"\x89PNG-bytes", "image/png")}}]
    await run(p, req(content))
    parts = sent[0]["contents"][0]["parts"]
    assert parts[0] == {"text": "what is this"}
    assert parts[1]["inline_data"]["mime_type"] == "image/png" and parts[1]["inline_data"]["data"]
    sent.clear()
    bad = [{"type": "image_url", "image_url": {"url": "http://169.254.169.254/latest/meta-data"}}]
    e = await err_of(p, req(bad))
    assert e.code == ErrorCode.BAD_REQUEST and sent == []


async def test_gemini_embeddings_batch_and_validation() -> None:
    calls: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path.endswith("/models/embedding-example:batchEmbedContents")
        body = json.loads(r.content)
        calls.append(body)
        return json_resp(200, {"embeddings": [{"values": [float(i), 1.0]} for i in range(len(body["requests"]))]})

    p = gem(handler, embedding_task_type="RETRIEVAL_DOCUMENT", embedding_dimensions=2)
    vecs = await p.embed([f"t{i}" for i in range(230)], "models/embedding-example")
    assert len(vecs) == 230 and [len(c["requests"]) for c in calls] == [100, 100, 30]
    assert calls[0]["requests"][0]["taskType"] == "RETRIEVAL_DOCUMENT"
    assert calls[0]["requests"][0]["outputDimensionality"] == 2
    short = gem(lambda r: json_resp(200, {"embeddings": [{"values": [1.0]}]}))
    with pytest.raises(ProviderError) as ei:
        await short.embed(["a", "b"], "embedding-example")
    assert ei.value.code == ErrorCode.INTERNAL
    junk = gem(lambda r: json_resp(200, {"embeddings": [{"nope": 1}]}))
    with pytest.raises(ProviderError):
        await junk.embed(["a"], "embedding-example")


async def test_gemini_rejects_malformed_model_ids_before_any_request() -> None:
    sent: list[Any] = []
    p = gem(lambda r: sent.append(r) or httpx.Response(200, content=b""))
    for bad in ("../../etc", "a/b", "m?x=1", "m:generateContent", ""):
        e = await err_of(p, req(model=bad))
        assert e.code == ErrorCode.BAD_REQUEST
    assert sent == []


# =============================================================================================================
# Ollama native API (fixtures follow the documented shape; not captured from a live server)
# =============================================================================================================
async def test_ollama_discovery_and_show() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/api/tags":
            return json_resp(200, fx.OLLAMA_TAGS)
        assert r.url.path == "/api/show" and json.loads(r.content) == {"model": "example-chat:3b"}
        return json_resp(200, fx.OLLAMA_SHOW)

    p = mk(OllamaProvider, handler, kind="ollama", base_url="http://127.0.0.1:11434")
    hs = await p.health()
    assert [m.id for m in hs.models] == ["example-chat:3b", "example-embed:latest"]
    info = await p.show("example-chat:3b")
    assert info["context_length"] == 131072 and "tools" in info["capabilities"]
    assert p.context_length_for("example-chat:3b") == 131072
    assert p.model_vision("example-chat:3b") is False
    assert p._known["example-chat:3b"].capabilities["server_reports_tools"] is True


async def test_ollama_streaming_sets_num_ctx_and_reports_usage() -> None:
    sent: list[dict[str, Any]] = []
    body = fx.ndjson(fx.ollama_chunk("Hel"), fx.ollama_chunk("lo"), fx.ollama_chunk("", done=True))

    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path == "/api/chat"
        sent.append(json.loads(r.content))
        return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=body)

    p = oll(handler, keep_alive="10m", models=[{"id": "example-chat:3b", "context_length": 8192}])
    events = await run(p, req(model="example-chat:3b", system="sys", max_tokens=50, temperature=0.1, seed=3,
                              stop=["END"], top_p=0.8))
    assert text(events) == "Hello"
    assert next(e.usage for e in events if e.type == "usage") == {"prompt_tokens": 26, "completion_tokens": 8,
                                                                  "total_tokens": 34}
    s = sent[0]
    assert s["stream"] is True and s["keep_alive"] == "10m"
    assert s["options"] == {"num_predict": 50, "temperature": 0.1, "num_ctx": 8192, "top_p": 0.8, "stop": ["END"],
                            "seed": 3}
    assert [m["role"] for m in s["messages"]] == ["system", "user"]


async def test_ollama_without_a_configured_context_requests_the_window_the_application_assumes() -> None:
    """Changed in 0.1.0rc4 (finding R4-18). RC3 asserted that no ``num_ctx`` was sent here; the prompt was then built for
    8192 tokens while the server silently cut it to its own smaller default."""
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("x", done=True)))

    provider = oll(handler)
    await run(provider)
    assert sent[0]["options"]["num_ctx"] == provider.capabilities().max_context == 8192


async def test_ollama_think_setting_is_a_request_field_not_an_option() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("ok"), fx.ollama_chunk("", done=True)))

    p = oll(handler)
    p.cfg.config["models"] = [{"id": req().model, "generation": {"think": False, "top_k": 5}}]
    await run(p, req())
    assert sent[0]["think"] is False and "think" not in sent[0]["options"] and sent[0]["options"]["top_k"] == 5


async def test_ollama_length_finish_and_images() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("cut"), fx.ollama_chunk("", done=True,
                                                                                          reason="length")))

    content = [{"type": "text", "text": "describe"},
               {"type": "image_url", "image_url": {"url": encode_image(b"img-bytes", "image/jpeg")}}]
    events = await run(oll(handler), req(content))
    assert events[-1].finish_reason == "length"
    m = sent[0]["messages"][-1]
    assert m["content"] == "describe" and len(m["images"]) == 1 and not m["images"][0].startswith("data:")
    bad = [{"type": "image_url", "image_url": {"url": "file:///etc/passwd"}}]
    e = await err_of(oll(handler), req(bad))
    assert e.code == ErrorCode.BAD_REQUEST


@pytest.mark.parametrize(("status", "body", "code", "retryable"), [
    (404, {"error": "model \"nope\" not found, try pulling it first"}, ErrorCode.BAD_REQUEST, False),
    (500, {"error": "model requires more system memory (12.0 GiB) than is available (8.0 GiB)"},
     ErrorCode.CAPACITY, False),
    (503, {"error": "server busy, please try again.  maximum pending requests exceeded"}, ErrorCode.CAPACITY, True),
    (500, {"error": "unexpected EOF"}, ErrorCode.INTERNAL, True),
    (401, {"error": "unauthorized"}, ErrorCode.AUTH, False),
    (400, {"error": "invalid options"}, ErrorCode.BAD_REQUEST, False),
])
async def test_ollama_error_mapping(status: int, body: Any, code: ErrorCode, retryable: bool) -> None:
    e = await err_of(oll(lambda r: json_resp(status, body)))
    assert (e.code, e.retryable) == (code, retryable)


async def test_ollama_error_inside_the_stream_and_early_eof() -> None:
    body = fx.ndjson(fx.ollama_chunk("part"), {"error": "llama runner process has terminated"})
    e = await err_of(oll(lambda r: httpx.Response(200, content=body)))
    assert e.started_output and e.code == ErrorCode.INTERNAL
    e2 = await err_of(oll(lambda r: httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("part")))))
    assert e2.code == ErrorCode.UNAVAILABLE and e2.started_output and not e2.retryable
    e3 = await err_of(oll(lambda r: httpx.Response(200, content=b"")))
    assert e3.retryable and not e3.started_output


async def test_ollama_embeddings_and_base_url_normalisation() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path == "/api/embed"
        n = len(json.loads(r.content)["input"])
        return json_resp(200, {"embeddings": [[0.1, 0.2]] * n})

    c = ProviderConfig(id="p", kind="ollama", display_name="p", locality="local",
                       base_url="http://127.0.0.1:11434/v1", config={"trust_env_proxy": False})
    p = OllamaProvider(c, transport=httpx.MockTransport(with_tags(handler)))
    assert p.base_url == "http://127.0.0.1:11434"
    assert await p.embed(["a", "b"], "example-embed") == [[0.1, 0.2], [0.1, 0.2]]
    bad = oll(lambda r: json_resp(200, {"embeddings": [[1.0]]}))
    with pytest.raises(ProviderError):
        await bad.embed(["a", "b"], "m")


async def test_ollama_cancellation() -> None:
    cancel = asyncio.Event()
    body = fx.ndjson(fx.ollama_chunk("a"), fx.ollama_chunk("b"), fx.ollama_chunk("", done=True))
    got = []
    with pytest.raises(ProviderError) as ei:
        async for ev in oll(lambda r: httpx.Response(200, content=body)).stream_chat(req(), cancel):
            got.append(ev)
            cancel.set()
    assert ei.value.code == ErrorCode.CANCELLED and len(got) == 1


# --- found by the RC3 targeted review ----------------------------------------------------------------------------
async def test_free_only_also_guards_embedding_requests() -> None:
    """Regression: free_only guarded chat but an embedding call to a paid model went straight through."""
    seen: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.url.path)
        if r.method == "GET":
            return json_resp(200, fx.OPENROUTER_MODELS)
        return json_resp(200, {"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    p = oai(handler, free_only=True)
    await p.health()
    seen.clear()
    with pytest.raises(ProviderError) as ei:
        await p.embed(["x"], "example/paid-model")
    assert ei.value.code == ErrorCode.POLICY and seen == []
    assert await p.embed(["x"], "example/free-model:free") == [[0.1, 0.2]]


# =============================================================================================================
# Structured output (0.1.0rc4): each API has its own field for the schema
# =============================================================================================================
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string", "maxLength": 20}}, "required": ["answer"]}


@pytest.mark.parametrize("schema", [None, SCHEMA])
async def test_the_schema_is_sent_in_the_form_of_each_api(schema: dict[str, Any] | None) -> None:
    sent: dict[str, dict[str, Any]] = {}

    def answer(name: str, content: bytes) -> Handler:
        def handle(r: httpx.Request) -> httpx.Response:
            sent[name] = json.loads(r.content)
            return httpx.Response(200, content=content)
        return handle

    r = req()
    r.response_schema = schema
    await run(oai(answer("oai", fx.sse({"choices": [{"delta": {"content": "{}"}, "finish_reason": "stop"}]}, "[DONE]"))), r)
    await run(gem(answer("gem", fx.sse(fx.gemini_chunk("{}", finish="STOP")))), r)
    await run(oll(answer("oll", fx.ndjson(fx.ollama_chunk("{}"), fx.ollama_chunk(done=True)))), r)
    if schema is None:
        assert "response_format" not in sent["oai"] and "format" not in sent["oll"]
        assert not {"responseMimeType", "responseJsonSchema"} & set(sent["gem"]["generationConfig"])
        return
    assert sent["oai"]["response_format"] == {
        "type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA}}
    assert sent["oll"]["format"] == SCHEMA
    gen = sent["gem"]["generationConfig"]
    assert gen["responseMimeType"] == "application/json"
    assert gen["responseJsonSchema"]["properties"] == {"answer": {"type": "string"}}, "string lengths are not supported"


def test_structured_output_can_be_switched_off_and_is_reported() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    assert oai(handler).accepts_schema("m") and gem(handler).accepts_schema("m") and oll(handler).accepts_schema("m")
    p = oai(handler, capabilities={"structured_output": False})
    assert not p.accepts_schema("m") and p.capabilities().report()["structured_output"] == {
        "supported": False, "source": "configured"}
