"""RC6: from the points of a task to evidence for each of them, with a model that follows a script."""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

import pytest

from airag.agent.engine import MAX_TURNS
from airag.agent.service import AgentError
from airag.agent.states import State as S
from airag.agent.testing import Result
from airag.core.context import build_context
from fixtures.agent_harness import Harness

COMMAND = "python -m pytest -v --tb=short -p no:cacheprovider --continue-on-collection-errors"
RUN = {"run_tests": True, "command": COMMAND}
TASK = "Correct `discounted`.\n\n- `discounted(200, 10)` returns `180`.\n- A percentage above 100 raises `ValueError`.\n- Do not change `total`.\n"
ACC = "tests/test_acceptance_correct_discounted.py"
TESTS = """SUMMARY: s
<<<FILE tests/x.py
import pytest

from calc.prices import discounted


def test_r2_ten_percent():
    assert discounted(200, 10) == 180


def test_r3_too_much():
    with pytest.raises(ValueError):
        discounted(10, 101)
FILE>>>
"""
BODY = "    if percent > 100:\n        raise ValueError(percent)\n    return price - price * percent / 100\n"


def change(body: str, old: str = "    return price - percent\n") -> str:
    return f"SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n{old}=======\n{body}>>>>>>> REPLACE\nEDIT>>>\n"


RIGHT = change(BODY)
HALF = change("    return price - price * percent / 100\n")  # forgets the limit
REST = change(BODY, "    return price - price * percent / 100\n")
MUST_FAIL = "Q1 | the task: a percentage above 100 raises ValueError; 101 is above 100 | ValueError"  # what has to come out, worked out once more


@pytest.fixture
def h(ctx: Any) -> Harness:
    return Harness(ctx)


def new(h: Harness, request: str = TASK, **kw: Any) -> dict[str, Any]:
    return h.create(h.project(kw.pop("files", None)), request, **{"acceptance_tests": "auto", "add_tests": True, "plan": "auto", **kw})


async def ready(h: Harness, *replies: str, run_tests: bool = True, **kw: Any) -> tuple[dict[str, Any], Any]:
    """A run whose tests from the task are approved; it waits with the first proposal of a change."""
    m = h.model(TESTS, *replies)
    run = await h.go(await h.settle(new(h, **kw)), command=COMMAND)
    return await h.go(run, **(RUN if run_tests else {})), m


def states(run: dict[str, Any]) -> dict[str, str]:
    return {r["key"]: r["state"] for r in run["requirements"]}


def point(run: dict[str, Any], key: str) -> dict[str, Any]:
    return next(r for r in run["requirements"] if r["key"] == key)


# ---- the whole way -------------------------------------------------------------------------------------------------------
async def test_from_the_points_of_the_task_to_evidence_for_each(h: Harness) -> None:
    m = h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and not m.requests, "one step needs no request for a plan"
    assert [(s["kind"], s["files"]) for s in run["plan"]["steps"]] == [("acceptance", [ACC]), ("code", [])]
    assert [r["type"] for r in run["requirements"]] == ["functional", "functional", "functional", "restriction"]
    assert set(states(run).values()) == {"open"} and run["completion"]["level"] == "empty"
    run = await h.go(run, command=COMMAND)
    asked = m.prompt_text(0)
    assert "[R3] A percentage above 100" in asked and "return price - percent" in asked and "Write the tests for R1, R2, R3" in asked
    assert run["approval"]["data"]["role"] == "acceptance_author" and states(run) == dict.fromkeys(("R1", "R2", "R3", "R4"), "planned")
    assert {w["code"] for w in run["approval"]["data"]["warnings"]} == {"no_test"}, "R1 has no test of its own"
    run = await h.go(run, **RUN)
    assert states(run) == {"R1": "planned", "R2": "test_ready", "R3": "test_ready", "R4": "planned"}
    assert {t["before"] for r in run["requirements"] for t in r["tests"]} == {"failed"}
    # The author of the change does not see what is tested.
    asked = m.prompt_text(1)
    assert "test_acceptance" not in asked and "test_r3" not in asked and "2 failed" not in asked
    assert "read_file" not in asked, "every file is in the request, so there is nothing to ask for"
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == 2
    assert states(run) == dict.fromkeys(("R1", "R2", "R3", "R4"), "verified") and run["completion"]["level"] == "verified"
    assert "failed without the change" in point(run, "R3")["why"] and "R2" in point(run, "R1")["why"]
    assert [(e["kind"], e["outcome"], e["detail"]) for e in point(run, "R4")["evidence"]] == [("check", "passed", "total in calc/prices.py is as it was")]
    run = await h.go(run)
    assert run["state"] == "COMPLETED" and run["result"]["completion"]["level"] == "verified" and states(run)["R3"] == "verified"
    assert all(s["done"] for s in run["completion"]["stages"])
    assert h.agent.list_runs(h.user)[0]["completion"] == {k: run["completion"][k] for k in ("level", "level_name", "text")} | {"confirmed": 0, "narrowed": False}


async def test_a_task_that_is_done_already_ends_without_a_change(h: Harness) -> None:
    files = {"calc/prices.py": f"def discounted(price, percent):\n{BODY}\n\ndef total(prices):\n    return sum(prices)\n"}
    run, m = await ready(h, '<<<CALL report_done {"summary": "discounted does this already"}>>>', files=files)
    asked = m.prompt_text(1)
    assert "all of them pass before any change" in asked and "test_r3" not in asked, "it learns that they pass, not what they look at"
    run = await h.go(run, command=COMMAND)  # the whole once more
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == 2, run["reason"]
    assert run["completion"]["level"] not in ("verified", "failed")
    assert [c["path"] for c in h.agent.engine.total_changes(h.agent.row(h.user, run["id"]))] == [ACC], "the program stays as it was"


async def test_a_forgotten_point_is_found_and_named_to_the_model(h: Harness) -> None:
    run, m = await ready(h, HALF, MUST_FAIL, REST)
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and states(run)["R3"] == "failed" and states(run)["R2"] == "verified"
    assert run["completion"]["level"] == "failed" and "R3" in run["completion"]["text"]
    blind = m.prompt_text(2)
    assert "with WHAT:\n        discounted(10, 101)" in blind and "pytest.raises" not in blind and "DID NOT RAISE" not in blind, "neither the expectation nor the result"
    assert "percent / 100" not in blind and "test_r2" not in blind, "no change is shown, and nothing about tests that pass"
    asked = m.prompt_text(3)
    assert "[R3] A percentage above 100 raises `ValueError`." in asked and "an exception was expected" in asked and "test_r3_too_much" in asked
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R3"] == "verified"


async def test_a_result_that_does_not_fulfil_the_task_has_to_be_accepted_knowingly(h: Harness) -> None:
    run, _ = await ready(h, HALF, budget={"max_repairs": 0})
    run = await h.go(run, **RUN)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "repair_limit"
    run = await h.settle(h.agent.resume(h.user, run["id"], action="accept"))
    run = await h.go(run, "reject") if run["approval"]["kind"] == "execution" else run
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["approval"]["needs_confirmation"] == ["not_fulfilled"]
    with pytest.raises(AgentError, match="Not fulfilled: R3"):
        h.decide(run)
    run = await h.go(run, acknowledge=True)
    assert run["state"] == "COMPLETED" and run["result"]["completion"]["level"] == "failed", "accepted is not the same as fulfilled"


async def test_evidence_is_void_when_the_files_change(h: Harness) -> None:
    run, _ = await ready(h, RIGHT, "SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n    return sum(prices)\n=======\n    return sum(prices) + 0\n>>>>>>> REPLACE\nEDIT>>>\n")
    run = await h.go(run, **RUN)
    assert states(run)["R3"] == "verified"
    run = await h.go(run, "reject", note="Also add zero to the total.")
    run = await h.go(run)  # accepted without running the tests
    assert run["approval"]["kind"] == "execution" and states(run)["R3"] == "outdated"
    run = await h.go(run, "reject")
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R3"] == "outdated"
    assert states(run)["R4"] == "failed" and "total in calc/prices.py was changed" in point(run, "R4")["why"], "the restriction still counts"


