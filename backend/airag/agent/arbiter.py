"""A test that was written from the task fails after the change. Who is wrong, the test or the program?

Both come from a model. In the recorded runs with a real model, four of five such tests were wrong themselves, and corrections bent a right
program to fit them. A model that is asked for a verdict blames the program even if its own calculation says otherwise. So it is asked only
what has to come out: it sees the task, the program as it was and the test up to the failing line, with the expectation hidden. What the
program returned is not shown either. The application compares the answer with both.

A question is about one assertion and one set of data (``Question.mark``), never about a whole test: the next line can be wrong as well.
A loop whose failing pass the output does not name gives one question for each pass. If the expectation cannot be hidden, ``blind`` is false, and nobody may say that it was.
"""

from __future__ import annotations

import ast
import builtins
import copy
import datetime
import decimal
import fractions
import hashlib
import pathlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from .context import data_block
from .diagnosis import in_program
from .testing import Failure

MAX_QUESTIONS = 12  # in one request
MAX_CASES = 12  # of one test with several sets of data, at once
MAX_CORRECTIONS = 3  # of one test: after a corrected value it may fail at its next line
TEST, PROGRAM, UNSTATED, UNCLEAR = "test", "program", "unstated", "unclear"
WORDS = {
    TEST: "the task leads to what the program does, not to what the test expects",
    PROGRAM: "the task demands what the test expects",
    UNSTATED: "the task does not say what the test expects",
    UNCLEAR: "it is not clear who is wrong",
}
NO_ERROR = "no error"
_WHAT = "WHAT"
_Test = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass
class Question:
    test: str
    kind: str  # value, holds, raises, error
    code: str
    ask: str = ""  # the error, if the kind is ``error``
    expected: str = ""  # what the test wants, in Python
    actual: str = ""  # what the program did; empty if the output does not show all of it
    case: str = ""  # of a test with several sets of data; can contain what comes out, so it is only for a person
    blind: bool = True  # is the expectation hidden?
    where: tuple[int, int, int, int] = (0, 0, 0, 0)  # the only place of ``expected`` in the file: first line, column, last line, column (in bytes)
    hidden: set[str] = field(default_factory=set)  # names at the top of the file that contain expectations

    @property
    def mark(self) -> str:
        """The same for the same assertion with the same expectation and data, whatever the program returns."""
        return hashlib.sha256("\n".join((self.kind, self.code, self.expected)).encode()).hexdigest()[:16]


# -- values ------------------------------------------------------------------------------------------------------------------------------------------
_MAKERS = {
    "Decimal": decimal.Decimal, "Fraction": fractions.Fraction, "date": datetime.date, "datetime": datetime.datetime, "time": datetime.time,
    "timedelta": datetime.timedelta, "Path": pathlib.PurePosixPath, "PosixPath": pathlib.PurePosixPath, "PurePosixPath": pathlib.PurePosixPath,
    "set": set, "frozenset": frozenset, "list": list, "tuple": tuple, "dict": dict,
}
_MATH = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def _fold(x: ast.AST) -> object:
    """The value of an expression that contains nothing but values. Raises ``ValueError``. Nothing of the project is executed."""
    if isinstance(x, ast.Constant) and x.value is not ...:
        return x.value
    if isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.USub | ast.UAdd) and isinstance(v := _fold(x.operand), int | float | decimal.Decimal | datetime.timedelta):
        return -v if isinstance(x.op, ast.USub) else v
    if isinstance(x, ast.BinOp) and type(x.op) in _MATH:
        a, b = _fold(x.left), _fold(x.right)
        if all(type(v) in (int, float) and abs(v) < 1e15 for v in (a, b)) or type(a) is type(b) is str and isinstance(x.op, ast.Add):  # type: ignore[arg-type, call-overload]
            return _MATH[type(x.op)](a, b)
    if isinstance(x, ast.Tuple | ast.List | ast.Set):
        return {ast.Tuple: tuple, ast.List: list, ast.Set: set}[type(x)](_fold(e) for e in x.elts)
    if isinstance(x, ast.Dict) and None not in x.keys:
        return {_fold(k): _fold(v) for k, v in zip(x.keys, x.values, strict=True) if k is not None}
    if isinstance(x, ast.Call) and isinstance(x.func, ast.Name | ast.Attribute) and all(k.arg for k in x.keywords):
        name = x.func.id if isinstance(x.func, ast.Name) else x.func.attr if isinstance(x.func.value, ast.Name) else ""
        if name in _MAKERS:
            return _MAKERS[name](*(_fold(a) for a in x.args), **{str(k.arg): _fold(k.value) for k in x.keywords})  # type: ignore[operator]
    raise ValueError("not a value")


_BAD = (ValueError, SyntaxError, RecursionError, MemoryError, TypeError, ArithmeticError)


