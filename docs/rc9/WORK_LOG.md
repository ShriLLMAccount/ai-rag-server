# RC9 work log

Newest entry last. What was tried and measured, where, and what it showed.

## 2026-12-29 — audit and baseline

The RC8 commit was checked out on the assigned branch and its whole suite run ([BASELINE_AUDIT.md](BASELINE_AUDIT.md)): one failure, a test that depends on the speed of the machine.
OpenRouter's public documentation was read again for prices, limits in the request, the cost of cancelled answers and the question for the cost of an answer. No request to its API was made.

## 2026-12-29 — step 1: costs and connections

* Migration 10: `provider_requests` (a record per request, written before it leaves) and `provider_lists` (the last list of models, so that no question is needed after a restart).
* `providers/costs.py`: records, budgets, reasons to stop. `core/connections.py`: three modes, asked where a request leaves.
* A cloud provider needs a decision about costs, and a key or the confirmation that it needs none.
* `tests/netguard`: no test reaches a real service, and one that tries fails.
* While the tests were written: a service on the Internet that is declared as "another computer of mine" would have escaped both rules. Known services are refused there now, and offline mode looks at the address.

**Shown on the RC8 commit** (the same situations, written for its interface; run in a copy of that commit and not kept, because the new tests need the new parts):

| Situation, with `free_only` where it applies | RC8 | RC9 |
|---|---|---|
| Five requests at once, the first one turns out to cost something | 5 leave | 1 leaves |
| Six answers in a row are cancelled | 6 leave, nothing noted | 3 leave, then it stops |
| The price rises 61 seconds after the list was read | the request leaves | refused |
| A cloud entry about which nobody decided anything | the request leaves | refused |
| An enabled entry without a key | asked for its list by itself | never contacted |

**Whole suite** (development container, Python 3.13): 3,123 passed, 16 skipped, 2 expected failures. Browser walks: 7 passed; one first failed because the new part of the provider form was too wide for the smallest phone, which was corrected.
The setup of 6 older test files now says that their cloud provider may cost money and needs no key; no assertion was changed.

## 2026-12-29 — steps 2 and 3: conversations, project memory in conversations

* Migration 11: pinned and copied conversations, messages that were replaced (kept, not deleted), summaries.
* What an answer is based on is derived from what was stored with it (`core/basis.py`); changed questions, versions, copies, moves (`core/conversations.py`).
* The project memory of the agent is used in conversations; no second store.
* CI of the first checkpoint: 5 of 7 jobs passed. Both installation jobs failed at one of 92 checks of the migration drill: the new table `provider_lists`
  is filled at the first start. It is a cache, so the drill now expects that. RC8 was added to the versions from which the drills upgrade.
* Two findings of the full run: a class name in the new view of the model's room was also the name of the evidence panel (caught by the RC4 browser walk);
  and `test_a_trial_that_is_ended_from_outside…[SIGINT]` waits forever if the test run itself was started with Ctrl+C ignored, as shells do for background jobs.
  The test now sets the normal behaviour for the program that it starts.

**Whole suite** (development container, Python 3.13): 3,172 passed, 1 failed (the second finding; passes now), 16 skipped, 2 expected failures. Browser walks: 8 passed after the first finding was corrected.

## 2026-12-29 — step 4: workspace

* The present editor was improved instead of adding a large one; the reasons are in [DEVELOPMENT_WORKSPACE.md](DEVELOPMENT_WORKSPACE.md).
* On the server: read-only projects, accepting some files of a patch, deletions that can be brought back, what a commit changed, questions about files and lines.
* CI of the second checkpoint: both installation jobs failed again, now at the first request of the drill for RC8: since RC8 only this computer itself may be called "local", and the drill
  registered its model server as local. The drill tries the older word first now. Run here with images built from the commit and from RC8: **92 of 92 checks passed**
  (images on `python:3.12` instead of the slim image with `git`, because the Debian mirror cannot be reached from the development container).
* Found with the browser: a dialog that asks for a name ignored Enter; "null" was shown in a patch without a note; approving a patch with a single file was not possible for a moment (never committed);
  the Git status was asked for projects without a repository; on a phone the editor and the side panel lay over each other.

**Whole suite of step 4** (commit `d526f84`, development container, Python 3.13): 3,184 passed, 16 skipped, 2 expected failures. Browser walks: 9 passed.

## 2026-12-29 — step 5: files

