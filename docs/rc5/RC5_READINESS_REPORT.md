# RC5 readiness report

**Status: experimental release candidate (`0.1.0rc5`), not production-ready.** Built with substantial AI assistance. The application can now work through a coding task in small steps, with a person
deciding about the plan, every change, every command and the result. How well it does that was measured with small local models on invented tasks. No external provider, GPU, notebook service, real
project of a user or physical machine was used, and nobody outside this project has audited it.

## 1. Summary

* **What is there.** A person describes a task or imports a specification. The application makes a copy of the project, finds the files, and asks a model for a plan, changes, tests and corrections. The person
  decides about the plan, each change, each command and the result. Work survives restarts, a lost connection and a change of the model. Nothing runs outside the sandbox, nothing is approved in advance, and
  the project changes once, at the end, by one patch that can be taken back.
* **How well it works with small models.** On 24 invented tasks that were kept apart, with a model of 3 billion parameters, the agent solved **10**, and one single request to the same model **7**. The difference can be
  chance. It broke none of the tests that had passed before (the single request: in 6 tasks) and asked when a task lacked something. It needed 7 requests and 19 times as many input tokens.
* **The most important weakness.** Of 21 results whose tests had passed, **11 were wrong**. Small models do not test what they overlooked. The application therefore says what passed tests show, and does not call a result
  correct. A person has to read every change.
* **What was never tried**: a large model, an external provider, a real project of a user, the target laptop.
* RC4's open points are done, except two kinds of wrongly judged statements that remain as expected failures.

## How to read the evidence words

| Word | Meaning here |
|---|---|
| designed | described, no code |
| implemented | code exists |
| unit tested, integration tested | automatic tests in one process or with servers on the same machine |
| simulated | a scripted model or the simulated provider answers; says nothing about real models |
| browser tested | the real page in headless Chromium, with a scripted model |
| container tested | real Docker containers in the development container and on GitHub's machines |
| real-model tested | a real model file, run by llama.cpp in the development container |
| external provider, physical hardware | **never used** |
| unverified | exists, but was not run in the way it is meant to be used |

## 2. RC4 and RC5 compared

| | RC4 `fc3209a` | RC5 |
|---|---|---|
| Coding with a model | chat proposes a patch; every further step is up to the user | runs with plan, change, tests, correction, optional review, result |
| Interrupted work | a message is marked as interrupted | a run continues from its last stored state |
| Tests | a command and its output | a verdict that belongs to exactly the tested content |
| A specification | pasted into a message | imported, criteria and restrictions recognised, never silently cut |
| Finding the files of a task | document search | map of symbols, imports, calls and tests, next to document search |
| What a model gets | conversation and passages | only what the step needs, within its window, recorded |
| Memory of a project | none | decisions, commands and conventions with origin and validity |
| Tests in the repository | 1,378 | 1,845 |

## 3. Architecture decisions

A new package, `backend/airag/agent`, which contains no file access, provider or container code of its own. It uses the existing patch service, sandbox, provider registry, orchestrator, document
search and notebook jobs. One migration (0006), no new dependency, no build step. The reasons for the main choices (hidden copies instead of git worktrees, rebuilt requests instead of a growing chat, one
ordinary patch at the end) are in [ARCHITECTURE.md](ARCHITECTURE.md).

## 4. The agent

A run is a row in SQLite that ordinary Python code moves from state to state. A model is asked one bounded question at a time; its answer is text that is parsed, validated and shown. It can ask
to read files, search, look at the specification or the last test output. It cannot run, write, choose or allow anything. [TOOL_INTERFACE.md](TOOL_INTERFACE.md)
*Implemented; unit and integration tested; real-model tested.*

## 5. States and recovery

18 states, every change a compare-and-swap. After a restart a run waits, repeats a local request, or asks the person where repeating could cost money or have been done already. Tested by stopping the
application at the critical moments: between a decision and its effect, between a test result and its judgement, while files are taken over, while the database refuses to write.
[AGENT_STATE_MACHINE.md](AGENT_STATE_MACHINE.md) *Integration tested with injected faults; one task of each benchmark split restarts the application with a real model.*

## 6. Understanding a repository

