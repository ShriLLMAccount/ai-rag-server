# RC4 current state

Read this first when resuming. History: [WORK_LOG.md](WORK_LOG.md).

* **Branch:** `claude/elegant-davinci-6vs6b0`, based on RC3 `ca37008`.
* **Phase:** 1 (review fixes), with the held-out evaluation set being authored in parallel.
* **Next:** fix the confirmed defects (`tests/integration/test_rc4_review_fixes.py`), freeze the held-out set, measure RC3
  on the development split with a real model, then build the grounding modes against the development split only.
* **Do not** read or tune against `tests/fixtures/grounding_eval/heldout`.
