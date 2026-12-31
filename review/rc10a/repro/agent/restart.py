"""Question 2: the same run once without a break and once with a new context between any two steps. -> restart.jsonl
"Step": one handler of the engine (analyse, plan, work, test ...) or one decision of the person. Also: a restart while a model answers (local and cloud
provider), and while the tests run."""
from __future__ import annotations

import asyncio
import contextlib
import json
from dataclasses import replace
from pathlib import Path

from authored import GOOD, WRONG, arbiter, file_of
from lab import Script, files_of, fresh, open_lab, options, plan_of, reopen, says
from tasks import TASKS, accepted, answer
from airag.agent.states import ACTIVE, State

HANDLERS = ("_created", "_analyzing", "_planning", "_ready", "_work", "_testing", "_analyzing_failure", "_reviewing")


async def one_step(h, run_id):
    """Exactly one handler, then the task of the engine is cancelled, as aclose() does."""
    done = []
    for n in HANDLERS:
        orig = getattr(type(h.agent.engine), n)

        async def step(run, orig=orig):
            if done:
                raise asyncio.CancelledError
            done.append(1)
            return await orig(h.agent.engine, run)

        setattr(h.agent.engine, n, step)
    with contextlib.suppress(asyncio.CancelledError):
        await h.agent.engine.drive(run_id)
    return h.agent.get(h.user, run_id)


def script(t, tests, first):
    then = answer(replace(t, project={**t.project, **getattr(t, first)}), t.right) if t.id == "t8-long-file" else answer(t, t.right)
    return Script(planner=plan_of(t), implementer=answer(t, getattr(t, first)), test_author=answer(t, getattr(t, first)), repairer=then, acceptance_author=file_of(tests.get(t.id, "")),
                  recheck='<<<CALL report_done {"summary": "The tests are right."}>>>', arbiter=arbiter(True))


def facts(h, p, run, m, ran, seen, t):
    q = h.ctx.db.query
    rid = run["id"]
    s = says(run)
    return {"states": h.states(run), "asked": list(m.asked), "test commands": ran, "approvals": seen, "patches": sorted(r["status"] for r in q("SELECT p.status FROM patches p JOIN agent_approvals a ON a.subject_id=p.id WHERE a.run_id=?", (rid,))),
            "steps": sorted((r["kind"], r["status"]) for r in q("SELECT kind, status FROM agent_steps WHERE run_id=?", (rid,))), "items": [i["status"] for i in run["items"]],
            "usage": {k: run["usage"][k] for k in ("requests", "input_tokens", "output_tokens")}, "end": {k: s[k] for k in ("state", "applied", "verified", "level_text", "points", "repairs", "tests_text")},
            "files": files_of(h, p["id"]), "hidden": accepted(files_of(h, p["id"]), t)}


async def run(t, tests, first, *, breaks):
    with fresh() as tmp:
        h = await open_lab(tmp)
        m = script(t, tests, first)
        h.model(m)
        p = h.project(t.project)
        r = h.create(p, t.request, kind=t.kind, strategy="standard", plan="auto", acceptance_tests="auto", add_tests=True)
        ran, seen, times = 0, [], 0

        async def again():
            nonlocal h, ran, times
            if breaks:
                ran += len(h.runner.ran)
                h = await reopen(h, m)
                times += 1
            return h.agent.get(h.user, r["id"])

        r = await again()
        for _ in range(80):
            if State(r["state"]) in ACTIVE:
                await one_step(h, r["id"])
            elif r["approval"] and r["state"] not in ("BLOCKED", "PAUSED"):
                seen.append(r["approval"]["kind"])
                h.decide(r, **options(r))
            else:
                break
            r = await again() if breaks else h.agent.get(h.user, r["id"])
        ran += len(h.runner.ran)
        out = facts(h, p, r, m, ran, seen, t) | {"restarts": times}
        h.ctx.db.close()
        return out


