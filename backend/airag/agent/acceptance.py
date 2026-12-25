"""Tests that are written from the task before anything is changed, and what can be said about a test without running it.

The author of these tests gets the task and the present code in a request of its own, never a plan or a change. So an agreement
between test and change says more than a test written after looking at the change. A test names its requirement: ``test_r2_…``
checks R2. What is looked up here decides whether a proposal is shown to a person at all; it never declares a test right.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .testing import _shape

PREFIX = "test_acceptance_"
_NAME = re.compile(r"^test((?:_r\d{1,3})+)(?=_|$)", re.I)
_LITERAL = re.compile(r"`([^`\n]{1,80})`|\"([^\"\n]{1,80})\"|“([^”\n]{1,80})”")
_NUMBER = re.compile(r"(?<![\w.,/-])-?\d+(?:[.,]\d+)?(?![\w/]|[.,]\d|-\w)")
_RAISED = re.compile(r"\b[A-Z]\w*(?:Error|Exception|Warning)\b")
_IDENT = re.compile(r"[A-Za-z_]\w*")
_COMMON_NAMES = {"None", "True", "False", "int", "str", "float", "bool", "list", "dict", "tuple", "set", "bytes"}


def keys_of(test: str) -> list[str]:
    """Requirements that a test names: ``tests/a.py::T::test_r2_r3_limits[1]`` → R2, R3."""
    name = re.split(r"::|\.", test.split("[")[0])[-1]
    m = _NAME.match(name)
    return [f"R{int(n)}" for n in re.findall(r"\d+", m.group(1))] if m else []


def file_name(title: str, paths: list[str], roles: dict[str, str]) -> str:
    """A new file next to the project's tests, so that the project's own command finds it."""
    there = [p for p, r in roles.items() if r == "test" and re.match(r"test_[^/]*\.py$|[^/]*_test\.py$", p.rsplit("/", 1)[-1])]
    folders = [p.rpartition("/")[0] for p in there]
    folder = max(sorted(set(folders), key=len), key=folders.count) if folders else "tests"
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 2 and w not in ("the", "and", "for", "with", "that", "please")][:3]
    stem = PREFIX + ("_".join(words) or "task")
    name, n = f"{folder}/{stem}.py".lstrip("/"), 2
    while name in paths:
        name, n = f"{folder}/{stem}_{n}.py".lstrip("/"), n + 1
    return name


def _never_deep(instead: Callable[..., Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """An expression that is nested a thousand times can be read, but not worked on. ``instead`` gets the same arguments."""

    def around(f: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(f)
        def g(*args: Any, **kw: Any) -> Any:
            try:
                return f(*args, **kw)
            except (RecursionError, MemoryError):
                return instead(*args, **kw)

        return g

    return around


@dataclass
class Written:
    """One test function, read from its text. ``sha256`` stands for the test with everything that it uses in its file: helpers, constants,
    fixtures, imports. A test whose helper no longer checks anything is another test."""

    name: str  # Class::name for methods
    keys: list[str]
    line: int
    source: str
    sha256: str
    asserts: int
    values: list[str] = field(default_factory=list)  # expected values that the task does not contain

    def info(self) -> dict[str, Any]:
        return {"line": self.line, "asserts": self.asserts, "own_values": self.values[:10]}


def read_tests(text: str, task: str = "") -> list[Written]:
    """Raises ``SyntaxError``. ``task``: expected values that do not occur in it are listed; a person should work them out again."""
    tree = ast.parse(text)
    checks, ids = _checks(tree), _identities(tree)
    lines = text.split("\n")
    out = []
    for node in tree.body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        for f, prefix in group:
            if not isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) or not f.name.startswith("test"):
                continue
            first = min([f.lineno, *(d.lineno for d in f.decorator_list)])
            source = "\n".join(lines[first - 1 : f.end_lineno])
            out.append(
                Written(
                    prefix + f.name,
                    keys_of(f.name),
                    first,
                    source,
                    ids[prefix + f.name],
                    checks[prefix + f.name],
                    _own_values(f, task) if task else [],
                )
            )
    return out


def _tests(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, ast.ClassDef | None]]:
    out: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, ast.ClassDef | None]] = []
    for node in tree.body:
        cls = node if isinstance(node, ast.ClassDef) else None
        for f in cls.body if cls else [node]:
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name.startswith("test"):
                out.append((f"{cls.name}::{f.name}" if cls else f.name, f, cls))
    return out


def _real(node: ast.AST) -> int:
    """Assertions that can fail. ``assert (a == b, "text")`` cannot, and neither can ``assert True`` or ``assert x == x``."""
    n = 0
    for x in ast.walk(node):
        if isinstance(x, ast.Assert):
            t = x.test
            same = isinstance(t, ast.Compare) and all(ast.dump(c) == ast.dump(t.left) for c in t.comparators)
            n += not (isinstance(t, ast.Constant | ast.JoinedStr | ast.Lambda) or isinstance(t, ast.Tuple) and t.elts or same or not any(isinstance(y, ast.Name | ast.Call | ast.Attribute) for y in ast.walk(t)))
        elif isinstance(x, ast.Raise) and x.exc is not None and "AssertionError" in ast.unparse(x.exc):
            n += 1
        elif isinstance(x, ast.Call) and re.search(r"(?:^|\.)(?:assert\w*|raises|warns)$", ast.unparse(x.func)):
            n += not x.args or not all(isinstance(a, ast.Constant) for a in x.args)
    return n


def _checks(tree: ast.Module) -> dict[str, int]:
    """How many assertions a test makes, also through helpers in its file. None if it is never really executed."""
    helpers = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and not n.name.startswith("test")}
    out = {}
    for name, f, cls in _tests(tree):
        bases = " ".join(ast.unparse(b) for b in cls.bases) if cls else ""
        if isinstance(f, ast.AsyncFunctionDef) and "TestCase" in bases and "IsolatedAsyncio" not in bases:
            out[name] = 0  # unittest calls it and nobody awaits the result
            continue
        todo, seen, n = [f], {f.name}, 0
        while todo:
            node = todo.pop()
            n += _real(node)
            for called in {(x.func.id if isinstance(x.func, ast.Name) else x.func.attr) for x in ast.walk(node) if isinstance(x, ast.Call) and isinstance(x.func, ast.Name | ast.Attribute)}:
                if called in helpers and called not in seen:
                    seen.add(called)
                    todo.append(helpers[called])
        out[name] = n
    return out


def _bound(node: ast.stmt) -> list[str]:
    """Names that a statement at the top of a file defines."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.Import | ast.ImportFrom):
        return [(a.asname or a.name).split(".")[0] for a in node.names]
    if isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
        return [x.id for t in (node.targets if isinstance(node, ast.Assign) else [node.target]) for x in ast.walk(t) if isinstance(x, ast.Name)]
    return []


