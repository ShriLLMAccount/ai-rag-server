# Findings

Written by `review/rc10a/tools/render_findings.py` from `findings.json`; change that file, not this one. Lines refer to the frozen commit `9b72d87`.

| Severity | Meaning | Number | of these confirmed defects |
|---|---|---|---|
| P0 | blocks an isolated trial, or an immediate risk of losing much data | 0 | 0 |
| P1 | must be resolved before real or private data | 0 | 0 |
| P2 | important | 1 | 1 |
| P3 | minor | 3 | 3 |
| P4 | optional | 1 | 1 |
| all | | 5 | 5 |

| Id | Severity | Kind | Finding |
|---|---|---|---|
| [CLAUDE-002](#claude-002) | P2 | confirmed defect | Strict mode confirms a statement about a thing that no source mentions when the question is worded a little differently |
| [CLAUDE-001](#claude-001) | P3 | confirmed defect | An error page of a proxy (403, 413, 429, 500) is shown to the user as raw HTML |
| [CLAUDE-003](#claude-003) | P3 | confirmed defect | "Ask" pressed twice while the server is slow stores two sessions |
| [CLAUDE-004](#claude-004) | P3 | confirmed defect | Right answers that list one or two names are withheld in strict mode |
| [CLAUDE-005](#claude-005) | P4 | confirmed defect | A bad request that quotes the words blocked_api_access is reported as a spending limit |

## CLAUDE-002

**Strict mode confirms a statement about a thing that no source mentions when the question is worded a little differently**

P2, confirmed defect, confidence high, component: grounding/verify

Files: `backend/airag/grounding/verify.py:117`, `backend/airag/grounding/verify.py:948`, `docs/rc9/KNOWN_LIMITATIONS.md:30`

* **Expected:** The source speaks of the quay only. A statement about "the restaurant at the quay" is not supported, whatever the question. The limitations list says that questions for a name are refused now.
* **Observed:** "What is the name of the restaurant at the quay?" is handled. "What's the restaurant at the quay's name?", "Which name does ... have?", "What name does ...", "Tell me the restaurant's name" and "Who runs the restaurant at the quay?" are not: the statement is marked as supported.
* **Impact:** A wrong confirmation in the mode that promises checked answers. It needs a false premise in the question and a model that repeats it.
* **Evidence:** 5 of 6 wordings confirmed wrongly.
* **Reproduction:** PYTHONPATH=backend python review/rc10a/repro/delta/names_and_provider.py
* **Recommended correction:** Do not extend the pattern for questions once more. Treat a noun that comes only from the question and is the subject of the claim as unsupported by default, with a short list of allowed cases, and measure the additional refusals on the development set.
* **Recommended test:** The six wordings, and the pairs of right answers that must stay supported.

## CLAUDE-001

**An error page of a proxy (403, 413, 429, 500) is shown to the user as raw HTML**

P3, confirmed defect, confidence high, component: frontend/api

Files: `frontend/static/js/api.js:7`, `frontend/static/js/api.js:33-37`

* **Expected:** A page that did not come from AIRAG is not quoted; the message says what failed, as RC9 does for 502 and above and as earlier versions did for every status ("Request failed (HTTP 413)").
* **Observed:** The whole HTML text of the proxy is the error message. For a file that is too large for the proxy the toast begins with "<html> <head><title>413 Request Entity Too Large".
* **Impact:** Behind a reverse proxy, the user sees markup in place of a reason. The text is set as text, not as HTML, so nothing is executed. New in RC9 (regression).
* **Evidence:** The script shows it for four statuses, 502 is right; also seen in a real browser when a file was saved.
* **Reproduction:** node review/rc10a/repro/delta/proxy_errors.mjs
* **Recommended correction:** In refusal(): use a text that is not AIRAG's own only if the content type is text/plain and it is short; otherwise the status. Add a sentence of its own for 413.
* **Recommended test:** The script as a unit test, for 403, 413, 429, 500 and 502 with an HTML body.

## CLAUDE-003

**"Ask" pressed twice while the server is slow stores two sessions**

P3, confirmed defect, confidence high, component: frontend/code

Files: `frontend/static/js/code.js:573`, `frontend/static/js/code.js:592`

* **Expected:** One press more does not start a second session.
* **Observed:** The guard that RC9 added stands after the list of sessions was loaded. While POST /api/conversations is slow, a second press sends a second one: 2 requests, 2 stored sessions. With a slow list there is 1.
* **Impact:** An empty extra session in the list. No loss of data.
* **Evidence:** Counted in a real browser with a delayed answer.
* **Reproduction:** Open a file in Code, delay POST /api/conversations by 3 s in the developer tools, press Ask twice, count the sessions.
* **Recommended correction:** Hold one promise for the assistant tab and hand it to the second call; or switch the button off until the tab is ready.
* **Recommended test:** A browser test with a delayed POST that expects one request.

## CLAUDE-004

**Right answers that list one or two names are withheld in strict mode**

P3, confirmed defect, confidence high, component: grounding/verify

Files: `backend/airag/grounding/verify.py:121-124`

* **Expected:** "The dairy sells the cheeses gouda and brie" is supported by "The dairy sells gouda, brie and feta".
* **Observed:** It is withheld, as is "Cheese: gouda, sold by the dairy". With three names it is accepted: the pattern asks for at least three.
* **Impact:** Useful right answers are refused. New in RC9, a side effect of the correction for questions for a name.
* **Evidence:** 2 of 3 right answers withheld; both were supported before the correction.
* **Reproduction:** PYTHONPATH=backend python review/rc10a/repro/delta/names_and_provider.py
* **Recommended correction:** Accept one or two names after the word as well, if each name stands in the source.
* **Recommended test:** Lists of one, two and three names.

## CLAUDE-005

**A bad request that quotes the words blocked_api_access is reported as a spending limit**

P4, confirmed defect, confidence high, component: providers/openai_compatible

Files: `backend/airag/providers/openai_compatible.py:194`

* **Expected:** Only the error code decides.
* **Observed:** The whole body is searched, including text that the model wrote (failed_generation).
* **Impact:** Rare: a misleading message, and no other provider is tried.
* **Evidence:** Script.
* **Reproduction:** PYTHONPATH=backend python review/rc10a/repro/delta/names_and_provider.py
* **Recommended correction:** Compare err["code"] only.
* **Recommended test:** A 400 with another code that quotes the words.
