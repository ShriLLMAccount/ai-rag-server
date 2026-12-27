"""Test commands and what their output proves.

A run is only called "passed" when the output shows it: exit code 0, at least one test executed, nothing cut off, and no test
that ran before the change is now missing or skipped. Where the output leaves that open (an unknown runner, tests that were
skipped without their names) the result says so and does not count as a verification. The output comes from code in the sandbox,
so it is evidence, not proof: a change that prints a fake summary is something the person who reads the diff has to notice.
"""

from __future__ import annotations

import ast
import configparser
import json
import re
import shlex
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from ..core.redaction import redact

MAX_IDS = 5000
# Every test by name, and one file that cannot be loaded keeps no other test from running (tests written before the change may
# import something that does not exist yet).
PYTEST_OPTIONS = "-v --tb=short -p no:cacheprovider --continue-on-collection-errors"
MAX_FAILURES = 40

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_PYTEST = re.compile(r"(?:^|[\s;&|/])(?:pytest|py\.test)\b|-m\s+pytest\b")
_UNITTEST = re.compile(r"-m\s+unittest\b")
_VERBOSE = re.compile(r" (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?=\s*(?:\(|\[|$))")
_SUMMARY = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)[ \t]+(\S.*)$", re.M)
_SUBTEST = re.compile(r"^SUBFAILED(?:\([^)\n]*\)|\[[^\]\n]*\])*[ \t]+(\S.*)$", re.M)
_TOTALS = re.compile(
    r"^=*[ \t]*((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?|reruns?|rerun|subtests passed|subtests? failed)(?:, )?)+) in [\d.]+s?.*$",
    re.M,
)
_COUNT = re.compile(r"(\d+) (passed|failed|error|skipped|xfailed|xpassed|deselected|subtests? failed)")
_NO_TESTS = re.compile(r"no tests ran|collected 0 items|Ran 0 tests|NO TESTS RAN", re.I)
_BLOCK = re.compile(r"^_{3,} (.+?) _{3,}$", re.M)
_E_LINE = re.compile(r"^E[ \t]{1,7}(\S.*)$", re.M)
_WHERE = re.compile(r"^(\S+?\.py):(\d+): ?(.*)$", re.M)
_UNIT_TOTAL = re.compile(r"^Ran (\d+) tests? in", re.M)
_UNIT_RESULT = re.compile(r"^(OK|FAILED|NO TESTS RAN)(?: \((.*)\))?[ \t]*$", re.M)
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
    """The form of a plain pytest call that also names every test, so that a missing or skipped test can be noticed.
    It is offered next to the command, never put in its place. Commands with other options stay as they are."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    known = {"-q", "-v", "-vv", "-ra", "-rA", "--continue-on-collection-errors"}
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
    return f"{shlex.join(keep)} {PYTEST_OPTIONS}"


def read(
    output: str, *, command: str, status: str, exit_code: int | None, truncated: bool = False, duration_s: float = 0.0
) -> Result:
    # What a program prints can contain secrets; everything that is kept of it comes from the text without them.
    text = redact(_ANSI.sub("", output).replace("\r\n", "\n").replace("\r", "\n"))[0]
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
    else:
        _others(text, r)
    if not r.failures and exit_code:
        r.failures.append(Failure("(no test named)", "", "", _excerpt(text[-4000:])))
    if r.runner and _NO_TESTS.search(text) and not r.passed:
        r.counts_known = True
    return r


def _pytest(text: str, totals: list[re.Match[str]], r: Result) -> None:
    if totals:
        r.counts_known = True
        for m in totals:  # one command can start pytest several times: every run counts, not only the last
            for n, what in _COUNT.findall(m.group(1)):
                name = {"error": "errors", "subtest failed": "failed", "subtests failed": "failed"}.get(what, what)
                if hasattr(r, name):
                    setattr(r, name, getattr(r, name) + int(n))
    state: dict[str, str] = {}
    for ln in text.splitlines():
        if "::" in ln and not ln.startswith((" ", *_STATUS)) and (m := _VERBOSE.search(ln)) and "::" in ln[: m.start()]:
            state[ln[: m.start()].strip()] = m.group(1)
    messages: dict[str, str] = {}
    for m in _SUMMARY.finditer(text):
        test, message = _name_and_message(m.group(2))
        if m.group(1) == "SKIPPED" and re.match(r"\[\d+\]", test):
            continue  # "SKIPPED [1] file:line: reason" names no test
        if "::" in test or m.group(1) in ("ERROR", "FAILED"):
            state[test] = m.group(1)
            messages[test] = message
    for m in _SUBTEST.finditer(text):  # the test around it is reported as passed
        test, message = _name_and_message(m.group(1))
        state[test], messages[test] = "FAILED", message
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
        titles = (short, short.split("[")[0], f"ERROR collecting {test}", f"ERROR at setup of {short}")
        body = next((b for t in titles if (b := _block_of(blocks.get(t), test.split("::")[0]))), "")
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


def _name_and_message(rest: str) -> tuple[str, str]:
    """``tests/a.py::test_x[a - b] - AssertionError: …`` → its two parts; a parameter can contain the separator."""
    rest = rest.strip()
    start = rest.find("[")
    if 0 <= start < (rest.find(" - ") if " - " in rest else len(rest)) and "::" in rest[:start]:
        end = rest.find("] - ", start)
        if end >= 0:
            return rest[: end + 1], rest[end + 4 :].strip()
        if rest.endswith("]"):
            return rest, ""
    name, _, message = rest.partition(" - ")
    return name.strip(), message.strip()


def _block_of(found: list[str] | None, path: str) -> str:
    """Tests in different files can have the same name; the block that names the file is the right one."""
    if not found:
        return ""
    at = next((i for i, b in enumerate(found) if any(m.group(1).endswith(path) for m in _WHERE.finditer(b))), 0)
    return found.pop(at) if len(found) > 1 else found[0]


def _failure_blocks(text: str) -> dict[str, list[str]]:
    marks = list(_BLOCK.finditer(text))
    out: dict[str, list[str]] = {}
    for i, m in enumerate(marks[:500]):
        stop = marks[i + 1].start() if i + 1 < len(marks) else text.find("\n===", m.end())
        out.setdefault(m.group(1).strip(), []).append(text[m.end() : stop if stop > 0 else len(text)].strip("\n"))
    return out


def _excerpt(body: str, limit: int = 1800) -> str:
    body = body.strip("\n")
    if len(body) <= limit:
        return body
    return f"{body[: limit // 3]}\n[... {len(body) - limit} characters left out ...]\n{body[-limit * 2 // 3 :]}"


def _unittest(text: str, r: Result) -> None:
    ends = _UNIT_RESULT.finditer(text)
    result = next(ends, None)
    for total in _UNIT_TOTAL.finditer(text):  # one command can start several runs: all of them count
        while result is not None and result.start() < total.end():
            result = next(ends, None)
        if result is None:
            r.counts_known = False
            break
        r.counts_known = True
        extra = {
            k: int(v)
            for k, v in re.findall(
                r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)", result.group(2) or ""
            )
        }
        failed = extra.get("failures", 0) + extra.get("unexpected successes", 0)
        other = [extra.get(k, 0) for k in ("errors", "skipped", "expected failures")]
        r.failed, r.errors = r.failed + failed, r.errors + other[0]
        r.skipped, r.xfailed = r.skipped + other[1], r.xfailed + other[2]
        r.passed += max(0, int(total.group(1)) - failed - sum(other))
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


_GO_TEST = re.compile(r"^[ \t]*--- (PASS|FAIL|SKIP): (\S+)", re.M)
_NUMBERS = (  # runner, a line with numbers, what they are
    ("cargo", re.compile(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored", re.M), "pfs"),
    ("jest", re.compile(r"^Tests:[ \t]+(?:(\d+) failed, )?(?:(\d+) skipped, )?(?:\d+ todo, )?(?:(\d+) passed, )?\d+ total", re.M), "fsp"),
    ("vitest", re.compile(r"^[ \t]*Tests[ \t]+(?:(\d+) failed(?: \| )?)?(?:(\d+) passed)?(?: \| (\d+) skipped)?[ \t]+\(\d+\)", re.M), "fps"),
    ("mocha", re.compile(r"^[ \t]*(\d+) (?:passing)\b(?:[^\n]*\n[ \t]*(\d+) pending)?(?:[^\n]*\n[ \t]*(\d+) failing)?", re.M), "psf"),
    ("ctest", re.compile(r"^\d+% tests passed, (\d+) tests? failed out of (\d+)", re.M), "ft"),
    ("maven", re.compile(r"^(?:\[\w+\][ \t]+)?Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)[ \t]*$", re.M), "tfes"),
)
_NODE = re.compile(r"^(?:#|ℹ) (pass|fail|cancelled|skipped|todo) (\d+)[ \t]*$", re.M)


def _others(text: str, r: Result) -> None:
    """The numbers that other runners print at the end. Without them the result stays "exit code only"."""
    names = {"PASS": "PASSED", "FAIL": "FAILED", "SKIP": "SKIPPED"}
    if re.search(r"^(?:ok|FAIL|\?)[ \t]+\S+", text, re.M) and re.search(r"\bgo test\b", r.command) or _GO_TEST.search(text):
        r.runner = "go"
        state = {m.group(2): names[m.group(1)] for m in _GO_TEST.finditer(text)}
        _ids(state, r)
        r.passed, r.failed, r.skipped = len(r.passed_ids), len(r.failed_ids), len(r.skipped_ids)
        # Without -v only packages are listed: whether there are tests can be told, but not how many.
        r.counts_known = bool(state) or not re.search(r"^ok[ \t](?!.*\[no tests to run\])", text, re.M)
        return
    for name, rx, what in _NUMBERS:
        found = list(rx.finditer(text))
        if not found:
            continue
        r.runner, r.counts_known, total = name, True, 0
        for m in found if name == "cargo" else found[-1:]:
            for kind, n in zip(what, m.groups(), strict=True):
                n = int(n or 0)
                total += n if kind == "t" else 0
                r.passed += n if kind == "p" else 0
                r.failed += n if kind == "f" else 0
                r.errors += n if kind == "e" else 0
                r.skipped += n if kind == "s" else 0
        r.passed = r.passed or max(0, total - r.failed - r.errors - r.skipped)
        return
    if node := dict(_NODE.findall(text)):
        if "pass" in node and "fail" in node:
            r.runner, r.counts_known = "node", True
            r.passed, r.failed = int(node["pass"]), int(node["fail"]) + int(node.get("cancelled", 0))
            r.skipped = int(node.get("skipped", 0)) + int(node.get("todo", 0))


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
    unsure: list[str] = field(default_factory=list)  # nothing failed, but this keeps the result from proving anything
    strict: bool = False  # judged as the last run: failures from before the change count as well
    compared: bool = False  # with a run before the change, by the names of the tests or by their number
    now_right: int = 0  # tests that failed before and pass now
    nothing: bool = False  # there is no test, and there was none before the change: that shows nothing, but nothing failed either

    @property
    def proven(self) -> bool:
        return self.passed and self.strict and not self.unsure


def _empty(r: Result) -> bool:
    return r.counts_known and r.exit_code in (0, 5) and not r.collection_error and not (r.passed or r.failed or r.errors or r.skipped or r.xfailed or r.failed_ids)


def judge(
    now: Result,
    before: Result | None,
    *,
    removed_tests: set[str] | None = None,
    last: bool = True,
    changed_tests: set[str] | None = None,
) -> Verdict:
    """Does this execution show that the change works?

    ``before``: the same command before any change, if it was run. ``last`` = False (an intermediate step): failures that
    existed before are only noted. ``removed_tests``: tests whose removal a person has approved. ``changed_tests``: test files
    and test settings that this run changed.
    """
    v = Verdict(False, strict=last)
    add_v = " (add -v to the command)" if now.runner in ("pytest", "unittest") else ""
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
        unread = {t for t in bad if t.endswith(".py")}  # test files that could not be loaded: nobody knows what is in them
        v.still_failing = sorted(t for t in now.failed_ids if t in bad or t.split("::")[0] in unread)
        v.fixed = sorted(bad & set(now.passed_ids))
        named = (
            now.counts_known and len(before.passed_ids) >= before.passed and len(now.passed_ids) >= now.passed
        )
        if named:
            v.compared, v.now_right = True, len(v.fixed)
            v.lost = sorted(t for t in ok - seen if t.split("[")[0] not in (removed_tests or set()))
            v.new = len(seen - ok - bad)
        elif before.counts_known and now.counts_known and now.passed + now.failed < before.passed + before.failed:
            v.reasons.append(
                f"fewer tests ran than before ({now.passed + now.failed} instead of {before.passed + before.failed})"
            )
        elif changed_tests:
            v.unsure.append(
                "tests were changed and the output does not name the tests, so a missing one would not be noticed"
                + add_v
            )
        else:
            v.notes.append("the output does not name the tests, so a missing one would not be noticed")
        if not named and before.counts_known and now.counts_known and not before.collection_error and not now.failed + now.errors:
            v.compared, v.now_right = True, before.failed + before.errors
            v.new = max(0, now.passed + now.skipped - before.passed - before.skipped - v.now_right)
    known_failures = bool(v.still_failing) and set(now.failed_ids) == set(v.still_failing)
    # In the middle of the work: a test file that could not be loaded before cannot be loaded yet, because a later step adds what it needs.
    waiting = now.collection_error and known_failures and not last and before is not None and before.collection_error
    if waiting and not now.passed and not now.failed:  # the runner stopped there
        v.unsure.append("no test ran, because a test file needs something that a later step adds")
        v.lost = []
    if v.lost:
        v.reasons.append(f"{len(v.lost)} test(s) that passed before did not run: {', '.join(v.lost[:5])}")
    if now.collection_error and not waiting:
        v.reasons.append("test files could not be loaded")
    if now.failed or now.errors or now.exit_code != 0:
        if known_failures and not last and (waiting or not now.collection_error):
            v.notes.append(f"{len(v.still_failing)} test(s) failed before the change as well")
        elif not v.reasons or not now.collection_error:
            n = now.failed + now.errors
            v.reasons.append(f"{n} test(s) failed" if n else f"exit code {now.exit_code}")
    elif now.failed_ids:  # the numbers say otherwise, but the output names a failure
        v.reasons.append(f"{len(now.failed_ids)} test(s) failed: {', '.join(now.failed_ids[:5])}")
    if now.counts_known and not now.passed and not waiting:
        v.reasons.append("no test passed" if now.failed or now.errors or now.skipped else "no tests were found")
        v.nothing = _empty(now) and before is not None and _empty(before) and not removed_tests
    if not now.counts_known:
        v.unsure.append(
            "the output does not say how many tests ran; only the exit code is known"
            if now.runner
            else "the output of this command is not understood as a test run; only the exit code is known"
        )
    more = now.skipped - (before.skipped if before else 0)
    if more > 0:
        if len(now.skipped_ids) < now.skipped:
            v.unsure.append(f"{more} test(s) were skipped, and the output does not say which{add_v}")
        elif ours := [t for t in now.skipped_ids if in_files(t, changed_tests or set())]:
            v.unsure.append(f"{len(ours)} test(s) in files that were changed are skipped: {', '.join(ours[:5])}")
        else:
            v.notes.append(f"{now.skipped} test(s) were skipped")
    v.passed = not v.reasons
    return v


def in_files(test: str, files: set[str]) -> bool:
    if (path := test.split("::")[0]) in files:
        return True
    return "::" not in test and any(f".{test}".find(f".{PurePosixPath(f).stem}.") >= 0 for f in files if f.endswith(".py")) and path != ""


def with_new_tests(before: Result | None, again: Result, files: set[str]) -> Result:
    """The run before any change, completed by a second one in which new test ``files`` took part. If the second run could not
    load a file and stopped, what the first one showed about the tests of the project stays."""
    if before is None or before.command != again.command or not before.counts_known:
        return again

    def new(ids: list[str]) -> list[str]:
        return [i for i in ids if in_files(i, files)]

    r = without_files(before, files)  # what an earlier version of these files showed says nothing about this one
    r.passed_ids += new(again.passed_ids)
    r.failed_ids += new(again.failed_ids)
    r.skipped_ids += new(again.skipped_ids)
    r.passed, r.skipped = r.passed + len(new(again.passed_ids)), r.skipped + len(new(again.skipped_ids))
    unread = [i for i in new(again.failed_ids) if i.endswith(".py")]
    r.errors, r.failed = r.errors + len(unread), r.failed + len(new(again.failed_ids)) - len(unread)
    r.collection_error = again.collection_error
    r.failures += [f for f in again.failures if in_files(f.test, files)]
    r.exit_code = again.exit_code
    return r


def without_files(result: Result, files: set[str]) -> Result:
    """The same run as if these test files had not been there."""
    return without(result, lambda i: in_files(i, files))


def without(result: Result, drop: Callable[[str], bool]) -> Result:
    """The same run as if some of its tests had not been there."""
    r = Result.from_dict(result.to_dict())
    assert r is not None
    if not r.counts_known:
        return r
    passed, failed, skipped = ([i for i in ids if drop(i)] for ids in (r.passed_ids, r.failed_ids, r.skipped_ids))
    unread = [i for i in failed if i.endswith(".py")]
    r.passed, r.skipped = max(r.passed - len(passed), 0), max(r.skipped - len(skipped), 0)
    r.errors, r.failed = max(r.errors - len(unread), 0), max(r.failed - (len(failed) - len(unread)), 0)
    r.passed_ids, r.failed_ids, r.skipped_ids = ([i for i in ids if not drop(i)] for ids in (r.passed_ids, r.failed_ids, r.skipped_ids))
    r.failures = [f for f in r.failures if not drop(f.test)]
    if unread and not r.errors:
        r.collection_error = False
    if (passed or failed or skipped) and r.exit_code == 1 and not (r.failed or r.errors or r.failed_ids):
        r.exit_code = 0 if r.passed or r.skipped or r.xfailed else 5
    return r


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
    have = set(paths)
    if "manage.py" in have and "django" in read_text("manage.py").lower():
        return "python manage.py test -v 2"
    tests = [p for p in paths if re.search(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$", p)]
    if tests:
        text = "\n".join(read_text(p) for p in tests[:20])
        dirs = {p.rpartition("/")[0] for p in tests}
        if (
            "import unittest" in text
            and "pytest" not in text
            and not re.search(r"^def test_", text, re.M)
            and all(p.rsplit("/", 1)[-1].startswith("test") for p in tests)
        ):
            # Discovery only enters packages. One directory is named; several have to be packages below a common one.
            top = min(dirs, key=len)
            if len(dirs) == 1 or all(
                f"{'/'.join(d.split('/')[:n])}/__init__.py" in have
                for d in dirs - {top}
                for n in range(top.count("/") + 2 if top else 1, d.count("/") + 2)
            ):
                return "python -m unittest discover -v" + (f" -s {shlex.quote(top)}" if top else "")
        return f"python -m pytest {PYTEST_OPTIONS}"
    for p in sorted((p for p in paths if p.rsplit("/", 1)[-1] == "package.json" and p.count("/") < 3), key=lambda p: p.count("/")):
        if (script := _npm_test(read_text(p))) and "no test specified" not in script:
            return "npm test" if p == "package.json" else f"npm --prefix {shlex.quote(p.rpartition('/')[0])} test"
    if "go.mod" in have:
        return "go test -v ./..." if any(p.endswith("_test.go") for p in paths) else ""
    if "Cargo.toml" in have:
        return "cargo test" if any(p.endswith(".rs") and "#[test]" in read_text(p) for p in paths[:400]) else ""
    if "Makefile" in have and re.search(r"^test\s*:", read_text("Makefile"), re.M):
        return "make test"
    return ""


def _npm_test(text: str) -> str:
    try:
        script = json.loads(text)["scripts"]["test"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return ""
    return script if isinstance(script, str) else ""


# ---- were tests weakened? ------------------------------------------------------------------------------------------
_SKIP = re.compile(r"\b(?:skip|skipif|skipIf|skipUnless|xfail|expectedFailure|skipTest|importorskip)\b")


@dataclass
class TestShape:
    asserts: int = 0
    skipped: bool = False
    trivial: bool = False


def _shape(tree: ast.Module) -> dict[str, TestShape]:
    out: dict[str, TestShape] = {}

    # test_a.__test__ = False: pytest then leaves this test out
    unwanted = {
        t.value.id
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and not node.value.value
        for t in node.targets
        if isinstance(t, ast.Attribute) and t.attr == "__test__" and isinstance(t.value, ast.Name)
    }

    def off(body: list[ast.stmt]) -> bool:
        """pytestmark = pytest.mark.skip, a skip() outside of a test, __test__ = False: these switch off everything around them."""
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            if isinstance(node, ast.If | ast.Try | ast.With):
                if off([x for x in ast.iter_child_nodes(node) if isinstance(x, ast.stmt)]):
                    return True
                continue
            if isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
                names = {
                    t.id for t in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(t, ast.Name)
                }
                value = ast.unparse(node.value) if node.value else ""
                if "pytestmark" in names and _SKIP.search(value) or "__test__" in names and value in ("False", "0", "None"):
                    return True
                if re.search(r"\b(?:skip|importorskip)\(", value):
                    return True
            elif isinstance(node, ast.Expr | ast.Raise) and re.search(r"\b(?:skip|importorskip|SkipTest|exit)\(", ast.unparse(node)):
                return True
        return False

    def visit(body: list[ast.stmt], prefix: str, skipped: bool) -> None:
        skipped = skipped or off(body)
        for node in body:
            marks = any(_SKIP.search(ast.unparse(d)) for d in getattr(node, "decorator_list", [])) or (
                not prefix and getattr(node, "name", "") in unwanted
            )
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
    """How a change makes an existing test file check less. Empty if it does not, or if it cannot be told."""
    if old is None:
        return []
    if not path.endswith(".py"):
        return _fewer(path, old, new)
    try:
        a = _shape(ast.parse(old))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    if new is None:
        return [f"{path}: deletes {len(a)} test(s)"] if a else []
    try:
        b = _shape(ast.parse(new))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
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


# For other languages only the numbers are compared: tests, checks, and marks that switch tests off.
_JS = (
    r"\b(?:it|test)(?:\.\w+)*[ \t]*\([ \t]*['\"`]",
    r"\bexpect[ \t]*\(|\bassert\b[ \t]*[.(]",
    r"\b(?:it|test|describe)\.(?:skip|todo|only)\b|\b(?:xit|xtest|xdescribe|fit|fdescribe)[ \t]*\(",
)
_MARKS = {
    "js": _JS,
    "go": (r"^func Test\w*\(", r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\b|\b(?:assert|require)\.", r"\bt\.Skip"),
    "rs": (r"#\[(?:\w+::)?test\b", r"\bassert\w*!", r"#\[ignore"),
    "java": (r"@(?:Test|ParameterizedTest)\b", r"\bassert\w*[ \t]*\(", r"@(?:Disabled|Ignore)\b"),
}


def _fewer(path: str, old: str, new: str | None) -> list[str]:
    ext = path.rsplit(".", 1)[-1].lower()
    marks = _MARKS.get("js" if ext in ("js", "mjs", "cjs", "jsx", "ts", "mts", "cts", "tsx") else ext)
    if marks is None:
        return []
    a, b = ([len(re.findall(m, t, re.M)) for m in marks] for t in (old, new or ""))
    if new is None:
        return [f"{path}: deletes {a[0]} test(s)"] if a[0] else []
    out = []
    if b[2] > a[2]:
        out.append(f"{path}: switches off tests (skip, only or similar)")
    if b[0] < a[0]:
        out.append(f"{path}: contains {b[0]} test(s) instead of {a[0]}")
    if b[1] < a[1]:
        out.append(f"{path}: checks less ({b[1]} instead of {a[1]} assertions)")
    return out


_HOOKS = re.compile(
    r"\b(collect_ignore(?:_glob)?|pytest_ignore_collect|pytest_collection_modifyitems|pytest_collection_finish|pytest_runtest_\w+|"
    r"pytest_pyfunc_call|pytest_sessionfinish|pytest\.(?:skip|exit)|os\._exit|sys\.exit)\b"
)
_OPTIONS = ("addopts", "testpaths", "python_files", "python_classes", "python_functions", "norecursedirs")


def may_hide_tests(path: str, old: str | None, new: str | None) -> list[str]:
    """Changes to the set-up of the tests that decide which tests run at all."""
    name = path.rsplit("/", 1)[-1]
    if name == "conftest.py":
        a, b = ({m: t.count(m) for m in _HOOKS.findall(t)} for t in (old or "", new or ""))
        return [f"{path}: {m} can keep tests from running" for m in sorted(b) if b[m] > a.get(m, 0)]
    if name in ("pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml"):
        a, b = _pytest_options(name, old or ""), _pytest_options(name, new or "")
        return [
            f"{path}: changes {k}, which decides which tests run ({str(b.get(k, 'removed'))[:100]})"
            for k in _OPTIONS
            if a.get(k) != b.get(k)
        ]
    if name == "package.json" and (was := _npm_test(old or "")) and was != _npm_test(new or ""):
        return [f"{path}: changes the command that runs the tests ({_npm_test(new or '')[:100] or 'removed'})"]
    return []


def _pytest_options(name: str, text: str) -> dict[str, Any]:
    try:
        if name == "pyproject.toml":
            tool = tomllib.loads(text).get("tool", {}).get("pytest", {})
            return {**tool, **tool.get("ini_options", {})}
        ini = configparser.ConfigParser(interpolation=None, strict=False)
        ini.read_string(text)
    except (ValueError, configparser.Error, RecursionError, AttributeError, TypeError):
        return {}
    return {k: v for s in ("pytest", "tool:pytest") if ini.has_section(s) for k, v in ini.items(s)}


def dropped_tests(path: str, old: str | None, new: str | None) -> set[str]:
    """Names, as runners print them, of tests that a change removes or skips. A person approved that change."""
    if old is None or not path.endswith(".py"):
        return set()
    try:
        a = _shape(ast.parse(old))
        b = _shape(ast.parse(new)) if new is not None else {}
    except (SyntaxError, ValueError, RecursionError, MemoryError):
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
    except (SyntaxError, ValueError, RecursionError, MemoryError):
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
