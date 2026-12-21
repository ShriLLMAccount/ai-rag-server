# Semantic retrieval evaluation

Executed 2026-12-21 in the development container. Raw results: [results/semantic_retrieval_eval_nomic_v1_5.json](results/semantic_retrieval_eval_nomic_v1_5.json).
Reproduce: `python scripts/eval_retrieval_semantic.py --embed-url <server>/v1 --embed-model <id> ...` (offline guard:
`tests/integration/test_retrieval_eval_rc3.py`).

## What was measured

| Item | Value |
|---|---|
| Genuine embedding model | **nomic-embed-text-v1.5**, F16 GGUF (137 M parameters, 768 dimensions, trained context 2048), Apache-2.0; weight digest `sha256:f7af6f66…2fdb` verified against the registry. Served by a locally built `llama-server --embedding` (see REAL_INFERENCE_RESULTS.md). Task prefixes `search_document: ` / `search_query: ` as the model requires. |
| What "semantic" means here | the vectors come from that real model; they were **not** simulated. The built-in hash embedder is *lexical* and is labelled `semantic = false` everywhere. |
| Datasets (both synthetic, written by the same process that wrote the retrieval code) | **Tideline** (new in RC3): 18 files, 29 chunks, 34 queries in 10 categories. **FleetDesk** (RC2): 13 files, 23 chunks, 19 queries. |
| Configurations | `keyword` = SQLite FTS5/BM25 · `hash-vector` = RC2 lexical hash embeddings · `hash-hybrid` = RC2 default (RRF of keyword + hash) · `semantic-vector` · `semantic-hybrid` = equal-weight RRF of keyword + semantic · `+ path/symbol boost 1.0` |
| Hardware | 4 vCPU Xeon, no GPU, 16 GB. Latency includes the HTTP round trip to the local embedding server for the query. **Not the target laptop.** |

## Results

Success@k = the first expected file appears in the top k distinct files; recall@5 = share of expected files in the
top 5; precision@5 = share of the (up to 5) returned files that were expected. Keyword search returns *fewer than 5*
files for narrow queries, which inflates its precision relative to vector search, which always fills the list.

### Tideline (34 queries)

| Metric | keyword | hash-vector | hash-hybrid (RC2 default) | semantic-vector | semantic-hybrid | semantic-hybrid + path boost |
|---|---|---|---|---|---|---|
| success@1 | 0.875 | 0.625 | 0.844 | **1.000** | 0.906 | 0.969 |
| success@3 | 0.969 | 0.781 | 0.969 | 1.000 | 1.000 | 1.000 |
| MRR | 0.917 | 0.716 | 0.901 | **1.000** | 0.953 | 0.984 |
| recall@5 | 0.932 | 0.839 | 0.943 | 0.974 | 0.984 | 0.984 |
| precision@5 | 0.560 | 0.237 | 0.283 | 0.328 | 0.319 | 0.321 |
| citation line accuracy | 0.667 | 0.667 | 0.667 | 1.000 | 1.000 | 1.000 |
| unrelated-document exclusion (top 3) | 1.00 | 0.33 | 0.67 | 0.00 | 0.00 | 0.00 |
| empty answer for an unanswerable query | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| latency p50 / p95 (ms) | 0.8 / 0.9 | 0.6 / 0.8 | 1.8 / 2.2 | 36 / 46 | 45 / 56 | 44 / 53 |

### FleetDesk (19 queries)

| Metric | keyword | hash-vector | hash-hybrid | semantic-vector | semantic-hybrid | + path boost |
|---|---|---|---|---|---|---|
| success@1 | 0.833 | 0.722 | 0.833 | **0.944** | 0.889 | 0.889 |
| success@5 | 0.889 | 0.889 | 0.889 | **1.000** | 0.944 | 0.944 |
| MRR | 0.861 | 0.806 | 0.861 | 0.958 | 0.903 | 0.903 |
| "conceptual (no shared words)" success@3 | 0.33 | – | 0.33 | **0.67** | – | – |
| latency p50 (ms) | 0.7 | 0.6 | 1.4 | 37 | 41 | 41 |

### Index lifecycle, isolation (Tideline, both hash and semantic configurations)

| Scenario | Result |
|---|---|
| a file edited: found by its new content | yes (hash and semantic) |
| …and its old content is gone | yes |
| a file deleted: no longer returned | yes |
| another project with a similarly named helper and a canary phrase | **0 leaks** in 6 probes; the other project finds its own document |

### Resource use (this container)