def _used(node: ast.AST) -> set[str]:
    """Names that a piece of code may refer to: also the parameters of a test (its fixtures) and names in strings (``usefixtures``)."""
    out = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Name):
            out.add(x.id)
        elif isinstance(x, ast.arg):
            out.add(x.arg)
        elif isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.isidentifier():
            out.add(x.value)
    return out


_AROUND = ("pytestmark", "__test__", "setup_module", "teardown_module", "setup_function", "teardown_function", "setUpModule", "tearDownModule", "load_tests", "pytest_generate_tests")


def _identities(tree: ast.Module) -> dict[str, str]:
    where: dict[str, list[ast.stmt]] = {}
    around = []  # what has an effect on every test
    for node in tree.body:
        names = _bound(node)
        for n in names:
            where.setdefault(n, []).append(node)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if not names or set(names) & set(_AROUND) or "autouse" in " ".join(ast.unparse(d) for d in getattr(node, "decorator_list", [])):
            around.append(node)
        elif isinstance(node, ast.Assign) and any(not isinstance(t, ast.Name | ast.Tuple | ast.List) for t in node.targets):  # module.x = ...
            around.append(node)

    def text(node: ast.AST, wanted: set[str]) -> str:
        if isinstance(node, ast.Import | ast.ImportFrom):  # only the names that are used: another import more changes nothing
            head = f"from {'.' * node.level}{node.module} " if isinstance(node, ast.ImportFrom) else ""
            return "\n".join(f"{head}import {a.name} as {a.asname or a.name}" for a in node.names if (a.asname or a.name).split(".")[0] in wanted)
        if isinstance(node, ast.ClassDef):  # without its tests: they are compared one by one
            rest = [x for x in node.body if not (isinstance(x, ast.FunctionDef | ast.AsyncFunctionDef) and x.name.startswith("test"))]
            return ast.dump(ast.ClassDef(node.name, node.bases, node.keywords, rest, node.decorator_list))
        return ast.dump(node)

    out = {}
    for name, f, cls in _tests(tree):
        parts, seen = [ast.dump(f)], {f.name}
        todo: list[ast.AST] = [f, *around]
        if cls is not None:
            shell = ast.ClassDef(cls.name, cls.bases, cls.keywords, [x for x in cls.body if not (isinstance(x, ast.FunctionDef | ast.AsyncFunctionDef) and x.name.startswith("test"))], cls.decorator_list)
            parts.append(ast.dump(shell))
            seen.add(cls.name)
            todo.append(shell)
        parts += [text(x, set()) for x in around if not isinstance(x, ast.Import | ast.ImportFrom)]
        while todo:
            for n in sorted(_used(todo.pop()) - seen):
                seen.add(n)
                for node in where.get(n, []):
                    if node is not f:
                        parts.append(text(node, {n}))
                        if not isinstance(node, ast.Import | ast.ImportFrom):
                            todo.append(node)
        out[name] = hashlib.sha256("\n".join([parts[0], *sorted(parts[1:])]).encode()).hexdigest()
    return out


