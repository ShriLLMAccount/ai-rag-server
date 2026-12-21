# RC3 initial assessment

Date: 2026-12-21. Written **before** any RC3 code change, from reading the RC2 tree and running it.

## Baseline

| Item | Value |
|---|---|
| RC2 commit | `ab501f83d493391e568fdb1b04e26efc81de8537` (verified with `git ls-remote`; = head of `claude/adoring-bardeen-cjsdo1`, PR #2) |
| RC1 commit | `821916d262f738a23f7910d63c88de94f6ad0756` (`claude/sharp-hypatia-8a9to6`, PR #1) |
| Working branch | `claude/zen-volta-w0iqkz`. The environment only permits pushing to this assigned branch, so the preferred name `inference-integration-rc3` is **not used**. The branch started at `main` (`783debc`, an ancestor of RC2) and was **fast-forwarded to the exact RC2 commit** before any change; no history was rewritten. RC1, RC2, PR #1 and PR #2 are untouched. |
| Baseline test run (dev container, Python 3.13, no Docker daemon) | **364 passed, 2 skipped** in 116 s. The 2 skips are the Docker sandbox modules (no daemon here); they hide the 15 sandbox tests that bring the reported RC2 total to 379. Ruff clean. |

The development container (4 vCPU Xeon with AVX-512, 16 GB RAM) is **not** the target laptop; nothing measured
here predicts its speed.

## What the environment allows (determines what can be validated)

| Resource | Reachable? | Consequence |
|---|---|---|
| `registry-1.docker.io` + `auth.docker.io` | yes | GGUF models published as OCI artifacts in Docker Hub's `ai/` namespace can be fetched and digest-verified (`scripts/fetch_oci_model.py`) |
| `pypi.org` / `files.pythonhosted.org` | yes | llama.cpp source obtained from the `llama-cpp-python` sdist (SHA-256 checked against PyPI) and built here |
| `ghcr.io` | manifests yes, **blobs no** (redirect to `pkg-containers.githubusercontent.com`, blocked) | the official llama.cpp server image cannot be pulled |
| `huggingface.co` | **no** | no Hugging Face downloads (sentence-transformers, HF GGUFs, HF model cards) |
| `ollama.com`, `openrouter.ai`, `ai.google.dev`, `kaggle.com`, `research.google.com`, `colab.research.google.com` | **no** (403 from the egress proxy) | no Ollama binary, no live OpenRouter, no official Gemini/Kaggle/Colab documentation; those facts stay UNVERIFIED |
| `generativelanguage.googleapis.com` | reachable at the network level, **no API key available** | no live Gemini call can be made; none was attempted |
| GPU / TPU | none | notebooks cannot be run; only static and hardware-independent validation |

## Classification of existing functionality

**A. Implemented and verified (executed, before RC3)** — accounts/CSRF/Origin/Host/rate limits; conversations,
SSE streaming, cancellation, resume, interrupted-response recovery (simulated provider + browser); FTS5/BM25 keyword
retrieval, project isolation, incremental indexing, secret exclusion/redaction, citations; hash-embedding vector
path and RRF hybrid; workspace/patch/git/sandbox features; backups; the worker protocol with leases, fencing and
revocation (real worker client against a fake server over loopback); 379 tests, CI green on the original branch.

**B. Implemented, tested only through simulation or mocks** — the `openai_compatible` adapter (mocked transport and a
fake loopback server written by the same author); provider embeddings (`ProviderEmbedder`, mocked HTTP); privacy
routing for embeddings; the worker pool with a *fake* inference server; model-download verification helpers in the
notebooks (unit-tested functions only).

**C. Implemented but technically incomplete** (found by reading; several confirmed by running a real model)

1. `Retry-After` is ignored; retries use a fixed 1 s pause (documented in the RC2 audit).
2. Context-overflow detection requires the words "context" **and** "length" in a 400 body. llama.cpp says
   `exceed_context_size_error` / "exceeds the available context size" → mapped to a generic `bad_request`
   (**reproduced with the real server**, see REAL_INFERENCE_RESULTS.md).
3. `Capabilities` are a free-form configuration dictionary with defaults (`streaming=True`, `cancellation=True`,
   `max_context=8192`); nothing is discovered from the server, so the UI can claim capabilities nobody verified.
   Discovered `context_length` is always `None` for llama.cpp.
4. No native Gemini adapter (only the OpenAI-compatibility endpoint, which lacks system-instruction/safety/usage
   detail and has a different error shape); no native Ollama chat adapter, so Ollama's context size (`num_ctx`)
   cannot be set (Ollama silently truncates over-long prompts to its default window when driven via `/v1`).
5. No guard against paid OpenRouter models: a configured model id is sent as-is.
6. **Embeddings:** the model key is `provider:<id>:<model>` only. Model *revision*, dimensions, normalisation,
   query/document prefixes (required by e.g. nomic-embed), chunking parameters and index format are not recorded, so
   changing any of them silently produces incomparable vectors under the same key. A dimension mismatch makes vector
   search quietly return nothing. Interrupting a re-embedding leaves a mixture of old-key and new-key documents
   with no coverage signal.
7. `configuration/providers.toml.example` writes `models = ["example-coder-7b-q4"]` (strings) but the code reads
   `m["id"]` — an example that cannot load (see tests below; confirmed when exercised in RC3).
8. Notebooks are generated templates with `UNVERIFIED` placeholders; no hardware detection, no memory estimate, no
   smoke test before registering, no model-size/fit check.

**D. Documented but not implemented** — Pinecone (documented as not implemented; fine); *manual bounded-batch
workflow* for notebooks (mentioned as an idea in earlier notes; **no code exists**); semantic embeddings "by default"
(only a handoff suggestion); provider diagnostics beyond a health check.

**E. Blocked by external infrastructure** — Kaggle GPU/TPU and Colab execution (no accounts, no accelerators here);
live Ollama (binary not obtainable here); physical target-laptop validation.

**F. Blocked by provider policy** — whether Kaggle/Colab permit a notebook to act as an inference backend for another
application is **unknown**: their terms are not reachable from this environment. See PROVIDER_POLICY_REVIEW.md.

**G. Blocked by missing credentials** — Gemini, OpenRouter (and any other cloud API): no keys exist and none were
requested. Only operator-run validation can close these.

## Assessment of security/privacy controls that RC3 must not weaken

Provider URL validation (`validate_base_url`, no credentials in URLs, cloud ≠ internal, no metadata/link-local),
`extra_headers` credential rejection, no redirect following, no environment proxy for local providers, response size
bounds, classification routing (`privacy.provider_allows`), explicit fallbacks only, live evaluation of embedding
approvals (`ProviderEmbedder.allows`), worker enrollment tokens (hashed, single-use), job fencing, secret redaction
before indexing, untrusted-context delimiters. RC3 changes in these areas are tested with regression tests and
reviewed in the final targeted audit.

## Prioritised plan

See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).