# ---- protection of the approved tests ---------------------------------------------------------------------------------------
async def test_the_author_of_the_change_cannot_touch_the_approved_tests(h: Harness) -> None:
    cheat = HALF + f"<<<EDIT {ACC}\n<<<<<<< SEARCH\n        discounted(10, 101)\n=======\n        raise ValueError\n>>>>>>> REPLACE\nEDIT>>>\n"
    run, m = await ready(h, HALF, MUST_FAIL, cheat, REST)
    run = await h.go(run, **RUN)
    assert f"{ACC} contains tests that the user approved" in m.prompt_text(4)
    assert [f["path"] for f in run["approval"]["patch"]["files"]] == ["calc/prices.py"]


WRONG = TESTS.replace("== 180", "== 181")
WORDS = TASK.replace("`discounted(200, 10)` returns `180`.", "The percentage is taken off the price.")  # without an example that the application tests itself


async def wrong_test(h: Harness, *replies: str, tests: str = WRONG, **kw: Any) -> tuple[dict[str, Any], Any]:
    """The change is right, and a test from the task is not. The run waits with what it proposes about it."""
    m = h.model(tests, RIGHT, *replies)
    run = await h.go(await h.settle(new(h, WORDS, **kw)), command=COMMAND)
    assert "own_values" in {w["code"] for w in run["approval"]["data"]["warnings"]}, "181 is not in the task"
    return await h.go(await h.go(run, **RUN), **RUN), m


async def test_a_wrong_value_in_a_test_is_worked_out_again_and_only_a_person_can_change_it(h: Harness) -> None:
    run, m = await wrong_test(h, "Q1 | ten percent of 200 is 20, 200 - 20 | 180")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["needs_confirmation"] == ["changes_acceptance"]
    blind = m.prompt_text(2)
    assert "discounted(200, 10) == WHAT" in blind and "181" not in blind and "180.0" not in blind and "percent / 100" not in blind
    text = run["approval"]["data"]["warnings"][0]["text"]
    assert text.startswith("changes a test") and "expects 181" in text and "it is 180" in text
    assert [f["path"] for f in run["approval"]["patch"]["files"]] == [ACC] and "== 180.0" in run["approval"]["patch"]["files"][0]["diff"]
    with pytest.raises(AgentError, match="confirm"):
        h.decide(run, **RUN)
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R2"] == "verified" and len(m.requests) == 3
    assert h.runner.ran == [COMMAND] * 4, "a corrected test runs once more without the change, to see that it notices something"


async def test_a_test_that_nobody_confirms_can_be_left_out_and_its_point_stays_unproven(h: Harness) -> None:
    for answer, why in (("Q1 | no sentence says it | not stated", "the task does not say what it expects: 181"), ("Q1 | 200 - 10 | 190", "worked out from the task again: 190")):
        run, _ = await wrong_test(h, answer)
        assert run["approval"]["data"]["aside"] and why in run["approval"]["data"]["warnings"][0]["text"], answer
        assert "Without them R2 will not count as verified" in run["approval"]["data"]["summary"]
        run = await h.go(run, **RUN, acknowledge=True)
        assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R2"] != "verified" and states(run)["R3"] == "verified"
        assert run["completion"]["level"] not in ("verified", "failed")


async def test_whoever_keeps_the_test_gets_a_correction_and_is_not_asked_again(h: Harness) -> None:
    bend = change("    return price - price * percent / 100 + 1\n", "    return price - price * percent / 100\n")
    program = "def discounted(price, percent):\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n"
    run, m = await wrong_test(h, "Q1 | 200 - 20 | 180", bend, files={"calc/prices.py": program})
    run = await h.go(run, "reject", note="In our shop it is 181.")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and [f["path"] for f in run["approval"]["patch"]["files"]] == ["calc/prices.py"]
    assert "In our shop it is 181." in m.prompt_text(3) and "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R2"] == "verified"


async def test_a_correction_for_a_test_from_the_task_must_not_break_a_test_of_the_project(h: Harness) -> None:
    bend = change("    return price - price * percent / 100 + 1\n", "    return price - price * percent / 100\n")
    run, m = await wrong_test(h, "Q1 | 200 - 19 | 181", bend)
    run = await h.go(run, **RUN)
    assert run["approval"]["data"]["aside"], "the project has a test that says 180"
    text = h.agent.engine.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py")
    assert "+ 1" not in text and "price * percent / 100" in text
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] != "failed"


async def test_a_correction_that_gets_no_further_is_taken_back_and_a_person_decides_about_the_test(h: Harness) -> None:
    worse = change("    return price - price * percent / 100 - 0\n", "    return price - price * percent / 100\n")
    run, m = await wrong_test(h, "Q1 | 200 - 19 | 181", worse)
    assert run["approval"]["patch"]["files"][0]["path"] == "calc/prices.py", "the test was confirmed, so the program is corrected"
    before = h.agent.engine.briefing.text_of(run["copy_id"], "calc/prices.py") if "copy_id" in run else None
    run = await h.go(run, **RUN)
    data = run["approval"]["data"]
    assert data["aside"] and "still fail after a correction" in data["summary"] and "test_r2_ten_percent" in data["warnings"][0]["text"] and len(m.requests) == 4
    now = h.agent.engine.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py")
    assert "- 0\n" not in now and before in (None, now), "the program is as it was before the correction"
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R2"] != "verified" and "- 0\n" not in now


async def test_an_example_of_the_task_is_never_doubted(h: Harness) -> None:
    wrong, right = change("    return price - percent / 100\n"), change("    return price - price * percent / 100\n", "    return price - percent / 100\n")
    m = h.model(wrong, right)
    run = await h.go(await h.settle(new(h, "`discounted(200, 10)` must return `180`.", strategy="auto")), command=COMMAND)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert "A change you made did not pass the tests" in m.prompt_text(1), "it is corrected at once"
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == 2


async def test_a_test_that_a_person_edited_is_not_doubted_by_a_model(h: Harness) -> None:
    m = h.model(TESTS, RIGHT, change("    return price - price * percent / 100 + 1\n", "    return price - price * percent / 100\n"))
    program = "def discounted(price, percent):\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n"
    run = await h.go(await h.settle(new(h, WORDS, files={"calc/prices.py": program})), command=COMMAND)
    mine = h.agent.proposed_text(h.user, run["id"], ACC)["content"].replace("== 180", "== 181")
    run = await h.go(await h.go(run, **RUN, edits={ACC: mine}), **RUN)
    assert "A change you made did not pass the tests" in m.prompt_text(2), "nothing is worked out again"
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and states(run)["R2"] == "verified" and len(m.requests) == 3


async def test_a_blocker_about_the_tests_leads_to_a_decision_about_them(h: Harness) -> None:
    stuck = '<<<CALL report_blocker {"problem": "The tests contradict the task: 200 minus ten percent is 180"}>>>'
    run, m = await wrong_test(h, "Q1 | 200 - 19 | 181", stuck)
    data = run["approval"]["data"]
    assert data["aside"] and "200 minus ten percent is 180" in data["summary"] and "not checked" in data["summary"] and len(m.requests) == 4
    # What only a person can answer goes to the person.
    run, m = await ready(h, HALF, MUST_FAIL, stuck.replace("}>>>", ', "question": "Is that right?"}>>>'))
    run = await h.go(run, **RUN)
    assert run["reason_code"] == "question" and len(m.requests) == 4, run["reason"]


