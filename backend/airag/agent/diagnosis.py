"""What kind of failure is it, and what helps? Decided from the output of the tests, without a model.

The kind selects the next action: correct the program, look at an approved test again, take a correction back that made things worse, or stop
because no change of the project can help. A model gets the finding as one sentence next to the output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .testing import Failure, Result, Verdict

KINDS = {
    "regression": "something that worked before is broken",
    "import": "a name or a module is missing",
    "syntax": "a file cannot be read by Python",
    "signature": "a function is called in a way it does not accept",
    "exception": "the wrong exception, or none",
    "value": "a wrong result",
    "crash": "an unexpected error",
    "test": "the mistake is in the test itself",
    "time": "too slow, or it never ends",
    "resources": "too much memory or output",
    "environment": "something is missing in the sandbox, not in the project",
    "nothing": "no test ran",
}
_MODULE = re.compile(r"No module named '([\w.]+)'")
_NAME = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'|module '([\w.]+)' has no attribute '(\w+)'|NameError: name '(\w+)' is not defined|has no attribute '(\w+)'")
_CALL = re.compile(r"TypeError: .*(?:argument|positional|takes \d|unexpected keyword)")
_RAISE = re.compile(r"DID NOT RAISE|was not raised|not raised by")
_MISSING_TOOL = re.compile(r"(?:not found|No such file or directory|command not found|No module named (?:pytest|unittest))", re.I)


@dataclass
class Finding:
    kind: str
    text: str  # one sentence for the model and for the page
    action: str = "repair"  # repair | recheck | stop
    tests: list[str] = field(default_factory=list)  # approved tests to look at again

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": KINDS[self.kind], "text": self.text, "action": self.action, "tests": self.tests}


def diagnose(result: Result, verdict: Verdict, *, project_modules: set[str], ours: dict[str, str]) -> Finding:
    """``ours``: names in the output that belong to approved tests, see ``Evidence.ours``. ``project_modules``: names of the modules
    and packages that the project has."""
    if result.status == "timeout":
        return Finding("time", "The tests were stopped at the time limit. Look for a loop that never ends or for work that is repeated for every element.")
    if result.status in ("oom", "quota") or result.truncated:
        return Finding("resources", "The tests used too much memory or printed too much. Look for something that grows without a limit.")
    text = "\n".join(f"{f.message}\n{f.excerpt}" for f in result.failures)
    if result.exit_code in (126, 127) or (not result.counts_known and _MISSING_TOOL.search(text)):
        return Finding("environment", "The test command itself could not be started in the sandbox.", "stop")
    modules = [m.split(".")[0] for m in _MODULE.findall(text)]
    if foreign := sorted({m for m in modules if m not in project_modules}):
        if not verdict.regressions and result.failures and all(_MODULE.search(f"{f.message}\n{f.excerpt}") for f in result.failures):
            return Finding("environment", f"The sandbox has no package {', '.join(foreign[:4])}. The project needs it, or the change must do without it.",
                           "repair" if not verdict.still_failing else "stop")
    if broken := [f for f in result.failures if broken_test(f, ours)]:
        return Finding("test", f"The test does not work by itself: {_line(broken[0])}", "recheck", sorted({ours[f.test] for f in broken}))
    if verdict.regressions:
        return Finding("regression", f"{', '.join(verdict.regressions[:3])} passed before your change. Keep that behaviour and still do what the task asks for.")
    if not result.failures:
        return Finding("nothing", "No test ran.")
    f = result.failures[0]
    said = f"{f.message}\n{f.excerpt}"
    if "SyntaxError" in said or "IndentationError" in said:
        return Finding("syntax", f"A file cannot be read: {_line(f)}")
    if m := (_MODULE.search(said) or _NAME.search(said)):
        name = next((g for g in m.groups() if g), "")
        return Finding("import", f"Something is missing under the name that the test uses: {_line(f)}. The task says how it has to be called ({name}).")
    if _CALL.search(said):
        return Finding("signature", f"The call does not fit the function: {_line(f)}")
    if _RAISE.search(said):
        return Finding("exception", f"An exception was expected: {_line(f)}")
    if "AssertionError" in said or re.search(r"^E?\s*assert ", said, re.M):
        return Finding("value", f"The result differs from what was expected: {_line(f)}")
    return Finding("crash", f"An error that nobody expected: {_line(f)}")


def broken_test(f: Failure, ours: dict[str, str]) -> bool:
    """An approved test that cannot pass with any program: a fixture that does not exist, a name that the test forgot to import."""
    if f.test not in ours:
        return False
    path = ours[f.test].split("::")[0]
    said = f"{f.message}\n{f.excerpt}"
    if re.search(r"fixture '\w+' not found", said):
        return True
    return "NameError" in said and f.where.split(":")[0].endswith(path)


def _line(f: Failure) -> str:
    text = " ".join((f.message or f.excerpt).split())
    return f"{f.test}: {text[:300]}" if text else f.test


def progress(now: Result, before: Result | None) -> str:
    """``better``, ``same``, ``worse`` or ``other``, by the tests that fail and not by their number alone."""
    if before is None:
        return "other"
    a, b = set(before.failed_ids), set(now.failed_ids)
    if not a or not b:
        return "other" if a or b else "same"
    if b < a:
        return "better"
    if a < b or now.collection_error and not before.collection_error:
        return "worse"
    return "same" if a == b else "other"