@_never_deep(lambda *a, **kw: {})
def missing(text: str, defined: Callable[[str], set[str] | None], project: Callable[[str], bool]) -> dict[str, list[str]]:
    """For each test the names of the project that it needs and that do not exist (before the change). Such a test cannot pass without the
    change, even if its whole file could not be loaded."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return {}
    gone = _gone(tree, defined, project)
    where: dict[str, list[ast.stmt]] = {}
    for node in tree.body:
        for n in _bound(node):
            where.setdefault(n, []).append(node)
    out = {}
    for name, f, cls in _tests(tree):
        seen, todo, found = {f.name}, [f, *([] if cls is None else [x for x in cls.body if x is not f and not getattr(x, "name", "").startswith("test")])], set()
        inside = _gone(ast.Module(body=[x for x in ast.walk(f) if isinstance(x, ast.Import | ast.ImportFrom)], type_ignores=[]), defined, project)
        found |= set(inside)
        while todo:
            for n in _used(todo.pop()) - seen:
                seen.add(n)
                if n in gone:
                    found.add(n)
                todo += [x for x in where.get(n, []) if not isinstance(x, ast.Import | ast.ImportFrom)]
        out[name] = sorted(found)
    return out


def _gone(tree: ast.Module, defined: Callable[[str], set[str] | None], project: Callable[[str], bool]) -> dict[str, str]:
    """Names at the top of the file that are imported from the project and do not exist there: name → its import as one line."""
    out = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and not node.level and node.module and project(node.module):
            there = defined(node.module)
            for a in node.names:
                if a.name != "*" and (there is None or a.name not in there and defined(f"{node.module}.{a.name}") is None):
                    out[a.asname or a.name] = f"from {node.module} import {a.name}" + (f" as {a.asname}" if a.asname else "")
        elif isinstance(node, ast.Import):
            for a in node.names:
                if project(a.name) and defined(a.name) is None:
                    out[(a.asname or a.name).split(".")[0]] = f"import {a.name}" + (f" as {a.asname}" if a.asname else "")
    return out


@_never_deep(lambda text, *a, **kw: text)
def defer(text: str, defined: Callable[[str], set[str] | None], project: Callable[[str], bool]) -> str:
    """The same tests, but names that do not exist yet are imported inside of the tests that need them. Otherwise the whole file cannot be
    loaded before the change, and nobody knows whether the other tests would have noticed anything. Unchanged if it is not certain."""
    try:
        tree = ast.parse(text)
        need, gone = missing(text, defined, project), _gone(tree, defined, project)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text
    if not gone or all(need.values()):
        return text
    lines = text.split("\n")
    insert: dict[int, list[str]] = {}  # before this line (from 0)
    drop: dict[int, tuple[int, str]] = {}  # first line → last line, new text

    def into(f: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        outside = set().union(set(), *(_used(x) for x in [*f.decorator_list, f.args, *([f.returns] if f.returns else [])])) - {a.arg for a in ast.walk(f.args) if isinstance(a, ast.arg)}
        if outside & gone.keys():
            return False
        want = [gone[n] for n in sorted(_used(ast.Module(body=f.body, type_ignores=[])) & gone.keys())]
        if want:
            first = f.body[1] if len(f.body) > 1 and isinstance(f.body[0], ast.Expr) and isinstance(f.body[0].value, ast.Constant) else f.body[0]
            if first.lineno == f.lineno or first.lineno <= (f.body[0].lineno if first is not f.body[0] else f.lineno):
                return False
            at = min([first.lineno, *(d.lineno for d in getattr(first, "decorator_list", []))]) - 1
            insert[at] = [" " * first.col_offset + w for w in want]
        return True

    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            stay = [a for a in node.names if (a.asname or a.name).split(".")[0] not in gone]
            if len(stay) < len(node.names):
                new = "" if not stay else ast.unparse(ast.ImportFrom(node.module, stay, node.level) if isinstance(node, ast.ImportFrom) else ast.Import(stay))
                drop[node.lineno - 1] = (node.end_lineno or node.lineno) - 1, new
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if not into(node):
                return text
        elif isinstance(node, ast.ClassDef):
            if set().union(set(), *(_used(x) for x in [*node.bases, *node.decorator_list, *(b for b in node.body if not isinstance(b, ast.FunctionDef | ast.AsyncFunctionDef))])) & gone.keys():
                return text
            if not all(into(f) for f in node.body if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)):
                return text
        elif _used(node) & gone.keys():
            return text
    out, i = [], 0
    while i < len(lines):
        out += insert.get(i, [])
        if i in drop:
            last, new = drop[i]
            out += [new] if new else []
            i = last + 1
            continue
        out.append(lines[i])
        i += 1
    result = re.sub(r"\n{4,}", "\n\n\n", "\n".join(out)).lstrip("\n")
    try:
        same = [t[0] for t in _tests(ast.parse(result))] == [t[0] for t in _tests(tree)]
    except SyntaxError:
        return text
    return result if same else text


def _own_values(f: ast.AST, task: str) -> list[str]:
    """Literals on the expecting side of assertions that the task does not contain. Such a value was worked out by the author."""
    said = set(_NUMBER.findall(task)) | set(re.findall(r"\d+", task))
    out = []
    for node in ast.walk(f):
        if not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare):
            continue
        for x in ast.walk(ast.Tuple(elts=node.test.comparators, ctx=ast.Load())):
            if not isinstance(x, ast.Constant) or x.value is None or isinstance(x.value, bool | bytes) or x.value in (0, 1, ""):
                continue
            v = str(x.value)
            if (v not in said and v.rstrip("0").rstrip(".") not in said) if isinstance(x.value, int | float) else v not in task:
                out.append(v[:80])
    return list(dict.fromkeys(out))


def only(text: str, shows: Callable[[str], bool]) -> str:
    """A test file without the tests for which ``shows(name)`` is false. Everything that the others use stays."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return ""
    lines, gone = text.split("\n"), set()
    for node in tree.body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        tests = [(x, p) for x, p in group if isinstance(x, ast.FunctionDef | ast.AsyncFunctionDef) and x.name.startswith("test")]
        hidden = [x for x, p in tests if not shows(p + x.name)]
        if isinstance(node, ast.ClassDef) and tests and len(hidden) == len(tests):
            hidden = [node]
        for x in hidden:
            gone |= set(range(min([x.lineno, *(d.lineno for d in x.decorator_list)]) - 1, x.end_lineno or x.lineno))
    kept = "\n".join(ln for i, ln in enumerate(lines) if i not in gone and not (i + 1 in gone and ln.lstrip().startswith("#")))
    return re.sub(r"\n{4,}", "\n\n\n", kept)


