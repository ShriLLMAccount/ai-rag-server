# RC3 readiness report

**Status: experimental inference-enabled release candidate (`0.1.0rc3`).** A real local language model and a real
embedding model have run through the whole application. **No external inference provider, no GPU/TPU session, no Kaggle or
Colab notebook and no physical deployment has been validated, and no independent review has taken place.** This is not
production-ready and says nothing about large-model quality.

Everything below was executed in a development container (4 vCPU Xeon, 16 GB RAM, Python 3.13 and 3.11) unless stated.
"Targeted review" in §8 is the author's own check of the RC3 diff, **not** an independent security audit.

## 1. Baseline comparison

| Item | Value |
|---|---|
| RC2 baseline | `ab501f83d493391e568fdb1b04e26efc81de8537` (branch `claude/adoring-bardeen-cjsdo1`, PR #2), verified with `git ls-remote` |
| RC1 | `821916d` (`claude/sharp-hypatia-8a9to6`, PR #1) — untouched |
| RC3 branch | `claude/zen-volta-w0iqkz`, fast-forwarded from `main` to the exact RC2 commit before any change (the environment permits pushes only to this assigned branch; the preferred name `inference-integration-rc3` could not be used). No history was rewritten; RC1, RC2, PR #1, PR #2 and `main` are unchanged |
| Final RC3 commit | the head of `claude/zen-volta-w0iqkz` (`git log -1`; a report cannot name the hash of the commit that contains it) |
| Size vs RC2 | ≈ 100 files, ≈ +20,000 lines (about half is documentation, test fixtures and archived result files; ≈ 4,400 lines of non-test, non-doc source) |
| Tests, original | RC2 reported 379 passing (with Docker, browser, perf). Reproduced here **without a Docker daemon**: 364 passed, 2 skipped (the two Docker modules hide the 15 sandbox tests) |
| Tests, final | **572 passed, 10 skipped** on Python 3.13; Python 3.11 result in §10. The 10 skips are 8 opt-in live tests and the 2 Docker modules. Ruff clean; notebooks current; secret scan (tree and history) 0 findings |
| CI | **GitHub Actions has not run on RC3.** The five RC2 job categories were each exercised locally where possible (lint, tests on 3.11 and 3.13, headless Chromium test, notebook check, secret scan); the Docker sandbox, image build and dependency audit were **not** run here |
| Performance vs RC2 | equal within run-to-run noise; RC2's vector-cache memory reduction preserved (335 MB peak for 100k × 768 in both). [PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md) |

### What changed (significant)

* **Real inference proven end to end** with a pretrained 1.7 B model via llama.cpp, with defects found and fixed (§2).
* **Providers:** native Gemini and Ollama adapters; llama.cpp context-overflow fix; HTTP 402/408/529 mapping; `Retry-After`;
  OpenRouter `free_only`; honest capability report; served-context/vision/pricing discovery; staged diagnostics (UI, API, CLI,
  operator script); opt-in live tests.
* **Retrieval:** embedding profiles, resumable per-document re-embedding, dimension/finite checks, query/document prefixes,
  weighted fusion, optional path/symbol boost and cosine floor (all default off), a real-embedding evaluation.
* **Notebooks:** hardware detection, memory pre-flight, one pinned model, smoke test, bounded run, safe default `MODE = "batch"`.
* **Batch workflow:** manually carried jobs and results, import-once, expiry, untrusted results.
* **Fixes in existing behaviour:** broken example config; embedding failure during indexing (500 → 502); simulated provider can
  no longer be reported as verified inference.

## 2. Inference validation matrix

Full matrix with evidence levels: [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md). Summary (✔ done · ◐ partial · ✘ not done):

| | Adapter | Fixture-tested | Real local endpoint | Real model inference | Live external | Auth | Streaming | Embeddings | Remaining blockers |
|---|---|---|---|---|---|---|---|---|---|
| **llama.cpp** | ✔ | ✔ (captured from a real server) | ✔ | ✔ SmolLM2-1.7B Q4_K_M | n/a | ✔ key ok / wrong key | ✔ incl. cancel | ✔ nomic-embed-text-v1.5 | CUDA, big models, target CPU (dev binary is AVX-512) |
| **Ollama** | ✔ native | ✔ (documentation-derived) | ◐ fake server over sockets | ✘ | ✘ | ◐ | ◐ | ◐ mocked | binary not obtainable here |
| **Gemini** | ✔ native | ✔ (documentation-derived) | ◐ fake server over sockets | ✘ | ✘ | ◐ fixture | ◐ | ◐ mocked | no key; docs unreachable |
| **OpenRouter** | ✔ + `free_only` | ✔ (documentation-derived) | ◐ generic path | ✘ | ✘ | ◐ mocked | ◐ mocked | n/a | no key; free availability changes |
| **Kaggle GPU** | ◐ notebook | ◐ helpers + executed cells | ◐ batch round trip vs fake server | ✘ | ✘ | n/a | n/a | n/a | account, allocation, pins, **policy** |
| **Kaggle TPU** | ◐ experimental | ◐ per-chip arithmetic | ✘ | ✘ | ✘ | n/a | n/a | n/a | no TPU; vLLM-TPU unknown |
| **Colab** | ◐ notebook | ◐ as Kaggle GPU | ✘ | ✘ | ✘ | n/a | n/a | n/a | account; **terms may forbid** |

**Real inference, concretely** ([REAL_INFERENCE_RESULTS.md](REAL_INFERENCE_RESULTS.md)): all required stages passed —
register, discover, stream (6 delta events), persist, **restart the application process and reload**, retrieve with
`context delivered to the model` verified from the request the model server received, cancel (server stopped decoding),
wrong key → `auth`. Speed on this CPU: 14–15 tokens/s decode, 105–125 tokens/s prompt, 3.2 GB RSS (server), 113 MB (app).

**End-to-end RAG** (real LLM + real embedder; 9 answerable + 3 unanswerable questions; separate outcomes):

| Outcome | Result |
|---|---|
| Retrieval of the right document | 9/9, all at rank 1 (incl. a paraphrase with no shared words) |
| Context delivered to the model | 9/9 |
| Real generation | 9/9 |
| Correct answer (substring check) | 9/9 |
| Model-emitted correct citation `[n]` | **0/9** (the model ignores the instruction; the UI's source list comes from retrieval) |
| Unanswerable questions answered "not in sources" | **0/3** — it invented answers |
| Persistence across restart | ✔ (messages and citations identical) |

A tempting prompt change scored 9/9 correct and 9/9 cited under a naive grader and was shown, by reading the answers, to make
the model echo its prompt and invent a source file; it was **reverted** and the grader hardened (unit-tested).

## 3. Semantic retrieval results

Full tables, sensitivity sweep and caveats: [SEMANTIC_RETRIEVAL_EVALUATION.md](SEMANTIC_RETRIEVAL_EVALUATION.md).

* **Implemented providers:** hash (lexical, default, `semantic = false`), OpenAI-compatible `/embeddings` (llama.cpp, Ollama `/v1`,
  vLLM…), native Ollama `/api/embed`, native Gemini `batchEmbedContents`. No embedding model is mandatory or loaded in-process.
* **Real model tested:** nomic-embed-text-v1.5 (137 M parameters, 768-d, F16 GGUF 274 MB, Apache-2.0, digest-verified) via
  llama.cpp `--embedding`; 516 MB RSS; ≈ 40 ms per query embedding; ≈ 0.11 s per indexed chunk; 3 KB of vector per chunk.
* **Headline (two tiny synthetic corpora, 34 + 19 queries):** semantic-vector success@1 1.00 / 0.94 vs keyword 0.88 / 0.83 and
  RC2 hash-hybrid 0.84 / 0.83; word-disjoint "conceptual" queries 0.33 → 0.67 success@3 on FleetDesk. Equal-weight hybrid was
  slightly *below* semantic-only on both sets. Nearest-neighbour search never answers "nothing": exclusion and empty-result rates
  are 0 without a calibrated cosine floor (a floor of 0.60 fixed that on one set and cost recall on the other).
* **Not claimed:** a benchmark, large repositories, other models, other languages, the target laptop.

## 4. Provider policy results

[PROVIDER_POLICY_REVIEW.md](PROVIDER_POLICY_REVIEW.md). **Official pages read: none.** `kaggle.com`, `research.google.com` and
`colab.research.google.com` were refused by the session's egress proxy (and a separate web-fetch tool failed DNS); `ai.google.dev`,
`openrouter.ai` and `ollama.com` likewise. No third-party summary was used as policy. **Verified restrictions: none. Unverified
assumptions: all** (permission to serve inference from a notebook, session/quota limits, accelerator generations, tunnels).
**Supported connectivity modes:** manual batch (default, no connection to the server); worker polling (outbound HTTPS) only
behind an explicit operator flag. **Disabled/experimental:** worker mode by default; the TPU notebook; anything inbound/tunnel
(none exists). **Operator decisions:** read the terms and record clauses; choose provider data classes; optionally allow the three
hosts for a future documentation-fetch session.

## 5. Deployment readiness

* **Done in the development environment:** install, full suite on 3.11 and 3.13, headless-browser walk including the new admin UI,
  a real local model and embedder through the real app, backup/restore procedures (RC2), migrations 0002/0003 (backfill tested).
* **Real inference tests:** `scripts/real_inference_smoke.py`, `scripts/real_rag_e2e.py`, `tests/live/` (5 passed against real local servers).
* **Container validation:** **not repeated** for RC3 (no Docker daemon here); RC2's compose/image checks stand but were not re-run.
* **Remaining external account requirements:** Gemini key, OpenRouter key (free tier), Kaggle and/or Colab accounts.
* **Remaining accelerator requirements:** any GPU/TPU session for the notebooks; the future inference box.
* **Physical hardware validation still required:** the target laptop (rebuild llama.cpp without `-march=native`; repeat the smoke test).
* **Setup order:** [DEPLOYMENT_SEQUENCE.md](DEPLOYMENT_SEQUENCE.md) (15 steps, each labelled verified/experimental/operator).

## 6. Resources and scope notes

No paid resources, tunnels, DNS changes, releases, merges or pull requests were made. No credentials were requested or used.
Model weights (≈ 1.3 GB) live outside the repository and are git-ignored; the only network sources were PyPI (a hash-checked llama.cpp
source archive) and Docker Hub's `ai/` namespace (digest-verified weights). The unrelated RAG Lite project and the target laptop
were not accessed.

## 7. Known limits (summary; full list in [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md) items 7–10, 27, 29–36)

Small models invent answers and ignore citation instructions; evaluation datasets are tiny and self-authored; Gemini/Ollama/OpenRouter
shapes are documentation-derived and unconfirmed; notebooks never ran and the memory overheads are heuristics; batch results cannot be
authenticated; RC2 provider-embedding indexes rebuild once; `tools`/structured output are not implemented.

## 8. Targeted review of the RC3 diff against RC2 (author's own; not an independent audit)

Method: read the diff for each risk on the checklist, grep for the patterns (credentials in logs/URLs, new network call sites, sleeps and
loops), write failing tests for anything found, and check that the tests fail on RC2.

| Risk | Outcome |
|---|---|
| Credential exposure | Keys are read via `resolve_secret` and used only as request headers (`Authorization` / `x-goog-api-key`); no log statement or error message carries them (tests assert absence in reports, errors and URLs). The admin list returns only whether the variable is set |
| Unauthorized external transmission | Diagnostics send a fixed synthetic prompt only on request; embeddings keep the live approval check and now record `skip:` for unapproved classes; batch export only through an approved `batch_export` provider, never `local_only`. **Found and fixed: `free_only` did not guard embedding calls** (a paid embedding model would have been called) |
| SSRF regression | New adapters inherit `validate_base_url`, no redirects, no env proxy for local providers (tested, incl. a real redirecting server); URLs are built only from the configured base and a validated model id |
| Unsafe model downloads | `fetch_oci_model.py` verifies digest and size, caps bytes, sanitises file names, never executes content (tested, 14 cases); notebooks pin a 40-hex revision and optional SHA-256, download one file |
| Incorrect capability claims | `tools`/`json_mode` cannot be switched on by configuration; the report states why. **Found and fixed (earlier): configuration could claim any capability** |
| Broken streaming / unbounded retries | Streams without a finish marker still fail; cancellation closes the socket (real-socket test). Retries: ≤ `max_retries` (≤ 5), each wait ≤ 30 s, cancellable, none after output — worst case ≈ 2.5 minutes of waiting for one request (was ≈ 5 s); quota/402 are never retried |
| Excessive memory | App process +6 MB with a real embedder; vector cache unchanged; model servers are separate optional processes |
| Incompatible embedding indexes | Key includes the full profile; dimension/finite checks; per-document resume; partial indexes never searched (tests incl. interruption and switch-back) |
| Incorrect retrieval citations | Citation line accuracy 1.0 on both datasets with real embeddings; **model-emitted markers are not trustworthy (0/9)**, documented |
| Unsafe notebook connectivity | Default batch mode has no code path to the server; worker mode needs the terms flag; no inbound ports; bounded by session/idle/job limits; tests assert no keepalive patterns |
| Duplicate job execution | Batch import is an atomic once-only transition (race simulated); worker leases unchanged from RC2 |
| Broken existing functionality | All RC2 tests still pass; **found and fixed: cosine "off" value dropped negative similarities (changed RC2 behaviour)**; **inlined batch module's `__main__` guard would have exited a notebook** (found by executing the cells) |

Fail-first check ([results/failfirst_check.py](results/failfirst_check.py)): six RC3 behaviours were run against the exact RC2 tree and
the RC3 tree. **All six fail on RC2** (context-overflow classification, bare-string `models`, capability claims, `Retry-After`, mixed
embedding dimensions stored — observed `[4, 8]` —, unhandled 500 on embedding failure) **and all six pass on RC3.** The newer
behaviours (`free_only`, floors, batch, diagnostics, notebooks) have no RC2 counterpart to fail on.

Not reviewed: anything outside the RC3 diff; dependency CVEs (no dependency was added); the Docker/compose paths.

## 9. Proposed draft pull request (NOT opened — waiting for your approval)

* Base: `claude/adoring-bardeen-cjsdo1` (RC2) · Head: `claude/zen-volta-w0iqkz` · **Draft**, no auto-merge, no merge into `main`.
* Title: `RC3: real inference validation, native Gemini/Ollama adapters, semantic retrieval, notebook pre-flight, manual batch jobs`
* Body (use the repository's PR template if it has one): summary of §1; evidence table of §2 with the explicit statement that no
  external service was contacted; test results with environment labels (§10); the limits of §7; owner decisions of §4; a note that
  GitHub Actions has not yet run on the branch and that PR #1/#2 are untouched.

## 10. Test result record

| Run | Result |
|---|---|
| Python 3.13, full suite | 572 passed, 10 skipped, 150 s (with the dev models present via `AIRAG_DEV_MODELS`; 571 passed, 11 skipped without, because one real-GGUF-header test skips) |
| Python 3.11, full suite | 572 passed, 10 skipped, 157 s |
| Browser walk (headless Chromium, 6 admin tabs + 2 new provider-dialog steps) | passed, no unexpected console problems |
| Opt-in live tests against real local servers | 5 passed (llama.cpp + embeddings); 3 external-provider tests skipped (no credentials) |
| Fail-first cross-check | RC2: 6 failed; RC3: 6 passed |
