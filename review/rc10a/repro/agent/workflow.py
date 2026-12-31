"""Question 1: every task with scripted right and incomplete answers. python workflow.py -> workflow.jsonl and a table."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from lab import Script, files_of, fresh, open_lab, plan_of, says, through
from tasks import TASKS, accepted, answer, broken, no_place, run_tests

CASES = {
    "right": lambda t: [answer(t, t.right)],
    "visible only": lambda t: [answer(t, t.partial)],
    "always broken syntax": lambda t: [broken(t)],
    "always no such place": lambda t: [no_place(t)],
    "broken once, then right": lambda t: [broken(t), answer(t, t.right)],
    "no such place once, then right": lambda t: [no_place(t), answer(t, t.right)],
    "says done, no change": lambda t: ['<<<CALL report_done {"summary": "Everything is there already."}>>>'],
}


async def one(t, name):
    with fresh() as tmp:
        h = await open_lab(tmp)
        work = CASES[name](t)
        m = Script(planner=plan_of(t), implementer=work, test_author=work, repairer=work[-1])
        h.model(m)
        p = h.project(t.project)
        run = await through(h, h.create(p, t.request, kind=t.kind))
        files = files_of(h, p["id"])
        r = {"task": t.id, "case": name, **says(run), "asked": m.asked, "changed": sorted(k for k in files.keys() | t.project.keys() if files.get(k) != t.project.get(k)),
             "hidden": accepted(files, t), "visible": run_tests(files, "tests")[0] == 0}
        h.ctx.db.close()
        return r


async def main():
    out = Path(__file__).with_name("workflow.jsonl")
    with out.open("w") as f:
        for name in CASES:
            for t in TASKS:
                r = await one(t, name)
                f.write(json.dumps(r) + "\n")
                print(f"{name:32} {t.id:18} {r['state']:10} {r['code'] or '-':17} applied={r['applied']!s:5} hidden={r['hidden']!s:5} tests verified={r['verified']!s:5} level={r['level']} requests={r['requests']}", flush=True)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
