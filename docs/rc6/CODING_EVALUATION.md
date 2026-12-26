# Does the change do what was asked for?

**In short.** In the first comparison on unseen tasks RC6 was **not** better than RC5: 3 against 5 of 17 tasks solved, which can be chance, and as many wrong claims. The reason was found: tests that the model wrote from the task were
mostly wrong themselves, and RC6 trusted them. That was corrected. A second comparison on 17 other unseen tasks is running.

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

## First comparison: RC6 was not better

17 held-out tasks (even numbers), gpt-oss 20B, commit `6ab5415` against RC5. 51 runs, none ended with an error of the program. One run was cut off by a restart of the container and started again from the beginning (h-26, RC5).

| | RC5 | RC6 `6ab5415` | single request |
|---|---|---|---|
| **solved** | **5 of 17** (13 to 53 %) | **3 of 17** (6 to 41 %) | **3 of 17** (6 to 41 %) |
| wrong, or nothing that can be used | 11 and 1 | 14 and 0 | 11 and 3 |
| requirements met | 55 of 88 | 57 of 88 | 55 of 88 |
| says "the tests pass", but is wrong | 3 of 7 | 4 of 7 | says nothing |
| calls the whole "verified", but it is wrong | not available | 1 of 1 | not available |
| calls a single requirement "verified", but it is not met | not available | 9 of 36 that can be checked | not available |
| wrong only because of a test that the run added | 0 | 3 | 0 |
| input tokens, mean | 33,033 | 28,833 | 2,948 |
| output tokens, mean | 4,984 | 5,768 | 653 |
| requests, mean | 7.5 | 7.5 | 1.0 |
| minutes, mean | 26.8 | 32.1 | 3.9 |

* **Solved: no difference shown.** RC6 solved one task that RC5 did not, and three the other way round (p = 0.62).
* **Wrong claims: not fewer.** 3 of 7 against 4 of 7.
* **Input tokens: 87 % of RC5** (73 to 106 %), so neither the goal of 30 % fewer nor any saving is shown.
* The single request solved as many tasks as RC6 with a tenth of the tokens. It never says whether its change is right.

### Why

Every version that the program had during these runs was judged afterwards with the hidden tests (requirements met, in the order of the changes; bold: everything right).

| Task | RC5 | RC6 |
|---|---|---|
| h-02 | **4/4** | **4/4**, but a wrong test stayed in the project |
| h-04 | 5/6, 3/6 | **6/6**, but wrong tests stayed |
| h-08 | 4/6, 1/6 | **6/6**, then 4/6, 2/6, 4/6 |
| h-16 | 3/5 | 4/5, then **5/5** |
| h-20 | 1/6, then 5/6; own tests wrong | 3/6, then 1/6 |
| h-26 | 4/5, then **5/5** | **5/5**, but wrong tests stayed |
| h-28 | 3/7, 0/7, then 6/7; own tests wrong | 3/7, 1/7, 4/7, 0/7 |
| h-34 | up to **6/6** in five steps, then own tests wrong and 5/6 | 5/6, then 4/6 |

* **The first change of RC6 was completely right in 6 tasks, its final result only in 3.** What came after the first change did more harm than good.
* **The tests from the task were the reason.** 55 of them failed right after the change; with the prepared solution as the program, 44 of those fail as well, so they are wrong themselves. RC6 corrected the program until it fitted them, or kept them.
* RC5 writes its tests after the change and spoils results with them, too. What helped both versions were failing tests that the *project* already had.
* In h-10 the model said twice that the task lacks detail. RC6 asked again until it invented a value.

The changes that followed are described in [ACCEPTANCE_VERIFICATION.md](ACCEPTANCE_VERIFICATION.md#if-an-approved-test-fails). They were made with the knowledge of these 17 tasks, so these no longer count as unseen: the corrected version is
measured on the 17 others.

Before the version was frozen (`8ccd7bd`) it was tried on two of these known tasks, h-02 and h-26. Both were solved, with the levels "partly verified" and "not verified" ([raw data](results/coding/trial-gptoss-rc6.jsonl)). That shows that the correction works, not how good it is.

### Can a model tell who is wrong?

Recorded failures of tests from the task, each with the task, the old program and the test up to the failing line. The model works out the value without seeing expectation or result, and the application compares (37 of 70 questions). If the line ended with an error, or shows its value in a condition, nothing can be hidden: the question is whether it can work at all (33).

| | confirmed | not confirmed | cannot be asked |
|---|---|---|---|
| test is right (17) | 15 | 1 | 1 |
| test is wrong (58) | 17 | 37 | 4 |

Version `8ccd7bd`, gpt-oss 20B, each question once; every answer is in [results/coding/blind-question.json](results/coding/blind-question.json). The first version of the question recognised 27 of 51 wrong tests. The model does not answer the same way each time:
with the version before, 29 of 42 wrong tests of the held-out tasks were recognised, with this one 25 of 41. These are the tasks on which the method was developed, so on new ones it can be worse.

A question for a verdict ("test or program?") failed: the model calculated the right value and still blamed the program. The wrong tests include some that are right in the line that fails and wrong only later.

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