def _value(text: str) -> tuple[bool, object]:
    try:
        return True, _fold(ast.parse(text.strip(), mode="eval").body)
    except _BAD:
        return False, None


def _fixed(x: ast.AST) -> bool:
    try:
        _fold(x)
        return True
    except _BAD:
        return False


def _equal(a: object, b: object) -> bool:
    if isinstance(a, bool) is not isinstance(b, bool):
        return False
    if type(a) in (int, float) and type(b) in (int, float):
        return abs(a - b) < 1e-6 or a == b  # type: ignore[operator]
    try:
        return bool(a == b)
    except _BAD:
        return False


# -- the failing line ------------------------------------------------------------------------------------------------------------------------------
def _function(tree: ast.Module, name: str) -> _Test | None:
    cls, _, want = name.split("[")[0].rpartition("::")
    for node in tree.body:
        group = node.body if isinstance(node, ast.ClassDef) and node.name == cls else [node] if not cls else []
        for x in group:
            if isinstance(x, _Test) and x.name == want:
                return x
    return None


def _line(text: str, f: Failure, path: str, fn: _Test) -> int:
    """The line of the test at which it ended, also if the error came up in the program. 0 if the output does not say it."""
    lines, last = text.split("\n"), path.rsplit("/", 1)[-1]
    hits = re.findall(rf"^\S*{re.escape(last)}:(\d+): in {re.escape(fn.name)}\b.*\n[ \t]+(\S.*)$", f.excerpt, re.M)
    n, quoted = (int(hits[-1][0]), hits[-1][1].strip()) if hits else (0, "")
    if not hits and re.fullmatch(rf"\S*{re.escape(last)}:\d+", f.where):
        n = int(f.where.rsplit(":", 1)[1])
    inside = range(fn.lineno, (fn.end_lineno or fn.lineno) + 1)
    if quoted and (n not in inside or lines[n - 1].strip() != quoted):
        return next((i for i in inside if lines[i - 1].strip() == quoted), 0)
    return n if n in inside else 0


def _until(body: list[ast.stmt], line: int) -> tuple[list[ast.stmt], list[ast.stmt]]:
    """The statements up to the one that failed, and the way to that one through ``with``, ``for`` and ``if``."""
    out: list[ast.stmt] = []
    for s in body:
        if s.lineno <= line <= (s.end_lineno or s.lineno):
            inner = getattr(s, "body", None)
            if inner and isinstance(s, ast.With | ast.AsyncWith | ast.For | ast.If | ast.Try) and inner[0].lineno <= line <= (inner[-1].end_lineno or 0):
                part, way = _until(inner, line)
                if way:
                    s.body = part
                    for k in ("orelse", "finalbody"):
                        if hasattr(s, k):
                            setattr(s, k, [])
                    if isinstance(s, ast.Try) and not s.handlers:
                        return [*out, *part], way
                    return [*out, s], [s, *way]
            elif inner and line > inner[0].lineno:  # in ``else`` or ``finally``, or in a function inside of the test
                return out, []
            return [*out, s], [s]
        if s.lineno > line:
            break
        out.append(s)
    return out, []


def _plain(call: ast.expr) -> ast.expr | None:
    """What a method of ``unittest`` checks, as an expression."""
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"):
        return None
    a, name = call.args, call.func.attr
    two: dict[str, ast.cmpop] = {
        "assertEqual": ast.Eq(), "assertIs": ast.Is(), "assertListEqual": ast.Eq(), "assertDictEqual": ast.Eq(), "assertSetEqual": ast.Eq(), "assertTupleEqual": ast.Eq(),
        "assertMultiLineEqual": ast.Eq(), "assertAlmostEqual": ast.Eq(), "assertNotEqual": ast.NotEq(), "assertIn": ast.In(), "assertNotIn": ast.NotIn(),
        "assertGreater": ast.Gt(), "assertGreaterEqual": ast.GtE(), "assertLess": ast.Lt(), "assertLessEqual": ast.LtE(),
    }  # fmt: skip
    if name in two and len(a) >= 2:
        return ast.Compare(a[0], [two[name]], [a[1]])
    if name in ("assertIsNone", "assertIsNotNone") and a:
        return ast.Compare(a[0], [ast.Is() if name == "assertIsNone" else ast.IsNot()], [ast.Constant(None)])
    if name in ("assertTrue", "assertFalse") and a:
        return a[0] if name == "assertTrue" else ast.UnaryOp(ast.Not(), a[0])
    return ast.Call(ast.Name("isinstance", ast.Load()), a[:2], []) if name == "assertIsInstance" and len(a) >= 2 else None


