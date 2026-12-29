"""RC9: what may cost money is recorded before it is sent, and what nobody knows is not called zero.

EVIDENCE LEVEL: simulated HTTP inside this process; no provider was contacted. The order of events is fixed with ``asyncio.Event``, not with pauses.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.core.context import build_context
from airag.providers import costs
from airag.providers.base import (
    ChatRequest,
    ErrorCode,
    GenerationParams,
    ProviderConfig,
    ProviderError,
    stream_until_cancelled,
)
from airag.providers.registry import RoutingPolicy
from conftest import make_settings
from integration.test_rc8_provider_protocols import DONE, chunk

FREE, PAID = {"prompt": "0", "completion": "0"}, {"prompt": "0.000001", "completion": "0.000002"}
USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


class Server:
    """A provider with a price list. Every answer waits until the test lets it go on."""

    def __init__(self, **models: Any) -> None:
        self.models = models or {"m": FREE}
        self.usage: Any = USAGE
        self.lists = 0
        self.asked: list[dict[str, Any]] = []
        self.arrived = asyncio.Event()
        self.go = asyncio.Event()
        self.go.set()
        self.looked_up: list[str] = []
        self.cost_later: Any = None
        self.answer: Any = None
        self.name = "gen-1"

    async def __call__(self, r: httpx.Request) -> httpx.Response:
        if r.method == "GET" and "/generation" in r.url.path:
            self.looked_up.append(r.url.params["id"])
            return httpx.Response(200, json={"data": {"total_cost": self.cost_later}}) if self.cost_later is not None else httpx.Response(404, json={})
        if r.method == "GET":
            self.lists += 1
            return httpx.Response(200, json={"data": [{"id": k, "pricing": v} for k, v in self.models.items()]})
        self.asked.append(json.loads(r.content))
        self.arrived.set()
        await self.go.wait()
        if self.answer is not None:
            return self.answer(r)  # type: ignore[no-any-return]
        if r.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 0.0]}], "usage": self.usage})
        last = {"choices": [], "usage": self.usage} if self.usage else None
        parts = [chunk("answer"), chunk("", "stop"), *([last] if last else [])]
        body = b"".join(f"data: {json.dumps({'id': self.name, **p})}\n\n".encode() for p in parts) + DONE
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def add(ctx: Any, server: Any, pid: str = "srv", url: str = "https://inference.example.invalid/v1", **cfg: Any) -> Any:
    ctx.providers.upsert(ProviderConfig(id=pid, kind="openai_compatible", display_name=pid, locality="cloud", base_url=url, approved_classifications=["public"],
                                        config={"keyless": True, "trust_env_proxy": False, "max_retries": 0, "models": ["m"], **cfg}))
    p = ctx.providers.get(pid)
    p._transport = httpx.MockTransport(server)
    return p


def req(model: str = "m", **kw: Any) -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": "hello"}], model=model, params=GenerationParams(max_tokens=100), **kw)


async def ask(p: Any, model: str = "m", cancel: asyncio.Event | None = None, **kw: Any) -> str:
    return "".join([e.text async for e in p.stream_chat(req(model, **kw), cancel or asyncio.Event()) if e.type == "delta"])


async def refused(p: Any, model: str = "m") -> ProviderError:
    with pytest.raises(ProviderError) as ei:
        await ask(p, model)
    return ei.value


def rows(ctx: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in ctx.db.query("SELECT * FROM provider_requests ORDER BY id")]


def kinds(ctx: Any) -> list[str]:
    return [r["cost_kind"] for r in rows(ctx)]


# --- 1. requests at the same time ----------------------------------------------------------------------------------------------
async def test_five_requests_at_once_do_not_all_leave_before_the_first_cost_is_known(ctx: Any) -> None:
    server = Server()
    server.usage = {**USAGE, "cost": 0.5}
    server.go.clear()
    p = add(ctx, server, free_only=True, max_concurrency=8)
    running = [asyncio.create_task(ask(p)) for _ in range(5)]
    await server.arrived.wait()
    await asyncio.sleep(0)  # the others have run into the first one
    server.go.set()
    results = await asyncio.gather(*running, return_exceptions=True)
    assert len(server.asked) == 1, "the others left before anybody knew that the first one costs money"
    stopped = [r for r in results if isinstance(r, ProviderError)]
    assert len(stopped) == 4 and all("reported a cost of 0.5" in e.message and "Nothing was sent" in e.message for e in stopped)
    assert kinds(ctx) == ["reported"]


async def test_free_requests_at_once_are_all_answered_one_after_the_other(ctx: Any) -> None:
    server = Server()
    p = add(ctx, server, free_only=True, max_concurrency=8)
    assert await asyncio.gather(*(ask(p) for _ in range(4))) == ["answer"] * 4
    assert kinds(ctx) == ["advertised_zero"] * 4


async def test_two_entries_with_one_account_wait_for_each_other_and_stop_together(ctx: Any) -> None:
    server = Server()
    server.usage = {**USAGE, "cost": 0.01}
    a, b = add(ctx, server, "a", free_only=True), add(ctx, server, "b", free_only=True)
    await ask(a)
    e = await refused(b)
    assert "asked as a, with the same key" in e.message and len(server.asked) == 1
    other = add(ctx, server, "c", url="https://other.example.invalid/v1", free_only=True)
    server.usage = USAGE
    assert await ask(other) == "answer"


async def test_embeddings_and_answers_are_one_account(ctx: Any) -> None:
    server = Server()
    server.usage = {"prompt_tokens": 4, "cost": 0.02}
    p = add(ctx, server, free_only=True)
    await p.embed(["text"], "m")
    assert rows(ctx)[0]["purpose"] == "embeddings"
    assert "reported a cost of 0.02" in (await refused(p)).message


async def test_a_request_that_waits_can_be_cancelled(ctx: Any) -> None:
    server = Server()
    server.go.clear()
    p = add(ctx, server, free_only=True)
    first = asyncio.create_task(ask(p))
    await server.arrived.wait()
    cancel = asyncio.Event()
    second = asyncio.create_task(ask(p, cancel=cancel))
    await asyncio.sleep(0.05)
    cancel.set()
    with pytest.raises(ProviderError) as ei:
        await second
    server.go.set()
    assert ei.value.code == ErrorCode.CANCELLED and await first == "answer" and len(server.asked) == 1


async def test_a_second_process_waits_too(ctx: Any) -> None:
    """The records are in the database, so a command beside the server sees what the server has sent."""
    server = Server()
    server.go.clear()
    p = add(ctx, server, free_only=True)
    first = asyncio.create_task(ask(p))
    await server.arrived.wait()
    cfg = ctx.providers.get_config("srv")
    other = costs.CostLedger(ctx.db, holder="cli:1")
    assert other._reserve(cfg, "m", "trial", None, 1, 1, 60) is None
    server.go.set()
    await first
    assert other._reserve(cfg, "m", "trial", None, 1, 1, 60) is not None


# --- 2. cancelled, cut off, without usage: unknown, not zero ---------------------------------------------------------------------
async def _cancelled(p: Any, server: Server, model: str = "m") -> None:
    async def slow() -> Any:
        yield f"data: {json.dumps({'id': server.name, **chunk('first')})}\n\n".encode()
        await asyncio.Event().wait()

    server.answer = lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=slow())
    cancel = asyncio.Event()
    with pytest.raises(ProviderError) as ei:
        async for ev in stream_until_cancelled(p.stream_chat(req(model), cancel), cancel):
            if ev.type == "delta":
                cancel.set()
    assert ei.value.code == ErrorCode.CANCELLED
    server.answer = None


async def test_the_cost_of_a_cancelled_answer_is_unknown(ctx: Any) -> None:
    server = Server()
    p = add(ctx, server, free_only=True)
    await _cancelled(p, server)
    r = rows(ctx)[0]
    assert (r["state"], r["cost_kind"], r["cost_usd"]) == ("settled", "unknown", None)
    assert ctx.providers.costs.summary("srv")["unknown"] == {"requests": 1, "usd": None}


async def test_a_few_unknown_costs_stop_a_provider_that_may_only_be_free(ctx: Any) -> None:
    server = Server()
    p = add(ctx, server, free_only=True)
    for _ in range(costs.UNKNOWN_LIMIT):
        await _cancelled(p, server)
    n = len(server.asked)
    e = await refused(p)
    assert "3 requests ended without anybody knowing what they cost" in e.message and len(server.asked) == n
    assert "it is stopped" in ctx.providers.eligibility(p.cfg, "public", RoutingPolicy())
    ctx.providers.forgive("srv")
    assert await ask(p) == "answer"


@pytest.mark.parametrize("what", ["no usage", "cut off", "partial with usage"])
async def test_an_answer_without_its_end_or_its_numbers_is_unknown(ctx: Any, what: str) -> None:
    server = Server()
    p = add(ctx, server, may_cost=True, prices={"m": {"prompt": 1, "completion": 2}})
    if what == "no usage":
        server.usage = None
        await ask(p)
    else:
        parts = [chunk("half")] + ([{"choices": [], "usage": {**USAGE, "cost": 0.3}}] if what == "partial with usage" else [])
        server.answer = lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"},
                                                 content=b"".join(f"data: {json.dumps(x)}\n\n".encode() for x in parts))
        await refused(p)
    r = rows(ctx)[0]
    assert (r["cost_kind"], r["cost_usd"]) == (("reported", 0.3) if what == "partial with usage" else ("unknown", None))


async def test_what_was_in_flight_when_the_application_stopped_is_unknown(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    server = Server()
    add(ctx, server, free_only=True)
    cfg = ctx.providers.get_config("srv")
    assert ctx.providers.costs._reserve(cfg, "m", "chat", None, 10, 100, 60) is not None  # sent, and then the power went
    mine = costs.CostLedger(ctx.db, holder="cli:77")
    ctx.db.close()

    again = build_context(make_settings(tmp_path))
    await again.startup(background=False)
    assert kinds(again) == ["unknown"] and "stopped before the answer ended" in rows(again)[0]["detail"]
    # a command beside the server is not ended by its restart
    ticket = costs.CostLedger(again.db, holder=mine.holder)._reserve(cfg, "m", "trial", None, 1, 1, 60)
    assert ticket is not None and again.providers.costs.recover_on_startup() == 0
    await again.shutdown()


async def test_openrouter_is_asked_for_the_cost_of_a_cancelled_answer(ctx: Any) -> None:
    server = Server(**{"m:free": FREE})
    p = add(ctx, server, url="https://openrouter.ai/api/v1", free_only=True)
    await _cancelled(p, server, "m:free")
    assert rows(ctx)[0]["remote_id"] == "gen-1"
    assert await ask(p, "m:free") == "answer" and server.looked_up == ["gen-1"] and kinds(ctx)[0] == "unknown"  # it does not know it yet
    server.cost_later = 0.07
    e = await refused(p, "m:free")
    assert "reported a cost of 0.07" in e.message and rows(ctx)[0]["cost_usd"] == 0.07 and len(server.asked) == 2


# --- 3. prices ------------------------------------------------------------------------------------------------------------------
async def test_a_price_that_rose_after_the_last_list_is_noticed(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    t = [1000.0]
    monkeypatch.setattr("airag.providers.openai_compatible.clock", lambda: t[0])
    server = Server()
    p = add(ctx, server, free_only=True)
    await ask(p)
    server.models = {"m": PAID}
    t[0] += 61
    e = await refused(p)
    assert e.code == ErrorCode.POLICY and len(server.asked) == 1 and server.lists == 2
    assert kinds(ctx) == ["advertised_zero"], "a request that was not sent leaves no record"


async def test_the_price_is_checked_when_it_is_the_turn_of_a_request(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    t = [1000.0]
    monkeypatch.setattr("airag.providers.openai_compatible.clock", lambda: t[0])
    server = Server()
    server.go.clear()
    p = add(ctx, server, free_only=True)
    first = asyncio.create_task(ask(p))
    await server.arrived.wait()
    second = asyncio.create_task(ask(p))
    await asyncio.sleep(0.05)
    server.models = {"m": PAID}
    t[0] += 100  # the first answer took long
    server.go.set()
    assert await first == "answer"
    with pytest.raises(ProviderError, match="Nothing was sent|not sent"):
        await second
    assert len(server.asked) == 1


async def test_openrouter_gets_the_limit_with_every_request_that_must_be_free(ctx: Any) -> None:
    """Its documentation: max_price "prevents your request from running when no endpoint is within your price limits". Not tried with the real service."""
    server = Server(**{"m:free": FREE})
    p = add(ctx, server, url="https://openrouter.ai/api/v1", free_only=True)
    await ask(p, "m:free")
    assert server.asked[0]["provider"]["max_price"] == {"prompt": 0, "completion": 0, "request": 0, "image": 0}
    q = add(ctx, server, "paid", url="https://openrouter.ai/api/v1", may_cost=True)
    await ask(q)
    assert "provider" not in server.asked[1]


# --- 4. nothing without a decision ------------------------------------------------------------------------------------------------
async def test_nothing_is_sent_before_somebody_decided_about_costs(app_ctx: Any) -> None:
    client, ctx = app_ctx
    server = Server()
    p = add(ctx, server)
    e = await refused(p)
    assert "nobody has decided yet" in e.message and server.asked == []
    with pytest.raises(ProviderError):
        await p.embed(["x"], "m")
    assert server.asked == [] and rows(ctx) == []
    entry = next(x for x in client.get("/api/providers").json() if x["id"] == "srv")
    assert (entry["status"]["state"], entry["cost_rule"]) == ("undecided", "undecided")


@pytest.mark.parametrize("config", [{"free_only": True, "may_cost": True}, {"free_only": True, "daily_budget_usd": 1}, {"prices": {"m": {"prompt": 1}}},
                                    {"prices": {"m": {"prompt": -1, "completion": 1}}}, {"may_cost": "yes"}, {"daily_budget_usd": float("nan")}])
def test_settings_that_contradict_or_cannot_be_read_are_refused(ctx: Any, config: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        add(ctx, Server(), **config)


async def test_a_request_without_a_record_does_not_leave(ctx: Any) -> None:
    """A new caller that forgets the record cannot reach the provider."""
    server = Server()
    p = add(ctx, server, may_cost=True)
    with pytest.raises(ProviderError, match="without a record of its cost"):
        await p.client.post("https://inference.example.invalid/v1/chat/completions", json={})
    assert server.asked == []


async def test_when_the_record_cannot_be_written_nothing_is_sent(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()
    p = add(ctx, server, may_cost=True)

    def full(*a: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(ctx.providers.costs, "_reserve", full)
    assert "could not be recorded" in (await refused(p)).message and server.asked == []


# --- 5. budgets -------------------------------------------------------------------------------------------------------------------
async def test_requests_at_once_cannot_exceed_a_budget_together(ctx: Any) -> None:
    server = Server(m=PAID)
    server.go.clear()
    p = add(ctx, server, may_cost=True, daily_budget_usd=0.0005, max_concurrency=8)  # each may cost up to about 0.0002
    running = [asyncio.create_task(ask(p)) for _ in range(5)]
    await server.arrived.wait()
    for done in itertools.islice(asyncio.as_completed(running), 3):  # the three that do not fit do not wait for the others
        with pytest.raises(ProviderError):
            await done
    server.go.set()
    results = await asyncio.gather(*running, return_exceptions=True)
    assert len(server.asked) == 2 and sum("budget of $0.0005 a day would be exceeded" in str(getattr(r, "message", "")) for r in results) == 3
    assert ctx.providers.costs.summary("srv")["estimated"] == {"requests": 2, "usd": pytest.approx(0.00004)}


async def test_an_unknown_cost_counts_as_the_most_it_can_have_been(ctx: Any) -> None:
    server = Server(m=PAID)
    p = add(ctx, server, may_cost=True, daily_budget_usd=0.0005)
    await _cancelled(p, server)
    await _cancelled(p, server)
    assert "would be exceeded" in (await refused(p)).message


async def test_a_budget_without_a_price_sends_nothing(ctx: Any) -> None:
    server = Server(m={"prompt": "-1", "completion": "-1"})
    p = add(ctx, server, may_cost=True, monthly_budget_usd=5)
    assert "no price is known" in (await refused(p)).message and server.asked == []
    p = add(ctx, server, may_cost=True, monthly_budget_usd=5, prices={"m": {"prompt": 1, "completion": 2}})
    assert await ask(p) == "answer" and rows(ctx)[0]["cost_usd"] == pytest.approx(0.00002)


async def test_a_refusal_and_a_request_that_did_not_arrive_cost_nothing(ctx: Any) -> None:
    server = Server(m=PAID)
    p = add(ctx, server, may_cost=True)
    server.answer = lambda r: httpx.Response(429, json={"error": {"message": "slow down"}})
    await refused(p)
    assert kinds(ctx) == ["refused"]

    def gone(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    server.answer = gone
    await refused(p)
    assert kinds(ctx) == ["refused"]


async def test_the_daily_limit_holds_for_requests_at_once(ctx: Any) -> None:
    server = Server()
    server.go.clear()
    p = add(ctx, server, may_cost=True, daily_request_limit=2, max_concurrency=8)
    running = [asyncio.create_task(ask(p)) for _ in range(5)]
    await server.arrived.wait()
    server.go.set()
    await asyncio.gather(*running, return_exceptions=True)
    assert len(server.asked) == 2


# --- 6. what people see -------------------------------------------------------------------------------------------------------------
async def test_the_overview_never_shows_unknown_as_zero_and_can_be_confirmed(app_ctx: Any) -> None:
    client, ctx = app_ctx
    server = Server()
    p = add(ctx, server, free_only=True)
    await ask(p)
    await _cancelled(p, server)
    o = client.get("/api/costs").json()
    assert o["today"]["unknown"] == {"requests": 1, "usd": None} and o["today"]["advertised_zero"]["requests"] == 1
    assert [x["cost_kind"] for x in o["open"]] == ["unknown"] and "hello" not in json.dumps(o)
    assert client.post("/api/providers/srv/costs/acknowledge").json()["acknowledged"] == 1
    assert client.get("/api/costs").json()["open"] == []


def test_a_local_model_has_no_record_of_costs(ctx: Any) -> None:
    for locality in ("local", "private_remote"):
        assert costs.rule_of(ProviderConfig(id="x", kind="ollama", display_name="x", locality=locality)) == "none"


@pytest.mark.parametrize(("usage", "cost"), [({}, None), (None, None), ({"cost": None}, None), ({"cost": 0}, 0.0), ({"cost": "0.5"}, 0.5), ({"cost": -1}, None),
                                             ({"cost": True}, None), ({"cost": "nan"}, None)])
def test_a_missing_cost_is_not_zero(usage: Any, cost: float | None) -> None:
    assert costs.cost_of(usage) == cost