def complete_part(text: str) -> str:
    """What of a cut-off test file can be used: everything before the statement at which it broke off. Empty if there is no test in it."""
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if re.match(r"(?:@|def |async def |class |[A-Za-z_])", ln)]
    for i in reversed(starts[-200:]):
        if i and lines[i - 1].startswith("@"):
            continue
        part = "\n".join(lines[:i]).rstrip()
        try:
            tree = ast.parse(part)
            if _tests(tree):
                seen: set[str] = set()
                for node in tree.body:  # an answer that broke off in a loop has written the same thing several times
                    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                        if node.name in seen:
                            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                            return "\n".join(lines[: first - 1]).rstrip() + "\n"
                        seen.add(node.name)
                return part + "\n"
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        return ""
    return ""


def prune(text: str, known: set[str]) -> tuple[str, list[str]]:
    """Take out single tests that cannot serve, instead of asking a model for the whole file once more. Returns also what and why."""
    why: dict[str, str] = {}
    try:
        found, shapes = read_tests(text), _shape(ast.parse(text))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text, []
    names = [t.name for t in found]
    for t in found:
        shape = shapes.get(t.name)
        if t.name not in why:
            if not t.keys or not set(t.keys) & known:
                why[t.name] = "it names no requirement of the task"
            elif not t.asserts:
                why[t.name] = "it checks nothing"
            elif shape and (shape.skipped or shape.trivial):
                why[t.name] = "it is skipped or always passes"
    if not why or len(why) == len(set(names)):
        return text, []
    return _without(text, set(why)), [f"{n} ({w})" for n, w in why.items()]


