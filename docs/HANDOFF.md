# Handoff

For the next person or agent picking this up. Last updated 2027-01-02 (RC10D.3A).

## Where things stand

* **RC10D.3A (branch `claude/beautiful-bardeen-4cx3x2`)** is about who gets in and what they may do: passwords of a backup wait on another machine until they are confirmed there, only administrators (and whom they name) push, a right ends with everything that hangs on it, accounts can be managed on the host, and a browser belongs to one person at
  a time. It is built on the exact commit `6d63082` of RC10D.2C. It waits for the owner; no pull request was opened, its text is prepared. Start with [rc10d3a/HANDOFF.md](rc10d3a/HANDOFF.md).
* **RC10D.2C (branch `claude/adoring-cerf-v8uog2`)** is about a storage that is full or fails: messages say truthfully whether something was changed, patches change all files or none, answers and reviews do not stay "under way", and a server on a full disk waits with the reason. It is built on the exact commit `b754d85` of
  RC10D.2B. A second review of its first submission (`40b56b4`) found three ways in which a patch loses what somebody else saves at the same moment; they are corrected, and the owner has permitted a draft pull request. Start with [rc10d2c/HANDOFF.md](rc10d2c/HANDOFF.md).
* **RC10D.2B (branch `claude/great-allen-mz9tc5`)** corrects what the reviews of RC9 found about backups, restores, upgrades and the way back, and proves it with drills. It is built on the exact commit `6f8cabb` of RC10D.2A. An independent review of it found three more mistakes; they are corrected, and the owner has permitted a draft pull request. Start with
  [rc10d2b/HANDOFF.md](rc10d2b/HANDOFF.md). It waits for the owner; no pull request was opened, its text is prepared.
* **RC10D.2A (branch `claude/dazzling-dijkstra-nr200u`)** corrects what the reviews of RC9 found about deletion and about a search that did not follow the files. It is built on RC10D.1 (`claude/rc10d1-document-durability`, `8e006b2`, draft pull
  request #10), which is built on RC9. Start with [rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md). After an independent review of `b51b365` the index in backups was corrected too. It waits for the owner as a draft pull request on top of #10. The other findings of the reviews are not part of it.
* **RC9 (branch `claude/quirky-babbage-8603mm`, version `0.1.0rc9`)** is about costs under control, conversations, the workspace, long work and evaluation, and is built on the exact RC8 commit `a2778e1`. Start with
  [rc9/CURRENT_STATE.md](rc9/CURRENT_STATE.md), [rc9/HANDOFF.md](rc9/HANDOFF.md) and [rc9/RC9_READINESS_REPORT.md](rc9/RC9_READINESS_REPORT.md). The text of its pull request is prepared, not opened.
* **RC8 (branch `claude/funny-knuth-efkleq`, version `0.1.0rc8`)** is about providers: setting them up in the browser, honest statements about what works, costs, consent,
  real local models, notebooks by hand. It is built on the exact RC7 commit `7f52600`. Start with [rc8/CURRENT_STATE.md](rc8/CURRENT_STATE.md),
  [rc8/HANDOFF.md](rc8/HANDOFF.md) and [rc8/RC8_READINESS_REPORT.md](rc8/RC8_READINESS_REPORT.md). Its pull request is #8; its description is newer than the documents of RC8 where they speak of costs.
* **RC7 (branch `claude/relaxed-allen-nysc12`, version `0.1.0rc7`)** is about installing, moving, repairing and running the platform, and is built on the exact RC6 commit `8ec0a6c`. Start with
  [rc7/CURRENT_STATE.md](rc7/CURRENT_STATE.md), [rc7/HANDOFF.md](rc7/HANDOFF.md) and [rc7/RC7_READINESS_REPORT.md](rc7/RC7_READINESS_REPORT.md). Its pull request is prepared, not opened.
* **RC6 (branch `claude/practical-einstein-e6w4x2`, version `0.1.0rc6`)** makes the coding agent prove what it did, point by point, and is built on the exact RC5
  commit `fc962ef`. Start with [rc6/CURRENT_STATE.md](rc6/CURRENT_STATE.md), [rc6/HANDOFF.md](rc6/HANDOFF.md) and [rc6/RC6_READINESS_REPORT.md](rc6/RC6_READINESS_REPORT.md).
  Its pull request is #6, a draft on top of RC5 (#5, draft).
* Earlier candidates, untouched: RC1 `claude/sharp-hypatia-8a9to6` (PR #1), RC2 `claude/adoring-bardeen-cjsdo1` (PR #2), RC3
  `claude/zen-volta-w0iqkz` (PR #3), RC4 `claude/elegant-davinci-6vs6b0` (PR #4, draft; [rc4/HANDOFF.md](rc4/HANDOFF.md)), RC5 `claude/stoic-lamport-7bolsc` ([rc5/HANDOFF.md](rc5/HANDOFF.md)). Nothing has been merged, released or deployed.
* Status: **experimental release candidate.** Small real local models ran through the whole application and were measured;
  **no external provider, Kaggle/Colab session, GPU/TPU or the target laptop was ever used.** Details:
  [PROJECT_STATUS.md](PROJECT_STATUS.md), tests: [TEST_RESULTS.md](TEST_RESULTS.md).

## Next actions, in order

1. **Independent reviews** of RC9 by somebody who did not write it; where to look first is in [rc9/HANDOFF.md](rc9/HANDOFF.md). Then the owner's decisions in the readiness report.
2. **The owner's checklist** ([rc9/OWNER_TEST_CHECKLIST.md](rc9/OWNER_TEST_CHECKLIST.md)): a local model first, then providers outside (free only) and one notebook ([rc8/OWNER_TEST_CHECKLIST.md](rc8/OWNER_TEST_CHECKLIST.md)).
   Record results in TEST_RESULTS.md under "live".
3. **Hardware validation** on the target laptop: first the checklist in [rc7/DEPLOYMENT_GUIDE.md](rc7/DEPLOYMENT_GUIDE.md), then [HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md): rebuild
   llama.cpp without `-march=native`, repeat `scripts/real_inference_smoke.py` and `scripts/bench_scale.py` there.
4. **The coding agent with a larger model and a real project** of your own ([rc6/USER_GUIDE.md](rc6/USER_GUIDE.md)); local models that fit into 16 GB were measured, larger ones never.
5. **Strict mode with a larger model and real documents** of your own, in a private copy of the question format
   (`tests/fixtures/grounding_eval/README.md`).
6. **First notebook run** only after the terms are read: smallest catalogue model, job by hand
   ([rc8/BATCH_WORKFLOW.md](rc8/BATCH_WORKFLOW.md)); record hardware, estimate vs reality, timings.
7. Engineering follow-ups: the last section of the RC6 report; sharded GGUF download in the notebooks; `retrieval.min_vector_score` per embedding model;
   keyword statistics per project; Monaco behind a flag.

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
