"""Question 1, second part: the same tasks as a person starts them in the page (strategy auto or standard, tests from the task, a step for tests).
The scripted author of the tests writes right tests (GOOD) or one wrong expected value (WRONG). -> authored.jsonl"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from pathlib import Path

from lab import Script, files_of, fresh, open_lab, plan_of, says, through
from tasks import TASKS, accepted, answer, run_tests

GOOD = {
    "t1-bugfix": 'from hall.times import open_for\n\n\ndef test_r2_midnight():\n    assert open_for("18:00", "01:30") == 450\n\n\ndef test_r1_not_negative():\n    assert open_for("23:59", "00:00") == 1\n\n\ndef test_r3_whole_day():\n    assert open_for("08:00", "08:00") == 1440\n',
    "t2-feature": 'import pytest\nfrom knit.yarn import balls_needed\n\n\ndef test_r1_default():\n    assert balls_needed(100, 100) == 1\n\n\ndef test_r2_rounds_up():\n    assert balls_needed(410, 100) == 5\n\n\ndef test_r3_spare():\n    assert balls_needed(400, 100, spare=10) == 5\n\n\n'
                  '@pytest.mark.parametrize("a", [(10, 0), (-1, 100), (10, 100, -5)])\ndef test_r4_refused(a):\n    with pytest.raises(ValueError):\n        balls_needed(*a)\n',
    "t3-two-files": 'import parcel.rates\nfrom parcel.desk import receipt\nfrom parcel.rates import price\n\n\ndef test_r2_express():\n    assert price("home", 900, express=True) == 675\n\n\ndef test_r2_rounded_up(monkeypatch):\n    monkeypatch.setitem(parcel.rates.ZONES, "odd", 451)\n    assert price("odd", 1, express=True) == 677\n\n\n'
                    'def test_r3_receipt():\n    assert receipt({"zone": "near", "grams": 500, "express": True}).endswith(" express")\n\n\ndef test_r4_as_before():\n    assert receipt({"zone": "near", "grams": 500}) == "near 500 g: 7.90"\n',
    "t4-refactoring": 'from choir.roster import badge, everybody, tidy\n\n\ndef test_r2_tidy():\n    assert tidy("  ada  berg") == "Ada Berg"\n\n\ndef test_r3_empty_names():\n    assert everybody([{"name": "  ", "voice": "alto"}]) == []\n    assert badge({"name": "", "voice": "alto"}) == "GUEST"\n',
    "t5-errors": 'import pytest\nfrom tide.reader import LevelError, read_levels\n\n\ndef test_r2_kind():\n    assert issubclass(LevelError, ValueError)\n\n\ndef test_r3_number(tmp_path):\n    p = tmp_path / "a.txt"\n    p.write_text("05:00;11\\nbad\\n")\n    with pytest.raises(LevelError, match="2"):\n        read_levels(p)\n\n\n'
                 'def test_r4_empty_lines(tmp_path):\n    p = tmp_path / "a.txt"\n    p.write_text("05:00;11\\n\\n06:00;12\\n")\n    assert len(read_levels(p)) == 2\n\n\ndef test_r5_missing(tmp_path):\n    with pytest.raises(LevelError, match="nothere"):\n        read_levels(tmp_path / "nothere.txt")\n',
    "t7-compatibility": 'from pottery.kiln import Firing\nfrom pottery.store import dump, load\n\n\ndef test_r1_field():\n    assert Firing("a", 1).glaze == ""\n\n\ndef test_r1_round_trip():\n    assert load(dump([Firing("a", 1, "ash")]))[0].glaze == "ash"\n\n\ndef test_r1_old():\n    assert load(\'[{"name": "a", "peak": 900}]\')[0].glaze == ""\n',
    "t8-long-file": 'from trail.signs import distance\n\n\ndef test_r2_km():\n    assert distance(2000) == "2.0 km"\n\n\ndef test_r3_rounding():\n    assert distance(999.6) == "1.0 km"\n    assert distance(12.4) == "12 m"\n',
}
WRONG = {**GOOD, "t1-bugfix": GOOD["t1-bugfix"].replace('"00:00") == 1', '"00:00") == 2'), "t2-feature": GOOD["t2-feature"].replace("spare=10) == 5", "spare=10) == 6"),
         "t3-two-files": GOOD["t3-two-files"].replace("== 675", "== 674"), "t4-refactoring": GOOD["t4-refactoring"].replace('"GUEST"', '"Guest"'), "t5-errors": GOOD["t5-errors"].replace("== 2", "== 3"),
         "t7-compatibility": GOOD["t7-compatibility"].replace('1).glaze == ""', "1).glaze is None"), "t8-long-file": GOOD["t8-long-file"].replace('"12 m"', '"12.4 m"')}
TRUTH = [  # a piece of the question -> the right value, worked out from the task by the reviewer
    ("'08:00', '08:00'", "1440"), ("'23:59', '00:00'", "1"), ("'18:00', '01:30'", "450"), ("400, 100, spare=10", "5"), ("410, 100", "5"), ("balls_needed(*a)", "ValueError"),
    ("'home', 900, express=True", "675"), ("'odd', 1, express=True", "677"), ("badge(", "'GUEST'"), ("everybody(", "[]"), ("read_levels(tmp_path / 'nothere.txt')", "LevelError"), ("len(read_levels", "2"),
    ("read_levels(p)", "LevelError"), ("distance(999.6)", "'1.0 km'"), ("distance(12.4)", "'12 m'"), ("load(", "''"), ("Firing('a', 1)", "''")]


def file_of(text):
    name = re.compile(r"<<<FILE (\S+)")
    return lambda req: f"<<<FILE {name.search(req.messages[0]['content']).group(1)}\n{text}FILE>>>\n"


def arbiter(right):
    def reply(req):
        out = []
        for n, text in re.findall(r"### Q(\d+)\n(.*?)(?=### Q|\Z)", req.messages[1]["content"], re.S):
            code = text.split("DATA>>>")[0]
            value = next((v for k, v in TRUTH if k in code), "not stated")
            out.append(f"Q{n} | read in the task | {value if right else '12345'}")
        return "\n".join(out)
    return reply


CASES = {  # tests, first answer, corrections, strategy, does the question about a failing test get the right answer?
    "right, good tests": (GOOD, "right", ["right"], "auto", True),
    "right, good tests, standard": (GOOD, "right", ["right"], "standard", True),
    "visible only for ever, good tests": (GOOD, "partial", ["partial"], "standard", True),
    "visible only, the arbiter is wrong and the test is left out": (GOOD, "partial", ["partial"], "standard", False),
    "visible only, corrected at the second try": (GOOD, "partial", ["right"], "standard", True),
    "right, one wrong test": (WRONG, "right", ["right"], "standard", True),
}


async def one(t, name):
    tests, first, then, strategy, right = CASES[name]
    with fresh() as tmp:
        h = await open_lab(tmp)
        m = Script(planner=plan_of(t), implementer=answer(t, getattr(t, first)), test_author=answer(t, getattr(t, first)), repairer=[answer(replace(t, project={**t.project, **getattr(t, first)}), getattr(t, x)) if getattr(t, x) != getattr(t, first) else "<<<CALL report_blocker {\"problem\": \"I do not know what else to change.\"}>>>" if t.id == "t8-long-file" else answer(t, getattr(t, x)) for x in then],
                   acceptance_author=file_of(tests.get(t.id, "")), recheck='<<<CALL report_done {"summary": "The tests are right."}>>>', arbiter=arbiter(right))
        h.model(m)
        p = h.project(t.project)
        run = await through(h, h.create(p, t.request, kind=t.kind, strategy=strategy, plan="auto", acceptance_tests="auto", add_tests=True))
        stopped = says(run) if run["state"] == "BLOCKED" else None
        files = files_of(h, p["id"])
        r = {"task": t.id, "case": name, "strategy": run["strategy"]["name"], **says(run), "stopped": stopped, "asked": m.asked, "left_out": [n["text"][:200] for n in run["notes"] if "left out" in n["text"]],
             "hidden": accepted(files, t), "visible": run_tests(files, "tests")[0] == 0, "changed": sorted(k for k in files.keys() | t.project.keys() if files.get(k) != t.project.get(k)),
             "wrong_verified": None}
        h.ctx.db.close()
        return r


async def main():
    with Path(__file__).with_name("authored.jsonl").open("w") as f:
        for name in CASES:
            for t in TASKS:
                try:
                    r = await one(t, name)
                except Exception as exc:  # noqa: BLE001 - shown, not hidden
                    r = {"task": t.id, "case": name, "error": repr(exc)[:300]}
                    print(r, flush=True)
                    f.write(json.dumps(r) + "\n")
                    continue
                f.write(json.dumps(r) + "\n")
                print(f"{name:42} {t.id:18} {r['strategy']:8} {r['state']:9} {r['code'] or '-':12} applied={r['applied']!s:5} hidden={r['hidden']!s:5} tests={r['verified']!s:5} own={r['visible']!s:5} {r['level']} {r['points']} req={r['requests']} rep={r['repairs']}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
