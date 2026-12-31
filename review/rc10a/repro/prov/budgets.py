"""Budgets and records under parallel requests, at the borders of days and months, and after kill -9.

Simulated providers (in-process transport; for the kill test an HTTP server on 127.0.0.1 that never answers). Expected on RC9: PASS lines, and the lines
that say DEFECT for two cases in which the amount held for a request is too low.
Run:  python budgets.py      (AIRAG_SRC=<source root> if needed; about 15 seconds)
"""
import asyncio
import datetime as dt
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

from _common import add, ask, new_ctx, piece, req, rows, say, sse

from airag.providers import costs
from airag.providers.base import ProviderError
from airag.providers.costs import tokens_in


def server(tokens=(1000, 1000), delay=0.0, posts=None):
    async def f(r):
        if posts is not None:
            posts.append(1)
        await asyncio.sleep(delay)
        return sse(piece("a"), piece("", "stop"), {"choices": [], "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}})
    return f


async def parallel():
    ctx, posts = new_ctx(), []
    # 1 request holds 20 + 16 + ... tokens; the answer limit of 1000 tokens at $100 per million is $0.10 and dominates
    p = add(ctx, server((0, 1000), 0.01, posts), may_cost=True, daily_budget_usd=1.05, max_concurrency=200, prices={"m": {"prompt": 0.0, "completion": 100.0}})
    q = add(ctx, server((0, 1000), 0.01, posts), "second", may_cost=True, daily_budget_usd=1.05, max_concurrency=200, prices={"m": {"prompt": 0.0, "completion": 100.0}})
    got = await asyncio.gather(*(ask(x, req(max_tokens=1000)) for x in [p, q] * 100), return_exceptions=True)
    total = sum(r["cost_usd"] or 0 for r in rows(ctx))
    say(not (len(posts) == 10 and abs(total - 1.0) < 1e-9 and sum(isinstance(g, ProviderError) for g in got) == 190),
        f"200 requests at once through two entries of one account, $0.10 each, budget $1.05: {len(posts)} sent, ${total:.2f} spent, {sum(isinstance(g, ProviderError) for g in got)} refused")


async def thousand_small():
    ctx = new_ctx()
    p = add(ctx, server((1, 1)), may_cost=True, daily_budget_usd=1.0, prices={"m": {"prompt": 0.1, "completion": 0.2}})
    for _ in range(300):
        await ask(p, req(max_tokens=1))
    exact, spent = 300 * 0.3e-6, ctx.providers.costs.spent(ctx.providers.get_config("srv"))["daily"]
    shown = ctx.providers.costs.summary("srv")["estimated"]["usd"]
    say(abs(exact - spent) > 1e-12, f"300 requests of $0.0000003: spent {spent!r}, exact {exact!r}, shown {shown}")


async def borders():
    real = costs.now
    try:
        for name, t1, t2, key in (("day", "2026-12-30T23:59:59", "2026-12-31T00:00:01", "daily"), ("month", "2026-11-30T23:59:59", "2026-12-01T00:00:01", "monthly"),
                                  ("same month", "2026-12-01T00:00:00", "2026-12-31T23:59:59", "monthly"), ("leap day", "2028-02-29T23:59:59", "2028-03-01T00:00:00", "monthly")):
            ctx = new_ctx()
            p = add(ctx, server((0, 1000)), may_cost=True, **{f"{key}_budget_usd": 0.15}, prices={"m": {"prompt": 0.0, "completion": 100.0}})
            ts = [dt.datetime.fromisoformat(t).replace(tzinfo=dt.UTC).timestamp() for t in (t1, t2)]
            costs.now = lambda: ts[0]
            await ask(p, req(max_tokens=1000))
            again = "sent"
            try:
                await ask(p, req(max_tokens=1000))
            except ProviderError:
                again = "refused"
            costs.now = lambda: ts[1]
            after = "sent"
            try:
                await ask(p, req(max_tokens=1000))
            except ProviderError:
                after = "refused"
            want = "refused" if name == "same month" else "sent"
            say((again, after) != ("refused", want), f"border {name} ({t1} -> {t2} UTC), budget for one request: second before it {again}, one after it {after}")
    finally:
        costs.now = real


async def clock_back():
    """The clock of the computer is set back by a day and a half while a request is counted."""
    ctx, real = new_ctx(), costs.now
    p = add(ctx, server((0, 1000)), may_cost=True, daily_budget_usd=0.15, prices={"m": {"prompt": 0.0, "completion": 100.0}})
    await ask(p, req(max_tokens=1000))
    try:
        costs.now = lambda: real() - 1.5 * 86400
        try:
            await ask(p, req(max_tokens=1000))
            got = "sent"
        except ProviderError:
            got = "refused"
    finally:
        costs.now = real
    print(f"   note: clock set back 36 hours: the next request is {got} (records from the future count: the careful side)")


async def too_low():
    text = "".join(str(i % 10) for i in range(20000))
    ctx = new_ctx()
    # Tokenizers of the Qwen and Gemma families write every digit as a token of its own. The provider says so in its usage.
    p = add(ctx, server((20000, 10)), may_cost=True, daily_budget_usd=0.12, prices={"m": {"prompt": 10.0, "completion": 10.0}})
    await ask(p, req(text=text, max_tokens=10))
    r = rows(ctx)[0]
    say(r["cost_usd"] > r["reserved_usd"], f"20,000 digits (counted as {tokens_in(text)} tokens, charged as 20,000): held ${r['reserved_usd']:.4f}, cost ${r['cost_usd']:.4f}, budget $0.12")


KILLED = """
import asyncio, sys
sys.path.insert(0, {here!r})
from _common import new_ctx, ask, req
from airag.providers.base import ProviderConfig
ctx = new_ctx(data_dir={data!r})
ctx.providers.upsert(ProviderConfig(id="srv", kind="openai_compatible", display_name="srv", locality="private_remote" if {lan} else "cloud", base_url={url!r}, approved_classifications=["public"],
    config=dict(models=["m"], free_only=True, max_retries=0) if {lan} else {{}}))
p = ctx.providers.get("srv")
if {lan}:
    async def go():
        t = await p.ledger.reserve(p.cfg, "m", "chat", price=None, prompt_tokens=1, max_tokens=1)
        from airag.providers.costs import TICKET
        TICKET.set(t)
        async with p.client.stream("POST", "/chat/completions", json=dict(model="m", messages=[]), headers={{}}):
            pass
    asyncio.run(go())
"""


def killed():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    arrived = threading.Event()

    def take():
        c, _ = s.accept()
        c.recv(100)
        arrived.set()
        time.sleep(30)

    threading.Thread(target=take, daemon=True).start()
    data = tempfile.mkdtemp(prefix="airag-repro-") + "/data"
    child = subprocess.Popen([sys.executable, "-W", "ignore", "-c", KILLED.format(here=os.path.dirname(os.path.abspath(__file__)), data=data, url=f"http://127.0.0.1:{s.getsockname()[1]}/v1", lan=True)],
                             stderr=subprocess.PIPE)
    ok = arrived.wait(20)
    os.kill(child.pid, signal.SIGKILL)
    child.wait()
    ctx = new_ctx(data_dir=data)
    before = [(r["state"], r["cost_kind"]) for r in rows(ctx)]
    ctx.providers.costs.recover_on_startup()
    after = [(r["state"], r["cost_kind"], r["cost_usd"]) for r in rows(ctx)]
    say(not ok or before != [("in_flight", "reserved")] or after != [("settled", "unknown", None)], f"kill -9 while a request was on its way: record {before}, after the next start {after}")


async def main():
    await parallel()
    await thousand_small()
    await borders()
    await clock_back()
    await too_low()

asyncio.run(main())
killed()
