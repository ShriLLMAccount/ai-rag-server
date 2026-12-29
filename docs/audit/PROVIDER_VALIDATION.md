# Provider validation (RC2 audit)

> A record of RC2. The present state is in [../rc8/PROVIDER_COMPATIBILITY.md](../rc8/PROVIDER_COMPATIBILITY.md).

**No live provider was contacted and no real inference was run by this audit.** No credentials were requested, no
credit was purchased, no GPU/TPU/notebook session was started. Every statement below carries one of these labels:

| Label | Meaning |
|---|---|
| **Executed** | A test in this repository ran and passed in this environment (mocked transport or loopback fixture). |
| **Reasoned** | Derived by reading the templates and public specifications from memory; *not* run, *not* checked against a current source. |
| **UNVERIFIED** | Depends on a provider fact (policy, quota, hardware, package behaviour) that could not be read here. |

## 1. Official policy verification — still UNVERIFIED

On 2026-12-21 an attempt was made to read `research.google.com/colaboratory/faq.html`, `www.kaggle.com/docs/notebooks`
and `www.kaggle.com/terms`. All three failed with DNS resolution errors: the environment's network allowlist
does not include `research.google.com` or `www.kaggle.com`. Nothing was read, and no workaround (mirrors, search
snippets, third-party summaries) was used. Consequently **every Kaggle/Colab quota, session limit, accelerator type
and acceptable-use statement in this repository remains UNVERIFIED**, exactly as the previous session left it.
*To close this:* the operator reads the current pages (or allows those two hosts for a future session) and records
the date and the clauses relied on in `docs/PROVIDER_COMPATIBILITY.md`. The notebooks' terms-review gate stays
**off by default**, and no keep-alive, anti-idle, restart-to-evade-limits, account-rotation or tunnelling code exists
or was added; manual launch and a bounded session length remain the only supported pattern.

## 2. Protocol behaviour of the OpenAI-compatible adapter — Executed (mocked)

`tests/integration/test_provider_protocol_variants.py` (new) plus the existing `test_openai_compatible.py` pin the
following shapes. They were written from public API knowledge, **not** captured from live servers.

| Variant (server family) | Behaviour verified |
|---|---|
| SSE comment/keep-alive lines, `event:` lines, role-only first delta (OpenRouter, others) | ignored; text unaffected |
| `reasoning_content` deltas, `content: null` + `tool_calls` (vLLM/llama.cpp reasoning and tool models) | not shown as answer text; stream completes |
| Final usage chunk with `choices: []` and extra fields such as `cost` (OpenRouter, llama.cpp) | accepted; usage reduced to integer token counts |
| Error body as a JSON array (Gemini), as an object (OpenRouter), HTML 502, empty body | mapped to a typed `ProviderError`; no crash |
| Error object inside the stream after output (OpenRouter) | `started_output=True`, not retried |
| Stream ending without `[DONE]`/`finish_reason`, or empty | **was reported as a complete answer; fixed (AUD-024)** |
| Endless line / error body / discovery body | **was unbounded; fixed (AUD-014)** |
| `/models` variants: OpenAI list, Gemini `models/…` ids, llama.cpp extra keys, junk entries, non-object JSON | merged/ignored safely (**baseline crashed on junk entries and non-object JSON**; 3 of 11 variant tests failed there) |
| Ollama `/api/tags` discovery | executed (existing test) |
| Embeddings with malformed items | typed error (**baseline `KeyError`**) |
| Redirects, timeouts, cancellation, bounded retries only before output, vision gating | existing tests, pass |

Not verifiable offline: real model ids, `stream_options` support per server, context-length error wording, usage
reporting differences, tool-calling, image formats, rate-limit headers (`Retry-After` is not honoured: retries use a fixed
1 s pause and are bounded).

## 3. Provider-related security/privacy defects found and fixed

AUD-003 credential headers in `extra_headers`; AUD-004 environment proxy used for local providers; AUD-007
metadata/link-local/internal provider URLs and legacy IPv4 spellings; AUD-002 embedding calls ignoring revoked
approvals; AUD-014 unbounded responses; AUD-019 untrusted `usage`. See FINDINGS.md.

## 4. Kaggle GPU template (2× T4) — Reasoned, UNVERIFIED

Reviewed `scripts/build_notebooks.py` (`kaggle_gpu`). Not run.

