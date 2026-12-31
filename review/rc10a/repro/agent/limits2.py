"""Question 4, second part: limits that need counted tokens, long files or time. The scripted provider reports real sizes here. -> limits2.jsonl"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from lab import Script, fresh, open_lab, options, plan_of, says, through
from limits import BAD, BIG, T
from tasks import T8, answer

from airag.agent.service import AgentError
from airag.providers.base import StreamEvent
from airag.retrieval.chunking import estimate_tokens


def counting(p):
    orig = p.stream_chat

    async def stream(req, cancel):
        out = ""
        async for e in orig(req, cancel):
            if e.type == "delta":
                out += e.text
            if e.type == "usage":
                a, b = sum(estimate_tokens(m["content"]) for m in req.messages), estimate_tokens(out)
                e = StreamEvent(type="usage", usage={"prompt_tokens": a, "completion_tokens": b, "total_tokens": a + b})
            yield e

    p.stream_chat = stream


async def run(name, t, script, budget, raise_to=None, *, delay=0.0, worked=0.0, window=None):
    with fresh() as tmp:
        h = await open_lab(tmp)
        p = h.model(script, first_token_delay_s=delay, **({"config": {"max_context": window}} if window else {}))
        counting(p)
        r = h.create(h.project(t.project), t.request, kind=t.kind, budget=budget)
        if worked:
            h.agent.meter.add(r["id"], active_s=worked)
        r = await through(h, r)

        def look(r):
            sizes = [sum(estimate_tokens(m["content"]) for m in q.messages) for q in script.requests]
            return {**{k: says(r)[k] for k in ("state", "code", "reason", "next", "requests", "applied")}, "usage": {k: round(r["usage"][k], 1) for k in ("input_tokens", "output_tokens", "active_s")}, "sizes of the requests, tokens": sizes,
                    "room for an answer": [q.params.max_tokens for q in script.requests]}
        out = {"case": name, "limits": budget, "window of the model": window or 32768, **look(r)}
        if raise_to is not None and r["state"] == "BLOCKED":
            try:
                h.agent.resume(h.user, r["id"])
                out["continue without raising"] = "allowed"
            except AgentError as exc:
                out["continue without raising"] = f"refused: {exc.message}"
                h.agent.resume(h.user, r["id"], budget=raise_to)
            r = await through(h, await h.settle(r["id"]))
            out["after going on"] = look(r)
        h.ctx.db.close()
        return out


def s(t=T, *impl, **kw):
    return Script(planner=plan_of(t), implementer=list(impl) or [answer(t, t.right)], **kw)


async def main():
    wrong = lambda: s(T, BAD[0], repairer=BAD[1:])  # noqa: E731
    with Path(__file__).with_name("limits2.jsonl").open("w") as f:
        for args, kw in (
            (("input tokens 1000", T, s(), {"max_input_tokens": 1000}, {"max_input_tokens": 100000}), {}),
            (("input tokens 3000", T, wrong(), {"max_input_tokens": 3000}, {"max_input_tokens": 100000}), {}),
            (("output tokens 500, corrections", T, s(T, answer(T, {"hall/times.py": BIG["hall/times.py"] + "\n\ndef open_for(start, end):\n    return 1\n" + "# x\n" * 300}), repairer=BAD[1:]), {"max_output_tokens": 500}, {"max_output_tokens": 50000}), {}),
            (("size 1500", T8, s(T8), {"context_tokens": 1500}, {"context_tokens": 0}), {}),
            (("size 2500", T8, s(T8), {"context_tokens": 2500}, {"context_tokens": 0}), {}),
            (("size 4000", T8, s(T8), {"context_tokens": 4000}, {"context_tokens": 0}), {}),
            (("size 8000", T8, s(T8), {"context_tokens": 8000}, {"context_tokens": 0}), {}),
            (("window of the model 4096, no limit", T8, s(T8), {}, None), {"window": 4096}),
            (("window of the model 1024, no limit", T, s(), {}, None), {"window": 1024}),
            (("limit larger than the window", T8, s(T8), {"context_tokens": 100000}, None), {"window": 4096}),
            (("10 seconds for a request, the model needs 12", T, s(), {"request_timeout_s": 10}, None), {"delay": 12}),
            (("1 minute of work, 59.99 s used", T, s(), {"max_minutes": 1}, {"max_minutes": 5}), {"worked": 59.99}),
        ):
            r = await run(*args, **kw)
            f.write(json.dumps(r) + "\n")
            print(json.dumps(r), flush=True)


asyncio.run(main())
