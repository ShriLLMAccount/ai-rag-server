# Coding agent

Frozen commit `9b72d87`. Findings CLAUDE-092 to CLAUDE-099 in [FINDINGS.md](FINDINGS.md). Scripts: `review/rc10a/repro/agent`.

| Question | Verdict |
|---|---|
| Does the workflow do what it says, step by step? | PASS with scripted replies: 104 runs, 443 restarts, 30 cases at limits |
| Is the work of the person safe? | PASS: 8 of 8, nothing overwritten; but changes to other files are not mentioned (CLAUDE-092) |
| Can "tests passed" be believed? | CONDITIONAL PASS: true for the tests that ran; it does not mean that the task is solved, and the page says so |
| Can "Every requirement is verified" be believed? | CONDITIONAL PASS: false in a constructed case (CLAUDE-093) and once in 16 runs with real small models; not once in the 104 ordinary scripted runs |
| Is it better than one plain request? | INSUFFICIENT EVIDENCE: 8 against 4 of 17 in the project's own measurement with a 20B model (p = 0.22), on an older version. With 3B and 7B models: no, 1 against 4 of 16 |
| Is it fit for work without somebody who reads every change? | FAIL, and it does not claim to be |

A scripted reply shows how the program works. It says nothing about how good a model is.

## Workflow with scripted replies

Eight new small tasks (review/rc10a/repro/agent/tasks.py): bug fix, feature, change in two files, refactoring, error handling, additional tests, old data format, long file.
The separate tests fail before the change and with the incomplete change, and pass with the right one (8 of 8 each).

Settings of the test harness (always a plan, no tests from the task), review/rc10a/repro/agent/workflow.py, 56 runs:

| Reply | Run ends | Applied | Separate tests pass | What the assistant says |
|---|---|---|---|---|
| right | 8 completed | 8 | 8 | tests passed; no requirement verified |
| right for the visible tests only | 8 completed | 8 | 0 | the same, with "not that the task is done" or how many tests are new or pass now |
| always broken syntax | 8 blocked | 0 | 0 | after 3 tries: file, line and text of the error |
| always an edit that does not apply | 8 blocked | 0 | 0 | after 3 tries: "these lines are not in the file" |
| broken once, then right | 8 completed | 8 | 8 | 3 requests |
| edit does not apply once, then right | 8 completed | 8 | 8 | 3 requests |
| "everything is there already" | 8 completed | 0 | 0 | "Nothing was changed", "not tested" (but see CLAUDE-096) |

Settings near those of the page (plan auto, tests from the task auto, a step for tests), review/rc10a/repro/agent/authored.py, 48 runs:

| Case | Run ends | Applied | Separate tests pass |
|---|---|---|---|
| right, good tests, strategy auto | 8 completed | 8 | 8 |
| right, good tests, strategy standard | 8 completed | 8 | 8 |
| incomplete for ever, good tests | 7 blocked, 1 completed | 1 | 0 |
| incomplete, then corrected | 8 completed | 8 | 7 |
| incomplete, and the second look at the test is wrong, the person agrees to leave the test out | 5 completed, 3 blocked | 5 | 0 |
| right, but one wrong test from the task | 8 completed | 8 | 8 |

The one that was applied although incomplete is the task about additional tests, for which no tests from the task are written.

In these 104 runs, 15 wrong results were applied (the scripts agree to everything). None of them was called completely verified. Tests that had been left out were named.
A false "Every requirement is verified" was only found with texts made for it (CLAUDE-093).

## Restart

review/rc10a/repro/agent/restart.py: 24 pairs of runs (8 tasks: right, corrected once, one wrong test). One run of each pair without a break, the other with a new context after every step and
decision, 443 restarts in all. States, requests, tokens, test commands, decisions, changes, end result and files were the same in 24 of 24 pairs.

* During a request, local model: asked again by itself. Cloud provider: paused, with the reason, and asked again only after "continue". The lost request is counted (3 instead of 2).
* During the tests: the result is unknown; the tests run again only after a new permission.
* By reading only: the working time of a step is booked at its end, so a hard kill loses the time of that step.

## Changes of the person during a run

review/rc10a/repro/agent/person.py, 8 cases: the text of the person survived in 8 of 8. Same file: refused, nothing written. Other lines: taken over, tested again, both kept. Same lines or a deleted file:
refused with a reason. Other files: kept, but not mentioned and not tested together (CLAUDE-092).

## Limits

review/rc10a/repro/agent/limits.py (18 cases) and limits2.py (12 cases). All limits that were tried were kept: corrections 0, 1 and 3 (1 with the strategy quick), requests, input tokens, output tokens
(looked at before each request, as documented), minutes, seconds for a request, size of a request, files, lines, reads. Each stop had a reason and a next step, and runs went on after raising the limit where this was tried.
With 1,500 to 8,000 tokens the long file (about 370 lines) was shown in part, and the task was still solved by the script. After a stop for too many corrections, "continue" allows one more: a decision of the person.
Not tried: time and memory of a test run.

## The project's own earlier measurements, counted again

Recounted from the raw data (review/rc10a/repro/agent/old_results.py); the numbers agree with docs/rc6/CODING_EVALUATION.md. 17 tasks in each round, one run per task, a local 20B model:

