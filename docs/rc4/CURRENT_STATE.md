# RC4 current state

Read this first when resuming. History: [WORK_LOG.md](WORK_LOG.md). Report: [RC4_READINESS_REPORT.md](RC4_READINESS_REPORT.md).

* **Branch:** `claude/elegant-davinci-6vs6b0`, based on RC3 `ca37008`. Version `0.1.0rc4`.
* **Done:** review of RC3 and its fixes, answer modes, evidence interface, evaluation set, retrieval, provider review, four rounds of
  separate-context review, speed and memory, tests on Python 3.11, 3.12 and 3.13.
* **Running:** held-out comparison of RC3 and RC4 with real local models. The code is frozen for it.
* **Next:** fill in the results, a second grading by hand, model latency, final check of the branch.
* **Do not** read or tune against `tests/fixtures/grounding_eval/heldout`.
