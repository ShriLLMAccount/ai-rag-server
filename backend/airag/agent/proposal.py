"""Checks on a proposed change, before a person sees it.

What can be decided by looking at the text is decided here, so that a person does not spend time on a change that cannot be
right: paths outside the agreed area, a file that no longer parses, a "rest of the file unchanged" comment, functions that
disappeared, limits. Errors go back to the model. Warnings do not stop a proposal, they are shown next to the diff.
"""

from __future__ import annotations

import ast
import difflib
import fnmatch
import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.redaction import REDACTED, contains_secret, is_secret_path
from ..workspace import safefs
from ..workspace.patches import PatchError, apply_edits
from .repomap import language_of, role_of
from .testing import changed_expectations, weakened

_PLACEHOLDER = re.compile(
    r"^\s*(?:#|//|/\*|<!--|--|;)?\s*(?:\.\.\.|…|\[)?\s*(?:\(?(?:the\s+)?(?:rest|remainder)\s+(?:of\s+(?:the\s+)?(?:code|file|function|class|method|implementation|content)s?)?"
    r"\s*(?:is\s+|stays\s+|remains?\s+)?(?:unchanged|the same|as before|here|omitted|\.\.\.)|(?:existing|previous|other|unchanged|remaining)\s+(?:code|content|functions?|methods?|imports?|tests?|lines?)"
    r"(?:\s+(?:here|unchanged|remains?|stays?|goes here|as before|omitted|\.\.\.|…))?)\s*(?:\.\.\.|…|\]|\))*\s*(?:\*/|-->)?\s*$",
    re.I,
)


@dataclass
class Boundaries:
    """Where a run may change files. Patterns: a file, a directory ("src/") or a glob ("src/*.py")."""

    allowed: list[str] = field(default_factory=list)  # empty: everywhere
    protected: list[str] = field(default_factory=list)  # wins over ``allowed``
    max_files: int = 20
    max_changed_lines: int = 1500

    def problem(self, path: str) -> str:
        if is_secret_path(path):
            return f"{path} looks like a credential file; such files are never changed by an agent"
        if any(matches(path, p) for p in self.protected):
            return f"{path} is protected in this task and must not be changed"
        if self.allowed and not any(matches(path, p) for p in self.allowed):
            return f"{path} is outside the files this task may change ({', '.join(self.allowed[:6])})"
        return ""


def matches(path: str, pattern: str) -> bool:
    pattern = pattern.strip().removeprefix("./")
    if not pattern:
        return False
    base = pattern.rstrip("/")
    if path == base or path.startswith(base + "/"):
        return True
    return any(c in pattern for c in "*?[") and (
        fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path, pattern.rstrip("/") + "/*")
    )


@dataclass
class Checked:
    edits: dict[str, str | None] = field(default_factory=dict)  # complete new text, None = delete
    errors: list[str] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def warn(self, code: str, text: str) -> None:
        if {"code": code, "text": text} not in self.warnings:
            self.warnings.append({"code": code, "text": text})


def check(
    changes: list[dict[str, Any]],
    current: Callable[[str], str | None],
    bounds: Boundaries,
    *,
    expected_files: list[str] | None = None,
    insist: bool = False,
    already: dict[str, tuple[int, int]] | None = None,
) -> Checked:
    """Work out the new text of every file and look for problems.

    ``current(path)`` gives a file's text, or ``None``; it raises ``PatchError`` for binary files. ``insist``: the model was
    told about dropped definitions and answered the same again, so a person decides. ``already``: lines added and removed by
    earlier changes of this run, per file, for the limits.
    """
    out = Checked()
    old: dict[str, str | None] = {}
    new: dict[str, str | None] = {}
    for c in changes:
        try:
            path = safefs.normalize_rel(str(c["path"]).strip())
        except safefs.PathError as exc:
            out.errors.append(f"{str(c['path'])[:200]!r} is not a valid path: {exc}")
            continue
        if why := bounds.problem(path):
            out.errors.append(why)
            continue
        try:
            if path not in old:
                old[path] = new[path] = current(path)
            before = new[path]
            if c["action"] == "delete":
                if before is None:
                    out.errors.append(f"{path} does not exist, so it cannot be deleted")
                new[path] = None
            elif c["action"] == "edit":
                if before is None:
                    if any(f.strip() for f, _ in c["edits"]):
                        out.errors.append(f"{path} does not exist; create it with its complete text")
                        continue
                    before = ""
                text, notes = apply_edits(_unix(before), c["edits"])
                new[path] = text
                for n in notes:
                    out.warn("adjusted", f"{path}: {n}")
            else:
                if c.get("must_be_new") and old[path] is not None:
                    out.warn("replaced", f"{path} already existed and is replaced as a whole")
                new[path] = _without_numbers(path, c["content"], out)
        except PatchError as exc:
            out.errors.append(f"{path}: {exc.message}")
    for path, text in new.items():
        before = old[path]
        if (
            text is not None
            and before is not None
            and "\r\n" in before
            and before.count("\r\n") > before.count("\n") / 2
        ):
            text = _unix(text).replace("\n", "\r\n")  # keep the line ends of the file
        if text == before or (
            text is not None and before is not None and _unix(text).rstrip() == _unix(before).rstrip()
        ):
            continue
        out.edits[path] = text
        _look(path, before, text, out, insist)
    if not out.edits and not out.errors:
        out.errors.append("the proposed files are identical to the current ones; nothing would change")
    _limits(old, out, bounds, already or {})
    for path in out.edits:
        if (
            expected_files
            and not any(matches(path, p) for p in expected_files)
            and role_of(path, language_of(path)) != "test"
        ):
            out.warn("outside_plan", f"{path} is not among the files named in the plan for this step")
    return out


