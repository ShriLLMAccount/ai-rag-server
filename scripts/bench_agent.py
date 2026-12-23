#!/usr/bin/env python3
"""What the coding agent costs the application itself. No model and no sandbox are involved: a stand-in answers at once.

    python scripts/bench_agent.py [--json out.json] [--quick]

Each part runs in its own process with its own temporary data directory. The numbers describe the machine they were measured on.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests"), str(ROOT / "scripts")]

PARTS = ("idle", "runs", "repeated", "repo", "history", "many_runs", "memory", "patch", "clients")


def ms(xs: list[float]) -> dict[str, float]:
    xs = sorted(xs)
    return {"p50_ms": round(statistics.median(xs) * 1000, 2), "p95_ms": round(xs[min(len(xs) - 1, int(len(xs) * 0.95))] * 1000, 2)}


def times(fn: Any, n: int) -> dict[str, float]:
    out = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t0)
    return ms(out)


def peak_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def rss_mb() -> float:
    pages = int(Path("/proc/self/statm").read_text().split()[1])
    return round(pages * os.sysconf("SC_PAGE_SIZE") / 1e6, 1)


class Lab:
    def __init__(self) -> None:
        from airag.config import load_settings
        from airag.core.context import build_context

        self.tmp = Path(tempfile.mkdtemp(prefix="airag-bench-"))
        self.settings = load_settings(env={"AIRAG_DATA_DIR": str(self.tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR"})
        self.ctx = build_context(self.settings)

    def harness(self) -> Any:
        from fixtures.agent_harness import Harness

        return Harness(self.ctx, sandbox=False)

    def db_kb(self) -> float:
        db = self.ctx.db
        return round((db.scalar("PRAGMA page_count") - db.scalar("PRAGMA freelist_count")) * db.scalar("PRAGMA page_size") / 1024, 1)

    def close(self) -> None:
        self.ctx.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


async def whole_run(h: Any, project: Any) -> dict[str, Any]:
    run = await h.settle(h.create(project))
    for _ in range(3):
        if run["state"] == "COMPLETED":
            break
        run = await h.go(run, **({"propose_only": True} if run["state"] == "AWAITING_FINAL_APPROVAL" else {}))
    assert run["state"] == "COMPLETED", (run["state"], run["reason"])
    return run


async def idle(lab: Lab, quick: bool) -> dict[str, Any]:
    """The application without any work: memory, and processor time of the scheduler."""
    await lab.ctx.startup(background=True)
    await asyncio.sleep(1)
    c0, t0 = time.process_time(), time.monotonic()
    await asyncio.sleep(3 if quick else 10)
    out = {"rss_mb": rss_mb(), "cpu_percent": round(100 * (time.process_time() - c0) / (time.monotonic() - t0), 2)}
    await lab.ctx.shutdown()
    return out


async def runs(lab: Lab, quick: bool) -> dict[str, Any]:
    """The application's share of a complete run (plan, one change, result) with four decisions."""
    from fixtures.agent_harness import FIX, PLAN

    h = lab.harness()
    project, took = h.project(), []
    before = None
    n = 5 if quick else 30
    for i in range(n):
        h.model(PLAN, FIX)
        t0 = time.perf_counter()
        run = await whole_run(h, project)
        took.append(time.perf_counter() - t0)
        if i == 0:
            before = lab.db_kb()
    return {**ms(took), "requests": run["usage"]["requests"], "db_kb_per_run": round((lab.db_kb() - before) / (n - 1), 1), "peak_mb": peak_mb()}


async def repeated(lab: Lab, quick: bool) -> dict[str, Any]:
    """Does memory grow with the number of finished runs?"""
    from fixtures.agent_harness import FIX, PLAN

    h, sizes = lab.harness(), []
    project = h.project()
    step = 10 if quick else 50
    for _ in range(4):
        for _ in range(step):
            h.model(PLAN, FIX)
            await whole_run(h, project)
        sizes.append(rss_mb())
    left = [p for p in lab.settings.workspaces_dir.iterdir() if p.name != project["id"]]
    return {"rss_mb_after_each_" + str(step): sizes, "copies_left_on_disk": len(left)}