# -- sets of data ----------------------------------------------------------------------------------------------------------------------------------
def _column(x: ast.expr) -> list[str]:
    if isinstance(x, ast.Constant) and isinstance(x.value, str):
        return [n.strip() for n in x.value.split(",")]
    if isinstance(x, ast.Name):
        return [x.id]
    if isinstance(x, ast.Tuple | ast.List):
        return [e.id if isinstance(e, ast.Name) else str(e.value) if isinstance(e, ast.Constant) else "" for e in x.elts]
    return []


def _constant(tree: ast.Module, name: str) -> ast.expr | None:
    """What stands behind a name at the top of the file, if it is assigned once."""
    found = [s.value for s in tree.body if isinstance(s, ast.Assign | ast.AnnAssign) and s.value and name in {x.id for t in (s.targets if isinstance(s, ast.Assign) else [s.target]) for x in ast.walk(t) if isinstance(x, ast.Name)}]
    return found[0] if len(found) == 1 else None


def _is_case(case: str, names: list[str], cells: list[ast.expr], n: int) -> bool:
    """Would pytest call a set of data like this if it has no name of its own?"""
    out = []
    for name, c in zip(names, cells, strict=True):
        known, v = _value(ast.unparse(c))
        if known and (v is None or type(v) in (int, float, bool, str)):
            out.append(re.escape(str(v)))
        else:  # a class or a function is called by its name
            out.append(f"(?:{re.escape(name)}{n}" + (f"|{re.escape(ast.unparse(c).split('.')[-1])})" if isinstance(c, ast.Name | ast.Attribute) else ")"))
    return re.fullmatch("-".join(out), case) is not None


@dataclass
class _Data:
    """The rows of ``parametrize`` or of a loop, and which of them failed."""

    names: list[str]
    row: list[ast.expr]
    put: ast.Call | ast.For  # shows nothing but this row afterwards
    source: str = ""  # the name at the top of the file that holds the rows
    sure: bool = True  # did this row fail, or is it one of several that can have failed?

    def show(self, name: str = "") -> None:
        cells: list[ast.expr] = [ast.Name(_WHAT, ast.Load()) if n == name else c for n, c in zip(self.names, self.row, strict=True)]
        rows = ast.List([ast.Tuple(cells, ast.Load()) if len(cells) > 1 else cells[0]], ast.Load())
        if isinstance(self.put, ast.For):
            self.put.iter = rows
        else:
            self.put.args, self.put.keywords = [self.put.args[0], rows], []


def _rows(tree: ast.Module, x: ast.expr) -> tuple[list[ast.expr], str]:
    if isinstance(x, ast.Name) and (there := _constant(tree, x.id)) is not None:
        return (list(there.elts), x.id) if isinstance(there, ast.List | ast.Tuple) else ([], "")
    return (list(x.elts), "") if isinstance(x, ast.List | ast.Tuple) else ([], "")


class _Open(Exception):
    """It is not known which of ``n`` passes of a loop failed."""

    def __init__(self, n: int) -> None:
        super().__init__()
        self.n = n


def _data(tree: ast.Module, fn: _Test, way: list[ast.stmt], case: str, seen: dict[str, list[str]], pick: int | None) -> list[_Data] | None:
    """The sets of data that the failing line used. ``None`` if it is not certain which one it was. The output does not say it for a loop:
    there it is recognised by the value that was compared, if that is part of the data (``seen``: names in the failing comparison with the
    values that the output shows for them). Otherwise ``pick`` says which one is meant."""
    out, picked = [], False
    marks = [d for d in fn.decorator_list if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "parametrize" and len(d.args) > 1]
    fn.decorator_list = list(marks)
    if len(marks) > 1 or case and not marks:
        return None
    for d in marks:
        names, (rows, source) = _column(d.args[0]), _rows(tree, d.args[1])
        ids = next((k.value for k in d.keywords if k.arg == "ids"), None)
        found = []
        for n, r in enumerate(rows):
            param = isinstance(r, ast.Call) and isinstance(r.func, ast.Attribute) and r.func.attr == "param"
            cells = list(r.args) if param else list(r.elts) if len(names) > 1 and isinstance(r, ast.Tuple | ast.List) else [r]  # type: ignore[attr-defined]
            if len(cells) != len(names):
                return None
            own = next((k.value for k in r.keywords if k.arg == "id"), None) if param else None  # type: ignore[attr-defined]
            if own is None and isinstance(ids, ast.List | ast.Tuple) and n < len(ids.elts):
                own = ids.elts[n]
            if case == str(own.value) if isinstance(own, ast.Constant) else _is_case(case, names, cells, n):
                found.append(cells)
        if len(found) != 1:
            return None
        out.append(_Data(names, found[0], d, source))
    for s in way:
        if isinstance(s, ast.For):
            names, (rows, source) = _column(s.target), _rows(tree, s.iter)
            cells_ = [list(r.elts) if len(names) > 1 and isinstance(r, ast.Tuple | ast.List) else [r] for r in rows]
            if not cells_ or any(len(c) != len(names) for c in cells_):
                return None
            hit = [c for c in cells_ if any(name in seen and _fixed(x) and any(_value(v)[0] and _equal(_fold(x), _value(v)[1]) for v in seen[name]) for name, x in zip(names, c, strict=True))]
            hit = hit or cells_
            if len(hit) == 1:
                out.append(_Data(names, hit[0], s, source))
            elif pick is None or picked:
                raise _Open(0 if picked else len(hit))
            else:
                picked = True
                out.append(_Data(names, hit[pick], s, source, sure=False))
    return out


