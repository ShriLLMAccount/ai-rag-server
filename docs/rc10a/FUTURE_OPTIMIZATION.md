# Maintainability and later simplification

An assessment only; nothing was changed. Numbers from `9b72d87`.

## Measurements

| Production | Files | Lines | Reformatted (100 columns) |
|---|---|---|---|
| Python, backend/airag | 154 | 47,596 | 67,937 (ruff; x1.43) |
| JavaScript | 33 | 7,641 | 21,026 (prettier; x2.75) |
| CSS / HTML | 1 / 1 | 411 / 44 | CSS 2,530 |
| SQL migrations | 18 | 1,016 | |
| airagctl (bash) | 1 | 907 | |
| Worker scripts (Python) / generated notebooks | 4 / 3 | 1,920 / 4,916 | |
| Tests | 165 | 39,063 (3,887 tests) | Python part 35,133 -> 52,773 |
| Test fixtures | 349 | 54,458 | |
| Development scripts | 31 | 7,127 | |
| Documents (Markdown) | 155 | 15,697 lines, 217,887 words | about 14 hours of reading at 250 words a minute |
| Results in docs | 92 | 32,627, 3.07 MB | |

1,070 tracked files, 216,959 lines, 12.9 MB; checkout 13 MB without .git, .git 6.3 MB. Of the 107 settings, 56 are explained nowhere.

* **Density:** 11.4 % of Python lines are longer than 110 characters and hold 29 % of all characters; JavaScript 24 % and 57 %, longest line 540 (providers.js:252). Comments 4 to 5 %.
* **Complexity (radon):** 2,560 functions, mean 7.1; 184 over 20, 88 over 30, 44 over 40. Highest: Briefing.for_work 133, Verifier.check_claim 117, build_prompt 105, evidence._state 91, AcceptanceAuthor.arbitrate 90, grounding.answer._strict 85, Engine.read_tool 78, Engine._converse 76,
  Verifier._states_number 70, grading.grade 67, testing.judge 67, arbiter._question 66, Engine._work 64, evidence._one_restriction 62, Engine._next_attempt 61, evidence.completion 60, ChatService._prepare 55, AgentService._decide_patch 55, author.recheck 54,
  measures.summary 52, briefing.for_acceptance 52, report.markdown 51, validate_settings 49, quantities 48, evidence.table 48. Maintainability index 0.00 for 18 files, among them engine, agent/service, briefing, core/chat, registry, openai_compatible, retrieval/service, verify, backup.
  (Radon counts every `and`/`or` and comprehension; compact code scores higher than it reads. Order matters more than the number.)
* **Repeated code (jscpd):** 60 tokens: 6 places, 40 lines, 0.07 %; 35 tokens: 80 places, 0.61 %. The largest is on purpose (workers/batch.py and airag_batch.py) and compared by a test.
* **Dead code (vulture, each hit searched for):** about 20 names; CLAUDE-014. Unused CSS none, unresolved imports in JavaScript none; 17 of 33 JavaScript modules are in circles through app.js.
* **Dependencies:** 6 direct, all used; 20 packages installed. numpy is two thirds of /opt/airag (67 of 100 MB) and used in two files.
* **Image** built here on the full Python base: 1,604 MB, of which the application adds 102 MB (/opt/airag) and 0.7 MB (page). airag itself 7.6 MB with byte code. Sandbox image 197 MB.
  With the documented slim base it is much smaller; not measured here.

## Order of simplification (assessment only; nothing of it before the first weeks of real use)
| # | What | Gain | Risk | First needed |
|---|---|---|---|---|
| 1 | Correct CLAUDE-006, CLAUDE-007, CLAUDE-008 and CLAUDE-010: one table of settings with range, meaning and default; reference generated from it | removes a class of silent mistakes; one place for 107 settings | low | – |
| 2 | Documents: one current guide for the owner (install, run, providers, agent, limits); rc1 to rc8 into an archive; KNOWN_ISSUES only open items | from about 218,000 to a fraction of the words that must be kept right | low; links | 1 |
| 3 | One commit that only formats Python, JavaScript and CSS; check in CI | readable differences; honest size | low, large difference; do it when no branch is open | reviews finished |
| 4 | Delete unused names, the four unused routes, dead settings | a few hundred lines (estimate) | very low | 1 |
| 5 | One list of left-out folders, one estimate of tokens (costs keep their own) | same behaviour in search, agent and page | low | – |
| 6 | Divide the ten largest functions along the cases of their tests; first check_claim, _strict, build_prompt, for_work | corrections with fewer side effects | **medium to high**: the wording is tuned by measurements | 3; stored answers and prompts as a fixed comparison before and after |
| 7 | Untangle packages: types and interfaces into a small base package, `config` without agent imports, evaluation outside core | parts can be tested and left out alone | medium | 3 |
| 8 | Engine (2,689 lines) into planning, conversation with the model, evidence, finishing; service (1,771) into reading and deciding | the agent is 31 % of the backend | medium to high | 6 |
| 9 | Make provider_usage a view of provider_requests | one count | medium: migration, history older than 400 days | real accounts tried |
| 10 | Look at use after three months: reviews by several models, worker pool, notebooks, evaluation, reranking, research. What nobody uses goes behind a switch or out | possibly a large part of program and tests (not estimated) | medium | numbers of use |
| 11 | Replace numpy? | 67 MB of image | not worth it: search speed depends on it | – |

**Complicated in relation to the present purpose (one owner):** the coding agent (14,593 lines), checking of statements (3,675, with words of several languages), evaluation with intervals and fingerprints (2,863), reviews by several models, and a worker pool with leases that no worker has used for real.
None of them is a reason not to begin a trial; each costs attention with every change.