async def repo(lab: Lab, quick: bool) -> dict[str, Any]:
    from bench_scale import write_corpus

    out = {}
    for n in (100, 500) if quick else (100, 1000, 5000):
        h = lab.harness()
        p = h.project({})
        root = Path(lab.ctx.workspace.root(p["id"]))
        write_corpus(root, n)
        service = lab.ctx.agent.engine.repo
        t0 = time.perf_counter()
        service.update(p["id"])
        first = time.perf_counter() - t0
        again = times(lambda p=p, service=service: service.update(p["id"]), 3)
        some = min(root.rglob("*.py"))  # noqa: ASYNC240 - nothing else runs here
        some.write_text(some.read_text() + "\n\ndef added():\n    return 1\n")
        t0 = time.perf_counter()
        service.update(p["id"])
        one = time.perf_counter() - t0
        graph = service.graph(p["id"])
        rank = times(lambda graph=graph: graph.rank("limit of the cobalt anchor adjust", 10), 20)
        t0 = time.perf_counter()
        h.model("{}")
        run = h.create(p)
        await lab.ctx.agent.engine._analyzing(lab.ctx.agent.row(h.user, run["id"])) if run["state"] == "ANALYZING" else None
        out[f"{n}_files"] = {"first_s": round(first, 2), "unchanged": again, "one_changed_s": round(one, 3), "rank": rank}
        h.agent.cancel(h.user, run["id"])
    return {**out, "peak_mb": peak_mb()}


