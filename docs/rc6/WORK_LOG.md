# RC6 work log

Newest section last. Every number says where it was measured.

## 0. Baseline and plan (2026-12-24)

**Verified.** Remote `claude/stoic-lamport-7bolsc` is at `fc962ef`; the CI runs 51429207331 and 51493238692 belong to this commit and passed; pull request #5 is an open draft. The
assigned branch began at `main` (`783debc`) and was moved forward to `fc962ef` without a rewrite. The preferred branch name `claude/rc6-coding-reliability` could not be used: this environment
only allows pushes to the assigned branch.

**RC5 reproduced here** (cloud container, 4 virtual CPUs, 15 GB, Python 3.13): 1,812 tests passed, 2 expected failures, 9 skipped (4 for a missing tool or account, 5 for `tests/live`),
18 tests with real containers passed, 4 browser walks passed, lint, notebooks and the 42 tasks of the RC5 benchmark clean.

**Raw data of the RC5 evaluation read again** (`docs/rc5/results/coding`). Confirmed: 21 of 24 held-out results were shown as "tests passed", 11 of these were wrong; 9,617 input tokens and 7.3
requests for each task, 1,311 tokens for one request; 53 of 60 refused answers were the unchanged file.

### What the code shows (assessment)

| # | Finding | Class | Evidence |
|---|---|---|---|
| 1 | "Tests passed" is decided for the whole run. Nothing connects a test with a sentence of the task. `agent_criteria` has the states `tested` and `not_met`, but no code ever sets them | missing functionality | `engine._judge`, `report.outcome`; migration 0006 |
| 2 | Tests are written after the change, in a step whose request shows the changed code; the same model writes both | architectural limitation | `briefing.for_work` puts files of earlier steps into the request of the test step |
| 3 | New tests are never run against the unchanged program, so a test that proves nothing looks like one that proves something | missing functionality | the run before the change happens when the plan is approved, before any test exists |
| 4 | Sentences of the request are not listed anywhere. A point that the plan does not mention is only present as prose in later requests | missing functionality | `PLAN_SCHEMA` has `acceptance`, which the model fills freely; nothing compares it with the task |
| 5 | Every request carries the complete rules, formats and tool list, also when all files are already shown. No model used a tool in the RC5 evaluation | performance inefficiency | `prompts.system`; section "Use of tools" of the RC5 evaluation |
| 6 | An answer that repeats the unchanged file is asked for again up to three times | performance inefficiency, partly model limitation | 53 of 176 requests |
| 7 | A correction that makes things worse stays, and the next one starts from it | architectural limitation | `_analyzing_failure` compares only the signature of the failure |
| 8 | The plan request is made for every task, also for a one-line change | performance inefficiency | `_planning` |
| 9 | The RC5 tasks have up to 8 files, so finding files was never needed | evaluation defect | RC5 evaluation, "Use of tools" |
| 10 | RC5 counts a task as solved or not. How many of the requested points were met was not measured | evaluation defect | `coding_eval.outcome` |
| 11 | Whether a small model writes a wrong program or a wrong test cannot be told by the application | model limitation | three RC5 tasks lost their corrections to a wrong test |

### Plan

| Milestone | Content |
|---|---|
| 1 | new tasks (development, validation, held out and frozen), runner that saves each result and continues, RC5 measured on them |
| 2 | requirements as stored records: taken from the text without a model, completed by the plan, corrected by the person |
| 3 | acceptance tests from the requirements **before** the change, in their own request that shows no plan or change; run before and after; evidence for each requirement that belongs to one exact content |
| 4 | completion report made from this evidence |
| 5 | strategies (quick, standard, thorough), chosen by measurable facts, raised after a failure within the limits |
| 6 | shorter requests, measured by part |
| 7 | diagnosis of failures, progress by requirement, taking back a correction that makes it worse |
| 8 | page, memory, several models, larger projects; final evaluation, review, release documents |

## 2026-12-24, 03:40 UTC: benchmark frozen

* 34 final tasks were written by one separate context and reviewed by another. The review changed the hidden tests of 2 tasks (a test that
  demanded something unstated, and three demands that were not really tested) and no request. 32 deliberately wrong variants over 18
  tasks were all noticed. `coding_tasks.py check` proves for each task: hidden tests fail before, pass with the solution, and an
  incomplete change fails exactly for the requirements that it misses.
