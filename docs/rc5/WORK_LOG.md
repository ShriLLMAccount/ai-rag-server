# RC5 work log

Newest entry last. Times are left out on purpose; the order and the commits matter.

## 1. Baseline

**What was checked.** RC1 to RC4 branches and `main` are at the commits named in the assignment. The RC5 branch starts at the
exact RC4 commit. GitHub Actions for RC4 (`fc3209a`): both runs successful, all five jobs. Draft pull request 4 is open and was
not touched.

**RC4 test suite in a new development container** (4 virtual CPUs, Python 3.13, Docker 29):

| Part | Result |
|---|---|
| unit | 786 passed, 2 failed, 1 skipped (needs a model file), 2 expected failures |
| integration | 439 passed; the two Docker modules were run separately: 15 passed |
| security | 135 passed |
| browser | 2 passed |

**The two failures are real, not noise.** `test_hostile_text_is_checked_in_bounded_time` measures CPU time, so a busy machine
does not explain them, and they fail alone on an idle machine too (4.8 s and 6.7 s against a limit of 4 s). They pass in
GitHub Actions because that CPU is faster. The cause is in `grounding/quantities.py`: for each of 20,000 numbers the rest of the
text is copied, and several patterns search text that contains no letters. To be fixed in milestone 4, not by raising the limit.

**Decision.** Architecture as in [ARCHITECTURE.md](ARCHITECTURE.md). Order of work: a thin but complete vertical path first
(specification to approved patch), then breadth.

## 2. The agent core, without an interface

**What.** `backend/airag/agent/`: states, specification reader, answer protocol, change checks, test verdicts, scratch copies,
repository map, context builder, budgets, project memory, engine, service, report. Migration `0006`. Existing code was extended in
four places: `PatchService` (edit blocks, `current_text`), `safefs.copy_files`, `ProviderRegistry.complete` (reports why an answer
ended), and all queries that list projects (scratch copies are never shown).

**Why this way.** See `ARCHITECTURE.md`. Everything a run knows is in SQLite, every approval names a digest of what was shown.

**Tests** (development container, scripted models, a local stand-in for the sandbox; no inference): 62 unit and 62 integration tests.
The integration tests include a killed process at each point where something is half done: while a person is needed, during a request
(local and remote), during a test run, before a command was started, while a change is applied to the copy and to the project.

**Found by these tests and corrected.** A test-output pattern with quadratic cost; a state change READY → COMPLETED that nothing used
and that would have allowed a run to finish without a decision; a command that was written down but not started blocked the run after a
restart.

**Existing tests.** Integration 392 + 109, security 135, unit 837 passed; the 14 "hostile text" tests of the RC4 grounding code were
left out here (two of them fail on this machine at RC4 as well, see entry 1; planned for milestone 4).

**Next.** Routes, the browser interface, and one complete run in a browser with the Docker sandbox.

## 3. API and browser workflow

**What.** `api/routes_agent.py` (runs, decisions, repository map, text search, project memory). A new area "Agent" in the browser:
dashboard, form with specification import, one page per run, project memory. In the code workspace: several open files, an agent tab
beside the editor, differences in the middle, an output area below, find a file (Ctrl+P), exact text search, light and dark theme.

**Choices.** The page asks for the state every 1.2 seconds while the agent works; a run does not depend on an open page. Accepting a
change and running its tests is one click whose button says both; there is no way to approve in advance. The request body of a new run
refuses unknown fields, so an "auto approve" option cannot be added by accident.

