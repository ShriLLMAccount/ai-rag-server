"""An empty text "" in the task joins the sentences up to the next quotation mark into one point. One test for the first sentence then counts for all."""
import asyncio
import json
import re

from lab import Script, files_of, fresh, open_lab, options, says

PROJECT = {"reading/__init__.py": "", "reading/names.py": '"""Names of the reading group."""\n\n\ndef tidy(name):\n    """The name without spaces at its ends."""\n    return name.strip()\n',
           "tests/test_names.py": 'from reading.names import tidy\n\n\ndef test_spaces():\n    assert tidy(" Ada ") == "Ada"\n'}
NEW = PROJECT["reading/names.py"].replace("    return name.strip()\n", '    if name is None:\n        return ""\n    return name.strip()\n')  # only the first sentence
QUOTED = 'Improve `tidy` in reading/names.py. `tidy(None)` returns "". A number is refused with a TypeError. Several spaces inside of a name become one. The result never ends with ".".'
WORDS = QUOTED.replace('returns "".', "returns an empty text.")
PLAN = json.dumps({"understanding": "u", "steps": [{"title": "Change tidy", "description": "d", "kind": "code", "files": ["reading/names.py"], "depends_on": []}]})


def author(req):
    path = re.search(r"<<<FILE (\S+)", req.messages[0]["content"]).group(1)
    return f"<<<FILE {path}\nfrom reading.names import tidy\n\n\ndef test_r2_none():\n    assert tidy(None) == \"\"\nFILE>>>\n"


async def main():
    for name, text in (('with ""', QUOTED), ("in words", WORDS)):
        with fresh() as tmp:
            h = await open_lab(tmp)
            change = f"SUMMARY: tidy(None) is an empty text now.\n<<<FILE reading/names.py\n{NEW}FILE>>>\n"
            m = Script(planner=PLAN, implementer=change, test_author=change, acceptance_author=author)
            h.model(m)
            p = h.project(PROJECT)
            r = await h.settle(h.create(p, text, kind="feature", strategy="auto", plan="auto", acceptance_tests="auto", add_tests=True))
            warned = []
            while r["approval"] and r["state"] not in ("BLOCKED", "PAUSED"):
                warned += [w["text"] for w in r["approval"]["data"].get("warnings", [])]
                r = await h.go(r, **options(r))
            print(json.dumps({"the task": name, "strategy": r["strategy"]["name"], "state": r["state"], "level": r["completion"]["level_name"], "text": says(r)["level_text"], "points": [[x["key"], x["type"], x["state"], x["text"]] for x in r["requirements"]],
                              "warnings": warned, "asked": m.asked, "applied": says(r)["applied"], "part that is missing": "TypeError" not in files_of(h, p["id"])["reading/names.py"]}, indent=1))
            h.ctx.db.close()


if __name__ == "__main__":
    asyncio.run(main())