* `retrieval/office.py`: DOCX with structure, XLSX, PPTX, notebooks, with the standard library only. Tables name their columns in every passage.
* PDF and Office files are read in a limited process of their own (about 70 ms for a small file).
* A page for documents, new versions, duplicates, progress, stopping. Migration 12 marks only the documents that are read better now, so that an upgrade does not read (or embed) everything again.
* Photos are sent to models without place, time and device.
* The new browser walk found a race: a file that takes the place of another one while the index runs ended the run with an error of the database. The page did not wait for the
  answer, and the server did not expect it. Both corrected, with a test for the server.


**Whole suite of step 5** (commit `4b458f4`, development container, Python 3.13): 3,219 passed, 16 skipped, 2 expected failures.

CI of `d526f84`: both x86-64 jobs for the installation, the browser and the image passed. The Python 3.11 job failed in one test of step 4 that needs Git: that image has none, and the other
tests that need it are marked. This one is marked now too. It runs in the Python 3.12 job, on ARM64 and here.

## 2026-12-30 — step 6: reviews

* Findings with quotation, observed, expected, reproduction, proposed test and confidence; the quotation is looked up by the application; duplicates are joined with everything that each reviewer said;
  numbered second look; notices when reviewers share a model, a provider or a simulation; decisions of the user; the same review again with a comparison; export for programs. Migration 13.
* **Defects of RC8 that were found and corrected on the way:** `max_cost_usd` was accepted and ignored; a paused review used up its time while it waited for its owner; a review in which no optional reviewer
  answered was "completed" without findings; the built-in simulated workflow gave no findings at all, because the simulation answered with an echo; an unknown class of data in the request was an internal error.
* A review can be limited in dollars. The limit is part of the record of costs, so it also holds for requests at the same time.
* The coding agent's review uses the same code for joining and checking instead of its own.
* Suite of step 6 (`52f7f3d`, development container, Python 3.13): 3,256 passed, 16 skipped, 2 expected failures; browser walks 11 passed.

## 2026-12-30 — step 7: specifications with milestones, page of tasks

* `agent/roadmap.py`: a long document is divided at its headings; each milestone becomes the task of a run when the owner starts it; the page adds up what the runs have shown. Migration 14.
* `core/activity.py`: one list of everything that works, waits, stopped or ended. It stores nothing and offers no approval.
* **Defect of RC8 that was found and corrected:** in a project that is tested with pytest, approved tests with `import pytest` broke the restriction "do not add dependencies". The program with which the approved command runs the tests
  is no new dependency.
* See [SPECIFICATIONS_AND_TASKS.md](SPECIFICATIONS_AND_TASKS.md).
* Suite of step 7 (`f14164b`, development container, Python 3.13): 3,282 passed, 16 skipped, 2 expected failures.

## 2026-12-30 — step 8: evaluation

* `backend/airag/evaluation/`: scripted stand-ins (moved from the tests into the package), 27 deterministic situations with a controlled clock, six data sets, grading (moved unchanged from the script of RC4 to RC6), numbers, comparison, and the
  service with preview, approval, stopping, going on, restart, human judgement and export. Migration 15. Page **Evaluation**, `airag eval`.
* Quality runs use the real chat with an index of their own and the providers of the installation, so that approvals, offline mode, prices and limits hold without a second implementation.
* The clock of the daily limits is the same one as everywhere now (`db.now`), so that a test can move it.
* The bar at the top was too wide at 1024 pixels with one more entry: theme, password and signing out are in a menu now, and on a phone the navigation is one row that moves sideways.
* See [EVALUATION_FRAMEWORK.md](EVALUATION_FRAMEWORK.md).
* Suite of step 8 (`c3c1d27`, development container, Python 3.13): 3,336 passed, **1 failed**, 16 skipped, 2 expected failures. The failure was a rule of this repository: the evaluation used
  `asyncio.wait_for` instead of the application's own version. Corrected in step 9.

## 2026-12-30 — step 9: providers, routing, usage

* Page *Usage and routing*: who would be asked for a project, a use and a class of data, and why not the others; limits with their source; the last 14 days; failures by kind (migration 16).
* Settings of a project had no page at all (a gap of RC8): name, class, provider and fallbacks for conversations and for code, test command, exclusions from the index.
* Limits that a provider states in its headers are kept and shown; OpenRouter is asked for the limits of a key when a person presses the button.
* Presets for Groq and Cloudflare Workers AI, tested against imitations. Their documentation could only be read in excerpts at that time; see the last entry of this log.
* **Behaviour changed on purpose:** after an answer of a provider outside this computer that may have been worked on (500, 502, 504, broken off, too late), the named fallback is not asked by itself any more. RC8 did
  that. One test of RC8 used a 500 to look at the message of a fallback; it uses a 503 now, and new tests cover both cases.
