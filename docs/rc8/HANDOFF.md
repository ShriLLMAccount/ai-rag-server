# Handoff of RC8

State: [CURRENT_STATE.md](CURRENT_STATE.md). Result: [RC8_READINESS_REPORT.md](RC8_READINESS_REPORT.md). General advice: [../HANDOFF.md](../HANDOFF.md).

## Where things are

| | |
|---|---|
| `backend/airag/providers/base.py` | What a provider is: errors with their codes and words, capabilities and where a statement about them comes from |
| `backend/airag/providers/openai_compatible.py` | The adapter for most servers, and the parent of the two below: HTTP, limits, `free_only`, what must not leave the computer |
| `backend/airag/providers/gemini.py`, `ollama.py` | Their own request formats |
| `backend/airag/providers/registry.py` | Checks an entry, counts requests, repeats, daily limit, exchange of an entry while answers are running |
| `backend/airag/providers/status.py` | How far a provider is proven, and for which setup |
| `backend/airag/providers/diagnostics.py` | The test with real requests |
| `backend/airag/core/embedding.py`, `retrieval/service.py` | Choice of the embedding model, consent, indexing, search |
| `backend/airag/core/netpolicy.py` | Which address is this computer |
| `backend/airag/ops/trial.py`, `backend/airag/sample/` | `airag try` and the sample project |
| `workers/common/airag_runtime.py`, `airag_batch.py` | What the notebooks do: hardware, memory, models, download, jobs |
| `scripts/build_notebooks.py` | Writes the notebooks. Never edit those by hand |
| `frontend/static/js/providers.js`, `batch.js`, `indexing.js` | Providers, jobs, embeddings in the browser |
| `tests/integration/test_rc8_*.py`, `tests/unit/test_rc8_*.py` | One file per subject; those with `review` in the name fail on the commit that they name |
| `tests/e2e/provider_walk.cjs` | The way of a user in a browser |
| `tests/live/` | Real servers; each test says which variables it needs |

## Rules that hold it together

1. **Every request goes through `_check_model`.** A new kind of request of an adapter has to call it too, or `free_only` and "stays here" have a hole.
2. **A request counts when it is sent**, not when it is answered. `may_repeat` alone decides whether it is sent again. A new place that repeats asks it.
3. **"Verified" needs an answer.** A list, a health check or a prepared server is something else, and has its own word.
4. What was proven belongs to a setup: address, model, key, relevant settings. If one changes, `setup_of` changes, and the proof is gone.
5. Consent to an embedding model belongs to model, place and address. Whoever changes one of the three ends it.
6. Classification and approval are checked immediately before each part is sent, not only at the start. For requests to a model that is
   `with ProviderRegistry.approved(…)`, for vectors `with last_check(…)`. Both are asked again by `_count`, when a request really leaves: an
   adapter can spend seconds with the list of models before that.
7. An incomplete vector index is not searched. Vectors of two models are never compared.
8. Text from outside (errors, model names, results of jobs) is limited, searched for the key and shown as text.
9. An error is said in words. `in_words` adds what somebody can do.
10. What an earlier version stored or read from a file must go on working. `_tidy` puts it into its proper form; what cannot be used stops one
    provider, never the server, and `preflight`, `check-config` and `upgrade --dry-run` say so.
11. Notebooks: by hand is the default; worker mode needs a deliberate choice. Nothing that keeps a session alive.

## Things that cost time

* llama.cpp keeps old prompts in memory, 8 GB by default. With 16 GB always give `--cache-ram 256`.
* Ollama's imitation of the OpenAI interface leaves out the beginning of what is too long, without a word.
* A chat server and an embedding server cannot be the same process of llama.cpp.
* In a container, `127.0.0.1` is the container.
* A prepared server agrees with whoever wrote it. Two defects of this version showed only with real ones: the memory of llama.cpp and the prompt that
  Ollama shortened.
* The adapters know a few things by the *name* of a model: `_OWN_SAMPLING` and `_NEVER_THINKS` in `gemini.py`, `:free` at OpenRouter. When a vendor brings a new
  generation or changes a rule, look there first. The pages that were read, and when, are in the two `…_VALIDATION.md`.
* Full test run: about 40 minutes on one core; four parts at the same time take 15.

## What to do next

1. The owner's checklist; every surprise there is worth a test.
2. After the first real run at Gemini or OpenRouter: put the shape of real answers (without texts and keys) into the prepared servers.
3. After the first notebook on two T4: compare the estimate with reality and correct `airag_runtime.py`.
4. If the web is to be searched one day: [WEB_RESEARCH_DESIGN.md](WEB_RESEARCH_DESIGN.md), a design only.
5. Ideas that were left out on purpose: several questions in one job file, function calls in Google's own format, reranking, `max_price` for OpenRouter,
   Google's newer interface (Interactions API; the present one is called "legacy" but supported).
