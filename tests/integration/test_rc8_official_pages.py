"""RC8: what the official pages of Google, OpenRouter and Ollama say, read on 2026-12-29, and what the adapters do about it.

EVIDENCE LEVEL: mocked HTTP. The answers are the examples of the pages, and entries of OpenRouter's public list of models, which was read once
without a key. No model of either service was ever asked.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import pytest

from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, may_repeat, retry_delay
from airag.providers.diagnostics import diagnose
from integration.test_rc8_provider_protocols import DONE, _ask, _chat, chunk, fails, make, run, stream, text

ZERO = {"prompt": "0", "completion": "0"}
# From the list of 2026-12-29 (491 models, 14 of them with ``:free``), and the example of the page for prices that depend on something.
LIST = [
    {"id": "liquid/lfm-3-1.7b:free", "pricing": ZERO},
    {"id": "openrouter/free", "pricing": ZERO},
    {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
    {"id": "google/lyria-4", "pricing": ZERO | {"request": "0.1"}},
    {"id": "example/long:free", "pricing": ZERO | {"overrides": [{"min_prompt_tokens": 200000, "prompt": "0.000005", "completion": "0.00002"}]}},
    {"id": "example/no-suffix", "pricing": ZERO},
]


def openrouter(seen: list[httpx.Request], **cfg: Any) -> Any:
    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.method == "GET":
            return httpx.Response(200, json={"data": LIST})
        return stream(chunk("free answer", "stop"), DONE)(r)

    p = make("openai_compatible", handler, locality="cloud", free_only=True, max_retries=0, **cfg)
    p.base_url = "https://openrouter.ai/api/v1"
    return p


# --- OpenRouter ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("model", ["liquid/lfm-3-1.7b:free", "openrouter/free"])
async def test_a_free_model_of_openrouter_is_asked(model: str) -> None:
    seen: list[httpx.Request] = []
    assert text(await run(openrouter(seen), model)) == "free answer"
    assert [r.method for r in seen] == ["GET", "POST"]


async def test_only_these_are_shown_as_free() -> None:
    assert [m.id for m in await openrouter([]).discover_models() if m.free] == ["liquid/lfm-3-1.7b:free", "openrouter/free"]


@pytest.mark.parametrize(("model", "why"), [
    ("openrouter/auto", "reports a price"), ("google/lyria-4", "reports a price"), ("example/long:free", "reports a price"),
    # "Pricing from the top provider for this model": another provider of the same model may cost money.
    ("example/no-suffix", "':free'"), ("liquid/lfm-3-1.7b", "does not contain it")])
async def test_everything_else_there_is_refused_before_it_is_sent(model: str, why: str) -> None:
    seen: list[httpx.Request] = []
    e = await fails(openrouter(seen), model)
    assert e.code == ErrorCode.POLICY and why in e.message and [r.method for r in seen] == ["GET"]


async def test_the_rule_about_names_is_only_for_openrouter() -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, json={"data": LIST}) if r.method == "GET" else stream(chunk("ok", "stop"), DONE)(r),
             locality="cloud", free_only=True)
    assert text(await run(p, "example/no-suffix")) == "ok"


async def test_the_limit_for_free_models_says_when_it_ends_in_milliseconds() -> None:
    """It comes without ``Retry-After``. Unread, it looked like a pause of a moment, and the next request counted against the limit as well."""
    def limited(header: str) -> Any:
        return make("openai_compatible", lambda r: httpx.Response(429, headers={"X-RateLimit-Reset": header}, json={
            "error": {"code": 429, "message": "Rate limit exceeded: free-models-per-day"}}), locality="cloud")

    e = await fails(limited(str(int((time.time() + 7200) * 1000))))
    assert e.code == ErrorCode.RATE_LIMITED and 7190 < (e.retry_after_s or 0) <= 7200 and retry_delay(e) is None
    e = await fails(limited(str(int(time.time() + 600))))  # others give seconds
    assert 590 < (e.retry_after_s or 0) <= 600
    for unclear in ("30", "1m30s", "soon", "-1", "9" * 40, str(int(time.time()) - 60)):  # the last one is over
        assert (await fails(limited(unclear))).retry_after_s is None


def test_such_a_question_is_not_repeated_and_the_time_is_shown(app_ctx: Any) -> None:
    at = str(int((time.time() + 7200) * 1000))
    client, seen = _chat(app_ctx, lambda r: httpx.Response(429, headers={"X-RateLimit-Reset": at}, json={"error": {"message": "free-models-per-day"}}), "cloud",
                         max_retries=5)
    m = _ask(client)
    assert m["status"] == "error" and sum(r.method == "POST" for r in seen) == 1
    state = next(p for p in client.get("/api/providers").json() if p["id"] == "srv")["status"]
    assert state["state"] == "rate_limited" and 7000 < state["retry_in_s"] <= 7200


async def test_a_budget_that_is_used_up_is_not_a_wrong_key() -> None:
    body = {"error": {"code": 403, "message": "Budget limit exceeded (weekly limit). $52.00 of $50.00 used; resets 2026-10-12T00:00:00.000Z.",
                      "metadata": {"limit_source": "openrouter_guardrail_budget", "resets_at": "2026-10-12T00:00:00.000Z"}}}
    e = await fails(make("openai_compatible", lambda r: httpx.Response(403, json=body), locality="cloud"))
    assert e.code == ErrorCode.POLICY and "spending limit" in e.message and not may_repeat(e, "cloud")
    for other in ({"error": {"code": 403, "message": "not available in your region"}}, {"error": {"code": 403, "message": "no", "metadata": "x"}}):
        assert (await fails(make("openai_compatible", lambda r, b=other: httpx.Response(403, json=b)))).code == ErrorCode.AUTH


async def test_an_error_in_the_middle_and_a_second_end_with_the_costs() -> None:
    mid = b'data: {"id":"gen-abc123","object":"chat.completion.chunk","model":"m","provider":"OpenAI","error":{"code":429,"message":"Rate limit exceeded",' \
          b'"metadata":{"error_type":"rate_limit_exceeded"}},"choices":[{"index":0,"delta":{"content":""},"finish_reason":"error"}]}\n\n'
    e = await fails(make("openai_compatible", stream(chunk("half an "), mid), locality="cloud"))
    assert e.started_output and "Rate limit exceeded" in e.message
    twice = stream(b": OPENROUTER PROCESSING\n\n", chunk("whole answer"), chunk("", "stop"), chunk("", "stop") | {"usage": {"prompt_tokens": 3, "completion_tokens": 2}}, DONE)
    events = await run(make("openai_compatible", twice, locality="cloud"))
    assert text(events) == "whole answer" and [ev.type for ev in events][-2:] == ["usage", "done"]


async def test_a_content_filter_of_the_account_is_not_a_wrong_key() -> None:
    body = {"error": {"code": 403, "message": "Request blocked: prompt injection patterns detected", "metadata": {"patterns": ["ignore previous"]}}}
    e = await fails(make("openai_compatible", lambda r: httpx.Response(403, json=body), locality="cloud"))
    assert e.code == ErrorCode.POLICY and "refused the content" in e.message


async def test_a_full_budget_for_running_requests_passes_and_an_empty_balance_does_not() -> None:
    def said(source: str, headers: dict[str, str]) -> Any:
        return make("openai_compatible", lambda r: httpx.Response(402, headers=headers, json={"error": {
            "code": 402, "message": "In-flight budget exhausted", "metadata": {"limit_source": source}}}), locality="cloud")

    e = await fails(said("openrouter_in_flight_budget", {"Retry-After": "5"}))
    assert e.code == ErrorCode.RATE_LIMITED and e.retry_after_s == 5 and not e.maybe_processed
    e = await fails(said("openrouter_credits", {}))
    assert e.code == ErrorCode.POLICY and not e.retryable


async def test_a_request_that_never_fits_into_a_limit_is_not_repeated() -> None:
    for header, again in (("false", False), ("true", True)):
        e = await fails(make("openai_compatible", lambda r, h=header: httpx.Response(429, headers={"X-Should-Retry": h}, json={
            "error": {"code": 429, "message": "tokens per minute"}}), locality="cloud"))
        assert e.code == ErrorCode.RATE_LIMITED and e.retryable is again


@pytest.mark.parametrize("kind", ["openai_compatible", "gemini"])
async def test_strange_hints_in_an_error_do_no_harm(kind: str) -> None:
    for error in ({"retry_after": 10 ** 400}, {"metadata": {"retry_after": 10 ** 400}}, {"metadata": 7}, {"details": [{"violations": 5}, {"violations": {"a": 1}}, 3]}):
        e = await fails(make(kind, lambda r, more=error: httpx.Response(429, json={"error": {"code": 429, "message": "slow down", **more}}), locality="cloud"))
        assert e.code == ErrorCode.RATE_LIMITED and "slow down" in e.message and e.retry_after_s is None


# --- Gemini ----------------------------------------------------------------------------------------------------------------------
async def sent_to_gemini(model: str, listed: dict[str, Any] | None = None, **cfg: Any) -> dict[str, Any]:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"models": [{"name": f"models/{model}", "supportedGenerationMethods": ["generateContent"], **(listed or {})}]})
        seen.append(r)
        return stream({"candidates": [{"content": {"parts": [{"text": "yes"}]}, "finishReason": "STOP"}]})(r)

    p = make("gemini", handler, **cfg)
    if listed is not None:
        await p.discover_models()
    assert text(await run(p, model)) == "yes"
    return dict(json.loads(seen[0].content)["generationConfig"])


@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-4-neon", "gemini-helium", "gemini-flash-latest", "models/gemini-3-flash-preview"])
async def test_newer_models_get_no_temperature(model: str) -> None:
    """"Remove these parameters from your requests": they are ignored now, and later models may refuse them."""
    assert "temperature" not in await sent_to_gemini(model)


@pytest.mark.parametrize("model", ["gemini-2.5-flash", "gemini-2.0-flash", "gemma-4-27b-it"])
async def test_older_ones_do(model: str) -> None:
    assert "temperature" in await sent_to_gemini(model)


async def test_somebody_who_writes_it_into_the_settings_gets_it_sent() -> None:
    assert (await sent_to_gemini("gemini-helium", models=[{"id": "gemini-helium", "generation": {"temperature": 1.0}}]))["temperature"] == 1.0


@pytest.mark.parametrize(("model", "listed", "room"), [
    ("gemini-helium", None, True), ("gemini-2.5-flash", None, True), ("gemini-2.0-flash", None, False), ("gemma-4-27b-it", None, False),
    ("gemini-helium", {"thinking": False}, False), ("gemma-4-27b-it", {"thinking": True}, True)])
async def test_there_is_room_for_the_thoughts(model: str, listed: dict[str, Any] | None, room: bool) -> None:
    """The limit counts the thoughts and does not shorten them: with 1024 there was nothing but thoughts, and they are charged all the same."""
    assert (await sent_to_gemini(model, listed))["maxOutputTokens"] == 1024 + (8192 if room else 0)


@pytest.mark.parametrize(("model", "conf", "sent"), [
    ("gemini-2.5-flash-lite", None, 1024), ("gemini-2.5-flash-lite", {"thinkingBudget": 512}, 1536), ("gemini-2.5-flash", {"thinkingBudget": 0}, 1024),
    ("gemini-2.5-flash", {"thinkingBudget": -1}, 9216), ("gemini-helium", {"thinkingLevel": "LOW"}, 9216)])
async def test_no_room_if_it_does_not_think(model: str, conf: Any, sent: int) -> None:
    own = {"models": [{"id": model, "generation": {"thinkingConfig": conf}}]} if conf else {}
    assert (await sent_to_gemini(model, {"thinking": True}, **own))["maxOutputTokens"] == sent


@pytest.mark.parametrize("written", ["models/gemini-helium", "gemini-helium"])
@pytest.mark.parametrize("asked", ["models/gemini-helium", "gemini-helium"])
async def test_the_settings_of_a_model_count_however_its_name_is_written(written: str, asked: str) -> None:
    p = make("gemini", lambda r: httpx.Response(500), models=[{"id": written, "max_output_tokens": 2000}])
    assert p._payload(ChatRequest(messages=[{"role": "user", "content": "hi"}], model=asked, params=GenerationParams()))["generationConfig"]["maxOutputTokens"] == 2000


@pytest.mark.parametrize(("model", "generation", "tokens", "temperature"), [
    ("gemini-helium", {}, 9216, False), ("gemini-helium", {"reasoning_effort": "none"}, 1024, False), ("gemini-2.0-flash", {}, 1024, True)])
async def test_the_same_holds_behind_the_other_interface(model: str, generation: dict[str, Any], tokens: int, temperature: bool) -> None:
    req = ChatRequest(messages=[{"role": "user", "content": "hi"}], model=model, params=GenerationParams(top_p=0.9))
    p = make("openai_compatible", lambda r: httpx.Response(500), locality="cloud", preset="gemini", models=[{"id": model, "generation": generation}])
    sent = p._payload(req, True)
    assert sent["max_tokens"] == tokens and ("temperature" in sent) is temperature and ("top_p" in sent) is temperature
    other = make("openai_compatible", lambda r: httpx.Response(500), locality="cloud")._payload(req, True)
    assert other["max_tokens"] == 1024 and "temperature" in other


async def test_a_test_that_ends_in_thoughts_names_the_tokens_that_were_used() -> None:
    thoughts = stream({"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}], "usageMetadata": {"promptTokenCount": 9, "thoughtsTokenCount": 9192}})
    p = make("gemini", lambda r: thoughts(r) if r.method == "POST" else httpx.Response(200, json={"models": [
        {"name": "models/gemini-helium", "supportedGenerationMethods": ["generateContent"]}]}))
    step = next(s for s in await diagnose(p, model="gemini-helium", generate=True) if s.name == "generation")
    assert step.status == "info" and "9192 tokens" in step.detail


async def test_but_never_more_than_the_model_or_the_owner_allows() -> None:
    assert (await sent_to_gemini("gemini-helium", {"outputTokenLimit": 4096}))["maxOutputTokens"] == 4096
    assert (await sent_to_gemini("gemini-helium", models=[{"id": "gemini-helium", "max_output_tokens": 2000}]))["maxOutputTokens"] == 2000


async def test_an_empty_balance_does_not_pass_by_waiting() -> None:
    """The page gives it the status RESOURCE_EXHAUSTED, the same as a limit per minute."""
    e = await fails(make("gemini", lambda r: httpx.Response(402, json={"error": {
        "code": 402, "status": "RESOURCE_EXHAUSTED", "message": "Your Prepay credit balance is depleted."}})))
    assert e.code == ErrorCode.POLICY and not e.retryable and "402" in e.message and "depleted" in e.message


async def test_a_project_that_has_to_be_verified_is_named() -> None:
    e = await fails(make("gemini", lambda r: httpx.Response(403, json={"error": {
        "code": 403, "status": "PERMISSION_DENIED", "message": "Your project has been denied access",
        "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "FREE_TIER_VERIFICATION_REQUIRED"}]}})))
    assert e.code == ErrorCode.AUTH and e.message.startswith("authentication failed (403: FREE_TIER_VERIFICATION_REQUIRED): Your project")


async def test_the_newer_embedding_model_has_no_task_type() -> None:
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return httpx.Response(200, json={"embeddings": [{"values": [1.0, 0.0]}] * len(json.loads(r.content)["requests"])})

    p = make("gemini", handler, embedding_task_type="RETRIEVAL_DOCUMENT")
    with pytest.raises(Exception, match="only for gemini-embedding-001") as ei:
        await p.embed(["a"], "gemini-embedding-2")
    assert "Nothing was sent" in str(ei.value) and not seen
    assert len(await p.embed(["a", "b"], "gemini-embedding-001")) == 2
    assert json.loads(seen[0].content)["requests"][1]["taskType"] == "RETRIEVAL_DOCUMENT"
    # Several texts in one request would become one common vector; each has a request of its own in the batch.
    await make("gemini", handler).embed(["a", "b"], "gemini-embedding-2")
    assert [len(r["content"]["parts"]) for r in json.loads(seen[1].content)["requests"]] == [1, 1]


# --- Ollama ----------------------------------------------------------------------------------------------------------------------
async def test_a_refusal_by_ollama_says_why() -> None:
    e = await fails(make("ollama", lambda r: httpx.Response(403, json={"error": "ollama cloud is disabled: remote inference is unavailable"})))
    assert e.code == ErrorCode.AUTH and "cloud is disabled" in e.message
