# Does the change do what was asked for?

**In short.** The measurements are running; this page states the method first and gets its numbers when they are finished.

Real local inference on a processor, invented tasks, real test runs in the Docker sandbox. No external provider, no large model and no real project was measured.

## Method

**Tasks.** 66 invented Python projects with one task each ([format](../../tests/fixtures/coding_eval_rc6/README.md)): 18 for development, 14 for validation, 34 held out. New for RC6; they are longer than those of
RC5 and state several requirements each (315 in all), some of them easy to overlook. 16 tasks live in projects of about 50 files. They include configuration, dates, amounts, file formats, compatibility, refactoring,
documentation, writing tests, speed, tasks in which something is missing that only the person can say, and tasks in which nothing has to be done.

**Hidden tests.** Every requirement has its own tests, which neither the model nor the application sees. They run after the end, in the sandbox, on a copy of the result, together with the project's own
tests. A right program with a wrong added test counts as wrong, and such cases are also counted separately. For each task it is proved that they fail before the change, pass with a prepared solution, and that a plausible incomplete change fails exactly for the requirements that it misses
(`scripts/coding_tasks.py check`).

**Held-out tasks** were written by one separate context, reviewed by another, and frozen by a hash before any variant of RC6 was measured. The agent was improved with the development tasks only.
*Known exposure:* one line and one file name of one held-out task (h-18) appeared in a search while RC6 was developed. They show only that this task is about writing tests.

**What is measured** is the application itself, with its approvals and the Docker sandbox. A script takes the place of the person. It approves every plan, test, change, command and result, also with warnings; it
gives no hints, answers a question only if the model asks, and uses the two buttons that the page offers after a step failed for good. The application has no such function. RC5 (`fc962ef`) runs through
the same script with the same model, server, window (12,000 tokens), limit for an answer (3,000), requests (16) and corrections (2).

**The single request** is one question to the same model with the same general rules and format, the task, and as many files as fit (the others are listed by name); no tests, no correction.

**Models**, all on 4 processor cores with llama.cpp, all from another family, none trained or changed for this:

| Model | Size | Use here |
|---|---|---|
| gpt-oss 20B, `MXFP4` | 12.1 GB, about 7 tokens per second | the strong model. For every version that is compared, its server runs with "reasoning effort: low" and the provider has `"native_tools": true`: llama.cpp throws away what this model asks for if the tools are not declared to it |
| Granite 4.1 3B, `Q4_K_M` | 2.1 GB, about 6 to 8 tokens per second | the small model, the same file as in the measurements of RC5 |
| Qwen3-Coder 30B-A3B, `Q2_K` | 11.3 GB, 3 to 7 tokens per second | only development tasks. We compressed it ourselves from 32 GB so that it fits, and it loses too much by that |

Both compared models are public files from Docker Hub, checked against the checksum of the registry (`scripts/fetch_oci_model.py`): `ai/gpt-oss:20B-MXFP4`, SHA-256 `be37a636aca0fc1aae0d32325f82f6b4d21495f06823b5fbc1898ae0303e9935`, and
`ai/granite4.1:3b-q4_K_M`, SHA-256 `ac08a622126e1feec0e3ae6b08505c8ecdd90d9d4002f07ac8820fd6169eb979`.

The strong model was changed from Qwen3-Coder to gpt-oss after three development tasks and before any held-out task.

| Word | Meaning |
|---|---|
| solved | the hidden tests of all required points pass, and so do all tests of the project afterwards: its original ones and those that the run added. A point that the task calls optional is counted on its own |
| wrong | a change was applied, but some of these tests fail |
| gave up | the agent stopped, nothing was applied |
| unusable answer | (single request) no change that could be applied |
| says: the tests pass | the application shows "tests passed on exactly this content". RC5 and RC6 use the same sentence, so this can be compared |
| says: every requirement is verified | the highest level of RC6. RC5 has nothing like it |

**Statistics.** 95 % intervals (Wilson for proportions; drawing whole tasks for requirements and tokens). Versions are compared task by task with an exact test of the tasks on which they differ. Where several
comparisons are made, the p-values are not corrected for that.

**Weak points of this method.** The tasks are small and tidy, and were written by contexts of the same AI system as the agent. The script approves tests and changes that a careful person would refuse. One run for
each task: with a temperature of 0.1 to 0.4 the results still vary. Few tasks give wide intervals.

## How the result is judged