**Tests.** API 6, authorisation matrix extended to every new route, upgrade of an RC4 database, Docker sandbox 3 (a real container ran the
project's tests), browser: a complete task with a wrong first change, failing tests and a correction; the two older browser walks.
Complete suite on Python 3.13 in the development container: only the two known "hostile text" tests fail (entry 1).

**Next.** Review by several models, batch notebooks, native tool calls, evaluation of the repository map.

**Afterwards.** GitHub Actions failed for this commit in the job with the Docker sandbox: files that the tests create in the test copy
belong to the container's user, and a runner that is not root could not delete them. Now rights are repaired where possible, and otherwise
the next execution gets a new test copy. Reproduced here as an ordinary user before and after the correction.

## 4. Review, notebooks, native tool calls, ranking of files

**Review** (`agent/review.py`). The finished change goes through the existing orchestrator with a workflow written for this run. Reviewers
answer independently first; a second stage in which they judge each other exists only if two different models take part. The application
looks up every quoted line in the files: findings without such evidence are listed as unproven. The same model twice is reported as one
opinion. An absent or slow reviewer ends as "not reviewed by ..." and never blocks the run. Selected findings can be sent back as work.

**Notebooks.** A run can use the provider for manual batch files: the step waits, the page offers the job file and takes the result file.

**Native tool calls.** The model's structured tool calls are read if an OpenAI-compatible provider is configured with `native_tools: true`.
Off by default, because servers differ and the text form works with all of them.

**Ranking of files** (`scripts/eval_repomap.py`, results in `results/repomap*.json`). 36 questions "where would this change be made?": 24 about
this repository at RC4 (12 for development, 12 held out) and 12 about an unrelated library, written before the ranking was run on it.
Share of questions whose wanted file is among the first 1 / 3 / 5 / 10:

| | this repository, development | this repository, held out | other library |
|---|---|---|---|
| RC4 search | .33 / .50 / .67 / .67 | .17 / .42 / .58 / .92 | .67 / .83 / .92 / .92 |
| map, first version | .17 / .50 / .58 / .67 | .17 / .42 / .42 / .50 | not run |
| map, final | .50 / .75 / .75 / .92 | .50 / .75 / .83 / .83 | .67 / 1.0 / 1.0 / 1.0 |

**Read this with care.** The held-out questions about this repository had been looked at before the ranking was changed, so only the last column was
blind, and one further change followed after it (prompted by a unit test, not by these questions). With 12 questions, one is worth 8 points.

**Memory.** The test command that worked is remembered as a verified fact, tied to the hash of the file that configures the tests. When that
file changes, the fact is marked as outdated and no longer suggested.

## 5. Open points of RC4

**Cost of hostile text** (entry 1). Patterns now match at a position instead of on a copy of the rest, and text without letters is not searched
for words. Worst case here 1.4 to 2.1 s instead of 3.4 to 6.7 s; the limit of 4 s is unchanged. All 79,317 values read from 29,964 texts are the
same as with RC4.

**The two expected failures.** Both had general causes, and are now ordinary tests:

* *An amount given by another one* ("members pay 60 euros, students half of that"). Such an amount is now a value of its own with its own part of the
  sentence. The 60 euros no longer reach the students, and a statement about students is contradicted by it.
* *A numbered thing written small* ("Plot 7 is free; plot 12 is not"). If a noun names numbered things with a capital, it does so without as well.

27 statements about 8 other documents were written before the correction (wrong ones shown: 4 of 11 before, 0 after), 27 about 6 more after it (9 of 12 before, 3 on
the first run, 1 now). Two of these remain as expected failures. On 663 quotes and distractors of RC4's three evaluation sets, no verdict changed.

**Strict mode** is called experimental where it is chosen, above the conversation, and next to each answer.

**Search.** RC4 looks up each word in up to five forms, and the ranking function visits every form for every match, also forms that no document contains.
Those are now left out before ranking. **Indexing.** Five hand-overs to a worker thread per document became two, and the vectors are normalised by NumPy.
1,239 searches (keyword, vector, both) over all evaluation collections give exactly the same passages and scores. Figures: PERFORMANCE_RESULTS.md.

**Documents.** The RC4 documents said that the pull request was not open. They now carry a dated note with that and the owner's decisions.

**Next.** Milestone 5: the coding benchmark.

## 6. Coding benchmark, first part; failures around a run

**Benchmark** (`scripts/coding_eval.py`, `tests/fixtures/coding_eval/`). 42 invented tasks (18 development, 24 held out and frozen by a hash before any model saw
one). Each has acceptance tests that the agent never gets. The runner uses the application itself and approves everything, which is why it exists only as a
script for temporary projects. A server that returns the prepared solutions, and one that makes a mistake first, were used to test the runner itself.
That showed at once that several applications on one Docker engine remove each other's sandbox containers at start (a known design: one engine, one
application); the runner switches that clean-up off.

**Failures.** New tests in `test_agent_faults.py`: broken connection in the middle of an answer, a database that refuses to write once or for longer, a worker that
disappears before and after its first words, a sandbox that is gone, a working copy altered from outside, the same task sent twice. Three corrections came from them:

