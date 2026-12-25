"""What kind of failure is it, and what helps? Decided from the output of the tests, without a model.

The kind selects the next action: correct the program, look at an approved test again, take a correction back that made things worse, or stop
because no change of the project can help. A model gets the finding as one sentence next to the output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .repomap import language_of, role_of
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
_FROM = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'")
_HAS = re.compile(r"module '([\w.]+)' has no attribute '(\w+)'")
_UNDEFINED = re.compile(r"NameError: name '(\w+)' is not defined")
_CALL = re.compile(r"TypeError: .*(?:argument|positional|takes \d|unexpected keyword)")
_RAISE = re.compile(r"DID NOT RAISE|was not raised|not raised by")
# As a shell says it. "order 17 not found" is a message of a program.
_MISSING_TOOL = re.compile(
    r"^(?:/\S*/)?(?:sh|bash|dash|ash|zsh|env|timeout|exec)\b[^\n]{0,200}?: (?:command )?(?:not found|No such file or directory|Permission denied)\s*$|No module named '?(?:pytest|unittest)\b",
    re.M,
)


@dataclass
class Finding:
    kind: str
    text: str  # one sentence of the application, for the model and for the page
    action: str = "repair"  # repair | recheck | stop
    tests: list[str] = field(default_factory=list)  # approved tests to look at again
    quote: str = ""  # what the test printed: content of the project, never a sentence of the application

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": KINDS[self.kind], "text": self.text, "action": self.action, "tests": self.tests, "quote": self.quote}


def modules(result: Result) -> set[str]:
    """Top-level names of the modules that could not be found."""
    return {m.split(".")[0] for f in result.failures for m in _MODULE.findall(f"{f.message}\n{f.excerpt}")}


def diagnose(result: Result, verdict: Verdict, *, project_modules: set[str], ours: dict[str, str], wanted: set[str] = frozenset()) -> Finding:  # type: ignore[assignment]
    """``ours``: names in the output that belong to approved tests, see ``Evidence.ours``. ``project_modules``: names of the modules
    and packages that the project has. ``wanted``: missing modules that only tests from the task import."""
    if result.status == "timeout":
        return Finding("time", "The tests were stopped at the time limit. Look for a loop that never ends or for work that is repeated for every element.")
    if result.status in ("oom", "quota") or result.truncated:
        return Finding("resources", "The tests used too much memory or printed too much. Look for something that grows without a limit.")
    text = "\n".join(f"{f.message}\n{f.excerpt}" for f in result.failures)
    if result.exit_code in (126, 127) or (not result.counts_known and _MISSING_TOOL.search(text)):
        return Finding("environment", "The test command itself could not be started in the sandbox.", "stop", quote=_quote(result.failures[0]) if result.failures else "")
    if foreign := sorted(modules(result) - project_modules - wanted):
        if not verdict.regressions and result.failures and all(_MODULE.search(f"{f.message}\n{f.excerpt}") for f in result.failures):
            return Finding("environment", f"The sandbox has no package {', '.join(foreign[:4])}. The project needs it, or the change must do without it.",
                           "repair" if not verdict.still_failing else "stop")
    if broken := [f for f in result.failures if broken_test(f, ours)]:
        return Finding("test", f"{_id(broken[0].test)} does not work by itself.", "recheck", sorted({ours[f.test] for f in broken}), _quote(broken[0]))
    if verdict.regressions:
        first = next((f for f in result.failures if f.test in verdict.regressions), None)
        # the cause belongs to it where it is certain: "passed before" alone does not tell that only an import is missing
        kind, what = _kind(first) if first else ("", "")
        cause = f" Now {what}" if kind in ("import", "syntax", "signature") else ""
        return Finding("regression", f"{', '.join(_id(t) for t in verdict.regressions[:3])} passed before your change.{cause} Keep that behaviour and still do what the task asks for.",
                       quote=_quote(first) if first else "")
    if not result.failures:
        return Finding("nothing", "No test ran.")
    f = result.failures[0]
    kind, what = _kind(f)
    return Finding(kind, f"{_id(f.test)}: {what}", quote=_quote(f))


def _kind(f: Failure) -> tuple[str, str]:
    said = f"{f.message}\n{f.excerpt}"
    path = f.where.split(":")[0]
    in_test = not path or role_of(path, language_of(path)) == "test"  # where the error came up, not which test found it
    if "SyntaxError" in said or "IndentationError" in said:
        return "syntax", "a file cannot be read by Python."
    if m := _MODULE.search(said):
        return "import", f"there is no module {m[1]}. The task says in which file its contents belong."
    if m := _FROM.search(said):
        return "import", f"{m[1]} is missing in {m[2]}. The task says how it has to be called and where it belongs."
    if m := _HAS.search(said):
        return "import", f"{m[2]} is missing in {m[1]}. The task says how it has to be called and where it belongs."
    if m := _UNDEFINED.search(said):
        return ("import", f"the test uses {m[1]}, which is not defined.") if in_test else ("import", f"{path} uses {m[1]} without defining or importing it. Imports belong at the top of the file.")
    if _CALL.search(said):
        return "signature", "the call does not fit the function."
    if _RAISE.search(said):
        return "exception", "an exception was expected, and none came."
    if "AssertionError" in said or re.search(r"^E?\s*assert ", said, re.M):
        return "value", "the result differs from what was expected."
    return "crash", "an error that the test did not expect" + ("." if in_test else f", in {path}.")


# "'function' object has no attribute 'call_args_list'": the test asks an ordinary function or list how often it was called.
_NO_MOCK = re.compile(
    r"AttributeError: '(?:function|method|builtin_function_or_method)' object has no attribute '\w+'"
    r"|AttributeError: '\w+' object has no attribute '(?:call_args_list|call_args|call_count|mock_calls|method_calls|return_value|side_effect|assert_\w*call\w*)'"
)


def broken_test(f: Failure, ours: dict[str, str]) -> bool:
    """An approved test that cannot pass with any program: a fixture that does not exist, a name that the test forgot to import, an
    ordinary function that is used like a mock."""
    if f.test not in ours:
        return False
    path = ours[f.test].split("::")[0]
    said = f"{f.message}\n{f.excerpt}"
    if re.search(r"fixture '\w+' not found", said):
        return True
    return ("NameError" in said or _NO_MOCK.search(said) is not None) and f.where.split(":")[0].endswith(path)


# The test creates something of the project without what it needs, or sets what cannot be set.
_UNMET = re.compile(
    r"TypeError: \S+\(\) missing \d+ required (?:positional|keyword-only) argument"
    r"|FrozenInstanceError: |AttributeError: (?:property '\w+' of '[\w.]+' object has no setter|can't set attribute|can't delete attribute)"
)
# The program gets something of another kind than it works with. ``None`` is left out: that is often the mistake which the task is about.
_OTHER_KIND = re.compile(r"AttributeError: '(?!NoneType')[\w.]+' object has no attribute '\w+'")


def doubtful_before(f: Failure, ours: dict[str, str]) -> bool:
    """Before the change, a test from the task should fail because something is missing or wrong in the program. This one fails because of
    how it calls the present program, so it is worth a second look. An argument that does not exist *yet* is no such sign."""
    if f.test not in ours:
        return False
    path = f.where.split(":")[0]
    said = f"{f.message}\n{f.excerpt}"
    if path.endswith(ours[f.test].split("::")[0]):
        return _UNMET.search(said) is not None
    return bool(path) and not path.startswith("/") and role_of(path, language_of(path)) != "test" and _OTHER_KIND.search(said) is not None


_KINDS = {  # how people write about them
    "str": "str strings? texts?", "int": "int integers? numbers?", "float": "float numbers?", "bool": "bool booleans? true false", "list": "lists?", "tuple": "tuples?",
    "dict": "dict dictionary dictionaries mappings?", "set": "sets?", "bytes": "bytes", "date": "dates?", "datetime": "datetime dates? times?",
}


def asked_for(f: Failure, task: str) -> bool:
    """May the task want exactly what a doubtful test does? It names the value that the test leaves out, or the kind of thing that the test passes."""
    said = f"{f.message}\n{f.excerpt}"
    words = []
    for m in re.finditer(r"missing \d+ required [\w-]+ arguments?: ([^\n]+)", said):
        words += [re.escape(x) for x in re.findall(r"'(\w+)'", m.group(1))]
    for m in re.finditer(r"AttributeError: '([\w.]+)' object has no attribute", said):
        kind = m.group(1).split(".")[-1]
        words += _KINDS.get(kind, re.escape(kind)).split()
    return any(re.search(rf"(?<!\w){w}(?!\w)", task, re.I) for w in words)


_SLIP = re.compile(r"(?:\w+\.)*(?:AttributeError|NameError|UnboundLocalError|ImportError|ModuleNotFoundError|SyntaxError|IndentationError|TabError)\b")


def slip(f: Failure) -> bool:
    """The program itself uses something that does not exist. That is never the fault of a test."""
    return in_program(f) and _SLIP.match(f.message) is not None


def _id(test: str) -> str:
    """The name of a test without its parameters, which can be any text of the project."""
    return re.sub(r"[^\w./:-]", "", test.split("[")[0])[:200] or "a test"


def _quote(f: Failure) -> str:
    return " ".join((f.message or f.excerpt).split())[:300]


def in_program(f: Failure) -> bool:
    """Did the error come up in the program, not in the test?"""
    path = f.where.split(":")[0]
    return bool(path) and role_of(path, language_of(path)) != "test"


def progress(now: Result, before: Result | None, broken: set[str] | None = None) -> str:
    """``better``, ``same``, ``worse`` or ``other``, by the tests that fail and not by their number alone. ``broken``: tests of the project
    that passed before the run and fail now. A correction that breaks one of them to satisfy a test from the task is no progress: that test
    may be wrong itself."""
    if before is None:
        return "other"
    if broken and broken & set(before.passed_ids):
        return "worse"
    a, b = set(before.failed_ids), set(now.failed_ids)
    if not a or not b:
        return "other" if a or b else "same"
    if b < a:
        return "better"
    if a < b or now.collection_error and not before.collection_error:
        return "worse"
    return "same" if a == b else "other"

