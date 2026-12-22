# RC4 current state

Read this first when resuming. History: [WORK_LOG.md](WORK_LOG.md). Report: [RC4_READINESS_REPORT.md](RC4_READINESS_REPORT.md).

* **Branch:** `claude/elegant-davinci-6vs6b0`, based on RC3 `ca37008`. Version `0.1.0rc4`.
* **Done:** review of RC3 and its fixes, answer modes, evidence interface, evaluation set, retrieval, provider review, four separate
  reviewers, speed and memory, held-out comparison with two model families, two samples graded again
  by agents that did not know the version, a check of the reports against the raw results, tests on Python 3.11, 3.12 and 3.13.
* **Main result:** strict mode more than halves made-up answers and loses about three of five right ones. Assisted stays the default.
* **Waits for the owner:** the pull request ([PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md)) and the decisions in section 16 of the report.
* **Do not** read or tune against `tests/fixtures/grounding_eval/heldout`. It has been graded twice; more tuning needs new questions.
