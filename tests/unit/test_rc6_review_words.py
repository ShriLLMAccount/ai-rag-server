"""RC6, corrections after the engineering review of the page (E-6, E-9, E-10, E-13): what a result and a strategy are called."""

from __future__ import annotations

from typing import Any

import pytest

from airag.agent import strategy
from airag.agent.evidence import completion, short


def row(key: str, state: str, priority: str = "must", **kw: Any) -> dict[str, Any]:
    return {"key": key, "state": state, "priority": priority, "question": "", "answer": "", **kw}


def of(*rows: dict[str, Any]) -> dict[str, Any]:
    ran = {"last_result": {"passed": 1}, "last_verdict": {"passed": True}}
    return completion(list(rows), changed=["a.py"], planned=["a.py"], tests={"verified": True}, result=ran, applied=False, approved=False)


def test_an_optional_point_that_does_not_work_is_not_hidden_behind_a_good_result() -> None:  # E-6
    c = of(row("R1", "verified"), row("R2", "failed", "optional"))
    assert c["level"] == "look" and "optional" in c["level_name"] and "R2" in c["text"]


@pytest.mark.parametrize(
    ("rows", "name", "words"),
    [
        ([row("R1", "verified")], "Every requirement is verified.", ""),
        ([row("R1", "verified"), row("R2", "implemented", "optional")], "Every required point is verified.", "Optional and not verified: R2."),
        ([row("R1", "verified"), row("R2", "waived")], "Every required point is verified.", "Not needed, as you decided: R2."),
        ([row("R1", "verified"), row("R2", "confirmed")], "Every requirement is verified or confirmed by you.", "1 of 2 requirements are verified, 1 confirmed by you."),
        ([row("R1", "confirmed")], "Every requirement is verified or confirmed by you.", "0 of 1 requirements are verified, 1 confirmed by you."),
    ],
)
def test_the_name_of_a_result_says_no_more_than_the_list(rows: list[dict[str, Any]], name: str, words: str) -> None:  # E-6, E-13
    c = of(*rows)
    assert (c["level"], c["level_name"]) == ("verified", name) and words in c["text"]
    s = short(c)
    assert s["confirmed"] == len(c["groups"]["confirmed"]) and s["narrowed"] == ("required point" in name) and short(s) == s


def test_a_strategy_is_described_by_what_happens_in_this_run() -> None:  # E-9
    f = strategy.Facts(kind="feature", behaviour=3, others=0, chars=300, files_named=1, examples=0, python=True)
    std = strategy.decide("auto", "auto", "auto", f)
    assert strategy.describe(std) == "standard: tests are written from the task before the change"
    assert "no tests are written" in strategy.describe(std, author=False), "the person took the step out of the plan"
    assert "no tests are written" in strategy.describe(strategy.decide("standard", "auto", "never", f))
    javascript = strategy.Facts(**{**f.__dict__, "python": False})
    assert "no tests are written" in strategy.describe(strategy.decide("standard", "auto", "auto", javascript))
    quick = strategy.decide("quick", "auto", "auto", f)
    assert "no model is asked" in strategy.describe(quick) and "at most 1 correction" in strategy.describe(quick)
    raised = strategy.raise_to({**quick, "asked": "auto"}, "the tests failed", 1.0)
    assert raised and raised["name"] == "quick" and "correction(s)" not in strategy.describe(raised) and raised["changes"][0]["to"] == "more corrections are allowed"
    thorough = strategy.describe(strategy.decide("thorough", "auto", "auto", f))
    assert "a model plans" in thorough and "last look" in thorough
