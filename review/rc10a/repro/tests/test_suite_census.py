"""Static census of the test suite (AST): what each test asserts, and patterns which can make a test unable to fail.

Purpose: count and list candidates only; every hit needs reading (a hit is not a defect).
Run: AIRAG_SRC=/path/to/copy python test_suite_census.py [--list CATEGORY]
"""
import ast
import collections
import os
import pathlib
import sys

ROOT = pathlib.Path(os.environ.get("AIRAG_SRC") or pathlib.Path(__file__).resolve().parents[2])
hits = collections.defaultdict(list)
per = collections.defaultdict(collections.Counter)
CHECKERS: dict = {}


def dotted(n):
    if isinstance(n, ast.Attribute):
        return dotted(n.value) + "." + n.attr
    return n.id if isinstance(n, ast.Name) else "?"


def has_check(fn, known):
    for n in ast.walk(fn):
        if isinstance(n, (ast.Assert, ast.Raise)):
            return True
        if isinstance(n, ast.Call):
            d = dotted(n.func)
            if d in ("pytest.raises", "pytest.fail") or d.split(".")[-1] in known or d.split(".")[-1].startswith("assert_"):
                return True
            if any(k.arg == "check" and isinstance(k.value, ast.Constant) and k.value.value is True for k in n.keywords):
                return True
    return False


files = sorted(p for p in (ROOT / "tests").rglob("*.py"))
trees = {p: ast.parse(p.read_text(encoding="utf-8")) for p in files}
known: set = set()
for _ in range(4):  # helpers which check, transitively
    for t in trees.values():
        for n in ast.walk(t):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("test_") and has_check(n, known):
                known.add(n.name)

tot = collections.Counter()
for p, t in trees.items():
    if "fixtures" in p.parts:
        continue
    rel = str(p.relative_to(ROOT))
    for fn in ast.walk(t):
        if not (isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test_")):
            continue
        tot["functions"] += 1
        where = f"{rel}:{fn.lineno} {fn.name}"
        asserts = [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]
        tot["asserts"] += len(asserts)
        if not has_check(fn, known):
            hits["no_check_at_all"].append(where)
        elif not asserts and not any(isinstance(n, ast.Call) and dotted(n.func) in ("pytest.raises", "pytest.fail") for n in ast.walk(fn)):
            hits["checks_only_in_helper"].append(where)
        parents = {c: q for q in ast.walk(fn) for c in ast.iter_child_nodes(q)}
        uncond = False
        for a in asserts:
            q, cond = parents.get(a), []
            while q is not None and q is not fn:
                if isinstance(q, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)):
                    cond.append(type(q).__name__)
                q = parents.get(q)
            uncond |= not cond
            if "If" in cond or "ExceptHandler" in cond:
                hits["assert_under_if_or_except"].append(f"{rel}:{a.lineno} {fn.name}")
            x = a.test
            src = ast.unparse(x)
            at = f"{rel}:{a.lineno} {src[:150]}"
            if isinstance(x, (ast.Constant, ast.Tuple)):
                hits["constant_assert"].append(at)
            if isinstance(x, ast.Compare) and len(x.comparators) == 1:
                if ast.dump(x.left) == ast.dump(x.comparators[0]):
                    hits["same_both_sides"].append(at)
                c = x.comparators[0]
                if isinstance(x.ops[0], ast.GtE) and isinstance(c, ast.Constant) and c.value == 0:
                    hits["ge_zero"].append(at)
                if isinstance(x.ops[0], ast.IsNot) and isinstance(c, ast.Constant) and c.value is None and len(asserts) == 1:
                    hits["only_is_not_none"].append(at)
            for b in ast.walk(x):
                if isinstance(b, ast.BoolOp) and isinstance(b.op, ast.Or) and b is x:
                    hits["assert_or"].append(at)
            if isinstance(x, ast.Call) and dotted(x.func) == "all":
                hits["assert_all(vacuous if empty)"].append(at)
        if asserts and not uncond and not any(isinstance(n, ast.Call) and dotted(n.func) in ("pytest.raises", "pytest.fail") for n in ast.walk(fn)):
            hits["every_assert_in_loop_or_branch"].append(where)
        for n in ast.walk(fn):
            if isinstance(n, ast.ExceptHandler) and all(isinstance(b, (ast.Pass, ast.Continue)) for b in n.body):
                hits["except_pass"].append(f"{rel}:{n.lineno} {fn.name}")
            if isinstance(n, ast.Call):
                d = dotted(n.func)
                if d == "contextlib.suppress":
                    hits["suppress"].append(f"{rel}:{n.lineno} {fn.name}")
                if d == "pytest.raises" and n.args and dotted(n.args[0]) in ("Exception", "BaseException") and not n.keywords:
                    hits["raises_Exception"].append(f"{rel}:{n.lineno} {fn.name}")
                if d in ("time.sleep", "asyncio.sleep"):
                    hits["sleep"].append(f"{rel}:{n.lineno} {fn.name} {ast.unparse(n)}")
                if d.endswith("monkeypatch.setattr") or d == "setattr" or d.split(".")[-1] in ("patch", "MagicMock", "Mock", "AsyncMock"):
                    hits["patch"].append(f"{rel}:{n.lineno} {fn.name} {ast.unparse(n)[:140]}")
                    per[rel]["patch"] += 1
            if isinstance(n, ast.Attribute) and n.attr.startswith("_") and not n.attr.startswith("__"):
                hits["private_attr"].append(f"{rel}:{n.lineno} {fn.name} {ast.unparse(n)[:80]}")
        # identical bodies
    # end file
bodies = collections.defaultdict(list)
for p, t in trees.items():
    if "fixtures" in p.parts:
        continue
    for fn in ast.walk(t):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test_"):
            b = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
            bodies["\n".join(ast.dump(s) for s in b) + repr([ast.dump(d) for d in fn.decorator_list])].append(f"{p.relative_to(ROOT)}:{fn.lineno} {fn.name}")
hits["identical_bodies"] = [" == ".join(v) for v in bodies.values() if len(v) > 1]

if "--list" in sys.argv:
    for h in hits[sys.argv[sys.argv.index("--list") + 1]]:
        print(h)
else:
    print("test functions", tot["functions"], "assert statements in them", tot["asserts"])
    for k, v in sorted(hits.items()):
        print(f"{len(v):5d} in {len({x.split(' ')[1] if ' ' in x else x for x in v}):4d} distinct names  {k}")
