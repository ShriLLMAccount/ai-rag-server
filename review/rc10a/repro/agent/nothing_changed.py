"""A model says that everything is there already. Nothing is changed, but each point is labelled as changed."""
import asyncio

from lab import Script, fresh, open_lab, plan_of, through
from tasks import T2


async def main():
    with fresh() as tmp:
        h = await open_lab(tmp)
        done = '<<<CALL report_done {"summary": "Everything is there already."}>>>'
        h.model(Script(planner=plan_of(T2), implementer=done))
        r = await through(h, h.create(h.project(T2.project), T2.request, kind="feature"))
        print(r["state"], "| level:", r["completion"]["level_name"], "| changes:", r["result"].get("applied"))
        for x in r["requirements"]:
            print({k: x.get(k) for k in ("key", "state", "state_name", "why", "todo")})
        print(*[ln for ln in h.agent.report(h.user, r["id"]).splitlines() if "changed" in ln.lower()][:8], sep="\n")
        h.ctx.db.close()


asyncio.run(main())
