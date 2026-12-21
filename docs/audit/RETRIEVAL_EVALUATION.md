# Retrieval evaluation

Reproducible, fully synthetic evaluation of the retrieval stack with the **default offline configuration** (hash
embeddings: lexical, not semantic). Run it yourself: `python scripts/eval_retrieval.py`; it is also a regression
guard (`tests/integration/test_retrieval_eval.py`).

## Dataset

`tests/fixtures/retrieval_eval/`: a 13-file fictional service ("FleetDesk": Python modules for billing, auth,
notifications and a job queue; a TOML settings file; runbook/architecture Markdown; two unrelated distractor
documents about a team lunch and holiday policy) and 19 queries in six categories: exact keyword, configuration
lookup, function/class identification, cross-file reasoning, conceptual (no shared words), unrelated documents /
no relevant document. Each query lists the files that answer it; some name a line that a cited chunk must contain.

**Limits of the dataset:** it is small (19 queries, 13 files), so differences of one query move a metric by 5 %;
with 13 files the top-5 covers 38 % of the corpus, which flatters recall; it is written by the same process that
wrote the code. Treat results as a regression guard and a directional signal, not as a benchmark. Two
"conceptual" queries first drafted for this set shared words with their answers ("inactive", "customer") and
scored perfectly with the hash embedder; they were rewritten to be word-disjoint.

## Results (hash embeddings; 19 queries)

| Metric | Keyword before → after | Vector | Hybrid before → after |
|---|---|---|---|
| success@1 | 0.61 → **0.83** | 0.72 | 0.78 → **0.83** |
| success@3 | 0.89 → 0.89 | 0.89 | 0.89 → 0.89 |
| MRR | 0.74 → **0.86** | 0.81 | 0.83 → **0.86** |
| coverage@5 (multi-file answers) | 0.85 → 0.85 | 0.87 | 0.87 → 0.87 |
| citation line accuracy | 0.60 → **1.00** | 1.00 | 1.00 → 1.00 |
| unrelated-document exclusion (top 3) | 1.00 | 1.00 | 1.00 |
| empty result for an irrelevant query | 1.00 | **0.00** | **0.00** |

By category (hybrid, success@3): exact keyword 1.0, configuration lookup 1.0, function identification 1.0,
cross-file reasoning 1.0, unrelated documents 1.0, **conceptual (no shared words) 0.33**.

## What changed and why

* **Query builder** (`retrieval/search.py::fts_query`): the index tokenizer keeps `_` inside tokens and does not
  split camelCase, so `smtp_host`, `send_with_retry` and `InvoiceCalculator` are single tokens that a
  natural-language query ("smtp host setting", "send with retry email", "invoice calculator class") never matched.
  Adjacent query words are now also tried joined (`smtp_host`, `smtphost`, …; at most 16 extra terms, all quoted,
  no schema change and no re-index). Measured effect above.

## Findings that were investigated and **not** changed

* **Irrelevant queries still return results in vector/hybrid mode.** Cosine scores overlap (relevant top-1: 0.20–0.73;
  irrelevant top-1: 0.12–0.40), so a global minimum score is not safe to pick without a real embedding model to
  calibrate against; context assembly therefore still includes the nearest chunks for a nonsense query.
  Recommendation: calibrate a `min_score` per embedding model once a real one is available.
* **Conceptual queries** (no shared words) are not served by hash embeddings (0.33 success@3 in hybrid). A real
  semantic model is required; none can run in this environment (no model, no network access to a model host), so
  semantic retrieval is **untested**. A small local embedding model behind Ollama/llama.cpp is the intended path
  (`retrieval.embedder = "openai_compatible"`); embedding text is only sent to providers approved for the data's
  classification (this audit made that check live: AUD-002).
* Chunking: small Python files are split per function/class with correct line ranges (line accuracy 1.0).
  Large-file chunk quality, PDF/DOCX extraction quality and duplicate handling were not evaluated.
