# Handoff

For the next person or agent picking this up. Last updated 2026-12-21 (RC2 audit).

> **RC2:** branch `claude/adoring-bardeen-cjsdo1` (based exactly on `821916d`) is the audit-hardened 0.1.0rc2. Start with
> [audit/RC2_READINESS_REPORT.md](audit/RC2_READINESS_REPORT.md); open decisions are listed there. The original
> branch and PR #1 were not touched.

## Where things stand

* Branch `claude/sharp-hypatia-8a9to6` holds all work; `main` has only the initial README and LICENSE.
  Nothing has been merged, released or deployed, and no pull request exists.
* Status: **experimental release candidate — development-environment tested, physical deployment and
  live-provider validation pending.** Details: [PROJECT_STATUS.md](PROJECT_STATUS.md).
* Tests: RC2 head: 379 pass in the development container (Docker, browser and perf included); the original 238
  were reproduced on the baseline. GitHub Actions has **not** run on the RC2 branch yet (the original branch was green). Details: [TEST_RESULTS.md](TEST_RESULTS.md).
* Work history with reasons: [WORK_LOG.md](WORK_LOG.md).

## Next actions, in order

1. **Owner decisions** (see PROJECT_STATUS.md "Outstanding decisions"): merge to `main`; Dependabot;
   code scanning; which providers to approve for which data; sandbox isolation; remote access.
2. **Hardware validation** on the target laptop: [HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md),
   section A first (install, test suite, compose, perf, sandbox, backup/restore).
3. **First live provider**: a local llama.cpp or Ollama server is the lowest-risk start (no data leaves
   the machine). Follow the checklist in [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md) and record
   results in TEST_RESULTS.md.
4. **Notebook workers** only after reading the current Kaggle/Colab terms; then section B/C of the
   hardware validation page.
5. Engineering follow-ups, by value:
   * ~~Close the git clone DNS TOCTOU~~ — done in RC2 for git (`http.curloptResolve`); provider URLs are validated by form only.
   * Optional semantic embeddings by default once a local embedding server is available.
   * Monaco editor behind a feature flag (contained to `frontend/static/js/code.js`).
   * Sign backup manifests (HMAC with a key outside the backup) if backups leave the machine.
   * Pinecone adapter only if the corpus outgrows brute-force search.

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
