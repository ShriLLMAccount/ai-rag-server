# Executive summary

Independent review RC10A of the frozen commit `9b72d872ca64fb5bd80943173f8c0432e879d9ab` (`0.1.0rc9`). Review only: nothing in the application was changed. The other independent review was not looked at.

## In short

* **An isolated trial on the laptop with invented documents can begin** under the conditions of [MACBOOK_TRIAL_PLAN.md](MACBOOK_TRIAL_PLAN.md). No finding forbids it.
* **Private documents: not yet.** Three findings of severity P1 have to be corrected before.
* The foundation is good: storage, recovery, permissions, budgets and the ways out of the application held in almost everything that was tried.
* The weak side is what the application says about truth. "Confirmed" is wrong for 17 % of deliberately wrong statements, the note "The documents disagree here" was wrong at 6 of 9 answers, and strict mode held back half of the right answers of a real 3B model (36 of 73).
* **For daily use: assisted mode, not strict.** The same model was right on 69 % of 117 new questions in assisted mode and on 36 % in strict mode; it stated something wrong in 15 % and 3 %. Look at the label and open the passage.
* The program is large for one owner: 47,600 lines of Python, 107 settings, 218,000 words of documents.

## Findings

| Severity | Findings | of these confirmed defects |
|---|---|---|
| P0 | 0 | 0 |
| P1 | 3 | 3 |
| P2 | 25 | 20 |
| P3 | 53 | 44 |
| P4 | 32 | 11 |
| **all** | **113** | **78** |

The three P1 findings, each checked a second time:

1. **CLAUDE-006**: a provider that was removed from the providers file, or the whole file taken away, stays switched on, approved and in use. Text can go to a place that the owner has withdrawn.
2. **CLAUDE-035**: the text of a deleted document can be read back from the full-text index in the database file, and from every later backup.
3. **CLAUDE-052**: files of a workspace that were edited, renamed or deleted stay in search and answers with their old text until somebody updates the index, and nothing says that they are out of date.

What deserves attention next: "Confirmed" that is not true (053, 054, 055, 056), false notes of a contradiction (110), strict mode with real models (112), the label "Not from your documents" under right answers (113), passwords in JSON files (015), old forms that give back a permission (082), a coding result that calls itself verified and is not (093), and a request that can stop the server for everybody for a while (069).

## Tests

The project has 3,887 tests. On a quiet machine: 3,849 passed, 0 failed, 16 skipped, 2 expected failures on Python 3.11, 3.12 and 3.13; on 3.14 one test fails because of an assumption of the test (091). All 20 browser tests pass. Nine of the skipped tests need local models; they were run separately and passed.
Of 77 deliberate, meaningful changes of the program the tests noticed 51. Simulated and real inference are kept apart in every report.

## Verdicts

"–": the question asks for a list or a judgement and cannot be passed or failed.