def unnamed(text: str) -> list[str]:
    """The names of all tests, if none of them says which requirement it checks. Then this question alone is open, and the file is not needed again."""
    try:
        found = read_tests(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    return [] if any(t.keys for t in found) else [t.name for t in found]


def assigned(said: str, names: list[str], known: set[str]) -> dict[str, list[str]]:
    """``test_empty: R2, R3`` for each test. Lines about anything else are not used."""
    plain = {n.split("::")[-1]: n for n in names}
    out: dict[str, list[str]] = {}
    for m in re.finditer(r"^\W*(?:\w+(?:::|\.))?(test\w*)\W+(.*)$", said, re.M):
        keys = list(dict.fromkeys(f"R{int(n)}" for n in re.findall(r"\bR(\d{1,3})\b", m[2])))
        if m[1] in plain and keys and set(keys) <= known:
            out.setdefault(plain[m[1]], keys)
    return out


def with_keys(text: str, keys: dict[str, list[str]]) -> str:
    """``test_empty`` that checks R2 and R3 becomes ``test_r2_r3_empty``."""
    lines = text.split("\n")
    for node in ast.parse(text).body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        for f, prefix in group:
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and (mine := keys.get(prefix + f.name)):
                rest = f.name.removeprefix("test").strip("_")
                new = "_".join(["test", *(k.lower() for k in mine), *([rest] if rest else [])])
                lines[f.lineno - 1] = re.sub(rf"\bdef(\s+){re.escape(f.name)}\b", lambda m, new=new: f"def{m[1]}{new}", lines[f.lineno - 1], count=1)  # type: ignore[misc]
    return "\n".join(lines)


def _spans(text: str) -> dict[str, tuple[int, int]]:
    """First and last line (from 1) of every test function, with its decorators."""
    out = {}
    for node in ast.parse(text).body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        for f, prefix in group:
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name.startswith("test"):
                out[prefix + f.name] = min([f.lineno, *(d.lineno for d in f.decorator_list)]), f.end_lineno or f.lineno
    return out


def changed(old: str, new: str) -> list[str]:
    """Tests of ``new`` that ``old`` does not have in this form."""
    try:
        before = {t.name: t.sha256 for t in read_tests(old)} if old.strip() else {}
        return [t.name for t in read_tests(new) if before.get(t.name) != t.sha256]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []


def without(text: str, names: set[str]) -> str | None:
    """The file without some tests; ``None`` if no test would be left. The same text if that is not possible."""
    try:
        if not {t.name for t in read_tests(text)} - names:
            return None
        return _without(text, names)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text


def _without(text: str, names: set[str]) -> str:
    lines, gone = text.split("\n"), set()
    for name, (a, b) in _spans(text).items():
        if name in names:
            gone |= set(range(a, b + 1))
    new = "\n".join(ln for i, ln in enumerate(lines, 1) if i not in gone)
    new = re.sub(r"\n{4,}", "\n\n\n", new)
    try:
        ast.parse(new)
        return new
    except SyntaxError:  # a class that would be empty
        return text


@_never_deep(lambda old, *a, **kw: (old, []))
def take_over(old: str, new: str, names: set[str]) -> tuple[str, list[str]]:
    """``old`` with the tests ``names`` as they are in ``new``, together with what they use; every other test stays as it is, whatever a
    model did to it. Without names (the file could not be loaded) all of ``new``, if no test is missing in it. Returns also the
    differences in words."""
    if not names:
        try:
            lost = {t.name for t in read_tests(old)} - {t.name for t in read_tests(new)}
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return old, []
        return (old, []) if lost or old == new else (new, ["the file is written anew, because it could not be loaded"])
    try:
        before = {t.name: t for t in read_tests(old)}
        after, spans = {t.name: t for t in read_tests(new)}, _spans(old)
        imports = [ast.unparse(n) for n in ast.parse(new).body if isinstance(n, ast.Import | ast.ImportFrom)]
        have = {ast.unparse(n) for n in ast.parse(old).body if isinstance(n, ast.Import | ast.ImportFrom)}
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return old, []
    others = before.keys() - names
    if {n for n in names & before.keys() if n not in after or after[n].sha256 != before[n].sha256} and all(n in after and after[n].sha256 == before[n].sha256 for n in others):
        what = [_difference(n, before[n], after.get(n)) for n in sorted(names & before.keys()) if n not in after or after[n].sha256 != before[n].sha256]
        if extra := after.keys() - before.keys():
            what.append(f"new: {', '.join(sorted(extra)[:5])}")
        had = {ast.unparse(n) for n in ast.parse(old).body}
        if around := [ast.unparse(n).split("\n")[0][:100] for n in ast.parse(new).body if ast.unparse(n) not in had and not set(_bound(n)) & {t.split("::")[0] for t in after}]:
            what.append(f"besides the tests: {'; '.join(around[:4])}")
        return new, what
    lines, what = old.split("\n"), []
    for name in sorted(names & before.keys(), key=lambda n: -spans[n][0]):
        a, b = spans[name]
        if name not in after:
            lines[a - 1 : b] = []
            what.append(f"{name} is taken out")
        elif after[name].source != before[name].source:
            lines[a - 1 : b] = after[name].source.split("\n")
            what.append(_difference(name, before[name], after[name]))
    if not what:
        return old, []
    text = "\n".join(lines)
    if more := [i for i in imports if i not in have and "__future__" not in i]:
        tree = ast.parse(text)
        last = max([n.end_lineno or 0 for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)] or [0])
        rows = text.split("\n")
        text = "\n".join([*rows[:last], *more, *rows[last:]])
    return re.sub(r"\n{4,}", "\n\n\n", text), what[::-1]


