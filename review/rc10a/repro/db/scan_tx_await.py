"""Static check: is there an `await` (or async for/with) inside a `with ...tx(...)` block of async code?

One connection per thread and joined nesting mean that an await inside a transaction on the event loop would let another request
join, commit or roll back a foreign transaction. Run: AIRAG_SRC=<repo> python scan_tx_await.py
"""
import ast
import os
import pathlib

_up = pathlib.Path(__file__).resolve().parents
SRC = pathlib.Path(os.environ.get("AIRAG_SRC") or next((p for p in _up[2:4] if (p / "backend" / "airag").is_dir()), _up[2]))
blocks, bad = 0, []
for p in sorted((SRC / "backend" / "airag").rglob("*.py")):
    for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(n, ast.With) and any(isinstance(i.context_expr, ast.Call) and isinstance(i.context_expr.func, ast.Attribute)
                                           and i.context_expr.func.attr in ("tx", "transaction") for i in n.items):
            blocks += 1
            bad += [f"{p.relative_to(SRC)}:{x.lineno}" for s in n.body for x in ast.walk(s) if isinstance(x, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Yield)]
print(f"{blocks} transaction blocks")
print("DEFECT await inside a transaction: " + ", ".join(bad) if bad else "PASS no await/yield inside any transaction block")
