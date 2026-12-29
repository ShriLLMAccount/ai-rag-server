"""RC6, corrections after the engineering review (A-1 to A-16): what is read out of a task, and what counts as shown. In the runs below the
program is wrong or was not checked, so none of them may end as verified. Apart from the counter-checks, every test fails with the version
that was reviewed."""

from __future__ import annotations

import time
from typing import Any

import pytest

from airag.agent import examples
from airag.agent.requirements import extract
from fixtures.agent_harness import CALC, Harness
from integration.test_rc6_flow import BODY, COMMAND, RUN, TASK, TESTS, change, point, states

GOOD = {**CALC, "tests/test_prices.py": "from calc.prices import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"}
SUM = "    return sum(prices)\n"
COMMENT = change(f"    # sum of the prices\n{SUM}", SUM)
ALONE = {"acceptance_tests": "never", "add_tests": False}


def add(code: str, more: str = "") -> str:
    return change(f"{SUM}\n\n{code}", SUM) + more


def file(path: str, text: str) -> str:
    return f"<<<FILE {path}\n{text}FILE>>>\n"


MEAN = add("def mean(values):\n    return sum(values) / len(values)\n")
ZERO = add("def mean(values):\n    return 0\n")
T_MEAN = "def test_r1_mean():\n    from calc.prices import mean\n    assert mean([1, 2, 3]) == 2\n"


@pytest.fixture
def h(ctx: Any) -> Harness:
    return Harness(ctx)


async def whole(h: Harness, request: str, *replies: str, files: dict[str, str] | None = None, **kw: Any) -> dict[str, Any]:
    """A run in which every proposal is approved until the result is there."""
    h.model(*replies, *["none"] * 6)
    run = await h.settle(h.create(h.project(files or GOOD), request, **{"acceptance_tests": "auto", "add_tests": True, "plan": "auto", "kind": "feature", **kw}))
    for _ in range(12):
        a = run["approval"]
        if a is None or a["kind"] == "final":
            break
        run = await h.go(run, **({"command": COMMAND, "run_baseline": True} if a["kind"] == "plan" else {**RUN, "acknowledge": True} if a["kind"] == "patch" else {}))
    return run


def rows(text: str, spec: str = "", kind: str = "feature", criteria: list[str] | None = None) -> list[tuple[str, str]]:
    return [(f.type, f.text) for f in extract(text, spec, criteria or [], [], kind)]


def required(text: str, spec: str = "", kind: str = "feature") -> list[str]:
    return [t for k, t in rows(text, spec, kind) if k not in ("context", "excluded")]


# ---- what counts as proof ----------------------------------------------------------------------------------------------------------
async def test_a_file_that_could_not_be_loaded_proves_nothing_about_its_other_tests(h: Harness) -> None:  # A-1
    tests = file("tests/x.py", "from calc.prices import discounted, mean\n\n\ndef test_r1_mean():\n    assert mean([1, 2, 3]) == 2\n\n\ndef test_r2_limit():\n    assert discounted(100, 50) >= 0\n")
    run = await whole(h, "- `mean(values)` returns the average.\n- `discounted(price, percent)` must never go below zero.\n", tests, MEAN)
    assert states(run) == {"R1": "verified", "R2": "weak"} and run["completion"]["level"] != "verified"


async def test_the_values_of_an_approved_test_cannot_be_changed_by_the_author_of_the_change(h: Harness) -> None:  # A-2, B-1
    tests = file("tests/x.py", "import pytest\n\nfrom calc.prices import discounted\n\nCASES = [(200, 10, 180), (50, 10, 45)]\n\n\n" "@pytest.mark.parametrize('price, percent, expected', CASES)\ndef test_r1_percent(price, percent, expected):\n    assert discounted(price, percent) == expected\n")
    keep = '<<<CALL report_done {"summary": "the test is right"}>>>'
    m = h.model(tests, change("    return price - percent // 2\n"), keep, "none", "none", "none")
    run = await h.settle(h.create(h.project(GOOD), "`discounted` has to take off a percentage.\n", kind="feature", acceptance_tests="auto", add_tests=True, plan="auto"))
    path = run["plan"]["steps"][0]["files"][0]
    m.replies[3] = f"{change('    return price - percent // 2 - 0' + chr(10), '    return price - percent // 2' + chr(10))}<<<EDIT {path}\n<<<<<<< SEARCH\nCASES = [(200, 10, 180), (50, 10, 45)]\n=======\nCASES = [(200, 10, 195), (50, 10, 45)]\n>>>>>>> REPLACE\nEDIT>>>\n"
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    assert "(200, 10, 195)" not in str(run["approval"]) and states(run)["R1"] == "failed"
    assert "approved" in m.prompt_text(4), "the model is told why its answer was refused"


