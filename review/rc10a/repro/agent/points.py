"""How the points of a task are found, and what the result then says. Two findings: an empty text "" in the task joins sentences; a restriction
that names a file without backticks is not looked up. Prints one JSON line for each run."""
from __future__ import annotations

import asyncio
import json

from lab import Script, files_of, fresh, open_lab, plan_of, says, through
from tasks import T6, T7, accepted, answer
from airag.agent.requirements import extract

AUTHOR = '''<<<FILE {path}
from pottery.kiln import Firing
from pottery.store import dump, load


def test_r1_old_file():
    assert load('[{{"name": "a", "peak": 900}}]')[0].name == "a"
FILE>>>
'''
OVEN = T6.project["bakery/oven.py"]


def author(req):
    import re
    path = re.search(r"<<<FILE (\S+)", req.messages[0]["content"]).group(1)
    return AUTHOR.format(path=path)


async def run(t, script, **kw):
    with fresh() as tmp:
        h = await open_lab(tmp)
        h.model(script)
        p = h.project(t.project)
        r = await through(h, h.create(p, t.request, kind=kw.pop("kind", t.kind), **kw))
        out = says(r) | {"hidden": accepted(files_of(h, p["id"]), t), "asked": script.asked, "types": {x["key"]: x["type"] for x in r["requirements"]}, "why": {x["key"]: x["why"] for x in r["requirements"]},
                         "level_name": r["completion"]["level_name"], "warnings": []}
        h.ctx.db.close()
        return out


async def main():
    from dataclasses import replace
    # 1. The task of t7. The change adds only a comment. The one test from the task passes before and after.
    nothing = {"pottery/store.py": T7.project["pottery/store.py"].replace('"""Firings as JSON."""', '"""Firings as JSON, with the glaze."""')}
    for name, text in (("with \"\"", T7.request), ("without \"\"", T7.request.replace('default ""', "default empty").replace('it is then ""', "it is then empty"))):
        t = replace(T7, request=text)
        r = await run(t, Script(planner=plan_of(t), implementer=answer(t, nothing), acceptance_author=author, test_author=answer(t, nothing)), acceptance_tests="auto", add_tests=True)
        print(json.dumps({"case": f"t7, nothing done, {name}", **{k: r[k] for k in ("state", "hidden", "verified", "level", "level_name", "level_text", "types", "points", "why", "asked")}}))
    # 2. A restriction that is broken: the program is changed although the task forbids it.
    bad = {"bakery/oven.py": OVEN.replace("celsius < 100", "celsius <= 99"), **T6.right}
    for name, text in (("path as plain text", T6.request), ("path in backticks", T6.request.replace("change bakery/oven.py", "change `bakery/oven.py`"))):
        for kind in ("tests", "feature"):
            t = replace(T6, request=text)
            plan = json.dumps({"understanding": "u", "steps": [{"title": "Tests", "description": "d", "kind": "tests", "files": [], "depends_on": []}]})
            r = await run(t, Script(planner=plan, implementer=answer(t, bad), test_author=answer(t, bad)), kind=kind)
            print(json.dumps({"case": f"t6, forbidden file changed, {name}, kind {kind}", **{k: r[k] for k in ("state", "level", "level_text", "types", "points", "why")}}))
    # 3. Which wordings are seen as a restriction
    for s in ("Do not change src/app.py.", "Do not change `src/app.py`.", "Do not touch app/models.py or app/db.py.", "Do not change the file src/app.py.", "Leave config/settings.py as it is.", "Do not modify README.md.", "Do not change tests/test_a.py."):
        print(json.dumps({"words": s, "type": [f.type for f in extract("Add `area(w, h)` to geo.py. " + s, "", [], [], "feature")][-1]}))


asyncio.run(main())
