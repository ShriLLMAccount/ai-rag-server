"""Checks on a proposed change, before a person sees it.

What can be decided by looking at the text is decided here, so that a person does not spend time on a change that cannot be
right: paths outside the agreed area, a file that no longer parses, a "rest of the file unchanged" comment, functions that
disappeared, limits. Errors go back to the model. Warnings do not stop a proposal, they are shown next to the diff.
"""

from __future__ import annotations

import ast
import builtins
import difflib
import fnmatch
import json
import re
import symtable
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.redaction import REDACTED, contains_secret, is_secret_path
from ..workspace import safefs
from ..workspace.patches import PatchError, apply_edits
from .repomap import _CODE, analyze, language_of, role_of
from .testing import changed_expectations, may_hide_tests, weakened

# A comment that stands for code: "... rest of the file unchanged ...", "// existing code here", "/* ... */".
_LEADER = re.compile(r"(?:#|//|/\*|<!--|--|;)")
_TAIL = r"(?: (?:is|are|stays?|remains?))?(?: (?:completely |exactly )?(?:unchanged|the same|the same as before|as before|as is|as it is|here|goes here|omitted|not shown|untouched))"
_REST = re.compile(
    rf"(?:the )?(?:rest|remainder)(?: of (?:the |this |your )?(?:existing |original |old )?(?:code|file|function|class|method|implementation|content|logic|module|body|script|test|page|section|document|template|configuration|config|settings?|styles?)s?)?(?P<tail>{_TAIL})?"
)
_OTHER = re.compile(
    rf"(?:the )?(?:existing|previous|other|unchanged|remaining|same|original|old) (?:code|content|function|method|import|test|line|field|logic|part|definition|implementation)s?(?P<tail>{_TAIL})?"
)
_JSON_WITH_COMMENTS = re.compile(r"(?:^|/)(?:[tj]sconfig[\w.-]*|devcontainer|\.eslintrc|\.babelrc)\.json$|(?:^|/)\.vscode/")


def stands_for_code(ln: str, *, prose: bool = False) -> bool:
    """Is this line a remark in place of code that was left out? ``prose``: a text file, where such a sentence is normal."""
    if len(ln) > 200:
        return False
    t = ln.strip()
    m = _LEADER.match(t)
    inner = (t[m.end() :] if m else t).strip().removesuffix("*/").removesuffix("-->").strip().lower()
    if not inner:
        return False
    core = inner.strip(".…[]() \t")
    dots = inner.strip("[]() \t").startswith(("...", "…")) or inner.strip("[]() \t").endswith(("...", "…"))
    core = " ".join(core.split())
    if not core:
        return dots and m is not None and not prose
    if prose and not (dots or t.startswith(("<!--", "["))):
        return False
    if r := _REST.fullmatch(core):
        return bool(dots or r["tail"] or " of " in core)
    r = _OTHER.fullmatch(core)
    return bool(r and (dots or r["tail"]))


IDENTICAL = "the proposed files are identical to the current ones; nothing would change"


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
        if any(matches(path.casefold(), p.casefold()) for p in self.protected):  # some disks do not tell the case apart
            return f"{path} is protected in this task and must not be changed"
        if self.allowed and not any(matches(path, p) for p in self.allowed):
            return f"{path} is outside the files this task may change ({', '.join(self.allowed[:6])})"
        return ""


def matches(path: str, pattern: str) -> bool:
    pattern = tidy_pattern(pattern)
    if not pattern:
        return False
    base = pattern.rstrip("/")
    if path == base or path.startswith(base + "/"):
        return True
    if not any(c in pattern for c in "*?["):
        return False
    forms = {base}
    for _ in range(min(6, base.count("**/"))):  # "**/" also stands for no directory at all
        forms |= {f[:i] + f[i + 3 :] for f in forms for i in range(len(f)) if f.startswith("**/", i) and f[:i][-1:] in ("", "/")}
    return any(fnmatch.fnmatchcase(path, f) or fnmatch.fnmatchcase(path, f + "/*") for f in forms if f)