# -- what the program did --------------------------------------------------------------------------------------------------------------------------
def _said(f: Failure) -> str:
    """The line in which the output shows what was compared. Spaces inside of it count."""
    lines = f.message.split("\n")
    line = next((ln for ln in lines if re.match(r"(?:AssertionError: )?assert ", ln)), lines[0])
    return line.removeprefix("AssertionError: ").removeprefix("assert ")


def _sides(said: str) -> Iterator[tuple[str, str]]:
    for m in re.finditer(r" (?:==|is|!=) ", said):
        right = re.sub(r" ± \S+$", "", said[m.end() :])
        yield said[: m.start()], right
        if " : " in right:  # unittest puts the message of the test behind it
            yield said[: m.start()], right.rsplit(" : ", 1)[0]


def _other(said: str, expected: str, right: bool) -> str:
    """The value next to the expected one. Empty if it cannot be told apart."""
    known, want = _value(expected)
    for a, b in _sides(said):
        mine, theirs = (b, a) if right else (a, b)
        ok, v = _value(mine)
        if known and ok and _equal(v, want):
            return theirs if len(theirs) <= 2000 and "..." not in theirs else ""
    return ""


def _failed_check(f: Failure) -> bool:
    """Did a comparison of the test fail, and not the program with an error of its own?"""
    return not in_program(f) and re.match(r"assert\b|AssertionError\b|Failed\b", f.message.lstrip()) is not None


def _error_of(f: Failure) -> str:
    m = re.match(r"\s*([\w.]+)(?::|\s*$)", f.message)
    return m[1].split(".")[-1] if m else ""


# -- questions ---------------------------------------------------------------------------------------------------------------------------------------
def questions(text: str, f: Failure, path: str, name: str) -> list[Question]:
    """What to ask about one failing case of a test: one question, or one for each pass of a loop if the output does not say which one failed.
    The case is only right if all of them confirm it. Empty if nothing can be asked."""
    try:
        try:
            found = [_question(text, f, path, name)]
        except _Open as o:
            found = [_question(text, f, path, name, n) for n in range(o.n)] if o.n <= MAX_CASES else []
    except (*_BAD, _Open):
        return []
    out = [q for q in found if q is not None]
    if len(out) < len(found):
        return []
    if m := re.search(r"\[(.*)\]$", f.test):
        for q in out:
            q.case = m[1][:100]
    return out


def place(text: str, f: Failure, path: str, name: str) -> str:
    """A mark for the line at which a test failed, if nothing can be asked about it: a comparison of the whole test holds for this line only."""
    line = 0
    try:
        fn = _function(ast.parse(text), name.split("::", 1)[-1])
        line = _line(text, f, path, fn) if fn is not None else 0
    except _BAD:
        pass
    where = text.split("\n")[line - 1].strip() if line else f.message.split("\n")[0]
    return hashlib.sha256("\n".join(("line", f.test, str(line), where)).encode()).hexdigest()[:16]


def _show(fn: _Test) -> str:
    fn.name, fn.returns = "test", None  # its name can say what comes out
    return ast.unparse(fn)