_NUMBERED = re.compile(r"^[ \t]*\d+(?:: ?|\| ?|$)", re.M)


def _without_numbers(path: str, text: str, out: Checked) -> str:
    """Some models number the lines of a file. Taken away only if the file is no Python with the numbers and is Python without."""
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) < 2 or language_of(path) != "python" or not all(_NUMBERED.match(ln) for ln in lines):
        return text
    plain = _NUMBERED.sub("", text)
    if not syntax_problem(path, text) or syntax_problem(path, plain):
        return text
    out.warn("adjusted", f"{path}: line numbers in front of the lines were removed")
    return plain


def _unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def _look(path: str, before: str | None, text: str | None, out: Checked, insist: bool) -> None:
    lang = language_of(path)
    if text is None:
        out.warn("deletes", f"{path} is deleted")
    else:
        for i, ln in enumerate(text.split("\n"), 1):
            if len(ln) < 200 and _PLACEHOLDER.match(ln) and (before is None or ln not in before):
                out.errors.append(
                    f"{path} line {i}: {ln.strip()[:80]!r} stands for code that is missing. Write the complete text, or use an EDIT block"
                    " that contains only the lines to change"
                )
                return
        if REDACTED in text and (before is None or REDACTED not in before):
            out.errors.append(
                f"{path}: contains {REDACTED!r}, which hides a value that you cannot see. Use an EDIT block that leaves that line alone"
            )
        if problem := syntax_problem(path, text):
            if before is not None and syntax_problem(path, before):
                out.warn("syntax", f"{path} could not be parsed before and still cannot: {problem}")
            else:
                out.errors.append(f"{path}: {problem}")
        elif lang == "python" and before is not None:
            lost = _definitions(before) - _definitions(text)
            if lost and role_of(path, lang) != "test":
                names = ", ".join(sorted(lost)[:12])
                if insist or len(lost) * 4 < len(_definitions(before)) and len(lost) <= 2:
                    out.warn("removed", f"{path}: no longer defines {names}")
                else:
                    out.errors.append(
                        f"{path}: your version no longer contains {names}. Keep everything that is not part of the change; an EDIT block is"
                        " safer for this file. If it has to go, propose the same again and explain it in SUMMARY"
                    )
        if contains_secret(text) and not (before and contains_secret(before)):
            out.warn("secret", f"{path}: contains something that looks like a password or key")
    if role_of(path, lang) == "test":
        for w in weakened(path, before, text):
            out.warn("weakened_test", w)
        for w in changed_expectations(path, before, text):
            out.warn("changed_test", w)


def syntax_problem(path: str, text: str) -> str:
    lang = language_of(path)
    try:
        if lang == "python":
            ast.parse(text)
        elif lang == "json" and text.strip():
            json.loads(text)
        elif lang == "toml":
            tomllib.loads(text)
    except SyntaxError as exc:
        line = (exc.text or "").strip()
        return f"syntax error in line {exc.lineno}: {exc.msg}" + (f" at {line[:100]!r}" if line else "")
    except (ValueError, RecursionError) as exc:
        return f"not valid {lang.upper()}: {str(exc)[:200]}"
    return ""


def _definitions(text: str) -> set[str]:
    out: set[str] = set()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return out
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            out.add(node.name)
            if isinstance(node, ast.ClassDef):
                out |= {
                    f"{node.name}.{x.name}"
                    for x in node.body
                    if isinstance(x, ast.FunctionDef | ast.AsyncFunctionDef)
                }
    return out


def changed_lines(old: str | None, new: str | None) -> tuple[int, int]:
    a, b = (old or "").splitlines(), (new or "").splitlines()
    # Most changes are small and in one place; aligning thousands of equal lines around them takes seconds.
    n = min(len(a), len(b))
    start = next((i for i in range(n) if a[i] != b[i]), n)
    end = next((i for i in range(n - start) if a[-1 - i] != b[-1 - i]), n - start)
    a, b = a[start : len(a) - end], b[start : len(b) - end]
    if len(a) * len(b) > 40_000_000:  # large files: count without aligning them
        x, y = set(a), set(b)
        return sum(1 for ln in b if ln not in x), sum(1 for ln in a if ln not in y)
    add = rem = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            add, rem = add + j2 - j1, rem + i2 - i1
    return add, rem


def _limits(
    old: dict[str, str | None], out: Checked, bounds: Boundaries, already: dict[str, tuple[int, int]]
) -> None:
    add = rem = 0
    for path, text in out.edits.items():
        a, r = changed_lines(old[path], text)
        add, rem = add + a, rem + r
    files = set(already) | set(out.edits)
    total = add + rem + sum(a + r for p, (a, r) in already.items())
    out.stats = {
        "files": len(out.edits),
        "added": add,
        "removed": rem,
        "total_files": len(files),
        "total_lines": total,
    }
    if len(files) > bounds.max_files:
        out.errors.append(
            f"with this change {len(files)} files would be modified; the limit of this task is {bounds.max_files}"
        )
    if total > bounds.max_changed_lines:
        out.errors.append(
            f"with this change {total} lines would be modified; the limit of this task is {bounds.max_changed_lines}"
        )