def _difference(name: str, a: Written, b: Written | None) -> str:
    if b is None:
        return f"{name} is taken out"
    if a.source == b.source:
        return f"{name}: its own lines stay, but what it uses changes"
    gone, come = ([" ".join(ln.split()) for ln in t.source.split("\n") if "assert" in ln or "raises" in ln.lower()] for t in (a, b))
    return f"{name}: “{'; '.join(x for x in gone if x not in come)[:200] or 'the same assertions'}” becomes “{'; '.join(x for x in come if x not in gone)[:200] or 'the same assertions'}”"


def problems(
    path: str,
    text: str,
    rows: list[dict[str, Any]],
    *,
    task: str,
    defined: Callable[[str], set[str] | None],
    imported: set[str],
) -> list[str]:
    """Why a proposed file cannot serve. ``defined(module)``: names in a module of the project, ``None`` if there is no such
    module. ``imported``: packages that the project uses already."""
    try:
        found = read_tests(text)
        tree = ast.parse(text)
        shapes = _shape(tree)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        return [f"{path} is not valid Python: {exc}"]
    out = []
    if not found:
        return [f"{path} contains no test function"]
    names = [t.name for t in found]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        out.append(f"two tests have the same name: {', '.join(twice[:4])}; only the last one would run")
    known = {r["key"] for r in rows}
    if nameless := [t.name for t in found if not t.keys]:
        out.append(f"the name of a test has to begin with test_r and the number of its requirement, for example test_r2_...: {', '.join(nameless[:4])}")
    if strange := sorted({k for t in found for k in t.keys if k not in known}):
        out.append(f"there is no requirement {', '.join(strange[:4])}")
    if empty := [t.name for t in found if not t.asserts]:
        out.append(f"these tests check nothing: {', '.join(empty[:4])}")
    if off := [n for n, s in shapes.items() if s.skipped or s.trivial]:
        out.append(f"these tests are skipped or always pass: {', '.join(off[:4])}")
    out += _imports(tree, task, defined, imported)
    return out


