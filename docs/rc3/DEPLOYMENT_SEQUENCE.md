# First-time setup sequence (RC3)

Nothing here touches a physical machine; it is written from what was executed in a development container. Each step
says whether it is **Verified** (executed during RC3 and how), **Experimental** (code exists, not run in the real
environment) or **Operator** (needs your account, hardware or decision). Hostnames are fictional. Base procedures
(Compose, systemd, backups, remote access) are in [../DEPLOYMENT.md](../DEPLOYMENT.md); this page is the order to follow
and what to check at each step.

| # | Step | Status | How to know it worked |
|---|---|---|---|
| 1 | **Install** — Compose or virtualenv ([DEPLOYMENT.md](../DEPLOYMENT.md) §2–3). Python ≥ 3.11. | Verified (venv install, image smoke test in CI; Debian 13 host not tested) | `airag check-config` prints no errors; `GET /api/auth/status` answers |
| 2 | **Create the administrator** — `airag user create --admin <name>` (password on stdin). | Verified | log in at `http://127.0.0.1:8080` (loopback only by default) |
| 3 | **Validate local retrieval** with the built-in hash embedder (no model): upload a few documents, index, search. | Verified (tests + browser) | keyword results with line-accurate citations; `embedder_semantic: false` is shown honestly |
| 4 | **Validate with the simulated provider** (enabled by default for demos): chat, cancel, restart, conversation persists. | Verified (tests + browser) | Admin → Providers → **Diagnose…** shows the simulated provider as *not* real inference |
| 5 | **Optional: a real local model** — build/run `llama-server` or Ollama on the same machine. Start with a ≈ 1–2 B model to prove the plumbing. | Verified with llama.cpp + SmolLM2-1.7B ([REAL_INFERENCE_RESULTS.md](REAL_INFERENCE_RESULTS.md)); Ollama not run | `python scripts/validate_provider.py … --generate` ends `inference_verified=True`; then `python scripts/real_inference_smoke.py …` passes |
| 6 | **Google AI Studio (Gemini)** — Admin → Providers → *Google AI Studio (Gemini, native API)*; put the key in the **server's environment** (e.g. `AIRAG_GEMINI_API_KEY`), list the model id from *your* account; keep it approved for `public` only until you have read the current terms for your plan. | Experimental (never contacted) / Operator | Diagnose with the test prompt: every stage PASS; the key shows "variable is set", never its value |
| 7 | **OpenRouter** — preset *OpenRouter (free models only)*; `free_only` is on. | Experimental / Operator | Diagnose lists models with `free`/`PAID`; a paid or unknown model is refused before any request |
| 8 | **Kaggle GPU notebook** — upload `workers/kaggle-gpu/*.ipynb`; read the platform's current terms; set `I_HAVE_REVIEWED_THE_TERMS = True` yourself; leave `MODE = "batch"`; pin `HF_REVISION`, `LLAMA_CPP_REF`; run the cells top to bottom. | Experimental (never run on Kaggle; policy unverified) | pre-flight prints the detected GPUs and a memory estimate *before* any download; the smoke test passes before the job runs |
| 9 | **Kaggle TPU notebook** | Experimental, likely needs work (no TPU was available) | as above; the first request may compile for minutes |
| 10 | **Colab notebook** | Experimental; **the terms may not permit this use** | as above |
| 11 | **Optional semantic embeddings** — run an embedding model on a local OpenAI-compatible server (llama.cpp `--embedding`, Ollama), register it as a provider approved for the classes you accept, then set `retrieval.embedder = "openai_compatible"`, `embedding_provider`, `embedding_model`, and the model's required prefixes (nomic: `search_document: ` / `search_query: `) and `embedding_revision`. | Verified with nomic-embed-text-v1.5 ([SEMANTIC_RETRIEVAL_EVALUATION.md](SEMANTIC_RETRIEVAL_EVALUATION.md)) | Project index page shows `vector_coverage.complete`; changing any of these settings rebuilds the vectors (never mixes) |
| 12 | **Provider privacy configuration** — approve each provider only for the classifications you accept ([SECURITY_MODEL.md](../SECURITY_MODEL.md)). Cloud default: `public`. `local_only` data never leaves local providers. | Verified (tests) | a conversation of a class the provider is not approved for gets HTTP 409 with the reasons |
| 13 | **Backup and restore** — `airag backup create/verify/restore` ([DEPLOYMENT.md](../DEPLOYMENT.md) §4); the RC3 tables (`batch_jobs`, embedding profiles) are in the same database. | Verified (RC2 procedure; migrations 0002/0003 are covered by the upgrade tests) | `airag backup verify` passes on a copy |
| 14 | **Safe shutdown** — stop the app with SIGTERM (generations are cancelled, interrupted messages are marked, workers are deregistered); stop `llama-server`/Ollama separately. Notebooks end by themselves (`MAX_SESSION_HOURS`, `IDLE_EXIT_MINUTES`, `MAX_JOBS`); run the last cell to stop their inference server. | Verified for the app (tests); notebooks Experimental | no `streaming` messages remain after restart |
| 15 | **Removal and rollback** — to roll back RC3 → RC2 restore a backup taken *before* upgrading (migrations are forward-only); delete model files and the llama.cpp build by hand (they are outside the repository); revoke enrollment tokens (Admin → Workers). | Verified (procedure; RC2 documents the DB side) | the RC2 image starts on the restored data |

## Notes that cost time elsewhere

* **Upgrading from RC2**: migrations 0002 and 0003 run automatically at start. Existing hash-embedding indexes are kept (the
  key is unchanged). A provider-embedding index built by RC2 is rebuilt once, document by document, because its key format
  changed; keyword search keeps working meanwhile and vectors are used again only when every document is re-embedded.
* **Ports**: the application listens on 8080; do not give llama.cpp the same port. The examples use 8085 / 18081.
* **Old CPUs**: a llama.cpp built with `-march=native` on one machine can crash with "illegal instruction" on an older one.
  For the 2015 laptop build on that machine (or `-DGGML_NATIVE=OFF -DGGML_AVX2=ON -DGGML_FMA=ON`) and confirm with step 5.
* **Ollama context**: with the native adapter list `context_length` for each model so AIRAG sends `num_ctx`; through `/v1`
  Ollama silently truncates over-long prompts to its default window.
* **Model weights and licences** are not part of this repository; see [../THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md).
