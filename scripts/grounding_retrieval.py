#!/usr/bin/env python3
"""Retrieval metrics on the grounding evaluation set (no language model).

    python scripts/grounding_retrieval.py --split dev [--tree /path/to/rc3] [--embed-url URL --embed-model nomic] \\
        [--set chunk_chars=1200 --set path_boost=0.5] [--json out.json]

A chunk is *relevant* if it contains an evidence quote of the question (or at least 80 % of the quote's lines), which is
stricter than "comes from the right document". Only questions with evidence count (answerable and partial). Reported:

* ``recall@k``  share of evidence quotes found in the first k chunks;   ``all@k``  questions with *all* evidence in k;
* ``mrr``       1 / rank of the first relevant chunk;   ``precision@5``  relevant chunks among the first five;
* ``in_context``  evidence quotes that also survive the context token budget;   ``duplicates@8``  near-identical text.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from grounding_grade import DATA, norm, rate  # noqa: E402
from grounding_run import Proxy, sources_in_prompt  # noqa: E402


def holds(chunk: str, quote: str) -> bool:
    if norm(quote) in norm(chunk):
        return True
    lines = [norm(x) for x in quote.splitlines() if norm(x)]
    c = norm(chunk)
    return len(lines) > 1 and sum(x in c for x in lines) >= 0.8 * len(lines)


async def run(a: argparse.Namespace) -> dict[str, Any]:
    sys.path.insert(0, str(Path(a.tree) / "backend"))
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import new_id, now
    from airag.providers.base import ProviderConfig
    from airag.retrieval.service import assemble_context

    logging.disable(logging.WARNING)
    tmp = Path(tempfile.mkdtemp(prefix="airag-ret-"))
    env = {"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR"}
    for s in a.set:
        k, v = s.split("=", 1)
        env[f"AIRAG_RETRIEVAL__{k.upper()}"] = v
    ctx = build_context(load_settings(env=env))
    if a.embed_url:
        from airag.retrieval.embeddings import ProviderEmbedder

        url = Proxy(a.embed_url, Path(a.cache), "embed").url if a.cache else a.embed_url
        ctx.providers.upsert(ProviderConfig(id="embed", kind="openai_compatible", display_name="e", locality="local",
                                            base_url=url, approved_classifications=["public", "private"],
                                            config={"models": [a.embed_model]}))
        ctx.retrieval.embedder = ProviderEmbedder(ctx.providers, "embed", a.embed_model, 0, revision="",
                                                  doc_prefix=a.doc_prefix, query_prefix=a.query_prefix, max_chars=6000)
    ctx.auth.create_user("eval", "correct-horse-battery-staple")
    uid = ctx.db.scalar("SELECT id FROM users")
    rows, lat = [], []
    t_index, n_chunks = 0.0, 0
    budget = ctx.settings.retrieval.context_token_budget
    for f in sorted((DATA / a.split).glob("*/questions.json")):
        pid = new_id("p_")
        ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (pid, uid, f.parent.name, now(), now()))
        shutil.copytree(f.parent / "docs", ctx.settings.workspaces_dir / pid)
        t0 = time.monotonic()
        await ctx.retrieval.index_project(pid)
        t_index += time.monotonic() - t0
        n_chunks += ctx.db.scalar("SELECT COUNT(*) FROM chunks WHERE project_id = ?", (pid,))
        for q in json.loads(f.read_text(encoding="utf-8"))["questions"]:
            if not q.get("evidence"):
                continue
            t0 = time.monotonic()
            hits, _ = await ctx.retrieval.search([pid], q["question"], top_k=a.top_k, mode=a.mode)
            lat.append((time.monotonic() - t0) * 1000)
            quotes = [e["quote"] for e in q["evidence"]]
            rel = [[holds(h.text, x) for x in quotes] for h in hits]
            context, cites = assemble_context(hits, budget)
            blocks = sources_in_prompt([{"content": context}]).values()
            in_ctx = [any(holds(b, x) for b in blocks) for x in quotes]
            seen, dups = set(), 0
            for h in hits:
                key = norm(h.text)
                dups += key in seen
                seen.add(key)
            rows.append({"id": q["id"], "category": q["category"], "n": len(quotes),
                         "found": {k: sum(any(r[i] for r in rel[:k]) for i in range(len(quotes))) for k in (1, 3, 5, 8)},
                         "rank": next((i for i, r in enumerate(rel, 1) if any(r)), None),
                         "relevant5": sum(any(r) for r in rel[:5]), "in_context": sum(in_ctx),
                         "context_tokens": len(context) // 4, "sources": len(cites), "dups": dups})
    await ctx.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    n, ev = len(rows), sum(r["n"] for r in rows)
    lat.sort()
    out: dict[str, Any] = {f"recall@{k}": rate(sum(r["found"][k] for r in rows), ev) for k in (1, 3, 5, 8)}
    out |= {f"all@{k}": rate(sum(r["found"][k] == r["n"] for r in rows), n) for k in (5, 8)}
    out |= {"in_context": rate(sum(r["in_context"] for r in rows), ev),
            "all_in_context": rate(sum(r["in_context"] == r["n"] for r in rows), n),
            "mrr": round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 4),
            "precision@5": round(sum(r["relevant5"] for r in rows) / (5 * n), 4),
            "duplicates@8": round(sum(r["dups"] for r in rows) / n, 3),
            "context_tokens_mean": round(statistics.mean(r["context_tokens"] for r in rows)),
            "latency_ms": {"p50": round(lat[n // 2], 1), "p95": round(lat[int(n * 0.95)], 1)},
            "chunks": n_chunks, "index_s": round(t_index, 2), "questions": n, "evidence_items": ev}
    return {"config": {"tree": Path(a.tree).name, "embedder": a.embed_model if a.embed_url else "hash", "mode": a.mode,
                       "set": a.set}, "split": a.split, "summary": out, "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=str(ROOT))
    ap.add_argument("--split", choices=["dev", "dev2", "heldout"], default="dev")
    ap.add_argument("--embed-url", default="")
    ap.add_argument("--embed-model", default="nomic")
    ap.add_argument("--cache", default="", help="directory for computed embeddings")
    ap.add_argument("--doc-prefix", default="search_document: ")
    ap.add_argument("--query-prefix", default="search_query: ")
    ap.add_argument("--mode", choices=["hybrid", "keyword", "vector"], default="hybrid")
    ap.add_argument("--top-k", type=int, default=8)
    ap.add_argument("--set", action="append", default=[], help="retrieval setting, e.g. chunk_chars=1200")
    ap.add_argument("--json", default="")
    ap.add_argument("--misses", action="store_true", help="list questions with missing evidence (development split only)")
    a = ap.parse_args()
    if a.misses and a.split != "dev":
        ap.error("individual held-out questions are not shown")
    res = asyncio.run(run(a))
    s = res["summary"]
    print(json.dumps(res["config"]), " ".join(
        f"{k}={v['rate'] if isinstance(v, dict) and 'rate' in v else v}" for k, v in s.items()))
    if a.misses:
        for r in res["rows"]:
            if r["in_context"] < r["n"]:
                print("  miss", r["id"], r["category"], "found@8", r["found"][8], "in context", r["in_context"], "of", r["n"])
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
