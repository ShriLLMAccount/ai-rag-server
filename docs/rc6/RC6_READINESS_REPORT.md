# RC6 readiness report

**Status: experimental release candidate (`0.1.0rc6`), not production-ready.** Built with substantial AI assistance. RC6 is about one question: *can the application take a detailed task and produce a
correct, tested, reviewable change with affordable models, and does it say honestly when it did not?* No external provider, GPU, notebook service, real project of a user or physical machine was used, and nobody
outside this project has audited it.

## 1. Executive summary

**On 17 unseen tasks with a real local model (gpt-oss 20B) RC6 solved 8, RC5 2 and a single request 4.** The direction is clear, but it is not a proof (p = 0.07; the limit set before was 0.05). RC6 met 58 of 85 requirements, RC5 43, and read 25 % fewer input tokens (interval: 6 to 42 %; the goal was 30 %).

**More effort did not help measurably.** On the same tasks the strategy *quick*, without tests from the task, solved 7 with a third of the tokens, and *thorough* 7 with 41 % more. So the new tests give evidence, but it is not shown that they make programs better.

**It is still not reliable.** 6 of the 13 results of RC6 whose tests had passed were wrong. RC6 called none of them "verified" as a whole, but it did not call the right ones "verified" either. With a model of this size every change has to be read.

This was the second round. In the first, on 17 other tasks, an earlier version of RC6 solved 3 and RC5 5: tests that the model had written itself were mostly wrong, and RC6 bent right programs to fit them. That was corrected between the rounds. The details, also what weakens the result, are in [CODING_EVALUATION.md](CODING_EVALUATION.md).

Every requirement of a task is listed and followed to the end (in the second round all 79 that stood in the task texts were recognised), and speed and memory are practically the same as in RC5.

### The goals of RC6

| | Goal | Result |
|---|---|---|
| A | far fewer wrong results with misleading claims | **missed.** Second round: 6 of 13 against 4 of 5; the share is smaller, the number is not. Instead of only "tests passed" the page now says for every requirement what is not shown |
| B | more requirements met and verified | **met more often** in the second round, 58 against 43 of 85 (not proven); 24 of 28 points called verified were right |
| C | 30 % fewer input tokens | **missed, 25 % fewer.** 19 to 21 % without the tool descriptions, and that part is not proven. The strategy *quick* needed 74 % fewer (60 to 85 %) and solved 7 tasks, but it shows almost nothing about its results and is not what a new run normally uses |
| D | no more broken tests of a project than before | **kept:** 4 of 34 results over both rounds, RC5 3 of 34 |
| E | more tasks solved with the same means | 8 against 2 in the second round, 3 against 5 with the earlier version in the first; **not proven** |
| F | fewer requests for simple tasks | 3.8 instead of 5.4 for the 5 small tasks of the second round, 3.6 instead of 3.0 for the 7 of the first |
| G | reliable after an interruption | **met** in all tests of it: each kind of step cut off and continued, and a restart in the middle of a run with a real model |
| H | memory use stays small | **met:** 82 instead of 81 MB idle, at most 101 instead of 93 MB in a run |
| I | clearer words about what is not finished | **built and browser tested**; whether people understand it better was not tried |


## How to read the evidence words

| Word | Meaning here |
|---|---|
| designed | described, no code |
| implemented | code exists |
| unit tested, integration tested | automatic tests in one process or with servers on the same machine |
| simulated | a scripted model answers; says nothing about real models |
| browser tested | the real page in headless Chromium, with a scripted model |
| container tested | real Docker containers in the development container and on GitHub's machines |
| real-model tested | a real model file, run by llama.cpp in the development container |
| external provider, physical hardware | **never used** |
| unverified | exists, but was not run in the way it is meant to be used |

## 2. RC5 and RC6 compared

| | RC5 `fc962ef` | RC6 |
|---|---|---|
| The points of a task | text in the request; a point that the plan forgot was not visible | a stored list with the original words, followed to the end |
| Tests | written after the change by a model that has seen it | written from the task before the change, run without it first |
| What a finished run says | "tests passed on exactly this content" | the same, and for every requirement what shows it; the weakest required point decides |
| Effort | the same steps for every task | quick, standard, thorough; chosen by what can be counted, with the reason |
| After a failure | the output goes back to the model | the kind of failure is found first; a correction that makes it worse is taken back; a failing test from the task has to be confirmed blind before it counts |
| Large projects | list of files until the space is used up | folders with counts, named files |
| Memory | decisions, commands, conventions | also your decisions in a run and points that tests showed; use is counted |
| Tests in the repository | 1,845 | 2,347 |

## 3. Requirements traceability

Every sentence, list entry and acceptance criterion becomes a row with its own words, a type and a priority. No model takes part, so none can leave one out. You can correct, add, answer, waive or confirm rows;
changed wording makes old evidence invalid. Details: [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md).
*Implemented; unit, integration and browser tested; real-model tested.*

## 4. Acceptance tests

