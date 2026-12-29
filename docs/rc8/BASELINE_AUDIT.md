# RC8 baseline audit

Audited: RC7 at `7f5260027f3485ac1445f72822a2e18c9bd0419e` (branch `claude/relaxed-allen-nysc12`), 2026-12-29.
Method: reading the code paths named below, then the full test suite. A finding marked *read* was seen in the code; the
regression test that reproduces it is named in [WORK_LOG.md](WORK_LOG.md) once it exists.

## Baseline test result

Development container, x86_64, 4 CPUs, 15 GB RAM, no GPU, Python 3.13, Docker 29: **2553 tests, 2540 passed, 11 skipped,
2 expected failures** (known grounding gaps from RC5). Skipped: 9 live-provider tests (no server or key), the real-model
coding test, and ShellCheck (not installed here; CI runs it). Lint, notebook freshness and the secret scan pass.

## Evidence levels used in all RC8 documents

| Level | Meaning |
|---|---|
| Implemented | the code path exists |
| Mock-tested | our side of the protocol was tested against prepared responses |
| Loopback-tested | real HTTP against a simulator on this machine |
| Real local model | a real model produced the output on this machine |
| Checked against official material | compared with the vendor's API description, documentation, source or package (named, with date) |
| Live external | a real request to the vendor's service |
| Untested | none of the above |

A higher level never follows from a lower one.

## State of the components at the baseline

| Component | Implemented | Mock | Loopback | Real local model | Official material | Live external |
|---|---|---|---|---|---|---|
| OpenAI-compatible chat, streaming, discovery | yes | yes | yes | llama.cpp (RC3–RC6) | llama.cpp source | no |
| Gemini, native API | yes | yes | yes | – | API description and `google-genai` package (RC4) | no |
| Gemini through the compatibility layer | yes (preset) | generic only | generic only | – | no | no |
| OpenRouter, free-only guard | yes | yes | yes | – | no (site blocked) | no |
| Ollama, native API | yes | yes | yes | no | `ollama` Python package | – |
| vLLM, LM Studio | generic adapter only | generic | generic | no | no | – |
| Embeddings: llama.cpp | yes | yes | yes | nomic-embed-text v1.5 (RC3) | – | – |
| Worker pool | yes | yes | yes | llama.cpp (RC3) | – | – |
| Batch export and import | yes | yes | yes | llama.cpp (RC3) | – | – |
| Kaggle GPU, Kaggle TPU, Colab notebooks | yes | structure and helpers | helpers | no | package versions | no |

## Findings

P0 = wrong, lost or leaked data, or cost. P1 = blocks or misleads the user. P2 = smaller.

### Notebooks and batch

| ID | P | Finding |
|---|---|---|
| N1 | 0 | `_guard_fetch` in `scripts/build_notebooks.py` puts `MODE = globals().get("MODE", "worker")` into the notebooks. A skipped configuration cell therefore means **worker mode**: enrollment and credential access that nobody chose. |
| N2 | 0 | `airag_batch.run_job` writes a result with `finish_reason: "stop"` if the server's stream breaks off after some text. The import then stores half an answer as a complete one. |
| N3 | 0 | `airag_worker.process` does the same for jobs of a worker pool. |
| N4 | 1 | Both skip unreadable stream lines without a word: text is lost, the answer counts as complete. |
| N5 | 1 | The result names the alias of the server (`airag-model`), not the model that ran. A user who asked for one model and ran another is not told. |
| N6 | 1 | A batch job cannot be cancelled, although the schema has the status. |
| N7 | 1 | Nothing shows what a job file contains before it is downloaded. |
| N8 | 1 | The notice "Batch job … was prepared" is a complete assistant message and goes into the prompt of the next question. |
| N9 | 2 | No small default for a first smoke test; the download cell handles one file only. |

### Providers

| ID | P | Finding |
|---|---|---|
| P1 | 0 | `free_only` accepts a model that no list contains if its id ends in `:free`. A name is not a price. |
| P2 | 0 | `free_only` looks at the prices for prompt and completion only, and its model list never becomes stale. |
| P3 | 0 | The Gemini and Ollama adapters override `stream_chat` and `embed` and never call the guard: `free_only` is **ignored without a word**. |
| P4 | 0 | With `free_only`, four routing fields are removed from the configured generation settings; others that cost money (`plugins`, `web_search_options`) pass. |
| P5 | 0 | A request that timed out or lost its connection *after* it was sent is repeated automatically. The provider may have processed and charged the first one. |
| P6 | 1 | A stream line that is not JSON is skipped: the answer is stored as complete with a gap. `"choices": null` or a choice that is not an object raises an untyped error. |
| P7 | 1 | Whether an image is sent depends on the provider's setting, never on the model's, although the adapter knows it (`model_vision`). |
| P8 | 1 | No test result is kept. The interface shows what was declared, and says "tools: not implemented" although the coding agent uses them. |
| P9 | 1 | The quick setup for llama.cpp suggests port 8080, which this application itself uses. |
| P10 | 2 | Gemini: newer finish reasons are unknown to the adapter; a retired model gives a general "not found". |
| P11 | 2 | Ollama shortens a text that is too long for the embedding model unless told otherwise; nobody learns of it. |
| P12 | 0 | A provider for Ollama on the own computer is declared `local`, but Ollama forwards requests for models named `…:cloud` or `…-cloud`, and for own names of such models, to ollama.com. Data approved as `local_only` could leave the machine. Found later than the others, while reading the server's source for this release. |

### Embeddings and retrieval

| ID | P | Finding |
|---|---|---|
| R1 | 0 | One failed embedding request ends the whole index run. With the embedding computer switched off, new documents cannot even be found by keyword. |
| R2 | 0 | After a change of the embedding provider, the next index run sends the whole collection to the new one. No preview, no question. |
| R3 | 1 | The embedding provider can be chosen only in the configuration file. |
| R4 | 1 | The interface does not say that documents without vectors are found by keyword only. |

### Found later

L1 to L7 were seen only when real programs answered (llama.cpp and Ollama 0.40.26 on the development computer), L8 and L9 while the
interface was being written.

| ID | P | Finding |
|---|---|---|
| L1 | 0 | Ollama leaves out the first messages of a prompt that is too long and answers anyway. The adapter did not ask it not to. |
| L2 | 0 | An own name for a model that Ollama passes on to ollama.com got past the check of P12, which looked at the name only. |
| L3 | 1 | Ollama lists `name:latest`; a provider configured with `name` was reported as "model not available". |
| L4 | 1 | llama.cpp answers a text that is too long with HTTP 500 (not 400). It counted as an outage, was repeated, and stopped the indexing of all other documents. |
| L5 | 1 | Ollama's imitation of OpenAI's interface cuts a text for embedding without a word. |
| L6 | 1 | A provider stayed "not checked" after a successful diagnosis. |
| L7 | 1 | `llama-server` keeps up to 8 GB of old prompts in memory by default. No instruction said so; the target computer has 16 GB. |
| L8 | 1 | The form for a new provider suggested `AIRAG_GEMINI_API_KEY` as the reference of the key, and saving it failed: it lacked `env:`. |
| L9 | 1 | In an installation with Docker, `127.0.0.1` in the address of a provider is the container. The error did not say so, and the compose file gave the computer no name. |

### What was found in order

Routing takes no provider that was not selected or listed as a fallback. Keys are references, sent in headers only, never
returned; redirects are not followed; addresses are validated. Vectors of different models are never compared. A batch
result is bound to job, input and nonce, is imported once, by its owner, before it expires. `summarize` in the diagnostics
reports a simulated provider as not verified.