* Frozen in `heldout.sha256` before any RC6 variant was measured. **Known exposure:** while searching the test directory, one line (a
  `pytest.main` call) and one file name of one final task were printed to the developing context. It reveals only that this task is about
  writing tests. Searches exclude the directory since then.
* 18 development tasks are finished; 14 validation tasks are being written.
* RC5 is being measured on the development tasks with the larger local coding model.

## 2026-12-24, 03:55 UTC: backend of milestones 2 to 7

* New modules in `backend/airag/agent/`: `requirements` (points of the task, taken from its words without a model), `acceptance` (checks of tests
  that a model wrote), `author` (writes these tests before the change, compares a doubtful test with the task again), `examples` (examples of
  the task as tests, without a model), `evidence` (state of each requirement, completion), `strategy`, `diagnosis`. Migration 0007.
* The 13 agent test files of RC5 pass. They now name the RC5 settings explicitly, because new runs use the automatic ones.
* First 50 tests for RC6 pass (scripted models). They found and corrected: a corrected acceptance test was not run without the change;
  a hidden test was visible in the list of files; the limit of an automatically chosen quick run ended the run after a kept test; a point
  that starts with an indented block had a wrong position; restrictions such as "do not change `total`" were never decided, now the
  definition is compared.
* Not done yet: restarts in the new phases, page, memory, measurements.

## 2026-12-24, 04:20 UTC: page, memory, larger projects, first look at a real model

* Page: requirements with evidence, tests to approve, strategy, honest completion, usage of memory entries, and a line that says whether the
  tests from the task and the change come from the same model. Browser walks for these pages pass.
* Memory: decisions of the person and shown requirements are remembered after the change was taken over; each entry counts how often it was used.
* Upgrade: `tests/integration/test_rc6_migration.py` opens a data directory that RC5's own code wrote.
* `scripts/repo_scale.py` (which files a request shows in projects of 10 to 2,000 files) and `scripts/context_cost.py` (how much the application
  asks a perfect model to read; no statement about correctness).
* **First run with a real coding model** (Qwen3-Coder 30B-A3B, Q2_K, on this CPU; development task d-01): the author of the tests copied the
  example name of the rules word for word, tested what the program does *now*, wrote a test that ends in `pass`, and saw the file with the
  mistake only as a list of definitions, although the whole program has 60 lines.

## 2026-12-24, 11:30 UTC: container restarted, corrections from the first look

The container was restarted at 11:04 UTC. No file was lost; the measurement with the real model had not finished a task and starts again.

* CI of `a311c78` failed in one test of RC5 (`test_c27…`): the correction of a plan added an empty `covers` to every step. Now the key is only
  there if the plan names requirements. The test of RC5 was not changed.
* A program of up to about 2,500 tokens is shown completely to the author of the tests and the author of the change.
* The rules for the author of the tests say first that the change does not exist yet and that a test for something new has to fail now; the
  example name can no longer be taken over as it is.
* "still gave them places 2 and 3" is a report of the mistake, not a requirement.
* An answer that contains the same code block for a file twice, word for word, is no longer refused (seen in the RC5 run of the same task).

## 2026-12-24, 13:00 UTC: review finished and corrected

* Five separate contexts found 73 defects, 6 of them critical. All are corrected, each with a test: [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md). The most important
  ones would have made RC6 say "verified" without reason: tests whose file could not be loaded before, sentences with a condition read as explanations, "without new
  dependencies" taken for the whole requirement.
* The review of the benchmark (group C) changed how results are counted before any number was published. Two of the defects favoured RC6, two handicapped it or the
  single request. Files of results that were made before are not used.
* CI: `3065715` and `9e8f7f3` failed because a helper was collected as a test and because the page did not yet send what the server had begun to demand; corrected in `187e42d`.

## 2026-12-24, 14:10 UTC: first tasks with the coding model

Qwen3-Coder 30B-A3B (Q2_K), RC6 at `2e53ec7`, development tasks d-01, d-03, d-05 (chosen by number): none solved; 1 of 11 hidden requirements met. RC6 called none of the three finished: "failed", "failed", "partly".

* **12 of 13 refused answers were usable** and failed only because of the marks around the files (`FILE: <<<FILE path`, `<<<<<<< FILE path`, `>>>>>>>`, a code fence as the end) or because the model gave a corrected version
  of a file in the same answer. The reader understands them now (`c0d9799`), with a note next to the change. d-01 and d-03 had ended because of this.