One request asks a model for tests. It contains the task and the code *before* the change, neither plan nor change. The tests are checked without a model (assertions, unknown names, values that are not in the task,
points without a test), you approve them next to the words they check, and they run without the change. Literal examples in the task become tests without a model.
*Implemented; unit, integration and browser tested; real-model tested, Python projects only.* What real models wrote: a strongly compressed Qwen3-Coder wrote 114 tests for 17 development tasks: 53 were right, 35 passed without the change (they prove nothing, and RC6 says so), 26 were wrong. So looking at the tests before you approve them matters.

## 5. How a requirement is verified

A point is verified only by a test that you approved, that failed without the change and passes with exactly these files; by a look-up in the difference for restrictions that can be looked up; or by you. Everything
else gets a weaker word: "implemented, not shown", "its test also passes without the change", "please look at it". [ACCEPTANCE_VERIFICATION.md](ACCEPTANCE_VERIFICATION.md)
*Implemented; unit and integration tested; container tested.*

## 6. What a finished run says

`verified`, `look`, `partial`, `unverified`, `failed` or `empty`, decided by the weakest required point. What the model says about its work is shown as a claim, not used as evidence. *Implemented; unit, integration and browser tested; real-model tested:* in the second comparison RC6 called no result `verified`; of 28 single verified points that can be checked, 4 were not met (in the first, before the correction, 1 of 1 and 9 of 36). `failed` was right three times out of three, but `partial` stood on five right and five wrong results. So with a model of this size "verified" is a hint, not a proof.

## 7. Adaptive execution

Quick, standard and thorough differ in effort (a plan, who writes tests, a last look), never in limits, approvals or privacy. The choice is explained and can be changed. A failure can raise the effort within the limits
of the run. *Implemented; integration tested; real-model tested.* With a perfect model, *quick* needs 61 % fewer tokens than RC5, *standard* 33 % fewer, *thorough* 37 % more.
With a real model on 17 tasks: *quick* solved 7 (8,707 input tokens, 7 minutes for each task), the automatic choice 8 (25,559; 24), *thorough* 7 (36,027; 36). Only the differences in tokens and time are proven. *Quick* ends with "not verified" almost always. The default stays automatic; for a slow or
expensive model *quick* is a reasonable first try, if you read the change. [CODING_EVALUATION.md](CODING_EVALUATION.md#strategies-does-more-effort-help)

## 8. Context and tokens

With a perfect stand-in for the model, the 18 development tasks need 4,284 tokens on average instead of 5,707 in RC5 (25 % fewer), and 3,104 instead of 5,008 for the task in the middle (38 % fewer); 15 of 18 tasks need fewer. These are estimates of the application, the same for both versions. The target of 30 % is reached for the task in the middle, not on average. With a real model in the second comparison: 25,559 instead of 33,992 input tokens for each task (75 %, interval 58 to 94 %). In the first one it was 87 % (73 to 106 %). [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md)

## 9. Understanding a repository

For generated projects of up to 500 files the right file could be found from the request in every case (RC5: 6 of 10 at 100 files and none at 500, if the task uses other words than the program). With 2,000 files it was among the first ten
for 8 of 12 tasks. *Integration tested, simulated.* Real projects of this size were not tried.

## 10. Diagnosis and correction

Failures are sorted without a model: something broken that worked, missing name, wrong value, mistake in the test itself, something missing in the sandbox, unknown. The answer depends on the kind; the number of corrections is limited; a
correction that makes more tests fail, breaks a test of the project or gets no further is taken back. A failing test that a model wrote from the task has to be confirmed first: its value is worked out again without seeing it, otherwise a person decides about the test.
*Implemented; unit, integration and browser tested; real-model tested.* In the first comparison, before that rule existed, corrections did more harm than good: the first change was right in 6 of 17 tasks, the final result in 3. In the second one, with the rule, all 8 results that were right at some point were right at the end.

## 11. Several models

Each role (planner, author of the tests, author of the change, correction, review) can have its own model. The result says whether tests and change come from the same model, from models of one family, or from different ones; models of
one family are not called independent. Nothing is chosen or replaced automatically. *Implemented; integration tested with scripted models. Runs with two real models in one task were not measured.*

## 12. Project memory

Your decisions in a run and points that tests showed are stored after the change was taken over, with their origin and the files they belong to. They become invalid when these files change. *Implemented; integration tested. Whether memory improves later runs
was not measured with real models.*

## 13. Page

Requirements with their evidence, tests to approve, the chosen strategy, the completion level and what is still open; light and dark, usable on a phone. *Browser tested with five walks, scripted model.*

## 14. Evaluation method

66 new invented tasks with hidden tests for each of their 315 requirements: 18 for development, 14 for validation, 34 held out and frozen before any variant of RC6 was measured. The same script measures RC5, RC6 and a single request with
the same model, limits and server. [CODING_EVALUATION.md](CODING_EVALUATION.md) names its weak points, among them one line and one file name of a held-out task that were seen during development.

## 15. Results with real models

gpt-oss 20B on 4 processor cores, 17 unseen tasks in each round, no task in both:

| | RC5 | RC6 | single request |
|---|---|---|---|
| **second round, final version `8ccd7bd`:** solved | 2 | **8** | 4 |
| requirements met, of 85 | 43 | 58 | 40 |
| wrong, but says "the tests pass" | 4 of 5 | 6 of 13 | says nothing |
| input tokens, mean | 33,992 | 25,559 | 2,942 |
| minutes, mean | 28.8 | 23.8 | 4.7 |
| **first round, earlier version `6ab5415`:** solved | 5 | **3** | 3 |
| requirements met, of 88 | 55 | 57 | 55 |
| wrong, but says "the tests pass" | 3 of 7 | 4 of 7 | says nothing |
| input tokens, mean | 33,033 | 28,833 | 2,948 |

The tasks of the second round were also run with fixed strategies: *quick* solved 7 (8,707 input tokens), *thorough* 7 (36,027).

RC5, which did not change, solved 5 in one round and 2 in the other: that is how uncertain such numbers are. Method, causes and development runs: [CODING_EVALUATION.md](CODING_EVALUATION.md).

## 16. Performance

Start (0.7 s), search and chat are as fast as in RC5; the server needs 82 instead of 81 MB. Points and evidence cost milliseconds. The check of a change to a file of 5,000 lines takes 123 instead of 48 ms. *Measured in a cloud container, not on the target laptop.* [PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md)

## 17. Findings of the engineering review

Five separate contexts of the same AI system read the difference to RC5: 73 findings, 6 of them critical. A sixth read the correction after the first comparison, twice: 32 findings, 6 of them critical. All were corrected, each with a test. The critical ones would have made RC6 say "verified" without reason. This is **not** an external audit.
The first five did not see the corrections of their findings. The sixth looked at the corrections of its first 19 findings and found 13 new faults; the corrections of those 13 were tested, but not reviewed again. [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)

## 18. Automated tests

| Run | Result |
|---|---|
| Python 3.11, 3.12 and 3.13, complete, without containers | 2,313 passed on each version, 9 skipped (they need a provider or a model file), 2 expected failures (known gaps of RC5) |
| with real Docker containers | 18 passed |
| browser, headless Chromium | all five walks passed |
| lint, notebooks, secret scan, 66 benchmark tasks | clean |

Code of commit `8ccd7bd`, run on 26 December in the development container; later commits change documents and results only. Details: [../TEST_RESULTS.md](../TEST_RESULTS.md).

## 19. GitHub Actions

All five jobs passed for `8ccd7bd` and for `1c79d3d` with the results: tests on Python 3.12 with the sandbox, tests on 3.11, browser, application image, secret scan with dependency audit. No job needs a secret or a provider. The state of the last commit is on the page of the branch.

## 20. Limitations

The full list is in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). The most important ones:

