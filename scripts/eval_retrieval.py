#!/usr/bin/env python3
"""Retrieval evaluation on the synthetic FleetDesk corpus (tests/fixtures/retrieval_eval).

Indexes the corpus into a throw-away data directory with the *default offline configuration* (hash embeddings,
which capture lexical overlap only) and reports, per search mode (keyword / vector / hybrid):

* success@1/3/5 - the share of queries where at least one expected file is in the top k;
* MRR - mean reciprocal rank of the first expected file;
* coverage@5 - for multi-file questions, the share of expected files found in the top 5;
* line accuracy - for queries that name an expected line, the share where a returned chunk of the expected file
  actually contains that line (citation accuracy);
* exclusion - the share of "unrelated document" queries where no forbidden file is in the top 3.

Everything is synthetic. A real semantic embedding model is NOT evaluated here (none is available offline); the
"conceptual" rows show exactly the gap such a model is meant to close. Run:  python scripts/eval_retrieval.py
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
FIXTURE = ROOT / "tests" / "fixtures" / "retrieval_eval"
MODES = ("keyword", "vector", "hybrid")


def _line_of(path: Path, needle: str) -> int | None:
    for i, line in enumerate(path.read_text().splitlines(), 1):
        if needle in line:
            return i
    return None


async def _run(top_k: int = 5) -> dict[str, Any]:
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import now

    tmp = Path(tempfile.mkdtemp(prefix="eval-"))
    try:
        ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_JSON": "false"}))
        u = ctx.auth.create_user("evaluser", "synthetic-password-1234")
        pid = "p_" + "7" * 32
        ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (pid, u.id, "eval", now(), now()))
        root = Path(ctx.workspace.ensure(pid))
        corpus = FIXTURE / "corpus"
        shutil.copytree(corpus, root, dirs_exist_ok=True)
        await ctx.retrieval.index_project(pid)
        queries = json.loads((FIXTURE / "queries.json").read_text())
        out: dict[str, Any] = {"queries": len(queries), "modes": {}}
        for mode in MODES:
            rows = []
            for q in queries:
                hits, _ = await ctx.retrieval.search([pid], q["query"], top_k=top_k, mode=mode)
                ranked: list[str] = []
                for h in hits:
                    if h.path not in ranked:
                        ranked.append(h.path)
                expect = q.get("expect", [])
                first = next((i + 1 for i, p in enumerate(ranked) if p in expect), None)
                row: dict[str, Any] = {"id": q["id"], "category": q["category"], "ranked": ranked[:top_k], "first": first,
                                       "n_expect": len(expect)}
                if expect:
                    row["coverage5"] = len(set(expect) & set(ranked[:5])) / len(expect)
                if q.get("line_contains"):
                    ln = _line_of(corpus / expect[0], q["line_contains"])
                    row["line_ok"] = any(h.path == expect[0] and h.start_line and h.end_line
                                         and h.start_line <= ln <= h.end_line for h in hits) if ln else False
                if q.get("forbid"):
                    row["excluded_ok"] = not (set(q["forbid"]) & set(ranked[:3]))
                if q.get("forbid_any"):
                    row["empty_ok"] = not hits
                rows.append(row)
            out["modes"][mode] = _summarise(rows)
        ctx.db.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pos = [r for r in rows if r["n_expect"]]

    def at(k: int) -> float:
        return sum(1 for r in pos if r["first"] and r["first"] <= k) / len(pos)

    cats: dict[str, list[dict[str, Any]]] = {}
    for r in pos:
        cats.setdefault(r["category"], []).append(r)
    line = [r["line_ok"] for r in rows if "line_ok" in r]
    excl = [r["excluded_ok"] for r in rows if "excluded_ok" in r]
    empty = [r["empty_ok"] for r in rows if "empty_ok" in r]
    return {
        "success@1": round(at(1), 3), "success@3": round(at(3), 3), "success@5": round(at(5), 3),
        "mrr": round(sum(1 / r["first"] for r in pos if r["first"]) / len(pos), 3),
        "coverage@5": round(sum(r["coverage5"] for r in pos) / len(pos), 3),
        "line_accuracy": round(sum(line) / len(line), 3) if line else None,
        "exclusion": round(sum(excl) / len(excl), 3) if excl else None,
        "empty_on_irrelevant": round(sum(empty) / len(empty), 3) if empty else None,
        "by_category_success@3": {c: round(sum(1 for r in rs if r["first"] and r["first"] <= 3) / len(rs), 2)
                                  for c, rs in cats.items()},
        "misses_at_5": [r["id"] for r in pos if not r["first"] or r["first"] > 5],
        "rows": rows,
    }


def evaluate(top_k: int = 5) -> dict[str, Any]:
    return asyncio.run(_run(top_k))


def main() -> int:
    res = evaluate()
    print(f"queries: {res['queries']}  (synthetic FleetDesk corpus, hash embeddings = lexical only)\n")
    keys = ["success@1", "success@3", "success@5", "mrr", "coverage@5", "line_accuracy", "exclusion",
            "empty_on_irrelevant"]
    print(f"{'metric':22}" + "".join(f"{m:>10}" for m in MODES))
    for k in keys:
        print(f"{k:22}" + "".join(f"{str(res['modes'][m][k]):>10}" for m in MODES))
    print("\nsuccess@3 by category (hybrid):")
    for c, v in res["modes"]["hybrid"]["by_category_success@3"].items():
        print(f"  {c:34}{v}")
    print("\nmisses@5 per mode:")
    for m in MODES:
        print(f"  {m:8}{res['modes'][m]['misses_at_5']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
