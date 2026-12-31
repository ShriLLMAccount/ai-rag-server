"""Question 4: are the limits of a run kept, and does the person see which one stopped it? -> limits.jsonl"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from lab import Script, fresh, open_lab, options, plan_of, says, through
from tasks import T1, T3, answer
from tasks import broken

from airag.agent.service import AgentError

T = T1
TIMES = T.project["hall/times.py"]
BAD = [answer(T, {"hall/times.py": T.right["hall/times.py"] + f"\n\n_first = open_for\n\n\ndef open_for(start, end):\n    return _first(start, end) + {n}\n"}) for n in range(1, 30)]  # another wrong program each time
READ = '<<<CALL read_file {"path": "hall/times.py"}>>>'
BIG = {"hall/times.py": T.right["hall/times.py"] + "".join(f"\n\nEXTRA_{i} = {i}" for i in range(20)) + "\n"}


async def run(name, script, *, t=T, budget=None, raise_to=None, window=None, tokens=None, **kw):
    with fresh() as tmp:
        h = await open_lab(tmp)
        more = {"context_window": window} if window else {}
        h.model(script, **more)
        p = h.project(t.project)
        out = {"case": name, "limits": budget or {}}
        try:
            r = await through(h, h.create(p, t.request, kind=t.kind, budget=budget, **kw))
        except AgentError as exc:
            out["refused at the start"] = exc.message
            return out
        def look(r):
            sizes = [sum(len(m["content"]) for m in q.messages) for q in script.requests]
            return {**{k: says(r)[k] for k in ("state", "code", "reason", "next", "requests", "repairs", "applied")}, "asked": len(script.asked), "by role": {x: script.asked.count(x) for x in dict.fromkeys(script.asked)},
                    "usage": {k: r["usage"][k] for k in ("input_tokens", "output_tokens", "tool_calls")}, "largest request, characters": max(sizes, default=0)}
        out |= look(r)
        if raise_to is not None and r["state"] == "BLOCKED":
            try:
                h.agent.resume(h.user, r["id"])
                out["continue without raising"] = "allowed"
            except AgentError as exc:
                out["continue without raising"] = f"refused: {exc.message}"
                h.agent.resume(h.user, r["id"], budget=raise_to)
            r = await through(h, await h.settle(h.agent.get(h.user, r["id"])))
            out["after going on"] = look(r)
        h.ctx.db.close()
        return out


def s(*impl, **kw):
    return Script(planner=plan_of(T), implementer=list(impl) or [answer(T, T.right)], **kw)


async def main():
    right = answer(T, T.right)
    with Path(__file__).with_name("limits.jsonl").open("w") as f:
        for args, kw in (
            (("corrections: 0", s(BAD[0], repairer=BAD[1:])), {"budget": {"max_repairs": 0}, "raise_to": {}}),
            (("corrections: 1", s(BAD[0], repairer=BAD[1:])), {"budget": {"max_repairs": 1}, "raise_to": {}}),
            (("corrections: 3 (default)", s(BAD[0], repairer=BAD[1:])), {"raise_to": {}}),
            (("corrections: 3, right at the fourth", s(BAD[0], repairer=[*BAD[1:3], right])), {}),
            (("corrections: default, quick", s(BAD[0], repairer=BAD[1:])), {"strategy": "quick", "raise_to": {}}),
            (("requests: 1", s()), {"budget": {"max_requests": 1}, "raise_to": {"max_requests": 5}}),
            (("requests: 3, corrections wrong", s(BAD[0], repairer=BAD[1:])), {"budget": {"max_requests": 3}, "raise_to": {"max_requests": 4}}),
            (("input tokens: 1000", s()), {"budget": {"max_input_tokens": 1000}, "raise_to": {"max_input_tokens": 100000}}),
            (("input tokens: 3000", s(BAD[0], repairer=BAD[1:])), {"budget": {"max_input_tokens": 3000}, "raise_to": {"max_input_tokens": 100000}}),
            (("output tokens: 500", s(answer(T, BIG), repairer=BAD[1:])), {"budget": {"max_output_tokens": 500}, "raise_to": {"max_output_tokens": 50000}}),
            (("size of a request: 1500 tokens", s()), {"budget": {"context_tokens": 1500}}),
            (("size of a request: 4000 tokens", s()), {"budget": {"context_tokens": 4000, "answer_tokens": 512}}),
            (("files that the model reads: 2", s(READ, READ, READ, right)), {"budget": {"max_tool_calls": 2}}),
            (("the model only reads, default limits", s(READ)), {}),
            (("changed files: 1", Script(planner=plan_of(T3), implementer=answer(T3, T3.right))), {"t": T3, "budget": {"max_files": 1}}),
            (("changed lines: 10", s(answer(T, BIG))), {"budget": {"max_changed_lines": 10}}),
            (("unusable answers for ever", s(broken(T))), {}),
            (("limit 0 requests", s()), {"budget": {"max_requests": 0}}),
        ):
            r = await run(*args, **kw)
            f.write(json.dumps(r) + "\n")
            print(json.dumps(r), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