* **fp16 only** on T4 (compute capability 7.5, no bfloat16): the template uses `--dtype half`. ✔ consistent.
* **vLLM on T4 is the main risk.** Recent vLLM releases have been moving to an engine/attention backends aimed at
  compute capability ≥ 8.0; T4 may need an older pinned version or an environment switch. The template leaves
  `VLLM_VERSION` empty and asserts it is set — correct, but the operator needs to be told *why*. **llama.cpp (CUDA arch
  75) is the safer path on T4** and splits layers across two PCIe GPUs without needing NVLink; tensor parallelism over
  PCIe (vLLM) is slower.
* **Memory arithmetic (Reasoned, from remembered model cards):** Qwen2.5-Coder-32B AWQ ≈ 19 GB of weights over 2 × ~15 GB
  usable = fits with ~10 GB/GPU headroom before CUDA context; KV cache ≈ 0.25 MiB/token (64 layers × 8 KV heads × 128 ×
  2 × 2 B), so an 8k context ≈ 2 GB. Plausible, not measured. Throughput on T4 will be low (single-digit tokens/s for a
  32B model is typical for this class of hardware; not measured).
* **Qwen3-Coder-30B-A3B GGUF Q4** (~17–19 GB depending on quantiser) fits across both GPUs with llama.cpp; the MoE's
  ~3B active parameters make it the best throughput candidate **if** the file and template exist as listed (placeholders
  `<org>/<file>` are deliberately left for the operator).
* **Model choice is not assumed optimal:** the open-model landscape changes quickly and cannot be checked offline.
  Smaller coding models (≈7–14B at 4–8 bit) fit one T4 and may be a better first test.
* **Build time:** compiling llama.cpp with CUDA inside the notebook takes minutes and counts against the session.
* **Model-download verification (changed in this audit):** the templates previously downloaded by repository/file
  name only. They now require `HF_REVISION` (a 40-hex commit), pass it to `hf_hub_download`/`--revision`, and verify
  `MODEL_SHA256` for GGUF files when set (warning when empty). The helper is unit-tested
  (`tests/unit/test_notebook_model_verification.py`); the notebooks themselves are not run.

## 5. Kaggle TPU template (v5e-8) — Reasoned, UNVERIFIED

* TPU is **not** interchangeable with CUDA: the template uses a separate vLLM TPU distribution (`VLLM_TPU_PACKAGE`,
  empty until verified), no CUDA flags, tensor-parallel 8.
* Arithmetic: Qwen2.5-32B bf16 ≈ 65 GB over 8 × 16 GB HBM (128 GB) plausible; tensor-parallel 8 requires the number of KV
  heads (8 in that model, from memory) to divide evenly ✔.
* First requests trigger XLA compilation (minutes); the template waits up to 3600 s for readiness, but the application's
  default queue/job deadlines (`job_queue_timeout_s=120`, pool `job_deadline_s`) must be raised for TPU pools or early
  requests will time out.
* Which TPU type/quota Kaggle currently offers is UNVERIFIED (the template says v5e-8; earlier public material mentioned
  v3-8). `--revision` pinning added as for GPU.

## 6. Colab template — Reasoned, UNVERIFIED

Single-GPU llama.cpp with the same pinning. Whether Colab's terms allow serving model output to an external
application from a notebook, and what idle/session limits apply, is exactly what could **not** be read. Do not use it
until the operator has read the current terms.

## 7. External APIs and local servers

* **llama.cpp / Ollama (local):** the recommended first live test (no data leaves the machine). Checklist in
  PROVIDER_COMPATIBILITY.md; with this audit the adapter no longer routes local traffic through an environment proxy.
* **Gemini / OpenRouter:** adapters tolerate the documented shape variants (Executed, mocked). Free-tier data-use terms
  are provider-specific and UNVERIFIED; approve cloud providers for `public` data only unless the terms were read.
* **Cost safeguards:** `daily_request_limit` per provider exists; no spend tracking exists. No credits were purchased.

## 8. Remaining requirements before any live claim

An operator-run test of one local server (llama.cpp or Ollama) with a small model; for cloud APIs a personal key
supplied by the operator through `env:`/`file:` references; for notebooks a Kaggle/Colab account, a reviewed copy of the
current terms, a pinned vLLM/llama.cpp version, pinned model commit and checksum. Record results in `docs/TEST_RESULTS.md`
with the date, versions and what was actually executed.