| # | Question | Verdict | Basis and limits |
|---|---|---|---|
| 1 | Is an isolated trial on the MacBook with invented documents acceptable? | **CONDITIONAL PASS** | No P0. Under the rules of the trial plan: local model, sandbox off, no providers file, ports on 127.0.0.1. The laptop itself was not available. |
| 2 | Daily personal use with documents that are not sensitive? | **CONDITIONAL PASS** | After the 7 days of the trial plan and a correction of CLAUDE-052. Assisted mode, and the passages have to be read. On invented documents a 3B model was right on 69 % of 117 questions, a 7B model on 21 of 29, a 1.7B model on 9 of 29: use the largest model that is quick enough, not the smallest. |
| 3 | Private documents today, and what must change before? | **FAIL** | CLAUDE-006, 035, 052, then group B of the order of corrections: remains after a deletion, passwords in JSON (015), push of local_only projects (017), old forms that give back a permission (082). Encrypted disk and backups. |
| 4 | What is really implemented and usable? | **PASS** | Accounts, projects, uploads, keyword search with exact line numbers, conversations with real local models, backup and move to another machine, costs and budgets, patches with approval, the coding agent as a helper that is supervised. |
| 5 | What is partly implemented? | **CONDITIONAL PASS** | Reading of tables (four formats of nine are safe, CLAUDE-053), other languages than English (056, 060), other encodings (057), several tabs at once (082, 084, 085), protection of secrets in documents (015). |
| 6 | What is experimental? | **CONDITIONAL PASS** | Strict mode, the coding agent, reviews by several models, connected notebook workers, reranking, research. The documents call most of them experimental themselves. |
| 7 | Which claims have no sufficient evidence? | **CONDITIONAL PASS** | Of 94 checked claims 69 are supported, 8 contradicted, 9 outdated or half true, 8 could not be checked. The heaviest: "Confirmed – every statement was found in your documents"; cloud providers and notebooks were never tried live (025); the coding results come from an older version (097). |
| 8 | How reliable are the deterministic tests? | **PASS** | Same result over 5 repeats, 3 hash seeds, 3 time zones, 3 versions of Python, shuffled order. But 26 of 77 deliberate changes were noticed by no test (100). |
| 9 | How reliable is the search without a model? | **CONDITIONAL PASS** | Keywords: evidence in the first five for 98 of 117 new questions (84 %, interval 76–89 %). Weak with paraphrases (2 of 8) and across languages (4 of 9). |
| 10 | How reliable is the coding agent? | **INSUFFICIENT EVIDENCE** | The workflow is reliable (104 scripted runs, 443 restarts). The quality of the work is not proven: 8 against 4 of 17 with an older version, p = 0.22. With real small models (eight new tasks): assistant 0 of 8 (3B) and 1 of 8 (7B), one plain request 2 of 8 with each. It needs a larger model than these, and this version was not measured with one. |
| 11 | Can everything be recovered after the loss of the computer? | **CONDITIONAL PASS** | Yes in containers, if an exported backup, .env, local settings and the commit are kept elsewhere: 52 of 55 tables and 218 of 220 files identical, the rest different on purpose. Not on two physical machines. |
| 12 | Move between x86-64 and ARM64? | **INSUFFICIENT EVIDENCE** | Locked packages and base image exist for both, stored vectors have the same byte order. Nothing ran on ARM64 in this review. |
| 13 | What are the largest engineering risks? | **–** | (1) Trust in "Confirmed". (2) Size and density for one maintainer: 47,600 lines, 88 functions with a complexity above 30. (3) Data that was deleted or withdrawn and is still there. (4) Everything that was never tried live. (5) SQLite with a known rare fault (051). |
| 14 | What should be corrected before the physical trial? | **–** | Nothing has to be; six cheap corrections make it safer and clearer: 006, 052, 035, 051, 070, 078. |
| 15 | What can wait? | **–** | All P4, most P3, every rearrangement of the code. |
| 16 | Where can it be simplified? | **–** | One table of settings with a generated reference; one guide in place of 155 documents; one common helper each for busy buttons and versions of forms; unused parts out. See FUTURE_OPTIMIZATION. |
| 17 | Is any part ready for production? | **CONDITIONAL PASS** | For one careful owner: storage, backup and restore, permissions, budgets. Not the application as a whole, and it does not claim to be. |
| 18 | What is missing for regular use? | **–** | An index that follows changed files; notice or refusal of an old form; a warning when a backup is not copied elsewhere; deletion of reviews and tasks (050); more right answers in strict mode or a clear recommendation of assisted mode (112). |
| 19 | Which parts are needlessly complicated for the purpose? | **–** | Worker pool with leases, evaluation inside the application, reviews by several models, the word lists of several languages in the evidence check. No reason to delay the trial; decide after three months of use. |
| 20 | What are the priorities for the first month? | **–** | Week 1: trial with invented documents, backup copied and restored once. Week 2: P1 corrections, each with a test that fails first. Week 3: group B. Week 4: second drill, decision by the diary of the trial. No new functions. |

## What this review cannot say

* **The laptop**: its speed, heat, disk and a loss of power were not tried. Speeds from the cloud machine must not be carried over.
* **ARM64**: nothing ran on it.
* **Cloud providers and notebook services**: no real key, no paid request, no session was used. Their behaviour is known from simulated servers only.
* **Quality with real documents**: the collections are invented, small and clean, written by a language model, and the answers were read by one, not by a person.
* **Larger models** than those named in the reports.
* **Security against an attacker** who works on purpose: the review looked at the controls and did not try to break in.
* No large language model is used by the tests of search and evidence, so their results do not depend on one; everything with a real model is one run each.

## Reports

[Findings](FINDINGS.md) · [coverage](COVERAGE_MATRIX.md) · [architecture](ARCHITECTURE_REVIEW.md) · [test results](TEST_RESULTS.md) · [determinism](DETERMINISTIC_TESTING.md) · [database and recovery](DATABASE_AND_RECOVERY.md) ·
[retrieval and answers](RAG_QUALITY_REPORT.md) · [coding agent](CODING_AGENT_REPORT.md) · [providers and costs](PROVIDER_AND_COST_REVIEW.md) · [defensive security](DEFENSIVE_SECURITY_REVIEW.md) · [performance](PERFORMANCE_REPORT.md) ·
[interface](UI_AND_ACCESSIBILITY.md) · [portability](PORTABILITY_REPORT.md) · [later simplification](FUTURE_OPTIMIZATION.md) · [trial plan](MACBOOK_TRIAL_PLAN.md) · [order of corrections](REMEDIATION_PRIORITIES.md) · [handoff](HANDOFF.md)
