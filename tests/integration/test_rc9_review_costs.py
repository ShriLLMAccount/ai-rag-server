"""RC9, first internal review (docs/rc9/REVIEW_FINDINGS.md, part 1): what could cost money although nobody had agreed to it.

EVIDENCE LEVEL: simulated HTTP inside this process; no provider was contacted. Without the corrections 31 of these 34 cases fail; the other three show what must stay as it was.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.core import embedding
from airag.evaluation.service import EvaluationError
from airag.providers import costs
from airag.providers import openai_compatible as oc
from airag.providers.base import ProviderConfig, ProviderError
from airag.providers.diagnostics import diagnose
from airag.providers.registry import RoutingError, RoutingPolicy
from conftest import make_settings
from integration.test_rc9_costs import DONE, PAID, USAGE, Server, add, ask, chunk, kinds, refused, req, rows

OPENROUTER = "https://openrouter.ai/api/v1"
ONE = {"m": {"prompt": 1, "completion": 2}}


def stream(*parts: Any) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"".join(f"data: {json.dumps(x)}\n\n".encode() for x in parts))


# --- F1: an evaluation, and the embedding model that it uses ------------------------------------------------------------------------------
class WithVectors(Server):
    async def __call__(self, r: httpx.Request) -> httpx.Response:
        if r.method == "POST" and r.url.path.endswith("/embeddings"):
            texts = json.loads(r.content)["input"]
            self.asked.append({"input": texts})
            return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.0, float(i % 7), 0.5]} for i in range(len(texts))], "usage": {"prompt_tokens": sum(map(len, texts)) // 4}})
        return await super().__call__(r)


def evaluation(ctx: Any, *, price: float, **more: Any) -> tuple[Any, WithVectors, dict[str, Any], str]:
    """A model on this computer that answers, and an embedding model outside that costs ``price`` for a million tokens."""
    uid = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True).id
    e, chat = WithVectors(), Server()
    add(ctx, e, "emb", url="https://embed.example.invalid/v1", may_cost=True, models=["e"], prices={"e": {"prompt": price, "completion": 0}})
    ctx.providers.upsert(ProviderConfig(id="here", kind="openai_compatible", display_name="here", locality="local", base_url="http://127.0.0.1:9/v1", approved_classifications=["public"],
                                        config={"models": ["m"], "max_retries": 0, "trust_env_proxy": False}))
    ctx.providers.get("here")._transport = httpx.MockTransport(chat)
    ctx.retrieval.embedder = embedding.build(embedding.EmbeddingChoice("provider", "emb", "e"), ctx.providers, ctx.settings.retrieval)
    return ctx.evaluations, e, {"dataset": "harbour-development", "provider_id": "here", "grounding": "assisted", "embedder": "installation", **more}, uid


async def test_the_preview_of_an_evaluation_counts_a_paid_embedding_model(ctx: Any) -> None:
    ev, _, body, _ = evaluation(ctx, price=1000)
    p = ev.preview(body)
    assert p["evidence"] == "local" and p["outside"] == ["emb"]
    assert p["cost"]["kind"] == "estimated" and p["cost"]["usd"] > 0 and "emb (embeddings)" in p["cost"]["text"]
    e = ctx.providers.get_config("emb")
    e.config.pop("prices")
    ctx.providers.upsert(e)
    assert ev.preview(body)["cost"]["kind"] == "unknown"
    e.config.pop("may_cost")
    ctx.providers.upsert(e)
    assert "embedding model cannot be used" in ev.preview(body)["refused"]


async def test_the_limit_of_an_evaluation_holds_for_its_embeddings(ctx: Any) -> None:
    ev, e, body, uid = evaluation(ctx, price=100_000, max_cost_usd=0.05)
    r = ev.create(uid, {**body, "token": ev.preview(body)["token"]})
    await asyncio.wait_for(ev.wait(r["id"]), 50)
    g = ev.get(uid, r["id"])
    assert g["status"] == "paused" and e.asked == [], "one request would have cost more than the limit"
    await ev.aclose()


async def test_the_command_asks_before_text_leaves_for_embeddings(ctx: Any, capsys: pytest.CaptureFixture[str]) -> None:
    import argparse
    import contextlib

    from airag.evaluation import command

    _, e, body, _ = evaluation(ctx, price=1)
    args = argparse.Namespace(**{k: body.get(k) for k in ("dataset", "provider_id", "model", "temperature", "max_tokens", "seed", "grounding", "retrieval", "embedder", "reranker",
                                                         "max_cost_usd")}, times=1, user=None, yes=False)
    assert command.run(args, lambda _: contextlib.nullcontext(ctx)) == 3
    assert "Text is sent to emb" in capsys.readouterr().out and e.asked == []


# --- F2: one at a time, for as long as the answer takes ---------------------------------------------------------------------------------
async def test_a_long_answer_does_not_let_a_second_request_through(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(costs, "GRACE_S", 0.05)
    server, go = Server(), asyncio.Event()

    async def slow() -> Any:
        yield f"data: {json.dumps(chunk('x'))}\n\n".encode()
        while not go.is_set():
            yield b": still working\n\n"
            await asyncio.sleep(0.02)
        yield b"".join(f"data: {json.dumps(x)}\n\n".encode() for x in (chunk("", "stop"), {"choices": [], "usage": {**USAGE, "cost": 0.5}})) + DONE

    server.answer = lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=slow())
    p = add(ctx, server, free_only=True, timeout_s=0.4, max_concurrency=4)
    first = asyncio.create_task(ask(p))
    await server.arrived.wait()
    second = asyncio.create_task(ask(p))
    await asyncio.sleep(1.4)  # three times as long as the record of a request used to hold
    assert len(server.asked) == 1 and kinds(ctx) == ["reserved"]
    # Another process learns from the record that somebody still listens to the answer.
    assert ctx.db.scalar("SELECT expires_at - started_at FROM provider_requests") > 1.0
    go.set()
    await first
    with pytest.raises(ProviderError, match="reported a cost of 0.5"):
        await second
    assert len(server.asked) == 1


# --- F3, F4, F10: what the answer says about tokens and cost ------------------------------------------------------------------------------
@pytest.mark.parametrize(("usage", "kind", "usd"), [
    ({"prompt_tokens": 10}, "unknown", None), ({"prompt_tokens": 10, "completion_tokens": None}, "unknown", None),
    ({"prompt_tokens": 10, "completion_tokens": "20"}, "unknown", None), ({"prompt_tokens": 10, "completion_tokens": -5}, "unknown", None),
    ({"total_tokens": 20010}, "unknown", None), ({"prompt_tokens": 10, "total_tokens": 15}, "estimated", 20e-6),
    ({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 1015}, "estimated", 2020e-6), (USAGE, "estimated", 20e-6)])
async def test_a_missing_number_of_tokens_is_not_zero(ctx: Any, usage: dict[str, Any], kind: str, usd: float | None) -> None:
    server = Server()
    server.usage = usage
    await ask(add(ctx, server, may_cost=True, prices=ONE))
    r = rows(ctx)[0]
    assert (r["cost_kind"], r["cost_usd"]) == (kind, pytest.approx(usd) if usd else None)


async def test_a_budget_counts_an_answer_without_numbers_as_the_most_it_can_be(ctx: Any) -> None:
    server = Server()
    server.usage = {"prompt_tokens": 10}
    p = add(ctx, server, may_cost=True, daily_budget_usd=0.012, prices={"m": {"prompt": 1, "completion": 50}})  # each may cost about 0.005
    for _ in range(2):
        await ask(p)
    assert "would be exceeded" in (await refused(p)).message


async def test_with_a_key_of_ones_own_the_price_of_the_other_company_counts(ctx: Any) -> None:
    server = Server()
    server.usage = {**USAGE, "cost": 0, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.75}}
    p = add(ctx, server, url=OPENROUTER, may_cost=True, daily_budget_usd=1, prices=ONE)
    await ask(p)
    assert (rows(ctx)[0]["cost_kind"], rows(ctx)[0]["cost_usd"]) == ("reported", 0.75)
    server.usage = {**USAGE, "cost": 0, "is_byok": True}  # it does not say what the other company asks for
    await ask(p)
    assert rows(ctx)[1]["cost_kind"] == "unknown"
    server.usage = {**USAGE, "cost": 0.1, "is_byok": False, "cost_details": {"upstream_inference_cost": 0.09}}  # part of the 0.1
    await ask(p)
    assert rows(ctx)[2]["cost_usd"] == 0.1


@pytest.mark.parametrize("cost", [-0.5, "abc", {"total": 0.4}, 10**400, "1e999", True])
async def test_a_cost_that_nobody_can_read_is_unknown_and_not_free(ctx: Any, cost: Any) -> None:
    server = Server()
    server.usage = {**USAGE, "cost": cost}
    p = add(ctx, server, free_only=True)
    assert await ask(p) == "answer" and kinds(ctx) == ["unknown"]


async def test_a_zero_in_the_middle_of_an_answer_says_nothing_about_its_end(ctx: Any) -> None:
    server = Server()
    server.answer = lambda r: stream({**chunk("a"), "usage": {"prompt_tokens": 5, "completion_tokens": 1, "cost": 0}}, chunk("b"))  # and then it breaks off
    p = add(ctx, server, free_only=True)
    with pytest.raises(ProviderError):
        await ask(p)
    assert kinds(ctx) == ["unknown"]


# --- F5: a provider that is gone ------------------------------------------------------------------------------------------------------------
def test_nothing_that_costs_money_takes_the_place_of_a_deleted_provider(ctx: Any) -> None:
    add(ctx, Server(), "free", free_only=True)
    add(ctx, Server(), "paid", url="https://paid.example.invalid/v1", may_cost=True)
    policy = RoutingPolicy(provider_id="free", model="m", fallbacks=["paid"])
    assert [c.provider.id for c in ctx.providers.route("public", policy)] == ["free"]
    ctx.providers.delete("free")
    with pytest.raises(RoutingError) as ei:
        ctx.providers.route("public", policy)
    assert "may cost money" in ei.value.reasons["paid"]
    assert "may cost money" in next(x for x in ctx.providers.explain("public", policy) if x["provider_id"] == "paid")["reason"]


# --- F6: only a person ends a stop -----------------------------------------------------------------------------------------------------------
def test_another_entry_with_the_same_key_does_not_end_the_stop(app_ctx: Any) -> None:
    client, ctx = app_ctx
    server = Server()
    server.usage = {**USAGE, "cost": 0.4}
    p = add(ctx, server, "a", free_only=True)
    client.portal.call(ask, p)
    body = {"id": "b", "kind": "openai_compatible", "display_name": "b", "locality": "cloud", "base_url": "https://inference.example.invalid/v1", "approved_classifications": ["public"],
            "config": {"keyless": True, "models": ["m"], "free_only": True}}
    assert client.put("/api/providers/b", json={**body, "create": True}).status_code == 200
    assert client.put("/api/providers/a", json={**body, "id": "a", "display_name": "Another name"}).status_code == 200
    for x in "ab":
        assert "reported a cost of 0.4" in ctx.providers.stopped(ctx.providers.get_config(x))
    assert client.post("/api/providers/a/costs/acknowledge").status_code == 200
    assert [ctx.providers.stopped(ctx.providers.get_config(x)) for x in "ab"] == ["", ""]


# --- F7: an evaluation goes on only under the terms that were shown ---------------------------------------------------------------------------
async def test_an_evaluation_does_not_go_on_under_other_terms(ctx: Any) -> None:
    ev, server = ctx.evaluations, Server()
    uid = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True).id
    add(ctx, server, "c", free_only=True)
    server.go.clear()
    body = {"dataset": "basics-development", "provider_id": "c"}
    r = ev.create(uid, {**body, "token": ev.preview(body)["token"]})
    await asyncio.wait_for(server.arrived.wait(), 10)
    ev.cancel(uid, r["id"])
    await asyncio.wait_for(ev.wait(r["id"]), 20)
    server.go.set()
    n = len(server.asked)
    add(ctx, server, "c", may_cost=True)
    with pytest.raises(EvaluationError, match="Start a new evaluation"):
        ev.resume(uid, r["id"])
    add(ctx, server, "c", free_only=True)
    ev.resume(uid, r["id"])  # as it was shown
    await asyncio.wait_for(ev.wait(r["id"]), 30)
    assert len(server.asked) > n
    await ev.aclose()


async def test_an_evaluation_stops_when_the_terms_change_while_it_works(ctx: Any) -> None:
    ev, server = ctx.evaluations, Server()
    uid = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True).id
    add(ctx, server, "c", free_only=True)
    server.go.clear()
    body = {"dataset": "basics-development", "provider_id": "c"}
    r = ev.create(uid, {**body, "token": ev.preview(body)["token"]})
    await asyncio.wait_for(server.arrived.wait(), 10)
    add(ctx, server, "c", may_cost=True)
    server.go.set()
    await asyncio.wait_for(ev.wait(r["id"]), 20)
    g = ev.get(uid, r["id"], items=False)
    assert g["status"] == "paused" and "has changed since you started" in g["reason"] and len(server.asked) == 1
    await ev.aclose()


# --- F8, F9: what is held against a budget -----------------------------------------------------------------------------------------------------
async def test_an_old_price_does_not_count_if_the_list_cannot_be_fetched(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    server, t, down = Server(m=PAID), [1000.0], False
    monkeypatch.setattr(oc, "clock", lambda: t[0])

    async def handler(r: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={}) if down and r.method == "GET" else await server(r)

    p = add(ctx, handler, may_cost=True, daily_budget_usd=0.01)
    assert await ask(p) == "answer"
    down, t[0] = True, t[0] + 86400
    assert "no price is known" in (await refused(p)).message and len(server.asked) == 1


async def test_settings_that_make_answers_longer_or_more_are_counted(ctx: Any) -> None:
    server = Server()
    more = {"id": "m", "omit_params": ["max_tokens"], "generation": {"n": 8, "max_completion_tokens": 30000}}
    p = add(ctx, server, may_cost=True, daily_budget_usd=1, prices={"m": {"prompt": 0, "completion": 10}}, models=[more])
    assert "would be exceeded" in (await refused(p)).message and server.asked == []  # 240,000 tokens cost 2.40
    assert p._answer_room(req()) == 240_000


def test_text_in_other_scripts_is_not_counted_too_low() -> None:
    assert costs.tokens_in("The pump runs.") == 7 and costs.tokens_in("泵在运行。") >= 5 and costs.tokens_in("насос работает") >= 10


@pytest.mark.parametrize("budget", [{"daily_budget_usd": 1}, {}])
async def test_openrouter_is_told_the_price_that_was_counted_on(ctx: Any, budget: dict[str, Any]) -> None:
    server = Server(m=PAID)
    p = add(ctx, server, url=OPENROUTER, may_cost=True, models=[{"id": "m", "generation": {"provider": {"sort": "price", "max_price": {"prompt": 0.5, "image": 0}}}}], **budget)
    await ask(p)
    sent = server.asked[0]["provider"]
    assert sent["sort"] == "price" and sent["max_price"] == ({"prompt": 0.5, "completion": 2, "request": 0, "image": 0} if budget else {"prompt": 0.5, "image": 0})


# --- F11, F12: switched off is switched off -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gone", ["switched off", "deleted"])
async def test_a_request_that_waits_is_not_sent_after_the_provider_was_switched_off(ctx: Any, gone: str) -> None:
    server = Server()
    server.go.clear()
    p = add(ctx, server, free_only=True, max_concurrency=4)
    first = asyncio.create_task(ask(p))
    await server.arrived.wait()
    test = asyncio.create_task(diagnose(p, model="m", generate=True))
    await asyncio.sleep(0.1)
    if gone == "deleted":
        ctx.providers.delete("srv")
    else:
        cfg = ctx.providers.get_config("srv")
        cfg.enabled = False
        ctx.providers.upsert(cfg)
    server.go.set()
    await first
    steps = {s.name: s for s in await test}
    assert len(server.asked) == 1 and steps["generation"].status == "fail" and "switched off or deleted" in steps["generation"].detail


async def test_a_trial_follows_the_switches_of_the_installation(ctx: Any, tmp_path: Path) -> None:
    from airag.ops import trial

    server = Server()
    add(ctx, server, may_cost=True)
    cfg = ctx.providers.get_config("srv")
    ledger = costs.CostLedger(ctx.db, holder="cli:1", purpose="trial")
    async with trial._application(make_settings(tmp_path / "t"), [cfg], {}, {}, {}, ledger) as (theirs, _):
        q = theirs.providers.get("srv")
        q._transport = httpx.MockTransport(server)
        assert await ask(q) == "answer"
        ctx.connections.choose("this_computer")
        assert "offline mode" in (await refused(q)).message
        ctx.connections.choose("normal")
        cfg.enabled = False
        ctx.providers.upsert(cfg)
        assert "switched off" in (await refused(q)).message and len(server.asked) == 1


# --- unconfirmed in the review, corrected all the same --------------------------------------------------------------------------------------------
async def test_a_reason_to_stop_is_not_tidied_away(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()
    p = add(ctx, server, free_only=True)
    server.usage = {**USAGE, "cost": 0.2}
    await ask(p)
    ctx.db.execute("UPDATE provider_requests SET started_at = 0")
    assert ctx.providers.costs.prune() == 0 and ctx.providers.costs.stopped(p.cfg)
    ctx.providers.forgive("srv")
    assert ctx.providers.costs.prune() == 1