def _question(text: str, f: Failure, path: str, name: str, pick: int | None = None) -> Question | None:
    tree = ast.parse(text)
    if "::" not in name:  # the file could not be loaded
        found = re.findall(rf"{re.escape(path.rsplit('/', 1)[-1])}:(\d+)", f"{f.excerpt}\n{f.where}")
        node = next((n for n in tree.body if found and n.lineno <= int(found[0]) <= (n.end_lineno or n.lineno)), None)
        return Question(name, "error", ast.unparse(node), " ".join(f.message.split("\n")[0].split()), blind=False) if node is not None else None
    fn = _function(tree, name.split("::", 1)[1])
    if fn is None:
        return None
    line = _line(text, f, path, fn)
    if not line:
        return _in_helper(name, text, f, path, tree)
    if ast.get_docstring(fn):
        fn.body = fn.body[1:] or [ast.Pass()]  # what the author says about the test is a claim
    fn.body, way = _until(fn.body, line)
    if not way:
        return None
    last, said, checked = way[-1], _said(f), _failed_check(f)
    case = (re.findall(r"\[(.*)\]$", f.test) or [""])[0]
    test = last.test if isinstance(last, ast.Assert) else _plain(last.value) if isinstance(last, ast.Expr) else None
    if test is not None and (near := _nearly(test)) is not None:
        test, said = near, _near(f.message)
    seen: dict[str, list[str]] = {}
    if checked and test is not None and _single(test):
        for i, x in enumerate((test.left, test.comparators[0])):  # type: ignore[attr-defined]
            if isinstance(x, ast.Name):
                seen[x.id] = [two[i] for two in _sides(said)]
    data = _data(tree, fn, way, case, seen, pick)
    if data is None:
        return None
    row = next((f"{', '.join(d.names)} = {', '.join(ast.unparse(c) for c in d.row)}" for d in data if not d.sure), "")
    hidden = {d.source for d in data if d.source}
    around = next((s for s in reversed(way) if isinstance(s, ast.With | ast.AsyncWith) and _raises(s)), None)
    if around is not None and (last is around or not checked):  # another error than the expected one, or none
        q = _about_error(name, f, fn, around, data, hidden, none=last is around)
        if q is not None:
            q.case = row
        return q
    if test is not None and not checked and not _error_of(f):
        return None
    if test is None or not checked and not _single(test):
        for d in data:
            d.show()
        return None if checked else Question(name, "error", _show(fn), " ".join(f.message.split("\n")[0].split()), blind=False, hidden=hidden)

    def close(what: ast.expr) -> str:
        """The code with ``what`` as its last line."""
        new = ast.Assert(what)
        _replace(fn, last, new)
        return _show(fn)

    if _single(test):
        assert isinstance(test, ast.Compare)
        sides = [test.left, test.comparators[0]]
        for i in (1, 0):
            if _fixed(sides[1 - i]):
                continue
            if (hit := _hide(tree, fn, sides[i], last, data)) is not None:
                expected, place, top = hit
                actual = _other(said, expected, i == 1) if checked else _error_of(f)
                shared = bool(row) or any(isinstance(s, ast.For) for s in way) and not any(sides[i].id in d.names for d in data if isinstance(sides[i], ast.Name))  # type: ignore[attr-defined]
                if isinstance(test.ops[0], ast.Is) and actual not in ("None", "True", "False"):
                    shared = True  # ``is`` with another value would never hold
                code = close(ast.Compare(sides[1 - i], [ast.Eq()], [ast.Name(_WHAT, ast.Load())]))
                return Question(name, "value", code, "", expected, actual, row, where=(0, 0, 0, 0) if shared else place, hidden=hidden | top)
    if not checked:
        for d in data:
            d.show()
        return Question(name, "error", _show(fn), " ".join(f.message.split("\n")[0].split()), blind=False, hidden=hidden)
    for d in data:
        d.show()
    visible = any(isinstance(x, ast.Compare) and any(_fixed(o) for o in (x.left, *x.comparators)) or isinstance(x, ast.Compare) and isinstance(x.ops[0], ast.Eq | ast.Is) for x in ast.walk(test))
    truth = ast.Call(ast.Name("bool", ast.Load()), [test], [])  # with ``is``, a model answered about the identity of two objects
    return Question(name, "holds", close(ast.Compare(truth, [ast.Eq()], [ast.Name(_WHAT, ast.Load())])), "", "True", "False", row, blind=not visible, hidden=hidden)


def _in_helper(name: str, text: str, f: Failure, path: str, tree: ast.Module) -> Question | None:
    """The test ended with an error in a function that prepares its data, before it got to its first line."""
    for fn in (x for x in tree.body if isinstance(x, _Test)):
        if not _failed_check(f) and (line := _line(text, f, path, fn)):
            fn.decorator_list = []
            fn.body, way = _until(fn.body, line)
            return Question(name, "error", ast.unparse(fn), " ".join(f.message.split("\n")[0].split()), blind=False) if way else None
    return None


def _called(x: ast.AST) -> str:
    return "" if not isinstance(x, ast.Call) else x.func.id if isinstance(x.func, ast.Name) else x.func.attr if isinstance(x.func, ast.Attribute) else ""


