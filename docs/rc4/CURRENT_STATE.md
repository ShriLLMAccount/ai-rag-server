# RC4 current state

Read this first when resuming. History: [WORK_LOG.md](WORK_LOG.md).

* **Branch:** `claude/elegant-davinci-6vs6b0`, based on RC3 `ca37008`.
* **Done:** review fixes, evaluation set (held-out part frozen), grounding modes, evidence interface, retrieval experiments,
  provider review.
* **Running:** held-out comparison RC3 / RC4 with real local models. The code that is measured must not be tuned with it.
* **Next:** performance matrix, separate-context review, results documents, version, final checks.
* **Do not** read or tune against `tests/fixtures/grounding_eval/heldout`.