async def during_request(cloud):
    t = TASKS[0]
    with fresh() as tmp:
        h = await open_lab(tmp)
        kw = {"locality": "cloud"} if cloud else {}
        gate = asyncio.Event()
        m = script(t, GOOD, "right")
        h.model(m, **kw)
        prov = h.ctx.providers
        p = h.project(t.project, classification="public")
        r = await h.settle(h.create(p, t.request, kind=t.kind))
        h.decide(r, **options(r))
        orig = type(h.agent.engine)._complete

        async def wait(*a, **k):  # the request has been sent, no answer yet
            gate.set()
            await asyncio.sleep(60)
            return await orig(h.agent.engine, *a, **k)

        h.agent.engine._complete = wait
        task = asyncio.create_task(h.agent.engine.drive(r["id"]))
        for _ in range(100):  # the run of the tests before the change comes first
            await asyncio.sleep(0.05)
            if gate.is_set():
                break
            now_ = h.agent.get(h.user, r["id"])
            if now_["approval"] and task.done():
                h.decide(now_, **options(now_))
                task = asyncio.create_task(h.agent.engine.drive(r["id"]))
        n = len(m.asked)
        h = await reopen(h, m, **kw)
        r = h.agent.get(h.user, r["id"])
        first = {"state": r["state"], "code": r["reason_code"], "reason": r["reason"], "next": r["next"], "requests": r["usage"]["requests"]}
        if r["state"] == "PAUSED":
            r = h.agent.resume(h.user, r["id"])
        r = await h.settle(r)
        out = {"case": f"restart during a request, {'cloud' if cloud else 'local'}", "sent": gate.is_set(), "after": first, "answered before/after": [n, len(m.asked)], "then": r["state"], "approval": (r["approval"] or {}).get("kind"),
               "requests": r["usage"]["requests"], "steps": [(s["kind"], s["status"]) for s in h.agent.steps(h.user, r["id"])]}
        h.ctx.db.close()
        return out


async def during_tests(choice):
    t = TASKS[0]
    with fresh() as tmp:
        h = await open_lab(tmp)
        m = script(t, GOOD, "right")
        h.model(m)
        p = h.project(t.project)
        r = await h.settle(h.create(p, t.request, kind=t.kind))
        while r["approval"]["kind"] != "patch":
            r = await h.go(r, **options(r))
        h.runner.gate = asyncio.Event()
        h.decide(r, **options(r))
        n = len(h.runner.ran)
        task = asyncio.create_task(h.agent.engine.drive(r["id"]))
        for _ in range(200):
            await asyncio.sleep(0.02)
            if len(h.runner.ran) > n:
                break
        h = await reopen(h, m)
        r = h.agent.get(h.user, r["id"])
        first = {"state": r["state"], "code": r["reason_code"], "reason": r["reason"], "approval": (r["approval"] or {}).get("kind"), "text": ((r["approval"] or {}).get("data") or {}).get("reason")}
        with contextlib.suppress(asyncio.CancelledError):
            await task
        asked = []
        for _ in range(10):
            if State(r["state"]) in ACTIVE:
                r = await h.settle(r)
            elif r["approval"]:
                asked.append([r["approval"]["kind"], r["approval"]["data"].get("reason") or r["reason"]])
                r = await h.go(r, **options(r))
            else:
                break
        out = {"case": "restart during the tests", "after": first, "decisions after": asked, "then": says(r)["state"], "verified": says(r)["verified"], "applied": says(r)["applied"], "asked": m.asked, "tests run after": len(h.runner.ran)}
        h.ctx.db.close()
        return out


async def main():
    import sys
    if "--during" in sys.argv:
        for x in (await during_request(False), await during_request(True), await during_tests(None)):
            print(json.dumps(x))
        return
    with Path(__file__).with_name("restart.jsonl").open("w") as f:
        for name, tests, first in (("right", GOOD, "right"), ("corrected once", GOOD, "partial"), ("a wrong test", WRONG, "right")):
            for t in TASKS:
                a, b = await run(t, tests, first, breaks=False), await run(t, tests, first, breaks=True)
                n = b.pop("restarts")
                a.pop("restarts")
                diff = {k: [a[k], b[k]] for k in a if a[k] != b[k] and k != "files"} | ({"files": "different"} if a["files"] != b["files"] else {})
                f.write(json.dumps({"task": t.id, "case": name, "restarts": n, "same": not diff, "different": diff, "end": a["end"]}) + "\n")
                print(f"{name:15} {t.id:18} restarts={n:2} same={not diff} {a['end']['state']} {json.dumps(diff)[:600]}", flush=True)
        for x in (await during_request(False), await during_request(True), await during_tests(None)):
            f.write(json.dumps(x) + "\n")
            print(json.dumps(x), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
