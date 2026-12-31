# Test results

Frozen commit `9b72d87`. Quality and determinism of the tests: [DETERMINISTIC_TESTING.md](DETERMINISTIC_TESTING.md).

## The project's own suite

**3,887 tests.** Run here one after another, with three processes each, on a quiet cloud machine (4 virtual x86-64 processors), from fresh clones of the frozen commit, without pytest-randomly:

| Where | Python | Passed | Failed | Errors | Skipped | xfailed | xpassed | Warnings | Sum | Deselected (browser) | Time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| here | 3.11.18 | 3,849 | 0 | 0 | 16 | 2 | 0 | 4 | 3,867 | 20 | 452 s |
| here | 3.12.3 | 3,849 | 0 | 0 | 16 | 2 | 0 | 1,750 | 3,867 | 20 | 432 s |
| here | 3.13.18 | 3,849 | 0 | 0 | 16 | 2 | 0 | 4 | 3,867 | 20 | 430 s |
| here | 3.14.11 | 3,848 | **1** | 0 | 16 | 2 | 0 | 4 | 3,867 | 20 | 414 s |
| here, browser tests | 3.12.3 | 20 | 0 | 0 | 0 | 0 | 0 | 387 | 20 | – | 419 s |
| project's CI, read from its log | – | 3,851 | 0 | 0 | 14 | 2 | 0 | not compared | 3,867 | 20 | – |

3,867 + 20 = 3,887. The difference of two passed tests to CI are the two for shellcheck, which is not installed here.

* **The failure on 3.14** is an assumption of the test about buffers of the standard library, not a fault of the application (CLAUDE-091).
* **Warnings:** on 3.12 the installed Starlette announces that its test client will need another package (`httpx`); the count is that of the calls. The other environments have other versions of these packages.
* **An earlier run** of mine on 3.12 had 5 failures and 2 errors. All came from my set-up (pytest-randomly shuffled example projects as well, the package was not installed, two limits of time on a loaded machine). The run above replaces it.
* Docker tests ran with real containers and the sandbox image.

### Skipped (16)

| Number | Reason | Done here in another way |
|---|---|---|
| 2 | shellcheck not installed | CI |
| 9 | live tests with local servers or model files | **run separately, below** |
| 1 | live test with Ollama, own tests | not run |
| 2 | live tests with Gemini and OpenRouter | not run: no real keys and no paid or outside services in this review |
| 1 | live test with Ollama, embedding | not run |
| 1 | a certain development model is not present | not run |

### Expected failures (2)

`test_a_word_that_is_name_and_measure` and `test_a_relative_amount_in_other_words` in `tests/unit/test_grounding_rc5.py`. Both are strict: if they began to pass, the suite would fail. Each covers one wording, both are documented as a limit since RC5.
**The weakness behind them is wider than the two sentences:** the check compares words, and CLAUDE-002, 053, 054, 055, 056 and 061 are other forms of it.

**The review branch itself** (frozen commit plus `docs/rc10a` and `review/rc10a`), at the end, Python 3.12, with Docker and Chromium, 3 processes: 3,869 passed, 0 failed, 16 skipped, 2 expected failures, 606 s. The 20 browser tests are among the passed ones; the skipped ones are those named in this report.

## Live tests with real local models

`tests/live`, llama.cpp built from source, SmolLM2 1.7B (Q4_K_M), nomic-embed-text v1.5 and mxbai-embed-large: **9 of 9 passed.** Streaming, use of tokens, a prompt that is too long, a wrong key, stopping, embeddings, a server that dies in the middle of an answer, diagnosis, the real notebook script as a file job, change of the embedding model.
The independent check of the same behaviour (`review/rc10a/realmodel/real_model_checks.py`) passed 11 of 11.
These say that the connection works, nothing about the quality of answers.

## Other tests of the project that were run by the single reviews

| Area | Tests | Result |
|---|---|---|
| Providers and costs | 546 | passed |
| Search and evidence check | 892 | 890 passed, 2 xfailed |
| Database | 96 | passed |
| Concurrency | 63 | passed |
| Coding agent | 156 | passed |

They are parts of the suite above and must not be added to it.

## Own tests of this review

The scripts are in `review/rc10a`, each with its expected result in the first lines. **DEFECT** in their output is the present behaviour of RC9.

| Kind | Extent | Report |
|---|---|---|
| Permissions of roles against interfaces | 213 pairs, no deviation | [DEFENSIVE_SECURITY_REVIEW.md](DEFENSIVE_SECURITY_REVIEW.md) |
| Claims of the documents | 94 | [ARCHITECTURE_REVIEW.md](ARCHITECTURE_REVIEW.md) |
| Abrupt ends, full disk, damaged archives | 40 damaged archives, none restored wrongly | [DATABASE_AND_RECOVERY.md](DATABASE_AND_RECOVERY.md) |
| Search on frozen questions | 117 held-out questions with an answer | [RAG_QUALITY_REPORT.md](RAG_QUALITY_REPORT.md) |
| Statements for the evidence check | 281 | the same |
| Runs of the coding agent with scripted models | 104 runs, 443 restarts | [CODING_AGENT_REPORT.md](CODING_AGENT_REPORT.md) |
| Views of the page for accessibility and layout | 139 and 110 | [UI_AND_ACCESSIBILITY.md](UI_AND_ACCESSIBILITY.md) |
| Deliberate changes of the program | 80 of 194 planned: 51 noticed, 3 without effect, 26 not noticed | [DETERMINISTIC_TESTING.md](DETERMINISTIC_TESTING.md) |
