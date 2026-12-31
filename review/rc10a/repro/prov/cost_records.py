"""What the cost ledger writes down in cases where the application does not really know the cost.

DEMONSTRATES EXISTING DEFECTS of RC9 (lines that begin with DEFECT). Simulated provider inside this process, no network.
Run:  python cost_records.py      (AIRAG_SRC=<source root> if the folder is not inside the source tree)
"""
import asyncio

import httpx
from _common import add, ask, new_ctx, piece, req, rows, say, sse

from airag.providers import openai_compatible as oc
from airag.providers.base import ProviderError

USAGE = {"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000}


class Srv:
    def __init__(self, models, usage=USAGE, served=None):
        self.models, self.usage, self.served, self.lists, self.posts, self.looked = models, usage, served, 0, 0, 0

    def __call__(self, r):
        if "/generation" in r.url.path:
            self.looked += 1
            return httpx.Response(200, json={"data": {"total_cost": 0.02}})
        if r.method == "GET":
            self.lists += 1
            return httpx.Response(200, json={"data": [{"id": k, "pricing": v} for k, v in self.models.items()]})
        self.posts += 1
        more = {"model": self.served} if self.served else {}
        return sse(piece("answer", **more), piece("", "stop", **more), {"choices": [], "usage": self.usage})


async def stale():
    ctx = new_ctx()
    s = Srv({"m": {"prompt": "0", "completion": "0"}})
    p = add(ctx, s, may_cost=True)
    await p.discover_models()                       # somebody pressed "Check" once
    s.models = {"m": {"prompt": "0.00001", "completion": "0.00003"}}  # the provider now charges
    real, oc.clock = oc.clock, lambda c=oc.clock: c() + 5 * 86400     # five days later
    try:
        await ask(p)
    finally:
        oc.clock = real
    r = rows(ctx)[0]
    say(r["cost_kind"] == "advertised_zero", f"may_cost, no budget: price list 5 days old says 0, the present one $0.04 for this request -> kind={r['cost_kind']} usd={r['cost_usd']} (lists fetched: {s.lists})")


async def other_model():
    ctx = new_ctx()
    s = Srv({"cheap": {"prompt": "0", "completion": "0"}, "dear": {"prompt": "0.00001", "completion": "0.00003"}}, served="dear")
    p = add(ctx, s, may_cost=True, daily_budget_usd=1.0, models=["cheap"])
    await ask(p, req("cheap"))
    r = rows(ctx)[0]
    say(r["cost_kind"] in ("advertised_zero", "estimated"), f"asked 'cheap' ($0), the answer names model 'dear' ($0.04 by the same list), no cost in the answer -> kind={r['cost_kind']} usd={r['cost_usd']} model={r['model']}")


async def pictures():
    ctx = new_ctx()
    s = Srv({"m": {"prompt": "0.000001", "completion": "0.000001", "image": "0.5", "internal_reasoning": "0.00001"}})
    p = add(ctx, s, may_cost=True, daily_budget_usd=0.10, models=[{"id": "m", "vision": True}])
    content = [{"type": "text", "text": "what is this"}] + [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}] * 2
    try:
        await ask(p, req("m", content))
    except ProviderError as e:
        return say(False, f"picture request refused: {e.message[:120]}")
    r = rows(ctx)[0]
    say(True, f"list price $0.50 per picture, budget $0.10 a day: a request with two pictures was sent, reserved ${r['reserved_usd']:.6f}, booked ${r['cost_usd']:.6f} as {r['cost_kind']}")


async def lookup(rule):
    ctx = new_ctx()
    s = Srv({"m": {"prompt": "0", "completion": "0"}})
    cut = lambda r: sse(piece("begin"), done=False) if r.method == "POST" else s(r)
    p = add(ctx, cut, url="https://openrouter.ai/api/v1", preset="openrouter", models=["m:free"], **rule)
    s.models = {"m:free": s.models["m"]}
    for _ in range(2):
        try:
            await ask(p, req("m:free"))
        except ProviderError:
            pass
    k = [(r["cost_kind"], r["remote_id"], r["cost_usd"]) for r in rows(ctx)]
    say(s.looked == 0, f"OpenRouter {rule}: a broken answer with a known id, then a second request -> GET /generation asked {s.looked} time(s); records {k}")


async def main():
    await stale()
    await other_model()
    await pictures()
    await lookup({"free_only": True})
    await lookup({"may_cost": True})
    await lookup({"may_cost": True, "daily_budget_usd": 5})


asyncio.run(main())
