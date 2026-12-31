# RC10A progress

Review and verification only. Production files stay identical to RC9.

| | |
|---|---|
| Baseline | `9b72d872ca64fb5bd80943173f8c0432e879d9ab` (`0.1.0rc9`), verified |
| Review branch | `claude/serene-meitner-ywqvsw`, fast-forwarded from the initial commit to the baseline before anything was added |
| Not looked at | the other independent review: its branch, commits and reports |

## Done

* Preliminary review of the last RC9 corrections (`ba2b8af..9b72d87`): CLAUDE-001 to CLAUDE-005.
* Environment: Python 3.12 with the locked packages, Docker, the sandbox image, an application image, a local inference runtime, two chat models and two embedding models (digests checked).

## Running

* The existing test suite on Python 3.12 with coverage.
* Fresh-context reviewers, one area each: database; concurrency; retrieval and grounding; providers, costs and notebooks; coding agent; test quality and determinism; recovery and portability; browser; defensive security; architecture and documents. A separate evaluator writes the held-out questions.

## Next

1. Suite on other Python versions, browser walks.
2. Retrieval and answers with real local models on the frozen questions.
3. Performance, alone on the machine, after the reviewers have finished.
4. Recheck of every P0 and P1 finding by the lead, removal of duplicates, reports.

## Changes to the review environment

| Change | Reason |
|---|---|
| Application image built on `python:3.12-bookworm` with `APT_PACKAGES=""` | Debian's package mirrors cannot be reached here; this base image already has git |
| Extra packages only in a disposable environment: pytest-xdist, pytest-cov, pytest-randomly, zstandard | parallel runs, coverage, random order |
| llama.cpp and Ollama from conda-forge, models from Docker Hub | the usual model hosts cannot be reached here |
