"""RC9: a long specification, divided into milestones, carried out in several runs, with what was really shown for each.

EVIDENCE LEVEL: the application with a scripted model; the tests of the example project really run, in the runner of the harness.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from airag.agent import roadmap
from airag.agent.roadmap import GENERAL, RoadmapError, divide, look
from airag.agent.service import AgentError
from fixtures.agent_harness import Harness
from integration.test_rc6_flow import COMMAND, HALF, RIGHT, RUN, TESTS

SPEC = """# Price service

A small library for a shop.

## Restrictions

- Do not add dependencies.

## Milestone 1: Discounts

Correct `discounted`.

- `discounted(200, 10)` returns `180`.
- A percentage above 100 raises `ValueError`.

### Notes

The file is `calc/prices.py`.

## Milestone 2: Totals

- `total([])` returns `0`.
- The report should be formatted properly, as described in the wiki.
- `calc/report.py` contains `summary(prices)`, which returns the total and the number of prices.

## General requirements

- Every function has a docstring.

## Testing

```
python -m pytest -v
```
"""


# ---- dividing ------------------------------------------------------------------------------------------------------------------
def test_headings_with_a_number_become_milestones_and_the_rest_holds_for_all() -> None:
    d = divide(SPEC)
    assert d.how == "names" and [p["title"] for p in d.parts] == ["Milestone 1: Discounts", "Milestone 2: Totals"]
    assert "### Notes" in d.parts[0]["text"] and "Milestone 2" not in d.parts[0]["text"]
    assert "Do not add dependencies" in d.general and "docstring" in d.general and "Totals" not in d.general
    assert d.general.count("\n## ") == 3, "nothing of the document is lost, nothing is there twice"


@pytest.mark.parametrize("heading", ["Phase 3 – Import", "2. Step 2: Export", "Sprint IV", "Meilenstein 2", "Work package 1.2"])
def test_common_names_of_milestones_are_known(heading: str) -> None:
    text = f"# Plan\n\n## {heading}\n\n- `a()` returns `1`.\n\n## {heading.replace('2', '5').replace('3', '4').replace('IV', 'V')} b\n\n- `b()` returns `2`.\n"
    assert divide(text).how == "names"


def test_words_that_only_look_like_milestones_are_not_taken() -> None:
    text = "# Tool\n\n## Parts of the tool\n\nText.\n\n## Step by step\n\nText.\n"
    assert divide(text).parts == []


def test_without_such_headings_the_sections_that_ask_for_something_are_proposed() -> None:
    text = "# Tool\n\n## Background\n\nWe have a shop.\n\n## Import\n\n- `load(path)` returns a list.\n\n## Export\n\n- `save(path)` writes a file.\n\n## Out of scope\n\n- A web page.\n"
    d = divide(text)
    assert d.how == "sections" and [p["title"] for p in d.parts] == ["Import", "Export"] and "Out of scope" in d.general


def test_the_owner_chooses_the_headings() -> None:
    lines = {s["title"]: s["line"] for s in divide(SPEC).sections}
    d = divide(SPEC, [lines["Milestone 2: Totals"], lines["General requirements"]])
    assert [p["title"] for p in d.parts] == ["Milestone 2: Totals", "General requirements"] and "Milestone 1" in d.general
    with pytest.raises(RoadmapError):
        divide(SPEC, [2])


def test_headings_in_code_do_not_divide_anything() -> None:
    assert divide("# A\n\n```\n## Milestone 1\n## Milestone 2\n```\n").parts == []


def test_what_is_unclear_or_missing_is_said_before_the_start() -> None:
    two = look(divide(SPEC).parts[1]["text"], {"calc/prices.py"})
    assert two["testable"] >= 2 and [u for u in two["unclear"] if "properly" in u["text"]] and two["new_files"] == ["calc/report.py"]
    empty = look("## Milestone 3: Ideas\n\nWe will think about it.\n")
    assert empty["testable"] == 0 and "no test can show" in empty["missing"][0]


# ---- over the API --------------------------------------------------------------------------------------------------------------
@pytest.fixture
def h(ctx: Any) -> Harness:
    return Harness(ctx)


@pytest.fixture
def m(h: Harness) -> dict[str, Any]:
    return h.ctx.agent.roadmaps.create(h.user, h.project()["id"], "", SPEC, None)


def maps(h: Harness) -> roadmap.Roadmaps:
    return h.ctx.agent.roadmaps


def project(h: Harness, m: dict[str, Any]) -> dict[str, Any]:
    return dict(h.ctx.db.one("SELECT * FROM projects WHERE id=?", (m["project_id"],)))


def start(h: Harness, m: dict[str, Any], n: int, **kw: Any) -> dict[str, Any]:
    part = m["parts"][n]
    t = maps(h).task(h.user, m["id"], part["id"], {"calc/prices.py"}, [])
    return h.create(project(h, m), t["request"], spec=t["spec"], title=t["title"], part_id=part["id"], acceptance_tests="auto", add_tests=True, plan="auto", **kw)


async def finish(h: Harness, run: dict[str, Any]) -> dict[str, Any]:
    """Approve until the change is in the project."""
    for _ in range(8):
        if run["state"] == "COMPLETED":
            return run
        run = await h.go(run, **(RUN if run["approval"]["kind"] in ("patch", "execution") else {"acknowledge": True}))
    raise AssertionError(run["state"])


async def test_only_the_points_of_the_milestone_are_points_of_its_run(h: Harness, m: dict[str, Any]) -> None:
    h.model(TESTS)
    run = await h.settle(start(h, m, 0))
    table = {r["text"]: r for r in run["requirements"]}
    active = [r["text"] for r in run["requirements"] if r["state"] not in ("context", "excluded")]
    assert any("180" in t for t in active) and any("dependencies" in t for t in active), "the milestone, and what is forbidden everywhere"
    assert not any("total([])" in t for t in table) and not any("docstring" in t for t in active)
    assert GENERAL in h.ctx.db.scalar("SELECT spec_text FROM agent_runs WHERE id=?", (run["id"],))


async def test_a_milestone_counts_as_shown_only_by_tests_of_the_applied_version(h: Harness, m: dict[str, Any]) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(start(h, m, 0)), command=COMMAND)
    now = maps(h).get(h.user, m["id"])
    assert now["parts"][0]["state"] == "waiting" and now["current"]["seq"] == 1 and now["waiting"][0]["run_id"] == run["id"] and now["shown"] == 0
    run = await h.go(run, **RUN)
    run = await finish(h, run)
    now = maps(h).get(h.user, m["id"])
    first = now["parts"][0]
    assert first["runs"][0]["applied"] and first["evidence"]["verified"] == 4 and first["evidence"]["failed"] == [], json.dumps(first["evidence"])
    assert first["state"] == "applied" and [x["text"] for x in first["evidence"]["not_shown"]] == ["The file is `calc/prices.py`."], "one sentence is not shown by a test"
    assert now["shown"] == 0
    assert now["current"]["seq"] == 2 and now["usage"]["requests"] >= 2 and now["checkpoint"]["run_id"] == run["id"]
    # A later run changes the same file: that is said, because the tests ran on the earlier text.
    h.model("SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n    return sum(prices)\n=======\n    return sum(prices, 0)\n>>>>>>> REPLACE\nEDIT>>>\n")
    other = await h.go(await h.settle(h.create(project(h, m), "Tidy `total`.", acceptance_tests="never", add_tests=False, plan="never")), **RUN)
    await finish(h, other)
    assert maps(h).get(h.user, m["id"])["parts"][0]["changed_later"] == ["calc/prices.py"]
    text = maps(h).report(h.user, m["id"])
    assert "Later runs changed `calc/prices.py`" in text and "| 2 | Milestone 2: Totals | not started |" in text and "Statements of models are not counted" in text


async def test_what_a_model_claims_does_not_finish_a_milestone(h: Harness, m: dict[str, Any]) -> None:
    # What the model wrote passes the tests of the project; the limit is missing, and it says that it is finished.
    claim = HALF.replace("SUMMARY: s", "SUMMARY: Everything is implemented and every requirement is fulfilled.")
    h.model(TESTS, claim, claim, claim, claim, claim, claim)
    run = await h.go(await h.settle(start(h, m, 0)), command=COMMAND)
    await h.go(run, **RUN)
    now = maps(h).get(h.user, m["id"])
    first = now["parts"][0]
    assert first["state"] == "waiting" and first["evidence"] is None and now["shown"] == now["done"] == 0
    running = first["runs"][0]["evidence"]
    assert running["level"] != "verified" and running["not_shown"]


async def test_a_test_that_imports_the_program_that_runs_the_tests_adds_no_dependency(h: Harness, m: dict[str, Any]) -> None:
    """RC8 reported "new imports from outside of the project: pytest" for the approved tests of a project that is tested with pytest."""
    h.model(TESTS, RIGHT)
    run = await finish(h, await h.go(await h.settle(start(h, m, 0)), command=COMMAND))
    rule = next(r for r in run["requirements"] if "dependencies" in r["text"])
    assert rule["state"] == "verified", rule["why"]


def test_the_owner_decides_about_a_milestone_and_corrects_its_text(h: Harness, m: dict[str, Any]) -> None:
    one, two = m["parts"]
    now = maps(h).change(h.user, m["id"], one["id"], status="done", note="Done by hand in March.")
    assert now["done"] == 1 and now["shown"] == 0 and now["current"]["seq"] == 2, "said by the owner is not the same as shown"
    now = maps(h).change(h.user, m["id"], two["id"], text="## Totals\n\n- `total([])` returns `0`.\n", title="Totals")
    assert now["parts"][1]["title"] == "Totals" and not now["parts"][1]["look"]["unclear"]
    assert now["sha256"] == m["sha256"], "the document itself is never changed"
    with pytest.raises(RoadmapError):
        maps(h).change(h.user, m["id"], two["id"], text="  ")


def test_an_open_earlier_milestone_is_named_before_a_later_one_starts(h: Harness, m: dict[str, Any]) -> None:
    t = maps(h).task(h.user, m["id"], m["parts"][1]["id"], {"calc/prices.py"}, ["calc/prices.py"])
    assert t["earlier_open"] == ["1. Milestone 1: Discounts"] and t["command"] == "python -m pytest -v" and t["relevant"] == ["calc/prices.py"]


def test_a_milestone_of_another_project_is_refused(h: Harness, m: dict[str, Any]) -> None:
    other = h.project()
    with pytest.raises(AgentError) as exc:
        h.model()
        h.create(other, "x", part_id=m["parts"][0]["id"])
    assert exc.value.status == 404


async def test_deleting_the_specification_keeps_its_runs(h: Harness, m: dict[str, Any]) -> None:
    h.model(TESTS)
    run = await h.settle(start(h, m, 0))
    maps(h).delete(h.user, m["id"])
    assert h.ctx.agent.get(h.user, run["id"])["id"] == run["id"] and maps(h).list(h.user) == []