* The model repeated a block of six lines 17 times with the server's standard settings. The server now uses the settings that the maker recommends, for every version that is compared.
* In d-05 five of the seven tests that the model wrote pass without the change, so they show nothing. RC6 says so for each of these points.
* RC5 on the development tasks was stopped after 26 minutes in its first task. The time is better used for the final comparison; the development tasks serve to find weaknesses in RC6.
* CI of `5416f4d` failed in one browser walk: tests that should be stopped were over too quickly on the slow runner. The walk got more time (`5cc495c`, all five jobs green).
* Token measurement repeated with the present version: [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md). The mean saving is 25 % and not 38 % as before the review, because the corrected reader of the task finds more points and
  two tasks now get the strategy *thorough*.

## 2026-12-24, 17:55 UTC: how good the tests of the model are; a better model

* **Tests that Qwen3-Coder (Q2_K) wrote** for 17 of the 18 development tasks, compared with the known solutions (`scripts/context_cost.py --real acceptance_author`, `c0d9799`; the 18th task was cut off by a time limit of this
  environment): 114 tests, of which 53 are right, 35 pass already without the change and so show nothing, and 26 are wrong. RC6 recognises the 35 by itself. The 26 need the person, or the later comparison with the task.
  Raw data: [results/author_tests_qwen3_coder.json](results/author_tests_qwen3_coder.json).
* Two causes were general and are corrected (`5daa9db`): 11 of the wrong tests used a normal function like a mock; the three answers for d-13 were refused because of one more spelling of the end mark.
* **Second run on d-01, d-03, d-05** (`5daa9db`): again none solved, 3 of 11 hidden requirements met, all three called "failed" by RC6. The traces show no fault of RC6 that decided a result: the model writes a correct file and replaces it in the
  same answer by a broken one, or puts `import os` into the same wrong place three times. The run was stopped after these three tasks (40 minutes each). They stay in the record.
* One weakness of RC6 in these traces: when a test that had passed fails now, the hint said only that it had passed before, although the cause was known (a missing import). The hint names a certain cause now.
* **The strong model is now gpt-oss 20B** (Apache-2.0, another family than Granite and Qwen, published by its maker in 4 bits, so nothing is lost by our own compression). The choice was made on the development tasks, before any final task was run.

## 2026-12-24, 19:10 UTC: first tasks with gpt-oss 20B, four corrections

RC6 at `91656f2`: d-01 solved and called "verified" (2 requests, 2,829 tokens, 5 minutes); d-03 and d-05 wrong and not called verified (5 of 5 and 3 of 4 hidden requirements met). Together 10 of 11 requirements, against 3 of 11 with Qwen3-Coder.
In d-03 the program is right and a test that the model wrote is wrong; in d-05 one rounding case is missing that the model's tests do not contain either. What the traces showed about RC6, all general:

* `<<<FILE_END>>>` was not understood as the end of a file, so two usable answers were refused as "not valid Python". Any line of nothing but such words and signs ends a file now.
* Usable tests without the number of their requirement were asked for again as a whole; now a short question is enough (`7c254cb`).
* The author of the change said exactly why a test was wrong, but the author of the tests was not told. The reason is passed on now, marked as a claim. Only a person can accept a changed test, as before.
* A blocker that is about the tests went straight to the person. Now the tests are compared with the task first.
* The measuring script counts results that are wrong only because of an added test. The rule for "solved" is unchanged; its description was not exact and is corrected.

## 2026-12-24, 19:45 UTC: the word FILE alone

RC6 at `bfdc816`: d-07 solved (2 requests, 9 minutes); the short question about the numbers of the requirements worked in d-09 (531 tokens instead of about 2,300). But d-09 failed because gpt-oss ended four files with the
word `FILE` without any sign, and RC6 kept the word as code. The reader understands that now, only as the last line and only where it cannot belong to the file (an `EOF` or `END` at the end of a script stays). All 28 recorded
answers with a change, from both models, were read again: every file is now valid Python.

## 2026-12-24, 20:10 UTC: d-09 and d-11 with the corrected reader

RC6 at `e6fbc04`: d-09 wrong (2 of 3 requirements; times over one hour in one of the three texts changed), d-11 wrong (3 of 4; twice as many requests to the invented service as allowed). RC6 said "partly" and "failed".