@pytest.mark.parametrize(
    ("task", "extra"),
    [
        ("Add `mean(values)` to calc/prices.py without adding new dependencies.\n", {"acceptance_tests": "never"}),  # A-3
        ("- Uploading an existing file in `store(name)` raises `FileExistsError`.\n- Existing settings without `timeout` load with the value 30.\n", {"acceptance_tests": "never"}),  # A-4
        ("`mean(values)` returns the average.\n\nIt keeps working for existing callers of `mean`.\n", {"acceptance_tests": "never"}),  # A-4
    ],
)
async def test_a_comment_fulfils_no_requirement(h: Harness, task: str, extra: dict[str, Any]) -> None:
    run = await whole(h, task, COMMENT, **extra)
    assert "verified" not in {s for k, s in states(run).items() if point(run, k)["type"] != "restriction"}
    assert run["completion"]["level"] in ("unverified", "partial"), run["completion"]


async def test_a_wrong_behaviour_that_stays_is_no_kept_restriction(h: Harness) -> None:  # A-3
    files = {**GOOD, "calc/prices.py": CALC["calc/prices.py"].replace("sum(prices)", "sum(prices) + 5  # shipping"), "tests/test_prices.py": "from calc.prices import discounted\n\n\ndef test_d():\n    assert discounted(3, 1) == 2\n"}
    run = await whole(h, "Do not add shipping to `total`.\n\nWrite down in a comment what `discounted` does.", change("    # price minus percent\n    return price - percent\n"), files=files, **ALONE)
    assert states(run)["R1"] != "verified" and run["completion"]["level"] != "verified"


async def test_a_second_example_with_another_sign_is_a_point_of_its_own(h: Harness) -> None:  # A-5
    same = add("def absolute(x):\n    return x\n")
    run = await whole(h, "Add `absolute(x)` to calc/prices.py.\n\n- `absolute(5)` returns `5`.\n- `absolute(-5)` returns `5`.\n", same, same, strategy="quick")
    assert len(run["requirements"]) == 3 and states(run)["R3"] == "failed" and run["completion"]["level"] == "failed"


EMPTY = {
    "calls only": "def test_r1_mean():\n    from calc.prices import mean\n    mean([1, 2, 6])\n",
    "a tuple is always true": "def test_r1_mean():\n    from calc.prices import mean\n    assert (mean([1, 2, 6]) == 3, 'average')\n",
    "never awaited": "import unittest\n\nfrom calc.prices import mean\n\n\nclass Mean(unittest.TestCase):\n    async def test_r1_mean(self):\n        self.assertEqual(mean([1, 2, 6]), 3)\n",
    "the case that matters may fail": "import pytest\n\nCASES = [([0], 0), pytest.param([1, 2, 6], 3, marks=pytest.mark.xfail(reason='later'))]\n\n\n" "@pytest.mark.parametrize('values, expected', CASES)\ndef test_r1_mean(values, expected):\n    from calc.prices import mean\n    assert mean(values) == expected\n",
}


@pytest.mark.parametrize("text", EMPTY.values(), ids=EMPTY)
@pytest.mark.parametrize("early", [True, False], ids=["from the task", "with the change"])
async def test_a_test_that_checks_nothing_shows_nothing(h: Harness, text: str, early: bool) -> None:  # A-7
    replies = [file("tests/x.py", text), ZERO] if early else [ZERO + file("tests/test_mean.py", text)]
    run = await whole(h, "`mean(values)` returns the average.\n", *replies, **({} if early else ALONE))
    assert states(run)["R1"] != "verified" and run["completion"]["level"] != "verified"


async def test_a_correction_with_a_condition_needs_a_test_of_its_own(h: Harness) -> None:  # A-8
    run = await whole(h, "- `mean([1, 2, 3])` returns `2`.\n- Fix `mean` for lists that contain `None`, they are left out.\n", file("tests/x.py", T_MEAN), MEAN)
    assert states(run) == {"R1": "verified", "R2": "indirect"} and run["completion"]["level"] == "look"


