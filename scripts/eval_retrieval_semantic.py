#!/usr/bin/env python3
"""Retrieval evaluation that compares keyword, lexical-hash, and (optionally) genuine semantic embeddings.

Fully synthetic data (``tests/fixtures/retrieval_eval_rc3`` "Tideline" and the older ``retrieval_eval`` "FleetDesk").
Default run needs no network and no model: it evaluates keyword, hash-vector and hash-hybrid only. Give it a real
embedding server to add the semantic configurations::

    python scripts/eval_retrieval_semantic.py --embed-url http://127.0.0.1:18082/v1 \\
        --embed-model nomic-embed-text-v1.5 --doc-prefix "search_document: " --query-prefix "search_query: " \\
        --embed-pid <pid of the embedding server, for its memory> --out result.json

Reported per configuration: success@1/3/5, MRR, recall@5 (share of the expected files found), precision@5 (share of
the distinct files in the top 5 that were expected), citation line accuracy, exclusion of unrelated documents, empty
answer on irrelevant queries, search latency (p50/p95, includes the query-embedding call), indexing time, and index
size. It also runs the dynamic scenarios (a modified file, a deleted file, another project that must stay isolated).

HONEST LIMITS: ~34 and 19 queries over ~19 and 13 files, written by the same process that wrote the retrieval code.
One query is 3-5 percentage points. Use it as a regression guard and a directional signal; do not read a benchmark
into it. Nothing here was tuned on these queries: the default weights are the pre-registered ones.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
FIX = ROOT / "tests" / "fixtures"
DATASETS = {"tideline": FIX / "retrieval_eval_rc3", "fleetdesk": FIX / "retrieval_eval"}


def _line_of(path: Path, needle: str) -> int | None:
    for i, line in enumerate(path.read_text().splitlines(), 1):
        if needle in line:
            return i
    return None


def _rss_mb(pid: int | None = None, key: str = "VmRSS") -> float | None:
    try:
        for line in Path(f"/proc/{pid or os.getpid()}/status").read_text().splitlines():
            if line.startswith(key + ":"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(round(p * (len(s) - 1))))], 1)


async def _build_ctx(tmp: Path, args: argparse.Namespace, semantic: bool) -> Any:
    from airag.config import load_settings
    from airag.core.context import build_context

    os.makedirs(tmp, exist_ok=True)
    env = {"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_JSON": "false", "AIRAG_SEED_SIMULATED_PROVIDER": "false"}
    if semantic:
        prov = tmp / "providers.toml"
        prov.write_text(
            '[[providers]]\nid = "emb"\nkind = "openai_compatible"\ndisplay_name = "emb"\nlocality = "local"\n'
            f'base_url = "{args.embed_url}"\napproved_classifications = ["public", "private"]\n'
            f'[providers.config]\ndefault_model = "{args.embed_model}"\ntrust_env_proxy = false\n'
            + (f'api_key_ref = "env:{args.embed_key_env}"\n' if args.embed_key_env else ""))
        env.update({"AIRAG_PROVIDERS_FILE": str(prov), "AIRAG_RETRIEVAL__EMBEDDER": "openai_compatible",
                    "AIRAG_RETRIEVAL__EMBEDDING_PROVIDER": "emb", "AIRAG_RETRIEVAL__EMBEDDING_MODEL": args.embed_model,
                    "AIRAG_RETRIEVAL__EMBEDDING_DOC_PREFIX": args.doc_prefix,
                    "AIRAG_RETRIEVAL__EMBEDDING_QUERY_PREFIX": args.query_prefix,
                    "AIRAG_RETRIEVAL__EMBEDDING_REVISION": args.revision})
    return build_context(load_settings(env=env))


def _project(ctx: Any, name: str) -> str:
    from airag.db import new_id, now

    u = ctx.db.one("SELECT id FROM users LIMIT 1") or None
    uid = u["id"] if u else ctx.auth.create_user("evaluser", "synthetic-password-1234").id
    pid = new_id("p_")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (pid, uid, name, now(), now()))
    return pid


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pos = [r for r in rows if r["n_expect"]]

    def at(k: int) -> float:
        return sum(1 for r in pos if r["first"] and r["first"] <= k) / len(pos)

    line = [r["line_ok"] for r in rows if "line_ok" in r]
    excl = [r["excluded_ok"] for r in rows if "excluded_ok" in r]
    empty = [r["empty_ok"] for r in rows if "empty_ok" in r]
    cats: dict[str, list[dict[str, Any]]] = {}
    for r in pos:
        cats.setdefault(r["category"], []).append(r)
    return {
        "success@1": round(at(1), 3), "success@3": round(at(3), 3), "success@5": round(at(5), 3),
        "mrr": round(sum(1 / r["first"] for r in pos if r["first"]) / len(pos), 3),
        "recall@5": round(sum(r["recall5"] for r in pos) / len(pos), 3),
        "precision@5": round(sum(r["precision5"] for r in pos) / len(pos), 3),
        "line_accuracy": round(sum(line) / len(line), 3) if line else None,
        "exclusion@3": round(sum(excl) / len(excl), 3) if excl else None,
        "empty_on_irrelevant": round(sum(empty) / len(empty), 3) if empty else None,
        "by_category_success@3": {c: round(sum(1 for r in rs if r["first"] and r["first"] <= 3) / len(rs), 2)
                                  for c, rs in cats.items()},
        "misses@5": [r["id"] for r in pos if not r["first"] or r["first"] > 5],
        "latency_ms_p50": _pct([r["ms"] for r in rows], 0.5), "latency_ms_p95": _pct([r["ms"] for r in rows], 0.95),
    }


async def _eval_mode(ctx: Any, pid: str, corpus: Path, queries: list[dict[str, Any]], mode: str,
                     top_k: int = 5) -> dict[str, Any]:
    rows = []
    for q in queries:
        t0 = time.perf_counter()
        hits, info = await ctx.retrieval.search([pid], q["query"], top_k=top_k, mode=mode)
        ms = (time.perf_counter() - t0) * 1000
        ranked: list[str] = []
        for h in hits:
            if h.path not in ranked:
                ranked.append(h.path)
        expect = q.get("expect", [])
        first = next((i + 1 for i, p in enumerate(ranked) if p in expect), None)
        row: dict[str, Any] = {"id": q["id"], "category": q["category"], "ranked": ranked, "first": first,
                               "n_expect": len(expect), "ms": ms}
        if expect:
            row["recall5"] = len(set(expect) & set(ranked[:5])) / len(expect)
            row["precision5"] = (len(set(expect) & set(ranked[:5])) / len(ranked[:5])) if ranked else 0.0
        if q.get("line_contains"):
            ln = _line_of(corpus / expect[0], q["line_contains"])
            row["line_ok"] = bool(ln) and any(h.path == expect[0] and h.start_line and h.end_line
                                              and h.start_line <= ln <= h.end_line for h in hits)
        if q.get("forbid"):
            row["excluded_ok"] = not (set(q["forbid"]) & set(ranked[:3]))
        if q.get("forbid_any"):
            row["empty_ok"] = not hits
        if info.get("vector_skipped"):
            row["vector_skipped"] = info["vector_skipped"]
        rows.append(row)
    return {**_metrics(rows), "rows": rows}


async def _top1_scores(ctx: Any, pid: str, queries: list[dict[str, Any]]) -> dict[str, list[float]]:
    """Top-1 cosine per query, split into queries that have an answer and those that do not (for calibration)."""
    from airag.retrieval.search import vector_search

    out: dict[str, list[float]] = {"relevant": [], "irrelevant": []}
    for q in queries:
        qv = await ctx.retrieval.embedder.embed_query(q["query"])
        notes: list[str] = []
        hits = await asyncio.to_thread(vector_search, ctx.db, ctx.retrieval.cache, [pid], qv,
                                       ctx.retrieval.embedder.key, 1, notes)
        if hits:
            out["relevant" if q.get("expect") else "irrelevant"].append(round(hits[0].score, 3))
    return out


async def _index_timed(ctx: Any, pid: str, corpus: Path) -> dict[str, Any]:
    root = Path(ctx.workspace.ensure(pid))
    shutil.copytree(corpus, root, dirs_exist_ok=True)
    t0 = time.perf_counter()
    stats = await ctx.retrieval.index_project(pid)
    secs = time.perf_counter() - t0
    emb_bytes = ctx.db.scalar("SELECT COALESCE(SUM(LENGTH(vector)), 0) FROM embeddings", (), 0)
    db_bytes = sum(f.stat().st_size for f in (ctx.settings.data_dir).glob("airag.db*") if f.is_file())
    return {"index_seconds": round(secs, 2), "files": stats["seen"], "chunks": stats["chunks"],
            "vector_bytes": int(emb_bytes), "db_bytes_total": db_bytes}


async def _dynamic_and_isolation(ctx: Any, pid_a: str, corpus: Path, other: Path, label: str) -> dict[str, Any]:
    """A modified file is found by its new content and not its old; a deleted file disappears; project B stays out."""
    res: dict[str, Any] = {}
    root_a = Path(ctx.workspace.ensure(pid_a))
    surcharge = root_a / "src/billing/surcharge_rules.py"
    surcharge.write_text(surcharge.read_text().replace("SURCHARGE_PER_POINT = 0.004",
                                                       "SURCHARGE_PER_POINT = 0.004\nQUARTZ_MARKER_GAMMA = 7"))
    await ctx.retrieval.index_project(pid_a)
    hits, _ = await ctx.retrieval.search([pid_a], "QUARTZ_MARKER_GAMMA", mode="keyword")
    res["modified_file_found_by_new_content"] = any(h.path.endswith("surcharge_rules.py") for h in hits)
    surcharge.write_text(surcharge.read_text().replace("QUARTZ_MARKER_GAMMA = 7", "NEBULA_MARKER_DELTA = 9"))
    await ctx.retrieval.index_project(pid_a)
    hits, _ = await ctx.retrieval.search([pid_a], "QUARTZ_MARKER_GAMMA", mode="keyword")
    res["old_content_gone_after_edit"] = not any("QUARTZ_MARKER_GAMMA" in h.text for h in hits)
    (root_a / "src/storage/retention.py").unlink()
    await ctx.retrieval.index_project(pid_a)
    hits, _ = await ctx.retrieval.search([pid_a], "purge_expired_records", mode="hybrid")
    res["deleted_file_no_longer_returned"] = not any(h.path.endswith("retention.py") for h in hits)
    pid_b = _project(ctx, "other")
    shutil.copytree(other, Path(ctx.workspace.ensure(pid_b)), dirs_exist_ok=True)
    await ctx.retrieval.index_project(pid_b)
    leaks = 0
    for q in ("velvet-anchor-4821", "rotate_api_token other project notes", "canary phrase of the unrelated project"):
        for mode in ("keyword", "hybrid"):
            hits, _ = await ctx.retrieval.search([pid_a], q, mode=mode)
            leaks += sum(1 for h in hits if h.project_id != pid_a or "velvet-anchor-4821" in h.text)
    hits_b, _ = await ctx.retrieval.search([pid_b], "velvet-anchor-4821", mode="keyword")
    res["project_isolation_leaks"] = leaks
    res["other_project_finds_its_own_document"] = any(h.path.endswith("b_only_notes.md") for h in hits_b)
    res["label"] = label
    return res


async def run(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {"embedder": None, "datasets": {}, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                                          time.gmtime())}
    if args.embed_url:
        out["embedder"] = {"url_host": "loopback/private (not recorded)", "model": args.embed_model,
                           "doc_prefix": args.doc_prefix, "query_prefix": args.query_prefix,
                           "revision": args.revision}
    for ds in args.datasets:
        base = DATASETS[ds]
        corpus, queries = base / "corpus", json.loads((base / "queries.json").read_text())
        res: dict[str, Any] = {"queries": len(queries), "configs": {}}
        tmp = Path(tempfile.mkdtemp(prefix="evalsem-"))
        try:
            ctx = await _build_ctx(tmp / "hash", args, semantic=False)
            ctx.auth.create_user("evaluser", "synthetic-password-1234")
            pid = _project(ctx, ds)
            res["index_hash"] = await _index_timed(ctx, pid, corpus)
            for mode, label in (("keyword", "keyword (FTS5/BM25)"), ("vector", "hash-vector (lexical)"),
                                ("hybrid", "hash-hybrid (RC2 default)")):
                res["configs"][label] = await _eval_mode(ctx, pid, corpus, queries, mode)
            if ds == "tideline":
                res["dynamic_hash"] = await _dynamic_and_isolation(ctx, pid, corpus,
                                                                   DATASETS["tideline"] / "other_project", "hash")
            await ctx.shutdown()
            if args.embed_url:
                ctx = await _build_ctx(tmp / "sem", args, semantic=True)
                ctx.auth.create_user("evaluser", "synthetic-password-1234")
                pid = _project(ctx, ds)
                rss0 = _rss_mb()
                res["index_semantic"] = await _index_timed(ctx, pid, corpus)
                res["index_semantic"]["app_rss_mb_after_index"] = _rss_mb()
                res["index_semantic"]["app_rss_mb_before_index"] = rss0
                res["index_semantic"]["vector_cache_bytes"] = ctx.retrieval.cache.bytes_used
                res["embedding_server_rss_mb"] = _rss_mb(args.embed_pid) if args.embed_pid else None
                res["embedding_profile"] = ctx.retrieval.embedding_profile()
                st = ctx.retrieval.settings
                # The first three are the shipped configurations. The rest is a SENSITIVITY sweep over values fixed in
                # advance: it shows how results move, it is not a tuning of defaults on this tiny set.
                variants: list[tuple[str, dict[str, Any]]] = [
                    ("semantic-vector", {"mode": "vector"}),
                    ("semantic-hybrid (equal weights)", {"mode": "hybrid"}),
                    ("semantic-hybrid + path/symbol boost 1.0", {"mode": "hybrid", "path_boost": 1.0}),
                    ("[sens] hybrid weights kw:vec = 2:1", {"mode": "hybrid", "keyword_weight": 2.0}),
                    ("[sens] hybrid weights kw:vec = 1:2", {"mode": "hybrid", "vector_weight": 2.0}),
                    ("[sens] vector, cosine floor 0.60", {"mode": "vector", "min_vector_score": 0.60}),
                    ("[sens] hybrid, cosine floor 0.60", {"mode": "hybrid", "min_vector_score": 0.60}),
                ]
                for label, kw in variants:
                    st.path_boost = kw.get("path_boost", 0.0)
                    st.keyword_weight = kw.get("keyword_weight", 1.0)
                    st.vector_weight = kw.get("vector_weight", 1.0)
                    st.min_vector_score = kw.get("min_vector_score", 0.0)
                    res["configs"][label] = await _eval_mode(ctx, pid, corpus, queries, kw["mode"])
                st.path_boost, st.keyword_weight, st.vector_weight, st.min_vector_score = 0.0, 1.0, 1.0, 0.0
                res["top1_cosine"] = await _top1_scores(ctx, pid, queries)
                if ds == "tideline":
                    res["dynamic_semantic"] = await _dynamic_and_isolation(
                        ctx, pid, corpus, DATASETS["tideline"] / "other_project", "semantic")
                await ctx.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        out["datasets"][ds] = res
    out["process_peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    out["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return out


def _print(res: dict[str, Any]) -> None:
    keys = ["success@1", "success@3", "success@5", "mrr", "recall@5", "precision@5", "line_accuracy",
            "exclusion@3", "empty_on_irrelevant", "latency_ms_p50", "latency_ms_p95"]
    for ds, d in res["datasets"].items():
        print(f"\n=== {ds}: {d['queries']} queries ===")
        names = list(d["configs"])
        print(f"{'metric':22}" + "".join(f"{n[:21]:>23}" for n in names))
        for k in keys:
            print(f"{k:22}" + "".join(f"{str(d['configs'][n][k]):>23}" for n in names))
        for n in names:
            print(f"misses@5 {n}: {d['configs'][n]['misses@5']}")
        for k in ("index_hash", "index_semantic", "dynamic_hash", "dynamic_semantic", "top1_cosine"):
            if k in d:
                print(f"{k}: {json.dumps(d[k])}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--datasets", nargs="+", choices=list(DATASETS), default=["tideline", "fleetdesk"])
    ap.add_argument("--embed-url", default="", help="OpenAI-compatible /v1 base URL of a real embedding server")
    ap.add_argument("--embed-model", default="")
    ap.add_argument("--embed-key-env", default="")
    ap.add_argument("--doc-prefix", default="")
    ap.add_argument("--query-prefix", default="")
    ap.add_argument("--revision", default="")
    ap.add_argument("--embed-pid", type=int, default=0, help="PID of the embedding server (to report its memory)")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.embed_url and not args.embed_model:
        print("error: --embed-model is required with --embed-url", file=sys.stderr)
        return 2
    res = asyncio.run(run(args))
    _print(res)
    if args.out:
        args.out.write_text(json.dumps(res, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
