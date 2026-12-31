"""Offline RC9 provider and ledger probes. Use PYTHONPATH=tests/netguard:backend."""

import asyncio
import json
import sqlite3
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

from airag.db import Database
from airag.db.migrate import migrate
from airag.providers.base import ChatRequest, GenerationParams, ProviderConfig, ProviderError, may_repeat
from airag.providers.registry import ProviderRegistry, RoutingError, RoutingPolicy
from airag.retrieval.embeddings import ProviderEmbedder

ZERO = dict(prompt=0, completion=0)
FIXED = dict(ZERO, request=0.25)
TOKENS = dict(prompt_tokens=4, completion_tokens=1)
MODEL = "fixture:free"
PUBLIC = "public"


def stream(*parts):
    return httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        content="".join("data: " + json.dumps(x) + "\n\n" for x in parts),
    )


class Recorder:
    """Only this mock can handle requests. Stop selected transports on a barrier."""

    def __init__(self, db):
        self.db = db
        self.gets = 0
        self.host = "example.invalid"
        self.model = MODEL
        self.posts = []
        self.arrived = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()
        self.listing = ZERO
        self.case = "chat"
        self.usage = TOKENS

    async def __call__(self, req):
        assert req.url.host == self.host
        if req.method == "GET":
            self.gets += 1
            return httpx.Response(200, json={"data": [{"id": self.model, "pricing": self.listing}]})
        assert self.db.scalar("SELECT COUNT(*) FROM provider_requests WHERE state='in_flight'") >= 1
        body = json.loads(req.content)
        self.posts.append(body)
        self.arrived.set()
        await self.resume.wait()
        if isinstance(self.case, int):
            return httpx.Response(self.case, json={"error": {"message": "synthetic"}})
        if self.case == "timeout":
            raise httpx.ReadTimeout("test", request=req)
        if self.case == "partial":
            return stream({"choices": [{"delta": {"content": "partial answer"}}]})
        if self.case == "native":
            return stream(
                {
                    "candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}],
                    "usageMetadata": self.usage,
                }
            )
        if req.url.path.endswith("embeddings"):
            indices = [0, 0] if self.case == "duplicate" else [1, 0]
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": i, "embedding": v} for i, v in zip(indices, [[0, 1], [1, 0]], strict=True)
                    ],
                    "usage": self.usage,
                },
            )
        delta = {"content": "ok"}
        if self.case == "tool":
            delta = {"tool_calls": [{"index": 0, "function": {"name": "read_file", "arguments": "{}"}}]}
        return stream({"choices": [{"delta": delta, "finish_reason": "stop"}], "usage": self.usage})


@asynccontextmanager
async def installation(root, kind="openai_compatible", **kwargs):
    with tempfile.TemporaryDirectory(dir=root) as td:
        db = Database(Path(td) / "probe.db")
        migrate(db)
        reg = ProviderRegistry(db)
        server = Recorder(db)
        config = dict(models=[MODEL], trust_env_proxy=False, keyless=True) | kwargs
        if kind == "gemini":
            config["models"] = ["fixture"]
        cfg = reg.upsert(
            ProviderConfig("sample", kind, "Sample", "cloud", "https://example.invalid/v1", config=config)
        )
        reg.get(cfg.id)._transport = httpx.MockTransport(server)
        try:
            yield reg, server
        finally:
            await reg.aclose()
            db.close()


def rows(reg):
    return [
        dict(r)
        for r in reg.db.query(
            "SELECT state,cost_kind,reserved_usd,cost_usd,prompt_tokens,completion_tokens "
            "FROM provider_requests ORDER BY id"
        )
    ]