@pytest.mark.parametrize("text", ["import pytest\n\n\n" "@pytest.mark.skip\ndef test_total_of_nothing():\n    assert False\n", "def test_total_of_nothing():\n    pass\n"], ids=["skipped", "empty"])
async def test_a_test_that_was_asked_for_has_to_run_and_to_check_something(h: Harness, text: str) -> None:  # A-9
    run = await whole(h, "Write a test for `total([])`.\n", COMMENT + file("tests/test_more.py", text), **ALONE)
    assert states(run)["R1"] != "verified" and run["completion"]["level"] != "verified"


async def test_the_old_test_does_not_show_the_new_wording(h: Harness) -> None:  # A-10, B-2
    more = "SUMMARY: s\n<<<EDIT tests/test_mean.py\n<<<<<<< SEARCH\n    assert mean([1, 2, 6]) == 3\n=======\n    assert mean([1, 2, 6]) == 3\n\n\ndef test_more():\n    from calc.prices import mean\n    assert mean([1]) == 1\n>>>>>>> REPLACE\nEDIT>>>\n"
    run = await whole(h, "`mean(values)` returns the average.\n", MEAN + file("tests/test_mean.py", T_MEAN.replace("3]) == 2", "6]) == 3")), more, **ALONE)
    assert states(run)["R1"] == "verified"
    run = h.agent.change_requirement(h.user, run["id"], "R1", text="`mean(values)` returns the median of the values, not the average.")
    run = await h.go(run, "reject", note="One more test, please.")
    while run["approval"] and run["approval"]["kind"] != "final":
        run = await h.go(run, **(RUN if run["approval"]["kind"] == "patch" else {}))
    assert states(run)["R1"] != "verified" and run["completion"]["level"] != "verified"


async def test_every_thing_that_a_restriction_names_is_looked_at(h: Harness) -> None:  # A-11
    files = {**GOOD, "tests/test_prices.py": "from calc.prices import discounted\n\n\ndef test_d():\n    assert discounted(3, 1) == 2\n"}
    zero = change("    return 0\n\n\ndef mean(values):\n    return sum(values) / len(values)\n", SUM)
    run = await whole(h, "- `mean([1, 2, 3])` returns `2`.\n- Do not change `total` and leave tests/test_prices.py as it is.\n", file("tests/x.py", T_MEAN), zero, files=files)
    assert states(run)["R2"] == "failed" and "total" in point(run, "R2")["why"] and run["completion"]["level"] == "failed"


@pytest.mark.parametrize(
    "text", ["`discounted(200, 10)` returns `190`, but it should return `180`.", "`discounted(200, 10)` returns `190` instead of `180`.", "`discounted(200, 10)` is `190` and must be `180`.", "Until now `discounted(200, 10)` returns `190`; it must be `180`.", "`discounted(200, 10)` returns `190`; it has to be `180`."]
)
def test_the_wrong_value_of_a_report_is_not_expected(text: str) -> None:  # A-12
    assert "190" not in [e.result for e in examples.find(text)]


async def test_the_file_of_the_author_of_the_change_is_not_from_the_task(h: Harness) -> None:  # A-16
    run = await whole(h, "`mean(values)` returns the average.\nOnly change `calc/prices.py`.\n", MEAN + file("tests/test_acceptance_more.py", T_MEAN), **ALONE)
    assert [t["origin"] for t in point(run, "R1")["tests"]] == ["change"]
    assert states(run)["R2"] == "failed", "a second file was written, whatever its name is"


# ---- what is read out of a task ----------------------------------------------------------------------------------------------------
def test_pairs_that_differ_in_one_sign_or_in_their_place_stay_two() -> None:  # A-5
    assert len(required("- `sign(1)` returns `1`.\n- `sign(-1)` returns `1`.\n- x > 0 is accepted\n- x < 0 is accepted\n")) == 4
    assert len(required("`parse` behaves like this:\n\n- raises `ValueError` for an empty text\n\n`format` behaves like this:\n\n- raises `ValueError` for an empty text\n")) >= 2
    twice = "## parse\n\n- An empty text raises `ValueError`.\n\n## format\n\n- An empty text raises `ValueError`.\n"
    assert len([t for t in required("Do it.", twice) if "empty text" in t]) == 2