* A remote request that broke off after its first words was sent again by itself, although the same case after a restart waits for a person. Now both wait.
* If not even the stop of a run could be stored (full disk), the run would have started again at once, without end. It now rests for 30 seconds.
* A form that was sent twice because the first answer got lost created two runs. The form now carries a key.

**Speed.** `scripts/bench_agent.py` measures what the agent costs without a model. Two quick finds: counting the changed lines of a small edit in a file of 5,000
lines took over a second (now the equal beginning and end are skipped), and ranking compiled a pattern for every file.

**Documents.** AGENT_STATE_MACHINE, TOOL_INTERFACE, APPROVAL_MODEL, PROJECT_MEMORY.

**First contact with a real model** (Granite 4.1 3B, two development tasks). Both first steps were right and passed; both runs then failed in a second step, "add tests".
The causes were in the requests, not only in the model:

* Neighbouring files were shown as an outline (`2: def delay(…)`) that looks like a file. The model copied it as one. Small neighbours are now shown completely, outlines are
  a list, and a step names its files.
* The model ended a file with `DATA>>>`, the mark with which files are *shown*. It is now accepted as an end.
* It repeated its own unusable answer. The third attempt now starts without the first two, with the reasons only.

Looking at these runs also uncovered a defect: *leave this step out* kept changes of that step that had been accepted before its tests failed. They are now taken back.

**Next.** Results with real models; engineering review of the whole difference to RC4.

## 7. Engineering review and corrections

**What.** Three reviewer agents with separate contexts and clones read the complete difference between RC4 and `cccbcec` and tried to break it. They reported 64 findings (6 high,
25 medium, 33 low); all were confirmed. The author did not write any of them down before, which says something about the value of a second look: "verified" could be
shown although a test failed, a cancelled run could keep the server from starting, and a long specification could be missing from every request without a word.

**How they were corrected.** Not one by one where several had one cause:

* Evidence now belongs to a fingerprint of the whole working copy (A-2, B-2, B-3, part of B-9).
* A decision is stored in one transaction, and what has to be done next stays stored until the change of state that uses it (B-1, B-5, B-11, A-12).
* Text is cleaned as a whole file before a part of it is taken (A-6, A-7, A-11).
* The specification is a required part of a request with a shorter version, not an optional one (C-1).
* Every pattern over untrusted text was measured with about 70 repeated units and rewritten if its time grew faster than the text (A-1).

**What the corrections broke.** Test commands were rewritten into a form that names every test, also after a person had approved another form. CI's browser test failed on it. Now a
command stays as it was written, and the page offers the longer form (`68bc363`).

**Tests.** About 170 new ones, most of which fail on the version that was reviewed, and a second walk through the interface in a browser. Table: [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md).
Defects that also exist in RC4 are tested without the agent (`tests/integration/test_rc5_older_defects.py`); `scripts/failfirst_rc5.sh` shows that they fail there.

**Outstanding.** Benchmark with real models on the corrected code; performance on an idle machine; release documents.

## 8. A job of CI that never ended; what the development tasks show

**CI.** The job for Python 3.11 ran into its limit of 20 minutes without a word, one commit after it had passed in 4. Repeating the tests here with a dump of all stacks showed
a loop that was cancelled and went on. `asyncio.wait_for` of Python before 3.12 loses a cancellation if what it waits for ends in the same moment. The loop of the agent and
that of the reviews (the code is that of RC1; shown for RC3 and RC4) could therefore keep the server from shutting down on Python 3.11. All uses now go through `airag/aio.py`, which works as in 3.12. A test that
stands still for four minutes now prints where.

**Development tasks, corrected code, first half** (Granite 4.1 3B). Three causes that are not only the model's:

* A plan without tests: the change is wrong, all tests pass, and the result is shown as verified. Now the application adds a step that writes tests, if the plan of a model has none. It can be removed.
* A right test in the second step found a mistake of the first one, but the correction was only offered the test. Now it also gets the code that this run changed and the test uses.
* "There is nothing to do" was accepted while the tests that the task was about failed. Now the model is shown these tests once.

Tests that nobody asked for are now counted on their own in the benchmark, not as unnecessary changes (decided before any held-out result was seen).

A second correction is asked for with a higher temperature: with the same request the model gave the same answer.

**Second half of the development tasks**, with these corrections in place. Four more:

