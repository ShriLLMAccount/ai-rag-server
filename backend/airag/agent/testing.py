"""Test commands and what their output proves.

A run is only called "passed" when the output shows it: exit code 0, at least one test executed, nothing cut off, and no test
that ran before the change is now missing or skipped. For runners whose output is not understood, the exit code is reported as
exactly that. The output comes from code in the sandbox, so it is evidence, not proof: a change that prints a fake summary is
something the person who reads the diff has to notice.
"""

from __future__ import annotations

import ast
import re
import shlex
from dataclasses import dataclass, field
from typing import Any

MAX_IDS = 5000
MAX_FAILURES = 40

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_PYTEST = re.compile(r"(?:^|[\s;&|/])(?:pytest|py\.test)\b|-m\s+pytest\b")
_UNITTEST = re.compile(r"-m\s+unittest\b")
_VERBOSE = re.compile(r" (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?=\s*(?:\(|\[|$))")
_SUMMARY = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(\S.*?)(?: - (.*))?$", re.M)
_TOTALS = re.compile(
    r"^=*\s*((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?|subtests passed)(?:, )?)+) in [\d.]+s?.*$",
    re.M,
)
_COUNT = re.compile(r"(\d+) (passed|failed|error|skipped|xfailed|xpassed|deselected)")
_NO_TESTS = re.compile(r"no tests ran|collected 0 items|Ran 0 tests|NO TESTS RAN", re.I)
_BLOCK = re.compile(r"^_{3,} (.+?) _{3,}$", re.M)
_E_LINE = re.compile(r"^E[ \t]{1,7}(\S.*)$", re.M)
_WHERE = re.compile(r"^(\S+?\.py):(\d+): ?(.*)$", re.M)
_UNIT_TOTAL = re.compile(r"^Ran (\d+) tests? in", re.M)
_UNIT_RESULT = re.compile(r"^(OK|FAILED|NO TESTS RAN)(?: \((.*)\))?\s*$", re.M)
_UNIT_LINE = re.compile(
    r"^(\w+) \(([\w.]+)\)(?:\n[^\n]*?)? \.\.\. (ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)$", re.M
)
_UNIT_FAIL = re.compile(r"^(FAIL|ERROR): (\w+) \(([\w.]+)\)", re.M)
_FAIL = {"FAILED", "ERROR", "FAIL"}
_STATUS = ("PASSED ", "FAILED ", "ERROR ", "SKIPPED ", "XFAIL ", "XPASS ")


@dataclass
class Failure:
    test: str
    message: str = ""
    where: str = ""
    excerpt: str = ""


@dataclass
class Result:
    """One execution, read. ``counts_known``: the runner's summary was understood."""

    command: str = ""
    status: str = ""  # of the execution: completed, failed, timeout, oom, cancelled, interrupted ...
    exit_code: int | None = None
    runner: str = ""
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    xfailed: int = 0
    counts_known: bool = False
    truncated: bool = False
    duration_s: float = 0.0
    failures: list[Failure] = field(default_factory=list)
    passed_ids: list[str] = field(default_factory=list)
    failed_ids: list[str] = field(default_factory=list)
    skipped_ids: list[str] = field(default_factory=list)
    collection_error: bool = False

    @property
    def ok(self) -> bool:
        return (
            self.status == "completed"
            and self.exit_code == 0
            and not self.truncated
            and (self.passed > 0 and not self.failed and not self.errors if self.counts_known else True)
        )

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["failures"] = [f.__dict__ for f in self.failures]
        d["ok"] = self.ok
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> Result | None:
        if not d:
            return None
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        d["failures"] = [Failure(**f) for f in d.get("failures", [])]
        return cls(**d)


def runner_of(command: str) -> str:
    return "pytest" if _PYTEST.search(command) else "unittest" if _UNITTEST.search(command) else ""