async def test_saying_twice_in_plain_words_that_it_cannot_be_done_is_a_question(h: Harness) -> None:
    sorry = "I\u2019m sorry, but I cannot do this: it is unclear which rounding you want."
    run, m = await ready(h, sorry, sorry, RIGHT)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "question" and "which rounding" in run["reason"] and len(m.requests) == 3
    run = await h.settle(h.agent.resume(h.user, run["id"], note="Do not round."))
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and "Do not round." in m.prompt_text(3)


async def test_an_author_of_tests_that_misses_something_is_not_made_to_invent_it(h: Harness) -> None:
    sorry = "I'm sorry, but the task does not provide enough detail about the discount."
    m = h.model(sorry, TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "question" and "enough detail" in run["reason"] and len(m.requests) == 1
    run = await h.settle(h.agent.resume(h.user, run["id"], note="Ten percent of 200 is 20."))
    assert run["approval"]["data"]["role"] == "acceptance_author" and "Ten percent of 200 is 20." in m.prompt_text(1)
    # Without anything new to say it goes on without tests instead of inventing a value.
    m = h.model(sorry, sorry, sorry, RIGHT)
    run = await h.go(await h.settle(new(h, WORDS)), command=COMMAND)
    run = await h.settle(h.agent.resume(h.user, run["id"], note="Decide yourself."))
    assert run["approval"]["patch"]["files"][0]["path"] == "calc/prices.py" and len(m.requests) == 4
    assert any("enough detail" in n["text"] and "No tests were written" in n["text"] for n in run["notes"])


async def test_after_a_correction_that_crashes_nobody_doubts_the_tests(h: Harness) -> None:
    crash = change(BODY.replace("percent > 100", "percent > price.limit"), "    return price - price * percent / 100\n")
    run, m = await ready(h, HALF, MUST_FAIL, crash, REST)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 5, run["reason"]
    asked = m.prompt_text(4)
    assert "You check acceptance tests" not in asked and "taken back" in asked and "limit" in asked
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] == "verified"


async def test_a_test_that_creates_something_without_its_values_gets_a_second_look_with_the_definition(h: Harness) -> None:
    """In a larger project the author of the tests does not see every file. Otherwise the model bends the program to fit the test."""
    files = {
        "calc/prices.py": "def discounted(price, percent):\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n",
        "calc/model/order.py": "from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass Order:\n    number: int\n    price: int\n    # the unit is a cent\n",
        **{f"other/part{i}.py": "".join(f"def filler_{i}_{j}(a):\n    return a + {j}\n\n\n" for j in range(60)) for i in range(40)},
    }
    empty = TESTS.replace("import discounted\n", "import discounted\nfrom calc.model.order import Order\n").replace("discounted(200, 10)", "discounted(Order().price, 10)")
    m = h.model(empty, empty.replace("Order()", "Order(1, 200)"), RIGHT)
    run = await h.go(await h.settle(new(h, files=files)), command=COMMAND)
    assert "the unit is a cent" not in m.prompt_text(0)
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["data"]["role"] == "acceptance_author" and len(m.requests) == 2, run["reason"]
    asked = m.prompt_text(1)
    assert "You check acceptance tests" in asked and "missing 2 required positional arguments" in asked and "the unit is a cent" in asked
    run = await h.go(await h.go(run, **RUN, acknowledge=True), **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] == "verified", run["reason"]


