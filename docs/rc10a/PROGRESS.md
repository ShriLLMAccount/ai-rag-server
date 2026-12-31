# RC10A progress

Review and verification only. Production files stay identical to RC9.

| | |
|---|---|
| Baseline | `9b72d872ca64fb5bd80943173f8c0432e879d9ab` (`0.1.0rc9`), verified |
| Review branch | `claude/serene-meitner-ywqvsw`, fast-forwarded from the initial commit to the baseline before anything was added |
| Not looked at | the other independent review: its branch, commits and reports |

## Done

* Corrections of RC8 to RC9, architecture and documents, defensive security, providers and costs, database, search and evidence check, concurrency, backup and portability, browser: 91 findings, no P0, three P1. The lead reviewer has checked each P1 again.
* Search on the frozen questions, development and held-out set, with the built-in and one real embedding model.
* Existing suite once on Python 3.12, single files on 3.11, 3.13 and 3.14.
* Trial plan for the laptop, order of corrections.

## Running

* Quality of the tests (mutations, order, repeats); functional review of the coding agent.
* Build of the inference runtime for this processor: the packaged builds use only SSE3 instructions and were unusably slow.

## Next

1. Answers of real local models to the held-out questions, then reading by hand as `SCORING.md` demands; streaming, stopping, interruption with a real model; coding tasks with a real model.
2. Performance, alone on the machine: 100 to 100,000 documents, limits of processors and memory, hours of load.
3. Whole suite on 3.11, 3.12, 3.13, 3.14; browser walks.
4. Remaining reports, final control.

## Changes to the review environment

| Change | Reason |
|---|---|
| Application image built on `python:3.12-bookworm` with `APT_PACKAGES=""` | Debian's package mirrors cannot be reached here; this base image already has git |
| Extra packages only in a disposable environment: pytest-xdist, pytest-cov, zstandard, openpyxl, python-docx, python-pptx | parallel runs, coverage, making test files |
| pytest-randomly was installed and removed again | it also shuffled the small example projects inside the agent's tests and caused failures that RC9 does not have |
| llama.cpp and Ollama from conda-forge, later llama.cpp built from source; models from Docker Hub | the usual model hosts cannot be reached here |
| The pinned base image of the Dockerfile was downloaded | to read its SQLite version |

## Commands

See [`review/rc10a/README.md`](../../review/rc10a/README.md).
