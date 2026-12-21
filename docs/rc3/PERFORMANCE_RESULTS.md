# Performance results (RC3 vs RC2)

Executed 2026-12-21 in the development container (4 vCPU Xeon, 16 GB RAM, Python 3.13). **None of this describes the target
laptop.** The RC2 tree was checked out read-only at `ab501f8` and measured with the *same* test file and command as RC3,
alternating runs, nothing else running (an earlier RC2 run overlapped a background job and was discarded).

## Core application, equivalent workload (`tests/perf`: 300 synthetic files, 2,250 chunks, hash embeddings)

| Measurement | RC2 run 1 / 2 | RC3 run 1 / 2 | Reading |
|---|---|---|---|
| Full index (ms) | 1268 / 1474 | 1677 / 1361 | within run-to-run spread (±15 %); no regression shown |
| Re-index, nothing changed (ms) | 26.1 / 27.2 | 23.1 / 23.7 | same |
| Re-index, 5 files changed (ms) | 45.8 / 55.3 | 65.6 / 58.9 | RC3 possibly ~10 ms slower (per-document embedding-key bookkeeping); within the spread of two runs |
| Search p50, keyword (ms) | 7.5 / 7.9 | 7.8 / 7.7 | same |
| Search p50, vector (ms) | 4.0 / 3.6 | 3.4 / 3.1 | same |
| Search p50, hybrid (ms) | 7.6 / 6.8 | 7.1 / 7.7 | same |
| Simulated chat turn p50 (ms) | 371 / 371 | 371 / 372 | same |
| Peak RSS of the test process (MB) | 109.9 / 109.7 | 110.2 / 110.1 | same |

**RC2's vector-cache memory reduction is preserved:** loading 100,000 × 768-dimension vectors peaks at **335 MB**
(matrix 307 MB) in both RC2 and RC3, in 0.77 s (RC2) vs 0.66 s (RC3); RC1 needed 967 MB for the same load
(`docs/audit/PERFORMANCE_COMPARISON.md`). The cache is lazy and capped by `retrieval.vector_cache_mb` (512 MB default).

## New RC3 costs (optional components; measured once)

| Component | Measurement | Notes |
|---|---|---|
| Application process while indexing with a real embedder | 52 → 58 MB RSS (Tideline corpus) | the model is **not** loaded in the application |
| Optional embedding server (nomic-embed-text-v1.5 F16, `llama-server --embedding`) | 516 MB RSS peak; ≈ 1.6 s start; ≈ 35–45 ms per query embedding; ≈ 0.11 s per indexed chunk on 4 threads | separate process the operator chooses to run; never mandatory |
| Vector storage | 3,072 bytes per chunk (768 × float32) vs 1,024 (hash, 256-d) | SQLite BLOBs |
| Optional LLM server (SmolLM2-1.7B Q4_K_M, context 4096) | 3.16 GB RSS peak; 14–15 tokens/s decode; 105–125 tokens/s prompt processing; 1.6 s start | dev smoke-test model, not a production dependency |
| KV cache measured by llama.cpp | 768 MiB at 4096 tokens, 1536 MiB at 8192 (24 layers × 32 KV heads × 64) | equals the formula used by the notebook estimator; compute buffer 72–76 MiB on CPU |
| Provider adapters (Gemini/Ollama/OpenAI-compatible) | not separately benchmarked | they add JSON parsing of a stream; negligible next to model latency |
| Worker polling | unchanged from RC2 (long-poll, 25 s) | `--max-jobs` only adds a counter |
| Diagnostics | one discovery request; with the test prompt one 24-token request | on demand only |

## Python 3.11

The full suite also passes on Python 3.11 (572 passed, 10 skipped in 157 s), the other version the project supports.

## Limits

Two runs per tree and one container: spreads of 10–15 % are normal here, so only large effects are visible. No measurement
exists for the target laptop, a GPU, a TPU, Kaggle or Colab.