async def test_a_test_that_cannot_work_is_corrected_before_the_change(h: Harness) -> None:
    broken = TESTS.replace("def test_r2_ten_percent():", "def test_r2_ten_percent(prices):")
    m = h.model(broken, TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["data"]["warnings"][0]["code"] == "changes_acceptance"
    assert "fixture 'prices' not found" in m.prompt_text(1) and "The change does not exist yet" in m.prompt_text(1) and "changed program" not in m.prompt_text(1)
    run = await h.go(run, **RUN, acknowledge=True)
    assert len(m.requests) == 3 and {t["before"] for t in point(run, "R2")["tests"]} == {"failed"}
    run = await h.go(run, **RUN)
    assert run["completion"]["level"] == "verified"


# ---- tests that show nothing ---------------------------------------------------------------------------------------------------
async def test_a_test_that_passes_without_the_change_verifies_nothing(h: Harness) -> None:
    weak = TESTS.replace("    with pytest.raises(ValueError):\n        discounted(10, 101)", "    assert discounted(100, 0) == 100")
    m = h.model(weak, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert len(m.requests) == 2 and states(run)["R3"] == "weak" and states(run)["R2"] == "verified"
    assert run["completion"]["level"] == "partial" and "R3" in run["completion"]["text"]


async def test_tests_that_were_not_run_before_the_change_are_run_without_it_afterwards(h: Harness) -> None:
    run, _ = await ready(h, RIGHT, run_tests=False)
    assert run["approval"]["data"]["also_without"]
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and h.runner.ran == [COMMAND, COMMAND]
    assert {t["before"] for t in point(run, "R3")["tests"]} == {"failed"} and states(run)["R3"] == "verified"
    assert h.agent.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py").count("ValueError") == 1, "only the test copy went back"


async def test_tests_without_the_numbers_of_the_requirements_need_only_a_short_question(h: Harness) -> None:
    plain = TESTS.replace("test_r2_", "test_").replace("test_r3_", "test_")
    m = h.model(plain, "test_ten_percent: R2\ntest_too_much: R3")
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    asked = m.prompt_text(1)
    assert "[R3] A percentage above 100" in asked and "def test_too_much" in asked and "return price - percent" not in asked, "the program is not needed for that"
    assert len(asked) < len(m.prompt_text(0)) * 0.8
    assert run["approval"]["kind"] == "patch" and "the model was asked" in str(run["approval"]["data"]) and len(m.requests) == 2
    run = await h.go(run, **RUN)
    assert "test_r2_ten_percent" in str(point(run, "R2")["tests"]) and "test_r3_too_much" in str(point(run, "R3")["tests"])
    assert states(run)["R2"] == states(run)["R3"] == "test_ready"


async def test_without_an_answer_to_the_short_question_the_file_is_asked_for_again(h: Harness) -> None:
    m = h.model(TESTS.replace("test_r2_", "test_").replace("test_r3_", "test_"), "I am not sure.", TESTS)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert "has to begin with test_r" in m.prompt_text(2) and run["approval"]["kind"] == "patch" and len(m.requests) == 3


async def test_unusable_tests_do_not_stop_the_work(h: Harness) -> None:
    m = h.model("no tests", "again none", "still none", RIGHT)
    run = await h.go(await h.settle(new(h, TASK.replace("`discounted(200, 10)` returns `180`", "Ten percent of 200 leave 180"))), command=COMMAND)
    assert run["items"][0]["status"] == "skipped" and len(m.requests) == 4
    assert any("No tests were written from the task" in n["text"] for n in run["notes"])
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"] and states(run)["R3"] == "implemented"
    assert run["completion"]["level"] == "partial", "passed tests alone say little"


async def test_going_on_without_the_proposed_tests(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    run = await h.go(run, "reject", leave_out=True)
    assert run["items"][0]["status"] == "skipped" and run["approval"]["data"]["role"] == "implementer"


# ---- strategies --------------------------------------------------------------------------------------------------------------
async def test_a_small_task_with_an_example_needs_one_request(h: Harness) -> None:
    m = h.model(change("    return price - price * percent / 100\n"))
    run = await h.settle(new(h, "`discounted(200, 10)` must return `180`.", strategy="auto"))
    assert run["strategy"]["name"] == "quick" and run["strategy"]["asked"] == "auto" and run["strategy"]["why"]
    run = await h.go(run, command=COMMAND)
    assert run["approval"]["data"]["model"] is None and "test_r1_example_1" in run["approval"]["patch"]["diff_text"]
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert len(m.requests) == 1 and run["completion"]["level"] == "verified"


async def test_a_quick_run_gets_more_corrections_after_a_failure_but_only_if_nobody_chose_it(h: Harness) -> None:
    bad, worse = change("    return price - percent / 100\n"), change("    return price * percent\n", "    return price - percent / 100\n")
    for asked, state in (("auto", "AWAITING_PATCH_APPROVAL"), ("quick", "BLOCKED")):
        h.model(bad, worse, change("    return price - price * percent / 100\n", "    return price * percent\n"))
        run = await h.go(await h.settle(new(h, "`discounted(200, 10)` must return `180`.", strategy=asked)), command=COMMAND)
        run = await h.go(await h.go(await h.go(run, **RUN), **RUN), **RUN)
        assert run["state"] == state, (asked, run["reason"])
        how = run["strategy"]
        assert how["name"] == "quick" and [c["to"] for c in how["changes"]] == (["more corrections are allowed"] if asked == "auto" else [])


async def test_a_thorough_run_looks_at_what_no_test_shows(h: Harness) -> None:
    look = {"points": [{"requirement": "R1", "verdict": "done", "file": "calc/prices.py", "line": "return round(price, 1)", "reason": "it is there"}]}
    plan = {"steps": [{"title": "Do it", "description": "x", "kind": "code", "files": ["calc/prices.py"], "covers": ["R1", "R2"], "depends_on": []}]}
    m = h.model(json.dumps(plan), TESTS.replace("test_r2", "test_r9").replace("test_r3", "test_r2"), TESTS.replace("test_r2", "test_r9").replace("test_r3", "test_r2"), RIGHT, json.dumps(look))
    run = await h.settle(new(h, "The function should be easy to read.\n\nA percentage above 100 raises `ValueError`.\n", strategy="thorough"))
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == 5
    assert "You check whether a finished change" in m.prompt_text(4)
    r1 = point(run, "R1")
    assert r1["state"] == "implemented" and "quotes nothing that is in the change" in r1["why"], "an invented quotation is noticed"


# ---- which files a request shows -------------------------------------------------------------------------------------------
def sent(m: Any, n: int) -> str:
    return "\n".join(str(x["content"]) for x in m.requests[n].messages)


async def test_a_small_program_is_shown_completely_to_both_authors(h: Harness) -> None:
    """The mistake is in a file that no word of the task points at. A real model saw only the list of its definitions and tested the present behaviour."""
    files = {
        "meet/protocol.py": "from meet.ranking import places\n\n\ndef protocol(swims):\n    return [f'{p}. {s}' for p, s in places(swims)]\n",
        "meet/ranking.py": "def places(rows):\n    return list(enumerate(sorted(rows), start=1))  # THE_CAUSE\n",
        "meet/other.py": "def unrelated():\n    return 'ALSO_SHOWN'\n",
        "tests/test_protocol.py": "from meet.protocol import protocol\n\n\ndef test_one():\n    assert protocol(['a']) == ['1. a']\n",
    }
    new_file = "SUMMARY: s\n<<<FILE meet/more.py\nX = 1\nFILE>>>\n"
    run, m = await ready(h, new_file, files=files, request="In the protocol two equal swimmers must get the same place.", run_tests=False)
    author, coder = sent(m, 0), sent(m, 1)
    for text in (author, coder):
        assert "THE_CAUSE" in text and "ALSO_SHOWN" in text and "list of its definitions" not in text
    assert "only to look at" not in coder  # which file has to change is only a guess here


async def test_a_program_that_is_not_small_is_not_shown_completely(h: Harness) -> None:
    files = {f"meet/part{i}.py": f"def f{i}():\n    return 'BODY_{i}'\n" + "".join(f"\n\ndef g{i}_{k}(a):\n    return a + {k}\n" for k in range(40)) for i in range(12)}
    run, m = await ready(h, "SUMMARY: s\n<<<FILE meet/more.py\nX = 1\nFILE>>>\n", files=files | {"meet/__init__.py": ""}, request="`f3` in meet/part3.py must return `'x'`.", run_tests=False)
    assert "BODY_3" in sent(m, 0) and sum(f"BODY_{i}'" in sent(m, 0) for i in range(12)) < 4


LONG = "".join(f"\n\ndef filler_{k}(a):\n    return a + {k}\n" for k in range(60))
FAR = {  # the test names neither the function nor the file with the mistake, and three files lie between them
    "reg/__init__.py": "",
    "reg/plan.py": f"from reg.interval import is_due\n\n\ndef due(trees, today):\n    return [t for t in trees if is_due(t, today)]\n{LONG}",
    "reg/interval.py": f"from reg.dates import add_months\n\n\ndef is_due(tree, today):\n    return add_months(tree, 12) <= today\n{LONG}",
    "reg/dates.py": f"def add_months(day, months):\n    year, month = day\n    return (year + months // 12, month % 12)  # THE_CAUSE\n{LONG}",
    "reg/words.py": f"def december_trees_inspected():\n    return 'ONLY_SIMILAR_WORDS'\n{LONG}",
    "tests/test_plan.py": "from reg.plan import due\n\n\ndef test_december():\n    assert due([(2023, 12)], (2024, 11)) == []\n",
}


MORE = "SUMMARY: s\n<<<FILE reg/more.py\nX = 1\nFILE>>>\n"


async def alone(h: Harness, request: str, *replies: str) -> tuple[dict[str, Any], Any]:
    """Only the author of the change, after the tests ran once before the change."""
    m = h.model(*replies)
    run = await h.go(await h.settle(new(h, request, files=FAR, acceptance_tests="never")), run_baseline=True, command=COMMAND)
    assert run["state"] == S.AWAITING_PATCH_APPROVAL, run["reason"]
    return run, m


async def test_the_way_from_a_failing_test_to_the_cause_is_shown(h: Harness) -> None:
    run, m = await alone(h, "`test_december` fails: december trees that were inspected are listed too early. Find the cause and correct it.", MORE)
    coder = sent(m, 0)
    assert "THE_CAUSE" in coder and "def is_due" in coder and "def due" in coder and "def test_december" in coder
    assert "def filler_7" not in coder, "only the definitions that the test runs through"
    assert "ONLY_SIMILAR_WORDS" not in coder


async def test_a_question_that_was_answered_already_is_not_answered_again(h: Harness) -> None:
    ask = '<<<CALL search_text {"query": "def due"}>>>'
    run, m = await alone(h, "Add `reg/more.py` with X = 1.", ask, ask, MORE)
    first, second = (str(m.requests[n].messages[-1]["content"]) for n in (1, 2))
    assert "return [t for t in trees if is_due(t, today)]" in first, "a search for a definition shows the definition"
    assert "the answer is still above" in second and first in [m_["content"] for m_ in m.requests[2].messages]
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM agent_steps WHERE run_id=? AND kind='tool'", (run["id"],)) == 1


async def test_a_model_that_only_asks_hears_when_its_turns_end(h: Harness) -> None:
    asks = [f'<<<CALL search_text {{"query": "filler_{k}("}}>>>' for k in range(MAX_TURNS - 1)]
    run, m = await alone(h, "Add `reg/more.py` with X = 1.", *asks, MORE)
    last = [str(r.messages[-1]["content"]) for r in m.requests]
    assert "Only 1 more answer in this step" in last[-1] and "Only 2 more answers in" in last[-2] and "more answer" not in last[-3]


# ---- tests that call the program wrongly, also after a second look -----------------------------------------------------------------
KEEP = '<<<CALL report_done {"summary": "the test is right"}>>>'
KINDS = {"calc/prices.py": "class Price:\n    def __init__(self, cents):\n        self.cents = cents\n\n\ndef discounted(price, percent):\n    return price.cents - percent\n\n\ndef total(prices):\n    return sum(prices)\n"}
KIND_TASK = "Correct `discounted`.\n\n- `discounted(price, 10)` for a price of 200 cents returns 180.\n- A percentage above 100 raises `ValueError`.\n"
KIND_TESTS = TESTS.replace("import discounted\n", "import Price, discounted\n").replace("discounted(10, 101)", "discounted(Price(10), 101)")  # the first one passes 200 instead of Price(200)
KIND_CHANGE = change("    if percent > 100:\n        raise ValueError(percent)\n    return price.cents - price.cents * percent / 100\n", "    return price.cents - percent\n")


async def aside(h: Harness, *replies: str, request: str = KIND_TASK, tests: str = KIND_TESTS) -> tuple[dict[str, Any], Any]:
    m = h.model(tests, *replies)
    run = await h.go(await h.settle(new(h, request, files=KINDS)), command=COMMAND)
    return await h.go(run, **RUN), m


async def test_a_test_that_stays_wrong_is_left_out_if_a_person_agrees(h: Harness) -> None:
    run, m = await aside(h, KEEP, KIND_CHANGE)
    data = run["approval"]["data"]
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and data["aside"] and run["approval"]["needs_confirmation"] == ["changes_acceptance"], run["reason"]
    assert "'int' object has no attribute 'cents'" in data["warnings"][0]["text"] and "R2 will not count as verified" in data["summary"] and len(m.requests) == 2
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 3, run["reason"]
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"], run["reason"]
    assert states(run)["R3"] == "verified" and states(run)["R2"] != "verified" and run["completion"]["level"] != "verified", "what was left out is not hidden"


async def test_a_person_can_keep_such_a_test_and_is_not_asked_again(h: Harness) -> None:
    run, m = await aside(h, KEEP, KIND_CHANGE)
    run = await h.go(run, "reject")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and not run["approval"]["data"]["aside"] and len(m.requests) == 3, run["reason"]
    assert len(point(run, "R2")["tests"]) == 1
    run = await h.go(run, **RUN)
    assert states(run)["R2"] != "verified" and states(run)["R3"] == "verified"


async def test_a_corrected_version_with_the_same_fault_is_left_out_as_well(h: Harness) -> None:
    run, m = await aside(h, KIND_TESTS.replace("discounted(200, 10)", "discounted(200, 10.0)"), KIND_CHANGE)
    assert run["approval"]["data"]["recheck"] and not run["approval"]["data"]["aside"], run["reason"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["approval"]["data"]["aside"] and len(m.requests) == 2, run["reason"]


async def test_without_any_test_left_the_file_goes(h: Harness) -> None:
    one = KIND_TESTS.split("def test_r3")[0].rstrip() + "\nFILE>>>\n"
    run, m = await aside(h, KEEP, KIND_CHANGE, tests=one)
    assert run["approval"]["data"]["aside"], run["reason"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 3, run["reason"]
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == 3, "no test is no failure, so nothing is corrected"
    assert run["completion"]["level"] == "unverified" and "There is no test" in run["completion"]["text"] and not run["result"]["verified"]


async def test_a_test_that_does_what_the_task_wants_is_not_left_out(h: Harness) -> None:
    """The task wants a plain number to be possible: then the test is right, although the program does not support it yet."""
    run, m = await aside(h, KEEP, KIND_CHANGE, request=KIND_TASK + "- `discounted` also takes a plain integer.\n")
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and not run["approval"]["data"]["aside"] and len(m.requests) == 3, run["reason"]


# ---- one answer is about one assertion --------------------------------------------------------------------------------------------------
TWO_LINES = TESTS.replace("== 180\n", "== 180\n    assert discounted(100, 50) == 51\n")  # the second line is wrong
OFF = change("    if percent > 100:\n        raise ValueError(percent)\n    return price - percent / 100\n")
CORRECT = change("    return price - price * percent / 100\n", "    return price - percent / 100\n")
BARE = {"calc/prices.py": "def discounted(price, percent):\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n"}


async def judged(h: Harness, tests: str, *replies: str, request: str = WORDS, **kw: Any) -> tuple[dict[str, Any], Any]:
    """The run after the change was tested, with what it asks next."""
    m = h.model(tests, *replies)
    run = await h.go(await h.settle(new(h, request, **{"files": BARE, **kw})), command=COMMAND)
    return await h.go(await h.go(run, **RUN), **RUN), m


async def test_a_corrected_value_says_nothing_about_the_next_line(h: Harness) -> None:
    run, m = await judged(h, TWO_LINES.replace("== 180", "== 181"), RIGHT, "Q1 | 200 - 20 | 180", "Q1 | half of 100 | 50")
    run = await h.go(run, **RUN, acknowledge=True)
    assert "== WHAT" in m.prompt_text(3) and "51" not in m.prompt_text(3)
    data = run["approval"]["data"]
    assert data["corrected"] == ["test_r2_ten_percent"] and "expects 51; worked out from the task again it is 50" in data["warnings"][0]["text"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] == "verified" and len(m.requests) == 4


async def test_a_right_correction_is_not_taken_back_because_of_the_next_line(h: Harness) -> None:
    run, m = await judged(h, TWO_LINES, OFF, "Q1 | 200 - 20 | 180", CORRECT, "Q1 | half of 100 | 50")
    run = await h.go(run, **RUN)  # the correction: the first line passes, the second fails
    assert not [e for e in h.agent.events(h.user, run["id"]) if e["type"] == "taken_back"] and "== WHAT" in m.prompt_text(4)
    assert "expects 51" in run["approval"]["data"]["warnings"][0]["text"]
    run = await h.go(run, **RUN, acknowledge=True)
    text = h.agent.engine.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py")
    assert run["completion"]["level"] == "verified" and "price * percent / 100" in (text or "")


async def test_a_point_whose_test_was_left_out_is_not_verified_by_its_other_test(h: Harness) -> None:
    task = "Correct `discounted`.\n\n- The percentage is taken off the price.\n- A percentage above 100 or a negative one raises `ValueError`.\n"
    tests = TESTS.replace("FILE>>>", "\n\ndef test_r3_negative():\n    with pytest.raises(ValueError):\n        discounted(10, -1)\nFILE>>>")
    run, _ = await judged(h, tests, RIGHT, "Q1 | nothing says it | not stated", request=task)
    assert "Without them R3 will not count as verified" in run["approval"]["data"]["summary"]
    run = await h.go(run, **RUN, acknowledge=True)
    r3 = next(r for r in run["requirements"] if r["key"] == "R3")
    assert (r3["state"], states(run)["R2"], run["completion"]["level"]) == ("look", "verified", "look") and "test_r3_negative failed and was left out" in r3["why"]


async def test_every_failing_case_of_a_test_is_worked_out(h: Harness) -> None:
    tests = "SUMMARY: s\n<<<FILE tests/x.py\nimport pytest\n\nfrom calc.prices import discounted\n\n\n@pytest.mark.parametrize('price, percent, want', [(200, 10, 180), (100, 50, 51)])\ndef test_r2_percent(price, percent, want):\n    assert discounted(price, percent) == want\nFILE>>>\n"
    run, m = await judged(h, tests, OFF, "Q1 | 200 - 20 | 180\nQ2 | half of 100 | 50", CORRECT)
    asked, told = m.prompt_text(2), m.prompt_text(3)
    assert "(200, 10, WHAT)" in asked and "(100, 50, WHAT)" in asked and "51" not in asked
    assert "The task demands what these expect: test_r2_percent (200-10-180). Nobody has confirmed test_r2_percent as a whole" in told
    assert run["approval"]["patch"]["files"][0]["path"] == "calc/prices.py", "the program is corrected for the case that is confirmed"


@pytest.mark.parametrize("wrong", [False, True])
async def test_no_case_stands_for_the_others(h: Harness, wrong: bool) -> None:
    """The fifth of six cases is wrong: it was once counted as confirmed because four others were."""
    rows = ", ".join(f"({p}, {200 - 2 * p + (wrong and p == 50)})" for p in range(10, 70, 10))
    tests = f"SUMMARY: s\n<<<FILE tests/x.py\nimport pytest\n\nfrom calc.prices import discounted\n\n\n@pytest.mark.parametrize('percent, want', [{rows}])\ndef test_r2_percent(percent, want):\n    assert discounted(200, percent) == want\nFILE>>>\n"
    run, m = await judged(h, tests, OFF, "\n".join(f"Q{n} | s | {200 - 20 * n}" for n in range(1, 7)), CORRECT, "Q1 | s | 100")
    assert m.prompt_text(2).count("### Q") == 6
    if wrong:
        assert "Nobody has confirmed test_r2_percent as a whole" in m.prompt_text(3)
        run = await h.go(run, **RUN)
        assert run["approval"]["data"]["corrected"] == ["test_r2_percent"] and "again it is 100, and that is what the program does" in run["approval"]["data"]["warnings"][0]["text"]
        run = await h.go(run, **RUN, acknowledge=True)
        assert (states(run)["R2"], len(m.requests)) == ("verified", 5)
        return
    assert "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert states(run)["R2"] == "verified" and len(m.requests) == 4


CASE_PASSED = "SUMMARY: s\n<<<FILE tests/x.py\nimport pytest\n\nfrom calc.prices import discounted\n\n\n@pytest.mark.parametrize('percent', [10, 20])\ndef test_r2_percent(percent):\n    assert discounted(200, percent) == 180\nFILE>>>\n"  # 20 fits the wrong program


async def test_a_left_out_test_is_not_missed_because_one_of_its_cases_passed_before(h: Harness) -> None:
    more = CASE_PASSED.replace("FILE>>>", "\n\ndef test_r3_too_much():\n    with pytest.raises(ValueError):\n        discounted(10, 101)\nFILE>>>")
    run, m = await judged(h, more, RIGHT, "Q1 | 200 - 40 | 160")
    assert "test_r2_percent" in run["approval"]["data"]["warnings"][0]["text"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert (run["state"], states(run)["R3"], len(m.requests)) == ("AWAITING_FINAL_APPROVAL", "verified", 3), run["reason"]
    assert run["completion"]["level"] == "partial" and "did not run" not in run["completion"]["text"]


async def test_a_project_without_any_test_left_is_not_corrected(h: Harness) -> None:
    run, m = await judged(h, CASE_PASSED, RIGHT, "Q1 | 200 - 40 | 160")
    run = await h.go(run, **RUN, acknowledge=True)
    assert (run["state"], len(m.requests)) == ("AWAITING_FINAL_APPROVAL", 3), run["reason"]
    assert (run["completion"]["level"], states(run)["R2"], run["result"]["last_verdict"]["nothing"]) == ("partial", "implemented", True), run["completion"]["text"]


async def test_a_corrected_value_in_the_name_of_a_case_is_not_missed(h: Harness) -> None:
    tests = "SUMMARY: s\n<<<FILE tests/x.py\nimport pytest\n\nfrom calc.prices import discounted\n\n\n@pytest.mark.parametrize('percent, want', [(10, 180), (20, 180)])\ndef test_r2_percent(percent, want):\n    assert discounted(200, percent) == want\n\n\ndef test_r3_too_much():\n    with pytest.raises(ValueError):\n        discounted(10, 101)\nFILE>>>\n"
    run, m = await judged(h, tests, RIGHT, "Q1 | 200 - 40 | 160.0")
    assert run["approval"]["data"]["corrected"] == ["test_r2_percent"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert (run["state"], run["completion"]["level"], len(m.requests)) == ("AWAITING_FINAL_APPROVAL", "verified", 3), run["reason"]


async def test_a_test_that_a_person_edited_is_not_doubted_before_the_change(h: Harness) -> None:
    files = {"calc/prices.py": "class Price:\n    def __init__(self, amount, currency):\n        self.amount = amount\n        self.currency = currency\n\n\ndef total(prices):\n    return sum(p.amount for p in prices)\n"}
    tests = "SUMMARY: s\n<<<FILE tests/x.py\nfrom calc.prices import Price, total\n\n\ndef test_r2_total():\n    assert total([Price(1, 'EUR')]) == 2\nFILE>>>\n"
    m = h.model(tests, "x")
    run = await h.go(await h.settle(new(h, "Change `total`.\n\n- A price is made from its amount alone.\n- `total` counts every price twice.\n", files=files)), command=COMMAND)
    path = run["approval"]["patch"]["files"][0]["path"]
    run = await h.go(run, **RUN, edits={path: h.agent.proposed_text(h.user, run["id"], path)["content"].replace("Price(1, 'EUR')", "Price(1)")})
    assert "You check acceptance tests" not in m.prompt_text(1) and "smallest change" in m.prompt_text(1), "the change comes next, not another look at the test"


async def test_a_test_that_a_person_keeps_before_the_change_comes_with_their_reason(h: Harness) -> None:
    run, m = await aside(h, KEEP, KIND_CHANGE)
    assert run["approval"]["data"]["aside"]
    await h.go(run, "reject", note="The amount alone must be enough.")
    last = m.prompt_text(len(m.requests) - 1)
    assert "smallest change" in last and "The amount alone must be enough." in last


async def test_what_nobody_could_confirm_is_named_in_the_correction(h: Harness) -> None:
    table = "import calc.prices\n\nROWS = [(200, 10, getattr(calc.prices, 'x', 181))]\n\n\n@pytest.mark.parametrize('p, q, want', ROWS)\ndef test_r2_ten_percent(p, q, want):\n    assert discounted(p, q) == want\n"
    tests = TESTS.replace("def test_r2_ten_percent():\n    assert discounted(200, 10) == 180\n", table)
    run, m = await judged(h, tests, HALF, MUST_FAIL, REST)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and m.prompt_text(2).count("### Q") == 1
    assert "These demand what the task says: test_r3_too_much. Nobody has confirmed test_r2_ten_percent: a model wrote it from the task" in m.prompt_text(3)


async def test_another_error_than_the_expected_one_is_asked_about_like_none(h: Harness) -> None:
    other = change("    if percent > 100:\n        raise TypeError(percent)\n    return price - price * percent / 100\n")
    run, m = await judged(h, TESTS, other, MUST_FAIL, change("        raise ValueError(percent)\n", "        raise TypeError(percent)\n"))
    assert "with WHAT" in m.prompt_text(2) and "TypeError" not in m.prompt_text(2) and "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert run["completion"]["level"] == "verified"


async def test_an_answer_in_a_table_confirms_a_test(h: Harness) -> None:
    run, m = await judged(h, TESTS, HALF, "| Q1 | 101 is above 100 | ValueError |", REST)
    assert "it demands what the task says" in m.prompt_text(3) and not run["approval"]["data"]["aside"]


# ---- tests that no model may doubt -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("claim", ['report_wrong_test {"test": "test_r2_ten_percent", "reason": "the task says 180"}', 'report_blocker {"problem": "The tests contradict the task."}'])
@pytest.mark.parametrize("agree", [True, False])
async def test_a_claim_against_the_test_of_a_person_is_a_decision_for_them(h: Harness, claim: str, agree: bool) -> None:
    ask, call = '<<<CALL report_blocker {"problem": "currency unknown", "question": "Which currency?"}>>>', f"<<<CALL {claim}>>>"
    m = h.model(TESTS, ask, RIGHT, call, call, "x")
    run = await h.go(await h.settle(new(h, WORDS, files=BARE)), command=COMMAND)
    mine = h.agent.proposed_text(h.user, run["id"], ACC)["content"].replace("== 180", "== 181")
    run = await h.go(run, **RUN, edits={ACC: mine})
    run = await h.go(await h.settle(h.agent.resume(h.user, run["id"], note="Euro.")), **RUN)
    assert "WHAT" not in m.prompt_text(3), "nobody compares the test of a person"
    data = run["approval"]["data"]
    assert data["aside"] and "The author of the change says that 1 failing test(s) contradict the task (not checked)" in data["summary"] and "you wrote, edited or kept this test" in data["warnings"][0]["text"]
    if agree:
        run = await h.go(run, **RUN, acknowledge=True)
        assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] != "verified" and len(m.requests) == 4
    else:
        run = await h.settle(h.decide(run, "reject", note="In our shop it is 181."))
        assert "In our shop it is 181." in m.prompt_text(4) and not (run["approval"] or {"data": {}})["data"].get("aside"), "asked once"


async def test_a_literal_example_of_the_task_is_only_doubted_by_a_person(h: Harness) -> None:
    run, m = await judged(h, change("    return price - percent / 100\n"), '<<<CALL report_wrong_test {"test": "test_r1_example_1", "reason": "it is 199.9"}>>>', request="`discounted(200, 10)` must return `180`.", strategy="auto")
    assert run["approval"]["data"]["aside"] and "your task gives it word for word" in run["approval"]["data"]["warnings"][0]["text"] and len(m.requests) == 2


async def test_the_name_of_a_test_does_not_make_it_an_example(h: Harness) -> None:
    run, m = await judged(h, TESTS.replace("test_r2_ten_percent", "test_r2_example_1").replace("== 180", "== 181"), RIGHT, "Q1 | 200 - 20 | 180")
    assert "== WHAT" in m.prompt_text(2) and run["approval"]["data"]["corrected"] == ["test_r2_example_1"]


async def test_an_example_of_the_task_is_not_hidden_by_a_test_with_its_name(h: Harness) -> None:
    h.model(TESTS.replace("test_r2_ten_percent", "test_r2_example_1").replace("discounted(200, 10) == 180", "discounted(100, 10) == 90"))
    run = await h.go(await h.settle(new(h, files=BARE)), command=COMMAND)
    text = h.agent.proposed_text(h.user, run["id"], ACC)["content"]
    assert "def test_r2_example_1():" in text and "def test_r2_example_1_of_the_task():" in text and "discounted(200, 10) == 180" in text


async def test_a_kept_test_is_not_asked_about_again(h: Harness) -> None:
    same = change("    return price - price * percent / 100 + 0\n", "    return price - price * percent / 100\n")
    run, m = await judged(h, WRONG, RIGHT, "Q1 | 200 - 20 | 180", same, "no idea", "no idea", "no idea")
    run = await h.go(run, "reject", note="In our shop it is 181.")
    assert "In our shop it is 181." in m.prompt_text(3) and "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert not any("WHAT" in m.prompt_text(i) for i in range(3, len(m.requests))) and not (run["approval"] or {"data": {}})["data"].get("aside")


async def test_no_test_is_left_out_while_an_example_of_the_task_fails(h: Harness) -> None:
    task = "Correct `discounted`.\n\n- `discounted(200, 10)` returns `180`.\n- The price is never above what it was.\n"
    tests = "SUMMARY: s\n<<<FILE tests/x.py\nfrom calc.prices import discounted\n\n\ndef test_r3_below():\n    assert discounted(100, 50) == 51\nFILE>>>\n"
    run, _ = await judged(h, tests, OFF, "Q1 | half | 51", change("    return price - percent / 101\n", "    return price - percent / 100\n"), request=task, budget={"max_repairs": 1})
    run = await h.go(run, **RUN)
    assert (run["state"], run["reason_code"]) == ("BLOCKED", "repair_limit"), run["reason"]


async def test_the_question_says_what_keeping_a_test_means_at_the_limit(h: Harness) -> None:
    run, _ = await judged(h, WRONG, RIGHT, "Q1 | x | not stated", budget={"max_repairs": 0})
    assert "If you keep them, the run stops here: no further correction is allowed." in run["approval"]["data"]["summary"]
    run = await h.go(run, "reject", note="keep")
    assert (run["state"], run["reason_code"]) == ("BLOCKED", "repair_limit")


@pytest.mark.parametrize("answer", ["Q1 | ten percent of 200 is 20 | 180", "Q1 | nothing says it | not stated"])
async def test_an_interruption_before_the_question_is_stored_does_not_confirm_a_test(h: Harness, answer: str) -> None:
    h.model(WRONG, RIGHT, answer)
    run = await h.go(await h.go(await h.settle(new(h, WORDS, files=BARE)), command=COMMAND), **RUN)
    real = h.agent.engine.patches.propose

    def dies(*a: Any, **kw: Any) -> Any:
        if "do not agree with the task" in kw.get("description", ""):
            raise asyncio.CancelledError("the process ends here")
        return real(*a, **kw)

    h.agent.engine.patches.propose = dies  # type: ignore[method-assign]
    run = h.decide(run, **RUN)
    with contextlib.suppress(asyncio.CancelledError):
        await h.agent.engine.drive(run["id"])
    again = Harness(build_context(h.ctx.settings))
    m = again.model(answer)
    again.agent.recover_on_startup()
    run = await again.settle(run["id"])
    assert "WHAT" in m.prompt_text(0) and run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["data"]["aside"] and len(m.requests) == 1


# ---- when nothing can be hidden, the author of the tests compares them ----------------------------------------------------------------------
HELPER = TESTS.replace("def test_r2_ten_percent():\n    assert discounted(200, 10) == 180\n", "def check(price, percent, want):\n    assert discounted(price, percent) == want\n\n\ndef test_r2_ten_percent():\n    check(200, 10, 180)\n")
BADHELP = HELPER.replace("10, 180)", "10, 181)")
KEPT = '<<<CALL report_done {"summary": "the tests demand what the task says"}>>>'


async def test_a_test_that_hides_its_value_is_compared_without_showing_the_change(h: Harness) -> None:
    run, m = await judged(h, HELPER, OFF, KEPT, CORRECT)
    asked = m.prompt_text(2)
    assert "WHAT" not in asked and "The value that the program returned proves nothing" in " ".join(asked.split()) and "percent / 100" not in asked
    assert "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert (run["state"], run["completion"]["level"]) == ("AWAITING_FINAL_APPROVAL", "verified")


async def test_a_claim_against_a_right_test_is_checked_and_the_program_is_corrected(h: Harness) -> None:
    claim = '<<<CALL report_wrong_test {"test": "test_r2_ten_percent", "reason": "199.9 is right UNIQUECLAIM"}>>>'
    run, m = await judged(h, HELPER, OFF, "no answer that can be read", claim, KEPT, CORRECT)
    asked = m.prompt_text(4)
    assert "UNIQUECLAIM" in asked and "a claim; check it against the task" in asked and "percent / 100" not in asked, "the author of the tests does not see the change"
    run = await h.go(run, **RUN)
    assert (run["state"], run["completion"]["level"]) == ("AWAITING_FINAL_APPROVAL", "verified") and len(m.requests) == 6


# ---- what one answer covers, second round -----------------------------------------------------------------------------------------------------
LOOP = TESTS.replace("    with pytest.raises(ValueError):\n        discounted(10, 101)\n", "    for percent in (101, 100):\n        with pytest.raises(ValueError):\n            discounted(10, percent)\n")  # 100 is allowed
UNSURE = "Q1 | half of it, I think"


async def test_each_pass_of_a_loop_has_to_be_confirmed(h: Harness) -> None:
    """One pass is right, one is wrong. The program is corrected for the right one, that stays, and only then a person is asked."""
    run, m = await judged(h, LOOP, HALF, "Q1 | above 100 | ValueError\nQ2 | 100 is not above 100 | no error", REST, "Q1 | 100 is not above 100 | no error")
    assert m.prompt_text(2).count("### Q") == 2 and "(101" not in m.prompt_text(2)
    asked = m.prompt_text(3)
    assert "The task demands what these expect: test_r3_too_much (percent = 101). Nobody has confirmed test_r3_too_much as a whole" in asked
    run = await h.go(run, **RUN)
    text = run["approval"]["data"]["warnings"][0]["text"]
    assert m.prompt_text(4).count("### Q") == 1 and "case percent = 100: expects ValueError; worked out from the task again: no error" in text and "for percent = 101, which would no longer be checked" in text
    assert "raise ValueError" in (h.agent.engine.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py") or ""), "the right correction is not taken back"
    run = await h.go(run, **RUN, acknowledge=True)
    assert (run["completion"]["level"], states(run)["R3"], len(m.requests)) == ("partial", "implemented", 5)
    assert "test_r3_too_much failed and was left out, and nothing else shows it" in next(r["why"] for r in run["requirements"] if r["key"] == "R3")


async def test_a_confirmed_case_is_corrected_before_a_person_is_asked_about_the_other(h: Harness) -> None:
    rows = TESTS.replace("def test_r2_ten_percent():\n    assert discounted(200, 10) == 180\n", "@pytest.mark.parametrize('price, percent, want', [(200, 10, 180), (9.99, 50, 5.0)])\ndef test_r2_ten_percent(price, percent, want):\n    assert discounted(price, percent) == want\n")
    run, m = await judged(h, rows, OFF, "Q1 | 200 - 20 | 180\nQ2 | nothing says how it is rounded | not stated", CORRECT, "Q1 | nothing says how it is rounded | not stated")
    assert "The task demands what these expect: test_r2_ten_percent (200-10-180)" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert "the task does not say what it expects: 5.0" in run["approval"]["data"]["warnings"][0]["text"]
    run = await h.go(run, **RUN, acknowledge=True)
    assert (run["completion"]["level"], states(run)["R2"], len(m.requests)) == ("partial", "implemented", 5)


async def test_a_program_that_is_bent_to_a_doubtful_case_is_not_verified(h: Harness) -> None:
    bend = change("    if percent >= 100:\n        raise ValueError(percent)\n", "    if percent > 1000:\n        raise ValueError(percent)\n")
    run, _ = await judged(h, LOOP, change("    if percent > 1000:\n        raise ValueError(percent)\n    return price - price * percent / 100\n"), "Q1 | above 100 | ValueError\nQ2 | 100 is allowed | no error", bend)
    run = await h.go(run, **RUN)
    assert (run["completion"]["level"], states(run)["R3"]) == ("look", "look")


async def test_a_right_loop_is_confirmed_and_the_correction_stays(h: Harness) -> None:
    run, m = await judged(h, LOOP.replace("(101, 100)", "(101, 150)"), HALF, "Q1 | above 100 | ValueError\nQ2 | above 100 | ValueError", REST)
    assert "it demands what the task says" in m.prompt_text(3)
    run = await h.go(run, **RUN)
    assert run["completion"]["level"] == "verified" and len(m.requests) == 4


async def test_an_answer_that_cannot_be_read_is_asked_for_once_more_and_never_replaced_by_a_guess(h: Harness) -> None:
    bend = change("    return price - price * percent / 100 + 1\n", "    return price - price * percent / 100\n")
    run, m = await judged(h, WRONG, RIGHT, UNSURE, UNSURE, bend)
    assert "Earlier answers could not be read" in m.prompt_text(3) and "== WHAT" in m.prompt_text(3) and "181" not in m.prompt_text(3)
    asked = m.prompt_text(4)
    assert "Nobody has confirmed test_r2_ten_percent" in asked and "do not bend the program for it" in asked and "it demands what the task says" not in asked and "<<<CALL report_wrong_test" in asked
    run = await h.go(run, **RUN)
    r2 = next(r for r in run["requirements"] if r["key"] == "R2")
    assert (run["completion"]["level"], r2["state"]) == ("look", "look") and "nobody could confirm what it expects" in r2["why"], "the program was bent, and the result says that nobody knows"


async def test_a_second_answer_that_can_be_read_counts(h: Harness) -> None:
    run, m = await judged(h, TESTS, HALF, "I am not sure.", MUST_FAIL, REST)
    assert "it demands what the task says" in m.prompt_text(4)
    run = await h.go(run, **RUN)
    assert run["completion"]["level"] == "verified"


async def test_a_calculation_as_an_answer_is_read(h: Harness) -> None:
    run, _ = await judged(h, WRONG, RIGHT, "Q1 | 200 - 10 % of 200 = 180")
    assert run["approval"]["data"]["corrected"] == ["test_r2_ten_percent"]


async def test_a_comparison_of_the_whole_test_holds_for_the_line_at_which_it_failed(h: Harness) -> None:
    lines = HELPER.replace("    check(200, 10, 180)\n", "    check(200, 10, 180)\n    check(100, 50, 51)\n")
    fixed = lines.replace("50, 51", "50, 50")
    run, m = await judged(h, lines, OFF, KEPT, CORRECT, fixed)
    run = await h.go(run, **RUN)  # the first line passes, the second one fails: that is a new question
    assert "You check acceptance tests" in m.prompt_text(4) and "price * percent / 100" in (h.agent.engine.briefing.text_of(h.agent.row(h.user, run["id"])["copy_id"], "calc/prices.py") or "")
    run = await h.go(run, **RUN, acknowledge=True)
    assert run["completion"]["level"] == "verified"


async def test_a_test_that_its_author_takes_out_is_named_in_the_result(h: Harness) -> None:
    task = "Correct `discounted`.\n\n- The percentage is taken off the price.\n- A percentage above 100 or a negative one raises `ValueError`.\n"
    helper = "def refused(price, percent):\n    with pytest.raises(ValueError):\n        discounted(price, percent)\n\n\ndef test_r2_ten_percent"
    negative = "\n\ndef test_r3_negative():\n    refused(10, -1)\n"
    tests = TESTS.replace("def test_r2_ten_percent", helper)
    run, _ = await judged(h, tests.replace("FILE>>>", f"{negative}FILE>>>"), RIGHT, tests, request=task)
    assert "Taken out: test_r3_negative. Without them R3 will not count as verified" in run["approval"]["data"]["summary"]
    run = await h.go(run, **RUN, acknowledge=True)
    r3 = next(r for r in run["requirements"] if r["key"] == "R3")
    assert (r3["state"], run["completion"]["level"]) == ("look", "look") and "test_r3_negative failed and was left out" in r3["why"]


async def test_a_claim_against_a_confirmed_test_goes_to_a_person(h: Harness) -> None:
    """The comparison can be wrong as well: two say different things, so a person decides."""
    run, _ = await judged(h, WRONG, RIGHT, "Q1 | 200 - 19 | 181", '<<<CALL report_wrong_test {"test": "test_r2_ten_percent", "reason": "10 % of 200 is 20"}>>>')
    assert run["approval"]["data"]["aside"] and "10 % of 200 is 20" in run["approval"]["data"]["summary"]


async def test_a_test_whose_correction_was_refused_is_still_missed_if_it_breaks(h: Harness) -> None:
    """It passed before the change, and the person kept it: it stays a part of what has to go on working."""
    tests = TESTS.replace("FILE>>>", "\n\ndef test_r4_total():\n    from calc.prices import total\n    assert total([1, 2]) == 3\nFILE>>>")
    breaks = change(f"{BODY}\n\ndef total(prices):\n    return sum(prices) + 1\n", "    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n")
    run, _ = await judged(h, tests, breaks, "Q1 | 1 + 2 + 1 | 4")
    assert run["approval"]["data"]["corrected"] == ["test_r4_total"]
    run = await h.settle(h.decide(run, "reject", note=""))
    base = Result.from_dict(json.loads(h.agent.row(h.user, run["id"])["baseline_json"]))
    assert base is not None and not h.agent.engine.evidence.outdated(run["id"], base)
