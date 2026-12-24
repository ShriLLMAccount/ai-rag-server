"""The coding benchmarks themselves: their tasks are solvable, their acceptance tests notice the difference, the held-out parts are
unchanged."""

from __future__ import annotations

import importlib.util
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType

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