*Written on 25 December, 09:20 UTC, with 34 of 51 runs finished and before any of them was opened.*

**Which tasks.** The 17 held-out tasks with an even number, with gpt-oss 20B: RC5, RC6 (strategy "automatic") and the single request. All of them are reported, whatever comes out. If an error of the program ends a run, it counts as not solved
and is listed. A run that is cut off from outside is started again from the beginning and is also listed.

**Three main numbers, RC6 against RC5:**

1. **Solved** tasks. With them: requirements fulfilled.
2. **Wrong claims:** results that are wrong although the application says "the tests pass". For RC6 also wrong results that it calls "verified", as a whole and for single points.
3. **Input tokens**, as counted by the model server. The goal was 30 % fewer without fewer solved tasks.

Everything else (output tokens, requests, time, corrections, unnecessary files) is only described.

**When it counts as better.** Only if the exact test gives p < 0.05, or the 95 % interval for the tokens excludes "no difference". Otherwise this page says "no difference shown", also if RC6 has the higher count.
17 tasks are few: the exact test can only reach p < 0.05 if the versions differ on at least six tasks, and with six all must point the same way. A real but moderate improvement will probably not be provable.

**What favours RC6 and will be said next to the numbers:**

* gpt-oss needs its tools declared. RC5 then declares all 12 in every request of a working step, by our estimate about 1,250 tokens. RC6 declares only those that make sense in the step, 3 to 8 of them, about 460 to 890 tokens.
  The token comparison is therefore also given without these declarations, as an estimate.
* RC6 reads answers in a slightly wrong form that RC5 refuses. That was improved with the answers of this same model on the development tasks.
* The script that replaces the person says yes to everything, also if RC6 asks to leave out a test that cannot work.

## Development tasks: what a real model does

**These are not results of the final version.** Each run was used to improve RC6, and the version changed in between. Nine of the 18 development tasks were tried with gpt-oss 20B; the table shows the newest try of each. "Commit" is the
version of RC6. The first five were run before the tools were declared to the model (see "Models").

| Task | Commit | Requirements fulfilled (hidden tests) | Result | RC6 said | Requests | Input tokens | Minutes |
|---|---|---|---|---|---|---|---|
| d-01 | `91656f2` | 2 of 2 | solved | verified | 2 | 2,829 | 5 |
| d-03 | `91656f2` | 5 of 5 | wrong: only a test that the run added fails | failed | 8 | 19,127 | 36 |
| d-05 | `91656f2` | 3 of 4 | wrong | partly verified | 4 | 5,914 | 9 |
| d-07 | `bfdc816` | 6 of 6 | solved | partly verified | 2 | 3,495 | 9 |
| d-09 | `e6fbc04` | 2 of 3 | wrong | partly verified | 3 | 3,694 | 6 |
| d-11 | `e6fbc04` | 3 of 4 | wrong | failed | 6 | 13,216 | 22 |
| d-13 | `24ab627` | 2 of 2 | solved | not verified | 2 | 2,408 | 3 |
| d-15 | `48e7730` | 2 of 5 | wrong | failed | 11 | 48,928 | 35 |
| d-17 | `45b1070` | 0 of 2 | wrong | failed | 14 | 63,403 | 49 |

Three of nine solved, 25 of 33 requirements fulfilled. None of the six wrong results was called "verified" as a whole; two of them were called "partly verified" although all visible tests passed.

**Single points can be wrongly "verified".** In these nine runs RC6 called 24 single points verified. 19 of them can be compared with a hidden test, and 3 were wrong (d-05, d-09, d-15): a test from the task existed, failed before and passed
afterwards, but checked too little. Reading the tests before approving them is the only protection against that.

RC5 was tried on two of these tasks: it solved d-01 (7 requests, 18,989 tokens; it says that tests fail) and d-13 (2 requests, 2,800 tokens).

**What these runs changed in RC6:** answers that a model writes in a slightly wrong form are read; the way from a failing test to its cause is followed; the same question is not answered twice; tests that call the program in a way that it
does not support are left out if a person agrees. Every change was made for a general reason, but the tasks above are known to it. Only the held-out tasks count.

**Qwen3-Coder 30B, compressed to 2 bits** (commit `5daa9db`): 0 of 3 solved, all three correctly reported as failed. It is no measure for the original model.

Raw data: [results/coding](results/coding) (`dev-*`; `dev-gptoss-rc6-earlier` holds the earlier tries).
