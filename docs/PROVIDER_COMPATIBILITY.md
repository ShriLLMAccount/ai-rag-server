# Provider compatibility

> **RC9:** Groq and Cloudflare, the decision about costs that every cloud provider needs, and the order of providers for a failure are in [rc9/PROVIDER_COMPATIBILITY.md](rc9/PROVIDER_COMPATIBILITY.md),
> [rc9/COST_CONTROLS.md](rc9/COST_CONTROLS.md) and [rc9/PROVIDER_ROUTING.md](rc9/PROVIDER_ROUTING.md).
>
> **RC8:** the other providers, with what was tried for real, is in [rc8/PROVIDER_COMPATIBILITY.md](rc8/PROVIDER_COMPATIBILITY.md), and the way from an empty
> installation to the first answer in [rc8/PROVIDER_SETUP_GUIDE.md](rc8/PROVIDER_SETUP_GUIDE.md). This page keeps the general rules.

**Nothing on this page has been verified against a live external service or on a GPU or TPU.** What Google, OpenRouter, Kaggle, Colab and
Ollama write themselves was read on 2026-12-29 (RC8); the pages linked above say what, and where. Read each
provider's current terms, usage policies and limits yourself before connecting it, and record what you checked.

> **RC3 and RC4** tested `openai_compatible` against a real llama.cpp server with several local models. That, and the
> comparison of every adapter with the providers' current official documentation, is in
> [rc4/MODEL_COMPATIBILITY.md](rc4/MODEL_COMPATIBILITY.md). It is newer than this page. No external service has been used.

## Evidence levels

| Level | Meaning |
|---|---|
| Mocked | Adapter tested against `httpx.MockTransport` responses written to match the public API shape. |
| Fake server | Tested over real loopback HTTP against `tests/fixtures/fake_inference.py`. |
| Live | Tested against the real server or service. **No provider has reached this level.** |

## Provider kinds

| Kind | Covers | Locality | Evidence |
|---|---|---|---|
| `simulated` | Deterministic offline responses for tests and demos. No inference. | local | Unit/integration, browser |
| `openai_compatible` | Any server implementing `POST /chat/completions` (SSE streaming), `GET /models`, optionally `POST /embeddings`. | configured | Mocked + fake server |
| `worker_pool` | Jobs queued for enrolled workers; the worker runs an OpenAI-compatible server locally. | `worker_pool` | Fake server + real worker client over loopback |

What the `openai_compatible` tests pin: request shape (`model`, `messages`, `stream`,
`stream_options.include_usage`, `max_tokens` clamped per model, `seed`, configured generation options),
SSE parsing with trailing usage chunk and `[DONE]`, error mapping (401/403 auth, 429 rate limit, 400
context length, 404/422 bad request, 502/503/504 unavailable, other 5xx internal), no redirect
following (keys are never sent to another host), cancellation, timeouts, connection errors, model
discovery merged with configured models, Ollama `/api/tags` discovery, embedding order and count,
bounded retries only before any output, and image parts only for providers declaring `vision`.

## Presets and per-provider notes

| Preset | Default base URL | Notes | Status |
|---|---|---|---|
| `llama_cpp` | `http://127.0.0.1:9931/v1` (until RC7: 8080, the port of this application) | `llama-server`; `--alias` sets the served model id; `--embedding` for embeddings. | Real local models, see [rc8/LOCAL_INFERENCE.md](rc8/LOCAL_INFERENCE.md) |
| `ollama` | `http://127.0.0.1:11434/v1` | `/v1` compatibility API plus native `/api/tags` discovery. Prefer the kind `ollama`: this interface leaves out the beginning of a prompt that is too long. | Real local models, see [rc8/LOCAL_INFERENCE.md](rc8/LOCAL_INFERENCE.md) |
| `vllm` | `http://127.0.0.1:8000/v1` | OpenAI-compatible server. | Live-unverified |
| `openrouter` | `https://openrouter.ai/api/v1` | Cloud. Optional attribution headers via `extra_headers` (non-secret). Free-model availability and rate limits change; check before relying on them. Data policy differs per upstream model; approve only `public` unless you have checked. | Live-unverified |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai` | Cloud, Google AI Studio key. The compatibility layer does not cover every Gemini feature. Free-tier terms may allow use of submitted data for product improvement; check the current terms and approve only `public` unless you have a plan whose terms you have checked. | Live-unverified |
| `groq` | `https://api.groq.com/openai/v1` | Cloud. RC9; written after its documentation. No schema is sent, because Groq cannot stream such answers. Limits per model come with every answer and are shown. | Live-unverified |
| `cloudflare` | `https://api.cloudflare.com/client/v4/accounts/ACCOUNT_ID/ai/v1` | Cloud, Workers AI. RC9; the address holds the number of your account. | Live-unverified |
| `openai` | `https://api.openai.com/v1` | Cloud. Not used by the project (no paid resources). | Live-unverified |

Cloud providers must use HTTPS. API keys are given as `env:NAME` or `file:/path` references. All example
configurations ship **disabled** and approve cloud providers for `public` data only.

## Notebook workers

Notebook templates are generated by `scripts/build_notebooks.py` into `workers/`. They require a person
to launch them, start with a terms-review gate that defaults to **off**, take secrets from the platform's
secret store or a prompt, bind the inference server to `127.0.0.1` inside the notebook, fetch the worker
client only with a pinned SHA-256, and stop at a configured session length. They contain **no keepalive,
anti-idle or quota-avoidance code**, and none may be added.

### Kaggle and Colab

What the notebooks run, which models fit and what was never tried: [rc8/KAGGLE_GPU.md](rc8/KAGGLE_GPU.md),
[rc8/KAGGLE_TPU.md](rc8/KAGGLE_TPU.md) (experimental), [rc8/COLAB.md](rc8/COLAB.md). The usual way is a job that you carry by hand
([rc8/BATCH_WORKFLOW.md](rc8/BATCH_WORKFLOW.md)); worker mode is off until you have found a rule of the platform that permits it.
Colab's FAQ forbids it in sessions free of charge.

### Local inference box (future laptop)

Configuration only: run `llama-server`, Ollama or vLLM on the box, then either add it as an
`openai_compatible` provider with `locality = "local"` or `"private_remote"`, or run the worker client
there as a `worker_pool`. See `workers/local/README.md` and
[HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md).

## Checklist before enabling any real provider

1. Read the provider's current terms, acceptable-use and data-use policies; note the date.
2. Decide which classifications it may receive; approve only those.
3. Store the key outside the repository (`env:` or `file:` reference); never commit it.
4. Enable it, press **Admin → Providers → Test**, which sends an invented text.
5. Record the result in `docs/TEST_RESULTS.md` under a "live" heading with the date and versions.
