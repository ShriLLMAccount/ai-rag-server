#!/usr/bin/env python3
"""Measure indexing and retrieval at several corpus sizes, for this tree or another one (RC3 vs RC4).

    python scripts/bench_scale.py --docs 100,1000,3000,10000 [--tree /path/to/rc3] [--json out.json]
    python scripts/bench_scale.py --vectors 100000 --dim 768          # memory and time of a large embedding cache
    python scripts/bench_scale.py --turns 10,200,1000                 # the application's share of a chat turn

Every size runs in its own process, so the peak memory belongs to that size alone. The corpus is generated from a fixed
seed: Markdown pages, Python modules and configuration files with shared vocabulary, about 1.5 KB each. Numbers describe
the machine they were measured on; compare trees on the same idle machine only.
"""

from __future__ import annotations

import argparse
import asyncio
import compileall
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
WORDS = ("harbour ledger relay beacon orchard packet lantern segment archive cobalt meadow signal turbine gravel "
         "compass velvet anchor thimble quarry saddle copper willow barrel kettle marble cinder").split()


def write_corpus(root: Path, n: int) -> None:
    rnd = random.Random(7)  # noqa: S311 - reproducible test data
    for i in range(n):
        d = root / f"part{i % 40:02d}"
        d.mkdir(parents=True, exist_ok=True)
        a, b, c = (rnd.choice(WORDS) for _ in range(3))
        if i % 10 < 6:
            body = [f"# The {a} {b} number {i}\n"]
            for s in range(3):
                body.append(f"## {rnd.choice(WORDS).title()} rules {s}\n")
                body += [" ".join(rnd.choices(WORDS, k=9)) + f" is limited to {rnd.randint(2, 900)} units." for _ in range(4)]
            (d / f"{a}_{b}_{i}.md").write_text("\n".join(body) + "\n")
        elif i % 10 < 9:
            body = [f'"""The {a} {b} module."""\n']
            for s in range(4):
                body.append(f"def {rnd.choice(WORDS)}_{rnd.choice(WORDS)}_{i}_{s}(value: int) -> int:\n"
                            f'    """Adjust the {rnd.choice(WORDS)} of a {c}."""\n    limit = {rnd.randint(2, 900)}\n'
                            f"    return min(value * {rnd.randint(2, 9)}, limit)\n\n")
            (d / f"{a}_{i}.py").write_text("\n".join(body))
        else:
            (d / f"{a}_{i}.toml").write_text(f"[{a}]\n" + "".join(f"{rnd.choice(WORDS)}_{k} = {rnd.randint(1, 999)}\n"
                                                                  for k in range(25)))


def peak_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1)


