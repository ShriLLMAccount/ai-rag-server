# RC10A progress

Review and verification only. Production files stay identical to RC9.

| | |
|---|---|
| Baseline | `9b72d872ca64fb5bd80943173f8c0432e879d9ab` (`0.1.0rc9`), verified |
| Review branch | `claude/serene-meitner-ywqvsw`, fast-forwarded from the initial commit to the baseline before anything was added |
| Not looked at | the other independent review: its branch, commits and reports |

## Done

* Ten separate reviews: corrections of RC8 to RC9, architecture and documents, defensive security, providers and costs, database, search and evidence check, concurrency, backup and portability, browser, coding agent, quality of the tests. The lead reviewer has checked each P1 again.
* Search on the frozen questions, development and held-out set, with the built-in and one real embedding model.
* Performance, alone on the machine: 100 to 100,000 documents, server, conversations, vectors, containers with limits.
* Behaviour with a real model: streaming, history, stopping, a server that dies in the middle, return after a restart.
* Trial plan for the laptop, order of corrections.

* Whole suite on Python 3.11, 3.12, 3.13 and 3.14, browser tests, nine live tests with local models: [TEST_RESULTS.md](TEST_RESULTS.md).
* 138 held-out questions with a real 3B model in both modes, samples of 30 with a 1.7B and a 7B model; every answer read by the reviewer: [RAG_QUALITY_REPORT.md](RAG_QUALITY_REPORT.md).
* Eight coding tasks with a 3B and a 7B model, with the assistant and with one plain request: [CODING_AGENT_REPORT.md](CODING_AGENT_REPORT.md).
* Four hours of mixed work in containers: [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).
* Executive summary, twenty verdicts, handoff, final control.

## Not done

The laptop, ARM64, Windows, real cloud providers, notebook sessions, models above 7B, real documents, answers read by a person. Of 194 planned mutants 80 were run. The reasons are in [COVERAGE_MATRIX.md](COVERAGE_MATRIX.md).
The second embedding model (mxbai-embed-large) was used in the live tests only, not for the held-out search.

## Changes to the review environment

| Change | Reason |
|---|---|
| Application image built on `python:3.12-bookworm` with `APT_PACKAGES=""` | Debian's package mirrors cannot be reached here; this base image already has git |
| Extra packages only in a disposable environment: pytest-xdist, pytest-cov, zstandard, openpyxl, python-docx, python-pptx | parallel runs, coverage, making test files |
| pytest-randomly was installed and removed again | it also shuffled the small example projects inside the agent's tests and caused failures that RC9 does not have |
| llama.cpp and Ollama from conda-forge, then llama.cpp built from source (commit 9bee005) for this processor | the packaged builds use only SSE3 instructions and were unusably slow |
| Models from Docker Hub: Llama 3.2 3B, SmolLM2 1.7B, Qwen 2.5 7B, two embedding models; digests compared with the manifests | the usual model hosts cannot be reached here |
| One line in a disposable clone (`scripts/stability.py`, locality of the simulated provider) | the script cannot start with this version (CLAUDE-111) |
| An image with the application and pytest, and an internal Docker network without internet | code that a model writes runs only there |
| Separate clones of RC9 with environments for Python 3.11, 3.12, 3.13 and 3.14 | whole suite on each version |
| The pinned base image of the Dockerfile was downloaded | to read its SQLite version |

## Commands

See [`review/rc10a/README.md`](../../review/rc10a/README.md).
