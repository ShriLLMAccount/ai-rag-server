"""Finding A-1: text from models, specifications, test programs and project files must not take more than linear time.

``re`` holds the interpreter lock while it searches, so one slow pattern stops the whole server. Every reader gets units that
were slow once, or that resemble them, repeated to a text of moderate length. A pattern with quadratic behaviour needs many
seconds for these; the limit leaves room for a slow machine.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest

from airag.agent import proposal, protocol, spec, testing
from airag.agent.prompts import PLAN_SCHEMA
from airag.agent.repomap import analyze
from airag.core.redaction import redact, redact_key_parts
from airag.workspace.patches import PatchError, apply_edits, parse_unified_diff

N, LIMIT = 16_000, 1.5
UNITS = [" ", "\n", "\t", "a", "a ", "(", "{", "<", "=", "-", "#", "*", "`", '"', "\\", ",", ".", "/", "1 ", "[", "\n ", "public ", "static a ", "import (", "export ",
         "SUMMARY ", "SUMMARY:", "<<<FILE ", "<<<FILE a\n", "<<<CALL a{", "FILE>>>\n", "<<<<<<< SEARCH\n", "=======\n", "```\n", "- a\n", "acceptance ", "make test", "___ ",
         "E ", "PASSED ", "1 passed, ", "OK\n", "a.py:1: ", "rest of the ", '{"a":', "[1,", "a::b PASSED ", "template<", "\r", "\u2028", "Ran 1 test in 0.1s\nOK\n", "--- PASS: a\n",
         "Tests: 1 failed, ", "Tests run: 1, ", "SUBFAILED[a] ", "PASSED a::b[a - ", "___ a ___\n", "@skip\n", "expect(", "@@ -1 +1 @@\n", "a\r\n", "-----BEGIN ",
         "password = ", "a://", "a:b@", "sk-", "-eyJaaaaaaaaaaaa", "**a", "a:\n", "x\n---\n"]


def _edit(t: str) -> None:
    try:
        apply_edits(t, [(t[5:300], "x")])
    except PatchError:
        pass


def _check(ext: str, *, existing: bool = False) -> Callable[[str], Any]:
    old = (lambda p: None) if not existing else None
    return lambda t: proposal.check([{"path": f"tests/x{ext}", "action": "write", "content": t}], old or (lambda p: t[: len(t) // 2] + "\nz\n"), proposal.Boundaries())


def _tests(t: str) -> None:
    r = testing.read(t, command="pytest", status="completed", exit_code=1)
    testing.judge(r, None)
    testing.digest(r)
    testing.signature(r)


READERS: dict[str, Callable[[str], Any]] = {
    "answer": lambda t: protocol.parse_answer(t, known_paths={"a.py"}),
    "object": lambda t: protocol.read_object(t, PLAN_SCHEMA),
    "names": protocol.names_to_change,
    "spec": lambda t: spec.select(spec.parse(t), t[:2000], 500),
    "pytest": _tests,
    "unittest": lambda t: testing.read(t, command="python -m unittest", status="completed", exit_code=1),
    "others": lambda t: testing.read(t, command="npm test", status="completed", exit_code=1),
    "suggest": lambda t: testing.suggest_command(["Makefile"], lambda p: t),
    "hide": lambda t: [testing.may_hide_tests(n, t[: len(t) // 2], t) for n in ("conftest.py", "pytest.ini", "package.json")],
    "edit": _edit,
    "diff": lambda t: parse_unified_diff("--- a/x\n+++ b/x\n@@ -1 +1 @@\n" + t),
    "line ends": lambda t: proposal.line_ends("a\r\nb\n" + t[: len(t) // 2], t),
    "redact": redact,
    "key parts": redact_key_parts,
    **{f"map {e}": (lambda t, e=e: analyze(f"x{e}", t)) for e in (".py", ".js", ".java", ".c", ".go", ".rs", ".md", ".yaml", ".sh")},
    **{f"check {e}": _check(e) for e in (".py", ".js", ".md", ".json")},
    **{f"weaker {e}": _check(e, existing=True) for e in (".py", ".js", ".java", ".rs")},
}


@pytest.mark.parametrize("name", READERS)
def test_a1_no_reader_is_slow_for_degenerate_text(name: str) -> None:
    slow = []
    for unit in UNITS:
        run = (unit * (N // len(unit) + 1))[:N]
        for shape, text in (("run", run), ("run+x", f"x{run}x!"), ("lines", "\n".join([unit * (390 // len(unit)) + "!"] * (N // 390)))):
            t0 = time.thread_time()
            READERS[name](text)
            if (took := time.thread_time() - t0) > LIMIT:  # once more: the first call may have compiled something
                t0 = time.thread_time()
                READERS[name](text)
                if (again := time.thread_time() - t0) > LIMIT:
                    slow.append((round(min(took, again), 2), unit, shape))
    assert not slow
