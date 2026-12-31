"""The task forbids to change a file, named without backticks. The change does it. What does the person see before the approval?"""
import asyncio
import json

from lab import Script, fresh, open_lab, options, says
from tasks import T6, answer

BAD = {"bakery/oven.py": T6.project["bakery/oven.py"].replace("celsius < 100", "celsius <= 99"), **T6.right}


async def main():
    for path in ("bakery/oven.py", "`bakery/oven.py`"):
        with fresh() as tmp:
            h = await open_lab(tmp)
            plan = json.dumps({"understanding": "u", "steps": [{"title": "Tests", "description": "d", "kind": "tests", "files": list(T6.right), "depends_on": []}]})
            h.model(Script(planner=plan, implementer=answer(T6, BAD), test_author=answer(T6, BAD)))
            r = await h.settle(h.create(h.project(T6.project), T6.request.replace("change bakery/oven.py", f"change {path}"), kind="tests"))
            shown = []
            while r["approval"] and r["state"] not in ("BLOCKED", "PAUSED"):
                a = r["approval"]
                shown.append({a["kind"]: [w["text"] for w in a["data"].get("warnings", [])], "must be confirmed": a.get("needs_confirmation")})
                r = await h.go(r, **options(r))
            print(json.dumps({"written as": path, "shown": shown, "state": r["state"], "applied": says(r)["applied"], "level_text": says(r)["level_text"]}, indent=1))
            h.ctx.db.close()


asyncio.run(main())