async def one_size(tree: Path, n: int) -> dict[str, Any]:
    sys.path.insert(0, str(tree / "backend"))
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import new_id, now

    logging.disable(logging.WARNING)
    tmp = Path(tempfile.mkdtemp(prefix="airag-scale-"))
    out: dict[str, Any] = {"documents": n}
    try:
        ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR"}))
        ctx.auth.create_user("bench", "synthetic-password-1234")
        pid = new_id("p_")
        ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (pid, ctx.db.scalar("SELECT id FROM users"), "bench", now(), now()))
        root = ctx.settings.workspaces_dir / pid
        write_corpus(root, n)
        out["rss_before_mb"] = peak_mb()

        async def timed(label: str) -> dict[str, Any]:
            cpu, t0 = time.process_time(), time.monotonic()
            r = await ctx.retrieval.index_project(pid)
            out[label] = {"s": round(time.monotonic() - t0, 2), "cpu_s": round(time.process_time() - cpu, 2)}
            return r

        await timed("index_full")
        out["index_full"]["docs_per_s"] = round(n / max(out["index_full"]["s"], 1e-6))
        out["chunks"] = ctx.db.scalar("SELECT COUNT(*) FROM chunks")
        out["db_mb"] = round(sum(f.stat().st_size for f in (tmp / "data").rglob("*.db*")) / 1e6, 1)
        out["rss_indexed_mb"] = peak_mb()
        await timed("index_unchanged")
        files = sorted(root.rglob("*.md"))
        for f in files[:5]:
            f.write_text(f.read_text() + "\nOne more sentence about the lantern.\n")
        files[5].unlink()
        files[6].rename(files[6].with_name("renamed.md"))
        await timed("index_5_changed_1_deleted_1_renamed")
        rnd = random.Random(11)  # noqa: S311
        queries = [f"what is the {rnd.choice(WORDS)} limit of the {rnd.choice(WORDS)} {rnd.choice(WORDS)} rules"
                   for _ in range(60)]
        await ctx.retrieval.search([pid], "warm up lantern")
        for mode in ("keyword", "vector", "hybrid"):
            lat = []
            for q in queries:
                t0 = time.monotonic()
                await ctx.retrieval.search([pid], q, mode=mode)
                lat.append((time.monotonic() - t0) * 1000)
            out[f"search_{mode}_ms"] = {"p50": pct(lat, 0.5), "p95": pct(lat, 0.95)}
        lat = []

        async def worker(qs: list[str]) -> None:
            for q in qs:
                t0 = time.monotonic()
                await ctx.retrieval.search([pid], q)
                lat.append((time.monotonic() - t0) * 1000)

        t0 = time.monotonic()
        await asyncio.gather(*(worker(queries[i::8]) for i in range(8)))
        out["search_8_parallel"] = {"p50_ms": pct(lat, 0.5), "p95_ms": pct(lat, 0.95),
                                    "per_s": round(len(lat) / (time.monotonic() - t0))}
        out["peak_rss_mb"] = peak_mb()
        await ctx.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def vectors(tree: Path, n: int, dim: int) -> dict[str, Any]:
    sys.path.insert(0, str(tree / "backend"))
    import numpy as np

    from airag.db import Database
    from airag.db.migrate import migrate
    from airag.retrieval.search import VectorCache, vector_search

    tmp = Path(tempfile.mkdtemp(prefix="airag-vec-"))
    try:
        db = Database(tmp / "v.db")
        migrate(db)
        c = db.conn
        c.execute("PRAGMA foreign_keys = OFF")
        rng = np.random.default_rng(3)
        c.execute("INSERT INTO documents(id, project_id, source, source_ref, path, status, chunk_count, embedding_key,"
                  " created_at, updated_at) VALUES ('d', 'p', 's', 'r', 'd.md', 'indexed', ?, 'k', 0, 0)", (n,))
        c.execute("INSERT INTO index_state(project_id, version, embedding_model_key) VALUES ('p', 1, 'k')")
        for start in range(0, n, 5000):  # in blocks, so that the generator does not set the peak
            m = rng.standard_normal((min(5000, n - start), dim), dtype=np.float32)
            c.executemany("INSERT INTO chunks(id, document_id, project_id, ordinal, path, text) VALUES (?,'d','p',?,'d.md','x')",
                          [(start + i + 1, start + i) for i in range(len(m))])
            c.executemany("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector) VALUES (?,?,?,?,?)",
                          [(start + i + 1, "p", "k", dim, m[i].tobytes()) for i in range(len(m))])
        c.commit()
        before = peak_mb()
        cache, q = VectorCache(4096 * 1024 * 1024), rng.standard_normal(dim).tolist()
        t0 = time.monotonic()
        if len(vector_search(db, cache, ["p"], q, "k", 24)) != 24:
            raise RuntimeError("the vectors were not searched")
        load = time.monotonic() - t0
        lat = []
        for _ in range(20):
            t0 = time.monotonic()
            vector_search(db, cache, ["p"], q, "k", 24)
            lat.append((time.monotonic() - t0) * 1000)
        return {"vectors": n, "dim": dim, "matrix_mb": round(n * dim * 4 / 1e6, 1), "rss_before_load_mb": before,
                "peak_rss_mb": peak_mb(), "first_search_s": round(load, 2), "search_ms": {"p50": pct(lat, 0.5), "p95": pct(lat, 0.95)}}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def conversations(tree: Path, turns: int) -> dict[str, Any]:
    """Time of a chat turn without the model: search, prompt, check, storage. The provider answers at once with one
    sentence, so this is what the application adds. ``turns``: earlier questions in the conversation."""
    sys.path.insert(0, str(tree / "backend"))
    sys.path.insert(0, str(tree / "tests"))  # its own: the one of another version may need what this version does not have
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import new_id
    from fixtures.scripted_provider import install

    logging.disable(logging.WARNING)
    tmp = Path(tempfile.mkdtemp(prefix="airag-chat-"))
    out: dict[str, Any] = {"earlier_turns": turns}
    try:
        ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR",
                                               "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_API_RATE_PER_MINUTE": "100000"}))
        ctx.auth.create_user("bench", "synthetic-password-1234")
        install(ctx, "llm", ["The lantern limit is limited to 45 units [1]."])
        with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
            c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={
                "username": "bench", "password": "synthetic-password-1234"}).json()["csrf_token"]
            pid = c.post("/api/projects", json={"name": "bench"}).json()["id"]
            write_corpus(ctx.settings.workspaces_dir / pid, 1000)
            c.post(f"/api/projects/{pid}/index")

            def conversation(settings: dict[str, Any]) -> str:
                return str(c.post("/api/conversations", json={"project_id": pid, "provider_id": "llm",
                                                              "settings": settings}).json()["id"])

            def turn(cid: str, i: int, times: list[float]) -> None:
                t0 = time.monotonic()
                r = c.post(f"/api/conversations/{cid}/messages", json={
                    "content": f"What is the {WORDS[i % len(WORDS)]} limit of the lantern rules?", "stream": False})
                times.append((time.monotonic() - t0) * 1000)
                if r.status_code != 200 or r.json()["status"] != "complete":
                    raise RuntimeError(r.text[:300])

            new = "grounding" in {r["name"].removesuffix("_json") for r in ctx.db.query("PRAGMA table_info(messages)")}
            for mode in ("assisted", "strict") if new else ("rc3",):
                cid = conversation({"grounding": mode} if new else {})
                turn(cid, 0, [])
                # Copies of a real stored turn, so that the earlier messages carry sources (and reports) like real ones.
                rows = [dict(r) for r in ctx.db.query("SELECT * FROM messages WHERE conversation_id = ? ORDER BY rowid", (cid,))]
                with ctx.db.tx() as db:
                    for i in range(1, turns):
                        for r in rows:
                            row = {**r, "id": new_id("m_"), "created_at": r["created_at"] + i * 1e-4}
                            db.execute(f"INSERT INTO messages({','.join(row)}) VALUES ({','.join('?' * len(row))})",  # noqa: S608
                                       tuple(row.values()))
                times: list[float] = []
                for i in range(15):
                    turn(cid, i, times)
                t0 = time.monotonic()
                size = len(c.get(f"/api/conversations/{cid}").content)
                out[mode] = {"turn_ms": {"p50": pct(times, 0.5), "p95": pct(times, 0.95)},
                             "open_ms": round((time.monotonic() - t0) * 1000, 1), "open_mb": round(size / 1e6, 2)}
            chats = [conversation({}) for _ in range(8)]
            times = []
            t0 = time.monotonic()
            with ThreadPoolExecutor(8) as ex:
                list(ex.map(lambda k: [turn(chats[k], i, times) for i in range(8)], range(8)))
            out["8_chats_at_once"] = {"p50_ms": pct(times, 0.5), "p95_ms": pct(times, 0.95),
                                      "turns_per_s": round(len(times) / (time.monotonic() - t0), 1)}
        out["peak_rss_mb"] = peak_mb()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", default=str(ROOT))
    ap.add_argument("--docs", default="")
    ap.add_argument("--vectors", type=int, default=0)
    ap.add_argument("--dim", type=int, default=768)
    ap.add_argument("--repeat", type=int, default=1, help="median of this many runs is printed; all are in --json")
    ap.add_argument("--json", default="")
    ap.add_argument("--turns", default="")
    ap.add_argument("--one-chat", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--one", type=int, default=0, help=argparse.SUPPRESS)
    a = ap.parse_args()
    tree = Path(a.tree).resolve()
    if a.one:
        print(json.dumps(asyncio.run(one_size(tree, a.one))))
        return 0
    if a.one_chat:
        print(json.dumps(conversations(tree, a.one_chat)))
        return 0
    compileall.compile_dir(tree / "backend", quiet=1)  # a new checkout and an old one begin with the same
    if a.turns:
        chats = []
        for n in a.turns.split(","):
            p = subprocess.run([sys.executable, "-W", "ignore", __file__, "--tree", str(tree), "--one-chat", n],
                               capture_output=True, text=True, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
            if p.returncode:
                print(p.stderr[-2000:], file=sys.stderr)
                return 1
            chats.append(json.loads(p.stdout.splitlines()[-1]))
            print(json.dumps(chats[-1]), flush=True)
        if a.json:
            Path(a.json).write_text(json.dumps({"tree": tree.name, "runs": chats}, indent=1) + "\n")
        return 0
    if a.vectors:
        r = vectors(tree, a.vectors, a.dim)
        print(json.dumps(r))
        if a.json:
            Path(a.json).write_text(json.dumps(r, indent=1) + "\n")
        return 0
    runs: list[dict[str, Any]] = []
    for n in (int(x) for x in a.docs.split(",")):
        for _ in range(a.repeat):
            p = subprocess.run([sys.executable, __file__, "--tree", str(tree), "--one", str(n)],
                               capture_output=True, text=True, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
            if p.returncode:
                print(p.stderr[-2000:], file=sys.stderr)
                return 1
            runs.append(json.loads(p.stdout.splitlines()[-1]))
        rs = [r for r in runs if r["documents"] == n]
        med = lambda f: statistics.median(f(r) for r in rs)  # noqa: E731,B023
        print(f"{n:>6} docs {rs[0]['chunks']:>6} chunks | index {med(lambda r: r['index_full']['s']):.1f} s, unchanged "
              f"{med(lambda r: r['index_unchanged']['s']):.2f} s, few changes "
              f"{med(lambda r: r['index_5_changed_1_deleted_1_renamed']['s']):.2f} s | p50 ms keyword "
              f"{med(lambda r: r['search_keyword_ms']['p50'])} vector {med(lambda r: r['search_vector_ms']['p50'])} hybrid "
              f"{med(lambda r: r['search_hybrid_ms']['p50'])} | 8 parallel {med(lambda r: r['search_8_parallel']['per_s'])}/s"
              f" | db {rs[0]['db_mb']} MB, peak {med(lambda r: r['peak_rss_mb'])} MB", flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps({"tree": tree.name, "runs": runs}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
