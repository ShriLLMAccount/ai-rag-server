"""The readers that RC6 added get the same degenerate texts as those of RC5 (tests/unit/test_rc5_hostile_text.py): none may need more than linear time."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest

from airag.agent import acceptance, diagnosis, evidence, examples, testing
from airag.agent.author import AcceptanceAuthor
from airag.agent.protocol import parse_answer
from airag.agent.repomap import folders
from airag.agent.requirements import annotate, extract
from unit.test_rc5_hostile_text import LIMIT, UNITS, N

MORE = ["A. ", "e.g. ", "a. A", "`f(1)` ", "`f(1)` is ", "f(1) is ", ">>> ", ">>> f(1)\n", "\n\n", "accepts ", "refuses ", "do not ", "without ", "add ", "O(", "must not ", "`a", "“", "* ", "1. ", "| a ",
        "> ", "```python\n", "def test_r1_a():\n    assert a\n", "test_r1_", "test_r1", "R1 ", "[R1] ", "1.", "1,", "-1", "aError", "f(", "a.py ", "a/", "a::", "TypeError: ", "No module named ", "a_", "~~~\n", "    ", "? A"]


def _points(t: str) -> None:
    for spec in ("", t):
        rows = extract(t if not spec else "Carry out the specification.", spec, [], [], "bugfix")
        dicts = [{"key": f"R{i + 1}", "text": f.text, "quote": f.quote, "source": f.source, "pos": f.pos, "type": f.type, "status": "open", "decision": ""} for i, f in enumerate(rows)]
        annotate(t, dicts, "spec" if spec else "request")


def _examples(t: str) -> None:
    examples.tests([("R1", t[:4000]), ("R2", t[4000:8000])], lambda name: "m")
    examples.find(t)


def _written(t: str) -> None:
    text = f"def test_r1_a():\n    assert f({t[:200]!r}) == {t!r}\n"
    for x in (t, text, text + t):
        acceptance.prune(x, {"R1"})
        acceptance.problems("tests/test_acceptance_x.py", x, [], task=t, defined=lambda m: None, imported=set())
        acceptance.take_over(text, x, {"test_r1_a"})
    acceptance.gaps(t, [t])
    acceptance.keys_of(t)
    acceptance.names_in(t)
    acceptance.file_name(t, [], {})


def _failure(t: str) -> None:
    r = testing.read(f"{t}\nFAILED tests/test_a.py::test_r1_x - {t[:4000]}\n1 failed in 0.1s\n", command="pytest", status="completed", exit_code=1)
    v = testing.judge(r, None)
    diagnosis.diagnose(r, v, project_modules={"a"}, ours={"tests/test_a.py::test_r1_x": "R1"})
    diagnosis.progress(r, r)


def _by_reading(t: str) -> None:
    row: dict[str, Any] = {"key": "R1", "text": t[:4000], "type": "restriction", "quote": t[:4000]}
    changes = [{"path": "a.py", "old": t, "new": t + "\nx = 1\n"}]
    for type_ in ("restriction", "docs", "testing", "functional"):
        evidence._check(row | {"type": type_}, changes, set(), None, "feature", set())


READERS: dict[str, Callable[[str], Any]] = {
    "points of a task": _points,
    "examples": _examples,
    "tests that a model wrote": _written,
    "test file in an answer": lambda t: AcceptanceAuthor._text(t, parse_answer(t, known_paths={"tests/x.py"}), "tests/x.py"),
    "what a failure means": _failure,
    "what can be seen without a run": _by_reading,
    "folder list": lambda t: folders([p for p in t.split("\n") if p.strip()][:3000], [], 500),
}


@pytest.mark.parametrize("name", READERS)
def test_no_new_reader_is_slow_for_degenerate_text(name: str) -> None:
    slow = []
    for unit in [*UNITS, *MORE]:
        run = (unit * (N // len(unit) + 1))[:N]
        for shape, text in (("run", run), ("run+x", f"x{run}x!"), ("lines", "\n".join([unit * (390 // len(unit)) + "!"] * (N // 390)))):
            took = 9.0
            for _ in range(2):  # once more: the first call may have compiled something
                t0 = time.thread_time()
                READERS[name](text)
                if (took := time.thread_time() - t0) <= LIMIT:
                    break
            if took > LIMIT:
                slow.append((unit, shape, round(took, 1)))
    assert not slow
