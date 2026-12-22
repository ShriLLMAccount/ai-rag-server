"""The coding benchmark itself: its tasks are solvable, its acceptance tests notice the difference, the held-out part is unchanged."""

from __future__ import annotations

import importlib.util
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("coding_eval", ROOT / "scripts" / "coding_eval.py")
ce = importlib.util.module_from_spec(_spec)
sys.modules["coding_eval"] = ce
_spec.loader.exec_module(ce)

SPLITS = {s: ce.tasks(s) for s in ("dev", "heldout")}


def test_the_held_out_tasks_are_the_frozen_ones() -> None:
    stated = (ce.DATA / "heldout.sha256").read_text().split()[0]
    assert stated == ce.digest("heldout"), "results that were published for the held-out tasks would no longer be comparable"


def test_the_tasks_are_complete_and_distinct() -> None:
    everything = [t for ts in SPLITS.values() for t in ts]
    assert 30 <= len(everything) <= 60
    assert len({t.id for t in everything}) == len(everything)
    assert len({t.head["request"] for t in everything}) == len(everything)
    for t in everything:
        assert t.project and t.hidden and t.solution, t.id
        assert t.head["kind"] in ("bug", "feature", "tests", "refactor", "docs"), t.id
        assert (t.head.get("expect") == "ask") == bool(t.head.get("answer")), t.id
        # A project must not already show the model its acceptance tests.
        assert not set(t.hidden.values()) & {v for v in t.project.values() if v.strip()}, t.id


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_the_acceptance_tests_fail_before_and_pass_after_the_solution(split: str) -> None:
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(ce.check_task, SPLITS[split]))
    assert {t.id: p for t, p in zip(SPLITS[split], found, strict=True) if p} == {}


def test_the_words_for_an_outcome() -> None:
    row = {"mode": "agent", "applied": True, "accepted": True, "own": True, "changed": ["a.py"]}
    assert ce.outcome(row) == "solved"
    assert ce.outcome({**row, "own": False}) == ce.outcome({**row, "accepted": False}) == "wrong"
    assert ce.outcome({**row, "applied": False, "accepted": False, "changed": []}) == "gave up"
    assert ce.outcome({**row, "mode": "single", "applied": False, "changed": []}) == "unusable answer"
