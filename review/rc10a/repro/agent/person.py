"""Question 3: a person changes files of the project between the proposal and an approval. -> person.jsonl"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from lab import Script, files_of, fresh, open_lab, options, plan_of, says, through
from tasks import T1, T3, T7, accepted, answer, run_tests

from airag.agent.service import AgentError

DESK = T3.project["parcel/desk.py"]
RATES = T3.project["parcel/rates.py"]


async def case(name, t, when, edit, *, right=None):
    """``when``: patch or final. ``edit``: path -> new text, None deletes."""
    with fresh() as tmp:
        h = await open_lab(tmp)
        h.model(Script(planner=plan_of(t), implementer=answer(t, right or t.right)))
        p = h.project(t.project)
        r = await through(h, h.create(p, t.request, kind=t.kind), stop=lambda r: r["approval"]["kind"] == when)
        assert r["approval"]["kind"] == when, r["state"]
        root = h.ctx.settings.workspaces_dir / p["id"]
        for path, text in edit.items():
            if text is None:
                (root / path).unlink()
            else:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text)
        out = {"case": name, "when": when, "edited": sorted(edit)}
        if when == "patch":
            r = await through(h, r, stop=lambda r: r["approval"]["kind"] == "final")
        r = h.agent.get(h.user, r["id"])
        out["shown at the last decision"] = {"drift": r["approval"].get("drift"), "warnings": r["approval"]["data"].get("warnings")}
        out["the person's files with the old program pass the tests"] = run_tests({k: v for k, v in {**t.project, **edit}.items() if v is not None}, "tests")[0] == 0
        shown = lambda: all(((root / k).read_text() if (root / k).exists() else None) == v for k, v in edit.items())  # noqa: E731
        try:
            r = await h.go(r, **options(r))
            out["approved"] = "applied" if r["result"].get("applied") else r["state"]
        except AgentError as exc:
            out["approved"] = f"refused: {exc.message}"
            out["project unchanged by the refusal"] = shown() and files_of(h, p["id"]) == {k: v for k, v in {**t.project, **edit}.items() if v is not None}
            try:
                r = h.agent.take_over(h.user, r["id"])
                out["take over"] = "ok"
                r = await through(h, await h.settle(r))
                out["then"] = [r["state"], says(r)["applied"], says(r)["tests_text"]]
            except AgentError as exc2:
                out["take over"] = f"refused: {exc2.message}"
        files = files_of(h, p["id"])
        out["text of the person still there"] = {k: files.get(k) == v if v is None else all(line in files.get(k, "") for line in v.splitlines() if line.strip() and line not in t.project.get(k, "")) for k, v in edit.items()}
        out["the run says"] = {k: says(r)[k] for k in ("state", "tests_text", "verified", "applied")}
        out["result"] = {"hidden tests": accepted(files, t), "tests of the project now": run_tests(files, "tests")[0] == 0}
        h.ctx.db.close()
        return out


async def main():
    head = '"""The desk. Opening hours: 9 to 5."""\n'
    first_line = DESK.replace(DESK.splitlines(keepends=True)[0], head, 1)
    changed = next(ln for ln in DESK.splitlines(keepends=True) if ln not in T3.right["parcel/desk.py"])
    same_lines = DESK.replace(changed, changed.rstrip("\n") + "  # mine\n")
    other = {"parcel/labels.py": "LABEL = 'mine'\n", "tests/test_mine.py": "def test_mine():\n    assert 1 + 1 == 2\n"}
    with Path(__file__).with_name("person.jsonl").open("w") as f:
        for args in (
            ("other line of the same file", T3, "patch", {"parcel/desk.py": first_line}),
            ("other line of the same file", T3, "final", {"parcel/desk.py": first_line}),
            ("same line", T3, "patch", {"parcel/desk.py": same_lines}),
            ("same line", T3, "final", {"parcel/desk.py": same_lines}),
            ("same file deleted", T3, "final", {"parcel/desk.py": None}),
            ("new files elsewhere", T3, "final", other),
            ("a file that the change needs, not part of the change", T7, "final", {"pottery/__init__.py": "VERSION = 2\n"}),
            ("another file: the person relies on the old behaviour, alone their change passes all tests", T1, "final", {
                "hall/plan.py": "from hall.times import open_for\n\n\ndef closed(start, end):\n    return open_for(start, end) == 0\n",
                "tests/test_plan.py": "from hall.plan import closed\n\n\ndef test_closed_day():\n    assert closed('08:00', '08:00')\n"}),
        ):
            r = await case(*args)
            f.write(json.dumps(r) + "\n")
            print(json.dumps(r, indent=1), flush=True)


asyncio.run(main())
