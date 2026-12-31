"""The person changes a file that the assistant did not change. Their test passes with the old program and fails with the new one. The run is told nothing."""
import asyncio
import json

from lab import Script, files_of, fresh, open_lab, options, plan_of, says, through
from tasks import T1, answer, run_tests

MINE = {"hall/plan.py": "from hall.times import open_for\n\n\ndef closed(start, end):\n    return open_for(start, end) == 0\n",
        "tests/test_plan.py": "from hall.plan import closed\n\n\ndef test_closed_day():\n    assert closed('08:00', '08:00')\n"}


async def one(ask):
    with fresh() as tmp:
        h = await open_lab(tmp)
        h.model(Script(planner=plan_of(T1), implementer=answer(T1, T1.right)))
        p = h.project(T1.project)
        r = await through(h, h.create(p, T1.request, kind="bugfix"), stop=lambda r: r["approval"]["kind"] == "final")
        for k, v in MINE.items():
            (h.ctx.settings.workspaces_dir / p["id"] / k).write_text(v)
        r = h.agent.get(h.user, r["id"])
        out = {"files that the application names": r["approval"]["drift"], "all changed files (same function, without the restriction)": h.agent.copies.drift(h.agent.engine.load(r["id"])),
               "their test with the old program": run_tests({**T1.project, **MINE}, "tests/test_plan.py")[0] == 0}
        if ask:
            r = await h.settle(h.agent.take_over(h.user, r["id"]))
            while r["approval"] and r["state"] not in ("BLOCKED", "PAUSED"):
                if r["approval"]["kind"] == "final":
                    break
                r = await h.go(r, **options(r))
        else:
            r = await h.go(r, **options(r))
        out |= {"way": "take over called first" if ask else "approved at once", "state": r["state"], "says": says(r)["tests_text"], "reason": r["reason"][:200], "applied": says(r)["applied"],
                "their test in the project afterwards": run_tests(files_of(h, p["id"]), "tests/test_plan.py")[0] == 0}
        h.ctx.db.close()
        return out


async def main():
    for ask in (False, True):
        print(json.dumps(await one(ask), indent=1))


asyncio.run(main())