def detailed(command: str) -> str:
    """The command as the application proposes it: a plain pytest call also names every test, so that a missing or
    skipped test can be noticed. Commands with other options stay as they are."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    known = {"-q", "-v", "-vv", "-ra", "-rA"}
    if (
        runner_of(command) != "pytest"
        or any(w in ("&&", "||", ";", "|") for w in words)
        or re.search(r"[;&|<>$`\n]", command)
    ):
        return command
    opts = [w for w in words if w.startswith("-") and w not in ("-m",)]
    if any(o not in known for o in opts):
        return command
    keep = [w for w in words if w not in known]
    return shlex.join(keep) + " -v --tb=short -p no:cacheprovider"


def read(
    output: str, *, command: str, status: str, exit_code: int | None, truncated: bool = False, duration_s: float = 0.0
) -> Result:
    text = _ANSI.sub("", output).replace("\r\n", "\n").replace("\r", "\n")
    r = Result(
        command=command, status=status, exit_code=exit_code, truncated=truncated, duration_s=round(duration_s, 2)
    )
    totals = list(_TOTALS.finditer(text))
    if totals or runner_of(command) == "pytest" or re.search(r"^=+ test session starts =+$", text, re.M):
        r.runner = "pytest"
        _pytest(text, totals, r)
    elif _UNIT_TOTAL.search(text) or runner_of(command) == "unittest":
        r.runner = "unittest"
        _unittest(text, r)
    if r.runner and _NO_TESTS.search(text) and not r.passed:
        r.counts_known = True
    return r


def _pytest(text: str, totals: list[re.Match[str]], r: Result) -> None:
    if totals:
        r.counts_known = True
        for n, what in _COUNT.findall(totals[-1].group(1)):
            name = {"error": "errors"}.get(what, what)
            if hasattr(r, name):
                setattr(r, name, int(n))
    state: dict[str, str] = {}
    for ln in text.splitlines():
        if "::" in ln and not ln.startswith((" ", *_STATUS)) and (m := _VERBOSE.search(ln)) and "::" in ln[: m.start()]:
            state[ln[: m.start()].strip()] = m.group(1)
    messages: dict[str, str] = {}
    for m in _SUMMARY.finditer(text):
        test = m.group(2).strip()
        if m.group(1) == "SKIPPED" and re.match(r"\[\d+\]", test):
            continue  # "SKIPPED [1] file:line: reason" names no test
        if "::" in test or m.group(1) in ("ERROR", "FAILED"):
            state[test] = m.group(1)
            messages[test] = (m.group(3) or "").strip()
    _ids(state, r)
    r.collection_error = bool(
        re.search(
            r"^(?:ERROR collecting |_+ ERROR collecting )|errors? during collection|^ERROR (?!.*::)\S+\.py",
            text,
            re.M,
        )
    )
    blocks = _failure_blocks(text)
    for test in r.failed_ids[:MAX_FAILURES]:
        short = test.split("::", 1)[-1].replace("::", ".")
        body = (
            blocks.get(short)
            or blocks.get(short.split("[")[0])
            or blocks.get(f"ERROR collecting {test}")
            or blocks.get(f"ERROR at setup of {short}")
            or ""
        )
        e = "\n".join(m.group(1) for m in list(_E_LINE.finditer(body))[:12])
        at = [m for m in _WHERE.finditer(body)]
        r.failures.append(
            Failure(
                test,
                (e or messages.get(test, ""))[:1200],
                f"{at[-1].group(1)}:{at[-1].group(2)}" if at else "",
                _excerpt(body),
            )
        )
    if not r.failures and (r.failed or r.errors or r.exit_code not in (0, 5)):
        e = [m.group(1) for m in list(_E_LINE.finditer(text))[:12]]
        r.failures.append(Failure("(no test named)", "\n".join(e)[:1200], "", _excerpt(text[-4000:])))


def _failure_blocks(text: str) -> dict[str, str]:
    marks = list(_BLOCK.finditer(text))
    out: dict[str, str] = {}
    for i, m in enumerate(marks[:500]):
        stop = marks[i + 1].start() if i + 1 < len(marks) else text.find("\n===", m.end())
        out.setdefault(m.group(1).strip(), text[m.end() : stop if stop > 0 else len(text)].strip("\n"))
    return out


def _excerpt(body: str, limit: int = 1800) -> str:
    body = body.strip("\n")
    if len(body) <= limit:
        return body
    return f"{body[: limit // 3]}\n[... {len(body) - limit} characters left out ...]\n{body[-limit * 2 // 3 :]}"


def _unittest(text: str, r: Result) -> None:
    total, result = _UNIT_TOTAL.search(text), None
    for result in _UNIT_RESULT.finditer(text):  # noqa: B007 - the last one counts
        pass
    if total and result:
        r.counts_known = True
        extra = {
            k: int(v)
            for k, v in re.findall(
                r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)", result.group(2) or ""
            )
        }
        r.failed = extra.get("failures", 0) + extra.get("unexpected successes", 0)
        r.errors, r.skipped, r.xfailed = (
            extra.get("errors", 0),
            extra.get("skipped", 0),
            extra.get("expected failures", 0),
        )
        r.passed = max(0, int(total.group(1)) - r.failed - r.errors - r.skipped - r.xfailed)
    state = {}
    for m in _UNIT_LINE.finditer(text):
        name = m.group(2) if m.group(2).endswith("." + m.group(1)) else f"{m.group(2)}.{m.group(1)}"
        state[name] = {"ok": "PASSED", "FAIL": "FAILED", "ERROR": "ERROR"}.get(m.group(3), "SKIPPED")
    marks = list(_UNIT_FAIL.finditer(text))
    for i, m in enumerate(marks[:MAX_FAILURES]):
        name = m.group(3) if m.group(3).endswith("." + m.group(2)) else f"{m.group(3)}.{m.group(2)}"
        state[name] = "ERROR" if m.group(1) == "ERROR" else "FAILED"
        body = (
            text[m.end() : marks[i + 1].start() if i + 1 < len(marks) else len(text)]
            .split("\nRan ", 1)[0]
            .strip("=-\n ")
        )
        last = next((x for x in reversed(body.splitlines()) if x.strip() and x[:1] not in " -="), "")
        at = re.findall(r'File "([^"]+)", line (\d+)', body)
        r.failures.append(Failure(name, last[:1200], f"{at[-1][0]}:{at[-1][1]}" if at else "", _excerpt(body)))
    _ids(state, r)


def _ids(state: dict[str, str], r: Result) -> None:
    for test, s in list(state.items())[:MAX_IDS]:
        (r.failed_ids if s in _FAIL else r.passed_ids if s in ("PASSED", "XPASS") else r.skipped_ids).append(test)


# ---- comparison with the run before the change ---------------------------------------------------------------------
@dataclass
class Verdict:
    passed: bool
    reasons: list[str] = field(default_factory=list)  # why it does not count as passed
    notes: list[str] = field(default_factory=list)
    regressions: list[str] = field(default_factory=list)  # passed before, fail now
    still_failing: list[str] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)  # ran before, are missing or skipped now
    new: int = 0


def judge(now: Result, before: Result | None, *, removed_tests: set[str] | None = None, last: bool = True) -> Verdict:
    """Does this execution show that the change works?

    ``before``: the same command before any change, if it was run. ``last`` = False (an intermediate step): failures that
    existed before are only noted. ``removed_tests``: tests whose removal a person has approved.
    """
    v = Verdict(False)
    if now.status in ("timeout", "oom", "quota", "cancelled", "interrupted", "rejected"):
        v.reasons.append(
            {
                "timeout": "the command was stopped at the time limit",
                "oom": "the command ran out of memory",
                "quota": "the storage limit was reached",
            }.get(now.status, f"the command was {now.status}")
        )
        return v
    if now.status != "completed" and now.exit_code is None:
        v.reasons.append("the command could not be run")
        return v
    if now.truncated:
        v.reasons.append("the output was cut off, so the result is incomplete")
    if before is not None:
        ok, bad = set(before.passed_ids), set(before.failed_ids)
        seen = set(now.passed_ids) | set(now.failed_ids)
        v.regressions = sorted(ok & set(now.failed_ids))
        v.still_failing = sorted(bad & set(now.failed_ids))
        v.fixed = sorted(bad & set(now.passed_ids))
        named = len(before.passed_ids) >= before.passed and len(now.passed_ids) >= now.passed
        if named:
            v.lost = sorted(t for t in ok - seen if t.split("[")[0] not in (removed_tests or set()))
            v.new = len(seen - ok - bad)
        elif before.counts_known and now.counts_known and now.passed + now.failed < before.passed + before.failed:
            v.reasons.append(
                f"fewer tests ran than before ({now.passed + now.failed} instead of {before.passed + before.failed})"
            )
    if v.lost:
        v.reasons.append(f"{len(v.lost)} test(s) that passed before did not run: {', '.join(v.lost[:5])}")
    if now.collection_error:
        v.reasons.append("test files could not be loaded")
    known_failures = bool(v.still_failing) and set(now.failed_ids) == set(v.still_failing)
    if now.failed or now.errors or now.exit_code != 0:
        if known_failures and not last and not now.collection_error:
            v.notes.append(f"{len(v.still_failing)} test(s) failed before the change as well")
        elif not v.reasons or not now.collection_error:
            n = now.failed + now.errors
            v.reasons.append(f"{n} test(s) failed" if n else f"exit code {now.exit_code}")
    if now.counts_known and not now.passed:
        v.reasons.append("no test passed" if now.failed or now.errors or now.skipped else "no tests were found")
    if not now.counts_known:
        v.notes.append("the test runner's output is not understood; only the exit code is known")
    if now.skipped and (before is None or now.skipped > before.skipped):
        v.notes.append(f"{now.skipped} test(s) were skipped")
    v.passed = not v.reasons
    return v


def signature(r: Result) -> str:
    """The same for two executions that failed in the same way (used to notice a lack of progress)."""

    def plain(s: str) -> str:
        return re.sub(r"0x[0-9a-f]+|\d+(?:\.\d+)?s\b|line \d+|:\d+", "#", s)

    return "|".join(sorted(f"{f.test}={plain(f.message)[:200]}" for f in r.failures)) or f"{r.status}:{r.exit_code}"


def digest(r: Result, v: Verdict | None = None, *, max_failures: int = 5, max_chars: int = 6000) -> str:
    """The result as a model gets it: numbers first, then the failures with the most useful parts of their output."""
    head = f"Command: {r.command}\nStatus: {r.status}, exit code {r.exit_code}"
    if r.counts_known:
        head += f"\nTests: {r.passed} passed, {r.failed} failed, {r.errors} errors, {r.skipped} skipped"
    if v and v.regressions:
        head += "\nThese passed before your change: " + ", ".join(v.regressions[:8])
    if v and v.lost:
        head += "\nThese passed before and did not run now: " + ", ".join(v.lost[:8])
    if v and v.still_failing:
        head += "\nThese failed before your change, too: " + ", ".join(v.still_failing[:8])
    out = [head]
    order = sorted(
        r.failures, key=lambda f: v is not None and f.test in v.still_failing and f.test not in v.regressions
    )
    room = max_chars - len(head)
    for f in order[:max_failures]:
        part = f"\nFAILED {f.test}" + (f" at {f.where}" if f.where else "") + f"\n{f.excerpt or f.message}"
        part = part[: max(300, room)]
        room -= len(part)
        out.append(part)
        if room <= 0:
            break
    left = len(r.failures) - (len(out) - 1)
    if left > 0:
        out.append(f"\n({left} more failure(s) not shown; use read_test_result)")
    return "\n".join(out)


# ---- which command? ------------------------------------------------------------------------------------------------
def suggest_command(paths: list[str], read_text: Any) -> str:
    """A test command for a project, from its files. ``read_text(path)`` returns a file's text or ''."""
    names = {p.rsplit("/", 1)[-1] for p in paths}
    tests = [p for p in paths if re.search(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$", p)]
    if tests:
        text = "\n".join(read_text(p) for p in tests[:20])
        if "import unittest" in text and "pytest" not in text and not re.search(r"^def test_", text, re.M):
            return "python -m unittest discover -v" + (
                "" if any("/" not in p for p in tests) else " -s " + tests[0].split("/")[0]
            )
        return "python -m pytest -v --tb=short -p no:cacheprovider"
    if "package.json" in names and '"test"' in read_text("package.json"):
        return "npm test"
    if "go.mod" in names:
        return "go test ./..."
    if "Cargo.toml" in names:
        return "cargo test"
    if "Makefile" in names and re.search(r"^test\s*:", read_text("Makefile"), re.M):
        return "make test"
    return ""


# ---- were tests weakened? ------------------------------------------------------------------------------------------
_SKIP = re.compile(r"\b(?:skip|skipif|skipIf|skipUnless|xfail|expectedFailure|skipTest|importorskip)\b")


@dataclass
class TestShape:
    asserts: int = 0
    skipped: bool = False
    trivial: bool = False


def _shape(tree: ast.Module) -> dict[str, TestShape]:
    out: dict[str, TestShape] = {}

    def visit(body: list[ast.stmt], prefix: str, skipped: bool) -> None:
        for node in body:
            marks = any(_SKIP.search(ast.unparse(d)) for d in getattr(node, "decorator_list", []))
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}::", skipped or marks)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
                s = TestShape(skipped=skipped or marks)
                for x in ast.walk(node):
                    if isinstance(x, ast.Assert):
                        s.asserts += 1
                        if isinstance(x.test, ast.Constant) or ast.unparse(x.test) in ("1 == 1", "True is True"):
                            s.trivial = True
                    elif isinstance(x, ast.Call):
                        name = ast.unparse(x.func)
                        if re.search(r"(?:^|\.)(?:assert\w*|raises|warns|fail)$", name):
                            s.asserts += 1
                        elif _SKIP.search(name):
                            s.skipped = True
                out[f"{prefix}{node.name}"] = s

    visit(tree.body, "", False)
    return out


def weakened(path: str, old: str | None, new: str | None) -> list[str]:
    """How a change makes an existing Python test file check less. Empty if it does not, or if it cannot be told."""
    if old is None or not path.endswith(".py"):
        return []
    try:
        a = _shape(ast.parse(old))
    except (SyntaxError, ValueError, RecursionError):
        return []
    if new is None:
        return [f"{path}: deletes {len(a)} test(s)"] if a else []
    try:
        b = _shape(ast.parse(new))
    except (SyntaxError, ValueError, RecursionError):
        return [f"{path}: can no longer be parsed"]
    out = []
    for name, before in a.items():
        after = b.get(name)
        if after is None:
            out.append(f"{path}: test {name} is removed or renamed")
        elif after.skipped and not before.skipped:
            out.append(f"{path}: test {name} is skipped or expected to fail")
        elif after.asserts < before.asserts:
            out.append(f"{path}: test {name} checks less ({after.asserts} instead of {before.asserts} assertions)")
        elif after.trivial and not before.trivial:
            out.append(f"{path}: test {name} contains an assertion that is always true")
    return out


def dropped_tests(path: str, old: str | None, new: str | None) -> set[str]:
    """Names, as runners print them, of tests that a change removes or skips. A person approved that change."""
    if old is None or not path.endswith(".py"):
        return set()
    try:
        a = _shape(ast.parse(old))
        b = _shape(ast.parse(new)) if new is not None else {}
    except (SyntaxError, ValueError, RecursionError):
        return set()
    gone = {n for n, s in a.items() if n not in b or (b[n].skipped and not s.skipped)}
    module = path[:-3].replace("/", ".")
    names = {f"{path}::{n}" for n in gone}
    for n in gone:
        dotted = n.replace("::", ".")
        parts = module.split(".")
        names |= {".".join([*parts[i:], dotted]) for i in range(len(parts))}
    return names


def changed_expectations(path: str, old: str | None, new: str | None) -> list[str]:
    """Tests that existed and whose body is different now: not wrong by itself, but a person should look at it."""
    if old is None or new is None or not path.endswith(".py"):
        return []
    try:
        a, b = _bodies(ast.parse(old)), _bodies(ast.parse(new))
    except (SyntaxError, ValueError, RecursionError):
        return []
    return [f"{path}: test {n} was changed" for n, body in a.items() if n in b and b[n] != body]


def _bodies(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in tree.body:
        for f, prefix in (
            [(node, "")] if not isinstance(node, ast.ClassDef) else [(x, f"{node.name}::") for x in node.body]
        ):
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name.startswith("test"):
                out[prefix + f.name] = ast.dump(f)
    return out
