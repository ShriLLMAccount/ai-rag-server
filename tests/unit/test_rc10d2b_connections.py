"""CODEX-27: ``with sqlite3.connect(...)`` ends a transaction and leaves the connection open. In the tests nothing may depend on when it is collected."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]


def left_open(source: str) -> list[int]:
    """Lines where a connection is made that the same function neither closes nor hands on."""
    found = []
    for f in ast.walk(ast.parse(source)):
        if not isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        text, parents = ast.unparse(f), {id(c): p for p in ast.walk(f) for c in ast.iter_child_nodes(p)}
        for n in ast.walk(f):
            if not (isinstance(n, ast.Call) and ast.unparse(n.func).endswith("sqlite3.connect")):
                continue
            p = parents[id(n)]
            if isinstance(p, ast.Tuple) and isinstance(parents[id(p)], ast.Assign):  # a, b = connect(), 1
                name = ast.unparse(parents[id(p)].targets[0].elts[p.elts.index(n)])  # type: ignore[attr-defined]
            else:
                name = ast.unparse(p.targets[0]) if isinstance(p, ast.Assign) else ""
            closed = bool(name) and any(x in text for x in (f"{name}.close()", f"closing({name})", f"return {name}", f"yield {name}"))
            if not (closed or isinstance(p, ast.Return) or (isinstance(p, ast.Call) and ast.unparse(p.func).endswith("closing"))):
                found.append(n.lineno)
    return sorted(set(found))


def test_defect_no_test_leaves_a_connection_open() -> None:
    found = {str(p.relative_to(TESTS)): lines for p in sorted(TESTS.rglob("*.py")) if (lines := left_open(p.read_text(encoding="utf-8")))}
    assert not found, found


@pytest.mark.parametrize(("body", "lines"), [
    ("with sqlite3.connect(x) as db:\n        db.execute('')", [2]), ("sqlite3.connect(x).execute('')", [2]), ("db = sqlite3.connect(x)", [2]),
    ("with contextlib.closing(sqlite3.connect(x)) as db, db:\n        db.execute('')", []), ("db = sqlite3.connect(x)\n    db.close()", []), ("return sqlite3.connect(x)", []),
])
def test_the_check_finds_what_it_is_for(body: str, lines: list[int]) -> None:
    assert left_open(f"def f(x):\n    {body}\n") == lines
