# Handoff of RC9

State: [CURRENT_STATE.md](CURRENT_STATE.md). Result: [RC9_READINESS_REPORT.md](RC9_READINESS_REPORT.md). What every feature is based on: [FEATURE_MATRIX.md](FEATURE_MATRIX.md). General advice: [../HANDOFF.md](../HANDOFF.md).

| | |
|---|---|
| Baseline | RC8, branch `claude/funny-knuth-efkleq`, commit `a2778e1c2ae1a0524bec107c8b2054464c0174dd` |
| This work | branch `claude/quirky-babbage-8603mm`; the last commit with code and the runs on it are named in the readiness report |
| Look at all of it | `git diff a2778e1..origin/claude/quirky-babbage-8603mm` |
| New dependencies | none for the application; `pyproject.toml` has the same list as RC8 |
| Database | schema 9 → 18, migrations `0010` to `0018`. They are published: never edit them, the next one is `0019` |

## For the independent review

The same AI-assisted process wrote and reviewed this version. Twelve internal reviews found about 180 mistakes, and **most of the 45 of the last four were made by corrections**. So the expectation for an independent review is not "nothing left".
In this order:

1. **The last corrections**: `git diff e330e5e..HEAD -- backend frontend`, about "without" in other languages, amounts of money, questions for names, and a page behind a proxy.
2. **Money and connections**: `backend/airag/providers/costs.py`, `registry.py`, `core/connections.py`. Is there a way to the outside that does not pass the gate? Can the server and a command (`airag eval run`) exceed a budget together? What is unknown must never become zero.
3. **What reaches a model**: `core/prompt.py`, `core/context.py`, `core/redaction.py`, `research/service.py`. Can text of a document or of the web close its frame? Is a private project ever mixed with a question to the web?
4. **What changes files**: `workspace/safefs.py`, `patches.py`, `archives.py`, `gitops/service.py`. Most findings that lost data were here.
5. **After a crash or a restore**: `ops/restored.py`, `core/activity.py`, `evaluation/service.py`, `agent/`. Nothing may be repeated that has an effect outside, nothing approved may run against changed files.
6. **The check of statements** (`grounding/`): it compares words, not meaning. Each correction for one language or form has broken another one so far. A review should try new sentences, not the ones in the tests.
7. **The page** with the keyboard only and with a screen reader; no person has used it that way.

## Where things are

| | |
|---|---|
| `backend/airag/providers/costs.py` | The gate before every request that can cost something, the record, budgets, stop of an account |
| `backend/airag/core/connections.py`, `netpolicy.py` | The switch for connections, and which address is where |
| `backend/airag/core/chat.py`, `generation.py`, `prompt.py`, `context.py` | Conversations: what is sent, versions, what an answer is based on |
| `backend/airag/workspace/`, `gitops/service.py` | Files, versions, bin, differences, archives, Git |
| `backend/airag/retrieval/` | Reading files (`parsers.py`, `office.py` in a limited process), index, search, reranking |
| `backend/airag/research/service.py` | Excerpts from the web and approved questions |
| `backend/airag/orchestration/`, `agent/roadmap.py`, `core/activity.py` | Reviews by several models; long specifications with milestones; everything that runs or waits |
| `backend/airag/evaluation/` | `scenarios.py` and `apptest.py`: the application with scripted answers. `service.py`, `grading.py`, `measures.py`, `datasets.py`: models |
| `frontend/static/js/focus.js`, `chat.js`, `code.js`, `evaluation.js`, `tasks.js`, `documents.js` | The pages; no build step, no library |
| `tests/integration/test_rc9_*.py` | One file per subject; `review` and `late` in the name: fail on the commit that they name |
| `tests/e2e/*.cjs` | Ways of a user in a browser; `acceptance_walk.cjs` holds the journeys A to T |
| `tests/netguard` | Stops every connection of the tests to the outside |

## Rules that hold it together

1. **No request to a provider without `costs`.** A new purpose needs a name there, or it is not in the record. Every entry of a cloud provider needs a decision (`free_only` or `may_cost`).
2. **Unknown is a value.** For costs, limits, windows and results. Never turn it into 0, "free" or "passed".
3. **Whoever opens a connection asks the switch**, and asks again after waiting.
4. **A text is shown to a person exactly as it is sent.** Approvals belong to a hash of the content; whoever changes the content ends the approval.
5. **States of requirements are computed**, never taken from a model.
6. A change that replaces or removes a file keeps a copy or refuses. New code goes through `safefs`.
7. Whatever is on its way when the server stops is *unknown*, not *failed*. Only a request to a model on this computer is asked again by itself.
8. Work of a person who was disabled, or whose provider lost its permission, ends at the next step.
9. A new address of the interface needs a line in `tests/security/test_authorization_matrix.py`.
10. The data sets that come with AIRAG are all *seen*. Whoever changes the application after looking at them must not call the result a measurement of unseen questions. The rules of grading have a version (`GRADER`): change it with the rules.
11. In the application, wait with `airag.aio.wait_for`; the one of `asyncio` loses results on 3.11.

## Things that cost time

* Tests run from the source tree. What `pip` does to a package is seen only in the image: the evaluation did not work there until the last day (finding L22). CI runs it inside the image now.
* `el.append(null)` writes "null" on the page; use `h()`.
* A list that is drawn again takes the keyboard focus with it: `focus.js`.
* The whole suite takes about 20 minutes on one core. Four processes at once (`pytest-xdist`, not a dependency) take 8.
* The sandbox tests need Docker and the image `airag-sandbox:latest`; without them they are skipped, not failed.
* A new push cancels the CI run of the one before.

## What to do next

1. The reviews above, then their corrections.
2. The owner's [checklist](OWNER_TEST_CHECKLIST.md): the laptop, own documents, then providers outside.
3. After the first real answer of each provider outside: put its shape (without text and key) into the prepared servers of the tests.
4. Speed: [FUTURE_OPTIMIZATION.md](FUTURE_OPTIMIZATION.md). Nothing of it is necessary for a trial.
