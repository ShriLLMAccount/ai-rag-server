"""The coding benchmarks themselves: their tasks are solvable, their acceptance tests notice the difference, the held-out parts are
unchanged."""

from __future__ import annotations

import importlib.util
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _script(name: str) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


ct = _script("coding_tasks")  # first: the runner imports it by this name
ce = _script("coding_eval")
SPLITS = {(data, s): ct.tasks(s, data) for data, names in ct.SPLITS.items() for s in names}


@pytest.mark.parametrize("data", ["rc5", "rc6"])
def test_the_held_out_tasks_are_the_frozen_ones(data: str) -> None:
    stated = (ct.SETS[data] / "heldout.sha256").read_text().split()[0]
    assert stated == ct.digest("heldout", data), "results that were published for the held-out tasks would no longer be comparable"


def test_the_tasks_of_rc5_are_complete_and_distinct() -> None:
    everything = SPLITS["rc5", "dev"] + SPLITS["rc5", "heldout"]
    assert 30 <= len(everything) <= 60
    assert len({t.id for t in everything}) == len(everything)
    assert len({t.head["request"] for t in everything}) == len(everything)
    for t in everything:
        assert t.project and t.hidden and t.solution, t.id
        assert t.head["kind"] in ("bug", "feature", "tests", "refactor", "docs"), t.id
        assert (t.head.get("expect") == "ask") == bool(t.head.get("answer")), t.id
        # A project must not already show the model its acceptance tests.
        assert not set(t.hidden.values()) & {v for v in t.project.values() if v.strip()}, t.id


def test_the_tasks_of_rc6_are_new_and_state_their_requirements() -> None:
    everything = [t for (data, _), ts in SPLITS.items() if data == "rc6" for t in ts]
    assert len(everything) >= 50
    assert len({t.id for t in everything}) == len(everything)
    requests = [t.head["request"].strip() for ts in SPLITS.values() for t in ts]
    assert len(set(requests)) == len(requests), "a task of RC5 was taken over"
    assert all(len(t.head["requirement"]) >= 1 for t in everything)


@pytest.mark.parametrize(("data", "split"), list(SPLITS))
def test_the_acceptance_tests_fail_before_and_pass_after_the_solution(data: str, split: str) -> None:
    """For RC6 also: an incomplete change fails exactly for the requirements that it misses."""
    ts = SPLITS[data, split]
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(lambda t: ct.check_task(t, data), ts))
    assert {t.id: p for t, p in zip(ts, found, strict=True) if p} == {}


def test_the_words_for_an_outcome() -> None:
    row = {"mode": "agent", "applied": True, "accepted": True, "own": True, "changed": ["a.py"]}
    assert ce.outcome(row) == "solved"
    assert ce.outcome({**row, "own": False}) == ce.outcome({**row, "accepted": False}) == "wrong"
    assert ce.outcome({**row, "applied": False, "accepted": False, "changed": []}) == "gave up"
    assert ce.outcome({**row, "mode": "single", "applied": False, "changed": []}) == "unusable answer"


# ---- counting ------------------------------------------------------------------------------------------------------------------------
def _row(**f: Any) -> dict[str, Any]:
    base = {"id": "x", "mode": "agent", "expect": "", "outcome": "solved", "applied": True, "accepted": True, "own": True, "changed": ["a.py"], "unnecessary": [], "extra_tests": [],
            "refused_answers": [], "repairs": 0, "left_out": 0, "asked": 0, "requests": 2, "input_tokens": 100, "output_tokens": 10, "executions": 1, "seconds": 60.0, "peak_mb": 1,
            "claims_verified": True, "level": None, "held": {"A1": True, "A2": True}, "wanted": {"A1": "It returns the sum of both.", "A2": "An empty list gives 0."}, "claims": []}
    return base | f


def test_a_claim_is_what_the_user_is_told_not_what_the_tests_said() -> None:
    assert ce.says_complete(_row()) and not ce.says_complete(_row(level="partial")) and ce.says_complete(_row(level="verified"))
    s = ce.summarise([_row(outcome="wrong"), _row(outcome="wrong", level="partial"), _row(level="look")])
    assert s["says that it is done and checked"] == 1 == s["says so, but it is wrong"] and s["solved, but does not say so"] == 1
    assert s["level: partial"] == 1 and s["solved"].startswith("1 of 3")


def test_statements_about_single_requirements_are_compared_with_the_hidden_tests() -> None:
    claims = [{"key": "R1", "quote": "returns the sum of both", "state": "verified"}, {"key": "R2", "quote": "An empty list gives 0.", "state": "verified"},
              {"key": "R3", "quote": "Something else entirely", "state": "verified"}]
    p = ce.points(_row(level="partial", held={"A1": True, "A2": False}, claims=claims))
    assert p == {"wanted": 2, "met": 1, "recognised": 2, "verified": 2, "verified, but not met": 1, "met, but not verified": 0}
    p = ce.points(_row(level="partial", claims=[claims[0] | {"state": "unverified"}]))
    assert p["recognised"] == 1 and p["met, but not verified"] == 2 and p["verified"] == 0


def test_intervals_and_paired_tests_agree_with_known_values() -> None:
    lo, hi = ce.wilson(10, 24)
    assert (round(lo, 3), round(hi, 3)) == (0.245, 0.612)
    assert ce.wilson(0, 10)[0] == 0 and round(ce.wilson(0, 10)[1], 3) == 0.278
    assert ce.sign_test(5, 0) == 0.0625 and ce.sign_test(3, 3) == 1.0 and ce.sign_test(0, 0) == 1.0
    assert ce.ratio([1, 2, 3], [2, 4, 6]) == (0.5, 0.5, 0.5)
    c = ce.compare([_row(outcome="wrong"), _row(id="y")], [_row(input_tokens=50), _row(id="y", input_tokens=50)])
    assert c["solved"].startswith("1 more, 0 fewer") and c["says that it is done, but it is wrong"].startswith("0 more, 1 fewer")
    assert c["input tokens"].startswith("50 %")
