# Test results

Only tests that actually ran are listed. Each entry says **where** it ran and **what kind** of test it is
(see the evidence terms in [PROJECT_STATUS.md](PROJECT_STATUS.md)). No result here was obtained on the
target laptop, a GPU, a TPU, or against a live inference provider.

## Environments

| Name | Details |
|---|---|
| Dev container | Cloud development container: 4 vCPU, 15 GB RAM, Linux 6.x, Python 3.13.18, SQLite 3.53.1, Node 22.23, Docker Engine 29.9 (started inside the container), git 2.43, Playwright 1.63 with Chromium. Restricted network (no Debian mirrors, no kaggle.com / colab). |
| Py3.11 container | `python:3.11-slim` (digest-pinned) inside the dev container and in CI; no git, no Docker inside. |
| GitHub runner | `ubuntu-24.04` hosted runner, Python 3.12.3, Docker, non-root user `runner`. |

## RC10D.3A results (2027-01-02, branch `claude/beautiful-bardeen-4cx3x2`)

Development container: 4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, Docker. Simulated providers, invented people. Everything in detail, with what failed on the way: [rc10d3a/TEST_RESULTS.md](rc10d3a/TEST_RESULTS.md).

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, on `6d63082` (before) | unit, integration, security, Docker sandbox | 4,673 passed, 16 skipped (two because ShellCheck was missing), 2 expected failures |
| The same with this batch | the same, with ShellCheck | 4,774 passed, 14 skipped, 2 expected failures |
| The 98 new tests on `6d63082` | regression | 79 failed (52 show wrong behaviour, 27 need something that did not exist), 19 passed |
| 52 faults put into the code one by one; 11 of RC10D.2B in code that changed | mutation | 52 and 11 noticed |
| Recovery drills A to M, storage drills A to O | real commands and server | 13 of 13, 15 of 15 |
| Moving data of RC8 over three simulated machines; upgrades from RC5 that fail | real images | 102 of 102 checks, 34 of 34 |
| Browser | headless Chromium | 23 passed |
| GitHub Actions, `4f26411` | all seven jobs | six passed: Python 3.12 on x86-64 and ARM64 4,774 / 14 / 2 each, browser 23. Python 3.11: 4,680 passed and 6 failed, because new tests that need git did not say so; corrected after it |

## RC10D.2C results (2027-01-01, branch `claude/adoring-cerf-v8uog2`)