* "Verified" is as good as the tests that you approve. A test with a wrong expected value proves the wrong thing, and a test that checks too little proves too little: in development runs 3 of 19 such points were wrong.
* What the task does not say is not in the table.
* The same model often writes tests and change, and can misunderstand the task twice in the same way.
* Tests before the change exist for Python only. Documentation, wording and appearance are never verified by the application.
* The measurements used small and strongly compressed models, invented tasks and a script that approves everything.

## 21. Decisions for the owner

1. **Open the pull request?** The text is ready in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md): a draft from `claude/practical-einstein-e6w4x2` into the RC5 branch `claude/stoic-lamport-7bolsc`. It is not opened without your word.
2. **Which model for real work?** With the strongest model that was measured (gpt-oss 20B) RC6 solved about half of the small tasks completely. That is not enough to rely on; read every change. A larger model was not measured.
3. **Which strategy?** The automatic choice stays the default. With a slow model start with *quick*; it solved about as many tasks for a third of the tokens, but leaves the checking to you.
4. **Try it on one of your own projects**, on a copy, before RC7. Nothing here replaces that.

## 22. Deferred

* Tests before the change for other languages than Python.
* Whether *quick* is enough as a default, and when tests from the task are worth their price: needs new unseen tasks.
* Measured benefit of memory, of two different models in one task, and of a second opinion on tests.
* A model that judges whether an assertion is strong enough. Tests that change the program on purpose and see whether a test notices would be a way without a model.
* Larger models, external providers and the target laptop: RC7.

## 23. Upgrade and compatibility

* **Back up first.** Migration 0007 cannot be undone; RC5 does not open an upgraded database.
* No new dependency, no required setting, nothing has to be indexed again. Projects, providers, chats, runs and memory of RC5 stay. A run that RC5 started can be finished; it has no list of requirements, and nothing is claimed about one.
* Checked with a data directory written by RC5's own code (`tests/integration/test_rc6_migration.py`) and with a backup of 200 runs made by RC5: verified, restored, migrated in 0.1 s, started. RC5 refuses a database of RC6 with a clear message.
* New runs use the automatic strategy. *Standard* without tests from the task comes closest to RC5.

## 24. Priorities for RC7

1. Installation and one complete run on the target laptop, with a model that fits its graphics card.
2. One real project, one real specification, a person who reads the change: does the table of requirements help?
3. Backup, restore and update as a routine; access from other devices without a public address.
4. Then the deferred points of section 22, in the order of what the real project shows.
