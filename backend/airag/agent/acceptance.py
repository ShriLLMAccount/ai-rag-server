"""Tests that are written from the task before anything is changed, and what can be said about a test without running it.

The author of these tests gets the task and the present code in a request of its own, never a plan or a change. So an agreement
between test and change says more than a test written after looking at the change. A test names its requirement: ``test_r2_…``
checks R2. What is looked up here decides whether a proposal is shown to a person at all; it never declares a test right.
"""

from __future__ import annotations

import ast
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


def is_acceptance(path: str) -> bool:
    return path.rsplit("/", 1)[-1].startswith(PREFIX)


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


@dataclass
class Written:
    """One test function, read from its text."""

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
    shapes = _shape(tree)
    lines = text.split("\n")
    out = []
    for node in tree.body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        for f, prefix in group:
            if not isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) or not f.name.startswith("test"):
                continue
            first = min([f.lineno, *(d.lineno for d in f.decorator_list)])
            source = "\n".join(lines[first - 1 : f.end_lineno])
            shape = shapes.get(prefix + f.name)
            out.append(
                Written(
                    prefix + f.name,
                    keys_of(f.name),
                    first,
                    source,
                    hashlib.sha256(ast.dump(f).encode()).hexdigest(),
                    shape.asserts if shape else 0,
                    _own_values(f, task) if task else [],
                )
            )
    return out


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


def prune(text: str, known: set[str]) -> tuple[str, list[str]]:
    """Take out single tests that cannot serve, instead of asking a model for the whole file once more. Returns also what and why."""
    try:
        found, tree = read_tests(text), ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text, []
    shapes, why = _shape(tree), {}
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


def _spans(text: str) -> dict[str, tuple[int, int]]:
    """First and last line (from 1) of every test function, with its decorators."""
    out = {}
    for node in ast.parse(text).body:
        group = [(x, f"{node.name}::") for x in node.body] if isinstance(node, ast.ClassDef) else [(node, "")]
        for f, prefix in group:
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name.startswith("test"):
                out[prefix + f.name] = min([f.lineno, *(d.lineno for d in f.decorator_list)]), f.end_lineno or f.lineno
    return out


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


def take_over(old: str, new: str, names: set[str]) -> tuple[str, list[str]]:
    """``old`` with the tests ``names`` as they are in ``new``; everything else stays, whatever a model did to it. Without names (the file
    could not be loaded) all of ``new``, if no test is missing in it. Returns also the differences in words."""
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
    lines, what = old.split("\n"), []
    for name in sorted(names & before.keys(), key=lambda n: -spans[n][0]):
        a, b = spans[name]
        if name not in after:
            lines[a - 1 : b] = []
            what.append(f"{name} is taken out")
        elif after[name].sha256 != before[name].sha256:
            lines[a - 1 : b] = after[name].source.split("\n")
            gone, come = ([" ".join(ln.split()) for ln in t.source.split("\n") if "assert" in ln or "raises" in ln.lower()] for t in (before[name], after[name]))
            what.append(f"{name}: “{'; '.join(x for x in gone if x not in come)[:200] or 'the same assertions'}” becomes “{'; '.join(x for x in come if x not in gone)[:200] or 'the same assertions'}”")
    if not what:
        return old, []
    text = "\n".join(lines)
    if more := [i for i in imports if i not in have and "__future__" not in i]:
        tree = ast.parse(text)
        last = max([n.end_lineno or 0 for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)] or [0])
        rows = text.split("\n")
        text = "\n".join([*rows[:last], *more, *rows[last:]])
    return re.sub(r"\n{4,}", "\n\n\n", text), what[::-1]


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
    shapes = _shape(tree)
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
