# Handoff

For the next person or agent picking this up. Last updated 2026-12-21 (RC3).

> **RC3:** this branch is `0.1.0rc3` on top of the audit-hardened RC2 (`ab501f8`). Start with
> [rc3/RC3_READINESS_REPORT.md](rc3/RC3_READINESS_REPORT.md). RC2 and the original branch were not touched.

## Where things stand

* **RC3 (this branch, `claude/zen-volta-w0iqkz`)** is built on the exact RC2 commit `ab501f8`. Start with
  [rc3/RC3_READINESS_REPORT.md](rc3/RC3_READINESS_REPORT.md); the work history is in [WORK_LOG.md](WORK_LOG.md) (section "RC3").
  RC1 (`claude/sharp-hypatia-8a9to6`, PR #1) and RC2 (`claude/adoring-bardeen-cjsdo1`, PR #2) were not touched; nothing
  has been merged, released or deployed; the RC3 draft PR has **not** been opened (it waits for the owner).
* Status: **experimental inference-enabled release candidate.** One real local model (llama.cpp, SmolLM2-1.7B) and one
  real embedding model (nomic-embed-text-v1.5) ran through the whole application; **no external provider, Kaggle/Colab
  session, GPU/TPU or the target laptop was ever used.** Details: [PROJECT_STATUS.md](PROJECT_STATUS.md).
* Tests: dev container 572 passed / 10 skipped (Python 3.13 and 3.11); GitHub Actions has not run on RC3.
  [TEST_RESULTS.md](TEST_RESULTS.md).

## Next actions, in order

1. **Owner decisions**: open the RC3 draft PR against `claude/adoring-bardeen-cjsdo1` (proposed configuration in the
   readiness report); read the Kaggle/Colab terms ([rc3/PROVIDER_POLICY_REVIEW.md](rc3/PROVIDER_POLICY_REVIEW.md)); decide
   which providers may receive which data classes.
2. **Validate one external provider** with `scripts/validate_provider.py` (Gemini or Ollama first; OpenRouter with
   `--free-only`), then the opt-in `tests/live` tests. Record results in TEST_RESULTS.md under "live".
3. **Hardware validation** on the target laptop ([HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md)): rebuild
   llama.cpp without `-march=native`, repeat `scripts/real_inference_smoke.py` there.
4. **First notebook run** only after the terms are read: smallest catalogue model, `MODE = "batch"`
   ([rc3/BATCH_WORKFLOW.md](rc3/BATCH_WORKFLOW.md)); record hardware, estimate vs reality, timings.
5. Engineering follow-ups: sharded GGUF download in the notebooks; calibrate `retrieval.min_vector_score` per embedding
   model on real data; larger/other embedding models; an answer-grounding strategy that does not make small models echo
   their prompt (see KNOWN_ISSUES 29); Monaco behind a flag; signed backup manifests.

## Running things

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

```bash
.venv/bin/python -m pytest -q -ra
```

* Docker sandbox tests need a Docker daemon and `docker build -t airag-sandbox:latest sandbox/`;
  otherwise they skip.
* Browser test: `cd tests/e2e && npm ci --ignore-scripts && npx playwright install chromium`.
* Notebook templates are generated: edit `scripts/build_notebooks.py`, run it, commit both.

## Gotchas learned the hard way

* FastAPI resolves annotations from module globals: import `Request` and friends at module level,
  never inside a factory function, or parameters silently become query parameters (broker 422 bug).
* A second `TestClient` on the same app must **not** be entered as a context manager in tests: its
  shutdown closes the shared database.
* The FastAPI test client sends `Host: testserver`; `tests/conftest.py` adds it to `allowed_hosts`.
* In restricted networks the Docker build cannot reach Debian mirrors: build with
  `--build-arg APT_PACKAGES=""` (no git in the image) and pass a CA bundle as the `extra_ca` build
  secret if TLS is intercepted.
* The browser walkthrough needs a fresh data directory; stale data from earlier runs confuses it.
* `git` refuses repositories owned by another user ("dubious ownership"); run the suite as the owner of
  the checkout.

## Things that must stay true

See [AGENTS.md](../AGENTS.md). In short: no secrets or personal details in the repository; security
defaults stay on; no implicit provider fallback; no unapproved execution or patch application; no
keepalive or quota tricks; no merges, releases, tunnels or paid resources without the owner.
