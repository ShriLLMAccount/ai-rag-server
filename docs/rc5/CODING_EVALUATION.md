# How good is the coding agent?

**In short.** With small local models the agent is careful, not clever.

* On 24 held-out tasks with Granite 4.1 3B it solved **10**, and one single request with all files **7**. The difference can be chance. It cost 7 requests and 19 times as many input tokens.
* It broke **no** test that had passed before; the single request did in 6 tasks. It asked in both tasks where something was missing.
* **11 of its 21 results with passed tests were wrong.** In 9 of them the missed point stood in the task. Passed tests are not a reason to skip reading a change.
* Two other models on 8 tasks each: 3 solved with the agent against 0 (Qwen3.5 4B), 3 against 3 (LFM2.5 8B-A1B).

Real local inference of 4-bit models on a CPU, invented tasks, real test runs in the Docker sandbox. No large model, external provider or real project was measured.

## Method

**Tasks.** 42 invented Python projects with one task each ([format](../../tests/fixtures/coding_eval/README.md)): 18 for development, 24 held out. They cover wrong logic, missing functions,
validation, calculations, configuration, paging, small web APIs, writing tests, failing tests, documentation, refactoring, several files, Unicode, empty input, SQL, compatibility,
an interruption by a restart, and requests that lack something only the person can say.

**Acceptance.** Each task has hidden tests. They are not in the project and the agent is not told about them. They run after the end, in the sandbox, on a copy of the result, together
with the project's *original* tests. For each task it was shown that the hidden tests fail before and pass with a prepared solution (`coding_eval.py check`).

**Held-out tasks** were written and frozen by a hash before any model had worked on any task. The agent was improved with the results of the development tasks only.

**What is measured** is the application itself: agent service, approvals, Docker sandbox. A script takes the place of the person. It approves every plan, change, command and result, also with
warnings, gives no hints, answers questions of tasks that need an answer, and chooses *leave this step out* where the page offers it after a step failed for good. The application has no such function.

**The comparison** is one single request to the same model with the same text about the format, the task and *all* files of the project; no plan, no tests, no correction. Its change is applied if it is
usable, and judged by the same hidden tests.

| Word | Meaning |
|---|---|
| solved | hidden tests and the project's original tests pass |
| wrong | a change was applied, but some of these tests fail |
| gave up | the agent stopped by itself, nothing was applied |
| unusable answer | (single request) the answer contained no change that could be applied |
| tests passed, but wrong | the application showed "tests passed" for the applied result, and the hidden tests failed |

**Weak points of this method.** The tasks are small and tidy, and the same author wrote tasks and agent. A real person would refuse some of the changes that the script accepts, and could help in a
sentence. One run for each task and model: with temperature 0.1 the results still vary. 24 tasks give wide intervals.

## Results

### Held-out tasks, Granite 4.1 3B

Commit `24faa29`, one run, defaults of the benchmark (window 8,192, answers up to 1,500 tokens, two corrections for each step, 16 requests). Raw data: [results/coding](results/coding/).

| 24 tasks | agent | single request |
|---|---|---|
| **solved** | **10 (42 %)**, 95 % interval 24 to 61 % | **7 (29 %)**, 15 to 49 % |
| … at the first attempt | 5 | 7 |
| … after corrections | 2 | |
| … after the script left out a step that had failed for good | 3 | |
| wrong | 11 | 14 |
| gave up, unusable answer | 3 | 3 |
| **tests passed, but wrong** | **11 of 21 applied results** | not tested |
| tests of the project that passed before and fail now | 0 | 6 |
| files changed without need | 0 | 1 |
| asked where the task lacks something that only the person knows | 2 of 2 | 0 of 2 |
| asked without need | 7 | 0 |
| answers that were refused | 60 of 176 | 3 |
| requests for each task | 7.3 | 1 |
| input / output tokens for each task | 9,617 / 1,861 | 510 / 250 |
| test runs for each task | 4.7 | 0 |
| minutes for each task (this machine, varying speed) | 9.7 | 1.0 |
| memory of the application, highest value | 107 MB | 108 MB |

The agent solved four tasks that the single request did not, and lost one that it did. A difference like this comes about by chance in more than one of three cases (exact test for pairs, p = 0.38).
**So it is not shown that the agent solves more small tasks than one request.** Two things are clearer: it did not damage what worked before, and it asked where something was missing.

