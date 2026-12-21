# Performance baseline (baseline commit 821916d)

**Scope and honesty.** All numbers come from a cloud development container (4 vCPU, 15.7 GiB RAM, Python 3.13,
SQLite 3.53, local NVMe-class disk). They say **nothing** about the 2015 MacBook Pro (4 cores / 8 threads, older
CPU, SATA SSD); expect that machine to be slower, possibly several times for CPU-bound work. They are single
runs unless stated (the real-corpus run was repeated twice; run-to-run spread ≈ 1 %). Harness:
`perf_measure.py` (not committed: scratch tooling; the scenarios are described below so they can be repeated).
Each scenario runs in a fresh process so peak-RSS values are meaningful. Synthetic data only.

## Reconciling the previous report's "110 MB peak RSS"

`docs/TEST_RESULTS.md` quoted "Peak RSS of the test process: 110 MB" for the 300-file retrieval benchmark. That is
the RSS of the **whole pytest process** (test runner, TestClient, simulated provider, Python test modules), not of
the application. Measured here, the application server alone is **78 MB** at start-up/idle (below), and an
in-process index of 300 files peaks at **51 MB** of RSS growth-inclusive. The 110 MB figure is therefore a loose
upper bound for that workload, not the application's footprint, and says nothing about large corpora (see the
vector-cache result: a 100k-chunk project needs hundreds of MB).

## Server (`airag serve`, UI + worker listeners, simulated provider)

| Measurement | Result |
|---|---|
| Time from process start to `/healthz` 200 | 0.70 s |
| RSS when healthy / after 23 s idle | 78.2 MB / 78.2 MB |
| Idle CPU over a 20 s window (background reaper + health loop) | 0.15 % of one core |
| 20 concurrent non-streamed chats (simulated provider, ~10 ms/token) | 20/20 OK; wall 2.44 s; p50 / p95 1.46 s / 2.40 s |
| RSS after the chats | 82.9 MB |
| SIGTERM → exit | clean (exit code 0) |

## Retrieval (hash embeddings, in-process, one event loop)

| Corpus | Full index | No-op re-index | 5 files changed | Search p50 / p95 (keyword · vector · hybrid) | RSS peak during indexing → end | DB |
|---|---|---|---|---|---|---|
| 300 synthetic files, 1,500 chunks | 1.16 s | 13 ms | 22 ms | 2.0/3.0 · 0.6/0.8 · 2.7/3.2 ms | 51.5 → 58.3 MB | 4.0 MB |
| 3,000 synthetic files, 15,000 chunks | 12.65 s | 127 ms | 145 ms | 18.3/22.5 · 0.7/11.9 · 20.3/22.5 ms | 56.0 → 98.8 MB | 38.3 MB |
| 118 real files (this repo's source/docs), 1,438 chunks | 1.25 s (≈1,150 chunks/s, 2 runs) | — | — | — | — | — |

Profile of a 800-file index (cProfile, 8.3 s): `hash_embed` 5.8 s cumulative (70 %), of which `blake2b` hashing and
identifier splitting dominate; SQLite `execute` 0.49 s; redaction regexes 0.7 s.

## Vector cache (brute-force cosine; synthetic random embeddings in SQLite)

| Chunks × dim | Matrix | Load time | Peak RSS | RSS retained after load |
|---|---|---|---|---|
| 100,000 × 256 | 102 MB | 0.44 s | 380 MB (3.7× matrix) | 271 MB |
| 100,000 × 768 | 307 MB | 0.78 s | **967 MB (3.1× matrix)** | 662 MB |

The cache keeps up to 8 projects regardless of size: with 768-d embeddings, a few large projects could pin
> 2 GB. This is finding AUD-023.

## Sandbox and static assets

| Measurement | Result |
|---|---|
| Execution request → completed for `true` in the real sandbox container (runc, image already local, cgroup v1), 6 runs | 0.14–0.16 s each (the first run was not slower) |
| Frontend static files | 124,872 bytes uncompressed in 11 files (vanilla ES modules, no bundler); load time not profiled |

## Not measured (and why)

gVisor/rootless start-up (not installed), large git imports, backup/restore of multi-GB data, browser load/render
time, worker polling overhead (long-poll with a 20 s wait; negligible by construction but not measured), real
embedding providers, any GPU/TPU work, the physical machine.