async def ask(reg, *, cancel=None, image=False, tools=None, task_limit=None):
    candidate = reg.route(PUBLIC, RoutingPolicy(provider_id="sample"))[0]
    content = [{"type": "text", "text": "identify"}]
    if image:
        # The transport inspects shape only. No image or binary asset is required.
        content.append({"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}})
    req = ChatRequest(
        [{"role": "user", "content": content}],
        candidate.model,
        GenerationParams(max_tokens=8),
        classification=PUBLIC,
        ref="trial",
        max_cost_usd=task_limit,
        tools=tools,
    )
    return await reg.complete(candidate, req, cancel=cancel)


async def attempt(coro):
    try:
        ans, _ = await coro
    except RoutingError:
        return "not eligible"
    except ProviderError as exc:
        return {"error": exc.code.value, "can_retry_cloud": may_repeat(exc, "cloud")}
    return ans


async def measure(root):
    result = {}
    for case in (429, 503, 504, "timeout", "partial", "no_usage", "cancel", "tool"):
        async with installation(root, may_cost=True, prices={MODEL: FIXED}) as (reg, server):
            server.case = case
            if case == "no_usage":
                server.usage = None
            cancel = asyncio.Event()
            tools = [{"type": "function", "function": {"name": "read_file"}}] if case == "tool" else None
            job = asyncio.create_task(attempt(ask(reg, cancel=cancel, tools=tools)))
            if case == "cancel":
                server.resume.clear()
                await asyncio.wait_for(server.arrived.wait(), 3)
                cancel.set()
            outcome = await asyncio.wait_for(job, 4)
            (row,) = rows(reg)
            assert row["state"] == "settled" and len(server.posts) == 1
            result[str(case)] = {"response": outcome, "row": row}
    for key in ("daily_budget_usd", "monthly_budget_usd", "task"):
        limits = {} if key == "task" else {key: 0.25}
        async with installation(root, may_cost=True, prices={MODEL: FIXED}, **limits) as (reg, server):
            server.resume.clear()
            limit = 0.25 if key == "task" else None
            job = asyncio.create_task(ask(reg, task_limit=limit))
            await asyncio.wait_for(server.arrived.wait(), 3)
            other = await asyncio.wait_for(attempt(ask(reg, task_limit=limit)), 2)
            pending = rows(reg)
            server.resume.set()
            assert (await job)[0] == "ok"
            assert len(server.posts) == len(pending) == 1 and pending[0]["reserved_usd"] == 0.25
            assert other["error"] == "policy"
            result[key] = {"posts": len(server.posts), "second": other, "row": rows(reg)[0]}

    for key, cfg in {
        "undecided": {},
        "missing_key": {"may_cost": True, "keyless": False},
        "price_unknown": {"may_cost": True, "daily_budget_usd": 1},
        "list_unpriced": {"free_only": True},
        "offline": {"may_cost": True},
    }.items():
        async with installation(root, **cfg) as (reg, server):
            if key == "offline":
                reg.connections.choose("this_computer")
            server.listing = None
            result[key] = {"response": await attempt(ask(reg)), "posts": len(server.posts)}
            assert not server.posts
    async with installation(root, free_only=True) as (reg, server):
        invalid = reg.get_config("sample")
        invalid.config["may_cost"] = True
        try:
            reg.upsert(invalid)
        except ValueError:
            result["contradiction"] = "refused"
        else:
            raise AssertionError("contradictory cost settings accepted")
        reg.upsert(ProviderConfig("local", "simulated", "Local", "local", config={"models": ["fixture"]}))
        for condition, opts in [("local", {"local_only": True}), ("tools", {"require": ["tools"]})]:
            try:
                answer = [
                    c.provider.id
                    for c in reg.route(PUBLIC, RoutingPolicy("local", fallbacks=["sample"], **opts))
                ]
            except RoutingError:
                answer = []
            assert answer == (["local"] if condition == "local" else [])
            result[condition] = answer
        with patch("airag.providers.openai_compatible.clock", return_value=10):
            assert (await ask(reg))[0] == "ok"
        server.listing = FIXED
        with patch("airag.providers.openai_compatible.clock", return_value=69):
            assert (await ask(reg))[0] == "ok"
        with patch("airag.providers.openai_compatible.clock", return_value=71):
            later = await attempt(ask(reg))
        result["price_changed"] = {"gets": server.gets, "posts": len(server.posts), "after_expiry": later}
        assert server.gets == len(server.posts) == 2
    async with installation(root, free_only=True) as (reg, server):
        server.usage = dict(TOKENS, cost=0.05)
        await ask(reg)
        result["charge_stop"] = {
            "second": await attempt(ask(reg)),
            "posts": len(server.posts),
            "row": rows(reg)[0],
        }
        assert len(server.posts) == 1
    async with installation(root, may_cost=True) as (reg, server):
        cfg = reg.get_config("sample")
        cfg.config["max_concurrency"] = 1
        reg.upsert(cfg)
        reg.get(cfg.id)._transport = httpx.MockTransport(server)
        server.resume.clear()
        first = asyncio.create_task(ask(reg))
        await asyncio.wait_for(server.arrived.wait(), 3)
        waiting = reg.route(PUBLIC, RoutingPolicy(provider_id="sample"))[0]
        cfg.enabled = False
        reg.upsert(cfg)
        server.resume.set()
        first_result = (await first)[0]
        second = await attempt(
            reg.complete(
                waiting, ChatRequest([{"role": "user", "content": "test"}], MODEL, classification=PUBLIC)
            )
        )
        result["withdrawn"] = {"first": first_result, "second": second, "posts": len(server.posts)}
        assert len(server.posts) == 1 and second["error"] == "policy"

    # Exercise the real SQLite exception path, without touching the schema.
    for denied_table in (None, "provider_usage", "provider_requests"):
        async with installation(root, may_cost=True, daily_request_limit=1, prices={MODEL: FIXED}) as (
            reg,
            server,
        ):

            def write_fault(action, table, _column, _db, _source, denied=denied_table):
                if action == sqlite3.SQLITE_INSERT and table == denied:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            reg.db.conn.set_authorizer(write_fault)
            try:
                first = await attempt(ask(reg))
            finally:
                reg.db.conn.set_authorizer(None)
            second = await attempt(ask(reg))
            result[f"counter_fault_{denied_table or 'control'}"] = {
                "first": first,
                "second": second,
                "posts": len(server.posts),
                "requests": reg.usage_today("sample")["requests"],
                "ledger": len(rows(reg)),
            }

    for rule in ("free_only", "may_cost"):
        opts = {"free_only": True} if rule == "free_only" else {"may_cost": True, "daily_budget_usd": 0}
        async with installation(root, capabilities={"vision": True}, **opts) as (reg, server):
            server.listing = dict(ZERO, image=0.4)
            (model,) = await reg.get("sample").discover_models()
            answer = await attempt(ask(reg, image=True))
            result["image_" + rule] = {
                "list": server.listing,
                "free": model.free,
                "response": answer,
                "image_posts": sum("image_url" in json.dumps(p) for p in server.posts),
                "rows": rows(reg),
            }

    async with installation(root, free_only=True, preset="openrouter") as (reg, server):
        await ask(reg)
        embedder = ProviderEmbedder(reg, "sample", MODEL, dim=2)
        valid = await embedder.embed(["first", "second"])
        server.case = "duplicate"
        duplicate = await embedder.embed(["first", "second"])
        result["embed"] = {
            "reversed_indices": valid,
            "duplicate_indices": duplicate,
            "max_price": [p.get("provider", {}).get("max_price") for p in server.posts],
            "post_keys": [sorted(p) for p in server.posts],
        }
        assert valid == [[1, 0], [0, 1]]
    async with installation(
        root,
        kind="gemini",
        may_cost=True,
        prices={"fixture": dict(prompt=0, completion=10_000)},
        daily_budget_usd=0.08,
    ) as (reg, server):
        server.case = "native"
        server.usage = {"promptTokenCount": 4}
        answers = [await attempt(ask(reg)) for _ in range(2)]
        result["native_partial_usage"] = {"responses": answers, "rows": rows(reg)}
    return result


async def main():
    with tempfile.TemporaryDirectory() as root:
        async with asyncio.timeout(45):
            print(json.dumps(await measure(root), indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