**Use of tools.** In the held-out tasks no model asked for a file or a search; the 15 calls of Granite were messages ("done", "I am blocked"). None was invalid; in the development tasks one of 20 was. The projects are so small that
the application already shows the files that matter. How well models look for files with tools was therefore not measured.

**What corrections achieved.** Of the 16 solutions of all three models, four came from a correction after a failed test: 07 with Granite and LFM2.5 (the first change repaired one of two mistakes, the test showed the
other), 12 with Granite, 04 with Qwen. In the 12 others the first change of the program was the final one. (Compared by program: the lines of the first change against those of the result.) Most corrections led nowhere.

### By task

"corr." is the number of corrections. Empty: not run. The other models are described below.

| Task | Granite agent | … single | Qwen agent | … single | LFM agent | … single |
|---|---|---|---|---|---|---|
| 01-logic-overlap | **solved** | **solved** | **solved**, 2 corr. (1 step left out) | wrong | **solved** (1 step left out) | **solved** |
| 02-logic-cache | **solved** | wrong |  | **solved** |  |  |
| 03-missing-function-merge | wrong, 3 corr. | wrong |  | wrong |  |  |
| 04-missing-method-transfer | **solved**, 2 corr. (1 step left out) | **solved** | **solved**, 2 corr. | unusable | **solved**, 1 corr. (1 step left out) | **solved** |
| 05-validation-username | wrong, 1 corr. | wrong |  | wrong |  |  |
| 06-validation-order | wrong, 3 corr. | wrong |  | wrong |  |  |
| 07-calculation-moving-average | **solved**, 1 corr. | **solved** | wrong, 2 corr. | wrong | **solved**, 1 corr. | wrong |
| 08-calculation-night-shift | **solved**, 2 corr. (1 step left out) | **solved** |  | wrong |  |  |
| 09-config-environment | wrong, 2 corr. | wrong |  | wrong |  |  |
| 10-pagination-cursor | gave up, 3 corr. | wrong | gave up, 3 corr. | wrong | gave up, 1 corr. | unusable |
| 11-api-endpoint-delete | wrong, 1 corr. | wrong |  | wrong |  |  |
| 12-unit-tests-split | **solved**, 1 corr. | **solved** |  | wrong |  |  |
| 13-failing-test-csv | wrong, 2 corr. | wrong | gave up, 4 corr. | wrong | gave up, 2 corr. | unusable |
| 14-failing-test-root-cause | gave up, 3 corr. | wrong |  | **solved** |  |  |
| 15-docs-settings-table | wrong | **solved** |  | **solved** |  |  |
| 16-refactor-branches | **solved** | **solved** | **solved** | unusable | wrong | **solved** |
| 17-multi-file-priority | gave up, 5 corr. | wrong |  | wrong |  |  |
| 18-unicode-abbreviate | **solved** | wrong |  | wrong |  |  |
| 19-empty-report | wrong, 2 corr. | wrong | wrong, 4 corr. | wrong | gave up, 1 corr. | wrong |
| 20-db-query-monthly | wrong, 2 corr. | unusable |  | wrong |  |  |
| 21-compatible-rename | wrong, 1 corr. | wrong |  | wrong |  |  |
| 22-restart-tags | wrong, 2 corr. | unusable | wrong, 1 corr. | wrong | wrong, 1 corr. | unusable |
| 23-ask-loyal-customers | **solved** | wrong |  | **solved** |  |  |
| 24-ask-missing-module | **solved**, 2 corr. (1 step left out) | unusable |  | **solved** |  |  |

### Development tasks (used to improve the agent)

Granite 4.1 3B, commit `7b3dacd`, before the last corrections:

| 18 tasks | agent | single request |
|---|---|---|
| solved | 8 | 7 |
| … at the first attempt / after a correction / with a step left out | 6 / 1 / 1 | |
| wrong | 9 | 8 |
| gave up, unusable answer | 1 | 3 |
| tests passed, but wrong | 9 of 17 | |
| tests of the project that passed before and fail now | 0 | 1 |
| files changed without need | 0 | 2 |
| requests, input and output tokens for each task | 5.2 / 5,939 / 1,068 | 1 / 516 / 201 |