An incremental map from the syntax tree (Python) or patterns (nine other languages) and a ranking that follows words, names, imports, calls and tests. Measured with invented
questions of the kind "where would this change be made?". Only one group was blind, 12 questions about another project (httpx): the right file is among the first three for all 12 (document search of RC4: 10 of 12).
For 12 questions about this repository that had been seen before the last changes: 9 of 12 among the first three (RC4: 5), 10 of 12 among the first ten (RC4: 11). The agent can use both. 12 questions are few. *Unit tested; measured.*

## 7. What a request contains

Built anew for each request, within the window of the model. Required parts (rules, task, criteria, specification, the files to change) come first; if a required part does not fit, a shorter version
that says what is missing is used, and if that does not fit either, the run stops with a reason. The page shows for each request what was sent, left out and why this model was asked. *Integration
tested; real-model tested with windows of 8,192 and more; with a scripted model also 4,096.*

## 8. Changes and approvals

Four decisions, each bound to a digest of what was shown, used once, never given in advance. Changes are checked for paths, exact places, syntax, dropped code, weakened tests and size before a person sees
them. Files that the user changed meanwhile are compared again in the moment of writing. [APPROVAL_MODEL.md](APPROVAL_MODEL.md) *Integration and browser tested.*

## 9. Sandbox

Unchanged from RC4 in its limits: off by default, no network, no privileges, limits for memory, processes, time. New: each test run gets a fresh copy, so that code under test cannot change what is
offered as the result. *Container tested in the development container and on GitHub.*

## 10. Tests and corrections

"Tests passed" is shown only if a run on exactly this content ended well, its output shows passed tests, no test failed in any part of it, and no earlier test is missing, skipped or switched off without the
user's consent. Next to it stands what this shows: tests that failed before and pass now, tests that the same model wrote, or that no test looks at anything new. A correction gets the failures, compared with the state before the change. It stops after a set number, or if the same failure comes again. *Integration tested; real-model tested.*

## 11. Models and roles

A run uses the model the user chose, for each role if wanted. A failed provider stops the run; nothing is replaced by itself. The project's class is checked before every request, also for reviews and repeats.
*Integration tested; roles with different real models were not measured.*

## 12. Project memory

Entries with origin, source file and validity. Only what the user wrote or confirmed, and the test command that worked, are given to a model as facts. [PROJECT_MEMORY.md](PROJECT_MEMORY.md)
*Integration and browser tested. Whether memory improves results was not measured.*

## 13. Page and dashboard

*Agent* page (runs, new run, memory) and a tab next to the editor: decisions, diffs, tests, requests, history, limits; light and dark. No framework, no build step. *Browser tested: two walks through complete runs, one of them for the
findings of the review.*

## 14. Coding evaluation

42 invented tasks with hidden acceptance tests; 24 of them were frozen before any model had worked on a task and measured once, at commit `24faa29`. Everything ran through the application itself, with a script in the place of the
person.

| Granite 4.1 3B, 24 held-out tasks | agent | one request, all files |
|---|---|---|
| solved | 10 (42 %, interval 24 to 61 %) | 7 (29 %, interval 15 to 49 %) |
| wrong | 11 | 14 |
| gave up, unusable | 3 | 3 |
| tests of the project that passed before and fail now | 0 | 6 |
| tests passed, but wrong | 11 of 21 | not tested |
| requests, input tokens for each task | 7.3 / 9,617 | 1 / 510 |

In 9 of the 11 wrong results the missed point stood in the task. Details, all tasks and what the failures show: [CODING_EVALUATION.md](CODING_EVALUATION.md). *Real-model tested; invented tasks.*

## 15. Real models

Three families, 4-bit files run by llama.cpp on four CPU cores, through the whole application. Eight held-out tasks, every third one:

| | agent solved | single request solved | minutes for each task with the agent | memory of the model server |
|---|---|---|---|---|
| Granite 4.1 3B | 4 of 8 | 4 of 8 | 9 | 5.2 GB |
| Qwen3.5 4B, thinking off | 3 of 8 | 0 of 8 | 16 | 5.2 GB |
| LFM2.5 8B-A1B, thinks first | 3 of 8 | 3 of 8 | 31 | 9.5 GB |

LFM2.5 often used up the length of its answer with thinking. No model specialised in programming could be reached. What failed because of the model, the application and the settings is told apart in
[CODING_EVALUATION.md](CODING_EVALUATION.md) and [WORK_LOG.md](WORK_LOG.md) (sections 8 and 9). *Real-model tested on a CPU; no external provider, no GPU.*