@pytest.mark.parametrize(
    "text",
    [
        "If a value is negative, `mean` raises `ValueError`.",
        "An order with a negative amount raises `ValueError`.",
        "`load` returns `None` if a line is broken.",
        "If the download fails, the old file stays.",
        "A failed login is reported as `AuthError`.",
        "Users see only their own orders.",
    ],
)
def test_a_rule_with_a_word_for_a_mistake_is_a_requirement(text: str) -> None:  # A-6
    assert [k for k, _ in rows(f"Add it.\n\n- {text}\n")][1] == "functional"
    found = [(f.type, f.source) for f in extract("Add `mean`.", "", [text], [], "feature")]
    assert ("functional", "criteria") in found, "what a person entered as a criterion always counts"


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        ("Add `mean(values)` to calc/prices.py without adding new dependencies.", ["functional", "restriction"]),  # A-3
        ("`median(values)` returns the middle value, using only the standard library.", ["functional", "restriction"]),
        ("Never delete the last administrator in `remove_user`.", ["functional"]),
        ("Leave out empty lines in `export`.", ["functional"]),
        ("Do not add new dependencies.", ["restriction"]),
        ("Every uploaded document gets a unique number.", ["functional"]),  # A-16
        ("The manual mode overrides the schedule.", ["functional"]),
        ("Mention it in the README.", ["docs"]),
        # RC8: a document that is only the authority for what the program has to do
        ("A group of ten must get the discount, although docs/fares.md says that it should.", ["functional"]),
        ("According to docs/fares.md, `total` must include groups of ten.", ["functional"]),
        ("Round the price as described in the README.", ["functional"]),
        # and one that is itself to be corrected
        ("The README says 5 percent, but it should say 10.", ["docs"]),
        ("docs/fares.md must describe the discount.", ["docs"]),
        ("Correct the example in docs/fares.md.", ["docs"]),
        ("Update docs/fares.md as described in the README.", ["docs"]),
    ],
)
def test_one_word_does_not_decide_what_a_sentence_asks_for(text: str, kinds: list[str]) -> None:
    assert [k for k, _ in rows(text)] == kinds


@pytest.mark.parametrize(("text", "priority"), [("The bonus is 10 percent of the salary.", "must"), ("Optional arguments are passed on to `run`.", "must"), ("(optional) `None` is ignored.", "optional"), ("Nice to have: a dark theme.", "optional")])
def test_only_a_mark_makes_a_point_optional(text: str, priority: str) -> None:  # A-16
    assert [f.priority for f in extract(f"- {text}\n", "", [], [], "feature")] == [priority]


def test_headings_and_bold_lines_that_ask_for_something_are_points() -> None:  # A-13
    spec = "# Mean\n\n`mean([1, 2, 3])` returns `2`.\n\n**`mean` must not accept an empty list.**\n\n## `mean` raises `ValueError` for text\n\n## `mean` ignores `None`\n"
    found = " | ".join(required("Add `mean(values)` to calc/prices.py.", spec))
    assert all(t in found for t in ("must not accept an empty list", "raises `ValueError` for text", "ignores `None`"))
    text = "# Export\n\n## Requirements\n\n- `export` writes CSV.\n\n## Out of scope\n\n- PDF export\n- Excel export\n"
    assert required(text) == ["`export` writes CSV."], "a request can have sections as well"
    assert [t for t in required("Carry out the imported specification.", "# Mean\n\n`mean([1])` returns `1`.\n")] == ["`mean([1])` returns `1`."]