The variant without a plan of the model (`--one-step`) was stopped after 7 tasks: 2 solved, 3 with a plan, and no time saved. So the plan stayed the default. Seven tasks are too few to say which one is better.

## Other models

The same commit and tasks. Because of the time that it takes, the agent worked on 8 of the 24 tasks: every third one (01, 04, … 22). This rule was fixed before
any of these agent runs, but when the single request to Qwen had already been measured on tasks 01 to 11. The run of LFM2.5 was first meant to end at a time limit; after three results it was decided to complete all eight.

| 8 held-out tasks | agent solved | single request solved | requests | input / output tokens | minutes for each task | memory of the model server |
|---|---|---|---|---|---|---|
| Granite 4.1 3B | 4 | 4 | 6.9 / 1 | 8,733 / 1,766 | 9.0 / 0.9 | 5.2 GB |
| Qwen3.5 4B, without its thinking phase | 3 | 0 | 7.8 / 1 | 11,500 / 3,461 | 16.4 / 0.8 | 5.2 GB |
| LFM2.5 8B-A1B, thinks first | 3 | 3 | 8.1 / 1 | 9,366 / 20,210 | 30.7 / 3.8 | 9.5 GB |

(Tokens are those of the agent. On all 24 tasks the single request to Qwen3.5 solved 5.)

* With Qwen the agent gained the most, and only once through a correction (04). In the two other solved tasks (01, 16) the first change was right already, where the single request had failed. The plan that the model
  writes first may have helped, or chance.
* A model that thinks before it answers needs room for it: it had 4,000 tokens for an answer here, not 1,500, and a window of 16,384, and that was still too little: in
  28 of 65 requests of the agent it had not finished when the limit was reached, and the answer was lost. So its result says little about what it can do with more room. The application's own default is
  4,096. For such a model raise the limit *size of one answer* of the run, or switch the thinking off in the provider's configuration. The page now says so when a run stops for this reason.
* No small model specialised in programming could be downloaded from the sources that were reachable, so none was measured.
* All models are 4-bit files from Docker Hub, checked by digest, run by llama.cpp on four CPU cores ([licences and digests](../THIRD_PARTY_LICENSES.md)). Speed when nothing else ran: Granite 38 tokens a second for reading and
  5.7 for writing, LFM2.5 42 and 12.5. **8 tasks can only show large differences.**

Over all three models, 8 results were solved by the agent only and 2 by the single request only. These are partly the same tasks, so this is a hint, not a proof.

## What the failures show

**1. The model does not check its work against the task.** In 9 of the 11 wrong results the missed point stands in the request, in 4 of them even as an acceptance criterion ("None is shown as '-'", "after deleting the
last note a new one gets a new number"). The rest of the change is mostly right: `True` accepted as a number, months as text, one of two places forgotten, a warning only at the first call. All tests passed,
because the same model wrote them and did not test these points either. The request for the tests already
asks for one test for each point and each criterion; the model does not do it. So the application has to check it: a test, or a clear "no test for this", **for each acceptance criterion**,
shown to the person. That is the most useful next step.

**2. Repeating instead of correcting.** 53 of the 60 refused answers were the unchanged file, with a summary that describes a correction. Almost a third of all requests went there. The application recognises
this every time, starts anew with a higher temperature, and stops after three attempts; for a model of this size it could stop earlier.

**3. Tests written by the model are often wrong themselves.** In the three tasks that were solved with a step left out, the first change was right, and two corrections were spent on a wrong test for it.

**4. The page helps where the script did not.** The script approved each of the 40 warnings (a weakened or changed test, a file outside the plan, a removed function). A person who reads them, or who answers a stopped run with one sentence, has better chances
than these numbers. How much better was not measured.

## What this means for use

* With a model of about 3 billion parameters on a CPU, use the agent for its care, not for its skill: a separate copy, tests after each step, nothing damaged, a question instead of an invention. Read every change.
* A small task in one or two files does not need a plan by such a model.
* Tests that you wrote yourself are worth more than all tests that the model adds.
* Larger models were not measured. It is likely that they profit more from plans and corrections, but that is an expectation, not a result.