## 16. Performance

In a cloud container, RC4 and RC5 alternately on the same machine: idle memory 81 MB (RC4: 79 MB); search 20 to 30 % less time; a run without the model's time costs 44 ms and 15 KB; memory
stays level over 300 runs; a repository of 5,000 files is mapped in 3 seconds and updated in a third of a second; 5,000 stored runs do not slow the pages. The model needs more than 99 % of the time of a run.
**Nothing was measured on the target laptop.** [PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md)

## 17. Findings of the engineering review

Three reviewer agents with separate contexts read the whole difference to RC4: 64 findings, 6 of them serious, all confirmed and corrected, with regression tests that were shown to fail on the reviewed version.
The serious ones: a hostile text could stop the server; a cancelled run from a backup could keep it from starting; "verified" could be shown although tests failed or were switched off (three ways); a
long specification could be missing without a word. This is a second look by the same kind of author, **not an independent audit**. [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)

## 18. Automated tests

| Where and what (commit `db45dca`) | Result |
|---|---|
| development container, Python 3.11, 3.12 and 3.13, complete suite without containers | 1,811 passed, 2 expected failures, 4 skipped, on each |
| the same, tests with real sandbox containers | 18 passed |
| the same, browser walks in headless Chromium | 4 passed |
| the same, `tests/live` against llama.cpp with a real model | 3 passed, 5 skipped (no external provider) |
| new tests for defects of RC4, run on RC4 | 21 of 63 fail there |

Covered are states and races, approvals, tool validation, cancellation, broken connections, restarts, migration, access rights, hostile text, sandbox, page and speed. The expected failures of RC4 became ordinary tests; no other test was removed, no safeguard or CI job was switched
off, and skipped tests are listed as skipped. All runs: [TEST_RESULTS.md](../TEST_RESULTS.md).

## 19. GitHub Actions

All five jobs passed for `db45dca`: Python 3.12 with sandbox (1,830 passed), Python 3.11 (1,775 passed), browser, application image, secret scan with dependency audit. Two failures on the way were real and were corrected:
files that belong to another user after a sandbox run, and a server that could not stop on Python 3.11 (shown for RC3 and RC4 as well). No job was changed to make it pass; a test that hangs now says where.

## 20. Limitations

The ones that matter most ([all](KNOWN_LIMITATIONS.md)):

1. The model decides how good the code is. The application can refuse, test and ask again; it cannot turn a weak model into a good programmer.
2. Passed tests do not prove that a change is right. If they do not cover the mistake, a wrong change passes. With small models this happened often (section 14).
3. Python is understood best. Other languages have a map and counts, but fewer checks.
4. The sandbox has no network. What the tests of a project need must be in its image.
5. The benchmark is small, invented and by the same author as the agent.

## 21. Deferred

* **Research in documentation on the internet**: designed in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), not built.
* Several runs on one project that know of each other; renaming files; binary files; automatic summaries of old memory entries.
* A syntax tree for languages other than Python (would need a dependency).

## 22. Upgrade and compatibility

* Existing projects, conversations and API calls keep working. A database made with RC4 is opened and migrated (tested). Nothing has to be indexed again.
* Migration 0006 cannot be undone: **make a backup first**. Going back means restoring it.
* No new dependency, no new required setting. `AIRAG_AGENT__ENABLED=false` switches the agent off. The sandbox stays off by default; without it a run can be finished, but nothing is tested.

## 23. Decisions for the owner

1. **Open the pull request?** The text is ready in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); base is the RC4 branch.
2. **Which model for real work?** The measurements cover models of 3 to 8 billion parameters on a CPU. A larger one through a provider you trust is the most effective improvement, and the
   most useful next measurement.
3. **A physical test on the laptop**, with the sandbox. It was postponed before; the agent makes it more interesting.
4. **Documentation research**: build it as designed, or leave it out for good?

## 24. Priorities for RC6

1. **A test for every acceptance criterion**: show which criterion has one that failed before and passes now, and which has none. This is what the failures ask for (end of [CODING_EVALUATION.md](CODING_EVALUATION.md)).
   Build it only together with new held-out tasks.
2. Measure with one larger model, on tasks written by somebody else, and on a real project.
3. Validate on the target laptop: sandbox, speed with a local small model, long runs over days.
4. Sandbox images for projects with dependencies.
5. Only then new features.