* In d-09 RC6 called one single requirement "verified" that is not met ("the texts must stay as they are, for long pieces too"): the approved tests contain no such long case in that text. This is limit 7 of [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
* In d-11 a correction used a name that does not exist. RC6 took it back, which was right, but also had the *tests* compared with the task, which cost 5,000 tokens. A wrong name inside the program is no longer a reason to doubt a test.

## 2026-12-24, 20:45 UTC: d-13 and d-15, three corrections

RC6 at `e6fbc04`: d-13 wrong (both requirements are met, but the program did that already and was changed needlessly; RC6 says "not verified"), d-15 wrong (3 of 5, says "partly", 22,496 tokens).

* **A task that is done already** (d-13): all tests written from the task passed before the change, and the author of the change was not told. Now it is told (only that they pass, not what they look at) and may answer that nothing is missing.
* **Names that nobody defines** (d-15): the change used `_tree`, which does not exist. RC6 found that only by running tests, and one of them was later dropped, so the mistake stayed in the program. A name that a change uses for the first time and that neither the file nor Python defines is now sent back once *before* anything runs; after that a person sees a warning. Nothing is executed for this. In 5,488 real files the check finds something in 47 (names that are made at run time, or old mistakes); only new ones count, so that is bearable.
* **Patches in a FILE block** (d-15): one answer contained lines with + and - instead of the complete file. They are now read as replacements, with the same exact comparison as an EDIT block.

These are corrections for general weaknesses; no text of a benchmark task is used in the application.

## 2026-12-24, 20:50 UTC: d-17, and calls that got lost

RC6 at `e6fbc04`: d-17 wrong (0 of 2, says "failed", 17,968 tokens). Two of three answers were empty although the model had written 45 and 51 tokens.

* **Cause**, found by asking the model server directly: gpt-oss asks for files in its own form. llama.cpp reads that itself and *throws it away* if the request declares no tools; the application got an empty answer. With declared
  tools the same model asked for the right file, and in a second small question it delivered a correct change.
* `native_tools` has existed since RC5 but is off by default, and nobody could see what was missing. RC6 now notices "tokens written, no text" and declares the tools to this model from then on. An explicit `native_tools: false` is respected;
  if declaring does not help, it is switched off again. Calls that a server delivers although none were declared (Ollama, other servers) are kept as well. Every call goes through the same checks as before.
* **For the comparison** both RC5 and RC6 get `native_tools: true` with this model. Otherwise a missing setting of the provider would count against RC5.
* The development results with gpt-oss so far were made without this setting. They stay recorded as what they are; the development tasks run again with it.

## 2026-12-24, 21:45 UTC: tests that never could have worked

RC6 at `24ab627` with declared tools: **d-13 solved** (2 requests, 2,408 tokens; the model says that nothing is missing). **d-17 still wrong** (0 of 2, says "failed", 16 requests, 85,260 tokens).

* **What happened in d-17.** The model now looked for files by itself, as intended. But the tests that it had written before were useless: `Tree()` without its five required values. RC6 took "fails before the change" as a good sign, and
  the model then made these values optional so that the tests would run. This is the most harmful pattern so far: broken tests steer the change.
* **Measured before correcting.** The 110 or so tests that Qwen3-Coder had written for 15 development tasks were run again without a change, in the sandbox. "Missing required arguments" inside a test: 4 of 4 tests were wrong (with gpt-oss 5 of 5).
  "Unexpected keyword argument": 6 of 6 were *right*, since a new parameter does not exist yet. So only the first kind is a reason to doubt a test, and only before the change. The same goes for setting something that cannot be set, and for
  a program that gets something of another kind than it works with (3 of 3 with gpt-oss).
* **Two causes in RC6 itself.** Lists of definitions showed only `class Tree`, without fields; they now show them. And the second look at a test did not see the files which that test imports; now it does.
* **A gap from RC5, found on the way:** `password: str = "..."` was not hidden from the model, because of the type. It is now, also in logs and in the index, and the secret scanner knows it. The repository itself has no such finding.

## 2026-12-24, 21:55 UTC: RC5 on two development tasks

With the same model and declared tools, RC5 (`fc962ef`) solved d-01 (7 requests, 18,989 tokens, 2 corrections, 17 minutes; it says "tests fail") and d-13 (2 requests, 2,800 tokens). RC6 solved both as well: d-01 at `91656f2`, still without declared
tools (2 requests, 2,829 tokens, 5 minutes, says "verified"), d-13 at `24ab627` (2 requests, 2,408 tokens). So far no difference in what is solved, only in the effort and in what is said about it. Two tasks prove nothing; this was a test of the setup.

## 2026-12-24, 22:25 UTC: the way from a failing test to the cause

RC6 at `48e7730`: d-17 wrong for the third time (0 of 2, says "failed", 11 requests, 61,878 tokens). This time its tests were sound; it never saw the file with the mistake.

* **What happened.** The task names a failing test. The mistake is four calls behind it, in a file that shares no word with the task. RC6 showed ten files that share words, and not that one. The model then asked ten times: the same
  definition three times, the same search twice. The tenth answer was a change, but an unusable one, and the step ended.
* **Corrected.** (1) If the task is about a test that fails, RC6 follows the calls of this test through the code (read, not executed) and shows the *definitions* on this way instead of files with similar words. In d-17 the file with the
  cause is now in the first request, which is shorter as well (3,767 instead of 4,515 tokens, estimated). (2) The same question is answered once; after that the model hears that the answer is above. (3) A search for `def name` shows
  the definition, not only its line. (4) Before the last two answers of a step the model hears that it has to send the change now.
* **Cost with the perfect stand-in**, 18 development tasks: mean 4,284 tokens for each task (4,290 before), median 3,104 (unchanged). Estimated tokens, no real model.
* Whether a real model solves d-17 with it is measured next. The correction is general; no text of the task is used in the application.
* **Checked in large projects** (generated, 12 tests each whose way is known): with 2,000 files the way broke off in 8 of 12 cases, since many functions have the same name and the search stopped after 40 of them. Corrected: 12 of 12
  at 100, 500 and 2,000 files, about 0.2 ms for each. GitHub Actions for the version before this correction (`d674835`): all five jobs passed.

## 2026-12-24, 22:50 UTC: tests that stay wrong are left out, if a person agrees

RC6 at `48e7730`: d-15 wrong (2 of 5, says "failed", 11 requests, 48,928 tokens, 2 corrections, 35 minutes).

* **What happened.** Two tests passed the text "Tilia" where the program works with an object. RC6 noticed that before the change and asked once more; the model kept both tests. Then both corrections went into making the program accept a text.
  The five other tests were fine, and the first change passed them.
* **Corrected: such a test no longer steers the change.** If it has the same fault after the second look, the person is asked to leave it out. The requirement then stays unproven, so nothing is called verified without reason. The person
  can refuse. If the task itself names the missing value or the kind of thing, nothing is left out.
* **Corrected: replacements that were not read.** Three of the model's answers contained the right replacements *and* a fragment as "complete text". RC6 read only the fragment and refused the answer. It now uses the replacements if the
  fragment is much shorter than the file.
* **Found on the way:** in a project without any test, "no test was found" was shown as "something does not work", and the agent tried to correct it. It now says that nothing was tested. If tests existed before and are gone, that is still a failure.
* What this changes with a real model is not measured yet. Only one test of this kind was kept so far, so this is a decision by reason, not by numbers.

## 2026-12-24, 23:30 UTC: one function instead of the complete file

RC6 at `45b1070`, d-17: the file with the mistake is now in the first request. The model still wrote a special rule for December in another file, so it treated the symptom. That is its own decision; nothing in the application hides the cause any more.

* **Seen again and again:** as "complete file" the model sends only the function that it changed, sometimes with `-` and `+` in front of lines. That was refused each time, for a request of about 5,000 tokens.
* **Corrected.** If such an answer cannot be a complete file, because it uses names that only the rest of the file brings, exactly these definitions are replaced and the rest stays. The person sees a remark. Whatever is not clear is sent back as before:
  something new in it, a decorator that is missing, a name that exists twice, or a function that could stand alone.
* **Checked with all 58 recorded answers** of the development runs that contain a change (against the original project): 44 instead of 42 can be used, none got worse. A small gain.
* GitHub Actions for `3843852`: all five jobs passed. Locally 691 tests of the agent passed.
* **Now the version gets frozen.** What the development tasks still show are decisions of the model.

## 2026-12-25, 00:00 UTC: complete tests and measurements, version frozen for the final comparison

* **Complete tests of `6426e6b`, on this machine:** Python 3.11, 3.12 and 3.13 each 2,224 passed, 9 skipped (they need a provider or a model that is not here), 2 expected failures (known gaps of RC5). Docker sandbox: 18 passed. Browser: all five walks passed.
  GitHub Actions: all five jobs passed.
* **Speed and memory against RC5**, three rounds, alternately: start, memory, search and chat are the same within the usual spread. A server without work needs 82 instead of 81 MB. Raw data: [results/performance.json](results/performance.json).
* **Found by it and corrected:** checking a change to a file of 5,000 lines took about 178 ms instead of 48 ms, because the whole syntax tree was walked to look for `import *`, and the old version was searched
  for unknown names even if the new one has none. Now 123 ms (median of three rounds, old and corrected alternately); the rest is what the new checks cost.
* **From RC5 to RC6:** RC5 itself wrote a backup with 200 runs; RC6 verified, restored, migrated (0.1 s) and started it. RC5 refuses a database of RC6 with a clear message.
* **Frozen.** From here on, no change to the agent until the comparison on the held-out tasks is finished. Even numbers first, for each task RC5, RC6 and the single request, in changing order, answers unseen until the end.

## 2026-12-25, 02:50 UTC: the comparison can be continued elsewhere

* 7 of 51 runs are finished after 2 hours 40 minutes, no errors. Large tasks take up to 55 minutes for one variant, so the whole takes longer than the 10 to 13 hours that were expected.
* The script that runs it is now part of the repository, [`scripts/coding_compare.sh`](../../scripts/coding_compare.sh), and the unseen results so far are saved in `results/coding/heldout-running/`. [HANDOFF.md](HANDOFF.md) says how to go on in a new container.

## 2026-12-25, 09:25 UTC: how the result is judged, fixed before looking

34 of 51 runs are finished, none was opened. [CODING_EVALUATION.md](CODING_EVALUATION.md#how-the-result-is-judged) now says which numbers count, when RC6 may be called better, and what favours it in this comparison.

## 2026-12-25, 10:50 UTC: container restarted, comparison continued

* **The container was restarted at about 10:40 UTC.** All 36 finished runs (12 complete tasks) were on the disk. The run that was going on, h-26 with RC5, was cut off without a result and started again from the beginning, with the same
  settings and the same model server. No other run was repeated.
* **Found on the way and corrected:** every start of the server left two empty folders of the Git service in the temporary directory; RC5 does that too. They now go when the server ends. Checked with a real server and both ways to
  stop it, and with a new test. This is outside the agent; the comparison goes on with the frozen version `6ab5415`.

## 2026-12-25, 18:35 UTC: the comparison is finished, and RC6 is not better

All 51 runs are there, none ended with an error of the program. Opened for the first time at 18:24 UTC and judged by the rules that were fixed at 09:20 UTC.

* **Solved:** RC5 5 of 17, RC6 3, single request 3. RC6 against RC5: 1 more, 3 fewer, p = 0.62. No difference shown.
* **Requirements met:** 55, 57 and 55 of 88. In three tasks RC6 met every requirement and still counts as wrong, because a test that it added fails.
* **Wrong claims:** 3 of 7 results of RC5 and 4 of 7 of RC6 that say "the tests pass" are wrong. The only result that RC6 called "verified" is wrong (h-10). Of 36 single "verified" points that can be checked, 9 are not met.
* **Input tokens:** 87 % of RC5 (73 to 106 %). The goal of 30 % fewer is missed.
* **Next:** find the causes in these 17 runs, correct what is general, and measure the corrected version on the 17 odd tasks, which nobody has seen. RC5 and the single request start there now, without showing results.

## 2026-12-25, 19:48 UTC: why RC6 was not better, and what follows

The 17 opened runs were replayed: every version of the program that a run had in between was judged with the hidden tests, without a model.

* **The first change of RC6 was right in 6 of 17 tasks, the final result in 3.** In h-02, h-04, h-08 and h-26 a right program was already there; tests written from the task then failed, stayed in the project, or led to
  corrections that made it worse. Only in h-16 did a correction turn a wrong program into a right one.
* **44 of the 55 tests from the task that failed right after the change were wrong themselves** (checked with the prepared solutions). RC6 took the test's side.
* **RC5 has the same weakness** with the tests that it writes afterwards (h-34 and h-26 were right before its last step). Corrections because of failing tests *of the project* helped it: h-20 from 1 to 5 of 6 requirements, h-28 from 0 to 6 of 7.
* In h-10 the author of the tests said twice that the task lacks detail. RC6 took that for a wrong format and asked until a value was invented, which it later called "verified".

**Changed for general reasons, not for single tasks:**

1. A failing test from the task may steer a correction only if its expectation is confirmed: the model works out the value once more without seeing expectation or result, and the application compares (`arbiter.py`).
   Asked "who is wrong?", the same model blamed the program even against its own calculation. Tried on 67 recorded failures: 15 of 16 right tests confirmed, 27 of 51 wrong ones recognised.
2. A correction that breaks a test of the project, or gets no further with tests from the task, is taken back; then a person is asked about the tests.
3. A model that says that something is missing in the task leads to a question to the person.

The 17 even tasks are now known and no longer count as unseen. The corrected version will be measured on the 17 odd ones. RC5 and the single request run on them already; 2 tasks are finished, unseen. One run (h-05, RC5) was stopped
by me after a minute and starts again from the beginning.

## 2026-12-25, 21:20 UTC: the correction had faults itself and was written anew

* **A sixth reviewer context read only the correction `0105963` and tried to break it: 19 findings, 3 of them critical.** After one corrected value every test of the file counted as confirmed; a right correction was
  taken back when the test failed at its next line; a requirement stayed "verified" although its failing test had been left out. All in [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md), section F.
* **Common cause:** the answer of the model was about one assertion, but it was stored for the whole test. Now every answer belongs to one assertion with one set of data. The question is really blind (names of tests and
  cases, constants, rows, `assertEqual`, helper functions), an answer that cannot be read says nothing about the test, and tests that a person wrote, edited or kept are marked as such instead of being recognised by their name.
* **Found while repeating the reviewer's scenarios:** a test that was left out counted as "missing" if one of its cases had passed before the change. Corrected.
* The trial on known tasks had started with the faulty version; it was stopped after one task (h-02), and that result is not used.
* **Complete tests on this machine:** Python 3.11 and 3.12 each 2,289 passed, 9 skipped, 2 expected failures. Python 3.13: the same, but one test failed first, the secret scanner, because it took `n@pytest` in the text of a new test for
  an email address; the text was changed and the test passes. Docker sandbox 18 passed. Browser: four walks passed at once, the fifth after its expected sentence was adapted to the new wording.
* Run next to the model server, some tests fail at their time limits: the model takes all four processors. The numbers above were measured while it was paused.

## 2026-12-25, 22:12 UTC: second look at the correction

* The reviewer repeated its scenarios with `af45c1e`: the 19 faults are gone. **It found 13 more in ordinary situations, 3 of them critical:** a loop whose failing pass the output does not name was confirmed as a whole; after an
  answer that could not be read, the old question confirmed a wrong test; a person who said that their own test is wrong achieved nothing. All corrected with tests: [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md), F-17 to F-29.
* **New rules:** each pass of a loop is a question of its own; an unreadable answer is asked for once more and then stays open; a test that nobody could confirm never makes a requirement "verified", even if it passes later; if a test
  has confirmed and doubtful cases, the program is corrected for the confirmed ones before you are asked about the rest.
* A mistake of mine on the way: a new helper had the name of an existing one, so a run without usable tests asked the model again until its limit. The existing tests noticed it at once.
* **Complete tests on this machine:** Python 3.11 2,312 and Python 3.12 2,313 passed (one test was added in between), each with 9 skipped and 2 expected failures. Python 3.13: 2,311 passed, 1 failed because it expected an old, misleading
  name of a state; it was adapted and passes. Docker sandbox 18 passed, all five browser walks passed.

## 2026-12-25, 23:02 UTC: the question measured again; a restart

* **The blind question with the final rules, on recorded failures of known tasks:** 15 of 16 right tests confirmed, 37 of 54 wrong ones recognised, 5 could not be asked about. The same model answers differently from time to time (with the
  version before, 29 of 42 wrong tests of the held-out part, now 25 of 41), so a difference of a few cases says nothing. All answers: `results/coding/blind-question.json`.
* The container was restarted at 22:20 UTC. No file was lost; Docker and the model server had to be started again. RC5's run of h-09 had been paused by my test runs, so its time was worthless: it was stopped unseen and will be repeated from the beginning.
* The unseen results of the second comparison are saved in the repository from now on (`results/coding/heldout2-running/`), so a lost container costs one run at most.

## 2026-12-26, 00:13 UTC: trial of the corrected version, freeze

* **`8ccd7bd` was tried with gpt-oss 20B on two known tasks, and both were solved** (h-02 in 6 minutes, h-26 in 64). The first comparison had counted both as wrong for RC6 because wrong tests from the task stayed in the project.
  RC5 had solved both as well. Raw data: `results/coding/trial-gptoss-rc6.jsonl`; this is no evidence for the comparison.
* **h-02:** the blind question gave the value of the program instead of the one in the test; the test was corrected with the approval of the simulated person. RC6 says "partly verified", because it takes a sentence of the introduction for a requirement.
* **h-26:** the model wrote seven tests that hand the program a wrong kind of object. No blind value helps there: "should this work?" was answered with yes, and two corrections tried to make the program accept such objects. They broke tests of the
  project and were taken back, the tests were left out, and the first change, which was right, stayed. RC6 says "not verified". That is honest, but it cost most of the 64 minutes and 85,562 input tokens (RC5: 69,355). Now in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), number 5.
* **No change after the trial. `8ccd7bd` is the frozen version.** The second comparison runs task by task with all three variants, so that an early end leaves complete pairs. The order was changed before any new run was finished; RC5's run of h-09 had just begun and
  was stopped unseen.

## 2026-12-26, 15:07 UTC: the second comparison is finished

* **RC6 solved 8 of 17, RC5 2, the single request 4.** RC6 against RC5: seven more, one fewer, p = 0.07; by the rule written before that is no proof. Requirements met 58, 43 and 40 of 85. Input tokens 75 % of RC5 (58 to 94 %); without the declarations of tools, which
  are shorter in RC6, 79 to 81 % (61 to 103 %). The goal of 30 % fewer was missed.
* **Wrong claims are not fewer:** 6 of 13 results with passing tests are wrong, for RC5 4 of 5.
* **Every recorded version of the programs was judged again with the hidden tests:** RC6 kept all 8 right results; RC5 had a right program in 6 tasks and spoiled 4 of them. The correction of the last days does what it was made for. The model's own tests are as bad as before
  (47 of 69 failing ones were wrong themselves).
* RC5 did worse than in the first round (2 against 5), with the same program: 17 tasks give uncertain numbers.
* The files are now called `results/coding/heldout2-gptoss-*`; they are the unseen files of `heldout2-running/`, unchanged. RC6 itself was not changed after they were opened.
* The free time of the machine is used for the open question whether more effort helps: the same 17 tasks with *quick* and *thorough*. How these results are read was written down before.

## 2026-12-26, 15:58 UTC: final tests, and the blind question on new tasks

* **Complete tests of the final code, on this machine, with the model paused:** Python 3.11, 3.12 and 3.13 each 2,313 passed, 9 skipped, 2 expected failures. Docker sandbox 18 passed, all five browser walks passed. Lint, notebooks, secret scan and the 66 benchmark tasks
  are clean. GitHub Actions passed for `1c79d3d`.
* **The blind question is worse on new tasks than on the known ones:** it confirmed 19 of 21 right tests, but also 17 of 40 wrong ones (known tasks: 17 of 54). At the first try my script had not found the tests that RC6 had renamed; that was corrected before the numbers were read.
* The runs with *quick* and *thorough* go on; 2 of 34 are finished, unseen.

## 2026-12-27, 04:20 UTC: more effort does not help measurably

* **All 34 runs with fixed strategies are finished and read by the rules written before.** Solved: *quick* 7, automatic 8, *thorough* 7 of 17. Requirements met: 49, 58, 59 of 85. Input tokens: 34 %, 100 %, 141 %. Only the differences in tokens and time are proven.
* **An uncomfortable result for RC6:** without tests from the task, *quick* solved about as many tasks. The tests give evidence for single requirements; that they make programs better is not shown. The default was not changed, because these tasks are known now and the
  result is not proven. It is a question for new tasks.
* Three tasks ran twice with exactly the same settings; one of them was wrong once and solved once. That is how much a single run is worth.
* The container was restarted at 03:36 UTC, during the last run (h-33, *thorough*). The other 33 runs were not touched; this one was repeated from the beginning. While looking for its state I saw that h-27 and h-31 were "wrong", before the last run was finished.
* RC6 itself was not changed; `8ccd7bd` stays the measured version.