def tidy_pattern(pattern: str) -> str:
    """The spelling that paths have in this application."""
    p = unicodedata.normalize("NFC", pattern.replace("\\", "/")).strip()
    parts = [c for c in p.split("/") if c not in ("", ".")]
    return "/".join(parts) + ("/" if parts and p.endswith("/") else "")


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
    told: bool = False,
    already: dict[str, tuple[int, int]] | None = None,
    used_by: Callable[[str, str], list[str]] = lambda path, name: [],
) -> Checked:
    """Work out the new text of every file and look for problems.

    ``current(path)`` gives a file's text, or ``None``; it raises ``PatchError`` for binary files. ``insist``: the model was
    told about dropped definitions and answered the same again, so a person decides. ``told``: the same for names that are
    not defined. ``already``: lines added and removed by
    earlier changes of this run, per file, for the limits. ``used_by(path, name)``: other files that use a definition.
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
            if c["action"] == "write" and c.get("edits") and before is not None and c["content"].count("\n") * 2 < before.count("\n"):
                c = {**c, "action": "edit"}  # the text is only the piece that changes, and the edits say where it belongs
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
                text = _without_numbers(path, c["content"], out)
                if before is not None and language_of(path) == "python":
                    text = _put_back(path, _unix(before), _without_marks(path, _unix(before), text, out), out)
                if c.get("guessed") and before is not None and changed_lines(before, text)[1] > max(5, before.count("\n") * 0.3):
                    out.errors.append(
                        f"{path}: the code block seems to be only a part of this file. Use an EDIT block for the lines to change, or a FILE"
                        " block with the complete text"
                    )
                    continue
                new[path] = text
        except PatchError as exc:
            out.errors.append(f"{path}: {exc.message}")
    for path, text in new.items():
        before = old[path]
        if text is not None and before is not None and "\r\n" in before:
            text = line_ends(before, text)
        if text == before or (
            text is not None and before is not None and _unix(text).rstrip() == _unix(before).rstrip()
        ):
            continue
        out.edits[path] = text
        _look(path, before, text, out, insist, told, lambda n, p=path: [f for f in used_by(p, n) if f not in new])
    if not out.edits and not out.errors:
        out.errors.append(IDENTICAL)
    _limits(old, out, bounds, already or {})
    for path in out.edits:
        if (
            expected_files
            and not any(matches(path, p) for p in expected_files)
            and role_of(path, language_of(path)) != "test"
        ):
            out.warn("outside_plan", f"{path} is not among the files named in the plan for this step")
    return out


MAX_ALIGN = 3_000_000  # about half a second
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


def _without_marks(path: str, before: str, text: str, out: Checked) -> str:
    """Some models put ``-`` and ``+`` in front of single lines of a file, as in a comparison. Taken as such only if the file is no Python with them
    and is Python without, and if every line marked ``-`` is in the file now."""
    lines = text.split("\n")
    if not any(ln[:1] in "+-" for ln in lines if ln) or not syntax_problem(path, text):
        return text
    had = {ln.strip() for ln in before.split("\n")}
    plain = "\n".join(ln[1:] if ln.startswith("+") else ln for ln in lines if not ln.startswith("-"))
    if any(ln[1:].strip() not in had for ln in lines if ln.startswith("-")) or syntax_problem(path, plain):
        return text
    out.warn("adjusted", f"{path}: the marks - and + in front of lines were read as removed and added")
    return plain


def _put_back(path: str, before: str, text: str, out: Checked) -> str:
    """A "complete file" that is only one or two of its definitions, and that uses names which only the rest of the file brings: then these
    definitions are meant. In every other case the text is left as it is, and what is missing in it is noticed later."""
    kinds = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    if "\r" in before or "\r" in text:  # Python counts lines in another way then
        return text
    try:
        old, new = ast.parse(before).body, ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text
    parts = {n.name: n for n in new if isinstance(n, kinds)}
    there = {n.name: n for n in old if isinstance(n, kinds)}
    names = [n.name for n in old if isinstance(n, kinds)]
    if not parts or len(parts) != len(new) or not parts.keys() < there.keys() or any(names.count(n) > 1 for n in parts):
        return text
    if not undefined(text) - undefined(before) or any(there[n].decorator_list and not parts[n].decorator_list for n in parts):
        return text
    lines, source = before.split("\n"), text.split("\n")
    for name in sorted(parts, key=lambda n: -there[n].lineno):
        (a, b), (x, y) = ((min([n.lineno, *(d.lineno for d in n.decorator_list)]) - 1, n.end_lineno) for n in (there[name], parts[name]))
        lines[a:b] = source[x:y]
    whole = "\n".join(lines)
    if syntax_problem(path, whole) or undefined(whole) - undefined(before):
        return text
    out.warn("adjusted", f"{path}: the answer contained only {', '.join(sorted(parts))}; the rest of the file stays as it is")
    return whole


def _unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def line_ends(before: str, text: str) -> str:
    """Give ``text`` the line ends of the file. In a file with both kinds, unchanged lines keep the one they have."""
    text = _unix(text)
    n = before.count("\r\n")
    usual = "\r\n" if n > before.count("\n") / 2 else "\n"
    if n == before.count("\n"):
        return text.replace("\n", usual)
    had = before.split("\n")
    a, b = [ln.removesuffix("\r") for ln in had], text.split("\n")
    ends = [usual] * len(b)
    for i, j, size in _equal_parts(a, b):
        for k in range(size):
            ends[j + k] = "\r\n" if had[i + k].endswith("\r") else "\n"
    return "".join(ln + end for ln, end in zip(b[:-1], ends, strict=False)) + b[-1]


def _equal_parts(a: list[str], b: list[str]) -> list[tuple[int, int, int]]:
    """Where two lists of lines agree: (place in a, place in b, number of lines)."""
    # Most changes are small and in one place; aligning thousands of equal lines around them takes seconds.
    n = min(len(a), len(b))
    start = next((i for i in range(n) if a[i] != b[i]), n)
    end = next((i for i in range(n - start) if a[-1 - i] != b[-1 - i]), n - start)
    out = [(0, 0, start), (len(a) - end, len(b) - end, end)]
    x, y = a[start : len(a) - end], b[start : len(b) - end]
    if x and y and _cost(x, y) <= MAX_ALIGN:
        found = difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks()
        out[1:1] = [(m.a + start, m.b + start, m.size) for m in found if m.size]
    return out


def _cost(a: list[str], b: list[str]) -> int:
    """How often two lines are the same: what aligning them takes grows with it."""
    x, y = Counter(a), Counter(b)
    return sum(n * y[ln] for ln, n in x.items()) + len(a) + len(b)


UNDEFINED = "Define or import what is missing, or correct the name"


def undefined(text: str) -> set[str]:
    """Names that a Python file uses although neither the file nor Python defines them. Nothing is executed."""
    try:
        top = symtable.symtable(text, "file", "exec")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()
    if re.search(r"\bimport[\s\\]*\*", text) and any(isinstance(n, ast.ImportFrom) and n.names[0].name == "*" for n in ast.walk(ast.parse(text))):
        return set()  # nobody knows what that brings
    known, used = set(dir(builtins)), set()
    tables = [top]
    while tables:
        t = tables.pop()
        tables += t.get_children()
        for s in t.get_symbols():
            if (t is top or s.is_declared_global()) and (s.is_assigned() or s.is_imported() or s.is_namespace()):
                known.add(s.get_name())
            if s.is_referenced() and (t is top or s.is_global()):
                used.add(s.get_name())
    return {n for n in used - known if not (n.startswith("__") and n.endswith("__"))}


def _look(path: str, before: str | None, text: str | None, out: Checked, insist: bool, told: bool, used_by: Callable[[str], list[str]]) -> None:
    lang = language_of(path)
    if text is None:
        out.warn("deletes", f"{path} is deleted")
    else:
        had = set((before or "").split("\n"))
        for i, ln in enumerate(text.split("\n"), 1):
            if ln not in had and stands_for_code(ln, prose=lang == "markdown" or path.endswith(".rst")):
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
        elif lang == "python" and (new := undefined(text)) and (unknown := sorted(new - undefined(before or ""))):
            what = f"{path} uses {', '.join(unknown[:6])} without defining or importing {'it' if len(unknown) == 1 else 'them'}"
            if told:
                out.warn("undefined", what)
            else:
                out.errors.append(f"{what}. {UNDEFINED}")
        if not problem and before is not None and role_of(path, lang) != "test":
            had_names = _definitions(path, before)
            lost = had_names - _definitions(path, text)
            if not lost and (gone := _shrunk(before, text)):
                if insist:
                    out.warn("removed", f"{path}: {gone}")
                else:
                    out.errors.append(
                        f"{path}: {gone}, so your version no longer contains most of it. Keep everything that is not part of the change; an"
                        ' EDIT block (in a tool call: action "edit") is safer for this file. If it has to go, propose the same again and explain it in SUMMARY'
                    )
            elif lost:
                names = ", ".join(sorted(lost)[:12])
                users = sorted({f for n in sorted(lost)[:12] for f in used_by(n)})
                needed = f", which {', '.join(users[:4])} still {'uses' if len(users) == 1 else 'use'}" if users else ""
                if insist or len(lost) * 4 < len(had_names) and len(lost) <= 2 and not users:
                    out.warn("removed", f"{path}: no longer defines {names}{needed}")
                else:
                    out.errors.append(
                        f"{path}: your version no longer contains {names}{needed}. Keep everything that is not part of the change; an EDIT block"
                        ' (in a tool call: action "edit") is safer for this file. If it has to go, propose the same again and explain it in SUMMARY'
                    )
        if contains_secret(text) and not (before and contains_secret(before)):
            out.warn("secret", f"{path}: contains something that looks like a password or key")
    for w in may_hide_tests(path, before, text):
        out.warn("weakened_test", w)
    if role_of(path, lang) == "test":
        for w in weakened(path, before, text):
            out.warn("weakened_test", w)
        for w in changed_expectations(path, before, text):
            out.warn("changed_test", w)


def _shrunk(before: str, text: str) -> str:
    """A long file that lost most of its lines, in words."""
    a, b = (sum(1 for ln in t.split("\n") if ln.strip()) for t in (before, text))
    return f"{a} lines became {b}" if a >= 30 and b * 5 < a * 2 else ""


def syntax_problem(path: str, text: str) -> str:
    lang = language_of(path)
    try:
        if lang == "python":
            ast.parse(text)
        elif lang == "json" and text.strip() and not _JSON_WITH_COMMENTS.search(path):
            json.loads(text)
        elif lang == "toml":
            tomllib.loads(text)
    except SyntaxError as exc:
        line = (exc.text or "").strip()
        return f"syntax error in line {exc.lineno}: {exc.msg}" + (f" at {line[:100]!r}" if line else "")
    except (ValueError, RecursionError, MemoryError) as exc:  # the parser reports far too deep nesting as MemoryError
        return f"not valid {lang.upper()}: {str(exc)[:200] or 'nested too deeply'}"
    return ""


def _definitions(path: str, text: str) -> set[str]:
    out: set[str] = set()
    if (lang := language_of(path)) != "python":
        return {s.qualname for s in analyze(path, text).symbols if s.kind in ("function", "class")} if lang in _CODE else out
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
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
    a, b = ([ln.removesuffix("\r") for ln in t.removesuffix("\n").split("\n")] if t else [] for t in (old or "", new or ""))
    same = sum(n for _, _, n in _equal_parts(a, b))  # texts that are too large to align count as changed between the ends
    return len(b) - same, len(a) - same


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
