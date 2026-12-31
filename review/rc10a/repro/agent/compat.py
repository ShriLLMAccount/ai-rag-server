"""One sentence asks for something new and says that the old calls keep working. It is read as "compatibility", so a test that passes before and after the
change is enough for "Every requirement is verified", although the new part does not exist. No quotation marks are involved."""
import asyncio
import json
import re
from dataclasses import replace

from lab import Script, files_of, fresh, open_lab, options, plan_of, says
from tasks import T3, accepted, answer

ASK = "Give `price` in parcel/rates.py an optional parameter `express` that makes the price half as high again, but existing calls must keep working."
TEST = "<<<FILE {p}\nfrom parcel.rates import price\n\n\ndef test_r1_existing_calls():\n    assert price(\"home\", 900) == 450\nFILE>>>\n"


def author(req):
    return TEST.format(p=re.search(r"<<<FILE (\S+)", req.messages[0]["content"]).group(1))


async def main():
    t = replace(T3, request=ASK, plan_files=["parcel/rates.py"])
    nothing = {"parcel/rates.py": T3.project["parcel/rates.py"].replace("in cents.", "in whole cents.")}
    with fresh() as tmp:
        h = await open_lab(tmp)
        h.model(Script(planner=plan_of(t), implementer=answer(t, nothing), test_author=answer(t, nothing), acceptance_author=author))
        p = h.project(t.project)
        run, shown = await h.settle(h.create(p, t.request, kind="feature", strategy="standard", plan="auto", acceptance_tests="auto", add_tests=True)), []
        while run["approval"]:
            shown.append([run["approval"]["kind"], [w["text"] for w in run["approval"]["data"].get("warnings", [])]])
            run = await h.go(run, **options(run))
        s = says(run)
        print(json.dumps({"strategy": run["strategy"]["name"], "types": {r["key"]: r["type"] for r in run["requirements"]}, "level_name": run["completion"]["level_name"], **{k: s[k] for k in ("level_text", "tests_text", "tests_show", "points")},
                          "why": [r["why"] for r in run["requirements"]], "hidden tests": accepted(files_of(h, p["id"]), t), "warnings on the way": shown}, indent=1))
        h.ctx.db.close()


asyncio.run(main())