def _imports(tree: ast.Module, task: str, defined: Callable[[str], set[str] | None], imported: set[str]) -> list[str]:
    said, out, own = set(_IDENT.findall(task)), [], False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            wanted: list[tuple[str, list[str]]] = [(a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                out.append("use absolute imports")
                continue
            wanted = [(node.module or "", [a.name for a in node.names])]
        else:
            continue
        for module, names in wanted:
            top = module.split(".")[0]
            there = defined(module)
            if there is None and (top in sys.stdlib_module_names or top in ("pytest", "__future__") or (top in imported and defined(top) is None)):
                continue
            own = True
            if there is None:
                if module.split(".")[-1] not in said and module not in task:
                    out.append(f"the module {module} does not exist, and the task does not name it")
                continue
            for n in names:
                if n != "*" and n not in there and n not in said and defined(f"{module}.{n}") is None:
                    out.append(f"{module} has no {n}, and the task does not name it")
    if not own:
        out.append("the tests import nothing from the project, so they cannot check it")
    return list(dict.fromkeys(out))[:6]


def aspects(text: str) -> list[str]:
    """What a requirement names exactly: names and values in code or quotation marks, numbers, exceptions."""
    out: list[str] = []
    for m in _LITERAL.finditer(text):
        s = next(g for g in m.groups() if g is not None).strip()
        if re.fullmatch(r"[\w./-]+\.(?:py|md|txt|toml|json|ini|cfg|ya?ml|csv)", s) or s in _COMMON_NAMES:
            continue
        if re.fullmatch(r"[(\[]\s*[a-z_]\w*(?:\s*,\s*[a-z_]\w*)+\s*,?\s*[)\]]", s):  # `(day, value)` describes a form, no test contains it word for word
            continue
        out.append(s)
    plain = _LITERAL.sub(" ", text)
    out += _RAISED.findall(plain) + _NUMBER.findall(plain)
    return list(dict.fromkeys(out))


def gaps(requirement: str, sources: list[str]) -> list[str]:
    """What a requirement names and none of these tests contains. A limit counts as looked at if a neighbour of it is used."""
    text = "\n".join(sources)
    words, numbers = set(_IDENT.findall(text)), {_num(n) for n in re.findall(r"-?\d+(?:\.\d+)?", text)}
    out = []
    for a in aspects(requirement):
        if (n := _num(a.replace(",", "."))) is not None:
            if not any(x is not None and (abs(x - n) <= 1 or n and x == -n) for x in numbers):
                out.append(a)
        elif m := re.match(r"([A-Za-z_][\w.]*)\s*(?:\(|$)", a):  # a name or a call: its last part has to occur
            if m.group(1).split(".")[-1] not in words and a not in text:
                out.append(a)
        elif a not in text and not (set(_IDENT.findall(a)) and set(_IDENT.findall(a)) <= words):
            out.append(a)
    return out


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def names_in(text: str) -> set[str]:
    """Names of code that a requirement mentions, for "is what it names used by a test?"."""
    out = set()
    for m in _LITERAL.finditer(text):
        s = next(g for g in m.groups() if g is not None)
        if n := re.match(r"([A-Za-z_][\w.]*)\s*(?:\(.*\))?$", s):
            name = n.group(1).split(".")[-1]
            if name not in _COMMON_NAMES and not s.endswith((".py", ".md", ".txt", ".toml", ".json")):
                out.add(name)
    return out