def _nearly(test: ast.expr) -> ast.Compare | None:
    """``abs(a - b) < 0.01`` and ``isclose(a, b)`` as ``a == b``, so that the expected value can be hidden."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Lt | ast.LtE) and _fixed(test.comparators[0]) and _called(test.left) == "abs":
        inner = test.left.args[0] if len(test.left.args) == 1 else None  # type: ignore[attr-defined]
        if isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Sub):
            return ast.Compare(inner.left, [ast.Eq()], [inner.right])
    if _called(test) == "isclose" and len(test.args) == 2:  # type: ignore[attr-defined]
        return ast.Compare(test.args[0], [ast.Eq()], [test.args[1]])  # type: ignore[attr-defined]
    return None


def _near(said: str) -> str:
    """What pytest shows for the two sides of such a comparison."""
    m = re.search(r"\babs\(\((.+?) - (.+?)\)\)", said) or re.search(r"\bisclose\w*>?\(([^,()]+), ([^,()]+)[,)]", said)
    return f"{m[1]} == {m[2]}" if m else ""


def _single(test: ast.expr) -> bool:
    return isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq | ast.Is)


def _replace(fn: _Test, old: ast.stmt, new: ast.stmt) -> None:
    for x in ast.walk(fn):
        body = getattr(x, "body", None)
        if isinstance(body, list) and old in body:
            body[body.index(old)] = new
            return


def _place(x: ast.expr) -> tuple[int, int, int, int]:
    return (x.lineno, x.col_offset, x.end_lineno or x.lineno, x.end_col_offset or 0) if hasattr(x, "lineno") else (0, 0, 0, 0)


def _hide(tree: ast.Module, fn: _Test, x: ast.expr, last: ast.stmt, data: list[_Data]) -> tuple[str, tuple[int, int, int, int], set[str]] | None:
    """The expected value behind one side of a comparison, where it stands, and the names at the top of the file that contain it. Afterwards
    the code does not show it any more."""
    nowhere = (0, 0, 0, 0)
    if _called(x) == "approx" and x.args:  # type: ignore[attr-defined]
        x = x.args[0]  # type: ignore[attr-defined]
    if _fixed(x):
        for d in data:
            d.show()
        return ast.unparse(x), nowhere if any(isinstance(d.put, ast.Call) for d in data) else _place(x), set()
    if not isinstance(x, ast.Name) or _works_with(fn, x.id, last):
        return None
    for d in data:
        if x.id in d.names:
            cell = d.row[d.names.index(x.id)]
            if not _fixed(cell):
                return None
            for other in data:
                other.show(x.id if other is d else "")
            return ast.unparse(cell), nowhere if d.source and _uses(tree, d.source) > 1 else _place(cell), {d.source} - {""}
    here = [s for s in ast.walk(fn) if isinstance(s, ast.Assign | ast.AnnAssign | ast.AugAssign | ast.For | ast.With | ast.NamedExpr) and any(isinstance(n, ast.Name) and n.id == x.id and isinstance(n.ctx, ast.Store) for n in ast.walk(s))]
    if len(here) == 1 and isinstance(s := here[0], ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) and _fixed(s.value):
        value, s.value = s.value, ast.Name(_WHAT, ast.Load())
        for d in data:
            d.show()
        return ast.unparse(value), nowhere if data else _place(value), set()
    if not here and (value_ := _constant(tree, x.id)) is not None and _fixed(value_):
        for d in data:
            d.show()
        return ast.unparse(value_), nowhere if data or _uses(tree, x.id) > 1 else _place(value_), {x.id}
    return None


def _works_with(fn: _Test, name: str, last: ast.stmt) -> bool:
    """Does the test use this value for more than comparing? Then nobody could answer without it."""
    for s in ast.walk(fn):
        if isinstance(s, ast.stmt) and s is not fn and s is not last and not isinstance(s, ast.Assert) and not hasattr(s, "body"):
            if any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load) for n in ast.walk(s)):
                return True
    return False


def _uses(tree: ast.Module, name: str) -> int:
    return sum(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load) for n in ast.walk(tree))


def _raises(s: ast.With | ast.AsyncWith) -> ast.Call | None:
    for i in s.items:
        c = i.context_expr
        if isinstance(c, ast.Call) and c.args and _called(c) in ("raises", "assertRaises", "assertRaisesRegex"):
            return c
    return None


def _about_error(name: str, f: Failure, fn: _Test, s: ast.With | ast.AsyncWith, data: list[_Data], hidden: set[str], *, none: bool) -> Question | None:
    call = _raises(s)
    assert call is not None
    if none and not re.search(r"DID NOT RAISE|not raised", f.message):
        return None  # an error with another text: ``match`` did not fit
    x, blind = call.args[0], True
    for d in data:
        if isinstance(x, ast.Name) and x.id in d.names:
            cell = d.row[d.names.index(x.id)]
            d.show(x.id)
            x = cell
        else:
            d.show()
    if not isinstance(x, ast.Name | ast.Attribute | ast.Tuple):
        return None
    s.items = [ast.withitem(ast.Name(_WHAT, ast.Load()))]
    return Question(name, "raises", _show(fn), "", ast.unparse(x), NO_ERROR if none else _error_of(f), blind=blind, hidden=hidden)


def top(text: str, asked: list[Question]) -> str:
    """What the tests import and set up, without the tests, without comments, and of the names with a value only those that the shown code uses
    and that contain no expectation."""
    try:
        tree = ast.parse(text)
    except _BAD:
        return ""
    hide = {n for q in asked for n in q.hidden}
    classes = {q.test.split("::")[1] for q in asked if q.test.count("::") > 1}
    out: list[ast.stmt] = []
    for s in tree.body:
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) or isinstance(s, _Test) and s.name.startswith("test"):
            continue
        if isinstance(s, ast.ClassDef):
            s = copy.copy(s)
            rest = [x for x in s.body if not (isinstance(x, _Test) and x.name.startswith("test"))]
            if len(rest) < len(s.body) and s.name not in classes:
                continue
            s.body = rest or [ast.Pass()]
        out.append(s)
    used = {n for q in asked for n in re.findall(r"\w+", q.code)}
    used |= {x.id for s in out if not isinstance(s, ast.Assign | ast.AnnAssign) for x in ast.walk(s) if isinstance(x, ast.Name)}
    kept: list[ast.stmt] = []
    for s in reversed(out):  # a name is defined before it is used
        if isinstance(s, ast.Assign | ast.AnnAssign):
            names = {x.id for t in (s.targets if isinstance(s, ast.Assign) else [s.target]) for x in ast.walk(t) if isinstance(x, ast.Name)}
            if names & hide or not names & used:
                continue
            used |= {x.id for x in ast.walk(s) if isinstance(x, ast.Name)}
        kept.append(s)
    return ast.unparse(ast.Module(kept[::-1], []))


_ASK = {
    "value": "Which value belongs in the place of WHAT?",
    "holds": "Which value belongs in the place of WHAT, True or False?",
    "raises": "Does what stands inside of `with WHAT` raise an error? Answer with the name of the error, or with: no error",
    "error": (
        "Can this line work once the program does what the task says? Answer works if the program or the task"
        " brings everything that this line uses and the program should accept what it gets. Answer cannot work if the test uses names, arguments or data that"
        " neither the program has nor the task asks for, or if the program refuses its data for a good reason."
    ),
}


AGAIN = "\n\nEarlier answers could not be read. Write one line for each question: Q1 | the steps | the answer. Behind the last | stands only the value, as Python writes it, no sentence and no sign for a currency."


def render(questions: list[Question]) -> str:
    out = []
    for i, q in enumerate(questions, 1):
        shown = data_block("test code", q.code)[0]
        if q.kind == "error":
            shown += "\n\nThe last line ended with this error:\n" + data_block("error", q.ask[:300])[0]
        out.append(f"### Q{i}\n{shown}\n\n{_ASK[q.kind]}")
    return "\n\n".join(out)


# -- answers -----------------------------------------------------------------------------------------------------------------------------------------
def answers(said: str, n: int, *, cut: bool = False) -> dict[int, str]:
    """What stands behind ``Q1 |``: the steps and the answer. ``cut``: the answer was cut off, so its last line does not count."""
    out: dict[int, str] = {}
    lines = said.rstrip().split("\n")
    for ln in lines[:-1] if cut else lines:
        m = re.match(r"\s*[-*|]*\s*\**Q(\d+)\**\s*[|:.)](.*)$", ln)
        if m and 0 < int(m[1]) <= n and (rest := m[2].strip().removesuffix("|").strip()):
            out[int(m[1])] = rest
    return out


_LEAD = re.compile(r"^(?:so |thus |then )?(?:the )?(?:final |expected |right |correct |returned )?(?:what|answer|value|result|text|it)\s*(?:is|=+|:|(?:would|must|should|has to|will) be)\s*", re.I)
_WORDS = {"true": "True", "false": "False", "none": "None", "null": "None"}


def _readings(answer: str) -> list[str]:
    """What the answer can mean, the most literal one first. The last part is the answer, but a value can contain the separator."""
    parts = [answer.rsplit("|", 1)[-1], *([answer.split("|", 1)[1]] if answer.count("|") > 1 else [])]
    out = []
    for x in parts:
        x = x.strip().strip("`*").strip()
        out.append(x)
        x = _LEAD.sub("", x).strip().strip("`*").strip()
        out += [x, re.sub(r"(?<=['\")\]}\d])\.$", "", x), re.sub(r"(?<=\S)\s+\([^()]*\)\.?$", "", x)]
        out += [x.rsplit(m, 1)[1].strip() for m in ("=", "\u2192", "->") if m in x]  # the last step of a calculation
        out += [_WORDS[x.lower()]] if x.lower() in _WORDS else []
        out += [x.replace(",", "")] if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+\.\d+", x) else []
    return [x for x in dict.fromkeys(out) if x]


def shown(answer: str) -> str:
    return " ".join((_readings(answer) or [""])[0].split())[:200]


def _is_error(name: str, wanted: str) -> bool:
    """Would ``pytest.raises(wanted)`` accept this error? Classes of the project are compared by their name only."""
    if name == wanted or wanted in ("Exception", "BaseException"):
        return True
    a, b = getattr(builtins, name, None), getattr(builtins, wanted, None)
    return isinstance(a, type) and isinstance(b, type) and issubclass(a, b)


def decide(q: Question, answer: str) -> str | None:
    """Who is wrong? ``None`` if the answer cannot be read, which says nothing about the test."""
    readings = _readings(answer)
    found = [v for r in readings if (v := _decide(q, r)) is not None]
    if sure := next((v for v in found if v != UNCLEAR), None):
        return sure
    if q.kind == "value" and readings and str(_value(q.expected)[1]) != str(_value(q.actual)[1]):
        there = {who for who, text in ((PROGRAM, q.expected), (TEST, q.actual)) if len(t := str(_value(text)[1] or "")) > 2 and t in readings[0] and isinstance(_value(text)[1], str)}
        if len(there) == 1:  # the answer is a sentence that names one of the two texts
            return there.pop()
        if len(readings[0].split()) > max(6, 2 * len(q.expected.split())):
            return None
    return found[0] if found else None


def _decide(q: Question, said: str) -> str | None:
    low = said.lower().strip(" .\"'")
    if low.startswith("not stated"):
        return UNSTATED
    if q.kind == "error":
        if re.match(r"(?:it )?(?:can(?:not|[’']t| not)|does(?: not|n[’']t)|no\b)", low):
            return TEST
        return PROGRAM if re.match(r"(?:it )?(?:can work|works?\b|yes\b)", low) else None
    if q.kind == "holds":
        return PROGRAM if re.match(r"(?:true|yes)\b", low) else TEST if re.match(r"(?:false|no)\b", low) else None
    if q.kind == "raises":
        if low in (NO_ERROR, "no", "none", "nothing", "no exception", "does not raise"):
            return TEST
        wanted = [w.split(".")[-1] for w in re.findall(r"[\w.]+", q.expected)]
        names = [n for n in re.findall(r"\b[A-Z]\w*", said) if n in wanted or n == q.actual or n.endswith(("Error", "Exception", "Exit", "Interrupt", "Iteration"))]
        if not names:
            return None
        return PROGRAM if any(_is_error(n, w) for n in names[:1] for w in wanted) else TEST if names[0] == q.actual else UNCLEAR
    return _compare(said, q.expected, q.actual)


def _compare(said: str, expected: str, actual: str) -> str | None:
    """A value is compared as a value first, then as a text without its quotation marks, then without regard to spaces, and at the end lists are
    taken for tuples. Whatever fits only one of the two decides."""
    (ks, vs), (ke, ve), (ka, va) = _value(said), _value(expected), _value(actual)
    if ke and ka and type(ve) is not type(va) and str in (type(ve), type(va)) and str(ve) == str(va) == said:
        return UNCLEAR  # 180 or '180'? Without quotation marks the answer does not say it
    ways = (
        lambda k, v, raw: ks and k and _equal(vs, v),
        lambda k, v, raw: said == v if k and isinstance(v, str) else said == raw,
        lambda k, v, raw: " ".join(said.split()) == " ".join(str(v if k and isinstance(v, str) else raw).split()) != "",
        lambda k, v, raw: ks and k and _flat(vs) == _flat(v),
        lambda k, v, raw: k and type(v) in (int, float) and (m := re.match(r"-?\d+(?:\.\d+)?(?= [A-Za-z%€$]+$)", said)) is not None and _equal(_value(m[0])[1], v),
    )
    for same in ways:
        a, b = same(ke, ve, expected), bool(actual) and same(ka, va, actual)
        if a and b:
            return UNCLEAR  # the output does not tell the two apart
        if a or b:
            return PROGRAM if a else TEST
    readable = ks or ke and isinstance(ve, str) or re.fullmatch(r"[A-Z]\w*(?:\(.*\))?", said) is not None
    return UNCLEAR if readable else None


def _flat(v: object) -> object:
    if isinstance(v, list | tuple):
        return tuple(_flat(x) for x in v)
    return {k: _flat(x) for k, x in v.items()} if isinstance(v, dict) else v


def corrected(text: str, q: Question) -> str | None:
    """The test file with what the program returned in the place of the expected value. Only for a value that was worked out again without
    seeing either, and led to exactly this. ``None`` if the output does not show the complete value, or if the place is used by other cases."""
    if q.kind != "value" or not q.where[0] or not q.actual or len(q.actual) > 200 or not _value(q.actual)[0]:
        return None
    try:
        value = ast.literal_eval(q.actual)
    except _BAD:
        return None
    rows = text.encode().split(b"\n")
    a, i, b, j = q.where
    if not 0 < a <= b <= len(rows):
        return None
    rows[a - 1 : b] = [rows[a - 1][:i] + repr(value).encode() + rows[b - 1][j:]]
    new = b"\n".join(rows).decode()
    try:
        ast.parse(new)
    except _BAD:
        return None
    return new if new != text else None
