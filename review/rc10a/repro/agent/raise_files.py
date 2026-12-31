"""A run that stopped because of the number of files: does it go on after the limit was raised, and does the advice say so?"""
import asyncio

from lab import Script, fresh, open_lab, plan_of, says, through
from tasks import T3, answer


async def main():
    with fresh() as tmp:
        h = await open_lab(tmp)
        h.model(Script(planner=plan_of(T3), implementer=answer(T3, T3.right)))
        r = await through(h, h.create(h.project(T3.project), T3.request, kind="feature", budget={"max_files": 1}))
        print(r["state"], r["reason_code"], "|", r["reason"], "|", r["next"])
        h.agent.resume(h.user, r["id"], budget={"max_files": 5})
        r = await through(h, await h.settle(r["id"]))
        print("after raising it:", r["state"], says(r)["applied"])
        h.ctx.db.close()


asyncio.run(main())
