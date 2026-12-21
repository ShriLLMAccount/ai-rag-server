# RC4 work log

Newest entry last. Branch: `claude/elegant-davinci-6vs6b0` (assigned by the environment; the preferred name
`claude/rc4-reliability-grounding` could not be used because pushes are only permitted to the assigned branch).
Baseline: RC3 `ca37008e4fc17bba947b024cf0bc973e30c5dffa`, reached by fast-forward from `main`. Dates are UTC.

## 1. Baseline (2026-12-21)

* RC3 suite reproduced in this container (Python 3.13): **571 passed, 11 skipped**, 164 s. RC3 reported 572/10 with the
  development models present; the one-test difference is the documented one (`AIRAG_DEV_MODELS`).
* GitHub Actions runs 50881741776 (push) and 50895768652 (pull request) read through the API: both on `ca37008`, all five
  jobs `success`. RC3's own documents say Actions had not run; that statement was out of date, not the runs.
* A Docker daemon can be started in this container, so sandbox and image tests can run here (RC3 could not).
* Models fetched from Docker Hub `ai/` and verified against registry digests, and llama.cpp built from the hash-checked
  PyPI sdist of `llama-cpp-python` 0.3.38 (`f5e6915`): see MODEL_COMPATIBILITY.md.

## 2. Evaluation data before implementation

Specification and validator written first; the held-out split is authored by separate agent contexts that see only the
specification, then frozen by hash before any grounding code exists (EVALUATION_METHODOLOGY.md).

## 3. Independent review: defects reproduced on RC3 first

15 suspected defects were written as black-box tests and run against an untouched RC3 checkout; all 15 fail there
(INDEPENDENT_REVIEW.md). One of them (event loop frozen during indexing) first looked like a false alarm because the
probe was cancelled before it could record the gap; the corrected probe measured a 5.8 s freeze for one 4 MB file.