* The model wrote a file anew and forgot a function that other files import. It was refused, repeated the same, and the person (here the script) let it pass. The corrections then failed, because
  the file as it was no longer showed what was missing. Now the refusal and the warning say who still uses the function, and a correction shows its original text.
* The plan said "update `csvio.dumps`" but did not list the file, so the request for this step told the model to leave it alone. Now such a file is added to the plan before the person sees it.
* The model said that it had updated `csvio.dumps`, and the change did not contain it. This can be checked without a model: a function that the summary calls changed is compared. It is sent back once; after that, the person sees a warning.
* "Added a test" was reported for a step for tests, without a test. That is now questioned once, as "nothing to do" is while tests fail.

Mistakes that stay the model's: a condition that it calls corrected and did not touch, with a test beside the point; an address that matches too much.

**What "verified" was worth.** In the development tasks the application said "verified" for 17 results, and 9 of them were wrong: the tests that a small model writes do not look at what it misunderstood.
The word promised too much. The page and the report now say "tests passed on exactly this content", and what this shows: tests that failed before pass now; tests are new and come from the same
model; or no test looks at anything new, so only that nothing else broke. (`verified` stays the name of the field in the API.)

**Is a plan worth it?** With Granite 4.1 3B the agent solved 8 of 18 development tasks and one single request with all files solved 7. The plan costs requests and loses details of the task on the way.
So the one-step plan that the page already offered for small tasks also gets a step for tests, and is measured as a third variant (`coding_eval.py run --one-step`).

**Right answers, wrong marks.** A repeated task failed five times in a row with a correct file, because the model ended it with `DATA>>}>` instead of `FILE>>>`. All 200 recorded answers of the
development tasks were read again: 23 were unusable, 17 of them only because of the marks at the start or end of a file. Three more spellings are understood now; 194 are usable, and none that was
usable before is read differently, except that a second file which had been ignored without a word is no longer lost. The comparison with a single request uses the same code.

**Memory of llama.cpp.** After four hours the model server had grown to 13 GB and generated a quarter slower: it keeps old prompts, up to 8 GB by default. `--cache-ram 256` prevents it. This is
now in the user guide, because it would hurt on a computer with 16 GB.

**A right test, corrected twice.** In one task the model's test was right and its code wrong, and both corrections changed only the test, although the request had named the code as well. If a correction
changed only tests and they still fail, the next one says so and names the files to look at.

## 9. Held-out tasks

**Decision before the run**, from development tasks only: the planned mode, unchanged defaults, commit `24faa29`, one run. The scripted perfect model solved 18 of 18 with it. Nothing in the program was
changed because of a held-out result.

**The run.** Granite 4.1 3B, all 24 tasks, agent and single request. It took more than four hours. A time limit of the development environment stopped it twice between tasks; the task that was running began
anew, before its result was known. The machine was sometimes a third slower than at the start, although nothing else ran on it. So requests and tokens are the numbers to compare, not minutes.

**A setting without effect.** The benchmark gave the model's context as `context_window`, and so did the user guide. The name is `context_length`; the other one was ignored without a word, and the default (8,192)
applied, which was the intended size. The largest request had 3,092 tokens, so no result depends on it. A second setting in the wrong place cost a start with another model.
*Diagnose* now names settings of a model that nothing reads.

**Result with Granite.** 10 of 24 solved, 7 with one request; the agent broke none of the tests that had passed before, one request did in 6 tasks. At first the table said "1 against 8": it counted tests that had failed before
the change as well. 11 of 21 results with passed tests were wrong, and in 9 of them the missed point stood in the task. [CODING_EVALUATION.md](CODING_EVALUATION.md) has the tables and what follows from them.

**Other models.** Qwen3.5 4B and LFM2.5 8B-A1B as one request and as agent on every third task. The rule was fixed when 11 results of the single request to Qwen were known. The run of LFM2.5
was to end at a time limit, and was then completed after three good results, so that the set is not a selection. One request to Qwen solved so few tasks that a fault of the benchmark was
suspected; the answers were read, and they were formally right and half finished. LFM2.5 lost 28 of 65 answers because it was still thinking when the limit was reached; a run that stops for this reason now names the
limit that helps.

**Why the program was not changed again.** The clearest lesson (check that every acceptance criterion has a test) comes from held-out tasks. Building it now would mean that the published numbers describe another program, and
measuring it on the same tasks would be worthless. It is the first priority for RC6, together with new held-out tasks.