Development container: 4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, Docker. Simulated providers, invented content. What each number means: [rc10d2c/REMEDIATION_REPORT.md](rc10d2c/REMEDIATION_REPORT.md#tests).

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, on `b754d85` (before) | unit, integration, security, Docker sandbox | 4,269 passed, 16 skipped (two of them because ShellCheck was missing then), 2 expected failures |
| The same with this batch | the same, with ShellCheck | 4,389 passed, 14 skipped, 2 expected failures |
| The 118 new tests on `b754d85` | regression | 103 failed, 15 passed |
| 33 faults put into the code one by one | mutation | 33 noticed |
| Processes ended at every step of a patch, its undoing, its way back and its recovery | 434 ends | no mixture, no lost original |
| Drills A to O, `scripts/storage_drill.py` | real server and commands, file systems that are really full | 15 of 15; six of them also on ext4 |
| `scripts/recovery_drill.py` (RC10D.2B) | real commands and server | 12 of 12 |
| Data left in the middle of work, exchanged with RC10D.2B in both directions | the real code of each commit | 2 of 2 |
| Ways of a user and acceptance journeys | headless Chromium, real application, played models | 22 passed |
| GitHub Actions | all seven jobs | Python 3.12 x86-64: 4,389 passed, 14 skipped, 2 expected failures. Python 3.11: 4,302 passed, 83 skipped, 2 expected failures. ARM64: 4,389 passed, 14 skipped, 2 expected failures. Browser: 22 passed. Drills on both architectures: 12 of 12 and 15 of 15. Moves of data: 100 of 100 three times, upgrades 34 of 34 |

### After the second review (SR-1 to SR-3)

| Run | Kind | Result |
|---|---|---|
| Everything except the browser | unit, integration, security, Docker sandbox | 4,673 passed, 14 skipped, 2 expected failures, in one run; after it, two more tests with a small correction (a file that is deleted while the originals are copied), run with all tests of patches. (`5792084` said 4,617 here; that was put together and not observed) |
| The 286 new tests on `40b56b4` | regression | 258 failed, 28 passed |
| `5792084` on GitHub | all seven jobs | **3 of 7 failed**, each with the same one of the new tests. It showed a fault of the correction ([rc10d2c/FINDINGS.md](rc10d2c/FINDINGS.md#found-by-github-in-the-correction-itself)); corrected after it |
| 53 faults put into the code one by one | mutation | 53 noticed |
| Processes ended at every step of a patch, its undoing, its way back and its recovery, on one and two file systems, with and without files of somebody else | 1,777 ends | no mixture, no lost original, nothing of somebody else touched |
| A second program that saves at random moments, 150 rounds, twice | real processes | work lost in 24 and 31 rounds on `40b56b4`, in none now |
| Drills A to O; six of them on ext4; `scripts/recovery_drill.py` | real server and commands | 15 of 15; 6 of 6; 12 of 12 |
| Data left in the middle of work, exchanged with `b754d85` and `40b56b4` in both directions | the real code of each commit | 4 of 4 |
| Browser | headless Chromium | 22 passed |
| GitHub Actions | all seven jobs | the numbers of the last commit are in the description of the draft pull request, because a commit cannot hold the result of its own run |

## RC10D.2B results (2027-01-01, branch `claude/great-allen-mz9tc5`)

Development container: 4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, Docker. Simulated providers, invented content. What each number means: [rc10d2b/REMEDIATION_REPORT.md](rc10d2b/REMEDIATION_REPORT.md#tests).

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, on `6f8cabb` (before) | unit, integration, security, Docker sandbox | 4,079 passed, 14 skipped, 2 expected failures, the same as on GitHub |
| The same with this batch | the same | 4,199 passed, 0 failed, 14 skipped, 2 expected failures |
| The 120 new tests on `6f8cabb` | regression | 95 failed, 25 passed |
| 28 faults put back one by one | mutation | 28 noticed |
| Processes ended before every step of a restore, an undo and an upgrade | 41, 34 and 184 ends | no half state, no lost decision, no lost cost |
| Drills A to L, `scripts/recovery_drill.py` | real commands and server, several directories | 12 of 12 |
| `scripts/upgrade_drill.py` from RC5 | real containers | 29 of 29 |
| Archives exchanged with RC9, RC10D.1 and RC10D.2A, in both directions | the real code of each commit | 6 of 6 |
| The reviewers' three scripts for recovery, unchanged | on both versions | before: 2 DEFECT, 3 broken invariants; now: none |
| Ways of a user and acceptance journeys | headless Chromium, real application, played models | 21 passed |
| `test_rc9_late_review.py` with Python 3.13 and `ResourceWarning` | the same | before: 2 connections not closed; now: none |
| Time, memory and disk | measured in turn with `6f8cabb` | [rc10d2b/PERFORMANCE.md](rc10d2b/PERFORMANCE.md) |

### After the independent review of `5eb0230` (the same day)

| Run | Kind | Result |
|---|---|---|
| The 72 new tests on `5eb0230` | regression | 44 failed, 28 passed |
| Everything except the browser, with the corrections | unit, integration, security, Docker sandbox | 4,271 passed, 0 failed, 14 skipped, 2 expected failures |
| 46 faults put back one by one | mutation | 46 noticed |
| Each of the 18,524 bytes of an archive changed once | exhaustive, one archive | 18,515 refused; the other 9 change nothing that is unpacked |
| Drills A to L | real commands and server | 12 of 12 |
| 10 to 400 backups | measured in turn with `5eb0230` | [rc10d2b/PERFORMANCE.md](rc10d2b/PERFORMANCE.md#many-backups) |

## RC10D.2A after the independent review (2027-01-01, same branch)

The same container and the same limits as in the next section. Commit `6135ffc`; only documents were changed after it.

| Run | Kind | Result |
|---|---|---|
| Everything except the browser | unit, integration, security, Docker sandbox | 4,077 passed, 0 failed, 16 skipped, 2 expected failures |
| Ways of a user and acceptance journeys | headless Chromium, real application, played models | 20 passed |
| The 28 new tests on `b51b365` | regression | 12 failed, 16 passed (safeguards) |
| All 156 tests of this batch with Python 3.12.3 and SQLite 3.45.1 | the same | 156 passed |
| The same and the 72 of RC10D.1 with Python 3.11 and SQLite 3.40.1 | in `python:3.11-slim-bookworm` | 227 passed, 1 skipped (no git there) |
| Archives of RC9, RC10D.1 and `b51b365` restored by this version, and archives of this version restored by them | real commands | 6 of 6, every database whole, no obsolete text |
| Time and memory of backup and restore | measured in turn with `b51b365` | no difference beyond the noise |

## RC10D.2A results (2026-12-31, branch `claude/dazzling-dijkstra-nr200u`)

In a development container (4 vCPU, 16 GB, Python 3.13, SQLite 3.55.0, Docker started inside it), simulated and scripted providers, invented texts. **Not run:** any outside provider, a GPU, the target laptop, a real power failure.

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, commit `a5e189f` | unit, integration, security, Docker sandbox | 4,049 passed, 0 failed, 16 skipped, 2 expected failures |
| The commit before the work, `8e006b2`, same machine | the same | 3,921 passed, 0 failed, 16 skipped, 2 expected failures |
| Ways of a user and acceptance journeys | headless Chromium, real application, played models | 20 passed |
| The 128 new tests on `8e006b2` | regression | 118 failed, 10 passed (safeguards) |
| The process ended before each step of eleven operations: 215 with Python 3.13, 211 with 3.12 | real processes, no power failure | no half state |
| The new tests and those of RC10D.1 with Python 3.11 and SQLite 3.40.1 | in `python:3.11-slim-bookworm` | 199 passed, 1 skipped (no git there) |
| The 128 new tests with Python 3.12.3 and SQLite 3.45.1 | the same | 128 passed |
| `shellcheck airagctl`, and the 50 tests of `airagctl` with it | static, integration | clean, 50 passed |
| Data written by RC9 and RC10D.1, opened by this version | drill with the old code itself | 20 of 20 checks each |

Details, the scripts of the reviews and the measurements: [rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md).

## RC9 results (2026-12-29 and 30, branch `claude/quirky-babbage-8603mm`)

In a development container (4 vCPU, 16 GB, no GPU, Docker started inside it) and on GitHub's x86-64 and ARM64 runners. **Not run:** Gemini, OpenRouter, Groq, Cloudflare, a search service or any other outside provider, Kaggle, Colab, GPU, TPU, the target laptop.
All rows of GitHub are the run named in [rc9/RC9_READINESS_REPORT.md](rc9/RC9_READINESS_REPORT.md#4-tests).

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, development container, Python 3.13 | unit, integration, security, Docker sandbox | 3,849 passed, 16 skipped, 2 expected failures (commit `8cb16c8`) |
| The same, GitHub x86-64, Python 3.12 | the same | 3,851 passed, 14 skipped, 2 expected failures ([run 52876227487](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52876227487), commit `8cb16c8`) |
| The same, GitHub **ARM64, native** | the same | 3,851 passed, 14 skipped, 2 expected failures |
| Python 3.11 in a container without git and Docker, GitHub | the same without sandbox | 3,775 passed, 72 skipped, 2 expected failures |
| 19 ways of a user and the journeys A to T (23 steps) | headless Chromium, real application, played models | all passed, here and on GitHub |
| 29 fixed situations of the application | deterministic, no model; from the source tree and inside the image | 29 of 29, twice the same |
| Move over three machines from RC8, RC7 and RC6; upgrade from RC5; GitHub, x86-64 and ARM64 | drill in containers | 92 of 92, 92 of 92, 92 of 92 and 34 of 34 checks on both |
| Real models: 3 and 1.7 billion parameters with llama.cpp | **real local inference**, processor only, 24 questions each | [rc9/EVALUATION_RESULTS.md](rc9/EVALUATION_RESULTS.md) |
| RC8 against RC9, three rounds each | benchmark, no model | 4 MB more memory, some milliseconds more for a question: [rc9/PERFORMANCE_COMPARISON.md](rc9/PERFORMANCE_COMPARISON.md) |
| New tests run on the code before each correction | regression | [rc9/REVIEW_FINDINGS.md](rc9/REVIEW_FINDINGS.md) says for each file how many fail there |
| RC8 itself, before the work began | baseline, development container | 3,080 passed, 1 failed (a test that depended on speed, corrected since), 16 skipped, 2 expected failures |
| `ruff`, `shellcheck`, `secret_scan.py`, `build_notebooks.py --check`, `pip-audit` of the lock files | static | clean |

## RC8 results (2026-12-28 and 29, branch `claude/funny-knuth-efkleq`)

In a development container (4 vCPU, 16 GB, no GPU, Docker started inside it) and on GitHub's x86-64 and ARM64 runners. **Not run:** Gemini, OpenRouter or any other outside provider, Kaggle, Colab, GPU, TPU, the target laptop.

| Run | Kind | Result |
|---|---|---|
| Everything except the browser, GitHub x86-64, Python 3.12, commit `6d896b4` ([run 52581520981](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52581520981)) | unit, integration, security, Docker sandbox | 3,083 passed, 14 skipped, 2 expected failures |
| The same, GitHub **ARM64, native** | the same | 3,083 passed, 14 skipped, 2 expected failures |
| Python 3.11 in a container without git and Docker, GitHub | the same without sandbox | 3,013 passed, 66 skipped, 2 expected failures |
| Browser, GitHub | headless Chromium, simulated provider | 7 passed |
| Everything, development container, Python 3.13, commit `e991a10` | all of the above | 3,087 passed, 16 skipped, 2 expected failures. One correction and one test came later; on 3.13 only the two test files about it ran again |
| Move over three machines from RC7 and from RC6; upgrade from RC5; GitHub, x86-64 and ARM64 | drill in containers | 92 of 92, 92 of 92 and 34 of 34 checks on both |
| RC7 against RC8, three rounds each | benchmark, no model | as fast within the noise, 3 MB more memory: [table](rc8/RC8_READINESS_REPORT.md#compared-with-rc7) |
| Real models: SmolLM2 1.7B, nomic-embed-text v1.5, Qwen3-Embedding 0.6B with llama.cpp, the first two with Ollama | **real local inference**, processor only | [rc8/LOCAL_INFERENCE.md](rc8/LOCAL_INFERENCE.md#results-with-real-models), [rc8/INTEGRATION_TEST_REPORT.md](rc8/INTEGRATION_TEST_REPORT.md) |
| Colab notebook, all cells, on the development computer | **real local inference**, not on Colab | built, downloaded, answered, result imported: [rc8/COLAB.md](rc8/COLAB.md) |
| New tests run on RC7 and on the reviewed commits | regression | most fail there, all pass now: [table](rc8/INTEGRATION_TEST_REPORT.md#do-the-tests-notice-the-defects) |
| `ruff`, `shellcheck`, `secret_scan.py`, `build_notebooks.py --check`, `pip-audit` of the lock files | static | clean |

## RC7 results (2026-12-27 and 28, branch `claude/relaxed-allen-nysc12`)

In a development container (4 vCPU, 16 GB, Docker started inside it) and on GitHub's x86-64 and ARM64 runners. **Not run:** anything on the target laptop, any external provider, GPU or TPU, a notebook platform.

| Run | Kind | Result |
|---|---|---|
| Python 3.13 without containers and browser | unit, integration, security, performance limits; development container | **2,515** passed, 2 expected failures, 9 skipped |
| Python 3.12 with the Docker sandbox | the same and containers; GitHub, x86-64 | 2,536 passed, 2 expected failures, 9 skipped |
| Python 3.12 with the Docker sandbox | the same; GitHub, **ARM64, native** | 2,536 passed, 2 expected failures, 9 skipped |
| Python 3.11 in a container without Git and Docker | GitHub | 2,468 passed, 2 expected failures, 60 skipped (they need Git, Docker, name spaces or `shellcheck`) |
| Tests that start containers | development container | 21 passed |
| Headless Chromium | browser: six walks, one of them the administration page on a desktop and a phone | 6 passed, here and on GitHub |
| `scripts/migration_drill.py` from RC7, RC6 and RC5 | three machines as containers, scripted model | 86 of 86, 91 of 91, 91 of 91 checks; from RC6 also on GitHub, x86-64 and ARM64: 91 of 91 each |
| `scripts/upgrade_drill.py` from RC6 and RC5 | upgrades that fail, are killed or lose their connection | 42 of 42 and 43 of 43 checks: ten kills, five lost connections, a full disk, a wrong setting, a version that does not start, the way back; from RC5 also on GitHub, both architectures: 34 of 34 (six kills, three lost connections) |
| `scripts/stability.py` | hours of mixed work in containers | [rc7/STABILITY_TEST_REPORT.md](rc7/STABILITY_TEST_REPORT.md) |
| RC6 against RC7 | performance in the development container, no model | [rc7/RESOURCE_BENCHMARKS.md](rc7/RESOURCE_BENCHMARKS.md) |
| Application on a processor without AVX | **emulated** (QEMU, Nehalem) | preflight, index, search, backup work |
| Smallest profile | container with 2 processors and 1.25 GB | 5,000 documents, 5 people, backup and restore: no process was killed, at most 161 MB used; 60 sign-ins at the same moment: 142 MB (RC6: killed) |
| Defects of RC6: `test_defect_*` run on RC6; findings of the reviews run on the reviewed version | regression | all fail there, all pass now |
| `ruff`, `shellcheck`, `secret_scan.py`, `build_notebooks.py --check`, `pip-audit` of the lock files, `systemd-analyze verify` | static | clean |

Two tests in the repository are expected failures and nine are skipped for the reasons given for RC6 below.

## RC6 results (2026-12-26, branch `claude/practical-einstein-e6w4x2`)

In a development container (4 vCPU, 16 GB, Docker started inside it) and on GitHub. **Not run:** anything on the target laptop, any external provider, GPU or TPU, a notebook platform.

The repository has 2,347 tests (RC5: 1,845). All rows are for the code of commit `8ccd7bd` unless another one is named; later commits change documents and results only.

| Run | Kind | Result |
|---|---|---|
| Python 3.13, 3.12 and 3.11, each complete, without containers | unit, integration, security | **2,313 passed**, 2 expected failures, 9 skipped, on each version. Skipped: eight tests against a running model or provider and one that needs a model file of RC3 |
| The tests that start containers, Python 3.13, with a real Docker engine | container: sandbox limits, broker, agent | 18 passed |
| Headless Chromium | browser: five walks, three of them through complete agent runs with a scripted model | 5 passed |
| GitHub Actions | GitHub runner | all five jobs passed: Python 3.12 with sandbox, Python 3.11, browser, application image, secret scan and dependency audit |
| A data directory and a backup made by RC5's own code, opened with RC6 | in-process and as a real server | migrated, readable; waiting runs go on to their end |
| `ruff check .`, `build_notebooks.py --check`, `secret_scan.py`, `coding_tasks.py check` | static | clean; 66 benchmark tasks without a problem |
| Coding tasks with real local models | **real local inference**, results tested in the Docker sandbox | [rc6/CODING_EVALUATION.md](rc6/CODING_EVALUATION.md) |
| RC5 against RC6: start, memory, search, chat, agent | performance in a container, no model | [rc6/PERFORMANCE_RESULTS.md](rc6/PERFORMANCE_RESULTS.md) |

`tests/live` was not run separately for RC6. The two expected failures are the known gaps of RC5 (next section).

## RC5 results (2026-12-23, branch `claude/stoic-lamport-7bolsc`)

In a development container (4 vCPU, 16 GB, Docker started inside it) and on GitHub. **Not run:** anything on the target laptop, any external provider, GPU or TPU, a notebook platform.

The repository has 1,845 tests (RC4: 1,378 in its suite). All rows are for commit `db45dca` unless another one is named; later commits change documents only.

| Run | Kind | Result |
|---|---|---|
| Python 3.13, 3.12 and 3.11, each complete, without containers | unit, integration, security | **1,811 passed**, 2 expected failures, 4 skipped, on each version. Skipped: three modules that need Docker (next row) and one test that needs a model file of RC3 |
| The tests that start containers, Python 3.13, with a real Docker engine | container: sandbox limits, broker, agent | 18 passed |
| Headless Chromium | browser: four walks, two of them through complete agent runs, light and dark | 4 passed |
| `tests/perf` | speed limits on this machine | 1 passed |
| `tests/live` against llama.cpp with Granite 4.1 3B | **real local inference** | 3 passed, 5 skipped (Gemini, OpenRouter, Ollama and an embedding server were not used; the server had no key to test) |
| GitHub Actions | GitHub runner | all five jobs passed: Python 3.12 with sandbox (1,830 passed, 9 skipped, 2 expected failures), Python 3.11 (1,775 passed, 49 skipped), browser (4 passed), application image, secret scan and dependency audit |
| `scripts/failfirst_rc5.sh`: new tests for defects of RC4, run on RC4 `fc3209a` | regression | 21 of 63 fail on RC4, all pass on RC5 |
| New tests of the engineering review, run on the version that was reviewed (`cccbcec`) | regression | 57 of 59 integration tests and 67 of 74 unit tests fail there, all pass now |
| A database and a backup made with RC4, opened with RC5 | in-process | migrated, readable |
| `ruff check .`, `build_notebooks.py --check`, `secret_scan.py`, `coding_eval.py check` | static | clean; 42 benchmark tasks without a problem |
| Coding tasks with three real local models, commit `24faa29` | **real local inference**, results tested in the Docker sandbox | [rc5/CODING_EVALUATION.md](rc5/CODING_EVALUATION.md) |
| The agent under load, large projects, RC4 against RC5 | performance in a container, no model | [rc5/PERFORMANCE_RESULTS.md](rc5/PERFORMANCE_RESULTS.md) |

The two expected failures are kinds of statement that are still judged wrongly ([rc5/KNOWN_LIMITATIONS.md](rc5/KNOWN_LIMITATIONS.md), 14). One test of RC4 is gone, `test_known_gaps`: it held the two expected failures of RC4, and both
cases are ordinary tests in `tests/unit/test_grounding_statements.py` now.

## RC4 results (2026-12-22, branch `claude/elegant-davinci-6vs6b0`)

In a development container (4 vCPU, 16 GB, Docker started inside it) and on GitHub. **Not run:** anything on the target laptop, any
external provider, GPU or TPU, a notebook platform.

| Run | Kind | Result |
|---|---|---|
| RC3 `ca37008`, before any change | unit, integration, security, browser | 571 passed, 11 skipped (no sandbox image at that time) |
| Commit `d6ee9bf`, Python 3.13 | unit, integration, security; the sandbox tests with real Docker containers | **1,378 passed, 2 expected failures, 0 skipped** |
| the same, Python 3.12 | the same | 1,378 passed, 2 expected failures, 0 skipped |
| the same, Python 3.11 | the same | 1,378 passed, 2 expected failures, 0 skipped |
| the same, headless Chromium | browser walkthroughs (2), one of them for the answer modes and the evidence panel | 2 passed |
| the same, `tests/perf` | speed limits on this machine | 1 passed |
| the same, `tests/live` against llama.cpp in the container (SmolLM2-1.7B, nomic-embed-text) | **real local inference** | 4 passed, 4 skipped (Gemini, OpenRouter and Ollama were not used; the local server had no key to test) |
| the same, application image from the Dockerfile, read-only, no capabilities, no network | container | healthy as uid 1000 |
| GitHub Actions, commit `71133ce` | GitHub runner: Python 3.12 with sandbox, Python 3.11, browser, image, audit | all five jobs passed |
| Backup made with RC3, restored and opened with RC4 | in-process | messages readable, old citations shown as "unknown", index updated |
| `ruff check .`, `build_notebooks.py --check`, `secret_scan.py` | static | clean |
| Held-out questions with real local models | **real local inference** | [rc4/EVALUATION_RESULTS.md](rc4/EVALUATION_RESULTS.md) |

The two expected failures are wrong statements that the check still confirms
([rc4/KNOWN_LIMITATIONS.md](rc4/KNOWN_LIMITATIONS.md), 2); the tests fail the day this changes. No test of RC3 was deleted. Tests of RC3 whose expected
values changed on purpose are listed at the end of [rc4/WORK_LOG.md](rc4/WORK_LOG.md).

## RC2 audit results (2026-12-21, branch `claude/adoring-bardeen-cjsdo1`)

Everything below ran in this session's development container (4 vCPU, Python 3.13.18, SQLite 3.53.1, Docker 29.9.3
started inside it, cgroup v1/runc, headless Chromium). **Not run:** GitHub Actions for this branch, anything on the
laptop, any live provider, GPU or TPU.

| Run | Kind | Result |
|---|---|---|
| Baseline `821916d`, no Docker daemon | unit/integration/security/browser | 227 passed, 1 skipped (module skip hiding 11 sandbox tests) |
| Baseline `821916d`, Docker + sandbox image | + real containers | **238 passed, 0 skipped** (79 s) — the previous report's figure, reproduced |
| RC2 head, full suite | all of the above | **379 passed, 0 skipped** (105 s; unit 45, integration 197, security 135, e2e 1, perf 1) |
| RC2 (intermediate working tree just before commit `0195f3f`, i.e. before the last small fixes) in a Debian 13 (trixie) container, Python 3.13, SQLite 3.46.1, no git/Docker inside | container, `-m "not docker and not browser"` | 316 passed, 39 skipped (git/Docker-dependent), 1 failure caused by my copy omitting `.env.example`; the targeted re-run of that file passed (8/8). Not a full re-run |
| CI's Python 3.11 job command, run locally at commit `0195f3f` (digest-pinned image, Debian 13) | container | 317 passed, 39 skipped, 1 deselected |
| Application image built from the Dockerfile (no git: Debian mirrors unreachable), run hardened | container | healthy; uid 1000; UI only on 8080, worker API only on 8081; restart persistence; backup/verify/restore with the documented commands; graceful stop 0.5 s, exit 0 |
| Compose stack with the sandbox profile (app → broker → real sandbox container) | container | both healthy; execution completed as uid 1000; no orphan containers; broker mounts only `workspaces` (ro) |
| Upgrade/rollback between `821916d` and RC2 on one data directory | in-process | `applied: none; schema version 1`; messages, index, vector search intact both ways |
| `ruff check .`, `build_notebooks.py --check`, `secret_scan.py` (tree and history), `pip-audit --skip-editable`, `npm audit --package-lock-only` | static | clean / 0 findings / no known vulnerabilities / 0 vulnerabilities |

**141 tests were added** (379 − 238): regression tests for AUD-001 … AUD-026 (each failed on the baseline before
its fix; see `docs/audit/FINDINGS.md`), fault-injection tests, protocol-variant tests, the retrieval evaluation guard,
hash-embedding stability and vector-cache memory tests, and notebook-verification tests.
Performance numbers: `docs/audit/PERFORMANCE_COMPARISON.md`. Reliability matrix: `docs/audit/RELIABILITY_RESULTS.md`.

## Original results (0.1.0rc1, 2026-12-21)

### Full suite — dev container, Python 3.13, Docker available

`pytest -q -ra` → **238 passed, 0 skipped** (76.7 s). `ruff check .` clean.

| Directory | Tests | Kind |
|---|---|---|
| `tests/unit` | 32 | Unit: privacy rules and routing, parsing/chunking/redaction/embeddings/fusion, notebook templates and config examples |
| `tests/integration` | 121 | In-process API with simulated provider; loopback HTTP (worker client ↔ server ↔ fake inference; OpenAI-compatible adapter ↔ fake server); mocked HTTP transport; **real Docker containers** (11 sandbox isolation tests); backup/restore |
| `tests/security` | 83 | Auth/session/CSRF/Origin/Host/rate limits/headers/body limits; workspace attacks (traversal, symlinks, archive bombs, special files); hostile git repositories; secret scanner and pre-commit hook; cross-user authorization matrix over 64 route/method pairs |
| `tests/e2e` | 1 | **Browser**: headless Chromium walks 19 UI steps — login; chat streaming, model output not rendered as HTML, rename; new project, file edit + save, patch proposed from an assistant message, approve, revert, sandbox-disabled message, git init + commit, index + search; review run and handoff record; five admin tabs (status, providers, workers, jobs, audit); logout — simulated provider |
| `tests/perf` | 1 | Performance measurement (below) |

### CI — GitHub Actions, run `50712432429` on commit `af52a02` (all jobs green)

| Job | Result |
|---|---|
| Lint and tests (Python 3.12, Docker sandbox) | ruff clean; **237 passed**, 1 deselected (the browser test runs in its own job), 0 skipped — Docker sandbox tests ran as the non-root runner user |
| Tests on Python 3.11 | **196 passed, 31 skipped** (git- and Docker-dependent tests skip in that image) |
| Browser end-to-end | **1 passed** (Playwright 1.63.0 from the lockfile, Chromium installed by Playwright) |
| Secret scan and dependency audit | Secret scan: 0 findings in tracked files and full history; `pip-audit`: no known vulnerabilities; `npm audit`: 0 vulnerabilities |
| Image build and smoke test | Default build (includes git 2.47.3); container healthy read-only, cap-drop ALL, uid 1000; worker routes absent on the UI port |

The first CI run (`50710887724`, commit `cb02b8f`, before the adapter tests) was also green: 218 passed
on 3.12, 177 passed / 31 skipped on 3.11.

### Other runs in the dev container

| What | Kind | Result |
|---|---|---|
| Python 3.11 compatibility | Py3.11 container | 172 passed, 30 skipped (before the last additions); ruff `--target-version py311` clean |
| Docker sandbox tests as non-root (uid 1001 in the docker group) | Containerized | 11 passed |
| Compose stack with `sandbox` profile | Containerized | App and broker healthy; real execution app → broker → container: `pytest` exit 0, uid 1000, network blocked, rootfs read-only |
| Hardened single container | Containerized | Healthy; UI only on 8080; worker API only on 8081 |
| Documented backup → verify → restore | Containerized | Post-backup changes rolled back; previous state kept in `pre-restore-*`; login works |
| `actionlint` 1.7.7 + shellcheck on the workflow | Static | Clean |
| `secret_scan.py` (tree, staged, history) | Static | 0 findings (two synthetic test fixtures reviewed and fingerprinted in `.secret-scan-ignore`) |
| `pip-audit --skip-editable` | Dependency audit | No known vulnerabilities |
| `scripts/build_notebooks.py --check` | Static | Notebooks match the generator |

## Performance — dev container only (NOT the target laptop)

`tests/perf/test_perf.py`, 150 Python files + 150 Markdown files through the HTTP API, simulated
provider, hash embeddings:

| Measurement | Result |
|---|---|
| Full index (300 files → 2,250 chunks) | 1.75 s (~170 files/s) |
| Re-index, nothing changed | 21 ms |
| Re-index, 5 files changed | 63 ms |
| Search p50 / p95 — keyword | 6.4 ms / 8.5 ms |
| Search p50 / p95 — vector | 3.1 ms / 5.1 ms |
| Search p50 / p95 — hybrid | 6.0 ms / 12.1 ms |
| One non-streamed chat turn with retrieval | p50 364 ms (mostly the simulated provider's per-token delay) |
| Peak RSS of the test process | 110 MB |
| Database size | 5.0 MB |

These numbers only show that nothing is pathologically slow. Measure on the real machine (see
[HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md), A5).

## RC3 run (2026-12-21, development container, branch `claude/zen-volta-w0iqkz`)

| What | Result |
|---|---|
| Baseline RC2 reproduced here (no Docker daemon) | 364 passed, 2 skipped (the two Docker modules; 15 sandbox tests hide behind them) |
| RC3, Python 3.13 | **572 passed, 10 skipped** in ≈ 150 s (skips: 8 opt-in live tests, 2 Docker modules). Browser test included (headless Chromium, new admin UI steps). This count assumes the downloaded development models are found (`AIRAG_DEV_MODELS`, default `~/airag-dev-models`) so one real-GGUF-header test runs; without them: 571 passed, 11 skipped |
| RC3, Python 3.11 | 572 passed, 10 skipped in 157 s |
| Lint, notebook freshness, secret scan | ruff clean; `build_notebooks.py --check` current; secret scan (tree and history) 0 findings |
| New test kinds | unit (runtime helpers, grader, notebooks executed with simulated hardware); **mocked HTTP** (Gemini/Ollama/OpenRouter/llama.cpp shapes; llama.cpp ones captured from a real server); **real local HTTP** (loopback fakes: cancellation closes sockets, redirects refused); diagnostics; embedding consistency; batch workflow; bounded worker |
| **Real local model inference** (opt-in, not in CI) | `tests/live/test_live_local_llamacpp.py`: 5 passed against a real llama.cpp server (SmolLM2-1.7B) and a real embedding server (nomic-embed-text-v1.5); `scripts/real_inference_smoke.py`, `scripts/real_rag_e2e.py`: results in `docs/rc3/results/` |
| Live external providers (Gemini, OpenRouter, Ollama) | **not run** (3 opt-in tests skipped: no credentials) |
| Fail-first cross-check (`docs/rc3/results/failfirst_check.py`) | 6 failed on the exact RC2 tree, 6 passed on RC3 |
| GitHub Actions on RC3 | **not yet run** at the time of writing |

## Not tested

* Any live *external* inference provider or hosted API (a real *local* model and embedding model were run in RC3).
* Kaggle, Colab, GPUs, TPUs; the future local inference laptop; Ollama and vLLM servers.
* The target Debian 13 laptop; rootless Docker; gVisor.
* Cloudflare Tunnel, Tailscale, reverse proxies.
* Real GitHub pushes from the application (push guards are tested against local repositories only).
* Independent security review, fuzzing, long-running soak tests.

## History

Earlier milestones (see [WORK_LOG.md](WORK_LOG.md)): 207 passed at commit `750da11`; 219 passed at
`cb02b8f`; 238 passed at `af52a02` (dev container and CI).