def _finished(lab: Lab, h: Any, project: Any, n: int, *, events: int = 20, steps: int = 6) -> str:
    """Rows of finished runs, written directly."""
    from airag.db import new_id, now

    db, rid = lab.ctx.db, ""
    base = dict(db.one("SELECT * FROM agent_runs LIMIT 1") or {})
    with db.tx() as c:
        for _ in range(n):
            rid = new_id("ar_")
            row = {**base, "id": rid, "copy_id": None, "test_copy_id": None}
            c.execute(f"INSERT INTO agent_runs({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))  # noqa: S608
            c.executemany("INSERT INTO agent_events(run_id, at, type, message) VALUES (?,?,?,?)",
                          [(rid, now(), "note", "something happened in this run " * 3)] * events)
            c.executemany("INSERT INTO agent_steps(id, run_id, seq, phase, kind, status, output_text, started_at) VALUES (?,?,?,?,?,?,?,?)",
                          [(new_id("as_"), rid, i + 10, "GENERATING", "model", "done", "x" * 4000, now()) for i in range(steps)])
    return rid


async def history(lab: Lab, quick: bool) -> dict[str, Any]:
    """Opening one run with a very long history."""
    from fixtures.agent_harness import FIX, PLAN

    h = lab.harness()
    p = h.project()
    h.model(PLAN, FIX)
    await whole_run(h, p)
    rid = _finished(lab, h, p, 1, events=500 if quick else 5000, steps=100 if quick else 1000)
    a = lab.ctx.agent
    return {"get": times(lambda: a.get(h.user, rid), 20), "events_page": times(lambda: a.events(h.user, rid), 10),
            "steps_page": times(lambda: a.steps(h.user, rid), 10), "report": times(lambda: a.report(h.user, rid), 3), "peak_mb": peak_mb()}


async def many_runs(lab: Lab, quick: bool) -> dict[str, Any]:
    """The overview, the badge that every page asks for, and a start of the application, with many stored runs."""
    from airag.core.context import build_context
    from fixtures.agent_harness import FIX, PLAN

    h, out = lab.harness(), {}
    p = h.project()
    h.model(PLAN, FIX)
    await whole_run(h, p)
    done = 1
    for n in (100, 500) if quick else (100, 1000, 5000):
        _finished(lab, h, p, n - done)
        done = n
        a = lab.ctx.agent
        out[f"{n}_runs"] = {"list": times(lambda a=a: a.list_runs(h.user, None, limit=100, offset=0), 10), "waiting": times(lambda a=a: a.waiting(h.user), 50),
                            "schedule": times(a.engine.schedule, 50), "db_mb": round(lab.db_kb() / 1024, 1)}
    lab.ctx.db.close()
    t0 = time.perf_counter()
    lab.ctx = build_context(lab.settings)
    await lab.ctx.startup(background=False)
    return {**out, "start_of_the_application_s": round(time.perf_counter() - t0, 2)}


async def memory(lab: Lab, quick: bool) -> dict[str, Any]:
    from bench_scale import WORDS

    h, rnd = lab.harness(), random.Random(3)  # noqa: S311 - reproducible test data
    p, m = h.project(), lab.ctx.agent.memory
    for i in range(200 if quick else 2000):
        m.add(p["id"], "convention" if i % 9 == 0 else "limitation", f"Rule {i}: " + " ".join(rnd.choices(WORDS, k=20)), "user")
    return {"select_of_2000": times(lambda: m.select(p["id"], "limit of the cobalt anchor", 800), 20), "list": times(lambda: m.list(p["id"]), 10)}


async def patch(lab: Lab, quick: bool) -> dict[str, Any]:
    """Checking a proposal: one edit in a file of 5,000 lines, and twenty new files."""
    from airag.agent import proposal

    big = "".join(f"def f{i}(x):\n    y = x + {i}\n    return y\n\n\n" for i in range(1000))
    edit = [{"path": "a.py", "action": "edit", "edits": [("    y = x + 500\n    return y", "    y = x + 501\n    return y")]}]
    new = [{"path": f"n{i}.py", "action": "create", "content": big[:20_000].rsplit("def", 1)[0]} for i in range(20)]
    b = proposal.Boundaries(max_files=50, max_changed_lines=100_000)
    ok = proposal.check(edit, lambda p: big, b)
    assert not ok.errors, ok.errors
    return {"edit_in_5000_lines": times(lambda: proposal.check(edit, lambda p: big, b), 10), "twenty_new_files": times(lambda: proposal.check(new, lambda p: None, b), 5)}


async def clients(lab: Lab, quick: bool) -> dict[str, Any]:
    """Pages that ask for the state of a run while others do the same, over real HTTP. Then: how fast a run is cancelled."""
    import httpx

    from airag.api.app import create_app
    from fixtures.agent_harness import PLAN
    from fixtures.servers import LiveServer

    h = lab.harness()
    h.model(PLAN, first_token_delay_s=60)
    run = h.create(h.project())
    lab.ctx.api_limiter.limit = 10**9  # more requests than a person's pages would send
    app = create_app(lab.ctx, background=True)
    out: dict[str, Any] = {}
    with LiveServer(app) as srv:
        async with httpx.AsyncClient(base_url=srv.url, timeout=30, limits=httpx.Limits(max_connections=64)) as c:
            r = await c.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"})
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            for users in (1, 20):
                took: list[float] = []

                async def page(took: list[float] = took) -> None:
                    for _ in range(10 if quick else 40):
                        t0 = time.perf_counter()
                        (await c.get(f"/api/agent/runs/{run['id']}/state")).raise_for_status()
                        took.append(time.perf_counter() - t0)

                t0 = time.perf_counter()
                await asyncio.gather(*(page() for _ in range(users)))
                out[f"{users}_clients"] = {**ms(took), "per_s": round(len(took) / (time.perf_counter() - t0))}
            t0 = time.perf_counter()
            (await c.post(f"/api/agent/runs/{run['id']}/cancel")).raise_for_status()
            while run["id"] in lab.ctx.agent.engine._running:  # noqa: ASYNC110 - measured from outside
                await asyncio.sleep(0.005)
            out["cancel_during_a_request_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return {**out, "rss_mb": rss_mb()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", default="")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--part", choices=PARTS)
    a = ap.parse_args()
    if a.part:
        logging.disable(logging.WARNING)
        lab = Lab()
        try:
            print(json.dumps(asyncio.run(globals()[a.part](lab, a.quick))))
        finally:
            lab.close()
        return 0
    result = {}
    for part in PARTS:
        r = subprocess.run([sys.executable, __file__, "--part", part, *(["--quick"] if a.quick else [])], capture_output=True, text=True, check=False)
        result[part] = json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else {"failed": r.stderr[-600:]}
        print(part, json.dumps(result[part]), flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps(result, indent=1) + "\n")
    return 1 if any("failed" in v for v in result.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