* A server that has no list of models is "there" and not offline.
* See [PROVIDER_ROUTING.md](PROVIDER_ROUTING.md).
* Suite of step 9 (`caf3f2f`, development container, Python 3.13, shared with a running model): 3,369 passed, 16 skipped, 2 expected failures, browser walks not included.

## 2026-12-30 — step 10: web research

* `backend/airag/research/`, migration 17, dialog *From the web*, *Web search* in the administration. Off by default; one approval for one request; only public data; no page is opened; no fallback. Adapters for MediaWiki and Tavily, both
  tested against imitations only. Excerpts by hand work without any service.
* Excerpts are a kind of source of their own (`web`) from the prompt to the export. An answer in general chat that was given web excerpts is checked against them.
* Two more deterministic situations: `research-provenance`, and `passing-tests-wrong-code` (tests pass, but do not look at what was asked for).
* See [WEB_RESEARCH.md](WEB_RESEARCH.md).
* All 15 browser walks ran after the change of the bar at the top (step 8), which had not been done before. Three walks were wrong, not the application: two looked for the only menu of the page, or counted 27 situations, and one looked at a
  page while it was being drawn again.

## 2026-12-30 — step 11: reranking and hardware

* `backend/airag/retrieval/reranking.py`: a third slot of its own, off by default and labelled experimental: built-in words, or a reranking model of a server on this computer. A search never fails because of it. Settings under
  Administration → Embeddings, with a preview on invented passages.
* Measured with real models on two frozen question sets: the built-in order made more questions worse than better; a model of 0.6 billion parameters made 15 cases better and 3 worse, for 2 to 8 seconds per question; a small embedding model alone
  already does most of that in 35 ms. See [EMBEDDING_AND_RERANKING.md](EMBEDDING_AND_RERANKING.md).
* `workers/common/airag_fit.py`: which model fits which machine, calculated; each line names what it rests on.
* Two small real models were measured with the evaluation of step 8: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). This showed a **defect of RC8 in the check of answers**: "East 1" and "East 2" were compared as if one contradicted the other.

## 2026-12-30 — step 12, first part: demonstration and first steps

* The simulated provider can play prepared answers for the sample project (`providers/demonstration.py`), one of them wrong on purpose, and one prepared coding task. The search, the check, the approvals, the tests and the record are the real ones.
* The wrong answer showed a **second defect of the check of answers**: "The captain of the Marlin is Oddny Falk" was confirmed, because the name stands in the documents (as the duty manager). A title that no source gives to anybody is not
  confirmed any more. Three smaller ones: prices in currencies other than the usual ones, the word "today" in a question, and a line of a program that calculates was shown as a contradiction to a document. Each has a test that failed before.
* Page *First steps*: opens by itself when nothing exists yet; what is ticked is read from the database, and answers of the simulated provider are marked as such.

## 2026-12-30 — acceptance journeys A to T

* `tests/e2e/test_acceptance.py` with `acceptance_walk.cjs`: one installation that begins with data written by RC8 itself (`tests/fixtures/rc8_data`, made by its own code), the application as a process that is killed and started again, the real sandbox,
  three small servers that speak the protocol of models, and a real browser at four sizes. 23 steps, no model.
* **Found by it and corrected:** reading a run in the moment in which it ends was an internal error (its working copy is cleared away meanwhile; RC8 had this as well); a command with a setting that does not exist was accepted and the setting ignored;
  what was typed into the search of the workspace was lost when an index was ready; the menu broke into two lines at 1024 px; on phones the list of conversations took half of the screen.
* Upgrade drill from the RC8 image to this version with migrations 0010 to 0017: 92 of 92 checks (development container, AMD64).
* Whole suite without browser at `8f26317` (development container, Python 3.13): 3,467 passed, 16 skipped, 2 expected failures.

## 2026-12-30 — internal reviews 1 to 8

* Eight separate contexts, one subject each, against `587336d`; all findings with their state in [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md). Commits: `532c75d` (4), `706756e` (5 and 8), `ddb537d` (7), and those before them.
* For each review there is a file of tests, and it was run against the state before: 31 of 34 (costs), 29 of 34 (workspace), 25 of 34 (memory), 21 of 22 (routing), 44 of 86 (evaluation), 10 of 10 (deployment) fail without the corrections.
* CI on `532c75d` failed twice for reasons of its own: a hand-made PNG in a test was damaged, and the job for Python 3.11 reached its limit of 20 minutes at 85 %. The limits are 40 minutes now. CI on `ddb537d`: all seven jobs passed.
* Whole suite of `706756e` (development container, Python 3.13, without browser): 3,709 passed, 16 skipped, 2 expected failures.