| Item | Value |
|---|---|
| Embedding server, resident memory | **516 MB** (F16 model, context 2048). Optional and separate from the application. |
| Application process memory | 52 → 58 MB after indexing 29 chunks with the semantic embedder (the vector cache is filled lazily on the first search; it is capped by `retrieval.vector_cache_mb`, default 512 MB, ≈ 3 KB per chunk at 768 dimensions) |
| Vector storage | 3,072 bytes per chunk (768 × float32): 89 KB for 29 chunks (hash: 1 KB per chunk at 256 dimensions) |
| Database size | 1.78 MB (semantic) vs 1.68 MB (hash) for the Tideline index |
| Indexing time | 3.3 s for 29 chunks with the semantic embedder (≈ 0.11 s per chunk, dominated by the embedding server on 4 CPU threads) vs 0.04 s with the hash embedder |
| Search latency added by semantic retrieval | ≈ 35–45 ms per query (one embedding call), against ≈ 1 ms for keyword-only |
| Process peak RSS of the evaluation run | 92 MB |

## Sensitivity sweep (values fixed before the run; **not** a tuning of the defaults)

| Variant | Tideline success@1 / exclusion / empty-on-irrelevant | FleetDesk success@5 / exclusion / empty |
|---|---|---|
| hybrid, keyword:vector weights 2:1 | 0.875 / 0.00 / 0.00 | 0.944 / 1.00 / 0.00 |
| hybrid, keyword:vector weights 1:2 | 0.969 / 0.00 / 0.00 | 0.944 / 1.00 / 0.00 |
| vector with a cosine floor of 0.60 | 1.000 / **1.00 / 1.00** | **0.889** / 1.00 / 1.00 (loses two queries) |
| hybrid with a cosine floor of 0.60 | 0.906 / 1.00 / 1.00 | 0.944 / 1.00 / 1.00 |

Top-1 cosine of the semantic model: queries **with** an answer 0.65–0.82 (Tideline), 0.58–0.85 (FleetDesk); queries
with **no** answer 0.50 (Tideline, 2 queries) and 0.54 (FleetDesk, 1 query). The floor of 0.60 was chosen *after* seeing
the first run's distribution on these same queries, so its good Tideline numbers are in-sample; on FleetDesk the same floor
removes relevant answers (top-1 scores as low as 0.58). It therefore ships **off** (`retrieval.min_vector_score = 0`).

## Interpretation (what the data supports, and what it does not)

* **Genuine semantic embeddings fix the failure RC2 documented.** Queries that share no words with their answer
  ("reimburse a customer for broken goods", "ignore tracker messages that arrived too late") are found at rank 1;
  on FleetDesk the conceptual category improved from 0.33 to 0.67 (success@3) and success@5 reached 1.0. This agrees in
  direction across two independent synthetic corpora.
* **The margin is small and the datasets are small.** With 29 and 23 chunks, top-3 covers a large share of the corpus, so
  keyword search already reaches success@3 = 0.97 on Tideline: the difference shows in rank-1 success and MRR, not in
  "found somewhere in the top 3". One query is 3–5 percentage points. Do not read a benchmark into these numbers, and do
  not extrapolate to large repositories, other languages, long documents or other embedding models.
* **Equal-weight hybrid is not better than semantic-only on these sets.** It scored slightly below semantic-vector on
  both (0.906 vs 1.000; 0.889 vs 0.944 success@1). Hybrid stays the default because exact identifiers, error strings and
  rare tokens are the classic weakness of embeddings (semantic-vector happened to handle all of them here, which is
  not guaranteed on a real codebase), and because it needs no embedding service to degrade gracefully. The weights are
  configurable; 1:2 (favouring vectors) did as well as the path/symbol boost on Tideline and no better on FleetDesk.
* **A path/symbol boost helped one dataset and not the other** (0.906 → 0.969 on Tideline; unchanged on FleetDesk): it
  stays off by default. It is explainable (`sources.path_symbol` records the matched fraction).
* **Vector search never says "I found nothing".** It returns the nearest chunks even for a nonsense query, which is why
  `exclusion` and `empty-on-irrelevant` are 0 without a floor. This is a property of nearest-neighbour search, not a
  bug; the floor (above) is the mitigation, and it needs per-model calibration on the operator's own data
  (`scripts/eval_retrieval_semantic.py` prints the top-1 cosine distribution for exactly that).
* **Keyword search wins on cost and on "found nothing" honesty**; semantic wins on meaning. They are complementary.

## Limitations

Synthetic data authored by the retrieval code's own authors; one embedding model (small, English, F16); two tiny corpora;
no large-repository or multilingual test; no measurement of the target laptop; no comparison with other embedding models
(a larger model such as `mxbai-embed-large` is available the same way but was not run); no end-to-end answer-quality
grading here (see REAL_INFERENCE_RESULTS.md for the single-sample RAG check).
