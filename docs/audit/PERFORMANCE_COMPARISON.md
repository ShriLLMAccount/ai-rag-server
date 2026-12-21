# Performance comparison: baseline 821916d vs hardened RC2

Same harness, same container, same synthetic corpora, run back to back; fresh process per scenario. **Dev
container only — not representative of the target laptop** (see PERFORMANCE_BASELINE.md for scope).

## Changes made for performance (each justified by a measurement)

1. **Memoised hash-embedding features** (`retrieval/embeddings.py`): 70 % of indexing time was re-hashing and
   re-splitting tokens that repeat across a corpus. Output is **bit-identical** (pinned by
   `tests/unit/test_hash_embed_stability.py`, which carries the original algorithm as a reference) so existing
   indexes remain valid. Cost: a bounded token cache (8,192 entries, ≈ +19 MB peak while indexing a large corpus).
2. **Streaming, byte-bounded vector cache** (`retrieval/search.py`): rows are read into one preallocated float32
   matrix and normalised in place, instead of materialising a list of blobs + `vstack` + a normalised copy. The
   cache is bounded by `retrieval.vector_cache_mb` (default 512) instead of "8 projects".

## Results

| Measurement | Baseline | Hardened | Change |
|---|---|---|---|
| Full index, 300 files / 1,500 chunks | 1.16 s | 0.67 s | **−42 %** |
| Full index, 3,000 files / 15,000 chunks | 12.65 s | 7.42 s | **−41 %** |
| Full index, 118 real files / 1,438 chunks | 1.25 s (2 runs: 1.26, 1.24) | 0.78 s (0.78, 0.78) | **−37 %** |
| Peak RSS while indexing 3,000 files | 56.0 MB | 74.7 MB | +18.7 MB (token cache) |
| RSS at end of 3,000-file run | 98.8 MB | 99.3 MB | no change |
| No-op re-index (3,000 files) | 127 ms | 121 ms | within noise |
| Search p50, 15k chunks (keyword / hybrid) | 18.3 / 20.3 ms | 17.1 / 19.3 ms | within noise |
| Vector cache load, 100k × 256 | 0.44 s, peak 380 MB | 0.27 s, peak 173 MB | **−39 % time, −54 % peak RSS** |
| Vector cache load, 100k × 768 | 0.78 s, peak 967 MB, retained 662 MB | 0.45 s, peak 364 MB, retained 364 MB | **−42 % time, −62 % peak RSS** |
| Server start → healthy | 0.70 s | 0.60 s | within noise |
| Idle RSS / idle CPU | 78.2 MB / 0.15 % | 71.4 MB / 0.15 % | within noise |
| 20 concurrent chats (wall; p50/p95) | 2.44 s; 1.46/2.40 s | 2.44 s; 1.45/2.40 s | none |

## Regressions / costs

* +19 MB peak RSS during very large indexing runs (the token cache). No other measured regression.
* Security fixes add small per-operation work that was **not separately benchmarked**: `.gitignore`/workspace walks
  and per-file reads go through fd-relative `safefs` (the indexing figures above include this and are still faster
  overall); backups now verify the archive after writing it (a second read of the archive; deliberate); sandbox
  executions poll the workspace size every ≥ 0.1 s while running (tree scan cost grows with the file count; the
  interval adapts to 2× the scan time).

## Limitations of this comparison

Single runs except where noted; no confidence intervals; the "within noise" rows differ by < 10 % between
repeated runs of the same tree in this container. Synthetic text is far more repetitive than real code, which
flatters the memoisation gain; the real-corpus row (−37 %) is the better estimate. The laptop's slower CPU makes
the indexing gain *larger* in absolute seconds but nothing here was measured there.