## 2026-12-30 — two real models measured again

* With the rules and data sets after review 5: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). It showed that a name was given for something that no source mentions; that is now "uncertain". Replayed on 796 stored answers of real
  models (2,599 statements): exactly one verdict changed, the wrong one.

## 2026-12-30 — review of the corrections

* Two fresh contexts looked only at the difference since the first reviews: 21 findings, four of them high, most made by the corrections. All corrected, section 9 of [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md).
* The rules of grading are `rules/3` now. The 48 stored answers of the two real models get the same grades as with `rules/2`; the check of documents gives the same verdict for all 2,599 stored statements.
* The reasons that the check of documents gives were in a changing order from one start of the server to the next. They are sorted now.

## 2026-12-30 — regression, speed, final documents

* Whole suite on `0cb8ee5` (development container, Python 3.13): 3,844 passed, 16 skipped, 2 expected failures. All browser walks and the journeys on `0cb8ee5`: passed. Move and upgrade from RC8 with images built here (from `7c0484b`): 92 of 92 checks; GitHub ran the same on `0cb8ee5`.
* The complete runs found three more mistakes after the review of the corrections (L22 to L24): two sets of questions could not be read in an installation made with `pip`, and in the workspace the results of a search, or what was typed, could be lost while a new index was
  shown. The first one showed only because the script that measures speed had compiled the package first; the other two only through the timing on GitHub, which failed twice and was right.
* Three more looks at these corrections (L25 to L48): 24 mistakes, four of them high, three of these about "without" in French, Spanish and Portuguese. Guessing the language of a sentence was given up; the texts are compared for the word instead.
* GitHub Actions on `0cb8ee5`: all seven jobs passed, [run 52852752876](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52852752876): 3,846 passed on x86-64, 3,846 on ARM64, 3,770 on Python 3.11, 20 in the browser.
* Compared with RC8: [PERFORMANCE_COMPARISON.md](PERFORMANCE_COMPARISON.md). The scripts needed two corrections to run with RC8.
* Written: readiness report, handoff, text of the pull request (not opened), list for a later optimization.

## 2026-12-30 — Groq and Cloudflare compared with their own pages

* The owner allowed the two sites of the vendors ([ENVIRONMENT_CHANGES.md](ENVIRONMENT_CHANGES.md)). The presets had been written from excerpts of a search engine. The pages confirm the addresses, the limits, the refused fields and the errors.
* **One thing was wrong:** Groq does not stream an answer for which a schema is sent, and AIRAG streams every answer. Each strict answer, review or step of the coding agent would have begun with a refused request, and gone on only if the wording of the refusal, which is
  not documented, had one of the words that AIRAG looks for. Groq is asked in words from the start now.
* Two messages are better: a spending limit of a Groq account that is used up (400) is named as one, and a model that Cloudflare no longer has (410) is a request that cannot work.
* The form for Cloudflare warns that names without `@cf/` go to other companies, cost credits, and are kept in a log. Five more tests, in `test_rc9_routing.py`; three of them fail without the corrections.
* Neither service was asked. All of this is after documentation and against imitations.
* On `84a8d57`, with these corrections: 3,849 passed, 16 skipped, 2 expected failures in the development container; all browser walks and the 23 steps of the journeys passed. All seven jobs of GitHub Actions passed
  ([run 52865856558](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52865856558)): 3,851 on x86-64 and on ARM64, 3,775 on Python 3.11, 20 in the browser.

## 2026-12-31 — a failed run on GitHub

* On `c186aa5`, which changes documents only, one step of the journeys failed in the browser job; the other six jobs passed. It was not repeated until it is green, but reproduced: the test took an old message for a new one, which happens only on a quick machine.
* The search for the cause found two mistakes of the workspace over slow connections (L49 and L50 in [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md)). Both are corrected.
* All other places where a walk through the browser waits for a message were looked at; none has the same mistake.
* On `8cb16c8`, with these corrections: 3,849 passed, 16 skipped, 2 expected failures in the development container; all browser walks and the journeys passed. All seven jobs of GitHub Actions passed
  ([run 52876227487](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52876227487)) with the same numbers as on `84a8d57`.
