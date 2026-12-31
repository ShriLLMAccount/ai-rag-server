"""Connected workers: a job whose claim answer got lost on the way is never given to anybody else, because the heartbeat of the same worker renews it.

DEMONSTRATES AN EXISTING DEFECT of RC9 (the line that begins with DEFECT); the control case says PASS. The job broker of the application with a clock that is moved by hand;
no worker, no notebook, no model takes part.
Run:  python worker_lost_claim.py      (AIRAG_SRC=<source root> if needed)
"""
import asyncio

from _common import new_ctx, say

from airag.providers.base import ProviderConfig
from airag.workers import broker as B


async def case(heartbeats: bool):
    ctx = new_ctx()
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool", approved_classifications=["public"], config={"default_model": "m"}))
    b, clock = ctx.broker, {"t": 1_800_000_000.0}
    real, B.now = B.now, lambda: clock["t"]
    try:
        token, _ = b.create_enrollment("pool", max_uses=2)
        workers = []
        for n in ("one", "two"):
            _, wt, _ = b.register(token, name=n, models=[{"id": "m"}], capabilities={})
            workers.append(wt)
        jid = await b.submit("pool", {"messages": [{"role": "user", "content": "q"}], "params": {}}, classification="public", model="m", message_id=None, deadline_s=1800)
        got = await b.claim(b.authenticate(workers[0]), 0)       # the server has leased it; the answer never reaches worker one
        assert got and got["id"] == jid
        taken = None
        for step in range(1, 60):                                 # half an hour, 30 seconds at a time
            clock["t"] += 30
            for i, w in enumerate(workers):
                if i or heartbeats:                               # worker one goes on as its program does: heartbeats, and it asks for the next job
                    who = b.authenticate(w)
                    b.heartbeat(who)
                    j = await b.claim(who, 0)
                    if j and j["id"] == jid:
                        taken = step * 30
            b.reap()
            if taken:
                break
        row = ctx.db.one("SELECT status, attempts FROM inference_jobs WHERE id = ?", (jid,))
        if heartbeats:
            say(taken is None, f"worker one is alive and does not know of the job; lease {b.lease_s} s: after {step * 30} s a second worker that waits has "
                + (f"got it (after {taken} s)" if taken else "still not got it") + f"; the job is {row['status']}, attempts {row['attempts']}")
        else:
            say(taken is None, f"control, worker one is gone: a second worker got the job after {taken} s")
    finally:
        B.now = real


asyncio.run(case(False))
asyncio.run(case(True))
