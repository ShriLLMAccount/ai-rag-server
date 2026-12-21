# Provider compatibility (RC3)

Status vocabulary — no single word like "working" is used, because partial validation is the normal case:

| Evidence level | Meaning |
|---|---|
| **Unit** | pure functions (parsing, mapping, arithmetic) |
| **Mocked HTTP** | `httpx.MockTransport` returning bytes written from the public API shape (or captured, where stated) |
| **Real local HTTP** | the real adapter over a real loopback socket to a **fake** server written by the project |
| **Real local model** | the real adapter and the real application against a real pretrained model served by a real inference server on this machine |
| **Live external** | the real external service was contacted with a real credential |

**No live external service has ever been contacted by this project.** "Real local model" is the highest level reached.

## Validation matrix

| | Adapter implemented | Protocol tested with fixtures | Real local endpoint tested | Actual model inference tested | Live external service | Authentication tested | Streaming tested | Embeddings tested | Remaining blockers |
|---|---|---|---|---|---|---|---|---|---|
| **llama.cpp** (`openai_compatible`, preset `llama_cpp`) | yes | yes — fixtures **captured from a real server** | **yes** (real `llama-server` built here) | **yes** — SmolLM2-1.7B-Instruct Q4_K_M, full application path | n/a (local) | **yes** — API key accepted, wrong key → `auth` (real server) | **yes** — real SSE, cancellation stops decoding (`/slots` idle) | **yes** — nomic-embed-text-v1.5 via `/v1/embeddings` (768-d, ranks by meaning) | CUDA/GPU builds, large models, the 2015 laptop's CPU (the dev binary uses AVX-512; rebuild with `-DGGML_NATIVE=OFF -DGGML_AVX2=ON`) |
| **Ollama** (`ollama` native adapter; `/v1` also works via `openai_compatible`) | yes (native `/api/chat`, `/api/tags`, `/api/show`, `/api/embed`; sends `num_ctx`) | yes — written from documentation, **not captured** | yes — against a project-written fake over real sockets (incl. cancellation closing the socket) | **no** (the Ollama binary could not be obtained: `ollama.com` blocked) | **no** | partly (bearer via `api_key_ref`; no real Ollama auth exists) | mocked + fake-server | mocked only | a real Ollama server; confirm NDJSON fields, `/api/show` capabilities and `num_ctx` behaviour on the version you run |
| **Gemini** (`gemini` native adapter) | yes (`streamGenerateContent?alt=sse`, `systemInstruction`, `usageMetadata`, `RetryInfo`, `models` listing with token limits, `batchEmbedContents`, inline images) | yes — written from documentation, **not captured** | yes — project-written fake over real sockets (key only in `x-goog-api-key`; wrong key → auth; redirects refused) | **no** | **no** (no key; `ai.google.dev` blocked; no call was made) | fixture only (HTTP 400 `API_KEY_INVALID` mapped to `auth`) | mocked + fake server | mocked (batch splitting, validation) | a real key; confirm current model ids, free-tier quotas and the exact error envelopes |
| **OpenRouter** (`openai_compatible`, preset `openrouter`, `free_only` guard) | yes | yes — written from documentation, **not captured** | partly (generic `openai_compatible` path over real sockets) | **no** | **no** | mocked (401/402/429 mapping) | mocked (comments, in-stream error objects) | not applicable | a real key; free-model availability and data policies change — `free_only` refuses unknown/paid models before sending |
| **Kaggle GPU** (notebook, batch or worker mode) | notebook template + helpers | helpers: unit + executed cells with simulated hardware; batch protocol: real app + real script | the batch round trip runs against a fake local inference server | **no** | **no** | n/a (batch: no credential) / worker enrollment tested over loopback | n/a | n/a | an account, the real allocation, llama.cpp CUDA build/pin, GGUF repo/file/commit pin, **policy review** (pages unreachable) |
| **Kaggle TPU** | **experimental** notebook (bf16 + vLLM TPU) | per-chip sharding/replication arithmetic (unit) | — | **no** | **no** | — | — | — | no TPU was available; vLLM TPU package/version, XLA compile time, the platform's rules all unknown |
| **Colab** | notebook template + helpers | as Kaggle GPU | — | **no** | **no** | — | — | — | an account/plan and the **terms** (may not permit this use at all) |
| **Local worker box** (`worker_pool`) | yes (RC1/RC2) | real worker client ↔ real app over loopback | yes | with a fake inference server only | n/a | enrollment/lease/fencing tested | yes | no | the future inference hardware |
| **Manual batch** (`batch_export`) | yes (RC3) | real app + the real notebook-side script + fake inference server | yes | **no** (fake server) | n/a | n/a (no credential exists) | n/a | n/a | a first real notebook run |

## What each adapter honestly reports

`GET /api/providers` returns a `capability_report`; `streaming`, `vision`, `embeddings`, `usage_reporting`,
`cancellation` and `model_discovery` are reported with their source (`adapter`, `configured`, `discovered`).
**`tools` and `json_mode` (structured output) are always reported as not implemented** — the chat path has no request
support for them — even if a server offers them, and configuration cannot switch them on. Image input is reported only
where the operator declared it or the server reported it for that model. Discovered values: served context window
(llama.cpp `meta.n_ctx`, not the trained length), vision (`architecture.input_modalities`), per-model context and output
limits (Gemini, OpenRouter), pricing → `free` (OpenRouter).

## Error handling, retries and cost safety (all adapters)

* Typed errors: `auth`, `rate_limited` (with `retry_after_s`), `context_length`, `bad_request`, `unavailable`,
  `timeout`, `policy`, `capacity`, `cancelled`, `internal`.
* `Retry-After` (seconds or HTTP date), Gemini `RetryInfo`, and OpenRouter body hints are honoured: one bounded retry,
  waits are cancellable and capped at 30 s; a longer wait fails fast with the wait named in the message. Daily-quota
  exhaustion (Gemini `…PerDay…`), OpenAI `insufficient_quota` and HTTP 402 are **not retried** (`policy`/non-retryable): no
  retry ever tries to spend money.
* Retries happen only before any output; nothing is re-sent after the first token; no implicit fallback to another
  provider (explicit, ordered, approved fallbacks only).
* `free_only` (OpenRouter): a request is sent only for a model the provider reported as zero-priced at the last
  discovery, or whose id ends in `:free`; routing fields (`models`, `route`, `provider`, `transforms`) in per-model
  generation settings are dropped so a request cannot be re-routed to a paid model.
* Private-network inference endpoints are allowed only as `local`/`private_remote` providers; metadata/link-local
  addresses, embedded URL credentials, `cloud` + internal addresses, redirects and environment proxies for local providers
  remain refused exactly as in RC2.

## How an operator validates a provider (staged)

```bash
python scripts/validate_provider.py --kind ollama --locality local --base-url http://127.0.0.1:11434 \
    --model <model> --generate            # network, auth, discovery, availability, generation, streaming, usage
GEMINI_API_KEY=… python scripts/validate_provider.py --kind gemini --locality cloud --api-key-env GEMINI_API_KEY \
    --model <model id from your account> --generate
```

Without `--generate` only discovery-level GET requests are made. With it, one tiny **synthetic** prompt is sent (it may
count against a quota). The same stages are available in the admin UI (**Providers → Diagnose…**), via
`POST /api/providers/{id}/diagnose` and `airag provider-check <id>`. The report separates the stages and states
`inference_verified` only after a real generation produced text; a canned (simulated) provider is never reported as
verified. Opt-in pytest versions live in `tests/live/` and are skipped without the `AIRAG_LIVE_*` variables.
