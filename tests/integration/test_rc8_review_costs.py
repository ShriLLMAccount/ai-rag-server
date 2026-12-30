"""RC8: findings of the internal review about costs. Nothing that may be charged is sent twice, unannounced or uncounted.

EVIDENCE LEVEL: mocked HTTP; no external service was contacted and no real price list was read.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.providers import costs, http_common
from airag.providers.base import ErrorCode, ProviderConfig, may_repeat
from airag.providers.openai_compatible import OpenAICompatibleProvider
from conftest import login, sse_events
from integration.test_rc8_provider_protocols import (
    DONE,
    _ask,
    _chat,
    chunk,
    fails,
    make,
    prices,
    run,
    stream,
    text,
)

FREE = {"prompt": "0", "completion": "0"}


def posts(seen: list[httpx.Request]) -> int:
    return sum(r.method == "POST" for r in seen)


def used(ctx: Any, pid: str = "srv") -> int:
    return int(ctx.providers.usage_today(pid)["requests"])


def paid(ctx: Any, seen: list[Any], pid: str = "paid", **cfg: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id=pid, kind="openai_compatible", display_name=pid, locality="cloud", base_url=f"https://{pid}.example.invalid/v1",
                                        approved_classifications=["public", "private"], config={"models": ["expensive"], "max_retries": 0, "keyless": True, "may_cost": True, **cfg}))

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return stream(chunk("paid answer", "stop"), DONE)(r)

    ctx.providers.get(pid)._transport = httpx.MockTransport(handler)


# --- once the provider has said 200, a model may have worked --------------------------------------------------------------
@pytest.mark.parametrize("kind", ["openai_compatible", "gemini"])
@pytest.mark.parametrize("code", [429, 500, 503])
async def test_an_error_inside_an_answer_is_not_repeated_at_a_cloud_provider(kind: str, code: int) -> None:
    thoughts = chunk(reasoning="thinking for a long time") if kind == "openai_compatible" else {
        "candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}], "usageMetadata": {"promptTokenCount": 9, "thoughtsTokenCount": 5000}}
    e = await fails(make(kind, stream(thoughts, {"error": {"code": code, "status": "UNAVAILABLE", "message": "the model's host went away"}}), locality="cloud"))
    assert e.maybe_processed and not may_repeat(e, "cloud")


def test_an_error_inside_an_answer_leads_to_one_request(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("airag.providers.base.DEFAULT_RETRY_PAUSE_S", 0.0)
    client, seen = _chat(app_ctx, stream(chunk(reasoning="hm"), {"error": {"code": 503, "message": "provider disconnected"}}), "cloud")
    m = _ask(client)
    assert posts(seen) == 1 and "not repeated automatically" in m["error"]


# --- every request is counted, and only those that were sent -------------------------------------------------------------------
def test_repeated_requests_count_and_the_limit_holds_between_them(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("airag.providers.base.DEFAULT_RETRY_PAUSE_S", 0.0)
    client, seen = _chat(app_ctx, lambda r: httpx.Response(429, json={"error": {"message": "slow down"}}), "cloud", max_retries=5, daily_request_limit=2)
    m = _ask(client)
    assert posts(seen) == used(app_ctx[1]) == 2 and "your limit of 2 requests a day" in m["error"]


def test_the_requests_of_a_test_count_and_stop_at_the_limit(app_ctx: Any) -> None:
    client, seen = _chat(app_ctx, stream(chunk("1 2 3", "stop"), DONE), "cloud", daily_request_limit=3)
    for _ in range(2):
        assert client.post("/api/providers/srv/diagnose", json={"generate": True, "extended": True, "model": "m"}).status_code == 200
    assert posts(seen) == used(app_ctx[1]) == 3


def test_what_was_not_sent_is_not_counted(app_ctx: Any) -> None:
    client, seen = _chat(app_ctx, prices(m={"prompt": "1", "completion": "1"}), "cloud", free_only=True)
    m = _ask(client)
    assert "price" in m["error"] and posts(seen) == used(app_ctx[1]) == 0


async def test_requests_for_embeddings_count(ctx: Any) -> None:
    seen: list[Any] = []
    paid(ctx, seen)
    p = ctx.providers.get("paid")
    p._transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}))
    await p.embed(["x"], "expensive")
    assert used(ctx, "paid") == 1


# --- free only -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("usage", "cost"), [({"cost": 0.42}, 0.42), ({"cost": "0.1"}, 0.1), ({"cost": 0}, 0), ({"cost": True}, 0), ({"cost": "x"}, 0),
                                             ({"cost": float("nan")}, 0), ({"cost": 10**400}, 0), ({}, 0), (None, 0)])
def test_the_cost_that_a_provider_reports(usage: Any, cost: float) -> None:
    assert (costs.cost_of(usage) or 0) == cost


def test_a_reported_cost_stops_a_provider_that_may_only_be_free(app_ctx: Any) -> None:
    """The list said that the model is free, and the answer says that it was charged."""
    listed = prices(m=FREE)
    answer = stream({**chunk("hi"), "model": "vendor/expensive"}, {**chunk("", "stop"), "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.42}}, DONE)
    client, seen = _chat(app_ctx, lambda r: listed(r) if r.method == "GET" else answer(r), "cloud", free_only=True)
    ctx = app_ctx[1]
    m = _ask(client)
    assert m["content"] == "hi" and posts(seen) == 1

    def shown() -> dict[str, Any]:
        return next(p for p in client.get("/api/providers").json() if p["id"] == "srv")

    s = shown()["status"]
    assert s["state"] == "charged" and "0.42" in s["last_error"]
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "again", "stream": False})
    assert r.status_code == 409 and "reported a cost" in json.dumps(r.json()) and posts(seen) == 1
    assert client.post("/api/providers/srv/diagnose", json={"generate": True}).status_code == 409 and posts(seen) == 1
    ctx.providers._providers.clear()                        # a restart does not forget it
    assert shown()["status"]["state"] == "charged"
    p = shown()
    body = {k: p[k] for k in ("id", "kind", "display_name", "locality", "base_url", "approved_classifications", "enabled", "priority", "config")}
    # Until RC9, saving the entry ended the stop. Now only the explicit word does: an entry is saved for many reasons.
    assert client.put("/api/providers/srv", json={**body, "display_name": "Other"}).status_code == 200 and shown()["status"]["state"] == "charged"
    assert client.post("/api/providers/srv/costs/acknowledge").status_code == 200
    assert shown()["status"]["state"] != "charged"


def test_another_model_than_the_one_asked_is_mentioned(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, stream({**chunk("hi", "stop"), "model": "vendor/other"}, DONE), "cloud")
    _ask(client)
    cid = client.get("/api/conversations").json()[0]["id"]
    assert client.get(f"/api/conversations/{cid}").json()["messages"][-1]["routing"]["served_model"] == "vendor/other"


async def test_the_age_of_the_price_list_includes_the_time_asleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """``time.monotonic`` stands still while a laptop sleeps: a list from Friday looked a minute old on Monday."""
    assert http_common.clock() == pytest.approx(http_common.time.clock_gettime(http_common.time.CLOCK_BOOTTIME), abs=1)
    price, sent = {"prompt": "0"}, []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "a:free", "pricing": {**price, "completion": "0"}}]})
        sent.append(1)
        return stream(chunk("ok", "stop"), DONE)(r)

    p = make("openai_compatible", handler, free_only=True)
    assert text(await run(p, "a:free")) == "ok"
    price["prompt"], real = "0.01", http_common.time.clock_gettime
    monkeypatch.setattr(http_common.time, "clock_gettime", lambda c: real(c) + 3 * 86400)
    assert "price" in (await fails(p, "a:free")).message and len(sent) == 1


@pytest.mark.parametrize("entries", [
    [{"id": "a", "pricing": {"prompt": "1", "completion": "1"}}, {"id": "a", "pricing": FREE}], [{"id": "a", "pricing": FREE}, {"id": "a", "pricing": {"prompt": "1", "completion": "1"}}],
    [{"id": "a", "pricing": FREE}, {"id": "a"}], [{"id": "a", "pricing": {"prompt": [], "completion": []}}], [{"id": "a", "pricing": {"prompt": {}, "completion": {}}}]])
async def test_a_contradictory_or_empty_price_is_not_free(entries: list[Any]) -> None:
    e = await fails(make("openai_compatible", lambda r: httpx.Response(200, json={"data": entries}), free_only=True), "a")
    assert e.code == ErrorCode.POLICY


@pytest.mark.parametrize("where", ["beside", "misspelled"])
def test_free_only_in_the_wrong_place_is_not_overlooked(app_ctx: Any, tmp_path: Path, where: str) -> None:
    client, ctx = app_ctx
    login(client)
    f = tmp_path / "providers.toml"
    f.write_text('[[providers]]\nid = "orf"\nkind = "openai_compatible"\nlocality = "cloud"\n' + ("free_only = true\n" if where == "beside" else "")
                 + '[providers.config]\npreset = "openrouter"\nmodels = ["vendor/paid"]\n' + ("free-only = true\n" if where == "misspelled" else ""))
    ctx.providers.load_file(str(f))
    p = next(p for p in client.get("/api/providers").json() if p["id"] == "orf")
    assert p["enabled"] is False and p["status"]["state"] == "unusable" and "free" in p["status"]["last_error"]
    assert ctx.providers.get_config("simulated").enabled                 # the others go on
    body = {"id": "x", "kind": "openai_compatible", "display_name": "x", "locality": "cloud", "config": {"preset": "openrouter"}}
    wrong = {**body, "free_only": True} if where == "beside" else {**body, "config": {"preset": "openrouter", "free-only": True}}
    assert client.put("/api/providers/x", json=wrong).status_code in (400, 422) and ctx.providers.get_config("x") is None


def test_after_free_only_no_provider_that_may_cost_money_steps_in(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, prices(m=FREE), "cloud", free_only=True, daily_request_limit=1)
    ctx, sent = app_ctx[1], []
    paid(ctx, sent)
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public", "settings": {"fallbacks": ["paid"]}}).json()
    url = f"/api/conversations/{conv['id']}/messages"
    assert client.post(url, json={"content": "one", "stream": False}).json()["status"] == "complete"
    r = client.post(url, json={"content": "two", "stream": False})
    assert r.status_code == 409 and "may cost money" in r.json()["detail"]["reasons"]["paid"] and not sent


def test_the_reason_for_another_provider_is_shown_and_kept(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, stream(chunk("first", "stop"), DONE), "cloud", daily_request_limit=1)
    ctx, sent = app_ctx[1], []
    paid(ctx, sent)
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public", "settings": {"fallbacks": ["paid"]}}).json()
    url = f"/api/conversations/{conv['id']}"
    for n in range(2):
        events = sse_events(client.post(f"{url}/messages", json={"content": f"question {n}"}).text)
        said = next(e for e in events if e["type"] == "meta")["passed_over"]
        kept = client.get(url).json()["messages"][-1]["routing"]["passed_over"]
        assert said == kept and (said == {"srv": "daily request limit reached"} if n else said == {})
    assert len(sent) == 1


def test_a_fallback_after_an_error_says_which_one(app_ctx: Any) -> None:
    # 503: refused, so it is certain that nothing was done. Since RC9 nobody else is asked after a 500 (test_rc9_routing.py).
    client, _ = _chat(app_ctx, lambda r: httpx.Response(503, json={"error": {"message": "broken"}}), "cloud", max_retries=0)
    ctx = app_ctx[1]
    paid(ctx, [])
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public", "settings": {"fallbacks": ["paid"]}}).json()
    events = sse_events(client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "q"}).text)
    assert "503" in next(e for e in events if e["type"] == "fallback")["passed_over"]["srv"]


# --- the test picks no model that nobody chose ----------------------------------------------------------------------------------
def test_a_test_at_a_cloud_provider_does_not_choose_a_model(app_ctx: Any) -> None:
    client, seen = _chat(app_ctx, lambda r: httpx.Response(200, json={"data": [{"id": "expensive-one"}, {"id": "cheap-one"}]}), "cloud", models=[])
    r = client.post("/api/providers/srv/diagnose", json={"generate": True, "extended": True}).json()
    step = next(s for s in r["steps"] if s["name"] == "generation")
    assert posts(seen) == 0 and step["status"] == "skipped" and "choose one from the list" in step["detail"]


# --- after a restart ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("locality", ["cloud", "local"])
async def test_a_review_that_was_interrupted_asks_a_cloud_provider_again_only_when_it_is_resumed(ctx: Any, locality: str) -> None:
    ctx.auth.create_user("bob", "correct-horse-battery-staple")
    uid = ctx.db.scalar("SELECT id FROM users WHERE username='bob'")
    cfg = ProviderConfig(id="r", kind="openai_compatible", display_name="r", locality=locality, base_url="https://r.example.invalid/v1" if locality == "cloud" else "http://127.0.0.1:9/v1",
                         approved_classifications=["public"], config={"models": ["m"], "keyless": True, "may_cost": True})
    ctx.providers.upsert(cfg)
    orch = ctx.orchestrator
    definition = {"stages": [{"name": "independent", "type": "independent", "reviewers": [{"key": "a", "role": "code_reviewer", "provider_id": "r", "model": "m"}]}],
                  "budget": {"max_model_requests": 10, "max_runtime_s": 600, "max_context_tokens": 20000, "max_parallel": 1, "max_attempts_per_step": 1, "max_cost_usd": None}}
    run_id = orch.create_run(uid, orch.ensure_builtin(), project_id=None, title="t", target={"text": "x = 1"}, classification="public", definition=definition, instructions="")["id"]
    ctx.db.execute("UPDATE workflow_steps SET status='running'")
    ctx.db.execute("UPDATE workflow_runs SET status='running'")
    orch.recover_on_startup()
    r = orch.get_run(uid, run_id)
    if locality == "local":
        assert r["status"] == "pending"
        return
    assert r["status"] == "paused" and "not repeated by itself" in r["error"] and r["steps"][0]["status"] == "failed"
    assert orch.resume(uid, run_id)["status"] == "pending"


async def test_the_agent_asks_before_it_repeats_a_request_that_was_worked_on(ctx: Any) -> None:
    from fixtures.agent_harness import PLAN, TEST_COMMAND, Harness
    from integration.test_agent_native_tools import CHANGE, call, server, swallowed

    h, seen = Harness(ctx), []
    cfg = ProviderConfig(id="srv", kind="openai_compatible", display_name="srv", base_url="https://srv.example.invalid/v1", locality="cloud",
                         approved_classifications=["public", "private"], config={"models": [{"id": "m", "context_length": 32000}], "max_retries": 0, "keyless": True, "may_cost": True})
    ctx.providers.upsert(cfg)
    ctx.providers.get("srv")
    ctx.providers._providers["srv"] = OpenAICompatibleProvider(cfg, transport=server([PLAN, swallowed(3000), call("propose_changes", CHANGE)], seen))
    r = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert len(seen) == 2 and r["state"] == "BLOCKED" and "one more request" in json.dumps(r["blocked"] if "blocked" in r else r)
