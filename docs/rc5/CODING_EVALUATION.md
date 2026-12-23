# How good is the coding agent?

_The held-out run with the agent is in progress. Until its numbers stand here, only the development tasks have been measured; they were used to improve the agent and say little about other tasks._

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

### Held-out tasks

In progress.

### Development tasks (used to improve the agent)

Granite 4.1 3B, commit `7b3dacd`, before the last corrections:

| 18 tasks | agent | single request |
|---|---|---|
| solved | 8 | 7 |
| … without a correction / after one / with a step left out | 6 / 1 / 1 | |
| wrong | 9 | 8 |
| gave up, unusable answer | 1 | 3 |
| tests passed, but wrong | 9 | |
| own tests of the project broken | 0 | 2 |
| unnecessary files changed | 0 | 2 |
| requests, input and output tokens per task | 5.2 / 5,939 / 1,068 | 1 / 516 / 201 |
| minutes per task | 5.3 | 0.7 |

The variant without a plan of the model (`--one-step`) was stopped after 7 tasks: 2 solved, 3 with a plan, and no time saved. So the plan stayed the default.
