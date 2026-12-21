"""Performance measurements through the HTTP API (simulated provider, simulated embeddings).

What this is: a repeatable, small-scale measurement of indexing throughput, incremental re-indexing, search
latency per retrieval mode and the server-side overhead of one chat turn with retrieval. The ceilings below are
deliberately loose; they exist to catch gross regressions (an accidental O(n^2), a missing index), not to
promise any particular speed.

What this is NOT: a benchmark of the target hardware. Numbers measured in a cloud container or a CI runner say
nothing reliable about the physical 4-core / 16 GB laptop this project targets. See
docs/HARDWARE_VALIDATION_REQUIRED.md for the measurements that still need to be taken on the real machine.

Set ``AIRAG_PERF_OUT=/path/results.json`` to keep the raw numbers.
"""

from __future__ import annotations

import json
import os
import platform
import random
import resource
import statistics
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.perf, pytest.mark.slow]

N_CODE = 150
N_DOCS = 150
N_QUERIES = 30

WORDS = ("invoice ledger retry backoff cache token stream index shard replica quorum lease fence worker queue "
         "budget review patch diff sandbox approval citation chunk vector keyword hybrid fusion rank latency "
         "throughput snapshot restore checkpoint handoff planner auditor").split()


def _corpus(root: Path, rng: random.Random) -> None:
    for i in range(N_CODE):
        d = root / "src" / f"pkg{i % 10}"
        d.mkdir(parents=True, exist_ok=True)
        funcs = []
        for j in range(8):
            w = rng.sample(WORDS, 3)
            funcs.append(
                f"def {w[0]}_{w[1]}_{i}_{j}(items, limit=10):\n"
                f'    """Compute the {w[2]} for {w[0]} {w[1]} records."""\n'
                f"    total = 0\n    for it in items[:limit]:\n        total += len(str(it))\n"
                f"    return total\n"
            )
        (d / f"module_{i}.py").write_text("\n\n".join(funcs), encoding="utf-8")
    docs = root / "docs"
    docs.mkdir(exist_ok=True)
    for i in range(N_DOCS):
        paras = []
        for k in range(6):
            paras.append(f"## Section {k}\n\n" + " ".join(rng.choice(WORDS) for _ in range(90)) + ".")
        (docs / f"note_{i}.md").write_text(f"# Note {i}\n\n" + "\n\n".join(paras) + "\n", encoding="utf-8")


def _pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(p / 100 * (len(s) - 1)))]


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 2)


def test_indexing_search_and_chat_overhead(app_ctx) -> None:
    client, ctx = app_ctx
    rng = random.Random(1234)
    pid = client.post("/api/projects", json={"name": "perf", "classification": "private"}).json()["id"]
    root = Path(ctx.workspace.ensure(pid))
    _corpus(root, rng)
    results: dict = {
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "note": "development/CI container; not representative of the target hardware",
        },
        "corpus": {"code_files": N_CODE, "doc_files": N_DOCS},
    }

    t0 = time.perf_counter()
    first = client.post(f"/api/projects/{pid}/index")
    t_full = time.perf_counter() - t0
    assert first.status_code == 200, first.text
    stats = first.json()
    assert stats["indexed"] == N_CODE + N_DOCS

    t0 = time.perf_counter()
    again = client.post(f"/api/projects/{pid}/index").json()
    t_noop = time.perf_counter() - t0
    assert again["indexed"] == 0

    for i in range(5):
        p = root / "docs" / f"note_{i}.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nUpdated paragraph about quorum leases.\n", encoding="utf-8")
    t0 = time.perf_counter()
    incr = client.post(f"/api/projects/{pid}/index").json()
    t_incr = time.perf_counter() - t0
    assert incr["indexed"] == 5

    chunks = ctx.db.one("SELECT COUNT(*) AS n FROM chunks WHERE project_id=?", (pid,))["n"]
    results["indexing"] = {
        "chunks": chunks,
        "full_ms": _ms(t_full),
        "files_per_second": round((N_CODE + N_DOCS) / t_full, 1),
        "unchanged_reindex_ms": _ms(t_noop),
        "five_changed_reindex_ms": _ms(t_incr),
    }

    queries = [" ".join(rng.sample(WORDS, 2)) for _ in range(N_QUERIES)]
    results["search_ms"] = {}
    for mode in ("keyword", "vector", "hybrid"):
        lat = []
        for q in queries:
            t0 = time.perf_counter()
            r = client.post(f"/api/projects/{pid}/search", json={"query": q, "mode": mode})
            lat.append(time.perf_counter() - t0)
            assert r.status_code == 200, r.text
        results["search_ms"][mode] = {"p50": _ms(statistics.median(lat)), "p95": _ms(_pct(lat, 95)),
                                      "max": _ms(max(lat))}

    conv = client.post("/api/conversations",
                       json={"title": "perf", "project_id": pid, "provider_id": "simulated"}).json()
    lat = []
    for q in queries[:10]:
        t0 = time.perf_counter()
        body = client.post(f"/api/conversations/{conv['id']}/messages",
                           json={"content": f"how does {q} work?", "stream": False}).json()
        lat.append(time.perf_counter() - t0)
        assert body["status"] == "complete"
    # The simulated provider sleeps between tokens; this is the end-to-end time of one non-streamed turn
    # (retrieval + prompt assembly + simulated generation + persistence), not a model-speed figure.
    results["chat_turn_ms"] = {"p50": _ms(statistics.median(lat)), "p95": _ms(_pct(lat, 95))}

    results["max_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    db_path = ctx.settings.db_path
    if db_path.exists():
        results["db_mb"] = round(db_path.stat().st_size / 1_048_576, 2)

    print("\nperf results:", json.dumps(results, indent=2))
    out = os.environ.get("AIRAG_PERF_OUT")
    if out:
        Path(out).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    # Loose regression ceilings: 10-40x above what a 4-core development container measured (full index ~1.7 s,
    # unchanged re-index ~20 ms, keyword p95 ~8 ms, hybrid p95 ~12 ms, chat turn ~0.4 s), so that slow shared CI
    # runners do not flake while an order-of-magnitude regression still fails.
    assert t_full < 60, results["indexing"]
    assert t_noop < 5, results["indexing"]
    assert results["search_ms"]["keyword"]["p95"] < 250, results["search_ms"]
    assert results["search_ms"]["hybrid"]["p95"] < 500, results["search_ms"]
    assert results["chat_turn_ms"]["p95"] < 5_000, results["chat_turn_ms"]
