"""RC8: what the adapters do with answers that are malformed, incomplete or cost money.

EVIDENCE LEVEL: mocked HTTP (``httpx.MockTransport``) and, where named, a simulator on loopback. No external service was
contacted. Every test here was run against the RC7 code as well; docs/rc8/WORK_LOG.md says which ones failed there.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from airag.providers.base import (
    ChatRequest,
    ErrorCode,
    GenerationParams,
    ProviderConfig,
    ProviderError,
    may_repeat,
)
from airag.providers.diagnostics import diagnose
from airag.providers.gemini import GeminiProvider
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider, ollama_cloud_name
from airag.providers.registry import validate_provider_config
from conftest import login
from fixtures import office_files
from fixtures import provider_protocols as fx

Handler = Callable[[httpx.Request], httpx.Response]
DONE = b"data: [DONE]\n\n"
URLS = {"openai_compatible": "http://127.0.0.1:9/v1", "ollama": "http://127.0.0.1:11434",
        "gemini": "https://generativelanguage.googleapis.com/v1beta"}
CLASSES = {"openai_compatible": OpenAICompatibleProvider, "ollama": OllamaProvider, "gemini": GeminiProvider}


def make(kind: str, handler: Handler, *, locality: str = "local", **cfg: Any) -> Any:
    url = "https://inference.example.invalid" if locality == "cloud" else URLS[kind]
    if kind == "ollama":  # a real server can always list its models, and only those are used
        handler = (lambda inner: lambda r: inner(r) if "tags" not in r.url.path or cfg.get("own_tags") else httpx.Response(
            200, json={"models": [{"name": "m:latest"}]}))(handler)
    c = ProviderConfig(id="p", kind=kind, display_name="p", locality="cloud" if kind == "gemini" else locality, base_url=url,
                       config={"trust_env_proxy": False, **cfg})
    return CLASSES[kind](c, transport=httpx.MockTransport(handler))


async def run(p: Any, model: str = "m", **kw: Any) -> list[Any]:
    req = ChatRequest(messages=[{"role": "user", "content": "hi"}], model=model, params=GenerationParams(), **kw)
    return [e async for e in p.stream_chat(req, asyncio.Event())]


async def fails(p: Any, model: str = "m") -> ProviderError:
    with pytest.raises(ProviderError) as ei:
        await run(p, model)
    return ei.value


def text(events: list[Any]) -> str:
    return "".join(e.text for e in events if e.type == "delta")


def chunk(content: Any = None, finish: str | None = None, **delta: Any) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": ({"content": content} if content is not None else {}) | delta, "finish_reason": finish}]}


def stream(*parts: Any) -> Handler:
    body = b"".join(p if isinstance(p, bytes) else f"data: {json.dumps(p)}\n\n".encode() for p in parts)
    return lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


# --- streams ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("junk", [
    b"data: {not json\n\n", b"data: [1, 2]\n\n", b'data: {"choices": ["x"]}\n\n', b'data: {"choices": {"0": 1}}\n\n',
    b'data: {"choices": [{"delta": "text"}]}\n\n', b'data: {"choices": [{"delta": {"content": 7}}]}\n\n',
])
async def test_an_event_that_cannot_be_read_is_an_error_and_not_a_gap_in_the_answer(junk: bytes) -> None:
    e = await fails(make("openai_compatible", stream(chunk("a"), junk, chunk("c", "stop"), DONE)))
    assert e.code == ErrorCode.INTERNAL and "cannot be read" in e.message and e.started_output and not e.retryable


async def test_null_fields_empty_events_and_comments_are_no_errors() -> None:
    p = make("openai_compatible", stream({"choices": None, "usage": None, "error": None}, b"data:\n\n: ping\n\n", chunk("ok"),
                                         {"choices": [{"delta": None, "finish_reason": "stop"}]}, DONE))
    assert text(await run(p)) == "ok"


async def test_one_event_may_have_several_data_lines_and_events_need_no_empty_line_between_them() -> None:
    pretty = "".join(f"data: {line}\n" for line in json.dumps(chunk("one "), indent=1).splitlines()).encode() + b"\n"
    close = f"data: {json.dumps(chunk('two'))}\ndata: {json.dumps(chunk('', 'stop'))}\ndata: [DONE]\n".encode()
    assert text(await run(make("openai_compatible", stream(pretty, close)))) == "one two"


async def test_a_server_that_does_not_stream_is_understood() -> None:
    answer = {"id": "x", "choices": [{"index": 0, "message": {"role": "assistant", "content": "whole answer"}, "finish_reason": "length"}],
              "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}}
    for body in (json.dumps(answer), json.dumps(answer, indent=2)):
        events = await run(make("openai_compatible", lambda r, b=body: httpx.Response(200, text=b, headers={"content-type": "application/json"})))
        assert text(events) == "whole answer" and events[-1].finish_reason == "length"
        assert [e.usage["total_tokens"] for e in events if e.type == "usage"] == [3]
    e = await fails(make("openai_compatible", lambda r: httpx.Response(200, json={"error": {"code": 429, "message": "slow down"}})))
    assert e.code == ErrorCode.RATE_LIMITED
    e = await fails(make("openai_compatible", lambda r: httpx.Response(200, text='{"choices": [')))
    assert e.code == ErrorCode.INTERNAL and not e.retryable


async def test_a_refusal_and_text_in_parts_are_the_answer() -> None:
    p = make("openai_compatible", stream(chunk(refusal="I can't help with that."), chunk(finish="stop"), DONE))
    assert text(await run(p)) == "I can't help with that."
    parts = [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "yes"}]
    assert text(await run(make("openai_compatible", stream(chunk(parts, "stop"), DONE)))) == "yes"


@pytest.mark.parametrize("kind", list(CLASSES))
async def test_a_character_in_two_halves_becomes_whole(kind: str) -> None:
    """JSON writes an emoji as two \\uXXXX; some servers cut between them. Half a character cannot be stored."""
    def reply(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"models": []})
        if kind == "ollama":
            return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("a\ud83d"), fx.ollama_chunk("\ude00b\ud83d"), fx.ollama_chunk("", done=True)))
        if kind == "gemini":
            return stream(fx.gemini_chunk("a\ud83d"), fx.gemini_chunk("\ude00b\ud83d", finish="STOP"))(r)
        return stream(chunk("a\ud83d"), chunk("\ude00b\ud83d", "stop"), DONE)(r)

    said = text(await run(make(kind, reply)))
    assert said == "a\U0001f600b\ufffd" and said.encode()


async def test_an_ollama_line_that_cannot_be_read_is_an_error_but_a_cut_off_last_line_is_an_interruption() -> None:
    def server(content: bytes) -> Handler:
        return lambda r: httpx.Response(200, json={"models": []}) if r.method == "GET" else httpx.Response(200, content=content)

    good, end = fx.ndjson(fx.ollama_chunk("a")), fx.ndjson(fx.ollama_chunk("", done=True))
    e = await fails(make("ollama", server(good + b'{"message": \n' + end)))
    assert e.code == ErrorCode.INTERNAL and e.started_output
    e = await fails(make("ollama", server(good + b'{"message": {"cont')))
    assert e.code == ErrorCode.UNAVAILABLE and "ended before" in e.message


# --- repeating a request ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("failure", "sent"), [
    (httpx.ConnectError("x"), False), (httpx.ConnectTimeout("x"), False), (httpx.PoolTimeout("x"), False),
    (httpx.ReadTimeout("x"), True), (httpx.ReadError("x"), True), (httpx.RemoteProtocolError("x"), True), (httpx.WriteTimeout("x"), True),
])
async def test_only_a_request_that_never_left_is_repeated_at_a_cloud_provider(failure: Exception, sent: bool) -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise failure

    e = await fails(make("gemini", handler))
    assert e.retryable and e.maybe_processed is sent
    assert may_repeat(e, "cloud") is not sent and may_repeat(e, "local") and may_repeat(e, "private_remote")


@pytest.mark.parametrize(("status", "again"), [(429, True), (503, True), (529, True), (408, False), (500, False), (502, False), (504, False)])
async def test_which_http_errors_may_be_repeated_at_a_cloud_provider(status: int, again: bool) -> None:
    e = await fails(make("openai_compatible", lambda r: httpx.Response(status, json={"error": {"message": "x"}})))
    assert e.retryable and may_repeat(e, "cloud") is again
    if status not in (408, 529):
        g = await fails(make("gemini", lambda r: httpx.Response(status, json=fx.gemini_error(status, "", "x"))))
        assert g.retryable and may_repeat(g, "cloud") is again


def allowed(locality: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """What the owner of a cloud provider has decided (RC9): that it needs no key, and that requests may cost money, unless ``cfg`` says otherwise."""
    return {} if locality != "cloud" else ({} if "api_key_ref" in cfg else {"keyless": True}) | ({} if cfg.get("free_only") else {"may_cost": True})


def _chat(app_ctx: Any, handler: Handler, locality: str, **cfg: Any) -> tuple[Any, list[httpx.Request]]:
    client, ctx = app_ctx
    login(client)
    seen: list[httpx.Request] = []

    def server(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return handler(r)

    base = "http://127.0.0.1:9/v1" if locality != "cloud" else "https://inference.example.invalid/v1"
    ctx.providers.upsert(ProviderConfig(id="srv", kind="openai_compatible", display_name="srv", locality=locality, base_url=base,
                                        approved_classifications=["public", "private"],
                                        config={"trust_env_proxy": False, "models": [{"id": "m"}], "max_retries": 2, **allowed(locality, cfg), **cfg}))
    ctx.providers.get("srv")._transport = httpx.MockTransport(server)
    return client, seen


def _ask(client: Any) -> dict[str, Any]:
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public"}).json()
    sent = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False})
    assert sent.status_code == 200, sent.text
    return sent.json()


@pytest.mark.parametrize(("locality", "requests"), [("cloud", 1), ("local", 3)])
def test_a_chat_request_that_timed_out_is_sent_to_a_cloud_provider_once(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, locality: str,
                                                                       requests: int) -> None:
    monkeypatch.setattr("airag.providers.base.DEFAULT_RETRY_PAUSE_S", 0.0)

    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client, seen = _chat(app_ctx, handler, locality)
    m = _ask(client)
    assert m["status"] == "error" and m["error"].startswith("timeout") and len(seen) == requests
    assert ("not repeated automatically" in m["error"]) is (locality == "cloud")


def test_an_answer_with_half_a_character_is_stored(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, stream(chunk("ok \ud83d"), chunk("\ude00", "stop"), DONE), "local")
    m = _ask(client)
    assert (m["status"], m["content"]) == ("complete", "ok \U0001f600")


# --- free only ----------------------------------------------------------------------------------------------------------
def prices(**model: Any) -> Handler:
    listed = {"data": [{"id": k.replace("__", "/"), "pricing": v} for k, v in model.items()]}
    return lambda r: httpx.Response(200, json=listed) if r.method == "GET" else (
        httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}) if r.url.path.endswith("/embeddings")
        else stream(chunk("ok", "stop"), DONE)(r))


@pytest.mark.parametrize(("pricing", "free"), [
    ({"prompt": "0", "completion": "0"}, True),
    ({"prompt": 0, "completion": "0.0", "request": "0", "image": "0", "discount": 0.5}, True),
    ({"prompt": "0", "completion": "0", "request": "0.01"}, False),
    ({"prompt": "0", "completion": "0", "internal_reasoning": "0.000002"}, False),
    ({"prompt": "0", "completion": "0", "overrides": [{"prompt": "0.1"}]}, False),
    ({"prompt": "0", "completion": "0", "new_field": "unknown"}, False),
    ({"prompt": "-1", "completion": "-1"}, False),           # OpenRouter's automatic choice of a model
    ({"prompt": "0"}, False), ({}, False), (None, False),
])
async def test_free_means_that_every_price_is_zero(pricing: Any, free: bool) -> None:
    posts: list[str] = []
    answer = prices(**{"a__b:free": pricing})

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            posts.append(r.url.path)
        return answer(r)

    p = make("openai_compatible", handler, free_only=True)
    if free:
        assert text(await run(p, "a/b:free")) == "ok" and await p.embed(["x"], "a/b:free") == [[1.0]]
    else:
        assert (await fails(p, "a/b:free")).code == ErrorCode.POLICY
        with pytest.raises(ProviderError):
            await p.embed(["x"], "a/b:free")
        assert posts == []


async def test_free_only_needs_a_current_list_and_sends_nothing_without_one(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"pricing": {"prompt": "0", "completion": "0"}, "status": 200}
    posts: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(state["status"], json={"data": [{"id": "a:free", "pricing": state["pricing"]}]})
        posts.append(r.url.path)
        return stream(chunk("ok", "stop"), DONE)(r)

    clock = [1000.0]
    monkeypatch.setattr("airag.providers.openai_compatible.clock", lambda: clock[0])
    p = make("openai_compatible", handler, free_only=True)
    assert text(await run(p, "a:free")) == "ok"
    state["pricing"] = {"prompt": "0.001", "completion": "0"}   # the provider begins to charge for it
    clock[0] += 601
    e = await fails(p, "a:free")
    assert e.code == ErrorCode.POLICY and "price" in e.message and len(posts) == 1
    state.update(pricing={"prompt": "0", "completion": "0"}, status=503)
    clock[0] += 601
    e = await fails(p, "a:free")
    assert e.code == ErrorCode.POLICY and "could not be fetched" in e.message and not e.retryable and len(posts) == 1


@pytest.mark.parametrize("kind", ["gemini", "ollama"])
async def test_free_only_is_not_ignored_by_providers_that_report_no_prices(kind: str) -> None:
    posts: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "models/m" if kind == "gemini" else "m", "supportedGenerationMethods": []}]})
        posts.append(r.url.path)
        return httpx.Response(200, json={})

    p = make(kind, handler, free_only=True)
    e = await fails(p)
    assert e.code == ErrorCode.POLICY and "reports no prices" in e.message
    with pytest.raises(ProviderError):
        await p.embed(["x"], "m")
    assert posts == []


async def test_with_free_only_nothing_that_could_cost_money_is_added_to_a_request() -> None:
    sent: list[dict[str, Any]] = []
    answer = prices(m={"prompt": "0", "completion": "0"})

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            sent.append(json.loads(r.content))
        return answer(r)

    extra = {"plugins": [{"id": "web"}], "web_search_options": {}, "models": ["paid"], "service_tier": "priority", "top_k": 5}
    for free in (True, False):
        await run(make("openai_compatible", handler, free_only=free, models=[{"id": "m", "generation": extra}]))
    assert not set(sent[0]) & {"plugins", "web_search_options", "models", "service_tier"} and sent[0]["top_k"] == 5
    assert set(extra) <= set(sent[1]), "without free_only the operator decides"


def test_no_adapter_can_leave_out_the_checks_before_a_request() -> None:
    """Up to RC7 two adapters replaced the methods that contained the check for ``free_only``."""
    for cls in CLASSES.values():
        assert inspect.getattr_static(cls, "stream_chat") is inspect.getattr_static(OpenAICompatibleProvider, "stream_chat")
        assert inspect.getattr_static(cls, "embed") is inspect.getattr_static(OpenAICompatibleProvider, "embed")


# --- a local server that passes requests on -------------------------------------------------------------------------------
@pytest.mark.parametrize(("name", "cloud"), [
    ("gemma4:cloud", True), ("gpt-oss:20b-cloud", True), ("gpt-oss:20b:Cloud", True), ("me/x:cloud", True), ("x: cloud ", True),
    ("gemma4", False), ("cloud", False), ("my-cloud", False), ("nimbus-cloud:7b", False), ("host:5000/x-cloud", False), ("x:cloudy", False),
])
def test_names_that_ollama_runs_on_its_own_servers(name: str, cloud: bool) -> None:
    assert ollama_cloud_name(name) is cloud


@pytest.mark.parametrize("kind", ["ollama", "openai_compatible"])
@pytest.mark.parametrize("model", ["gemma4:cloud", "my-alias", "My-Alias", "my-alias:latest", "library/my-alias",
                                   "registry.ollama.ai/library/my-alias:latest"])
async def test_a_local_ollama_is_no_way_to_the_cloud(kind: str, model: str) -> None:
    """A local Ollama that is signed in passes some models on to ollama.com. The provider was approved as a local one."""
    posts: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "my-alias:latest", "remote_host": "https://ollama.com:443", "remote_model": "gemma4"},
                                                        {"name": "here:1b"}]})
        posts.append(r.url.path)
        return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("x"), fx.ollama_chunk("", done=True))) if kind == "ollama" else (
            stream(chunk("x", "stop"), DONE)(r))

    p = make(kind, handler, native_tags=True, own_tags=True)
    for request in (run(p, model), p.embed(["secret"], model)):
        with pytest.raises(ProviderError) as ei:
            await request
        assert ei.value.code == ErrorCode.POLICY and "ollama.com" in ei.value.message and not ei.value.retryable
    e = await fails(p, "never-heard-of")  # nothing shows where it would run
    assert e.code == ErrorCode.BAD_REQUEST and "here:1b" in e.message and "was not sent" in e.message
    assert posts == []
    assert text(await run(p, "here:1b")) == "x"
    if kind == "ollama":   # declared as what it is, it may be used
        cloud = make(kind, handler, locality="cloud", own_tags=True)
        assert text(await run(cloud, model)) == "x"


# --- requests ----------------------------------------------------------------------------------------------------------------
async def test_parameters_that_a_model_refuses_can_be_left_out() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return stream(chunk("ok", "stop"), DONE)(r)

    await run(make("openai_compatible", handler, models=[{"id": "m", "omit_params": ["temperature", "max_tokens", "stream_options"]}]))
    assert sent[0]["max_completion_tokens"] == 1024 and not {"temperature", "max_tokens", "stream_options"} & set(sent[0])
    with pytest.raises(ValueError, match="omit_params"):
        validate_provider_config(ProviderConfig(id="x", kind="openai_compatible", display_name="x", locality="local", base_url="http://127.0.0.1:9",
                                                config={"models": [{"id": "m", "omit_params": ["messages"]}]}))


@pytest.mark.parametrize("kind", ["gemini", "ollama"])
async def test_the_same_holds_for_adapters_with_names_of_their_own(kind: str) -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            sent.append(json.loads(r.content))
        return httpx.Response(500)

    params = GenerationParams(top_p=0.5, stop=["x"], seed=1)
    for omit in ([], ["temperature", "top_p", "stop", "seed", "max_tokens"]):
        p = make(kind, handler, models=[{"id": "m", "omit_params": omit}], max_retries=0)
        with pytest.raises(ProviderError):
            [e async for e in p.stream_chat(ChatRequest(messages=[{"role": "user", "content": "hi"}], model="m", params=params), asyncio.Event())]
    where, limit, names = ("generationConfig", "maxOutputTokens", {"temperature", "topP", "stopSequences", "seed"}) if kind == "gemini" else (
        "options", "num_predict", {"temperature", "top_p", "stop", "seed"})
    everything, less = (s[where] for s in sent)
    assert names <= set(everything) and not names & set(less) and less[limit] == everything[limit]


@pytest.mark.parametrize("kind", ["ollama", "openai_compatible"])
async def test_ollama_must_not_shorten_what_is_embedded(kind: str) -> None:
    """A real server (0.40.26, 2026-12-29) cuts at the end of the context through its OpenAI interface and answers 200."""
    sent: list[tuple[str, dict[str, Any]]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "m:latest"}]})
        sent.append((r.url.path, json.loads(r.content)))
        return httpx.Response(400, json={"error": "the input length exceeds the context length"})

    with pytest.raises(ProviderError) as ei:
        await make(kind, handler, native_tags=True).embed(["long"], "m")
    assert ei.value.code == ErrorCode.CONTEXT_LENGTH and sent == [("/api/embed", {"model": "m", "input": ["long"], "truncate": False})]


async def test_what_only_looks_like_ollama_is_asked_in_the_usual_way() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        if r.url.path == "/v1/embeddings":
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 2]}]})
        return httpx.Response(404, json={"error": {"message": "File Not Found", "code": 404}})

    assert await make("openai_compatible", handler, native_tags=True).embed(["a"], "m") == [[1.0, 2.0]]


async def test_ollama_must_not_drop_what_does_not_fit() -> None:
    """Without these fields the real server left out the first messages, and answered as if nothing had happened."""
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(400, json={"error": "request (3546 tokens) exceeds the available context size (1024 tokens), try increasing it"})

    e = await fails(make("ollama", handler))
    assert sent[0]["truncate"] is False and sent[0]["shift"] is False and e.code == ErrorCode.CONTEXT_LENGTH
    handler2 = "the prompt is longer than the context length currently available to the model; shorten the prompt"
    e = await fails(make("ollama", lambda r: httpx.Response(400, json={"error": handler2})))
    assert e.code == ErrorCode.CONTEXT_LENGTH


@pytest.mark.parametrize(("kind", "loaded", "status", "words"), [
    ("ollama", 8192, "ok", ""), ("ollama", 2048, "fail", "will be refused"), ("openai_compatible", 4096, "fail", "without saying so"),
    ("ollama", None, "info", "does not say"),
])
async def test_the_diagnosis_compares_the_configured_context_with_the_real_one(kind: str, loaded: int | None, status: str, words: str) -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m:latest"}]})
        if r.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "m:latest", **({"context_length": loaded} if loaded else {})}]})
        if kind == "ollama":
            return httpx.Response(200, content=fx.ndjson(fx.ollama_chunk("1 2"), fx.ollama_chunk("", done=True)))
        return stream(chunk("1 2", "stop"), DONE)(r)

    steps = await diagnose(make(kind, handler, native_tags=True, own_tags=True, models=[{"id": "m", "context_length": 8192}]), model="m", generate=True)
    by = {s.name: s for s in steps}
    assert by["model_availability"].status == by["generation"].status == "ok"
    assert by["context"].status == status and words in by["context"].detail


async def test_an_error_inside_a_successful_embedding_answer_is_reported_as_what_it_is() -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, json={"error": {"code": 429, "message": "busy"}}))
    with pytest.raises(ProviderError) as ei:
        await p.embed(["x"], "m")
    assert ei.value.code == ErrorCode.RATE_LIMITED


async def test_gemini_says_why_it_stopped_and_that_models_are_retired() -> None:
    body = {"candidates": [{"content": {"parts": [{"text": "a"}]}, "finishReason": "ESCALATION", "finishMessage": "filtered by a rule"}]}
    e = await fails(make("gemini", stream(body)))
    assert e.code == ErrorCode.POLICY and "ESCALATION" in e.message and "filtered by a rule" in e.message
    e = await fails(make("gemini", lambda r: httpx.Response(404, json=fx.gemini_error(404, "NOT_FOUND", "models/old is not found"))))
    assert e.code == ErrorCode.BAD_REQUEST and "retired" in e.message


# --- images ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("models", "provider_wide", "status"), [
    ([{"id": "m", "vision": True}], None, 200), ([{"id": "m", "vision": False}], True, 409), ([{"id": "m"}], True, 200), ([{"id": "m"}], None, 409)])
def test_whether_an_image_is_sent_depends_on_the_model(app_ctx: Any, models: list[Any], provider_wide: bool | None, status: int) -> None:
    client, ctx = app_ctx
    caps = {} if provider_wide is None else {"capabilities": {"vision": provider_wide}}
    client, seen = _chat(app_ctx, stream(chunk("a cat", "stop"), DONE), "local", models=models, **caps)
    up = client.post("/api/files", files={"file": ("cat.png", office_files.png(b"x"), "image/png")}, data={"kind": "attachment"})
    assert up.status_code == 200, up.text
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "private"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "what is it?", "attachment_ids": [up.json()["id"]], "stream": False})
    assert r.status_code == status, r.text
    if status == 200:
        assert "data:image/png;base64," in seen[-1].content.decode()
    else:
        assert "accept images" in json.dumps(r.json()) and seen == []


# --- what a real llama-server answers ----------------------------------------------------------------------------------
@pytest.mark.parametrize(("status", "message", "kind", "code"), [
    # Copied from a server built from the sources in the notebooks (2026-12-29). It uses 500 for things that are no accident.
    (500, "input (5158 tokens) is too large to process. increase the physical batch size (current batch size: 2048)", "server_error", "context_length"),
    (400, "request (23922 tokens) exceeds the available context size (8192 tokens), try increasing it", "exceed_context_size_error", "context_length"),
    (501, "This server does not support embeddings. Start it with `--embeddings`", "not_supported_error", "bad_request"),
    (500, "the current context does not support logits computation. skipping", "server_error", "bad_request"),
    (500, "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj", "server_error", "bad_request"),
    (500, "failed to allocate a buffer", "server_error", "internal"),
])
async def test_llama_cpp_refusals_are_told_from_accidents(status: int, message: str, kind: str, code: str) -> None:
    calls: list[Any] = []

    def answer(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        return httpx.Response(status, json={"error": {"code": status, "message": message, "type": kind}})

    p = make("openai_compatible", answer, max_retries=0)
    exc = await fails(p)
    assert exc.code.value == code and message[:60] in exc.message and exc.retryable == (code == "internal")
    with pytest.raises(ProviderError) as ei:
        await p.embed(["x"], "m")
    assert ei.value.code.value == code
