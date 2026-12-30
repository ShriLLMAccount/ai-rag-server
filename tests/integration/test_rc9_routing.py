"""RC9: who would be asked, what is known about limits, what a project prefers, and the presets for Groq and Cloudflare.

EVIDENCE LEVEL: simulated HTTP. The imitations of Groq and Cloudflare are written after their documentation (docs/rc9/PROVIDER_COMPATIBILITY.md says which
pages, read on 2026-12-30); no request was made to either of them, so nothing here proves that the real services behave like this.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from typing import Any

import httpx
import pytest

from airag.providers import limits
from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.openai_compatible import PRESETS, OpenAICompatibleProvider
from airag.providers.registry import RoutingError, RoutingPolicy
from conftest import login
from integration.test_grounding_modes import project
from integration.test_rc8_provider_protocols import DONE, chunk, stream, text
from integration.test_rc9_connections import add
from integration.test_rc9_costs import ask

NOW = 1_800_000_000.0


def outside(preset: str, handler: Any, monkeypatch: pytest.MonkeyPatch, **cfg: Any) -> OpenAICompatibleProvider:
    monkeypatch.setenv("SOME_KEY", "k" * 20)
    url = PRESETS[preset]["base_url"].replace("ACCOUNT_ID", "0" * 32)
    return OpenAICompatibleProvider(ProviderConfig(id=preset, kind="openai_compatible", display_name=preset, locality="cloud", base_url=url, config={
        "preset": preset, "api_key_ref": "env:SOME_KEY", "trust_env_proxy": False, "max_retries": 0, "may_cost": True, **cfg}), transport=httpx.MockTransport(handler))


async def run(p: Any, model: str = "m", **params: Any) -> list[Any]:
    return [e async for e in p.stream_chat(ChatRequest(messages=[{"role": "user", "content": "hi"}], model=model, params=GenerationParams(**params)), asyncio.Event())]


# --- Groq -------------------------------------------------------------------------------------------------------------------------
class Groq:
    """What the documentation says: which fields are refused, what is in the headers, and that Retry-After comes only with 429."""

    HEADERS = {"x-ratelimit-limit-requests": "14400", "x-ratelimit-remaining-requests": "14370", "x-ratelimit-reset-requests": "2m59.56s",
               "x-ratelimit-limit-tokens": "18000", "x-ratelimit-remaining-tokens": "17997", "x-ratelimit-reset-tokens": "7.66s"}

    def __init__(self) -> None:
        self.busy, self.bodies, self.says = False, [], ""

    def __call__(self, r: httpx.Request) -> httpx.Response:
        assert r.url.host == "api.groq.com" and r.url.path.startswith("/openai/v1/") and r.headers["authorization"] == "Bearer " + "k" * 20
        if r.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "example-8b", "object": "model", "active": True, "context_window": 131072, "max_completion_tokens": 8192}]})
        body = json.loads(r.content)
        self.bodies.append(body)
        if {"logprobs", "logit_bias", "top_logprobs"} & set(body) or any("name" in m for m in body["messages"]) or body.get("n", 1) != 1:
            return httpx.Response(400, json={"error": {"message": "this field is not supported", "type": "invalid_request_error"}})
        if body.get("stream") and "response_format" in body:  # the documentation says so, but not in which words the service does
            return httpx.Response(400, json={"error": {"message": "this combination is not supported", "type": "invalid_request_error"}})
        if self.busy:
            return httpx.Response(429, headers={**self.HEADERS, "retry-after": "7"}, json={"error": {"message": "Rate limit reached for model `example-8b`", "type": "tokens", "code": "rate_limit_exceeded"}})
        answer = stream(*([chunk(self.says, "stop")] if self.says else [chunk("Hel"), chunk("lo", "stop")]), {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11}}, DONE)(r)
        answer.headers.update(self.HEADERS)
        return answer


async def test_the_groq_preset_lists_answers_and_reports_as_documented(monkeypatch: pytest.MonkeyPatch) -> None:
    groq, heard = Groq(), {}
    p = outside("groq", groq, monkeypatch)
    models = []
    p.on_limits = lambda h, model: (heard.update(limits.from_headers(h, NOW)), models.append(model))
    assert [m.id for m in await p.discover_models()] == ["example-8b"]
    assert p.context_window("example-8b") == 131072  # its name for it is another than that of other servers
    events = await run(p, "example-8b", temperature=0.2, top_p=0.9, seed=3, max_tokens=50)
    assert text(events) == "Hello" and [e.usage["completion_tokens"] for e in events if e.type == "usage"] == [2]
    assert heard["requests"] == {"limit": 14400, "remaining": 14370, "resets_at": pytest.approx(NOW + 179.56), "seen_at": NOW}
    assert heard["tokens"]["remaining"] == 17997 and models == ["", "example-8b"]


async def test_a_full_groq_account_says_how_long_to_wait_and_nobody_steps_in(monkeypatch: pytest.MonkeyPatch) -> None:
    groq = Groq()
    groq.busy = True
    with pytest.raises(ProviderError) as e:
        await run(outside("groq", groq, monkeypatch), "example-8b")
    assert e.value.code == ErrorCode.RATE_LIMITED and e.value.retry_after_s == 7 and len(groq.bodies) == 1


async def test_the_spending_limit_of_a_groq_account_is_named_as_one(monkeypatch: pytest.MonkeyPatch) -> None:
    p = outside("groq", lambda r: httpx.Response(400, json={"error": {"message": "API access is blocked for this organization", "type": "invalid_request_error", "code": "blocked_api_access"}}), monkeypatch)
    with pytest.raises(ProviderError) as e:
        await run(p, "example-8b")
    assert e.value.code == ErrorCode.POLICY and not e.value.retryable and "a spending limit of the account (quota) is reached (400)" in e.value.message


def test_a_strict_answer_of_groq_is_asked_for_in_words_and_needs_no_refused_request(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    monkeypatch.setenv("SOME_KEY", "k" * 20)
    groq = Groq()
    groq.says = json.dumps({"quote": "The Skerry 14 weighs 84 kg", "answer": "The Skerry 14 weighs 84 kg."})
    ctx.providers.upsert(ProviderConfig(id="gq", kind="openai_compatible", display_name="gq", locality="cloud", base_url=PRESETS["groq"]["base_url"], approved_classifications=["public"],
                                        config={"preset": "groq", "api_key_ref": "env:SOME_KEY", "trust_env_proxy": False, "max_retries": 0, "may_cost": True, "models": ["example-8b"]}))
    p = ctx.providers.get("gq")
    p._transport = httpx.MockTransport(groq)
    assert not p.accepts_schema("example-8b") and outside("openai", groq, monkeypatch).accepts_schema("example-8b"), "the others are asked as before"
    pid = project(client)
    client.patch(f"/api/projects/{pid}", json={"classification": "public"}).raise_for_status()
    conv = client.post("/api/conversations", json={"project_id": pid, "classification": "public", "provider_id": "gq", "model": "example-8b", "settings": {"grounding": "strict"}}).json()
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "How heavy is the Skerry 14?", "stream": False}).raise_for_status()
    m = client.get(f"/api/conversations/{conv['id']}").json()["messages"][-1]
    assert m["status"] == "complete" and m["grounding"]["outcome"] == "answered", m
    assert len(groq.bodies) == 1 and "response_format" not in groq.bodies[0]
    assert "quote" in str(groq.bodies[0]["messages"]), "the form is described in the text"


async def test_only_free_cannot_be_shown_where_a_list_has_no_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    groq = Groq()
    with pytest.raises(ProviderError, match="reports no prices") as e:
        await run(outside("groq", groq, monkeypatch, may_cost=False, free_only=True), "example-8b")
    assert e.value.code == ErrorCode.POLICY and not groq.bodies


# --- Cloudflare -------------------------------------------------------------------------------------------------------------------
def test_the_cloudflare_address_needs_the_account(ctx: Any) -> None:
    with pytest.raises(ValueError, match="ID of your account"):
        ctx.providers.upsert(ProviderConfig(id="cf", kind="openai_compatible", display_name="cf", locality="cloud", base_url=PRESETS["cloudflare"]["base_url"],
                                            config={"preset": "cloudflare"}))


async def test_the_cloudflare_preset_answers_without_a_list_of_models(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def cloudflare(r: httpx.Request) -> httpx.Response:
        seen.append(r.url.path)
        if r.method == "GET":
            return httpx.Response(405, json={"success": False, "errors": [{"code": 7001, "message": "GET not supported for requested URI."}], "result": None})
        if r.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.6, 0.8]}]})
        return stream(chunk("Hi", "stop"), DONE)(r)

    p = outside("cloudflare", cloudflare, monkeypatch)
    h = await p.health()
    assert not h.ok and "gives no list of models" in h.detail and "enter the names" in h.detail
    assert text(await run(p, "@cf/example/model-8b")) == "Hi"
    assert await p.embed(["a"], "@cf/example/embed") == [[0.6, 0.8]]
    assert seen[-1] == f"/client/v4/accounts/{'0' * 32}/ai/v1/embeddings"


@pytest.mark.parametrize("status, code, message, kind, again", [
    (429, 3040, "Capacity temporarily exceeded, please try again.", ErrorCode.RATE_LIMITED, True),
    (410, 5028, "@cf/example/model-8b was deprecated on 2026-10-01. See the model catalog for alternatives.", ErrorCode.BAD_REQUEST, False),
    (400, 5007, "No such model @cf/example/model-8b or task", ErrorCode.BAD_REQUEST, False),
])
async def test_other_errors_of_cloudflare_say_what_is_wrong(monkeypatch: pytest.MonkeyPatch, status: int, code: int, message: str, kind: ErrorCode, again: bool) -> None:
    p = outside("cloudflare", lambda r: httpx.Response(status, json={"success": False, "errors": [{"code": code, "message": message}], "result": None}), monkeypatch)
    with pytest.raises(ProviderError) as e:
        await run(p, "@cf/example/model-8b")
    assert e.value.code == kind and e.value.retryable is again and message[:40] in e.value.message


@pytest.mark.parametrize("status, code, message", [
    (429, 3036, "You have used up your daily free allocation of 10,000 neurons. Please upgrade to Cloudflare's Workers Paid plan if you would like to continue usage."),
    (403, 5035, "This model requires a Workers Paid plan. See pricing for details."),
])
async def test_what_the_free_plan_does_not_cover_is_a_matter_of_quota_and_not_of_the_key(monkeypatch: pytest.MonkeyPatch, status: int, code: int, message: str) -> None:
    p = outside("cloudflare", lambda r: httpx.Response(status, json={"success": False, "errors": [{"code": code, "message": message}], "result": None}), monkeypatch)
    with pytest.raises(ProviderError) as e:
        await run(p, "@cf/example/model-8b")
    assert e.value.code == ErrorCode.POLICY and not e.value.retryable and "quota" in e.value.message and message[:30] in e.value.message


# --- limits -----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said, seconds", [("2m59.56s", 179.56), ("7.66s", 7.66), ("6ms", 0.006), ("1h2m", 3720), ("1d", 86400), ("soon", None), ("", None),
                                           ("-5s", None), ("12", None), ("5 minutes", None), ("9" * 40 + "h", 86400)])
def test_when_a_count_begins_again(said: str, seconds: float | None) -> None:
    assert limits.reset_in_s(said) == (pytest.approx(seconds) if seconds is not None else None)


def test_only_what_was_said_is_repeated_and_only_as_long_as_it_holds() -> None:
    assert limits.from_headers({}) == {} == limits.from_headers({"x-ratelimit-limit-requests": "many"})
    found = limits.from_headers({"x-ratelimit-limit-requests": "50", "x-ratelimit-reset-requests": "10s", "x-ratelimit-remaining-tokens": "0"}, NOW)
    assert found["requests"]["remaining"] is None and found["tokens"] == {"limit": None, "remaining": 0, "resets_at": None, "seen_at": NOW}
    assert set(limits.still_true(found, NOW + 9)) == {"requests", "tokens"} and set(limits.still_true(found, NOW + 11)) == {"tokens"}
    assert limits.still_true(found, NOW + 3601) == {}


async def test_limits_name_who_says_so_and_unknown_is_an_empty_list(ctx: Any) -> None:
    add(ctx, "local", "quiet")
    server = add(ctx, keyless=True, may_cost=True, daily_request_limit=5, daily_budget_usd=2.0, prices={"m": {"prompt": 1.0, "completion": 1.0}})
    inner = ctx.providers.get("cloud")._transport.handler

    async def telling(r: httpx.Request) -> httpx.Response:
        answer = await inner(r)
        answer.headers.update({"x-ratelimit-limit-requests": "40", "x-ratelimit-remaining-requests": "39", "x-ratelimit-reset-requests": "1h"})
        return answer

    ctx.providers.get("cloud")._transport = httpx.MockTransport(telling)
    known = ctx.providers.known_limits
    assert known(ctx.providers.get_config("quiet")) == []
    await ask(ctx.providers.get("cloud"))
    assert len(server.asked) == 1
    said, mine, money = known(ctx.providers.get_config("cloud"))
    assert (said["source"], said["limit"], said["remaining"]) == ("provider", 40, 39) and said["resets_at"] > time.time() + 3500
    assert (mine["source"], mine["what"], mine["limit"], mine["remaining"]) == ("you", "requests", 5, 4)
    assert (money["source"], money["what"], money["limit"]) == ("you", "usd", 2.0) and 1.9 < money["remaining"] < 2.0


async def test_a_person_can_ask_openrouter_for_the_limits_of_the_key(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    login(client)
    monkeypatch.setenv("SOME_KEY", "k" * 20)
    seen: list[tuple[str, str, bytes]] = []

    def openrouter(r: httpx.Request) -> httpx.Response:
        seen.append((r.method, r.url.path, r.content))
        return httpx.Response(200, json={"data": {"label": "sk-or-v1-abc...6ed", "limit": 5, "limit_remaining": 4.5, "limit_reset": "weekly", "usage": 20.1, "usage_daily": 0.5,
                                                  "usage_monthly": True, "is_management_key": False}})

    ctx.providers.upsert(ProviderConfig(id="or", kind="openai_compatible", display_name="or", locality="cloud", base_url="https://openrouter.ai/api/v1",
                                        config={"preset": "openrouter", "api_key_ref": "env:SOME_KEY", "free_only": True, "trust_env_proxy": False}))
    ctx.providers.get("or")._transport = httpx.MockTransport(openrouter)
    add(ctx, "local", "mine")
    assert client.post("/api/providers/mine/limits").status_code == 409 and client.post("/api/providers/none/limits").status_code == 404
    found = client.post("/api/providers/or/limits").json()
    assert seen == [("GET", "/api/v1/key", b"")] and found["limit_remaining"] == 4.5 and found["usage_monthly"] is None and "label" not in found
    p = next(x for x in client.get("/api/usage").json()["providers"] if x["id"] == "or")
    assert p["can_ask"] and p["limits"][0]["per"] == "weekly" and p["limits"][0]["source"] == "provider"
    client.put("/api/connections", json={"mode": "own_network"}).raise_for_status()
    assert client.post("/api/providers/or/limits").status_code == 409 and len(seen) == 1


# --- who would be asked -----------------------------------------------------------------------------------------------------------
async def test_the_explanation_says_the_same_as_the_real_choice(ctx: Any) -> None:
    """For every choice of a first provider, a fallback and a class of data: whoever ``route`` would ask has a place, and everybody else a reason or no part in it."""
    add(ctx, "local", "mine")
    add(ctx, "private_remote", "box")
    add(ctx, "cloud", "free", keyless=True, free_only=True)
    add(ctx, "cloud", "paid", keyless=True, may_cost=True)
    add(ctx, "cloud", "open", keyless=True)
    ctx.db.execute("UPDATE providers SET approved_classifications_json = '[\"public\", \"private\"]' WHERE id IN ('mine', 'box')")
    names = ["mine", "box", "free", "paid", "open", "gone"]
    for first, second, cls, local in itertools.product(names, names, ["public", "private"], [False, True]):
        policy = RoutingPolicy(provider_id=first, fallbacks=[second], local_only=local)
        try:
            real = [c.provider.id for c in ctx.providers.route(cls, policy)]
        except RoutingError:
            real = []
        told = ctx.providers.explain(cls, policy)
        assert [x["provider_id"] for x in sorted((x for x in told if x["place"] is not None), key=lambda x: x["place"])] == real
        for x in told:
            assert (x["place"] is not None) == (x["role"] != "none" and x["reason"] is None), x
    free_first = {x["provider_id"]: x for x in ctx.providers.explain("public", RoutingPolicy(provider_id="free", fallbacks=["paid"]))}
    assert "may cost money" in free_first["paid"]["reason"] and "nothing is decided" not in str(free_first["mine"]["reason"])


def test_a_project_can_name_its_providers_for_conversations_and_for_code(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    for pid in ("one", "two", "three"):
        add(ctx, "local", pid)
    p = client.post("/api/projects", json={"name": "x", "classification": "public"}).json()["id"]
    told = client.get("/api/routing", params={"project_id": p, "classification": "public"}).json()
    assert told["from"] == "first"
    client.patch(f"/api/projects/{p}", json={"settings": {"default_provider": "one", "default_model": "m", "fallbacks": ["two", "nobody"],
                                                          "for_code": {"provider_id": "three", "model": "", "fallbacks": ["one"], "other": 1}}}).raise_for_status()
    told = client.get("/api/routing", params={"project_id": p, "classification": "public"}).json()
    assert told["from"] == "project" and [(x["provider_id"], x["role"], x["place"]) for x in told["providers"][:2]] == [("one", "first", 0), ("two", "fallback", 1)]
    code = client.get("/api/routing", params={"project_id": p, "classification": "public", "use": "code"}).json()
    assert [x["provider_id"] for x in code["providers"] if x["place"] is not None] == ["three", "one"]

    talk = client.post("/api/conversations", json={"project_id": p, "classification": "public", "choose_provider": True}).json()
    work = client.post("/api/conversations", json={"project_id": p, "classification": "public", "mode": "code", "choose_provider": True}).json()
    assert (talk["provider_id"], talk["model"], talk["settings"]["fallbacks"]) == ("one", "m", ["two", "nobody"])
    assert (work["provider_id"], work["settings"]["fallbacks"]) == ("three", ["one"])
    # The class of the project counts, even if the question names a lower one, and a provider that may not receive it is not where it begins.
    client.patch(f"/api/projects/{p}", json={"classification": "private"}).raise_for_status()
    told = client.get("/api/routing", params={"project_id": p, "classification": "public"}).json()
    assert told["classification"] == "private" and told["from"] == "first" and all("not approved for private" in x["reason"] for x in told["providers"] if x["provider_id"] in ("one", "two"))
    client.patch(f"/api/projects/{p}", json={"settings": {"for_code": None, "default_provider": ""}}).raise_for_status()
    assert client.get(f"/api/projects/{p}").json()["settings"]["for_code"] is None


def test_a_choice_that_is_only_looked_at_changes_nothing_and_wrong_ones_are_refused(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    add(ctx, "local", "one")
    q = {"classification": "public", "provider_id": "one", "fallbacks": "simulated"}
    told = client.get("/api/routing", params=q).json()
    assert told["from"] == "asked" and [x["place"] for x in told["providers"][:2]] == [0, 1]
    assert client.get("/api/routing", params={**q, "local_only": True}).json()["providers"][0]["place"] == 0
    for bad in ({"classification": "secret"}, {"use": "x"}, {"provider_id": "x" * 65}):
        assert client.get("/api/routing", params={**q, **bad}).status_code in (400, 422)
    assert client.get("/api/routing", params={"project_id": "p_other"}).status_code == 404


@pytest.mark.parametrize("locality, status, asked", [("cloud", 503, True), ("cloud", 500, False), ("cloud", 504, False), ("private_remote", 502, False), ("local", 500, True)])
def test_nobody_steps_in_if_the_first_one_may_have_worked_on_the_question(app_ctx: Any, locality: str, status: int, asked: bool) -> None:
    """A fallback is asked if it is certain that the first provider did nothing. A server on this computer cannot charge, and keeps nothing."""
    client, ctx = app_ctx
    login(client)
    first = {"cloud": "https://inference.example.invalid/v1", "private_remote": "http://192.168.7.7:9931/v1", "local": "http://127.0.0.1:9/v1"}[locality]
    ctx.providers.upsert(ProviderConfig(id="srv", kind="openai_compatible", display_name="srv", locality=locality, base_url=first, approved_classifications=["public"],
                                        config={"models": ["m"], "keyless": True, "may_cost": locality == "cloud", "max_retries": 0, "trust_env_proxy": False}))
    ctx.providers.get("srv")._transport = httpx.MockTransport(lambda r: httpx.Response(status, json={"error": {"message": "broken"}}))
    second = add(ctx, "local", "second")
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public", "settings": {"fallbacks": ["second"]}}).json()
    m = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "q", "stream": False}).json()
    assert (len(second.asked) == 1) == asked and m["status"] == ("complete" if asked else "error")
    if not asked:
        assert "may have worked on the question" in m["error"] and "second" in str(client.get(f"/api/conversations/{conv['id']}").json()["messages"][-1]["routing"]["not_asked"])


def test_the_usual_test_command_is_kept_as_words(app_ctx: Any) -> None:
    client, _ = app_ctx
    login(client)
    p = client.post("/api/projects", json={"name": "x"}).json()["id"]
    save = lambda v: client.patch(f"/api/projects/{p}", json={"settings": {"test_command": v}})  # noqa: E731
    assert save("python -m pytest -k 'a or b'").json()["settings"]["test_command"] == ["python", "-m", "pytest", "-k", "a or b"]
    assert save(["pytest"]).json()["settings"]["test_command"] == ["pytest"] and save("").json()["settings"]["test_command"] == []
    assert save("pytest 'x").status_code == 400


# --- what was sent and what failed ------------------------------------------------------------------------------------------------
async def test_failures_are_kept_without_any_text_and_not_for_ever(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.providers import registry
    monkeypatch.setattr(registry, "KEEP_FAILURES", 3)
    for code in ("timeout", "cancelled", "auth", "rate_limited", "internal"):
        ctx.providers.record_result("simulated", False, error=ProviderError(ErrorCode(code), "the prompt was: my diary", provider_id="simulated", maybe_processed=code == "timeout"), model="m")
    kept = ctx.providers.failures()
    assert [f["code"] for f in kept] == ["internal", "rate_limited", "auth"] and "diary" not in str(kept)
    assert ctx.db.scalar("SELECT COUNT(*) FROM provider_failures WHERE code = 'cancelled'") == 0


async def test_the_count_of_the_last_days(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.providers import registry
    for day in (0, 1, 20):
        monkeypatch.setattr(registry, "now", lambda d=day: NOW - d * 86400)
        ctx.providers.record_result("simulated", True, usage={"prompt_tokens": 5, "completion_tokens": 7}, model="m")
    monkeypatch.setattr(registry, "now", lambda: NOW)
    days = ctx.providers.usage_days(14)
    assert [(d["requests"], d["prompt_tokens"]) for d in days] == [(1, 5), (1, 5)] and days[0]["day"] > days[1]["day"]
