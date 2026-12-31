#!/usr/bin/env python3
"""Does a second look at the order of the passages help? The same questions with keyword search, embeddings, both, and both with each reranker.

Synthetic data only (``tests/fixtures/retrieval_eval_rc3`` "Tideline" and ``retrieval_eval`` "FleetDesk"). Without arguments nothing is contacted: the
built-in embedder and the built-in reranker are measured. With servers of your own::

    python scripts/eval_reranking.py --embed-url http://127.0.0.1:18082/v1 --embed-model nomic-embed-text-v1.5 \\
        --doc-prefix "search_document: " --query-prefix "search_query: " --rerank-url http://127.0.0.1:18083/v1 --rerank-model some-reranker \\
        --rerank-pid <pid> --out result.json

HONEST LIMITS: 34 and 19 questions, written by the same process that wrote the search. One question is 3 to 5 percentage points. The number of passages and
the weights were fixed before the first run. It says in which direction something moves on such data, not how good it is on yours.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_retrieval_semantic import DATASETS, _build_ctx, _eval_mode, _index_timed, _project, _rss_mb

from airag.providers.base import ProviderConfig
from airag.retrieval import reranking

SHOWN = ("success@1", "success@3", "mrr", "recall@5", "latency_ms_p50", "latency_ms_p95")


def moved(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[str]]:
    """Which questions have their first right file further up or down now."""
    pairs = [(a["id"], a["first"] or 99, b["first"] or 99) for a, b in zip(before["rows"], after["rows"], strict=True) if a["n_expect"]]
    return {"better": [i for i, x, y in pairs if y < x], "worse": [i for i, x, y in pairs if y > x]}


async def run(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {"embed_model": args.embed_model, "rerank_model": args.rerank_model, "passages": args.passages, "datasets": {}, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    choices = {"words": reranking.RerankChoice("words", passages=args.passages)}
    if args.rerank_url:
        choices["model"] = reranking.RerankChoice("provider", "rr", args.rerank_model, passages=args.passages, timeout_s=120)
    for name in args.datasets:
        corpus, questions = DATASETS[name] / "corpus", json.loads((DATASETS[name] / "queries.json").read_text())
        configs: dict[str, Any] = {}
        for semantic in ([False, True] if args.embed_url else [False]):
            tmp = Path(tempfile.mkdtemp(prefix="evalrr-"))
            try:
                ctx = await _build_ctx(tmp, args, semantic=semantic)
                ctx.auth.create_user("evaluser", "synthetic-password-1234")
                if args.rerank_url:
                    ctx.providers.upsert(ProviderConfig(id="rr", kind="openai_compatible", display_name="rr", locality="local", base_url=args.rerank_url, approved_classifications=["public", "private"],
                                                        config={"trust_env_proxy": False, "default_model": args.rerank_model}))
                pid = _project(ctx, name)
                await _index_timed(ctx, pid, corpus)
                kind = "semantic" if semantic else "built-in"
                plan = [] if semantic else [("keyword", "keyword", None)] + [(f"keyword + {r}", "keyword", c) for r, c in choices.items()]
                plan += [(f"{kind} vectors", "vector", None), (f"{kind} hybrid", "hybrid", None)] + [(f"{kind} hybrid + {r}", "hybrid", c) for r, c in choices.items()]
                for label, mode, choice in plan:
                    ctx.retrieval.reranker = reranking.build(choice, ctx.providers) if choice else None
                    configs[label] = await _eval_mode(ctx, pid, corpus, questions, mode)
                    base = label.split(" + ")[0]
                    if choice:
                        configs[label]["against_no_reranking"] = moved(configs[base], configs[label])
                    print(name, f"{label:28}", {k: configs[label][k] for k in SHOWN}, configs[label].get("against_no_reranking", ""), flush=True)
                await ctx.shutdown()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        out["datasets"][name] = {"questions": len(questions), "configs": {k: {x: y for x, y in v.items() if x != "rows"} for k, v in configs.items()}}
    out["rerank_server_peak_mb"] = _rss_mb(args.rerank_pid, "VmHWM") if args.rerank_pid else None
    out["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--datasets", nargs="+", choices=list(DATASETS), default=["tideline", "fleetdesk"])
    for name in ("embed-url", "embed-model", "embed-key-env", "doc-prefix", "query-prefix", "revision", "rerank-url", "rerank-model"):
        ap.add_argument(f"--{name}", default="")
    ap.add_argument("--rerank-pid", type=int, default=0, help="process id of the reranking server, for its memory")
    ap.add_argument("--passages", type=int, default=12)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    res = asyncio.run(run(args))
    if args.out:
        args.out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
