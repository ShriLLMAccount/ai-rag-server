#!/usr/bin/env python3
"""How well does the coding agent find the files a task is about? Compares the repository map with the document search of RC4.

Corpus: a checkout of this repository (``--root``), without tests/fixtures. Tasks: tests/fixtures/repomap_eval/tasks.json.
No model is involved; the document search uses its default offline configuration (keywords and hash vectors).

* success@k: the expected file is among the first k files
* mrr: mean of 1/rank of the expected file (0 beyond the tenth)
* windows: what a request contains of the expected file if the model's context window has that size (answers of up to 4,096 tokens)
* callers: precision and recall of the places where a function is called, against a separate reading of all syntax trees

    git archive fc3209a | tar -x -C /tmp/rc4 && python scripts/eval_repomap.py --root /tmp/rc4 --out result.json
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
TASKS = ROOT / "tests" / "fixtures" / "repomap_eval" / "tasks.json"


def calls_of(root: Path, name: str) -> set[tuple[str, int]]:
    out = set()
    for f in root.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Call):
                fn = node.func
                if name == (fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""):
                    out.add((str(f.relative_to(root)), fn.end_lineno or node.lineno))
    return out


def score(ranks: list[int]) -> dict[str, float]:
    n = len(ranks) or 1
    return {
        "tasks": len(ranks),
        **{f"success@{k}": round(sum(1 for r in ranks if 0 < r <= k) / n, 3) for k in (1, 3, 5, 10)},
        "mrr": round(sum(1 / r for r in ranks if r) / n, 3),
    }


def in_windows(agent: Any, pid: str, tasks: list[dict[str, Any]], windows: list[int]) -> dict[str, Any]:
    """The requests that the agent would send for planning, and for a step whose plan names the right file."""
    from airag.agent import prompts
    from airag.agent.context import build, room_for_input
    from airag.db import dumps
    from airag.retrieval.chunking import estimate_tokens

    out: dict[str, Any] = {}
    b = agent.briefing
    for size in windows:
        room, _ = room_for_input(size, 4096)
        seen: dict[str, dict[str, int]] = {"plan": {}, "step": {}}
        used: dict[str, list[int]] = {"plan": [], "step": []}
        told = lost = 0
        for t in tasks:
            run = {"id": "none", "title": t["task"][:120], "request_text": t["task"], "spec_text": "", "spec_sha256": "", "kind": "feature",
                   "project_id": pid, "copy_id": pid}
            item = {"id": "none", "seq": 1, "title": t["task"][:120], "description": t["task"], "files_json": dumps(t["files"][:1])}
            for phase, role in (("plan", "planner"), ("step", "implementer")):
                system = prompts.system(role, tools=[*prompts.READ_TOOLS, *prompts.END_TOOLS], rules=b.rules(run, {}, repair=False))
                left = room - estimate_tokens(system) - 20
                parts = b.for_plan(run, {}, left) if phase == "plan" else b.for_work(run, {}, item, left, result=None, verdict=None)[0]
                built = build(parts, left)
                mode = next((p.mode for p in built.included if p.kind == "file" and p.ref in t["files"]), "")
                mode = mode or ("named" if any(f in built.text for f in t["files"]) else "missing")
                seen[phase][mode] = seen[phase].get(mode, 0) + 1
                used[phase].append(built.used + estimate_tokens(system))
                assert built.used <= left
                assert t["task"] in built.text
                wanted = {p.ref for p in parts if p.kind == "file"}
                got = {p.ref for p in built.included if p.kind == "file"}
                lost += len(wanted - got)
                told += len({x["ref"] for x in built.left_out} & (wanted - got))
        out[str(size)] = {**{k: dict(sorted(v.items())) for k, v in seen.items()}, "tokens_mean": {k: round(sum(v) / len(v)) for k, v in used.items()},
                          "files_left_out": lost, "of_them_recorded": told}
    return out


async def measure(root: Path, data: dict[str, Any], windows: list[int]) -> dict[str, Any]:
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import now

    tmp = Path(tempfile.mkdtemp(prefix="repomap-"))
    try:
        ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_JSON": "false"}))
        uid = ctx.auth.create_user("evaluser", "synthetic-password-1234").id
        pid = "p_" + "7" * 32
        ctx.db.execute(
            "INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
            (pid, uid, "eval", now(), now()),
        )
        ws = Path(ctx.workspace.ensure(pid))
        skip = shutil.ignore_patterns("fixtures", ".git", "__pycache__", ".venv", "node_modules")
        shutil.copytree(root, ws, dirs_exist_ok=True, ignore=skip)
        t0 = time.perf_counter()
        await ctx.retrieval.index_project(pid)
        t1 = time.perf_counter()
        repo = ctx.agent.repo
        repo.update(pid)
        t2 = time.perf_counter()
        repo.update(pid)
        t3 = time.perf_counter()
        files = len(repo.files(pid))
        rows: list[dict[str, Any]] = []
        took = {"map": 0.0, "search": 0.0}
        for t in data["tasks"]:
            row = {**t}
            t4 = time.perf_counter()
            mapped = [p for p, _, _ in repo.graph(pid).rank(t["task"], 10)]
            t5 = time.perf_counter()
            hits, _ = await ctx.retrieval.search([pid], t["task"], top_k=30)
            t6 = time.perf_counter()
            took["map"] += t5 - t4
            took["search"] += t6 - t5
            found = list(dict.fromkeys(h.path for h in hits))[:10]
            for how, got in (("map", mapped), ("search", found)):
                row[how] = min((got.index(f) + 1 for f in t["files"] if f in got), default=0)
                row[f"{how}_first"] = got[:3]
            rows.append(row)
        out: dict[str, Any] = {
            "files": files,
            "seconds": {
                "index_for_search": round(t1 - t0, 2),
                "map_first": round(t2 - t1, 2),
                "map_again": round(t3 - t2, 3),
                "rank_per_task": round(took["map"] / len(rows), 4),
                "search_per_task": round(took["search"] / len(rows), 4),
            },
            "splits": {},
        }
        for split in dict.fromkeys(r["split"] for r in rows):
            part = [r for r in rows if r["split"] == split]
            refs = {}
            for name in data["callers"][split]:
                true = calls_of(ws, name)
                got = {(r["path"], r["line"]) for r in repo.references(pid, name, 1000) if r["path"].endswith(".py")}
                refs[name] = {
                    "calls": len(true),
                    "recall": round(len(true & got) / max(1, len(true)), 3),
                    "found": len(got),  # also imports and uses that are not calls
                }
            out["splits"][split] = {
                "map": score([r["map"] for r in part]),
                "search": score([r["search"] for r in part]),
                "by_kind": {
                    k: {
                        how: score([r[how] for r in part if r["kind"] == k])["success@3"] for how in ("map", "search")
                    }
                    for k in sorted({r["kind"] for r in part})
                },
                "callers": refs,
            }
        if windows:
            out["windows"] = in_windows(ctx.agent, pid, data["tasks"], windows)
        out["rows"] = rows
        ctx.db.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--tasks", type=Path, default=TASKS)
    ap.add_argument("--windows", default="", help="context windows to try, for example 4096,8192,32768")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    out = asyncio.run(measure(a.root.resolve(), json.loads(a.tasks.read_text()), [int(x) for x in a.windows.split(",") if x]))
    if a.out:
        a.out.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    for r in out["rows"]:
        if not 0 < r["map"] <= 3:
            print(f"map rank {r['map']} (search {r['search']}): {r['task'][:80]} -> {r['files'][0]}; got {r['map_first']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
