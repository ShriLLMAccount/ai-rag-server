# RC3 implementation plan

Order follows the brief's priorities. Status is updated as work lands; see WORK_LOG.md for dated detail.

| # | Work item | Status |
|---|---|---|
| 1 | Real local inference: build llama.cpp from a verified source, fetch digest-verified GGUF models, run the whole application path (`scripts/real_inference_smoke.py`), record results | **done** (REAL_INFERENCE_RESULTS.md) |
| 2 | Fix what real inference exposed (llama.cpp context-overflow mapping, discovered context length) | **done** |
| 3 | Provider adapters: `Retry-After`, honest capability discovery, native Gemini and Ollama adapters, OpenRouter free-only guard, llama.cpp `/props`; protocol fixtures; opt-in live validation script and operator diagnostics | **done** (live external services not contacted) |
| 4 | Semantic retrieval: embedding profile (model, revision, dim, normalisation, prefixes, chunking, index version), safe re-embedding, dimension checks, weighted explainable hybrid ranking, real-embedding provider via a local OpenAI-compatible server | **done** |
| 5 | Retrieval evaluation with real embeddings (recall@k, precision@k, MRR, latency, index time, memory, size) | **done** (one real model, tiny datasets) |
| 6 | End-to-end RAG with a real LLM and a real embedding model, including negative questions | **done** (one small model: findings in REAL_INFERENCE_RESULTS.md) |
| 7 | Policy review attempt (Kaggle/Colab), notebook rework (hardware detection, fit estimate, smoke test, bounded jobs), TPU labelled experimental if no reliable runtime | **done** (policy pages unreachable; nothing run on Kaggle/Colab) |
| 8 | Manually initiated bounded-batch export/import workflow (digests, expiry, duplicate protection, untrusted results) | **done** |
| 9 | Provider setup UI + diagnostics (admin API, masked credentials, staged validation) | **done** |
| 10 | Deployment documentation, status/known-issues/security docs, final targeted audit, readiness report, version `0.1.0rc3` | **done** (targeted review in the readiness report; draft PR waits for the owner) |

Rules in force throughout: no secrets or personal infrastructure in the repository, no model weights committed, no
paid resources, no keepalive code, notebook connectivity stays opt-in and off by default, no implicit provider
fallback, external-provider tests are opt-in and excluded from CI.
