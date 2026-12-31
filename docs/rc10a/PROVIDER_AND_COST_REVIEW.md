# Providers, costs, notebooks and batch work

Baseline 9b72d872ca64fb5bd80943173f8c0432e879d9ab, checked before and after; work was done in a copy made with `git archive`; at the end the copy was compared with a fresh one: identical (own files under `_own/` and caches aside).
**Everything executed here is simulated**: providers are transports inside the process or servers on 127.0.0.1. No AI provider, search service, notebook service or real model was used.
Contacted for real: public documentation, and Docker Hub for nine small manifests (see Notebooks).

Findings: CLAUDE-025 to CLAUDE-034 in [FINDINGS.md](FINDINGS.md); CLAUDE-006 (a provider removed from the file stays in use) belongs here too.

## Evidence levels of the subject

| Part | This review | Project (its own claim, not repeated here) |
|---|---|---|
| llama.cpp, Ollama (local) | simulated | real, small models on a processor (RC4 to RC9) |
| OpenRouter, Gemini, Groq, Cloudflare | simulated, and compared with their public pages | simulated |
| vLLM, LM Studio, OpenAI | general adapter tests only | simulated |
| Notebook cells | existing tests executed: scripted server, simulated hardware | the same, and once for real on a processor |
| Kaggle, Colab, any GPU or TPU, a second computer | **never tried** | **never tried** |

## Every way out of the application

Found by search for network and process calls outside the tests, then read.

| Call site | Purpose | Connection switch | Data class | Cost record |
|---|---|---|---|---|
| openai_compatible `_get_json` (GET) | lists, prices, /key, /generation, /api/tags, /api/ps | request hook `_may_connect` | carries no text | not needed |
| openai_compatible POST chat, embeddings, rerank, api/embed | model work | the same hook | route, then again at each POST (`last_check`) | ticket demanded by the hook |
| gemini streamGenerateContent, batchEmbedContents | model work | the same client and hook | the same | the same |
| ollama /api/chat; /api/show | model work; facts of a model | the same | the same | /api/show is exempt; nothing in the application calls it |
| worker pool | job for a notebook | when submitted and again when claimed | the same twice | none (not charged) |
| batch export | file, no connection | documented as allowed offline | when made, and again at download | none |
| research/service | search | `connections.blocks` | public only, approved by a person with a token | own daily limit |
| gitops | clone, push | before the name is looked up | allowlist of hosts | - |
| sandbox, broker, ops/trial | this computer | - | - | - |
| scripts/validate_provider.py | operator's check | **none** (finding) | invented text only | **none** (finding) |

Redirects are not followed (tested, 307 to another host: one request, typed error). Environment proxies: only for cloud unless `trust_env_proxy` is set (finding).
A name that resolves to a public address: refused in offline mode; the gap between look-up and connection is documented (KNOWN_ISSUES).

## What was executed

| Check | Result |
|---|---|
| Existing tests, first group (costs, review_costs, connections, routing ×2, batch ×2, notebooks, fit, model verification, privacy) | 278 passed |
| Existing tests, second group (review notebooks, worker ×3, openai_compatible, protocol variants, rc8 protocols, official pages, research, agent_notebook) | 268 passed |
| `build_notebooks.py --check` | exit 0: the three notebooks are the output of the present source |
| `review/rc10a/repro/prov/offline_all_operations.py` | recorder at the level of sockets and name lookups. Control: attempts in 46 of 64 operations (the other 18 are as expected: 7 for the server on this computer, 6 "limits of the key", which only OpenRouter has, and 5 pages that only show stored data). `own_network`: 0 of 64 not allowed. `this_computer`: 0 of 64. Idle: only own servers and the entry with `background_checks` |
| `review/rc10a/repro/prov/routing_matrix.py` | 576 questions (4 classes × 6 first providers × 3 failures × local-only × order × mode), all other providers named as fallbacks: 755 POST requests, **0** at a forbidden place, 0 from free to paid, 0 repeated after a cloud provider may have worked; 72 cost records for 72 cloud requests |
| `review/rc10a/repro/prov/provider_faults.py` | 46 faulty or strange answers (36 OpenAI-compatible, 10 Gemini): 45 as expected, 1 finding; 15 malformed lists: 13 handled, 2 findings |
| `review/rc10a/repro/prov/budgets.py` | 200 requests at once through two entries of one account, budget $1.05, $0.10 each: exactly 10 sent. Borders of day, month and leap day in UTC right. Clock set back 36 h: refuses. kill -9: record `reserved`, after the start `unknown`. Text of digits: finding |
| `review/rc10a/repro/prov/cost_records.py` | three findings |
| `review/rc10a/repro/prov/batch_carried.py` | export, real `airag_batch.py` as a process, import. 8 of 8 single changes refused; result of another job, also with rewritten id: refused; half a file: refused; 8 imports at once: 1 taken, 7 refused; broken answer: no result file; repeat works; question changed after export: job cancelled, import refused |
| `review/rc10a/repro/prov/worker_lost_claim.py`, `ways_around.py`, `small_amounts.cjs` | findings, with controls |

The programs of `review/rc10a/repro/prov/` print PASS, DEFECT, LIMIT or a note. Run them with Python 3.12 and the dependencies of the project; `AIRAG_SRC` names the source tree.

## Invariants that held in every case tried