@pytest.mark.parametrize(
    ("text", "n"),
    [
        ("Extend `export`.\n\n- The file:\n  - starts with a header\n  - uses semicolons\n  - raises `ValueError` without rows\n", 4),
        ("Extend `export`.\n\n- Quotes are doubled. Numbers have two digits. An empty value is written as `-`. Dates are ISO.\n", 5),
        ("Extend `export`:\n• writes a header\n• raises `ValueError` without rows\n• uses semicolons\n", 3),
        ("Extend `export`:\na) writes a header\nb) raises `ValueError` without rows\nREQ-3 uses semicolons\nREQ-4 closes the file\n", 4),
        ("Implement `grade(points)`.\n\nThe results are:\n\n| points | grade |\n|--|--|\n| 90 | A |\n| 80 | B |\n| below 0 | raises `ValueError` |\n", 4),
        ("Correct `grade`.\n\nAt the moment the results are wrong:\n\n| points | now | expected |\n|--|--|--|\n| 90 | B | A |\n| -1 | F | raises `ValueError` |\n", 3),
        ("Добавь функцию `mean`. Она возвращает среднее. Для пустого списка она вызывает `ValueError`. Не меняй `total`.", 4),
        ("添加函数 `mean`。空列表时抛出 `ValueError`。不要修改 `total`。", 3),
        ("- The export:\n" + "".join(f"  - column {i} is named `c{i}` and must not be empty\n" for i in range(120)), 120),
    ],
    ids=["nested", "sentences", "dots", "letters", "table", "table of mistakes", "cyrillic", "chinese", "long"],
)
def test_every_point_has_its_own_row(text: str, n: int) -> None:  # A-14
    found = required(text)
    assert n <= len(found) <= n + 1, found


@pytest.mark.parametrize("text", ["J. K. L. M. " * 17_000, "See e.g. A and i.e. B now " * 38_000, "short\n\n" * 80_000, "- a\n" * 200_000], ids=["initials", "abbreviations", "paragraphs", "list"])
def test_a_text_of_any_shape_is_read_in_a_moment(text: str) -> None:  # A-15, B-8
    t = time.process_time()
    extract("Do it.", text, [], [], "feature")
    assert time.process_time() - t < 8, "measured in processor time; the reviewed version needs minutes"


async def test_reading_a_long_task_does_not_hold_up_other_writes(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:  # A-15, B-8
    from airag.agent import service

    seen: list[bool] = []
    real = service.extract

    def watched(*a: Any) -> Any:
        seen.append(h.ctx.db.connection.in_transaction if hasattr(h.ctx.db, "connection") else h.ctx.db._conn().in_transaction if hasattr(h.ctx.db, "_conn") else False)
        return real(*a)

    monkeypatch.setattr(service, "extract", watched)
    h.model("none")
    h.create(h.project(GOOD), "Do it.")
    assert seen == [False]


async def test_a_test_that_leaves_out_what_a_point_names_does_not_verify_it(h: Harness) -> None:
    """The point names two exceptions, its test looks at one. It is for a person to look at, and a confirmation settles it."""
    task = "Add `mean(values)`.\n\n- `mean([])` raises `ValueError`, and `mean(None)` raises `TypeError`.\n"
    good = add("def mean(values):\n    if values is None:\n        raise RuntimeError\n    if not values:\n        raise ValueError\n    return sum(values) / len(values)\n")
    test = "import pytest\n\n\ndef test_r2_empty():\n    from calc.prices import mean\n    with pytest.raises(ValueError):\n        mean([])\n"
    run = await whole(h, task, file("tests/x.py", test), good)
    assert states(run)["R2"] == "look" and "TypeError" in point(run, "R2")["why"] and run["completion"]["level"] != "verified"
    run = h.agent.change_requirement(h.user, run["id"], "R2", decision="confirmed", decision_note="Read it.", rev=point(run, "R2")["rev"], content=run["content"])
    assert states(run)["R2"] == "confirmed"


# ---- C-9 -----------------------------------------------------------------------------------------------------------------------------------
async def test_every_requirement_met_but_an_old_test_broken_is_failed(h: Harness) -> None:
    """Each requirement has its own passing test, and yet the change breaks a test that passed before."""
    breaks = change(BODY).replace("EDIT>>>", f"<<<<<<< SEARCH\n{SUM}=======\n    return sum(prices) + 1\n>>>>>>> REPLACE\nEDIT>>>", 1)
    h.model(TESTS, breaks, breaks, breaks)
    run = await h.settle(h.create(h.project(GOOD), TASK.replace("- Do not change `total`.\n", ""), strategy="standard", plan="auto", acceptance_tests="always", add_tests=True, budget={"max_repairs": 0}))
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    if run["state"] == "BLOCKED":  # the button "keep the change although the tests fail"
        run = await h.settle(h.agent.resume(h.user, run["id"], action="accept"))
    assert set(states(run).values()) == {"verified"}, states(run)
    assert run["completion"]["level"] == "failed" and "The tests did not pass" in run["completion"]["text"]
