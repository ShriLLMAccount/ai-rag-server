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

## Running

* The remaining answers of a real 3B model to the held-out questions, strict and assisted.
* Four hours of mixed work in containers.

## Next

1. Reading of the answers by hand as `SCORING.md` demands; smaller samples with other models; coding tasks with a real model.
2. Executive summary with the verdicts, final control.

## Changes to the review environment

| Change | Reason |
|---|---|
| Application image built on `python:3.12-bookworm` with `APT_PACKAGES=""` | Debian's package mirrors cannot be reached here; this base image already has git |
| Extra packages only in a disposable environment: pytest-xdist, pytest-cov, zstandard, openpyxl, python-docx, python-pptx | parallel runs, coverage, making test files |
| pytest-randomly was installed and removed again | it also shuffled the small example projects inside the agent's tests and caused failures that RC9 does not have |
| llama.cpp and Ollama from conda-forge, then llama.cpp built from source (commit 9bee005) for this processor | the packaged builds use only SSE3 instructions and were unusably slow |
| Models from Docker Hub: Llama 3.2 3B, SmolLM2 1.7B, Qwen 2.5 7B, two embedding models; digests compared with the manifests | the usual model hosts cannot be reached here |
| An image with the application and pytest, and an internal Docker network without internet | code that a model writes runs only there |
| Separate clones of RC9 with environments for Python 3.11, 3.12, 3.13 and 3.14 | whole suite on each version |
| The pinned base image of the Dockerfile was downloaded | to read its SQLite version |

## Commands

See [`review/rc10a/README.md`](../../review/rc10a/README.md).
