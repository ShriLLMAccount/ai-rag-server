"""Measure how the modules of the application import each other: edges, circles (with imports inside functions too), fan-in, fan-out.

A measurement, no test of a defect: PASS means that no circle exists when the modules are loaded.
Run:  AIRAG_SRC=<checkout> python import_graph.py      (no dependencies, nothing of the application is executed)
"""
from __future__ import annotations

import ast
import collections
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3]) / "backend"
sys.setrecursionlimit(9999)
RANK = {"top": 3, "deferred": 2, "typing": 1}
mods: dict[str, Path] = {}
for p in (SRC / "airag").rglob("*.py"):
    if "evaluation/data" in p.as_posix() or "sample/project" in p.as_posix():
        continue  # programs for the evaluation, not parts of the application
    mods[".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__")] = p
edges: dict[str, dict[str, str]] = collections.defaultdict(dict)


def add(a: str, b: str, kind: str) -> None:
    while b not in mods and "." in b:
        b = b.rsplit(".", 1)[0]
    if b in mods and b not in (a, "airag") and RANK[kind] > RANK.get(edges[a].get(b, ""), 0):
        edges[a][b] = kind


def visit(node: ast.AST, kind: str, module: str, package: str) -> None:
    for c in ast.iter_child_nodes(node):
        k = "deferred" if isinstance(c, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) and kind == "top" else kind
        if isinstance(c, ast.If) and "TYPE_CHECKING" in ast.dump(c.test):
            k = "typing"
        if isinstance(c, ast.Import):
            for a in c.names:
                if a.name.startswith("airag"):
                    add(module, a.name, k)
        elif isinstance(c, ast.ImportFrom):
            if c.level:
                up = package.split(".")
                base = ".".join(up[: len(up) - c.level + 1] + ([c.module] if c.module else []))
            elif (c.module or "").startswith("airag"):
                base = c.module or ""
            else:
                continue
            for a in c.names:
                add(module, f"{base}.{a.name}", k)
        else:
            visit(c, k, module, package)


def circles(nodes: list[str], after: dict[str, set[str]]) -> list[list[str]]:
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    out: list[list[str]] = []

    def go(v: str) -> None:
        index[v] = low[v] = len(index)
        stack.append(v)
        for w in after.get(v, ()):
            if w not in index:
                go(w)
                low[v] = min(low[v], low[w])
            elif w in stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            i = stack.index(v)
            if len(stack) - i > 1:
                out.append(sorted(stack[i:]))
            del stack[i:]

    for v in nodes:
        if v not in index:
            go(v)
    return out


for m, p in mods.items():
    visit(ast.parse(p.read_text(encoding="utf-8")), "top", m, m if p.name == "__init__.py" else m.rsplit(".", 1)[0])
at_import: list[list[str]] = []
for name, kinds in (("when loaded", {"top"}), ("with imports inside functions", {"top", "deferred"}), ("with imports for types", set(RANK))):
    after = {a: {b for b, k in e.items() if k in kinds} for a, e in edges.items()}
    found = circles(list(mods), after)
    packages: dict[str, set[str]] = collections.defaultdict(set)
    for a, bs in after.items():
        for b in bs:
            if a.split(".")[1] != b.split(".")[1]:
                packages[a.split(".")[1]].add(b.split(".")[1])
    print(f"{name}: {sum(map(len, after.values()))} edges, {len(found)} circles of modules {[len(x) for x in found]},"
          f" of packages {[len(x) for x in circles(sorted({m.split('.')[1] for m in mods if '.' in m}), packages)]}")
    at_import = at_import or (found if name == "when loaded" else [])
real = {a: [b for b, k in e.items() if k != "typing"] for a, e in edges.items()}
print(f"{len(mods)} modules")
print("imported by most:", collections.Counter(b for bs in real.values() for b in bs).most_common(10))
print("import most:", sorted(((len(b), a) for a, b in real.items()), reverse=True)[:10])
print("PASS" if not at_import else "DEFECT", "circles when the modules are loaded:", at_import)
