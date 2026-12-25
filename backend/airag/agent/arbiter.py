"""A test that was written from the task fails after the change. Who is wrong, the test or the program?

Both come from a model. In the recorded runs with a real model, four of five such tests were wrong themselves, and corrections bent a right
program to fit them. A model that is asked for a verdict blames the program even if its own calculation says otherwise. So it is asked only
what has to come out: it sees the task, the program as it was and the test up to the failing line, with the expectation hidden. What the
program returned is not shown either. The application compares the answer with both.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from .context import data_block
from .testing import Failure

MAX_QUESTIONS = 12
MAX_CORRECTIONS = 3  # of one test: after a corrected value it may fail at its next line
TEST, PROGRAM, UNSTATED, UNCLEAR = "test", "program", "unstated", "unclear"
WORDS = {
    TEST: "the task leads to what the program does, not to what the test expects",
    PROGRAM: "the task demands what the test expects",
    UNSTATED: "the task does not say what the test expects",
    UNCLEAR: "it is not clear who is wrong",
}


@dataclass
class Question:
    test: str
    kind: str  # value, holds, raises, error
    code: str
    ask: str
    expected: str = ""  # what the test wants, in Python
    actual: str = ""  # what the program did
    case: str = ""  # of a test with several sets of data
    quiet: bool = False  # the name of the case can contain what comes out, so it is not shown
    where: tuple[int, int, int, int] = (0, 0, 0, 0)  # the place of ``expected`` in the file: first line, column, last line, column (in bytes)


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    want = name.split("[")[0].split("::")[-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == want:
            return node
    return None


def _line(text: str, f: Failure, path: str, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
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


def _literal(node: ast.expr) -> bool:
    return not any(isinstance(x, ast.Name | ast.Attribute | ast.Subscript) and not isinstance(getattr(x, "ctx", None), ast.Store) for x in ast.walk(node) if x is not node or not isinstance(x, ast.Name)) and not isinstance(node, ast.Name)


def _until(body: list[ast.stmt], line: int) -> tuple[list[ast.stmt], ast.stmt | None]:
    """The statements up to the one that failed, and that one itself, also inside of ``with``, ``for`` and ``if``."""
    out: list[ast.stmt] = []
    for s in body:
        if s.lineno <= line <= (s.end_lineno or s.lineno):
            inner = getattr(s, "body", None)
            if inner and line >= inner[0].lineno and not isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                part, last = _until(inner, line)
                s.body = part or inner  # type: ignore[attr-defined]
                if last is not None:
                    if hasattr(s, "orelse"):
                        s.orelse = []
                    return [*out, s], last
            return [*out, s], s
        if s.lineno > line:
            break
        out.append(s)
    return out, None


def _values(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.Call]:
    """Arguments of a test that ``pytest.mark.parametrize`` gives, with the decorator that does it."""
    out: dict[str, ast.Call] = {}
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "parametrize" and len(d.args) > 1:
            for n in _names(d):
                out[n] = d
    return out


def _names(d: ast.Call) -> list[str]:
    a = d.args[0]
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return [n.strip() for n in a.value.split(",")]
    return [str(x.value) for x in a.elts if isinstance(x, ast.Constant)] if isinstance(a, ast.Tuple | ast.List) else []


def _hide(d: ast.Call, name: str, case: str) -> bool:
    """Leave only the row of the failing case, with ``WHAT`` in the place of this argument. False if the row is not certain."""
    names, rows, ids = _names(d), d.args[1], next((k.value for k in d.keywords if k.arg == "ids"), None)
    if not isinstance(rows, ast.List | ast.Tuple):
        return False
    hit = []
    for n, row in enumerate(rows.elts):
        param = isinstance(row, ast.Call) and isinstance(row.func, ast.Attribute) and row.func.attr == "param"
        cells = row.args if param else row.elts if len(names) > 1 and isinstance(row, ast.Tuple | ast.List) else [row]  # type: ignore[attr-defined]
        if len(cells) != len(names):
            return False
        own = next((k.value for k in row.keywords if k.arg == "id"), None) if param else None  # type: ignore[attr-defined]
        if own is None and isinstance(ids, ast.List | ast.Tuple) and n < len(ids.elts):
            own = ids.elts[n]
        called = str(own.value) if isinstance(own, ast.Constant) else "-".join(str(c.value) if isinstance(c, ast.Constant) else "?" for c in cells)
        if called == case:
            hit.append(cells)
    if len(rows.elts) != 1 and len(hit) != 1:
        return False
    cells = list(hit[0] if hit else cells)
    cells[names.index(name)] = ast.Name("WHAT", ast.Load())
    rows.elts = [ast.Tuple(cells, ast.Load()) if len(names) > 1 else cells[0]]
    d.keywords = []
    return True


def question(text: str, f: Failure, path: str, name: str) -> Question | None:
    """What to ask about one failing test. ``None`` if nothing can be asked about it."""
    q = _question(text, f, path, name)
    if q is not None and (m := re.search(r"\[(.*)\]$", f.test)) and not q.quiet:
        q.case = m[1][:100]
    return q


def _question(text: str, f: Failure, path: str, name: str) -> Question | None:
    said = " ".join(f.message.split("\n")[0].split())
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None
    fn = _function(tree, name)
    if fn is None:
        if "::" in name:
            return None
        found = re.findall(rf"{re.escape(path.rsplit('/', 1)[-1])}:(\d+)", f"{f.excerpt}\n{f.where}")  # the file could not be loaded
        node = next((n for n in tree.body if found and n.lineno <= int(found[0]) <= (n.end_lineno or n.lineno)), None)
        return Question(name, "error", ast.unparse(node), said) if node is not None else None
    line = _line(text, f, path, fn)
    if not line:
        return None
    if fn.body and isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant):
        fn.body = fn.body[1:] or [ast.Pass()]  # what the author says about the test is a claim
    fn.body, last = _until(fn.body, line)
    if last is None:
        return None
    if isinstance(last, ast.Assert):
        plain = re.match(r"(?:AssertionError: )?assert\b|AssertionError", said) is not None  # otherwise the program raised an error in this line
        last.msg = None
        t = last.test
        given = _values(fn)
        if isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq | ast.Is):
            sides = [t.left, t.comparators[0]]
            for i in (1, 0):
                if _literal(sides[i]) and not _literal(sides[1 - i]):
                    x = sides[i]
                    place = (x.lineno, x.col_offset, x.end_lineno or x.lineno, x.end_col_offset or 0)
                    last.test = ast.Compare(sides[1 - i], [ast.Eq()], [ast.Name("WHAT", ast.Load())])
                    m = re.match(r"(?:AssertionError: )?assert (.*?) (?:==|is) (.*)$", said)
                    return Question(name, "value", ast.unparse(fn), "", ast.unparse(sides[i]), m[2 - i][:300] if plain and m else "", where=place)
            for i in (1, 0):  # the expectation is one of the values with which the test is called
                x = sides[i]
                if isinstance(x, ast.Name) and x.id in given:
                    m = re.match(r"(?:AssertionError: )?assert (.*?) (?:==|is) (.*)$", said)
                    if not plain or not m or not _hide(given[x.id], x.id, (re.findall(r"\[(.*)\]$", f.test) or [""])[0]):
                        return None
                    last.test = ast.Compare(sides[1 - i], [ast.Eq()], [ast.Name("WHAT", ast.Load())])
                    return Question(name, "value", ast.unparse(fn), "", m[1 + i][:300], m[2 - i][:300], quiet=True)
        if plain:
            last.test = ast.Compare(t, [ast.Is()], [ast.Name("WHAT", ast.Load())])
            return Question(name, "holds", ast.unparse(fn), "", "True", "False")
    if isinstance(last, ast.With) and "DID NOT RAISE" in said:
        wanted = next((ast.unparse(x.context_expr.args[0]) for x in last.items if isinstance(x.context_expr, ast.Call) and x.context_expr.args), "an error")
        last.items = [ast.withitem(ast.Name("WHAT", ast.Load()))]
        return Question(name, "raises", ast.unparse(fn), "", wanted, "no error")
    return Question(name, "error", ast.unparse(fn), said)


_ASK = {
    "value": "Which value belongs in the place of WHAT?",
    "holds": "Which value belongs in the place of WHAT, True or False?",
    "raises": "Does what stands inside of `with WHAT` raise an error? Answer with the name of the error, or with: no error",
}


def render(questions: list[Question]) -> str:
    out = []
    for i, q in enumerate(questions, 1):
        shown = data_block("test code", q.code, f"the case {q.case}" if q.case else "")[0]
        if q.kind == "error":
            shown += "\n\nThe last line ended with this error:\n" + data_block("error", q.ask[:300])[0]
        ask = _ASK.get(q.kind) or (
            "Can this line work once the program does what the task says? Answer works if the program or the task"
            " brings everything that this line uses and the program should accept what it gets. Answer cannot work if the test uses names, arguments or data that"
            " neither the program has nor the task asks for, or if the program refuses its data for a good reason."
        )
        out.append(f"### Q{i}\n{shown}\n\n{ask}")
    return "\n\n".join(out)


def answers(said: str, n: int) -> dict[int, str]:
    out: dict[int, str] = {}
    for ln in said.split("\n"):
        m = re.match(r"\s*[-*|]*\s*\**Q(\d+)\**\s*[|:](.*)$", ln)
        if m and 0 < int(m[1]) <= n:
            out[int(m[1])] = m[2].rsplit("|", 1)[-1].strip().strip("`* ").strip()
    return out


def _value(text: str) -> tuple[bool, object]:
    try:
        return True, ast.literal_eval(text.strip())
    except (ValueError, SyntaxError, RecursionError, MemoryError, TypeError):
        return False, None


def _same(a: str, b: str) -> bool:
    """``a``: the answer. Models often write a text without its quotation marks."""
    (ka, va), (kb, vb) = _value(a), _value(b)
    if kb and isinstance(vb, str) and not (ka and isinstance(va, str)):
        return " ".join(a.split()) == " ".join(vb.split()) != ""
    if ka and kb:
        if isinstance(va, float) or isinstance(vb, float):
            return isinstance(va, int | float) and isinstance(vb, int | float) and abs(va - vb) < 1e-6
        return type(va) is type(vb) and va == vb
    x, y = (" ".join(s.replace('"', "'").split()) for s in (a, b))
    return bool(x) and x == y


def decide(q: Question, answer: str) -> str:
    low = answer.lower().strip(" .")
    if not low:
        return UNCLEAR
    if low.startswith("not stated"):
        return UNSTATED
    if q.kind == "error":
        return TEST if low.startswith("cannot") else PROGRAM if low.startswith("work") else UNCLEAR
    if q.kind == "raises":
        if low.startswith(("no error", "none", "no")):
            return TEST
        name = re.findall(r"\w+", answer)
        return PROGRAM if q.expected.split(".")[-1].strip("() ") in name or q.expected.startswith("(") else UNCLEAR
    if _same(answer, q.expected):
        return PROGRAM
    if _same(answer, q.actual):
        return TEST
    return UNCLEAR


def corrected(text: str, q: Question) -> str | None:
    """The test file with what the program returned in the place of the expected value. Only for a value that was worked out again without
    seeing either, and led to exactly this. ``None`` if the output does not show the complete value."""
    known, value = _value(q.actual)
    if q.kind != "value" or not q.where[0] or not known or "..." in q.actual or len(q.actual) > 200:
        return None
    rows = text.encode().split(b"\n")
    a, i, b, j = q.where
    if not 0 < a <= b <= len(rows):
        return None
    rows[a - 1 : b] = [rows[a - 1][:i] + repr(value).encode() + rows[b - 1][j:]]
    new = b"\n".join(rows).decode()
    try:
        ast.parse(new)
    except (SyntaxError, ValueError, RecursionError):
        return None
    return new if new != text else None