| | solved | says "tests pass", of these wrong | mean input tokens |
|---|---|---|---|
| Round 1: RC5 / RC6 / single request | 5 / 3 / 3 | 3 of 7 / 4 of 7 / - | 33,033 / 28,833 / 2,948 |
| Round 2: RC5 / RC6 / single request | 2 / 8 / 4 | 4 of 5 / 6 of 13 / - | 33,992 / 25,559 / 2,942 |

* The advantage of 8 against 4 is not proven (p = 0.22). It costs almost nine times the input tokens. In round 1 there was none.
* Taken from the document, not counted again: 4 of 28 single points that round 2 called verified were not met.
* Fair: same model, rules, format, window; the application's own search chooses the files; separate tests judge both; the order was fixed before.
* Less fair to the single request: no second try (CLAUDE-098), and no tests. Less fair to the assistant: a script agrees to everything, a careful person would not.
* The document names its weak points itself: small tidy tasks from the same source as the program, one run each.
* My tasks have other projects and texts. I compared them with the lists of the development and validation tasks. I did not open the held-out ones.
* docs/rc9 has no result for programming tasks.

## With a real small model

Two small models on this machine, the eight new tasks of `review/rc10a/repro/agent/tasks.py`, one run for each task and way. The programs ran in a container without internet; the acceptance tests were seen by no model.
"Assistant" is a person who changes nothing in the form and approves everything. "Plain" is one request with all files as ordinary Markdown, the answer read leniently: what somebody gets who uses a plain chat.

| | Llama 3.2 3B, assistant | Llama 3.2 3B, plain | Qwen 2.5 7B, assistant | Qwen 2.5 7B, plain |
|---|---|---|---|---|
| **Solved** (separate acceptance tests pass) | **0 of 8** | **2 of 8** | **1 of 8** | **2 of 8** |
| Applied to the project, but wrong or incomplete | 2 | 6 | 5 | 6 |
| Ended without a change, with a reason | 2 | – | 2 | – |
| Not finished within the limit (15 minutes for 3B, 20 for 7B) | 4 | 0 | 0 | 0 |
| Said "tests passed" / of these wrong | 2 / 2 | says nothing | 6 / 5 | says nothing |
| Said "all requirements are verified" / of these wrong | 1 / 1 | – | 0 | – |
| Requests, mean | 4.9 | 1 | 3.6 | 1 |
| Tokens read, mean | 6,596 | 647 | 4,396 | 661 |
| Time, mean | 10.7 min | 1.8 min | 5.1 min | 2.8 min |

* **With models of this size the assistant is of no use**: 1 of 16 tasks solved, the plain request 4 of 16, with 7 to 10 times the reading and 2 to 6 times the waiting. The numbers are too small to say that the assistant makes the result worse (of the 16 pairs one was solved both ways, three only by the plain request, none only by the assistant; p = 0.25); they do say that it does not repair what the model cannot do.
* The assistant is careful with its words, and that is worth something: of the 5 wrong changes of the 7B model it called none verified; it said for example "1 of 3 requirements are verified. Not shown by a test: R1, R3". Who reads only "tests passed" is misled in 5 of 6 cases.
* **Once it was wrong itself**: the 3B model's new function got "4 of 4 requirements are verified", and the separate tests fail. The tests that the model had written passed.
* Most wrong programs miss one condition of the task (a whole day from 08:00 to 08:00; a file that is missing; "one and a half times" for express). One of the failures is strict: in the plain answer of the 7B model to t2 only 1 of 11 cases fails, a rounding error of floating-point numbers.
* The project's own measurement with a 20B model (above) was 8 of 17 against 4 of 17. Between 7B and 20B nothing was measured. The guide should name a smallest useful size of model.
* The sources of these numbers: `review/rc10a/repro/agent/real_model_results.jsonl`. The runs with the 3B model were made beside other work, so more of its runs reached the limit than on a quiet machine.

## The project's own tests of this part

test_agent_runs, test_agent_recovery, test_agent_faults, test_agent_parts, test_coding_eval: 156 passed, none failed or skipped (on this machine, without a container).

## What works well

Exact counting and storing of steps, clear reasons at a stop, careful words about what tests show, a wrong test from the task is found and only removed with permission, work of the person is never overwritten.

## Not examined

A real model, the container, the page in a browser, several runs at once, projects in other languages, tasks in German, the second half of briefing.py, review.py, roadmap.py, memory.py, routes of the API.

A first reviewer of this area was ended by an automatic safety filter of the review environment before finishing. Its unfinished material was not used.
A second one, with a purely functional task, made this report. Not covered for that reason: stopping and killing at **every** single step (24 pairs with restarts after each step were run instead), and Git and approvals in all combinations.
Approvals were tested from outside in [DEFENSIVE_SECURITY_REVIEW.md](DEFENSIVE_SECURITY_REVIEW.md).

## Mistakes of this review that were corrected

* A first version of the case "everything is there already" used a wrong form of answer. It was corrected and run again.
* A first version of restart.py loaded another installed copy of the program. Its source was compared and is the same; the script stops now if this happens, and all results in this folder come from the source under review.
* The first plain request for the comparison with real models used the application's own form for changes and marks around the files. The small models copied the marks, and 15 of 16 answers of the 3B model could not be used (one more reached the limit), often with sensible code in them. That says something about the prompt of this review and nothing about plain requests, so a request in ordinary Markdown replaced it. The unusable runs stay in real_model_results.jsonl as "single" and "single_retry".