* No request with text leaves for a class, a locality or a connection mode that does not allow it, also not as a fallback or a repeat.
* Fallbacks come only from the named list. Reviews, agent, evaluation and research pass no fallback list at all (read in the code), so nothing replaces their model.
* A local-only conversation does not reach a cloud model through "propose a search question" (suspected, tried, refuted: refused with 409).
* `advertised_zero` or `confirmed_zero` never came from missing, negative, boolean, text, NaN or infinite numbers at the OpenAI-compatible adapter.
* Requests that never left have no record; refused ones cost 0; 500, 502, 504, time-outs and broken streams are unknown.
* A local first provider may fall back to a paid one if that one is named and approved for the class. This is documented and shown in the interface.

## Comparison with the official pages (read during this review)

| Page | Compared | Result |
|---|---|---|
| OpenRouter: provider selection, usage accounting, limits, models, errors | max_price (dollars per million tokens; per request; per image), refusal if no endpoint fits, cost, is_byok, upstream_inference_cost, /key, 402 in flight, X-Should-Retry, X-RateLimit-Reset, error in the stream | agrees. Not considered by AIRAG: `overrides`, `image`, reasoning and cache prices in the estimate (finding); free_only is careful with them |
| Gemini: generateContent, rate limits (the address leads to aistudio.google.com) | endpoint, usage fields, reasons for the end, limits per project, midnight Pacific time | agrees; all listed reasons are handled or refused. AIRAG's own day is UTC, so `daily_request_limit` and Google's day differ by 7 to 8 hours; both facts are documented, not their combination |
| Groq: rate limits, structured outputs | headers, no streaming with a schema | agrees |
| Cloudflare: pricing, errors | 10,000 Neurons, 00:00 UTC, codes 3036, 3040, 5028, 5035 | agrees |
| Ollama: chat page and api/types.go | truncate, shift, counters | the page does not explain truncate and shift; the source has both |
| llama.cpp server README | chat, embeddings, reranking, models, cache-ram | addresses agree |
| Colab FAQ | forbidden uses, 12 hours | docs/rc8/COLAB.md agrees. "Running distributed computing workers" is not allowed in free sessions: worker mode must stay off there, as documented |
| Kaggle: notebooks, tpu, efficient-gpu-usage | 12 h, 9 h with TPU, 20 min and 60 min idle, 30 h GPU, 20 h TPU, T4 x2, 20 GB | docs/rc8/KAGGLE_*.md agree |
| Kaggle: terms, acceptable use | - | **not verified**: the pages gave no text without a browser. The quotations in KAGGLE_GPU.md rest on the project's own reading |

The pages were read through a tool that summarises them; the Kaggle pages, types.go and the README as files.

## Notebooks and hardware estimates

* Digests: all 9 pinned manifests exist and hash to the pinned value. The catalogue has 16 models; the other 7 have no source. The weights in the catalogue equal the size of the largest file for all 6 GGUF entries. The manifest of devstral lists a second file, 0.8 GiB (6.1 %) more in all (not opened); the three bf16 manifests list 0.02 to 0.2 % more. No model was downloaded.
* The formula for the context (2 × layers × KV heads × head size × 2 bytes) is right for models with full attention; for models with a sliding window or compressed attention it is too high, the careful side.
* Two T4 count as two memories. Examples at 8192 tokens: qwen3-coder-30b-a3b needs 10.7 of 13.5 GiB on each of two and does not fit one; qwen2.5-coder-32b 12.6 of 13.5 (marginal); qwen3-32b on eight TPU chips 10.3 of 14.7. Overheads are guesses, as the source says.
* Models and the source of llama.cpp are pinned by checksum. `vllm-tpu==0.35.0`, `uv` and `cmake` come from PyPI by name or version, without a checksum.
* Settings: `export_ttl_hours` outside 0.1 to 336 is accepted and silently limited (14 days are documented). A result that was computed in time and imported after the expiry is refused, so the work is lost; documented.

## What is left before a legitimate hands-on notebook trial

1. The owner reads the terms of Kaggle and Colab; worker mode stays off, jobs are carried by hand, *public* data only.
2. An account with Internet switched on in the session (may need verification).
3. First run without an accelerator and with the smallest model; then a GPU. Unknown until then: does the CUDA build work, how long does it take, speed, real memory, disk outside /kaggle/working, which TPU is offered.
4. A generous `export_ttl_hours` (for example 72), because sessions end and results expire.
5. Write down the numbers of the last step of the notebook beside the predictions of `airag_fit.py`.

## Not examined

* Real behaviour of any service, model, GPU, TPU; real prices; whether max_price works as documented; quality of answers.
* The full run of the existing test suite (somebody else's task); tests/live.
* Notebook cells in a real Jupyter; the real compilation; own Hugging Face sources beyond the existing tests.
* Fallbacks when a class rises through an attachment or a retrieved passage: read, and covered by existing tests, not in the matrix.
* Two running server processes with one database; long clock jumps during a request; git push in the offline test (same function as clone, read only).
* airag_worker.py was read, and run only by the existing tests; the worker listener with TLS was not examined.
* Pages in a browser; only the formatting code of costs was executed.

## Remaining uncertainty

The budget is an estimate and the severity of the finding about it depends on the price list of the model that the owner chooses. A spending limit or an account without credit at the provider stays the only hard limit, as COST_CONTROLS.md says.
