# Findings

Written by `review/rc10a/tools/render_findings.py` from `findings.json`; change that file, not this one. Lines refer to the frozen commit `9b72d87`.

| Severity | Meaning | Number | of these confirmed defects |
|---|---|---|---|
| P0 | blocks an isolated trial, or an immediate risk of losing much data | 0 | 0 |
| P1 | must be resolved before real or private data | 3 | 3 |
| P2 | important | 25 | 20 |
| P3 | minor | 53 | 44 |
| P4 | optional | 32 | 11 |
| all | | 113 | 78 |

| Id | Severity | Kind | Finding |
|---|---|---|---|
| [CLAUDE-006](#claude-006) | P1 | confirmed defect | A provider removed from the providers file (or the whole file unset) stays switched on, approved and in use |
| [CLAUDE-035](#claude-035) | P1 | confirmed defect | Text of a deleted document can be read back from the full-text index and from every later backup |
| [CLAUDE-052](#claude-052) | P1 | confirmed defect | Edited, renamed or deleted workspace files stay in search and answers until somebody updates the index; nothing says so |
| [CLAUDE-002](#claude-002) | P2 | confirmed defect | Strict mode confirms a statement about a thing that no source mentions when the question is worded a little differently |
| [CLAUDE-003](#claude-003) | P2 | confirmed defect | Buttons that create something are not guarded: a double click runs a command twice, keeps a specification twice, starts a review twice, opens the code assistant twice |
| [CLAUDE-015](#claude-015) | P2 | confirmed defect | Passwords and keys in JSON (quoted key names) and other common forms are not blacked out; they reach the index and the model |
| [CLAUDE-017](#claude-017) | P2 | confirmed defect | git push ignores the data class: a local_only project can be pushed without a word |
| [CLAUDE-025](#claude-025) | P2 | unverified assumption | The only live evidence is for local llama.cpp and Ollama: no cloud provider, no notebook service, no GPU or TPU and no second computer was ever tried |
| [CLAUDE-036](#claude-036) | P2 | confirmed defect | Files of a deleted project can stay on the disk for ever while the API reports success |
| [CLAUDE-037](#claude-037) | P2 | confirmed defect | Deleting a project destroys an attachment that a continued conversation in another project still uses |
| [CLAUDE-038](#claude-038) | P2 | confirmed defect | On an almost full disk a refused patch leaves its files changed, while the answer says that nothing was partially saved |
| [CLAUDE-051](#claude-051) | P2 | suspected defect | The image contains a SQLite version with a known, rare fault that can corrupt the database ("WAL-reset") |
| [CLAUDE-053](#claude-053) | P2 | confirmed defect | Strict and assisted mode confirm values from the wrong column of Excel sheets, semicolon CSV and TSV files |
| [CLAUDE-054](#claude-054) | P2 | confirmed defect | Units in capitals (GB, EUR, Euro, kWh) after a capitalised name hide the number: right value withheld, wrong value confirmed |
| [CLAUDE-055](#claude-055) | P2 | design limitation | Strict mode calls statements "Confirmed" after comparing words: exchanged must/may/can, a property of another thing and an invented item in a list pass |
| [CLAUDE-056](#claude-056) | P2 | documentation discrepancy | Other languages than English: more wrong confirmations, documentation says only that more is withheld |
| [CLAUDE-057](#claude-057) | P2 | confirmed defect | Text files in other encodings than UTF-8/UTF-16 are indexed as garbled text and reported as read without a remark |
| [CLAUDE-058](#claude-058) | P2 | confirmed defect | HTML: cells of a table row, definition lists and options run together without a separator |
| [CLAUDE-068](#claude-068) | P2 | confirmed defect | A review becomes 'completed' although a required reviewer failed, after a restart or a second round of the same stage |
| [CLAUDE-069](#claude-069) | P2 | confirmed defect | One long write transaction stops the whole server: writes on the event loop wait up to 10 s for the database |
| [CLAUDE-082](#claude-082) | P2 | confirmed defect | Saving an older provider or project form gives back a permission that was withdrawn in another tab |
| [CLAUDE-083](#claude-083) | P2 | confirmed defect | A failing server at sign-in or at page load is shown as wrong credentials or as signed out |
| [CLAUDE-084](#claude-084) | P2 | confirmed defect | After signing out and in again in one tab, every other tab is refused with 'CSRF token missing or invalid' until it is loaded again |
| [CLAUDE-085](#claude-085) | P2 | confirmed defect | A conversation open in two tabs: the question goes to another provider than the page shows |
| [CLAUDE-092](#claude-092) | P2 | confirmed defect | The last decision does not say that other files of the project were changed during the run |
| [CLAUDE-093](#claude-093) | P2 | confirmed defect | "Every requirement is verified" although the new part was not made, if the sentence also asks for compatibility |
| [CLAUDE-110](#claude-110) | P2 | confirmed defect | "The documents disagree here" is more often wrong than right: different periods, different things |
| [CLAUDE-112](#claude-112) | P2 | design limitation | Strict mode withholds half of the right answers of real models: 36 % right with a 3B model, assisted mode 69 % |
| [CLAUDE-001](#claude-001) | P3 | confirmed defect | An error page of a proxy (403, 413, 429, 500) is shown to the user as raw HTML |
| [CLAUDE-004](#claude-004) | P3 | confirmed defect | Right answers that list one or two names are withheld in strict mode |
| [CLAUDE-007](#claude-007) | P3 | confirmed defect | check-config accepts numbers and names with which the application fails, or silently finds nothing |
| [CLAUDE-008](#claude-008) | P3 | confirmed defect | Settings that are accepted and do nothing; log_prompts even announces that prompts will be logged |
| [CLAUDE-010](#claude-010) | P3 | confirmed defect | Folders called build, env, target, vendor, dist or coverage are left out of the search, and nothing says so |
| [CLAUDE-011](#claude-011) | P3 | documentation discrepancy | The deployment guide sends the owner to .env.example for 'every variable'; 98 of 107 settings are not in it, 56 are explained nowhere |
| [CLAUDE-013](#claude-013) | P3 | design limitation | The size of the program is hidden by long lines, and the decisive rules sit in a few very large functions |
| [CLAUDE-016](#claude-016) | P3 | confirmed defect | Redaction changes ordinary code and prose, so models see altered programs |
| [CLAUDE-018](#claude-018) | P3 | design limitation | Every normal user can push with the owner's one GitHub token |
| [CLAUDE-026](#claude-026) | P3 | confirmed defect | An estimated cost uses a list price that is not known to apply: any age without a budget, and the asked model's price when another model answered |
| [CLAUDE-027](#claude-027) | P3 | confirmed defect | The amount held against a budget can be far too low: prices per picture, conditional price overrides and digit-heavy text are not counted |
| [CLAUDE-028](#claude-028) | P3 | confirmed defect | Gemini: token counts that cannot be read become 0 and the cost is booked as 'estimated $0' instead of unknown |
| [CLAUDE-029](#claude-029) | P3 | documentation discrepancy | Unknown costs at OpenRouter are looked up only for free_only providers; the documentation says it without that condition |
| [CLAUDE-030](#claude-030) | P3 | confirmed defect | scripts/validate_provider.py ignores the connection switch, the decision about costs and the daily limit |
| [CLAUDE-031](#claude-031) | P3 | confirmed defect | trust_env_proxy = true is accepted for a 'local' provider and hands local_only text to the proxy, also in strict offline mode |
| [CLAUDE-032](#claude-032) | P3 | confirmed defect | Connected workers: a job whose claim answer was lost is renewed by the same worker's heartbeat and never given to another one |
| [CLAUDE-039](#claude-039) | P3 | confirmed defect | Attachments can outlive every conversation, unreachable in the interface and unknown to the clean-up |
| [CLAUDE-040](#claude-040) | P3 | confirmed defect | Deleting a question leaves its attachment, a summary that repeats it and the notebook job with the whole prompt |
| [CLAUDE-041](#claude-041) | P3 | confirmed defect | The complete prompt of a worker-pool answer stays for seven days after its conversation is deleted |
| [CLAUDE-042](#claude-042) | P3 | confirmed defect | On a full disk the server does not start after an orderly stop and reports 'disk I/O error' |
| [CLAUDE-043](#claude-043) | P3 | confirmed defect | A 507 says 'nothing was partially saved' although the change was made |
| [CLAUDE-044](#claude-044) | P3 | confirmed defect | A question refused with 507 can leave an answer 'streaming' that blocks the conversation |
| [CLAUDE-045](#claude-045) | P3 | confirmed defect | Deleting or replacing a document is several transactions; an end in between brings deleted text back into the search |
| [CLAUDE-050](#claude-050) | P3 | design limitation | Reviews and tasks cannot be deleted |
| [CLAUDE-059](#claude-059) | P3 | confirmed defect | Prompts with Chinese, Japanese or Korean text exceed the model's window; the retry sends nothing smaller |
| [CLAUDE-060](#claude-060) | P3 | design limitation | Words inside a Chinese or Japanese sentence, and Korean words with particles, cannot be found |
| [CLAUDE-061](#claude-061) | P3 | confirmed defect | A correct sentence about the first of two named things in one sentence is withheld |
| [CLAUDE-062](#claude-062) | P3 | confirmed defect | Identical copies of a document push out the only passage that answers |
| [CLAUDE-063](#claude-063) | P3 | confirmed defect | A long question that begins with pasted text is searched only by its first 24 words |
| [CLAUDE-064](#claude-064) | P3 | confirmed defect | Spreadsheet and Word details are changed or dropped without a remark |
| [CLAUDE-065](#claude-065) | P3 | confirmed defect | Overlong lines are cut in the middle of words and numbers, without overlap |
| [CLAUDE-070](#claude-070) | P3 | confirmed defect | A stop of the server marks answers in progress as 'cancelled' (stopped by the user) and takes more than 10 s |
| [CLAUDE-071](#claude-071) | P3 | confirmed defect | An evaluation that waits for another one cannot be stopped until that other one ends |
| [CLAUDE-072](#claude-072) | P3 | confirmed defect | Deleting a conversation or project while a question in it is being prepared or answered gives an internal error (500) |
| [CLAUDE-073](#claude-073) | P3 | confirmed defect | Deleting a project leaves its running review at work: the open model request goes on and the task ends with an unhandled error |
| [CLAUDE-074](#claude-074) | P3 | confirmed defect | A review stays 'running' for ever, and cannot be stopped or continued, if the database could not be written when its step ended |
| [CLAUDE-077](#claude-077) | P3 | confirmed defect | undo-restore puts data of a newer schema back without a warning; after a rollback the older version then restarts for ever |
| [CLAUDE-078](#claude-078) | P3 | confirmed defect | A backup that is restored or imported under another file name is not listed, not counted as a backup and never pruned |
| [CLAUDE-086](#claude-086) | P3 | confirmed defect | When a session ends by itself, what was typed stays in the tab for the next person who signs in |
| [CLAUDE-087](#claude-087) | P3 | confirmed defect | ARIA errors found by axe on the code and chat pages |
| [CLAUDE-088](#claude-088) | P3 | confirmed defect | Text typed into some dialogs is lost when saving fails |
| [CLAUDE-089](#claude-089) | P3 | confirmed defect | A message to a conversation that was deleted elsewhere waits for ever |
| [CLAUDE-090](#claude-090) | P3 | confirmed defect | Only the newest 500 conversations are listed, without a word about the rest |
| [CLAUDE-094](#claude-094) | P3 | confirmed defect | "Do not change src/app.py" is not read as a restriction if the path has no backticks |
| [CLAUDE-095](#claude-095) | P3 | confirmed defect | An empty text "" in a task joins several sentences into one point |
| [CLAUDE-096](#claude-096) | P3 | confirmed defect | If nothing was changed, each point is still labelled "changed, not verified" |
| [CLAUDE-097](#claude-097) | P3 | documentation discrepancy | The version under review was not measured with a model, and the pages do not say so |
| [CLAUDE-098](#claude-098) | P3 | design limitation | In the comparison the single request gets no second try after an answer that cannot be used |
| [CLAUDE-100](#claude-100) | P3 | test coverage gap | 26 of 77 behaviour-changing mutants survive every test that can run without Docker and a browser |
| [CLAUDE-108](#claude-108) | P3 | confirmed defect | The index takes the first 50,000 files of a workspace and leaves out the rest without a word |
| [CLAUDE-109](#claude-109) | P3 | confirmed defect | When a sentence is withheld, the next one that refers to it is still shown: "This fine was imposed by …" without the fine |
| [CLAUDE-111](#claude-111) | P3 | confirmed defect | The project's script for hours of mixed work cannot start since RC8, so its evidence for long running ends with RC7 |
| [CLAUDE-113](#claude-113) | P3 | confirmed defect | Right answers from the documents carry the label "Not from your documents" in assisted mode |
| [CLAUDE-005](#claude-005) | P4 | confirmed defect | A bad request that quotes the words blocked_api_access is reported as a spending limit |
| [CLAUDE-009](#claude-009) | P4 | confirmed defect | The switch of the sandbox has two names, and each is ignored without a word in one kind of installation |
| [CLAUDE-012](#claude-012) | P4 | documentation discrepancy | Living documents contradict the code or each other in 17 of 94 checked claims |
| [CLAUDE-014](#claude-014) | P4 | design limitation | Unused parts: four routes that nothing calls, about twenty unused names |
| [CLAUDE-019](#claude-019) | P4 | confirmed defect | The broker does not hold its own limits for processes and /tmp |
| [CLAUDE-020](#claude-020) | P4 | confirmed defect | With log_json = false, keys in messages and tracebacks are not blacked out |
| [CLAUDE-021](#claude-021) | P4 | design limitation | The audit log keeps what was typed as user name, and commands, as they are, without an end |
| [CLAUDE-022](#claude-022) | P4 | design limitation | Bodies of requests are read before the sign-in is checked |
| [CLAUDE-023](#claude-023) | P4 | future enhancement | No command to delete a user, take away administrator rights, or end somebody's sessions alone |
| [CLAUDE-024](#claude-024) | P4 | design limitation | Behind an SSH tunnel all users share one counter for failed logins |
| [CLAUDE-033](#claude-033) | P4 | confirmed defect | Small known costs are shown as $0.0000 on the review page and the specification page |
| [CLAUDE-034](#claude-034) | P4 | confirmed defect | Gemini: a list of models with an unexpected form raises TypeError or KeyError instead of a typed provider error |
| [CLAUDE-046](#claude-046) | P4 | design limitation | The database file never becomes smaller, and nothing prunes the audit log |
| [CLAUDE-047](#claude-047) | P4 | unverified assumption | Overwriting of deleted rows depends on how SQLite was built |
| [CLAUDE-048](#claude-048) | P4 | confirmed defect | migrate() applies pending migrations before it refuses a newer schema |
| [CLAUDE-049](#claude-049) | P4 | documentation discrepancy | KNOWN_ISSUES describes weaker durability than the code has |
| [CLAUDE-066](#claude-066) | P4 | design limitation | Search order and hits depend on the order in which files were indexed |
| [CLAUDE-067](#claude-067) | P4 | test coverage gap | A test for attachments sends a field that does not exist |
| [CLAUDE-075](#claude-075) | P4 | future enhancement | The same question sent twice with one request_id is stored and asked twice |
| [CLAUDE-076](#claude-076) | P4 | confirmed defect | 'airag reindex' beside a server that indexes the same project embeds every document twice |
| [CLAUDE-079](#claude-079) | P4 | documentation discrepancy | The guide 'Without Docker' does not name the package python3-venv, without which its third command fails on Debian |
| [CLAUDE-080](#claude-080) | P4 | documentation discrepancy | Decrypting a backup as documented leaves a copy that other users of the machine can read |
| [CLAUDE-081](#claude-081) | P4 | documentation discrepancy | The upgrade guide that the README links does not mention RC8 or RC9 |
| [CLAUDE-091](#claude-091) | P4 | test coverage gap | One test of the suite fails on Python 3.14, because the standard library reads with larger buffers |
| [CLAUDE-099](#claude-099) | P4 | confirmed defect | Some texts at a limit are hard to understand or do not name the way out |
| [CLAUDE-101](#claude-101) | P4 | confirmed defect | The answer of an index run always says 0 redactions |
| [CLAUDE-102](#claude-102) | P4 | confirmed defect | A stale worker whose token was withdrawn is refused but recorded as active again |
| [CLAUDE-103](#claude-103) | P4 | test coverage gap | Six browser tests fail instead of being skipped where Node/Playwright is missing |
| [CLAUDE-104](#claude-104) | P4 | test coverage gap | Real-Docker tests disappear without a trace in the result when Docker does not answer |
| [CLAUDE-105](#claude-105) | P4 | test coverage gap | One test needs about 8 s of processor time and allows 20 s: it fails on a busy computer |
| [CLAUDE-106](#claude-106) | P4 | test coverage gap | Assertions that cannot fail, or that check nothing at present |
| [CLAUDE-107](#claude-107) | P4 | test coverage gap | The network guard of the tests does not cover every process that a test starts |

## CLAUDE-006

**A provider removed from the providers file (or the whole file unset) stays switched on, approved and in use**

P1, confirmed defect, confidence high, component: providers / configuration

Files: `backend/airag/providers/registry.py:460`, `backend/airag/api/routes_providers.py:104`, `frontend/static/js/providers.js:151`

* **Expected:** The file is described as the source of truth for its entries (they cannot be edited in the interface). An entry that is taken out of the file is no longer used, or at least is reported as an orphan and can be removed in the interface.
* **Observed:** load_file only inserts and updates. After a restart without the entry, and after a restart without AIRAG_PROVIDERS_FILE, the row is still there with enabled = 1, managed_by = 'config' and its approved classes; route('private') still selects it. PUT is refused with 409 'provider is managed by the configuration file' although no file names it. The page hides Edit and Delete for such entries; the API DELETE works (200) and is reachable only by a hand-made request. No airag command removes it.
* **Impact:** An owner who withdraws a cloud provider by deleting its lines keeps sending data to it, and with may_cost = true keeps paying, until noticed. The page still shows it 'from the configuration file', which points back to a file that does not have it. The way out that a user can guess is to put the entry back with enabled = false, or to remove the key from .env. Only owners who use a providers file are affected; providers added in the interface are not. Rated P1 because private text goes on to a service that the owner has withdrawn, without a word.
* **Evidence:** Executed on the unmodified copy (Python 3.12): 'entry removed from file: enabled = True, managed_by = config | private data routed there? yes: hosted'; the same with the variable unset; PUT 409; DELETE 200. Searched docs and CHANGELOG for 'providers file', 'providers.toml', 'PROVIDERS_FILE': the behaviour is not described. No test covers removal. No request was sent anywhere; routing alone was checked, so later gates (key present, cost decision, offline mode) still apply. The lead reviewer ran the script again and read registry.load_file: it only adds and changes entries.
* **Reproduction:** Run review/rc10a/repro/arch/stale_config_provider.py (AIRAG_SRC=<checkout>)
* **Recommended correction:** At the start, switch off every row with managed_by = 'config' whose id is not in the loaded file (keep the row for history), log it, and let the interface show 'no longer in the file' with Delete. Decide the case 'file unset' explicitly.
* **Recommended test:** Start with a file with two entries, restart with one and with none: the removed one is not enabled, is not a candidate, and can be deleted in the interface.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-035

**Text of a deleted document can be read back from the full-text index and from every later backup**

P1, confirmed defect, confidence high, component: retrieval storage / FTS5

Files: `backend/airag/db/migrations/0001_initial.sql`, `frontend/static/js/documents.js:171`, `backend/airag/api/routes_chat.py:710`, `backend/airag/ops/backup.py:327`

* **Expected:** Confirmation of Remove: the document 'is deleted from this server, with everything a search knew of it'.
* **Observed:** Search no longer finds it, but its words and their positions stay in chunks_fts_data. The complete sentence was put together again (lower case, no punctuation) from airag.db after an orderly stop, and from a backup made after the deletion (VACUUM INTO does not remove it).
* **Impact:** Deleted private text stays on the disk and travels with new backups until FTS5 happens to merge the segments; on an installation where little is indexed that can be indefinitely. Needs access to the database file or a backup; no API returns it. Rated P1: the dialog promises that everything a search knew of the document is deleted, and the owner cannot notice that it is not.
* **Evidence:** Executed on SQLite 3.45.1 and inside airag:rc9 (3.40.1). With a corpus of 20 other documents the text disappeared only after 75 further documents were indexed. 'optimize' removed it on a copy. Same for project deletion and 'delete for good' of a workspace file followed by an index run (review/rc10a/repro/db/deletion_search.py). Run again by the lead reviewer: the sentence was read back from the database file and from a backup made after the deletion.
* **Reproduction:** review/rc10a/repro/db/fts_remains.py; review/rc10a/repro/db/deletion_search.py
* **Recommended correction:** Run the FTS5 command 'optimize' after deletions (or in the hourly clean-up) and on the copy that goes into a backup. The FTS5 option secure-delete needs SQLite 3.42 or newer; the image has 3.40.1.
* **Recommended test:** Delete a document, then search all bytes of airag.db and of a new archive for a unique word.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-052

**Edited, renamed or deleted workspace files stay in search and answers until somebody updates the index; nothing says so**

P1, confirmed defect, confidence high, component: retrieval/service.py, frontend

Files: `backend/airag/api/routes_code.py:70`, `backend/airag/api/routes_code.py:105`, `frontend/static/js/code.js:862`

* **Expected:** After a change made in the application the search uses the new text, or the page and the answer say that the index is behind.
* **Observed:** After PUT /files/content the old text is still found and the new one is not; a strict answer from the old text is 'Confirmed' with the source marked 'current'; a deleted file is still found and cited. The index state reports outdated_documents 0. Uploaded documents are removed at once, and the stored sources of old answers are marked moved/changed/deleted, but only after the next indexing.
* **Impact:** The owner corrects a file and is given the old value, confirmed. The text of a deleted file is still put into the prompt (seen in the recorded request) until the next indexing: for private data this part matters most. Rated P1 because of the deleted file: the owner has removed private text and it still goes to a model.
* **Evidence:** Executed through the API: edit, rename, delete, then search and ask. index_project is only called by the index buttons, 'read again', the command line and the evaluation; no background job. Not named in KNOWN_LIMITATIONS or KNOWN_ISSUES. Run again by the lead reviewer: same result. The prompt that the model got held the text of the deleted file.
* **Reproduction:** review/rc10a/repro/rag/api_findings.py
* **Recommended correction:** Drop or re-read the document on write, rename and delete; or compare size and time of cited files and show 'changed since it was indexed'.
* **Recommended test:** Edit, rename, delete, then search and ask without indexing.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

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

## CLAUDE-003

**Buttons that create something are not guarded: a double click runs a command twice, keeps a specification twice, starts a review twice, opens the code assistant twice**

P2, confirmed defect, confidence high, component: browser interface

Files: `frontend/static/js/code.js:573`, `frontend/static/js/code.js:592`, `frontend/static/js/code.js:667`, `frontend/static/js/code.js:779`, `frontend/static/js/reviews.js:123`, `frontend/static/js/chat.js:113`, `frontend/static/js/specs.js:74`, `frontend/static/js/agent.js:848`

* **Expected:** While a change is on its way the control that sent it cannot send it again, or the server recognises the repetition (as the agent form does with its key).
* **Observed:** Run a command: 2 executions, the command's side effect happened twice; pressing Enter twice does the same. This and New conversation also happened with no added delay at all. Keep this specification: 2 made (700 ms delay). Project memory Add: 2 requests; 2 entries in two runs, 1 in another. Start a review: a double click on 'Check and start' opens two dialogs with the same content; a double click on 'Start review' then starts 2 reviews, a single click starts 1. Commit: one commit is made, but the page also shows the git error of the second request (index.lock exists, or 'git --literal-pathspecs failed'), so a success looks like a failure. Approve plan: one decision, second answer 'this was already decided (approved)'. Ask in the code editor: The guard that RC9 added stands after the list of sessions was loaded. While POST /api/conversations is slow, a second press sends a second one: 2 requests, 2 stored sessions. With a slow list there is 1.
* **Impact:** A command that is not repeatable runs twice; a review with paid models is paid twice; empty duplicates.
* **Evidence:** dup_scan.cjs: 227 double clicks with every request held and dropped; 14 of 42 distinct changing requests were sent twice (that counts requests, not effects). dup_effects.cjs: requests go through, objects counted through the API; three runs with 700 ms, one with 0 ms. Ask in the code editor: Counted in a real browser with a delayed answer.
* **Reproduction:** python run.py dup_effects.cjs Ask in the code editor: Open a file in Code, delay POST /api/conversations by 3 s in the developer tools, press Ask twice, count the sessions.
* **Recommended correction:** One helper for buttons that change something: busy until the answer; a request key for runs, reviews and executions.
* **Recommended test:** Double click on every changing button with a delayed server; count the objects.

## CLAUDE-015

**Passwords and keys in JSON (quoted key names) and other common forms are not blacked out; they reach the index and the model**

P2, confirmed defect, confidence high, component: core/redaction

Files: `backend/airag/core/redaction.py:20-50`, `backend/airag/core/redaction.py:43-47`

* **Expected:** docs/SECURITY_MODEL.md:71: common secret formats are redacted before indexing, in attachments sent to models, and in logs. A password in a JSON configuration file is a common format.
* **Observed:** The assignment pattern needs ':' or '=' directly after the name, so a closing quote after the name ends the match: "password": "..." is never recognised. 0 of 4 assignments with quoted keys were recognised against 4 of 4 without quotes. Of 45 synthetic formats 25 were missed, among them keys of Groq (gsk_; a service that has a preset in the application), GitLab, npm, PyPI, 'Authorization: Bearer', GITHUB_TOKEN=, DB_PASS=, 'token:', and values with a space.
* **Impact:** A JSON password in a project file or attachment is stored in the search index and sent as part of a question to any provider approved for the class of that project; the index reports 0 hidden secrets, so nothing warns the owner. Limited by: the approval of providers per class, and by names of files that are left out (.env, credentials*.json, ...). settings.json or appsettings.json are not among them.
* **Evidence:** review/rc10a/repro/sec/secrets_flow.py: three DEFECT lines (index table, attachment at the model server, retrieved passage at the model server); redactions counted: 0. review/rc10a/repro/sec/redaction_corpus.py: table of 45 formats. The documentation says that not every form is found (docs/rc9/SECURITY_REVIEW.md), but not that JSON is missed altogether. Checked again by the lead reviewer with six lines of the lead's own.
* **Reproduction:** review/rc10a/repro/sec/redaction_corpus.py, review/rc10a/repro/sec/secrets_flow.py
* **Recommended correction:** Allow an optional quote after the name in both assignment patterns; add prefixes of the services that have presets (gsk_) and of common ones (glpat-, npm_, pypi-, xai-), 'Bearer <value>', and names ending in token/pass. Say in the interface that hiding is a help and no guarantee. Rebuild the index afterwards, because stored passages keep their text.
* **Recommended test:** A table of formats with and without quoted keys, and one test through index and attachment to a recording server.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-017

**git push ignores the data class: a local_only project can be pushed without a word**

P2, confirmed defect, confidence high, component: gitops / privacy

Files: `backend/airag/gitops/service.py:529-564`, `backend/airag/api/routes_code.py:470-476`, `frontend/static/js/start.js:95`, `frontend/static/js/code.js:782`

* **Expected:** start.js:95 promises for local_only: 'never leaves this computer, whatever was approved'.
* **Observed:** POST .../git/push of a local_only project answers 200 and the file is at the remote. Neither the server nor the question in the browser mentions the class. The audit entry holds branch and remote name only, not the address.
* **Impact:** A person who relies on the class can publish such data by mistake. Limited by: a token must be configured, the host must be in git_allowed_hosts, main/master/release are refused, and the push must be confirmed. Offline mode does refuse a push before any lookup (checked).
* **Evidence:** review/rc10a/repro/sec/data_class_enforcement.py: push to a local bare repository (test setting git_allow_local_remotes) succeeded and the file was there. The 11 other ways out that were tried sent nothing for local_only (each with a control that did send; three of them in review/rc10a/repro/sec/class_raised_later.py). Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/sec/data_class_enforcement.py
* **Recommended correction:** Refuse a push for local_only (409); for private and sensitive, name the class and the target in the question and in the audit entry. Or change the sentence in the interface and the documentation.
* **Recommended test:** Push of a local_only project is refused and nothing arrives at the bare repository.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-025

**The only live evidence is for local llama.cpp and Ollama: no cloud provider, no notebook service, no GPU or TPU and no second computer was ever tried**

P2, unverified assumption, confidence high, component: providers, notebooks

Files: `docs/rc9/PROVIDER_COMPATIBILITY.md:5`, `docs/rc8/KAGGLE_GPU.md:4`, `docs/rc8/KAGGLE_TPU.md:3`

* **Expected:** Evidence from the real service before private data or money depends on it.
* **Observed:** All tests of OpenRouter, Gemini, Groq, Cloudflare, Kaggle and Colab are simulations written after documentation. This review adds simulations and a comparison with the public documentation, no live evidence. The project says this openly.
* **Impact:** The safety rules that depend on a provider (max_price, cost in the answer, /generation) are unproven; the CUDA build, speed, memory and the kind of TPU on Kaggle are predictions.
* **Evidence:** Documents of the project; this review had no accounts and made no request to an AI provider.
* **Reproduction:** none
* **Recommended correction:** Staged owner trial: free_only at OpenRouter with an account without credit and public data; one notebook in the order of docs/rc8/KAGGLE_GPU.md; compare the costs page with the provider's usage page.
* **Recommended test:** The live tests in tests/live, started by the owner.

## CLAUDE-036

**Files of a deleted project can stay on the disk for ever while the API reports success**

P2, confirmed defect, confidence high, component: project deletion / clean-up

Files: `backend/airag/api/routes_chat.py:194-211`, `backend/airag/ops/datadir.py:345`, `backend/airag/core/context.py:172-181`, `docs/rc7/OPERATIONAL_RUNBOOK.md:23`

* **Expected:** The workspace is deleted with the project; what deleted projects have left 'is removed by itself, at the start and every hour'.
* **Observed:** The row is deleted first, then shutil.rmtree(ignore_errors=True). With a directory without write permission (0555) the answer was 200 {"ok":true} and the file stayed; a second DELETE gives 404. The same after an abrupt end of the process between row and directory. leftovers() knows uploads and patch-backups, not workspaces: 2 of 2 workspaces were still there after a restart and tidy() with files aged seven days.
* **Impact:** Private source code stays unseen and uses space; the owner cannot find or remove it with the application. remove_tree() in agent/workcopy.py already handles read-only directories but is not used here.
* **Evidence:** Executed as a process without CAP_DAC_OVERRIDE (as the container user would be).
* **Reproduction:** review/rc10a/repro/db/workspace_after_project_deletion.py
* **Recommended correction:** Use remove_tree(), report failure, and let the clean-up remove workspaces/p_* without a project row.
* **Recommended test:** Delete a project with a 0555 directory, and kill between row and directory; after tidy() no directory is left.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-037

**Deleting a project destroys an attachment that a continued conversation in another project still uses**

P2, confirmed defect, confidence high, component: attachments / fork / move

Files: `backend/airag/core/conversations.py:140-181`, `backend/airag/api/routes_chat.py:197`, `backend/airag/core/chat.py:300`

* **Expected:** Deleting project P does not touch a conversation in project Q (deleting a conversation takes care of shared attachments; deleting a project should too).
* **Observed:** A continuation (fork) shares the attachment row, which keeps the project of the original. After the fork is moved to Q, asking again fails with 403 'attachment belongs to a different project'. After P is deleted the fork's attachment is gone from disk (404), while its message still names it.
* **Impact:** Silent loss of a file that may be the only copy, in a conversation the user did not delete. Needs attachment + continue + move + deletion of the first project.
* **Evidence:** Executed through the HTTP interface.
* **Reproduction:** review/rc10a/repro/db/attachments_of_forks.py (checks 1, 2)
* **Recommended correction:** Decide ownership of shared attachments by the messages that use them, in project deletion and move as in of_conversation(); or copy the row on fork.
* **Recommended test:** Fork, move, delete the old project: attachment of the fork is still downloadable and usable.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-038

**On an almost full disk a refused patch leaves its files changed, while the answer says that nothing was partially saved**

P2, confirmed defect, confidence high, component: patches / storage full

Files: `backend/airag/workspace/patches.py:874-887`, `backend/airag/api/app.py:29`

* **Expected:** A failed patch changes nothing, or the answer says which files it changed.
* **Observed:** When space runs out while the files are written, the roll-back also needs space (it writes a new file before it replaces) and fails; then the note about that cannot be written to the database either, and its error replaces the detailed message. The answer is 507 'nothing was partially saved'; 4 of 5 files hold the new text; the patch stays 'applying', and Revert says 409.
* **Impact:** The project is in a mixed state and the user is told the opposite. Not a permanent loss: every file was whole, and a new start or a second attempt to apply brought all earlier files back. A file edited in between would be reported as a conflict instead (read in the code, not executed). In 1 of 20 cases the status could still be written ('failed', 500, honest text naming the files); such a patch is not rolled back later, its originals stay in patch-backups without a way to them in the interface.
* **Evidence:** Real tmpfs, 27 amounts of free space from 0.7 to 1.7 MB, patch of 5 files: 19 times 507 with 4 files changed, once 500 with 4 files changed, 7 times nothing changed.
* **Reproduction:** review/rc10a/repro/db/almost_full.py (needs root for the tmpfs)
* **Recommended correction:** Check the free space for backup, new files and roll-back before the first write; keep the PatchError text when the status cannot be written; let recovery also take 'failed' patches with incomplete roll-back.
* **Recommended test:** Sweep the free space; after a refusal all files are as before or the answer names them.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-051

**The image contains a SQLite version with a known, rare fault that can corrupt the database ("WAL-reset")**

P2, suspected defect, confidence medium, component: image / database

Files: `Dockerfile:13`, `backend/airag/db/database.py:72`, `backend/airag/ops/checks.py:72`

* **Expected:** The database library has the correction (SQLite 3.51.3 or later, or 3.50.7, 3.44.6, or a distribution package that lists it), or the program avoids the situation.
* **Observed:** The base image that the Dockerfile pins has SQLite 3.46.1 (Debian package 3.46.1-7+deb13u2). SQLite names 3.7.0 to 3.51.2 as affected, in WAL mode, when two connections to one file write or checkpoint at the same instant. AIRAG uses WAL mode, one connection for each thread and automatic checkpoints, and a command such as a backup or an index run is a further process. preflight reports the version as fine.
* **Impact:** A database that is damaged without a message at the time. SQLite calls it unlikely in common use and could not produce it in the laboratory; other projects have reported real cases. One user makes few simultaneous writes; several users, indexing beside chatting and workers make more. Tested backups limit the loss.
* **Evidence:** Version read in the pinned image itself. Conditions and versions: www.sqlite.org/wal.html, read through a search service, because the site cannot be reached from here. That Debian's package lacks the correction comes from reports of third parties and is not confirmed. No corruption was seen in this review, also not after 15 abrupt ends under load.
* **Reproduction:** docker run --rm <base image of the Dockerfile> python -c "import sqlite3; print(sqlite3.sqlite_version)"
* **Recommended correction:** Use a SQLite with the correction in the image (a newer base image, a built library, or a Python distribution that brings its own), and let preflight and the status page warn for affected versions. Until then: one user at a time during indexing, daily verified backups, a regular integrity check.
* **Recommended test:** A test of the built image that compares sqlite3.sqlite_version with the list of corrected versions.

## CLAUDE-053

**Strict and assisted mode confirm values from the wrong column of Excel sheets, semicolon CSV and TSV files**

P2, confirmed defect, confidence high, component: grounding/evidence.py

Files: `backend/airag/grounding/evidence.py:151`, `backend/airag/grounding/evidence.py:215`, `backend/airag/retrieval/office.py:279`

* **Expected:** A value of a table row is only confirmed for the column it stands in, as for Markdown and comma-separated tables (GROUNDING_ARCHITECTURE.md: the own words of a cell are the row label and the column header).
* **Observed:** The check recognises a table row only by a leading '|', a '---|---' line, or a comma in .csv/.tsv. The XLSX reader writes 'row 2: Bench | 45 | 9 | 21', so no spreadsheet row is ever read as a table; the same holds for ';' and tab. 'The bench costs 9 euros' (9 is the stock) is shown as 'Confirmed'.
* **Impact:** Spreadsheets are the usual home of prices and quantities. A model that slips one column gets the green label in exactly the mode that is meant to stop this. True statements are also withheld more often.
* **Evidence:** Table with 5 articles and 3 value columns; right statements shown / wrong column confirmed / wrong row confirmed: md, comma CSV, DOCX, PPTX 15/15, 0/30, 4/60; XLSX 6/15, 11/30, 6/60; ';' CSV 7/15, 15/30, 5/60; TSV 7/15, 14/30, 2/60; HTML with cells on lines of their own 10/15, 20/30, 4/60; JSON records 5/15, 5/30, 2/60. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/table_columns.py (function level, all formats); review/rc10a/repro/rag/api_findings.py (through the HTTP API)
* **Recommended correction:** Read 'row N: a | b' of an .xlsx as a table row with the first row of the sheet as header; detect ';' and tab for .csv/.tsv (csv.Sniffer on the header, or the reader hands over the delimiter).
* **Recommended test:** One table in every format that parsers.py reads, with every wrong column and every wrong row as statement: same result for all formats.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-054

**Units in capitals (GB, EUR, Euro, kWh) after a capitalised name hide the number: right value withheld, wrong value confirmed**

P2, confirmed defect, confidence high, component: grounding/verify.py

Files: `backend/airag/grounding/verify.py:92`, `backend/airag/grounding/verify.py:93`, `backend/airag/grounding/verify.py:312`

* **Expected:** 'Premium 200 GB' is a name and an amount.
* **Observed:** _NO_UNIT compares units in lower case only, so 'Premium 200' is taken for the name of a series (like 'Hall 14') and 200 disappears from the evidence. Source 'The free account has 5 GB, Premium 200 GB and Business 1000 GB': 'Premium has 200 GB' is withheld ('not in the sources: 200'), 'Premium has 5 GB' is shown as Confirmed. With 'gb' both are judged correctly.
* **Impact:** Price lists and plans are written like this, and every German noun and 'Euro' is capitalised. Right answers are lost and, worse, the neighbour's value is confirmed. Assisted mode labels the right one 'not in the documents' and the wrong one 'supported'.
* **Evidence:** Executed at function level and through POST /api/conversations/{id}/messages with a scripted model; controls with lower-case unit are right. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/api_findings.py; review/rc10a/repro/rag/unit_case.py
* **Recommended correction:** Match the units of _NO_UNIT without regard to case, and treat an unknown word after the number as a reason not to assume a series unless the name occurs with several numbers and no unit.
* **Recommended test:** The three plans with GB/gb, EUR/euros, kWh; a German price list.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-055

**Strict mode calls statements "Confirmed" after comparing words: exchanged must/may/can, a property of another thing and an invented item in a list pass**

P2, design limitation, confidence high, component: grounding/verify.py

Files: `backend/airag/grounding/verify.py:74`, `backend/airag/grounding/verify.py:970`, `backend/airag/grounding/verify.py:98`

* **Expected:** 'may' where the source says 'must' is a different rule and is not confirmed, or the documentation names it.
* **Observed:** Modal verbs are not compared: all 4 pure must/may/can exchanges of the targeted set were confirmed ('Guests must bring a bicycle' from 'Guests may bring a bicycle'), and g212 in the main set. If the question does not name the thing ('Which kayak has a rudder?') and the property is one word, it is confirmed: 'The Heron has a rudder' and 'The Heron is suitable for beginners', both only said of the Otter (2 of 4 in the targeted set; the 2 withheld ones name the thing in the question). Up to 25-34 % unknown words per sentence are tolerated, so one invented word in an enumeration passes: 'celery, milk, mustard and nuts' where the source has no nuts. 'Lund has the most employees, 24' confirmed although Gdynia has 41; 'revenue rose' confirmed if the sentence also contains the other word. 5 of 6 correct relative statements withheld (second xfail test: broad; documented as rc5 limit 14). First xfail ('the long course is 5 km') is nearly isolated: 1 of 8 siblings.
* **Impact:** For rules, contracts and house regulations this is the difference that matters. Not in KNOWN_LIMITATIONS.
* **Evidence:** Labelled case set, frozen before the run. Found by a second reviewer as well: Strict mode confirms a property that only another document gives for another thing. Found by a second reviewer as well: An invented item in a list of three or more is confirmed. Found by a second reviewer as well: Superlatives, opposite directions and rewritten relative amounts are judged by word overlap. With a real 3B model: "The board was going to meet next on 24 September 2025" was confirmed for the question about the meeting after that day, and a comparison of car mileage was confirmed with lines about passenger fares (review/rc10a/repro/rag/leftovers_and_conflicts.py, last cases). In assisted mode it marked at least five false statements as found in the documents, among them "The departure screen shows 'Gate closing' for a sailing that leaves in 20 minutes" and a wave height at an accident that no document gives. With a 1.7B model strict mode showed "At service speed, MV Saltwren can travel approximately 410 litres per hour" as confirmed, and assisted mode confirmed two opposite sentences of one answer (the network is not available, and is available, on MV Saltwren) with the same heading of a document.
* **Reproduction:** review/rc10a/repro/rag/run_grounding_cases.py --cases grounding_cases_targeted.json --show
* **Recommended correction:** Compare the modal class (obligation / permission / ability) of the matched clause like negation.
* **Recommended test:** must/may/can/should pairs both ways.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-056

**Other languages than English: more wrong confirmations, documentation says only that more is withheld**

P2, documentation discrepancy, confidence high, component: grounding

Files: `docs/rc4/KNOWN_LIMITATIONS.md`

* **Expected:** The documentation names the direction of the risk.
* **Observed:** docs say strict mode 'will withhold more' in other languages (not measured). Measured here in German, French and Spanish: main set 6 of 17 false statements confirmed (35 %) and 4 of 18 true ones withheld, against 19 of 130 (15 %) and 19 of 116 in English. Targeted set, built on suspected weak spots: 10 of 21 and 3 of 21.
* **Impact:** Weekdays, antonyms and roles of these languages are not known to the check: 'Der Verleih ist sonntags geschlossen' is confirmed although the source says Monday. A German-speaking owner would trust it.
* **Evidence:** Labelled case sets, frozen before the run; small numbers per language.
* **Reproduction:** review/rc10a/repro/rag/run_grounding_cases.py
* **Recommended correction:** Say it on the mode switch, or do not label answers 'Confirmed' when question or source is not English.
* **Recommended test:** A small set per language with a ceiling.

## CLAUDE-057

**Text files in other encodings than UTF-8/UTF-16 are indexed as garbled text and reported as read without a remark**

P2, confirmed defect, confidence high, component: retrieval/parsers.py

Files: `backend/airag/retrieval/parsers.py:131`

* **Expected:** A file that is not UTF-8/UTF-16 (the only encodings the page names) is either decoded properly or marked.
* **Observed:** decode_text falls back to Latin-1, which accepts every byte. Windows-1252 loses the euro sign, dashes and quotes (control characters); Cyrillic, Shift-JIS and GBK become nonsense; one bad byte in a UTF-8 file turns every umlaut of the file into two wrong characters. State 'indexed', note empty.
* **Impact:** Old Windows and exported CSV files are common in private collections. Words are not found, prices lose their currency, and the documents page shows the file as read.
* **Evidence:** Executed with parse_bytes for UTF-8, UTF-16 with and without BOM, cp1252, cp1251, Shift-JIS, GBK; through the API a cp1252 file has status 'indexed' and no remark. UTF-16 without BOM is refused with a reason. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/parsing_fidelity.py
* **Recommended correction:** Try cp1252 (or a small detector) for the fallback, replace single bad bytes of an otherwise valid UTF-8 file, and set note = 'not UTF-8; read as ...'.
* **Recommended test:** One file per encoding: content right or note present.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-058

**HTML: cells of a table row, definition lists and options run together without a separator**

P2, confirmed defect, confidence high, component: retrieval/parsers.py

Files: `backend/airag/retrieval/parsers.py:155`

* **Expected:** Neighbouring cells stay separate words (as in DOCX/XLSX/PPTX).
* **Observed:** Only block tags and <tr> give a line break; <td>, <th>, <dt>, <dd>, <option> give nothing: '<td>Widget</td><td>12</td><td>34</td>' becomes 'Widget1234'.
* **Impact:** In HTML written without line breaks between cells, numbers merge into false ones and names cannot be found; the page promises 'kept: text'. In the table test every right statement was withheld (0 of 15 shown).
* **Evidence:** Executed, also through the API: searching for 'Bench', '45' or '79' of a compact table finds nothing. Seen again with real models: a timetable in HTML became "B40315:3517:15daily". Strict mode answered "The indexed documents never mention B403", which is false, before any model was asked; the 3B model in assisted mode made a departure at 15:17 out of it.
* **Reproduction:** review/rc10a/repro/rag/parsing_fidelity.py; review/rc10a/repro/rag/table_columns.py
* **Recommended correction:** Add ' | ' (or a tab) for td/th and a line break for dt/dd/option/article/header/footer.
* **Recommended test:** Compact HTML table: every cell is a word of the text.

## CLAUDE-068

**A review becomes 'completed' although a required reviewer failed, after a restart or a second round of the same stage**

P2, confirmed defect, confidence high, component: orchestration/runner.py

Files: `backend/airag/orchestration/runner.py:650-676`

* **Expected:** A failed required reviewer always pauses the review ('a required reviewer failed; fix the provider and resume, or go on without it').
* **Observed:** The decision rests on the in-memory results of one asyncio.gather. The loop reads only steps in 'pending'/'running'. If the server ends (executed with kill -9) after the required step was stored as 'failed' and before the other steps of the stage are done, the failed step is not looked at after the restart: the review ends 'completed' with error None. The same happens without a restart when one step of the round is held back by the cost limit: the 'budget' + 'completed' branch repeats the loop before 'failed_required' is examined, and the second round no longer sees the failed step.
* **Impact:** The owner sees status 'completed' without an error and is never asked to fix the provider or to go on without the reviewer (for example the security reviewer). Mitigation: the step list and one line of the report ('indep / security: failed - ...') still name the missing reviewer.
* **Evidence:** Control case: paused with the message. After kill -9 and restart: completed | None | security: failed. With max_cost_usd and max_parallel 3, no restart: completed | None | security: failed. Reproduced 3 times (2 before, 1 after a restart of the machine). No existing test names 'failed_required'. The lead reviewer read runner.py:650-676 and agrees: only results of the present round are looked at.
* **Reproduction:** review/rc10a/repro/conc/review_required_lost.py
* **Recommended correction:** Before leaving a stage, decide from the database: any required step of this seq in 'failed' that the owner did not release -> pause. Do it before the 'continue' for the budget, too.
* **Recommended test:** Kill/restart test with one failed required step and one running step; budget round test with a failed required step.
* **Checked a second time by the lead reviewer:** the code was read and shows the described behaviour

## CLAUDE-069

**One long write transaction stops the whole server: writes on the event loop wait up to 10 s for the database**

P2, confirmed defect, confidence high, component: db/database.py, core/chat.py, providers/costs.py, orchestration, api

Files: `backend/airag/db/database.py:130-165`, `backend/airag/core/chat.py:604`, `backend/airag/core/chat.py:683`, `backend/airag/core/chat.py:726-755`, `backend/airag/api/routes_chat.py:194-216`, `backend/airag/core/chat.py:594`, `backend/airag/db/database.py:148`, `docs/rc7/OPERATIONAL_RUNBOOK.md:58`

* **Expected:** While one request writes for long, other requests, /healthz and running answers go on.
* **Observed:** async handlers and background tasks call the synchronous SQLite writer on the event loop (BEGIN IMMEDIATE, busy_timeout 10 s). If a thread or another process holds the write lock, the first such write stops the loop until its turn. Deletion of a large project is one single transaction.
* **Impact:** Nobody gets any answer, streams stand still and /healthz does not respond for the length of the write, up to 10 s for each waiting write; then the waiting question ends with 503. No data is lost. The container's health check (5 s limit, 3 failures 30 s apart) would normally not restart anything. The realistic trigger inside AIRAG is the deletion of a large project; the time on the 2015 laptop was not measured and is expected to be longer. Would be P3 if projects stay below about 10,000 passages (5,599 passages: no stall above 0.1 s).
* **Evidence:** Deletion of a project with 59,640 passages (database 249 MB) while a question was sent: 7.9 s, longest /healthz 7.1 s (busy machine, load about 18); second run 4.6 s, longest 4.2 s (load below 8). p50 stayed at 2-3 ms. External writer for 5 s: longest /healthz 4.8 s; for 14 s: 10.3 s in both runs and one question ended 503. Without a write on the loop at that moment (index 400 documents, upload 45 MB, delete 5,599 passages) /healthz stayed below 0.3 s. Found by a second reviewer as well: While another write transaction runs, a question stops the whole server.
* **Reproduction:** review/rc10a/repro/conc/latency_locked.py
* **Recommended correction:** Delete large projects in small transactions (by document), and move the writes of async code to a thread (or use a short busy timeout with a retry off the loop).
* **Recommended test:** Hold the write lock in a thread, send a question, and assert that /healthz answers within 1 s.

## CLAUDE-082

**Saving an older provider or project form gives back a permission that was withdrawn in another tab**

P2, confirmed defect, confidence high, component: browser interface / settings

Files: `frontend/static/js/providers.js:376`, `frontend/static/js/providers.js:367`, `frontend/static/js/routing.js:124`, `backend/airag/api/routes_providers.py:95`

* **Expected:** A form that was opened before somebody else changed the same entry is refused, or the difference is shown, as it is for files (expected_sha256).
* **Observed:** Tab B takes 'private' away from a provider and switches it off; tab A, whose form is older, only changes the name and saves: approved_classifications is again [public, private], enabled is true, and the page says 'Saved'. No dialog has to be open beforehand: a provider page that was merely loaded earlier is enough, and an approval of private data for a cloud provider, 'may cost' instead of 'free only' and the switch 'enabled' came back without the question 'May such data leave this computer?', because that question compares with the old copy in the page (providers.js:367). Same for a project whose settings dialog was open: B sets local_only, A renames it, the class is public again.
* **Impact:** The control that decides what may leave the computer, or cost money, is silently undone. Needs an administrator with two tabs or devices and an older page, so it is rated P2; the direction (towards less protection, without a word) would justify P1 if the instance has more than one administrator. That a private text was then really sent was not tried; the approval was read through the API.
* **Evidence:** review/rc10a/repro/ui/tabs.cjs (two real tabs) and review/rc10a/repro/ui/stale.cjs (cloud provider at an invented address, change made through the API in the meantime). After the rename: approved [public, private], rule may_cost, enabled true. Both run again after the restart with the same result. The lead reviewer read routes_providers.py:95-118 and agrees: the whole record is written, with no version to compare.
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/tabs.cjs; python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/stale.cjs
* **Recommended correction:** Send a version with the form (or only changed fields) and refuse with 409; show the difference.
* **Recommended test:** Two sessions edit one provider and one project; the later save of an older form must not restore an approval.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-083

**A failing server at sign-in or at page load is shown as wrong credentials or as signed out**

P2, confirmed defect, confidence high, component: browser interface / sign-in

Files: `frontend/static/js/app.js:23`, `frontend/static/js/app.js:59`

* **Expected:** 'No connection' or 'the server does not answer', and a new attempt when it is back.
* **Observed:** No connection, HTTP 500 and a proxy's 503 at sign-in all say 'Sign-in failed.'. A page loaded with a valid session while /api/auth/me answers 503 shows the sign-in form and still does 6.5 s after the server is back.
* **Impact:** The owner of a headless laptop, whose server is restarting, doubts the password, although it is right.
* **Evidence:** review/rc10a/repro/ui/sessions.cjs
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/sessions.cjs
* **Recommended correction:** Treat only 401 as signed out; otherwise failed() with retry.
* **Recommended test:** Start the page while the server is down, bring it up, expect the page.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-084

**After signing out and in again in one tab, every other tab is refused with 'CSRF token missing or invalid' until it is loaded again**

P2, confirmed defect, confidence high, component: browser interface / session

Files: `frontend/static/js/api.js:2`, `frontend/static/js/app.js:23`, `backend/airag/api/deps.py:55`

* **Expected:** The tab fetches the token of the present session once and repeats the request, or tells the person to load the page again.
* **Observed:** Sending and every other change fail in the first tab with that text, also at the second try. The typed message stays in the field.
* **Impact:** An ordinary situation with two tabs ends in a technical message that names no way out. No data is lost.
* **Evidence:** review/rc10a/repro/ui/sessions.cjs
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/sessions.cjs
* **Recommended correction:** On 403 for the token: read /api/auth/me once, retry once.
* **Recommended test:** Two tabs, sign out and in in one, send in the other.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-085

**A conversation open in two tabs: the question goes to another provider than the page shows**

P2, confirmed defect, confidence high, component: browser interface / chat

Files: `frontend/static/js/chat.js:567`

* **Expected:** The provider and class shown beside the field are the ones that are used, or the page says that they changed.
* **Observed:** Tab B changed the provider to 'slow'. Tab A still showed 'llm', sent, and 'slow' answered. New messages of the other tab are not shown either until something is sent.
* **Impact:** The page misinforms about where a text goes. The server's own check of classes still holds.
* **Evidence:** review/rc10a/repro/ui/tabs.cjs
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/tabs.cjs
* **Recommended correction:** Send the provider and class the page shows; refuse if they differ.
* **Recommended test:** Two tabs, change in one, send in the other.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-092

**The last decision does not say that other files of the project were changed during the run**

P2, confirmed defect, confidence high, component: coding assistant: final decision

Files: `backend/airag/agent/service.py:528`, `backend/airag/agent/service.py:1333`, `backend/airag/agent/workcopy.py:194`, `frontend/static/js/agent.js:557`

* **Expected:** If the person changed any file of the project since the run began, the last decision names these files and offers to take them over and to run the tests again, because the tests ran without them.
* **Observed:** Only files that the assistant changed as well are compared. A new module and its test, written by the person during the run, are not mentioned (drift is an empty list, so the button "Take my changes over" is not shown). The result is applied, and the run ends with "tests passed: 3 passed, 0 failed", although a test of the project fails afterwards.
* **Impact:** The person believes in a tested result that was never tested together with their own work. Nothing of theirs is overwritten. The run can be long with a local model, so parallel work is likely.
* **Evidence:** review/rc10a/repro/agent/other_file.out: the person's test passes with the old program and fails after the result was applied; the application names no file. The same function without the restriction to the changed files finds both files. If take_over is called first, the application runs the tests with them, finds the failure (3 passed, 1 failed) and applies nothing.
* **Reproduction:** python review/rc10a/repro/agent/other_file.py; also the last case of review/rc10a/repro/agent/person.py
* **Recommended correction:** Compare all files for the last decision (copies.drift(run) without a list). Keep the refusal for files that both sides changed. For the others show a notice with the names and offer the existing take-over with a new run of the tests.
* **Recommended test:** Change a file that the assistant did not touch, while the run waits for the last decision. Expect its name in the approval, and after the take-over a new run of the tests.
* **Checked a second time by the lead reviewer:** the code was read and shows the described behaviour

## CLAUDE-093

**"Every requirement is verified" although the new part was not made, if the sentence also asks for compatibility**

P2, confirmed defect, confidence high, component: coding assistant: evidence for a requirement

Files: `backend/airag/agent/evidence.py:487`, `backend/airag/agent/requirements.py:349`

* **Expected:** A point that asks for something new is verified only by a test that failed without the change. If no test contains a name that the point asks for, the state is "look at it", as it is for all other points.
* **Observed:** A sentence such as "Give `price` an optional parameter `express` ..., but existing calls must keep working" becomes one point of the type compatibility. For this type a test that passes before and after the change is enough. The test only called the old form, the change was one word in a comment, and the run ended with "Every requirement is verified. 1 of 1 requirements are verified." The check for missing names is made for other proofs, not in this branch.
* **Impact:** This is the strongest statement of the assistant, and it is false here. Two signs work against it: a warning at the approval of the tests ("no test looks at express"), and the sentence "No test is new and none failed before". The last decision has no warning. It needs a weak test, a change that misses the point, and a mixed sentence. In the quick strategy without tests from the task it did not happen.
* **Evidence:** review/rc10a/repro/agent/compat.out (standard strategy) and the first line of review/rc10a/repro/agent/points.out. In both the separate acceptance tests fail. With a real 3B model the page also said once "4 of 4 requirements are verified" (task t2-feature, CODING_AGENT_REPORT.md) while the separate acceptance test fails. That is not this gap: the model's own tests did not look at every case, probably a rounding error; the program of the model was not kept. It shows how far the sentence can be from a correct program.
* **Reproduction:** python review/rc10a/repro/agent/compat.py; python review/rc10a/repro/agent/points.py
* **Recommended correction:** In the branch for compatibility, return "look" if names of the point are in no test (the value `missing` is there already). Better: split "..., but existing ... must ..." into two points.
* **Recommended test:** One mixed sentence, a test that passes before and after, and a change that does nothing: the level must not be "verified".
* **Checked a second time by the lead reviewer:** the code was read and shows the described behaviour

## CLAUDE-110

**"The documents disagree here" is more often wrong than right: different periods, different things**

P2, confirmed defect, confidence high, component: evidence check / conflicts

Files: `backend/airag/grounding/conflicts.py:57`, `backend/airag/grounding/conflicts.py:100`, `backend/airag/grounding/answer.py:381`

* **Expected:** A contradiction is reported only between two values for the same thing at the same time.
* **Observed:** "Next meeting: 24 September 2025" and "Next meeting: 18 March 2026" from the minutes of two meetings, and passengers in 2024 against passengers from January to June 2025, are reported as a contradiction, although the question names the year or the meeting.
* **Impact:** The note stands in the answer as the application's own statement and says something untrue about the owner's documents. False notes teach the reader to ignore the true ones, which are useful: with outdated documents they are often the only hint.
* **Evidence:** 138 held-out questions, notes at 9 answers, the same in strict and assisted mode because no model is involved: 3 justified (ho-conf-01, ho-dup-06, ho-outd-02), 6 not (ho-numeric-01, ho-date-05, ho-ambig-01: speed of a ship against a limit for wind, ho-ambig-02: three different cranes, ho-code-03: two different exit codes, ho-code-04: notice after 15 minutes against vouchers after 90). 14 questions of the set are about conflicting or outdated documents; two of them got a note. KNOWN_LIMITATIONS (RC4, no. 5) names contradictions that are missed, not false ones.
* **Reproduction:** review/rc10a/repro/rag/leftovers_and_conflicts.py, cases 'next meeting' and 'passengers'; the others with the held-out documents
* **Recommended correction:** If the question names a year or a date, compare only passages of that period, taken from the sentence, the heading or the file name; without a period in the question say "different values in different documents" and give the dates of the documents.
* **Recommended test:** Both cases of the script, and one true contradiction for the same year that must still be reported.

## CLAUDE-112

**Strict mode withholds half of the right answers of real models: 36 % right with a 3B model, assisted mode 69 %**

P2, design limitation, confidence high, component: evidence check / strict mode

Files: `backend/airag/grounding/verify.py`, `backend/airag/grounding/answer.py`, `docs/rc9/EVALUATION_RESULTS.md:37`, `docs/rc9/KNOWN_LIMITATIONS.md:30`

* **Expected:** A person who asks simple questions about own documents gets a right answer in strict mode in most cases, or the documents say how often not, and what else to do.
* **Observed:** 117 held-out questions with an answer. The model's draft was right 73 times by the automatic rule; strict mode showed 35 of these as right answers, 2 with a false note of a contradiction, and withheld or cut 36. None of 22 questions in other words, over several documents or with several steps was answered. After reading: strict 42 of 117 right (28 to 45 %), assisted 81 (60 to 77 %); only strict right 5, only assisted 44. Typical reasons: "does not state this about ferry, isles" for the managing director of the Kharrow Isles Ferry Trust, "says this about running, not about mv", "true according to the sources, but it does not answer the question" for the right shoal.
* **Impact:** Strict mode does protect: 4 answers stated something wrong, against 18 in assisted mode, and it handled 19 of 21 questions without an answer well, against 15. But an owner who uses it daily gets "I can't answer this" for things that stand in the documents. The page and KNOWN_LIMITATIONS call it experimental and say that it withholds many right answers; EVALUATION_RESULTS gives the reason as models that are too small, while here half of the right drafts of a 3B model were lost in the check itself.
* **Evidence:** review/rc10a/rag: evaluate.py, drafts.py, totals.py, human_reading.json, samples_reading.json. All 117 questions with a 3B model, one run. A sample of 29 with a 7B model: the better model did not help, 7 right in strict and 21 in assisted mode, 12 of 21 right drafts lost in the check. A 1.7B model: 6 and 9 right. Invented documents.
* **Reproduction:** review/rc10a/rag/evaluate.py answers --mode strict with a local model, then score, drafts.py and totals.py (review/rc10a/README.md)
* **Recommended correction:** Words that only name the kind or the owner of a thing (MV, Trust, ferry, the project's own name) should not count as another subject; show withheld sentences closed but visible in the answer, not only in the evidence box; give the measured numbers in the documents. Recommend assisted mode with a look at the passages for daily use.
* **Recommended test:** The stored drafts of this run as fixed cases: the share of right drafts that are shown must not fall, and no wrong one may be added.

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

## CLAUDE-007

**check-config accepts numbers and names with which the application fails, or silently finds nothing**

P3, confirmed defect, confidence high, component: configuration

Files: `backend/airag/config.py:335`, `backend/airag/config.py:392`, `backend/airag/auth/ratelimit.py:48`, `backend/airag/core/logging.py:94`

* **Expected:** validate_settings refuses values that cannot work, as it does for ports, output limits and sandbox limits; `airag check-config` is the documented step before every restart.
* **Observed:** Accepted without error or warning: api_rate_per_minute = 0 (every changing request answers 500, IndexError in the limiter), login_max_failures = 0 (login answers 500), session_idle_hours = 0 (signed out at once), log_level with an unknown name (server ends with a traceback at the start), retrieval.top_k = 0 or context_token_budget = 0 (assisted questions get no source, without a message), top_k = -3 (question answers 500), chunk_chars = 0 with chunk_overlap_chars = -1 and hash_dim = 0 (index run answers 500), max_file_bytes = 0 (documents are not indexed, 0 errors).
* **Impact:** A typing mistake in .env passes the check and is found by symptoms. The silent ones matter most: answers without sources look like a model or search problem. 0 is a natural way to try to say 'no limit' (AIRAG_CPUS=0 means exactly that in the same file).
* **Evidence:** Executed: 10 of 10 tried cases accepted and changed the result against the defaults (login, new project, upload, index, question, search through the HTTP interface). `airag check-config` with AIRAG_LOG_LEVEL=verbose: 'ok', exit code 0; `airag serve` with the same: ValueError: Unknown level: 'VERBOSE'.
* **Reproduction:** Run review/rc10a/repro/arch/config_values_not_checked.py (AIRAG_SRC=<checkout>)
* **Recommended correction:** One table of ranges for all numeric settings, applied in validate_settings; log_level from the known names.
* **Recommended test:** Parametrised: every numeric setting with -1 and 0 is refused, or is listed as having a meaning.

## CLAUDE-008

**Settings that are accepted and do nothing; log_prompts even announces that prompts will be logged**

P3, confirmed defect, confidence high, component: configuration

Files: `backend/airag/config.py:154`, `backend/airag/config.py:155`, `backend/airag/config.py:360`, `backend/airag/config.py:403`, `backend/airag/core/chat.py:217`, `backend/airag/sandbox/spec.py:57`, `configuration/airag.toml.example:74`, `backend/airag/config.py:403-404`, `docs/DEPLOYMENT.md:107`, `.env.example`

* **Expected:** A documented setting has an effect, or is refused.
* **Observed:** log_prompts: handed to ChatService and never read, while check-config warns 'confidential prompts will be written to logs' and SECURITY_MODEL, DEPLOYMENT, .env.example and airag.toml.example describe it. sandbox.network = 'bridge' with allow_network = true: validated and in the example file, but a command still gets network 'none' unless the single request asks. telemetry and memory_target_mb: no reader outside config.py.
* **Impact:** All four fail in the safe direction (nothing is logged, no network), so no leak. An owner who switches log_prompts on to find a problem gets nothing and no explanation, and the security model describes a behaviour that does not exist.
* **Evidence:** Search of all backend modules without config.py: log_prompts 4 mentions, all of them only hand it on; telemetry 0; memory_target_mb 0. build_spec(SandboxSettings(network='bridge', allow_network=True)).network == 'none'. Found by a second reviewer as well: log_prompts has no effect, although the program warns and the documentation says that prompts are logged.
* **Reproduction:** Run review/rc10a/repro/arch/settings_without_effect.py (AIRAG_SRC=<checkout>), parts 1 and 2
* **Recommended correction:** Remove telemetry, memory_target_mb, log_prompts and sandbox.network, or implement them; correct the four documents. Keep accepting the old names with a warning, because unknown names in the TOML file may be refused.
* **Recommended test:** A test that every field of Settings is read somewhere outside config.py.

## CLAUDE-010

**Folders called build, env, target, vendor, dist or coverage are left out of the search, and nothing says so**

P3, confirmed defect, confidence high, component: retrieval / workspace

Files: `backend/airag/retrieval/service.py:63`, `backend/airag/retrieval/service.py:153`, `backend/airag/agent/workcopy.py:26`, `backend/airag/workspace/service.py:86`

* **Expected:** The Documents page or the result of a run says which folders were not read (that page exists for this: 'state, reasons').
* **Observed:** About 30 folder names, the project's .gitignore and files with credential-like names are skipped by the walk before counting. The result says seen 1, indexed 1, skipped 0, errors 0, total 1 for a project with six files. The file tree shows the folders, and the coding agent copies them: three parts of the application use three different lists (19 names are only in the list of the search).
* **Impact:** Silent incompleteness: a question about a rule in vendor/rules.md is, by the code of the strict mode, answered with 'no result' or 'not mentioned', which reads as a fact about the project. Names like env, target, build and coverage are plausible for documents, not only for generated files.
* **Evidence:** Executed with six folders: found docs; left out build, env, target, vendor, coverage; the paths appear neither in the result nor in the state of the index. The word 'exclud' and the names of folders do not occur in documents.js or code.js; the only document that mentions exclusions is SECURITY_MODEL.md, for credential files. retrieval.extra_excludes can add names; no setting removes one.
* **Reproduction:** Run review/rc10a/repro/arch/folders_left_out.py (AIRAG_SRC=<checkout>)
* **Recommended correction:** Count and list the folders and files that were left out (first N with the reason: built-in list, .gitignore, credentials) in index_state and on the page; one shared list for the three places; a setting to allow a name.
* **Recommended test:** Index a project with vendor/ and a .gitignore: the state names both.

## CLAUDE-011

**The deployment guide sends the owner to .env.example for 'every variable'; 98 of 107 settings are not in it, 56 are explained nowhere**

P3, documentation discrepancy, confidence high, component: documentation / configuration

Files: `docs/rc7/DEPLOYMENT_GUIDE.md:55`, `airagctl:376`, `.env.example:1`, `configuration/airag.toml.example:1`

* **Expected:** The guide, and the header that airagctl writes into every .env ('Every setting: .env.example and docs/rc7/DEPLOYMENT_GUIDE.md'), lead to a complete list.
* **Observed:** 9 of 107 settings are in .env.example, 50 in airag.toml.example, 16 in a current document, 56 in none of the three. Among the 56: all 17 [agent] settings, api_rate_per_minute, login_window_s, log_file, log_retention_days, retrieval.extra_excludes and max_file_bytes, the ceilings of the sandbox, worker_lease_s.
* **Impact:** The owner cannot find the limits that decide how long an agent run may work or why a large file is skipped, except in the source.
* **Evidence:** Counted by a script against the dataclasses of config.py; current documents are all Markdown files except docs/audit and docs/rc3 to rc8, plus the deployment guide.
* **Reproduction:** Run review/rc10a/repro/arch/settings_vs_docs.py (AIRAG_SRC=<checkout>) -v
* **Recommended correction:** Generate a settings reference from config.py (name in .env, name in TOML, default, meaning) and check it in CI; correct the two sentences.
* **Recommended test:** Every field of Settings occurs in the reference.

## CLAUDE-013

**The size of the program is hidden by long lines, and the decisive rules sit in a few very large functions**

P3, design limitation, confidence high, component: whole code base

Files: `backend/airag/agent/engine.py:1`, `backend/airag/agent/briefing.py:1`, `backend/airag/grounding/verify.py:1`, `backend/airag/core/prompt.py:1`, `backend/airag/agent/service.py:1`, `frontend/static/js/providers.js:252`

* **Expected:** One owner, or the next assistant, can change a rule and foresee what it affects.
* **Observed:** 47,620 lines of Python become 67,937 with ruff's formatter at 100 columns (x1.43); 7,641 lines of JavaScript become 21,026 with prettier (x2.75, longest line 540 characters, 57 % of all characters in lines over 110). 184 of 2,560 functions have a cyclomatic complexity over 20, 44 over 40; the highest: Briefing.for_work 133, Verifier.check_claim 117, build_prompt 105. 18 files have a maintainability index of 0. 12 of the packages import each other in one circle, so no part can be tested, replaced or left out alone.
* **Impact:** The project's own count says that most of the 45 mistakes of the last four reviews had been made by corrections. That fits this structure: the functions with the most branches are the ones that were corrected most (grounding, agent, chat). Not a defect today; it is the main reason to expect that corrections after this review will also bring new ones.
* **Evidence:** ruff format and prettier on copies; radon cc and mi; review/rc10a/repro/arch/import_graph.py. Counter-evidence: no circle when modules are loaded, 0.07 % repeated code (jscpd, 60 tokens), few dead parts, 82 % as many lines of tests as of code.
* **Reproduction:** Run review/rc10a/repro/arch/import_graph.py (AIRAG_SRC=<checkout>); numbers and commands in NOTES.md
* **Recommended correction:** Not now. Before the next feature: one formatting commit without other changes, then divide the ten largest functions along the cases that tests already name. See the roadmap in NOTES.md.
* **Recommended test:** A limit in CI for new functions (ruff C901) with the present ones as exceptions.

## CLAUDE-016

**Redaction changes ordinary code and prose, so models see altered programs**

P3, confirmed defect, confidence high, component: core/redaction

Files: `backend/airag/core/redaction.py:41-48`, `backend/airag/core/redaction.py:33`, `backend/airag/core/redaction.py:24`, `backend/airag/agent/proposal.py:343`

* **Expected:** Text without a secret is indexed and sent as it is.
* **Observed:** 13 of 25 ordinary lines were changed, for example 'password = get_password_from_user()', 'self.password = password_hash', "api_key = os.environ['API_KEY']" (becomes unbalanced), 'secret_santa = participants[0]', and a Python name that begins with s_ and has more than 40 characters.
* **Impact:** Search and answers about code for signing in or configuration are worse, and the coding agent cannot replace a whole file with such lines. The file itself is not harmed: a proposal that contains the replacement text is refused (agent/proposal.py:343, read, not run by this script).
* **Evidence:** review/rc10a/repro/sec/redaction_corpus.py, second table. The 25 lines were chosen to look like secrets, so the share says nothing about how often this happens in real code.
* **Reproduction:** review/rc10a/repro/sec/redaction_corpus.py
* **Recommended correction:** For assignments without quotes, skip values that look like code: a call, an attribute, an index, or a name without digits. Bound the s_/wk_/we_ pattern to the exact length of the application's own tokens.
* **Recommended test:** The list of ordinary lines must come out unchanged.

## CLAUDE-018

**Every normal user can push with the owner's one GitHub token**

P3, design limitation, confidence high, component: gitops / authorization

Files: `backend/airag/gitops/service.py:546-557`, `backend/airag/api/routes_code.py:474-476`, `backend/airag/config.py:168-171`

* **Expected:** A credential of the installation is used only by administrators, or the documentation says who can use it.
* **Observed:** The route asks for any signed-in user. A push by a normal user got the token from AIRAG_GITHUB_TOKEN. There is no setting per user and no note in the documentation.
* **Impact:** Once a second person has an account and the token is set, that person can write branches (not main/master/release) to every repository the token can write to, in the owner's name on GitHub. The token itself is not shown to them, and only goes to hosts of git_allowed_hosts.
* **Evidence:** review/rc10a/repro/sec/logging_and_shared_token.py; the call of git was replaced by a recorder, nothing was contacted. The remote was set directly in the repository; cloning over the interface sets the same one.
* **Reproduction:** review/rc10a/repro/sec/logging_and_shared_token.py
* **Recommended correction:** Allow the push to administrators, or to users who have been given it. Until then: a fine-grained token for a single repository, or none.
* **Recommended test:** A normal user gets 403 for a push with the token of the installation.

## CLAUDE-026

**An estimated cost uses a list price that is not known to apply: any age without a budget, and the asked model's price when another model answered**

P3, confirmed defect, confidence high, component: cost accounting

Files: `backend/airag/providers/openai_compatible.py:528`, `backend/airag/providers/openai_compatible.py:530`, `backend/airag/providers/costs.py:254`

* **Expected:** COST_CONTROLS.md: 'estimated' is the counted tokens times the price from the list; unknown is never shown as zero. The code says 'A price that was right an hour ago vouches for nothing'.
* **Observed:** (a) may_cost without a budget: a price list read 5 days earlier (price 0) is still used; the request is booked as advertised_zero, $0, while the present list says $0.04. (b) The answer names another model ('dear', $0.04 by the same list) than the asked one ('cheap', $0): booked as advertised_zero $0 for 'cheap', also with a budget.
* **Impact:** The costs page can say 'free, says its price list' for a request that was charged. Limited: only for a provider that lists prices but reports no cost in its answer; OpenRouter documents that it always reports the cost, and then that number is used. After a restart the price is unknown, not old.
* **Evidence:** Executed, simulated provider: 'price list 5 days old says 0 ... kind=advertised_zero usd=0.0 (lists fetched: 1)'; 'asked cheap, the answer names model dear -> kind=advertised_zero usd=0.0 model=cheap'.
* **Reproduction:** review/rc10a/repro/prov/cost_records.py, lines 1 and 2
* **Recommended correction:** Without a fresh list (PRICE_MAX_AGE_S) record 'unknown' or say the age of the list; compare the model named in the answer with the asked one (same_model) and use its price or 'unknown'.
* **Recommended test:** One request with an old list and one whose answer names another model: neither may be advertised_zero.

## CLAUDE-027

**The amount held against a budget can be far too low: prices per picture, conditional price overrides and digit-heavy text are not counted**

P3, confirmed defect, confidence high, component: cost accounting

Files: `backend/airag/providers/openai_compatible.py:258`, `backend/airag/providers/openai_compatible.py:855`, `backend/airag/providers/costs.py:101`, `backend/airag/providers/costs.py:107`

* **Expected:** COST_CONTROLS.md: 'The size of a prompt is estimated high ... a budget can be exceeded by a little.'
* **Observed:** _price_of reads only prompt, completion and request. A list with image = $0.50 and a daily budget of $0.10: a request with two pictures was sent with $0.006 held (3000 tokens per picture), and booked as $0.002 because the answer named no cost. max_price sent to OpenRouter with a budget has no 'image' key either. Text of 20,000 digits is counted as 10,000 tokens; if the provider charges one token per digit, $0.1003 were held and $0.2001 spent against a budget of $0.12.
* **Impact:** A budget can be exceeded by one request by a factor, not by a little. A cost that the provider reports is booked correctly afterwards, so the next request is stopped. OpenRouter also documents 'overrides' (long-context and peak-hour prices), internal_reasoning and cache-write prices; none is considered.
* **Evidence:** Executed, simulated provider. The price fields were read in OpenRouter's public documentation (guides/overview/models, provider-selection) during this review. That some tokenizers write one token per digit is general knowledge, not measured here.
* **Reproduction:** review/rc10a/repro/prov/cost_records.py line 3; review/rc10a/repro/prov/budgets.py line 'DEFECT 20,000 digits'
* **Recommended correction:** Hold the price of pictures; send max_price.image with a budget; treat a price list with keys that are not understood (overrides, ...) as 'no price known' when a budget is set, or use the highest; count digits as one token each; correct the sentence in the documentation.
* **Recommended test:** A budget with a price per picture and with an overrides entry: the request must be refused or fully held.

## CLAUDE-028

**Gemini: token counts that cannot be read become 0 and the cost is booked as 'estimated $0' instead of unknown**

P3, confirmed defect, confidence high, component: Gemini adapter, cost accounting

Files: `backend/airag/providers/gemini.py:361`

* **Expected:** Missing or unreadable is unknown, never zero (COST_CONTROLS.md); the OpenAI-compatible adapter does that for the same values.
* **Observed:** usageMetadata with promptTokenCount '1000' (text), null or -1000 gives 0 tokens; with owner prices the record is estimated with $0.0 (strings, null) or too low (negative). Only a missing promptTokenCount is treated as unknown.
* **Impact:** The ledger and a budget count nothing for such an answer. The documented form of the field is an integer, so this needs a changed or faulty server; that is why it is minor.
* **Evidence:** Executed: {'promptTokenCount': '1000', 'candidatesTokenCount': '1000'} -> estimated 0.0 with 0 + 0 tokens; the same strings at the OpenAI-compatible adapter -> unknown.
* **Reproduction:** review/rc10a/repro/prov/provider_faults.py, line 'gemini usage as strings'
* **Recommended correction:** Return None for a present but unreadable count, so that tokens_of() gives unknown.
* **Recommended test:** Parametrise the usage tests over both adapters.

## CLAUDE-029

**Unknown costs at OpenRouter are looked up only for free_only providers; the documentation says it without that condition**

P3, documentation discrepancy, confidence high, component: cost accounting

Files: `backend/airag/providers/openai_compatible.py:521`, `backend/airag/providers/openai_compatible.py:543`, `docs/rc9/COST_CONTROLS.md:41`

* **Expected:** COST_CONTROLS.md, How it works, 3: 'A cancelled answer has no cost in it. OpenRouter tells it afterwards; AIRAG asks for it before the next request (GET /generation).'
* **Observed:** With free_only the question is asked; with may_cost, with or without a budget, it is never asked and there is no other way to ask. The name of the answer is stored all the same.
* **Impact:** For the owner who pays, cancelled answers stay 'unknown' for good; with a budget the full reservation stays used until the day or month ends.
* **Evidence:** Executed: free_only -> asked 1 time, the cost is found; may_cost -> asked 0 times, two records stay unknown; the same with a budget of $5.
* **Reproduction:** review/rc10a/repro/prov/cost_records.py, last three lines
* **Recommended correction:** Look up in _reserve for every OpenRouter entry, or say in the document that it holds for free_only only.
* **Recommended test:** The cancelled-answer test with may_cost.

## CLAUDE-030

**scripts/validate_provider.py ignores the connection switch, the decision about costs and the daily limit**

P3, confirmed defect, confidence high, component: operator script

Files: `scripts/validate_provider.py:80`

* **Expected:** COST_CONTROLS.md: AIRAG_CONNECTIONS applies to the application; 'The HTTP client itself refuses a request without a record'. The configuration example tells the owner to run this script first.
* **Observed:** The script builds the adapter without registry, ledger and switches. With AIRAG_CONNECTIONS=this_computer and a provider declared private_remote it sent a prompt and reported success. For a cloud provider it needs no decision, writes no record, and counts nothing.
* **Impact:** Only invented text is sent, and only when an operator starts it with --generate. But the request appears nowhere on the costs page, and offline mode does not hold for it. 'airag provider-check' goes through the registry and obeyed in the same test.
* **Evidence:** Executed: 'private_remote, AIRAG_CONNECTIONS=this_computer: exit 0, 1 POST with a prompt left' (to a recorder on 127.0.0.1).
* **Reproduction:** review/rc10a/repro/prov/ways_around.py, lines 1 and 2 (control)
* **Recommended correction:** Read AIRAG_CONNECTIONS and refuse; require --free-only or --may-cost for a cloud provider with --generate; say in the output that the request is not on the costs page. Or replace it by 'airag provider-check'.
* **Recommended test:** Run the script with the environment variable and a recorder.

## CLAUDE-031

**trust_env_proxy = true is accepted for a 'local' provider and hands local_only text to the proxy, also in strict offline mode**

P3, confirmed defect, confidence high, component: provider settings, data classes

Files: `backend/airag/providers/openai_compatible.py:461`, `backend/airag/providers/registry.py:213`, `backend/airag/providers/registry.py:555`

* **Expected:** local_only data 'must never leave hardware the operator controls'; this_computer: 'nothing but this computer'.
* **Observed:** With trust_env_proxy = true, HTTP_PROXY in the environment and no matching NO_PROXY, a local_only question to http://127.0.0.1 went to the proxy, with the connection mode this_computer. No check, no warning; the current documentation does not name the setting.
* **Impact:** Needs an explicit, unusual setting of an administrator (the default is false for local and private_remote), so it is no accident of a normal installation. The offline check looks at the target host only.
* **Evidence:** Executed: the recorder that played the proxy received POST http://127.0.0.1:9/v1/chat/completions with the synthetic text.
* **Reproduction:** review/rc10a/repro/prov/ways_around.py, last two lines
* **Recommended correction:** Refuse trust_env_proxy = true for locality local (validate_provider_config), and for private_remote in the offline modes; document the setting.
* **Recommended test:** Saving such an entry is refused.

## CLAUDE-032

**Connected workers: a job whose claim answer was lost is renewed by the same worker's heartbeat and never given to another one**

P3, confirmed defect, confidence high, component: worker broker (experimental worker mode)

Files: `backend/airag/workers/broker.py:171`, `backend/airag/workers/broker.py:393`

* **Expected:** The lease (60 s) ends when nobody works on a job, and it is queued again (module description, 4).
* **Observed:** heartbeat() renews every job leased to the worker, whether the worker knows of it or not, and the reaper expires only queued jobs by their deadline. After a lost answer to POST /jobs/claim the worker goes on, and 1770 s later the job is still 'leased', attempts 1, while a second worker waits. If the first worker is gone, the second one gets it after 120 s.
* **Impact:** The person waits until job_deadline_s (1800 s in the example configuration) and then gets a time-out. No loss and no double answer. Worker mode is off by default and is not for the free notebook services.
* **Evidence:** Executed with the real broker and a clock moved by hand.
* **Reproduction:** review/rc10a/repro/prov/worker_lost_claim.py
* **Recommended correction:** Let the heartbeat name the jobs that the worker really works on and renew only those; or renew only after the first event of a job; expire leased jobs at their deadline too.
* **Recommended test:** The control case with a living worker that ignores the claim.

## CLAUDE-039

**Attachments can outlive every conversation, unreachable in the interface and unknown to the clean-up**

P3, confirmed defect, confidence high, component: attachments

Files: `backend/airag/api/routes_chat.py:362-376`, `backend/airag/api/routes_chat.py:197`, `backend/airag/core/context.py:179`

* **Expected:** What was attached to a conversation goes with it.
* **Observed:** The files row (conversation_id ON DELETE SET NULL) survives in two cases: (a) original deleted, its fork moved to a project, that project deleted; (b) the process ends between DELETE FROM conversations and the loop over attachments. tidy() keeps the file because a row exists.
* **Impact:** Private files stay on the disk and in backups without the owner seeing them. GET /api/files still lists them; the page does not.
* **Evidence:** Executed; (b) by an injected exception in FileStore.delete.
* **Reproduction:** review/rc10a/repro/db/attachments_of_forks.py (checks 3, 4)
* **Recommended correction:** Delete the rows in the same transaction as the conversation and unlink afterwards; collect attachments without conversation and without a message that uses them.
* **Recommended test:** Both sequences, then no attachment row or file is left.

## CLAUDE-040

**Deleting a question leaves its attachment, a summary that repeats it and the notebook job with the whole prompt**

P3, confirmed defect, confidence high, component: message deletion

Files: `backend/airag/core/conversations.py:118`, `backend/airag/core/chat.py:958`

* **Expected:** Nothing derived only from a deleted message stays, or the dialog says that it does.
* **Observed:** After 'Delete with its answer': the attachment is still downloadable; the summary text stays in conversation_summaries (hidden, not deleted); the cancelled batch job keeps job_json and GET /api/batch/jobs/{id}/content still returns the text.
* **Impact:** The usual reason to delete one message is its content; three copies stay until the conversation is deleted. The dialog does not mention them (it promises only message, answer and versions).
* **Evidence:** Executed through the HTTP interface.
* **Reproduction:** review/rc10a/repro/db/message_deletion.py
* **Recommended correction:** Remove stale summary and jobs of deleted messages, and attachments that no message uses any more; or say so in the dialog.
* **Recommended test:** Delete the message, search the data directory for its marker.

## CLAUDE-041

**The complete prompt of a worker-pool answer stays for seven days after its conversation is deleted**

P3, confirmed defect, confidence high, component: workers / broker

Files: `backend/airag/workers/broker.py:204`, `backend/airag/workers/broker.py:403`

* **Expected:** Deleting a conversation deletes its messages.
* **Observed:** inference_jobs.request_json holds question, history and document passages; message_id has no foreign key. The row was still there after the conversation was deleted; the reaper removes it seven days after the job ended.
* **Impact:** Limited in time and only for worker pools, but not said in the dialog; backups made in that week keep it longer.
* **Evidence:** Executed (job cancelled, conversation deleted, 1 row left).
* **Reproduction:** review/rc10a/repro/db/worker_job_after_deletion.py
* **Recommended correction:** Empty request_json when the job ends, or delete jobs with their message.
* **Recommended test:** Marker search after deletion.

## CLAUDE-042

**On a full disk the server does not start after an orderly stop and reports 'disk I/O error'**

P3, confirmed defect, confidence high, component: start / storage full

Files: `backend/airag/ops/upgrade.py:55`, `docs/rc7/OPERATIONAL_RUNBOOK.md:56`

* **Expected:** Runbook: 'The application starts all the same, so that you can look at what takes the space.'
* **Observed:** With 0 bytes free after an orderly stop (no -wal/-shm left): 'error: the database cannot be opened: disk I/O error'; `airag status` says the same. After a kill, or with 1 MB free, it starts.
* **Impact:** The message points to a broken disk; the page with the storage overview is not available. No data is lost; `backup prune` worked on the full disk and preflight names the lack of space.
* **Evidence:** Executed with real processes on a tmpfs.
* **Reproduction:** review/rc10a/repro/db/start_on_full_disk.py
* **Recommended correction:** Recognise a full disk (statvfs) and say it, naming the commands that make room; correct the runbook.
* **Recommended test:** Start with 0 bytes free after an orderly stop.

## CLAUDE-043

**A 507 says 'nothing was partially saved' although the change was made**

P3, confirmed defect, confidence high, component: error reporting / transactions

Files: `backend/airag/api/app.py:29`, `backend/airag/api/routes_chat.py:667`, `backend/airag/api/routes_code.py:118`

* **Expected:** After this message nothing has changed and a retry is safe.
* **Observed:** Change and audit record are separate transactions. On a really full disk, 'delete for good' of a workspace file answered 507 and the file was gone. With the error injected at the audit insert, saving a file, uploading a document and creating a project all answered 507 and all three had taken place.
* **Impact:** A retry stores documents or projects twice; the user believes that a deleted file is still there; the action has no audit record.
* **Evidence:** Executed: real full tmpfs for the deletion (review/rc10a/repro/db/storage_full.py), fault injection for the other three (review/rc10a/repro/db/startup_and_pragmas.py).
* **Reproduction:** review/rc10a/repro/db/storage_full.py; review/rc10a/repro/db/startup_and_pragmas.py
* **Recommended correction:** Audit in the same transaction as the change where possible, else do not let a failed audit record turn a finished change into an error; soften the text.
* **Recommended test:** Fail the audit insert; answer and state agree.

## CLAUDE-044

**A question refused with 507 can leave an answer 'streaming' that blocks the conversation**

P3, confirmed defect, confidence high, component: chat / transactions

Files: `backend/airag/core/chat.py:594-615`

* **Expected:** A refused question leaves nothing behind.
* **Observed:** Question and empty answer are committed; the update of the conversation that follows is a transaction of its own. If it fails, no generation exists, but the answer stays 'streaming'. Asking again is refused with 409 'a response is still being generated'.
* **Impact:** Until /cancel (which repairs it, executed) or a restart. How the page looks in this state was not examined.
* **Evidence:** Real tmpfs with 0 to 104 KB free: 3 of 27 questions, still so 8 s after there was room; also by injection.
* **Reproduction:** review/rc10a/repro/db/almost_full.py
* **Recommended correction:** Do the update in the same transaction.
* **Recommended test:** Fail the second write; no message is 'streaming'.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-045

**Deleting or replacing a document is several transactions; an end in between brings deleted text back into the search**

P3, confirmed defect, confidence high, component: document deletion

Files: `backend/airag/api/routes_chat.py:710-720`, `backend/airag/core/files.py:157-166`

* **Expected:** A document is deleted or replaced completely or not at all.
* **Observed:** delete_file removes the file row, then the file, then the document. With an end before the last step the document is still searchable after a restart, until the next index run. In replace, an end before the old file is deleted makes the next index run read the old version again: old and new version are both found.
* **Impact:** Small window (kill or full disk at that moment); wrong or deleted content in answers. 15 random SIGKILLs did not hit it.
* **Evidence:** Injected exceptions, then a new start.
* **Reproduction:** review/rc10a/repro/db/interruptions.py (between_steps)
* **Recommended correction:** One transaction for the rows, the file afterwards.
* **Recommended test:** The same injection.

## CLAUDE-050

**Reviews and tasks cannot be deleted**

P3, design limitation, confidence high, component: retention

Files: `backend/airag/api/routes_workflows.py`, `backend/airag/cli.py:549`

* **Expected:** The owner can remove data that he has entered.
* **Observed:** There is no DELETE for workflow runs (405) or task records and no command to delete a user (only disable). A review of pasted text without a project stays for ever, with the text and all model outputs.
* **Impact:** Private text can be removed only by editing the database. docs/rc5/review/REPORT_B.md mentions that users cannot be deleted; the limitation lists of RC5-RC9 do not mention it (searched).
* **Evidence:** DELETE /api/workflow-runs/{id} -> 405, row with the marker still there; route list read.
* **Reproduction:** review/rc10a/repro/db/startup_and_pragmas.py
* **Recommended correction:** Offer deletion of reviews and tasks; document the rest.
* **Recommended test:** Delete a review; marker search.

## CLAUDE-059

**Prompts with Chinese, Japanese or Korean text exceed the model's window; the retry sends nothing smaller**

P3, confirmed defect, confidence high, component: core/prompt.py

Files: `backend/airag/core/prompt.py:61`, `backend/airag/core/prompt.py:121`, `backend/airag/retrieval/service.py:924`, `backend/airag/core/chat.py:790`

* **Expected:** What does not fit is cut to the budget ('Everything here is budgeted in estimated tokens').
* **Observed:** estimate_tokens counts one token per CJK character, but the three places that cut a text keep budget*4 characters. A Japanese attachment of 24,000 characters in a window of 8,192 gives a prompt of 22,828 tokens by the application's own count. After the provider's refusal the 'smaller' prompt is not smaller, so the question ends with an error.
* **Impact:** Every longer CJK attachment fails; with small windows also retrieved passages and web excerpts. A server that cuts silently would drop the question's context. P3 as long as the owner has no such documents, otherwise P2.
* **Evidence:** Executed through the HTTP API with a scripted model that enforces the window: ja 24,000 chars error, en 84,000 chars complete, ja 5,100 chars complete. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/api_findings.py
* **Recommended correction:** Cut with one helper that walks the text until estimate_tokens reaches the budget.
* **Recommended test:** For each of the three places: estimate_tokens(prompt) + answer <= window with CJK text.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-060

**Words inside a Chinese or Japanese sentence, and Korean words with particles, cannot be found**

P3, design limitation, confidence high, component: retrieval/search.py

Files: `backend/airag/db/migrations/0001_initial.sql:144`, `backend/airag/retrieval/search.py:20`

* **Expected:** Either CJK search works by keyword or the documentation says that it does not.
* **Observed:** The index tokenizer keeps a whole run of characters as one word. In '東京都の人口は約1400万人です' neither '東京' nor '人口' is found, by keyword or with the built-in hash vectors. Not documented.
* **Impact:** Without an embedding model the document search is close to useless for these languages, without a hint. P3 as long as the owner has no such documents, otherwise P2.
* **Evidence:** Executed through POST /projects/{id}/search: 6 Chinese, Japanese and Korean word queries, 0 of 6 found; Thai full word, Arabic, Russian and accents (NFC and NFD) fine.
* **Reproduction:** review/rc10a/repro/rag/keyword_queries.py
* **Recommended correction:** Document it; later a trigram index or bigrams for these ranges.
* **Recommended test:** The six queries.

## CLAUDE-061

**A correct sentence about the first of two named things in one sentence is withheld**

P3, confirmed defect, confidence high, component: grounding/verify.py

Files: `backend/airag/grounding/verify.py`

* **Expected:** 'The Falke costs 1,290 euros' is confirmed by 'The Falke costs 1,290 euros, the Merlin 1,740 euros.'
* **Observed:** Withheld: 'source 1 says this about merlin, not about falke'. The Merlin half is confirmed; two sentences or the reverse order work.
* **Impact:** A common way to write two prices; the owner sees 'can't answer' for a literal quote.
* **Evidence:** Executed.
* **Reproduction:** review/rc10a/repro/rag/unit_case.py
* **Recommended correction:** Bind by clause in both directions.
* **Recommended test:** Both halves, both orders.

## CLAUDE-062

**Identical copies of a document push out the only passage that answers**

P3, confirmed defect, confidence high, component: retrieval/service.py

Files: `backend/airag/retrieval/service.py:902`

* **Expected:** Identical passages count once before the best eight are chosen.
* **Observed:** Search returns the best 8 passages, and only then assemble_context removes equal texts. With 12 copies of a manual the model got 1 source instead of 2, and the answer was missing. The page says 'no room, or the same text once more'.
* **Impact:** Backups and 'copy of' files are common in private collections.
* **Evidence:** Executed through the API with and without the copies. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/api_findings.py
* **Recommended correction:** Remove equal texts in the search, before top_k.
* **Recommended test:** 12 copies plus one other document.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-063

**A long question that begins with pasted text is searched only by its first 24 words**

P3, confirmed defect, confidence high, component: retrieval/search.py

Files: `backend/airag/retrieval/search.py:73`

* **Expected:** The question itself takes part in the search, wherever it stands, or the page says that it was cut.
* **Observed:** Keyword search uses the first 24 different words. 30 words of log followed by 'What is the turbine calibration interval?' finds nothing, the question alone finds the document. Not shown.
* **Impact:** Pasting a log and asking below it is a usual way to work.
* **Evidence:** Executed through the API (0 hits against 1). In strict mode the refusal names words of the log.
* **Reproduction:** review/rc10a/repro/rag/keyword_queries.py
* **Recommended correction:** Prefer rare words, or words of the last sentence, over the first 24.
* **Recommended test:** Log before and after the question.

## CLAUDE-064

**Spreadsheet and Word details are changed or dropped without a remark**

P3, confirmed defect, confidence high, component: retrieval/office.py

Files: `backend/airag/retrieval/office.py:196`, `backend/airag/retrieval/office.py:267`, `backend/airag/retrieval/office.py:98`

* **Expected:** Values as the program shows them, or listed under 'lost'.
* **Observed:** XLSX: 36:30 hours ([h]:mm:ss) becomes '1900-01-01 12:30:00', [h]:mm '1.52083333333333', 25 % becomes 0.25, 01067 becomes 1067, currency is lost, columns after the 500th vanish without a note. DOCX: a non-breaking hyphen is dropped ('-5 degrees' becomes '5 degrees', '555-1234' becomes '5551234'), symbols and equations vanish, merged cells shift the columns after them.
* **Impact:** A sign or duration that is silently wrong ends up in a cited answer. Rare per file, invisible when it happens.
* **Evidence:** Executed with files from openpyxl and python-docx; the page's list of what is lost does not name these.
* **Reproduction:** review/rc10a/repro/rag/office_fidelity.py (needs openpyxl and python-docx)
* **Recommended correction:** Map noBreakHyphen/softHyphen/sym; handle [h] and % formats; honour gridSpan; note for dropped columns; extend the 'lost' list.
* **Recommended test:** The generated files.

## CLAUDE-065

**Overlong lines are cut in the middle of words and numbers, without overlap**

P3, confirmed defect, confidence high, component: retrieval/chunking.py

Files: `backend/airag/retrieval/chunking.py:49`

* **Expected:** A cut falls between words, with the usual overlap.
* **Observed:** A line longer than 1,800 characters is cut at exact positions: '12500 seats' became '125' and '00 seats'; the number is not found and the right answer is withheld.
* **Impact:** Paragraphs of HTML, DOCX and many Markdown files are one line each; most are shorter than 1,800 characters.
* **Evidence:** Executed through the API. Run again by the lead reviewer: same result.
* **Reproduction:** review/rc10a/repro/rag/api_findings.py
* **Recommended correction:** Cut at the last blank before the limit and overlap.
* **Recommended test:** A number across position 1,800.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-070

**A stop of the server marks answers in progress as 'cancelled' (stopped by the user) and takes more than 10 s**

P3, confirmed defect, confidence high, component: cli.py, core/generation.py

Files: `backend/airag/cli.py:98-120`, `backend/airag/core/generation.py:126-131`, `backend/airag/core/context.py:183-203`

* **Expected:** SIGTERM ends the open streams soon, and answers that it cut off are 'interrupted', as after a kill -9.
* **Observed:** The servers are stopped first and wait for the open streams for the full 10 s, during which the answers go on; ctx.shutdown runs only afterwards and sets the same flag as the Stop button, so the answers are stored as 'cancelled' without a reason.
* **Impact:** Wrong history in the conversation and activity (looks as if the person had stopped it); every update or restart with an open answer takes 10 s longer. Text is kept, nothing is lost.
* **Evidence:** SIGTERM without work 0.49 s; with two held answers 10.88 s, exit 0, both rows ('cancelled', 'piece0 piece1 ', None).
* **Reproduction:** review/rc10a/repro/conc/term_chat.py
* **Recommended correction:** Tell the running generations at the signal that the server ends (own reason, status 'interrupted'), then stop the servers.
* **Recommended test:** SIGTERM with a held stream: ends within 3 s, status interrupted with a reason.

## CLAUDE-071

**An evaluation that waits for another one cannot be stopped until that other one ends**

P3, confirmed defect, confidence high, component: evaluation/service.py

Files: `backend/airag/evaluation/service.py:395-404`, `backend/airag/evaluation/service.py:424-431`

* **Expected:** Stop ends a waiting evaluation at once.
* **Observed:** cancel() sets an event, but _work waits in 'async with self._turn' and looks at the event only after it has the turn. Status stays 'queued', stopping: true.
* **Impact:** With a slow local model the first evaluation can take hours; the second one cannot be stopped or removed in that time. Nothing is sent for it.
* **Evidence:** 3 s after the stop: ('queued', stopping True), 4 of 4 runs; it became 'cancelled' only when the first one was stopped.
* **Reproduction:** review/rc10a/repro/conc/kill_evaluation.py (last part)
* **Recommended correction:** Wait for the turn and the cancel event together, or finish a queued one directly in cancel().
* **Recommended test:** Two evaluations, the first held; cancel the second and expect 'cancelled' within 1 s.

## CLAUDE-072

**Deleting a conversation or project while a question in it is being prepared or answered gives an internal error (500)**

P3, confirmed defect, confidence high, component: core/chat.py, api/routes_chat.py

Files: `backend/airag/core/chat.py:604`, `backend/airag/core/chat.py:683`, `backend/airag/api/routes_chat.py:491-498`

* **Expected:** The waiting request gets a clear answer (404/409: deleted meanwhile).
* **Observed:** During the search stage: the insert of the messages fails on the foreign key -> 500 'internal server error' with a traceback in the log. With stream=false during the answer: the row is gone and r['content'] raises TypeError -> 500.
* **Impact:** Confusing message and alarming log entries. No model request is sent in the first case, the stream is closed in the second, and no rows stay behind.
* **Evidence:** 3 of 3 cases 500; model requests 0; provider saw the connection closed.
* **Reproduction:** review/rc10a/repro/conc/overlap.py delete
* **Recommended correction:** Check that the conversation still exists in the insert transaction, and handle a missing row in _respond.
* **Recommended test:** Delete during a held search: expect 404/409.

## CLAUDE-073

**Deleting a project leaves its running review at work: the open model request goes on and the task ends with an unhandled error**

P3, confirmed defect, confidence high, component: api/routes_chat.py, orchestration/runner.py

Files: `backend/airag/api/routes_chat.py:194-216`, `backend/airag/orchestration/runner.py:595-626`, `backend/airag/orchestration/runner.py:684-689`

* **Expected:** Deletion stops the review as it stops answers and agent runs: the request to the model is closed.
* **Observed:** The rows of the review are removed by the cascade, but nobody tells the orchestrator. The request stays open until the model has answered; then the usage update finds no row: TypeError, logged as 'workflow run failed', again in _finish, and 'Task exception was never retrieved'.
* **Impact:** One request (at most max_parallel) goes on, is paid for and keeps a local model busy; a frightening log. No further request leaves, and later reviews work.
* **Evidence:** Provider still had 1 open stream 1.5 s after the deletion; requests before/after 2/2; next review completed; ledger has nothing open.
* **Reproduction:** review/rc10a/repro/conc/review_deleted.py
* **Recommended correction:** Cancel the runs of the project (event) before the rows are deleted, and let _drive end quietly when its run is gone.
* **Recommended test:** Delete the project of a held review: the stream closes within 1 s, no ERROR in the log.

## CLAUDE-074

**A review stays 'running' for ever, and cannot be stopped or continued, if the database could not be written when its step ended**

P3, confirmed defect, confidence high, component: orchestration/runner.py

Files: `backend/airag/orchestration/runner.py:595-602`, `backend/airag/orchestration/runner.py:606-616`, `backend/airag/orchestration/runner.py:684-694`

* **Expected:** As for answers and evaluations: the end is written later, or somebody notices that nobody works on it.
* **Observed:** If the write of the result and the one in the exception handler (_finish) both fail, the task ends and the row stays 'running'. _loop picks up only 'pending'; Stop is accepted (200) without effect; Go on gives 409. Only a restart of the server settles it. The answer that arrived is not stored.
* **Impact:** Rare: needs a database that is locked for more than about 30 s, or a write error such as a full disk (the disk case was not executed, only read). Workaround: restart; the answered request is asked again or left as failed.
* **Evidence:** Lock held 48 s: ('running', step 'running'), Stop 200 and still running, Go on 409; after a restart settled (as cancelled, because Stop had been pressed). Lock held 24 s: completed. Chat answer and index run with 24 s: right end.
* **Reproduction:** review/rc10a/repro/conc/locked_end.py review 48
* **Recommended correction:** Write the end through the same 'Later' writer that answers use, and let the loop look for 'running' rows without a task.
* **Recommended test:** Let two writes in a row fail at the end of a step; expect a terminal state without a restart.

## CLAUDE-077

**undo-restore puts data of a newer schema back without a warning; after a rollback the older version then restarts for ever**

P3, confirmed defect, confidence high, component: backup / airagctl

Files: `backend/airag/ops/backup.py:883`, `airagctl:627`, `backend/airag/cli.py:464`

* **Expected:** undo-restore compares the schema of the data it is about to bring back with what the running version knows, as `backup restore` does (_check_version), and refuses before stopping the application.
* **Observed:** After `upgrade` RC8->RC9 and `rollback` to RC8, `./airagctl undo-restore` stopped RC8, exchanged the data and started RC8 on schema 18. It stopped again right after each start ('the data was used by a newer version (database schema 18, this version knows 9)'); airagctl ended with code 1. The dry run shown before the confirmation says nothing about the version. The output of the rollback itself recommends the command: './airagctl undo-restore exchanges them again'.
* **Impact:** Outage of a self-made kind at a moment of stress. No data is lost: a second undo-restore brought RC8 back (healthy after 3 s). The closing message suggests './airagctl start completes it', which does not help.
* **Evidence:** Containers: airag:rc8 image with the RC9 airagctl, real RC8 data. Isolated with RC9 alone: review/rc10a/repro/dr/recovery_defects.py, first line.
* **Reproduction:** AIRAG_SRC=<checkout> python review/rc10a/repro/dr/recovery_defects.py; or: upgrade RC8->RC9, rollback, undo-restore.
* **Recommended correction:** In undo_restore (also in the dry run) read the schema of <aside>/airag.db and refuse if it is newer than newest_schema(); in rollback_now replace the hint about undo-restore by one that names `upgrade`.
* **Recommended test:** undo_restore of an aside directory with a schema above the newest is refused and changes nothing.

## CLAUDE-078

**A backup that is restored or imported under another file name is not listed, not counted as a backup and never pruned**

P3, confirmed defect, confidence high, component: backup

Files: `backend/airag/ops/backup.py:62`, `backend/airag/ops/backup.py:64`, `backend/airag/ops/backup.py:918`, `docs/rc7/BACKUP_AND_RECOVERY.md:43`, `docs/rc7/DEPLOYMENT_GUIDE.md:90`

* **Expected:** An archive that the application accepts, verifies and copies into its backups directory appears in `airagctl backups`, in the warnings about backups and in `prune`; or the import gives it a standard name.
* **Observed:** import accepts any *.tar.gz name, list_backups only those with the application's own names. After 'imported and verified: from-old-laptop.tar.gz' the list says 'no backups' and preflight 'there is no backup yet', while the file stays in backups/. The documentation leads there: its encryption example is called backup.tar.gz. Its move checklist uses /path/file, which taken literally is refused with a clear message ('the name has to end in .tar.gz').
* **Impact:** After a move the owner is told that there is no backup, and each such import keeps the full size of an archive on the disk for ever: `prune`, the documented way to make room, does not see it. The file can still be restored and verified by its name.
* **Evidence:** Seen in three restores in containers (moved.tar.gz, old8.tar.gz, backup.tar.gz) and in review/rc10a/repro/dr/recovery_defects.py, third line.
* **Reproduction:** AIRAG_SRC=<checkout> python review/rc10a/repro/dr/recovery_defects.py
* **Recommended correction:** Name an import after created_at_utc of its manifest, or list foreign names as kind 'imported'. Use a real archive name in both documents.
* **Recommended test:** import under a foreign name, then list, preflight and prune know the file.

## CLAUDE-086

**When a session ends by itself, what was typed stays in the tab for the next person who signs in**

P3, confirmed defect, confidence high, component: browser interface / session

Files: `frontend/static/js/app.js:226`, `frontend/static/js/app.js:237`

* **Expected:** As after 'Sign out': drafts and unsaved file text of another user are removed when somebody else signs in.
* **Observed:** Drafts are removed only by the Sign out button. After an expired session another user signed in to the same tab and sessionStorage still had draft:c_a with the text of the first.
* **Impact:** Only on a shared browser, and the text is readable through developer tools, not on the page as far as was seen.
* **Evidence:** review/rc10a/repro/ui/sessions.cjs
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/sessions.cjs
* **Recommended correction:** Compare the user at sign-in with the owner of the drafts.
* **Recommended test:** Expire the session, sign in as another user, look at sessionStorage.
* **Checked a second time by the lead reviewer:** its script or an own experiment was run again against the frozen source, with the same result

## CLAUDE-087

**ARIA errors found by axe on the code and chat pages**

P3, confirmed defect, confidence high, component: accessibility

Files: `frontend/static/js/code.js:119`, `frontend/static/js/code.js:397`, `frontend/static/js/chat.js:751`, `frontend/static/js/admin.js:21`, `frontend/static/js/agent.js:863`, `frontend/static/js/reviews.js:25`

* **Expected:** No violation of a WCAG A/AA rule.
* **Observed:** Separators without aria-valuenow (critical), close buttons inside a tablist (critical), list with children that are no items (serious), tables that scroll sideways and cannot be reached with the keyboard at 390 px (serious); skipped heading levels and empty table headers (best practice). Not from axe: the chosen sub-page of Agent, Reviews and Admin is marked by colour only, without aria-current (12 of 20 pages looked at); the main navigation does have it.
* **Impact:** Screen readers announce these parts incompletely; at phone width a keyboard user cannot scroll some admin tables.
* **Evidence:** review/rc10a/repro/ui/axe.cjs, axe-core 4.14.1 over 139 views, both themes, 1440 and 390 px, views affected: heading-order 70, empty-table-header 18, aria-required-attr 12, list 10, scrollable-region-focusable 8, aria-required-children 4; no colour-contrast and no label violation. review/rc10a/repro/ui/misc.cjs for aria-current.
* **Reproduction:** AXE=.../axe.min.js python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/axe.cjs
* **Recommended correction:** Set the values, take the close button out of the tablist, keep group titles out of the list, tabindex=0 for table-wrap.
* **Recommended test:** axe in the browser tests.

## CLAUDE-088

**Text typed into some dialogs is lost when saving fails**

P3, confirmed defect, confidence high, component: browser interface / dialogs

Files: `frontend/static/js/reviews.js:257`, `frontend/static/js/chat.js:488`, `frontend/static/js/agent.js:840`, `frontend/static/js/app.js:186`, `frontend/static/js/ui.js:106`

* **Expected:** The dialog stays open with the text until the server has taken it, as the dialogs for providers, projects and workflows do.
* **Observed:** Handoff record and conversation settings (system instructions): the dialog closes at the first press, the request fails, the page says 'No connection to AIRAG.' and the text is gone. The dialogs for a memory correction, the password and new names are built the same way (read, not run).
* **Impact:** A long handoff text or system instruction has to be written again after one failed request.
* **Evidence:** review/rc10a/repro/ui/recover.cjs: 2 of 3 dialogs tried lose the text; 'New workflow', which passes its save function to modal() as run, keeps it.
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/recover.cjs
* **Recommended correction:** Pass the save as `run` of the button, as providers.js and routing.js do. This also stops the second press.
* **Recommended test:** Let the save of every dialog fail once; the text must still be there.

## CLAUDE-089

**A message to a conversation that was deleted elsewhere waits for ever**

P3, confirmed defect, confidence high, component: browser interface / chat

Files: `frontend/static/js/chat.js:685`, `frontend/static/js/chat.js:567`

* **Expected:** The page says that the conversation does not exist any more and puts the text back into the field.
* **Observed:** The field is emptied; a short notice 'conversation not found' disappears; the page goes on showing the question and 'Waiting for the model…' with the mark 'streaming' (still so 12 s after the refusal). reopen() returns after a final error without drawing anything.
* **Impact:** The page claims that an answer is on its way that nobody writes. The text can still be copied from the page.
* **Evidence:** review/rc10a/repro/ui/gone.cjs; picture shots/deleted-elsewhere-waits-for-ever.png
* **Reproduction:** python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/gone.cjs
* **Recommended correction:** In reopen(): on a final error remove the pending answer, say why, and restore the text.
* **Recommended test:** Delete the open conversation through the API, send, expect no 'Waiting'.

## CLAUDE-090

**Only the newest 500 conversations are listed, without a word about the rest**

P3, confirmed defect, confidence high, component: browser interface / chat

Files: `backend/airag/core/conversations.py:55`, `frontend/static/js/chat.js:745`

* **Expected:** The list says that there are more, or has pages, as the document list has.
* **Observed:** With 1503 conversations 500 are shown and nothing says that 1003 are missing. They are found with the search. 'No project' is filtered in the page from those 500 (read), so older ones without a project can be missing there although fewer than 500 of them exist.
* **Impact:** Older conversations look deleted. Reached only after long use.
* **Evidence:** review/rc10a/repro/ui/lists.cjs
* **Reproduction:** AIRAG_MANY=1500 python review/rc10a/repro/ui/run.py review/rc10a/repro/ui/lists.cjs
* **Recommended correction:** Return the total or pages; filter 'No project' on the server.
* **Recommended test:** 501 conversations: the page must say so.

## CLAUDE-094

**"Do not change src/app.py" is not read as a restriction if the path has no backticks**

P3, confirmed defect, confidence high, component: coding assistant: points of a task

Files: `backend/airag/agent/requirements.py:87`, `backend/airag/agent/requirements.py:95`

* **Expected:** The guide says that "Do not change ..." is looked up afterwards (docs/rc6/USER_GUIDE.md:22). A path in plain words is looked up as well.
* **Observed:** With backticks the point is a restriction, and a forbidden change gives "Not fulfilled: R4" and has to be confirmed. Without them it is an ordinary point, and the same change ends with "Not shown by a test: R4". 5 of 7 wordings that were tried were not recognised.
* **Impact:** A clear order of the person is broken, and the person is not told so. A softer hint exists if the plan does not name the file ("is not among the files named in the plan"), and every change is shown before it is approved.
* **Evidence:** review/rc10a/repro/agent/points.out, review/rc10a/repro/agent/forbidden.out
* **Reproduction:** python review/rc10a/repro/agent/points.py; python review/rc10a/repro/agent/forbidden.py
* **Recommended correction:** Accept words that look like a path (with a slash or a known file ending) in the rule for restrictions, and "the file X".
* **Recommended test:** The seven sentences of repro/points.py, with a change of the named file.

## CLAUDE-095

**An empty text "" in a task joins several sentences into one point**

P3, confirmed defect, confidence high, component: coding assistant: points of a task

Files: `backend/airag/agent/requirements.py:42`, `backend/airag/agent/requirements.py:184`

* **Expected:** Each sentence is a point of its own, also if the task contains "".
* **Observed:** The rule for quoted text needs at least one character. For "" the second mark is paired with the next quotation mark up to 200 characters later, and the full stops between them are not seen. Four demands became one point. With one test for the first of them and a change that made only this one, the headline is "Everything that can be tested is verified. The rest needs your eyes." With the words "an empty text" in place of "" it is "Only a part of the requirements is verified."
* **Impact:** Single demands are not listed, so the main purpose of the list is lost for such a task, and the headline is better than the result. In tasks about programs "" is common. It needs a second quotation mark later in the paragraph. The state of the joined point stayed careful ("look") in this example.
* **Evidence:** review/rc10a/repro/agent/merged.out, first two lines of review/rc10a/repro/agent/points.out
* **Reproduction:** python review/rc10a/repro/agent/merged.py
* **Recommended correction:** Allow zero characters: {0,200} in place of {1,200}. Tried without changing the source: the two example tasks then give 5 and 3 points instead of 2 and 1.
* **Recommended test:** A paragraph with "" twice and four sentences gives four points.

## CLAUDE-096

**If nothing was changed, each point is still labelled "changed, not verified"**

P3, confirmed defect, confidence high, component: coding assistant: result and report

Files: `backend/airag/agent/evidence.py:26`, `backend/airag/agent/evidence.py:522`

* **Expected:** If the model answers that everything is there already and no file changes, the points say that nothing was changed for them.
* **Observed:** The headline is right ("Nothing was changed.", "not tested"), but the table below it says "changed, not verified" and "Look at it in the change" for every point. The state of the run is COMPLETED.
* **Impact:** Two statements on one page contradict each other. No wrong claim about tests.
* **Evidence:** review/rc10a/repro/agent/nothing_changed.out; the case "says done, no change" in review/rc10a/repro/agent/workflow.jsonl: 8 of 8 tasks have the level "empty" and points in the state "implemented".
* **Reproduction:** python review/rc10a/repro/agent/nothing_changed.py
* **Recommended correction:** Give points without a changed file the state "open", or a label such as "nothing changed".
* **Recommended test:** A run whose model only reports that it is done: no point may be labelled as changed.

## CLAUDE-097

**The version under review was not measured with a model, and the pages do not say so**

P3, documentation discrepancy, confidence medium, component: documentation of the evaluation

Files: `README.md:28`, `README.md:60`, `docs/rc9/FEATURE_MATRIX.md:67`, `docs/rc6/CODING_EVALUATION.md:154`

* **Expected:** Where results are quoted, the page names the measured version and says that the assistant has changed since.
* **Observed:** The last measured version is 8ccd7bd. From there to 9b72d87 the folder of the assistant changed in 10 files (485 lines added, 70 removed; 332 of the added lines are one new file, roadmap.py). The other changes include rules that sort the sentences of a task and that look up restrictions. The table of RC9 calls the assistant "unchanged" and points to the results of RC6. No page was found that says the numbers are from an older version.
* **Impact:** Readers take the numbers for the present version. The changes look small, so the numbers may still be about right; nobody knows. Also, the advantage over a single request was not proven even then (8 against 4 of 17, p = 0.22); docs/rc6 says so openly.
* **Evidence:** git diff --stat 8ccd7bd 9b72d87 -- backend/airag/agent; search of README.md and docs/. docs/rc9/EVALUATION_RESULTS.md:43 has no result for programming tasks.
* **Reproduction:** Read the named lines and run the command above.
* **Recommended correction:** Add one sentence with the measured version where the results are quoted, and run a small new measurement with fresh tasks (repro/real_model_tasks.py can be a start).
* **Recommended test:** None; a point for the release list.

## CLAUDE-098

**In the comparison the single request gets no second try after an answer that cannot be used**

P3, design limitation, confidence high, component: scripts/coding_eval.py

Files: `scripts/coding_eval.py:234`, `scripts/coding_eval.py:278`

* **Expected:** The comparison shows how much comes from the assistant's method and how much from simply asking again.
* **Observed:** The assistant asks again up to 3 times if an answer has a syntax error, a missing import or an edit that does not fit. The single request ends as "unusable". In the second round this was so for 8 of 17 tasks. 6 of the 8 were such errors of form; in the other 2 a question or no change was the right answer.
* **Impact:** The result of the second round (8 against 4 solved) depends on it: if the 6 answers had been repaired, the single request could have solved between 4 and 10 tasks. How many is unknown. The difference between the ways is a fact; what causes it is open.
* **Evidence:** docs/rc6/results/coding/heldout2-gptoss-single.jsonl, counted again with review/rc10a/repro/agent/old_results.py
* **Reproduction:** python review/rc10a/repro/agent/old_results.py <source>; read the field `reason` of the lines with the outcome "unusable answer".
* **Recommended correction:** Add a third way: a single request that is asked once more with the reason. repro/real_model_tasks.py has it (--ways single_retry).
* **Recommended test:** A scripted server whose first answer has a wrong form: the third way must solve the task with two requests.

## CLAUDE-100

**26 of 77 behaviour-changing mutants survive every test that can run without Docker and a browser**

P3, test coverage gap, confidence high, component: tests (protections without a test)

Files: `backend/airag/auth/service.py:95`, `backend/airag/auth/service.py:125`, `backend/airag/api/middleware.py:86`, `backend/airag/api/middleware.py:109`, `backend/airag/core/chat.py:299`, `backend/airag/core/redaction.py:102`, `backend/airag/core/redaction.py:115`, `backend/airag/workers/broker.py:128`, `backend/airag/workers/broker.py:163`, `backend/airag/ops/backup.py:106`, `backend/airag/ops/backup.py:309`, `backend/airag/ops/backup.py:354`, `backend/airag/ops/backup.py:384`, `backend/airag/db/database.py:107`, `backend/airag/workspace/patches.py:136`, `backend/airag/workspace/patches.py:592`, `backend/airag/workspace/safefs.py:141`, `backend/airag/retrieval/search.py:237`, `backend/airag/retrieval/search.py:321`, `backend/airag/retrieval/search.py:337`, `backend/airag/retrieval/chunking.py:59`, `backend/airag/retrieval/chunking.py:79`, `backend/airag/providers/costs.py:112`, `backend/airag/providers/costs.py:230`, `backend/airag/agent/arbiter.py:116`, `backend/airag/agent/acceptance.py:409`

* **Expected:** Removing a protection, or breaking a number, makes at least one test fail.
* **Observed:** 80 of 194 prepared mutants were run in a fixed order (not chosen by result). 51 killed, 3 equivalent, 26 survived. Most important survivors: a disabled account can sign in (its session is still refused at the next request); sessions no longer end after a pause; no limit for the body of PATCH; a worker outlives its enrollment, and a stale worker whose token was withdrawn goes on; an attachment of another project is accepted; the backup no longer notices records without parents, no longer copies again what changed while it was read, and keeps links to other projects; an exchanged database file is not noticed; passages do not overlap; names of symbols do not count; cosines are wrong by a ninth.
* **Impact:** The present source does the right thing in all 26 cases (each has a passing test in repro/test_for_survivors.py). A later correction or simplification could remove these protections and the suite would stay green; that matters because remediation and code reduction are planned next.
* **Evidence:** All 26 survivors (and one that was killed) were applied at the same time and all 3,830 tests without the markers docker and browser were run: 1 failed, 3824 passed, 3 skipped, 2 xfailed in 758 s; the one failure belongs to the 27th mutant (P02). mutation_results.json
* **Reproduction:** review/rc10a/repro/tests/run_mutants.py, review/rc10a/repro/tests/check_survivors.py (needs a disposable copy)
* **Recommended correction:** Add the tests of repro/test_for_survivors.py (about 32 cases, 6 s) to the suite before any remediation.
* **Recommended test:** repro/test_for_survivors.py

## CLAUDE-108

**The index takes the first 50,000 files of a workspace and leaves out the rest without a word**

P3, confirmed defect, confidence high, component: retrieval / index

Files: `backend/airag/retrieval/service.py:145`, `backend/airag/retrieval/service.py:163`, `backend/airag/retrieval/service.py:393`

* **Expected:** All files are searched, or the answer of the run and the state of the index say how many were left out.
* **Observed:** walk_workspace returns after 50,000 files (or 200,000 entries). The run answers status 'ok', seen 50000, skipped 0, errors 0; the state says 'idle'. Neither the limit nor the omission appears in a document. Which files are missing depends on the order of the folders.
* **Impact:** Searches and answers miss documents that the owner believes are indexed. Files that were indexed before and now lie behind the limit would also leave the index, as far as the code shows; that was not tried. It needs a very large workspace, which a personal installation seldom has.
* **Evidence:** 50,020 files: 50,000 in the index, 20 left out, and the word of a file that was left out is not found. Noticed because the project's own benchmark with 100,000 documents produced exactly 200,000 passages instead of 400,000.
* **Reproduction:** review/rc10a/repro/rag/file_limit.py
* **Recommended correction:** Count what lies behind the limit, return it as 'left_out', set the state to 'incomplete' and show it on the page; keep entries of files that were not looked at; name the limit in the documents.
* **Recommended test:** walk_workspace with a small max_files: the run reports the files that were left out and does not delete their passages.

## CLAUDE-109

**When a sentence is withheld, the next one that refers to it is still shown: "This fine was imposed by …" without the fine**

P3, confirmed defect, confidence high, component: evidence check / strict mode

Files: `backend/airag/grounding/answer.py`, `backend/airag/grounding/verify.py`

* **Expected:** A sentence that points back ("This fine", "It is also due") is withheld together with the sentence it needs, or the answer says that the asked value could not be confirmed.
* **Observed:** Each sentence is judged by itself. The answer to "What fine did the Trust have to pay?" is only "This fine was imposed by the environment office [1]." The page marks it "Partly confirmed – 1 statement withheld"; the text itself does not say that the main point is missing.
* **Impact:** An answer that does not answer, or that seems to speak of another thing: "This price is not transferable" after a wrong price was withheld. Nothing false is added, so P3.
* **Evidence:** Seen in 4 of the first 86 answers of a real 3B model (ho-sim-04, ho-money-04, ho-money-05, ho-outd-03); repeated without a model.
* **Reproduction:** review/rc10a/repro/rag/leftovers_and_conflicts.py, cases 'fine' and 'price'
* **Recommended correction:** If a withheld sentence is directly followed by one that begins with this/that/it/they, withhold both; if no shown sentence covers the question, use the text for "no direct answer" with the closest passage, which exists already.
* **Recommended test:** The two cases of the script.

## CLAUDE-111

**The project's script for hours of mixed work cannot start since RC8, so its evidence for long running ends with RC7**

P3, confirmed defect, confidence high, component: scripts / evidence

Files: `scripts/stability.py:487`, `scripts/migration_drill.py:253`, `backend/airag/providers/registry.py:359`, `docs/TEST_RESULTS.md:67`

* **Expected:** `python scripts/stability.py --image … --work …` runs, as described in its header and in TEST_RESULTS.
* **Observed:** It ends after the start of the containers: PUT /api/providers/drill answers 400, "model.example.invalid is not this computer, so the provider cannot be 'local'". The containers keep running. The check came with RC8; migration_drill.py was adapted, stability.py was not.
* **Impact:** None for the application. The four hours of this review found nothing wrong. But before it nobody could run this version for hours with this script, and TEST_RESULTS links to the RC7 report without saying that the script does not work with the present version.
* **Evidence:** Run against an image of the frozen commit. With "private_remote" in that one line, in a disposable clone, it runs; see the long run in PERFORMANCE_REPORT.md.
* **Reproduction:** python scripts/stability.py --image airag:rc9 --work DIR --hours 1
* **Recommended correction:** The same second try as in migration_drill.py; stop the containers if the preparation fails; a run of a few minutes in CI.
* **Recommended test:** CI starts the script with --hours 0.05.

## CLAUDE-113

**Right answers from the documents carry the label "Not from your documents" in assisted mode**

P3, confirmed defect, confidence high, component: evidence check / label under an answer

Files: `frontend/static/js/evidence.js:54`, `backend/airag/grounding/answer.py:415`

* **Expected:** The label says what the check knows: that no statement could be confirmed.
* **Observed:** The outcome "unsupported" (no statement passed the comparison of words) is shown as "Assisted: Not from your documents - no statement could be confirmed". With real models this stood under 30 of 81 right answers of a 3B model and under 13 of 21 right answers of a 7B model, all of them taken from the passages found: the name of the managing director, 60 days for lost items (the document says "normal", the answer "ordinary"), 63 passengers on board.
* **Impact:** The first half of the label is false in these cases, and the more freely a model writes, the more often. A person learns to ignore the one sign that otherwise helps: of the 3B answers with "Checked" 87 % were right, of those with this label 67 %.
* **Evidence:** Outcomes stored with the answers of both runs; numbers in RAG_QUALITY_REPORT.md. Only the wording is a defect; how strictly the check compares is CLAUDE-112.
* **Reproduction:** Assisted mode with a real local model; ask in other words than the document uses (review/rc10a/rag/evaluate.py answers --mode assisted, then look at the outcome of right answers).
* **Recommended correction:** "Not confirmed" as the label, and the reason of the first statement beside it ("the document says 'normal', not 'ordinary'"). Keep "Not from your documents" for the outcome no_sources.
* **Recommended test:** The label of the outcome "unsupported" with citations must not claim where the answer comes from.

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

## CLAUDE-009

**The switch of the sandbox has two names, and each is ignored without a word in one kind of installation**

P4, confirmed defect, confidence high, component: configuration / deployment

Files: `compose.yaml:54`, `backend/airag/config.py:289`, `configuration/airag.toml.example:71`

* **Expected:** [sandbox] backend = 'broker' in the TOML file, or AIRAG_SANDBOX__BACKEND in .env, has an effect or a warning.
* **Observed:** compose.yaml sets AIRAG_SANDBOX__BACKEND from AIRAG_SANDBOX_BACKEND (one underscore; default disabled), which overrules .env and the TOML file. Without containers AIRAG_SANDBOX_BACKEND is the name without effect. unknown_variables() knows both names and stays silent in both cases.
* **Impact:** The sandbox stays off (safe) and the owner sees 'disabled' after following airag.toml.example. ./airagctl init --sandbox writes the right name, so the recommended way works.
* **Evidence:** Executed `docker compose config` (starts nothing) with AIRAG_SANDBOX__BACKEND=broker in .env, result loaded with load_settings: backend = disabled, warnings []. load_settings with AIRAG_SANDBOX_BACKEND=broker: disabled, [].
* **Reproduction:** Run review/rc10a/repro/arch/settings_without_effect.py (AIRAG_SRC=<checkout>), part 3
* **Recommended correction:** Warn in check-config if the TOML file and the effective value differ, or if AIRAG_SANDBOX_BACKEND is set and has no effect; say it in airag.toml.example.
* **Recommended test:** compose config with each of the three ways; check-config names the one that is overruled.

## CLAUDE-012

**Living documents contradict the code or each other in 17 of 94 checked claims**

P4, documentation discrepancy, confidence high, component: documentation

Files: `docs/PROJECT_STATUS.md:77`, `docs/KNOWN_ISSUES.md:84`, `docs/KNOWN_ISSUES.md:35`, `docs/SECURITY_MODEL.md:55`, `docs/rc9/KNOWN_LIMITATIONS.md:11`, `README.md:29`, `docs/ARCHITECTURE_DECISIONS.md:135`, `AGENTS.md:17`, `docs/THIRD_PARTY_LICENSES.md:15`, `requirements.lock`

* **Expected:** README, PROJECT_STATUS, KNOWN_ISSUES, SECURITY_MODEL and the RC9 documents describe RC9.
* **Observed:** See CLAIMS.md. The ones a reader could act on: PROJECT_STATUS says the compose file caps the application at 3 CPUs (it is 0 = no limit unless init wrote one); KNOWN_ISSUES 25 says synchronous=NORMAL can lose the last transactions in a power cut (ordinary transactions have used FULL since RC7); KNOWN_ISSUES 7 and 31 say Ollama was never contacted, PROJECT_STATUS says it ran with real models in RC8; KNOWN_ISSUES 24 says backups are no snapshot, RC7 made them one; KNOWN_LIMITATIONS 3 says no real model above 2 billion parameters was used, the readiness report measured one with 3 billion; README says OpenRouter with free models only, may_cost allows paid ones; the security model speaks of 64 routes with identifiers, there are 144; two different decisions share each of the numbers ADR-008 to ADR-013; AGENTS.md does not list agent/, grounding/, evaluation/ and research/, 21,605 of its 47,620 lines.
* **Impact:** Mostly understates what exists. The CPU limit is the one that misleads about protection. KNOWN_ISSUES can no longer be used as a list of open issues.
* **Evidence:** 94 claims extracted: 69 supported, 8 contradicted, 9 stale or only partly true, 8 not verifiable here; each compared with code, a run, or a count (CLAIMS.md). Numbers of the CI runs could not be checked (no access to GitHub). Found by a second reviewer as well: Licence list names FastAPI 0.168.3, installed is 0.169.0.
* **Reproduction:** CLAIMS.md names file and evidence for each
* **Recommended correction:** Split KNOWN_ISSUES into open and closed; renumber the second set of decisions; correct the listed places.
* **Recommended test:** None for prose; counts (routes, settings, schema, scenarios) can be generated.

## CLAUDE-014

**Unused parts: four routes that nothing calls, about twenty unused names**

P4, design limitation, confidence high, component: API / backend

Files: `backend/airag/privacy/__init__.py:57`, `backend/airag/agent/protocol.py:652`, `backend/airag/ops/backup.py:558`, `backend/airag/orchestration/runner.py:590`, `backend/airag/sandbox/docker_engine.py:126`, `backend/airag/retrieval/search.py:73`

* **Expected:** What exists is used, or is marked as an interface for others.
* **Observed:** GET /api/agent/waiting is called by nothing, not even a test. GET /api/projects/{id}/map, /map/file and /map/symbol are called by tests only. Without any reference: agent.protocol.AGENT_TOOLS, agent.spec.MAX_SPEC_CHARS, privacy.expand_approvals (its text says 'for the admin UI'), docker_engine.collect_with_timeout and others; used by tests only: create_backup (68 times), fts_query, collect, parse_findings, after_patch, run_to_completion, encode_image.
* **Impact:** Small. Tests that call create_backup or run_to_completion test a way that the application does not take itself; create_backup is a thin wrapper of run_backup, so the risk is low.
* **Evidence:** vulture, each hit confirmed by a search of backend, frontend, scripts, workers and tests; review/rc10a/repro/arch/endpoints_vs_ui.py: 204 routes, 0 addresses in the page without a route.
* **Reproduction:** Run review/rc10a/repro/arch/endpoints_vs_ui.py (AIRAG_SRC=<checkout>)
* **Recommended correction:** Delete the unreferenced names and the unused routes at the next occasion.
* **Recommended test:** endpoints_vs_ui.py in CI.

## CLAUDE-019

**The broker does not hold its own limits for processes and /tmp**

P4, confirmed defect, confidence high, component: sandbox broker

Files: `backend/airag/sandbox/broker.py:13`, `backend/airag/sandbox/spec.py:84`, `backend/airag/sandbox/spec.py:129-131`

* **Expected:** broker.py:13: the broker 're-validates every spec against its own configuration'.
* **Observed:** Memory, processors, time, image, network, project and variables are held to its configuration. pids_limit is accepted up to 4096 (configured: 256) and tmpfs_mb is not checked at all (100000 MB was accepted).
* **Impact:** Only the application holds the broker's token, so this matters only after the application itself was taken over. The container's memory limit is also expected to bound the tmpfs (not measured).
* **Evidence:** review/rc10a/repro/sec/sandbox_policy.py: Docker reports PidsLimit 4096 and size=100000m.
* **Reproduction:** review/rc10a/repro/sec/sandbox_policy.py
* **Recommended correction:** Take the smaller of the request and the own setting for both, as for memory.
* **Recommended test:** Spec with values that are too high; look at the body sent to Docker.

## CLAUDE-020

**With log_json = false, keys in messages and tracebacks are not blacked out**

P4, confirmed defect, confidence high, component: core/logging

Files: `backend/airag/core/logging.py:52-67`

* **Expected:** docs/DEPLOYMENT.md: 'Secrets are redacted' in logs.
* **Observed:** JSON format (the default): redacted. Text format: a synthetic key was written in clear when it was in an exception.
* **Impact:** Small: log_json = false is a choice of the owner, and in secrets_flow.py no key of a provider got into the log in the default format.
* **Evidence:** review/rc10a/repro/sec/logging_and_shared_token.py, second line.
* **Reproduction:** review/rc10a/repro/sec/logging_and_shared_token.py
* **Recommended correction:** Redact in the text formatter too, exc_info included.
* **Recommended test:** Log an exception with a synthetic key in both formats.

## CLAUDE-021

**The audit log keeps what was typed as user name, and commands, as they are, without an end**

P4, design limitation, confidence high, component: core/audit

Files: `backend/airag/api/routes_auth.py:58`, `backend/airag/sandbox/service.py:145-146`, `backend/airag/core/audit.py:13`

* **Expected:** The audit log holds no credentials.
* **Observed:** The first 64 characters of the name field of a failed login are stored (a password typed there by mistake stays), and the first 500 characters of commands, both without redaction. No code deletes old entries. A change of the data class is recorded without the old and the new value.
* **Impact:** Visible to administrators and in backups.
* **Evidence:** review/rc10a/repro/sec/sessions_and_browser.py (INFO line), review/rc10a/repro/sec/data_class_enforcement.py (INFO line); search for statements that delete from audit_log: none.
* **Reproduction:** review/rc10a/repro/sec/sessions_and_browser.py
* **Recommended correction:** Store the name only if such a user exists; redact commands; record from and to for the class; offer a time after which entries are deleted.
* **Recommended test:** Failed login with an unknown name leaves no text.

## CLAUDE-022

**Bodies of requests are read before the sign-in is checked**

P4, design limitation, confidence medium, component: api/middleware

Files: `backend/airag/api/middleware.py`, `backend/airag/api/routes_chat.py`

* **Expected:** Without a session nothing larger than a small body is accepted.
* **Observed:** An anonymous multipart upload of up to 60 MB is read and spooled to the temporary directory, then answered with 401.
* **Impact:** Only who can reach the port: on loopback or a private network negligible. In the container /tmp is 256 MB and in memory. The effect of many at once was not tried.
* **Evidence:** review/rc10a/repro/sec/sessions_and_browser.py (INFO line).
* **Reproduction:** review/rc10a/repro/sec/sessions_and_browser.py
* **Recommended correction:** Check the cookie in the middleware before a body over a few KB is read.
* **Recommended test:** Anonymous upload is refused after the first chunk.

## CLAUDE-023

**No command to delete a user, take away administrator rights, or end somebody's sessions alone**

P4, future enhancement, confidence high, component: cli, auth

Files: `backend/airag/cli.py:549-561`

* **Expected:** The owner can remove an account and its data.
* **Observed:** airag user knows create, set-password, disable, enable, list. Disabling works at once (checked: 401 on all routes).
* **Impact:** The data of a person who leaves stays. Sessions end with set-password.
* **Evidence:** cli.py read; review/rc10a/repro/sec/authorization_matrix.py for the disabled user.
* **Reproduction:** airag user --help
* **Recommended correction:** Add delete (with the data) and a change of role.
* **Recommended test:** Deleted user: no rows of theirs remain.

## CLAUDE-024

**Behind an SSH tunnel all users share one counter for failed logins**

P4, design limitation, confidence high, component: auth/ratelimit

Files: `backend/airag/auth/ratelimit.py`, `backend/airag/api/routes_auth.py`, `docs/KNOWN_ISSUES.md`

* **Expected:** One person's typing errors do not lock out others.
* **Observed:** Five wrong logins from one address block other names from the same address as well (429). With the port published on loopback or an SSH tunnel everybody has the same address, and AIRAG_TRUSTED_PROXIES cannot help with a tunnel.
* **Impact:** A few minutes of waiting. Existing sessions are not affected.
* **Evidence:** review/rc10a/repro/sec/sessions_and_browser.py; documented in docs/KNOWN_ISSUES.md 6 and docs/DEPLOYMENT.md.
* **Reproduction:** review/rc10a/repro/sec/sessions_and_browser.py
* **Recommended correction:** Leave it for the trial.
* **Recommended test:** Exists.

## CLAUDE-033

**Small known costs are shown as $0.0000 on the review page and the specification page**

P4, confirmed defect, confidence high, component: web interface

Files: `frontend/static/js/review_run.js:33`, `frontend/static/js/specs.js:149`

* **Expected:** A cost that is known and not zero does not look like zero; the costs page shows six decimals below one cent.
* **Observed:** toFixed(4) without that rule: a known cost of $0.00003 is shown as '$0.0000' and '$0.0000 known'.
* **Impact:** Cosmetic; the costs page shows the right number.
* **Evidence:** Executed: the formatting code of the pages, cut out of their source, in node.
* **Reproduction:** review/rc10a/repro/prov/small_amounts.cjs
* **Recommended correction:** Use one shared function for amounts.
* **Recommended test:** A unit check of the shared function.

## CLAUDE-034

**Gemini: a list of models with an unexpected form raises TypeError or KeyError instead of a typed provider error**

P4, confirmed defect, confidence high, component: Gemini adapter

Files: `backend/airag/providers/gemini.py:242`

* **Expected:** Every fault of a provider becomes a ProviderError (as in the two other adapters).
* **Observed:** {'models': 5} -> TypeError, {'models': {'a': 1}} -> KeyError out of discover_models(). check_health catches everything; list_models() and discover_models() catch or promise only ProviderError.
* **Impact:** Needs a server that breaks its own documented form.
* **Evidence:** Executed; the 13 other lists tried on three adapters are handled.
* **Reproduction:** review/rc10a/repro/prov/provider_faults.py, lines 'list of models, gemini'
* **Recommended correction:** Check isinstance(list) as openai_compatible does.
* **Recommended test:** The same malformed lists for all adapters.

## CLAUDE-046

**The database file never becomes smaller, and nothing prunes the audit log**

P4, design limitation, confidence high, component: storage

Files: `backend/airag/db/database.py:64-80`, `backend/airag/core/audit.py`

* **Expected:** Deleting data makes room, or the owner is told how.
* **Observed:** 9 MB before and after the project that filled it was deleted, 7 MB of it free pages. No VACUUM of the live file and no command for it (backups are compact). The runbook's 'Make room' row does not mention it. File names of deleted projects stay in audit_log.
* **Impact:** Small on this hardware; matters if a large import is deleted because the disk is full.
* **Evidence:** Executed.
* **Reproduction:** review/rc10a/repro/db/startup_and_pragmas.py
* **Recommended correction:** `airag cleanup --compact`, or a sentence in the runbook (backup and restore compacts).
* **Recommended test:** Size after deletion and compaction.

## CLAUDE-047

**Overwriting of deleted rows depends on how SQLite was built**

P4, unverified assumption, confidence high, component: storage

Files: `backend/airag/db/database.py:64-80`

* **Expected:** Deleted text is overwritten on every supported platform.
* **Observed:** The application does not set PRAGMA secure_delete on its live connections. It is on in the Debian/Ubuntu builds and in the image, off in two other Pythons on this machine (a 3.13 under /usr/local and a conda 3.14, both SQLite 3.55.0). With it off, a deleted conversation could still be found in airag.db after an orderly stop.
* **Impact:** Installations outside the image can keep deleted rows in free pages.
* **Evidence:** PRAGMA queried on several interpreters; review/rc10a/repro/db/deletion_search.py with DBCHECK_SECURE_DELETE=off.
* **Reproduction:** DBCHECK_SECURE_DELETE=off review/rc10a/repro/db/deletion_search.py
* **Recommended correction:** Set PRAGMA secure_delete=ON in _connect().
* **Recommended test:** PRAGMA value on each connection.

## CLAUDE-048

**migrate() applies pending migrations before it refuses a newer schema**

P4, confirmed defect, confidence high, component: migrations

Files: `backend/airag/db/migrate.py:72-101`

* **Expected:** A database with unknown migrations is refused unchanged.
* **Observed:** Called directly on a database with versions 1-9 and 99, it applies 10-18 and then raises. serve, upgrade and the commands ask upgrade.inspect() first, which refuses without a change.
* **Impact:** Not reachable by a normal start; only a gap in defence for callers that skip inspect().
* **Evidence:** Executed.
* **Reproduction:** review/rc10a/repro/db/migrations.py (last note)
* **Recommended correction:** Check for unknown versions first.
* **Recommended test:** Versions unchanged after the refusal.

## CLAUDE-049

**KNOWN_ISSUES describes weaker durability than the code has**

P4, documentation discrepancy, confidence high, component: documentation

Files: `docs/KNOWN_ISSUES.md:84`, `backend/airag/db/database.py:73`

* **Expected:** Documentation matches.
* **Observed:** It says synchronous=NORMAL and that the last transactions can be lost at a power cut; connections use FULL, and only index transactions NORMAL.
* **Impact:** Harmless, misleading.
* **Evidence:** PRAGMA synchronous = 2 on 5 threads, also after a relaxed transaction.
* **Reproduction:** review/rc10a/repro/db/startup_and_pragmas.py
* **Recommended correction:** Correct item 25.
* **Recommended test:** None.

## CLAUDE-066

**Search order and hits depend on the order in which files were indexed**

P4, design limitation, confidence high, component: retrieval/search.py

Files: `backend/airag/retrieval/search.py:238`

* **Expected:** The same collection gives the same hits.
* **Observed:** Repeat, another hash seed, another process and a rebuild give identical results (60 of 60 queries). Files added in another order: equal order in 9 and 10 of 60 queries, equal set in 33 and 26 (synthetic corpus with many ties).
* **Impact:** Two installations with the same documents can answer differently; an evaluation is only comparable after a rebuild.
* **Evidence:** Executed, 155 documents, 60 queries.
* **Reproduction:** review/rc10a/repro/rag/search_determinism.py
* **Recommended correction:** Break ties by path and line.
* **Recommended test:** Two insertion orders, equal results.

## CLAUDE-067

**A test for attachments sends a field that does not exist**

P4, test coverage gap, confidence high, component: tests

Files: `tests/integration/test_rc9_review_security.py:149`

* **Expected:** The test sends the attachment with the question.
* **Observed:** It posts 'attachments'; the interface reads 'attachment_ids' and ignores unknown fields, so the chat path is not exercised.
* **Impact:** The claim 'a file that cannot be read is tried once, also in the chat' is only tested for the preview.
* **Evidence:** Read, and executed: with 'attachments' the prompt has no attachment, with 'attachment_ids' it has.
* **Reproduction:** send a message with 'attachments' and look at the prompt
* **Recommended correction:** Rename the field; refuse unknown fields in SendBody.
* **Recommended test:** -

## CLAUDE-075

**The same question sent twice with one request_id is stored and asked twice**

P4, future enhancement, confidence high, component: api/routes_chat.py, core/generation.py

Files: `backend/airag/api/routes_chat.py:450`, `backend/airag/core/generation.py`

* **Expected:** A client that repeats a POST after a lost connection could rely on its request_id.
* **Observed:** request_id is documented in the code only as the name for a stop before the answer; it does not prevent a repetition: 2 requests to the model, 4 messages. The page itself has no automatic repetition of POST.
* **Impact:** Only for scripts or a proxy that repeat requests: double cost for one question.
* **Evidence:** requests to the model: 2, messages: 4, http [200, 200]
* **Reproduction:** review/rc10a/repro/conc/overlap.py same
* **Recommended correction:** Refuse or join a request whose request_id is already known for this user.
* **Recommended test:** Two identical POSTs: one model request.

## CLAUDE-076

**'airag reindex' beside a server that indexes the same project embeds every document twice**

P4, confirmed defect, confidence high, component: retrieval/service.py, cli.py

Files: `backend/airag/retrieval/service.py:398-411`, `backend/airag/cli.py:517-537`

* **Expected:** The second one says that the index is being updated already.
* **Observed:** The mark 'already running' lives in the memory of one process. The command starts a second run.
* **Impact:** Double work, and double cost with an embedding service that charges. The result is right.
* **Evidence:** 12 of 12 documents embedded twice; 12 documents, 12 passages, 12 vectors, state idle.
* **Reproduction:** review/rc10a/repro/conc/two_indexers.py
* **Recommended correction:** Look at index_state 'indexing' with a sign of life, as evaluations do with holder/alive_until.
* **Recommended test:** Command beside a held server run: 'already_running'.

## CLAUDE-079

**The guide 'Without Docker' does not name the package python3-venv, without which its third command fails on Debian**

P4, documentation discrepancy, confidence high, component: docs

Files: `docs/rc7/DEPLOYMENT_GUIDE.md:108`

* **Expected:** The requirements name everything that the commands need.
* **Observed:** The text asks for 'Python 3.11 or newer, and Git'. With Debian's own python3 `python3 -m venv` ends with code 1 and asks for python3-venv. With another Python 3.12 every following command worked as written, up to a verified backup.
* **Impact:** One extra step; Debian's message says what to install.
* **Evidence:** Ran in python:3.12-bookworm with /usr/bin/python3 (Debian 12, 3.11.2). Debian 13 was not tried; it is assumed to split the package in the same way.
* **Reproduction:** docker run --rm python:3.12-bookworm /usr/bin/python3 -m venv /tmp/v
* **Recommended correction:** Add 'apt install python3-venv git'.
* **Recommended test:** none

## CLAUDE-080

**Decrypting a backup as documented leaves a copy that other users of the machine can read**

P4, documentation discrepancy, confidence high, component: docs

Files: `docs/rc7/BACKUP_AND_RECOVERY.md:43`

* **Expected:** The instructions keep the privacy that the application gives its archives (mode 0600).
* **Observed:** With the usual umask 022 the file that gpg wrote had mode 0644. It holds all conversations, documents and password hashes. The text does not mention the mode, nor deleting that copy after the restore.
* **Impact:** Only matters where other people have an account on the target machine or the directory is shared.
* **Evidence:** ls -l after gpg -d in the drill. The same is expected of age, which was not run.
* **Reproduction:** umask 022; gpg -o backup.tar.gz -d backup.tar.gz.gpg; stat -c %a backup.tar.gz
* **Recommended correction:** Put 'umask 077' before the commands and say that the decrypted file is to be deleted.
* **Recommended test:** none

## CLAUDE-081

**The upgrade guide that the README links does not mention RC8 or RC9**

P4, documentation discrepancy, confidence high, component: docs

Files: `docs/rc7/UPGRADE_AND_ROLLBACK.md:53`, `README.md:113`

* **Expected:** The current guide covers the upgrade that the owner will make, RC8 -> RC9, and says that its schema changes (9 -> 18), so that a rollback restores the backup from before.
* **Observed:** The page and its table 'From which versions' end at RC7. That there is no way back with the data of RC9 is only in docs/rc9/KNOWN_LIMITATIONS.md, number 31. The commands themselves are right.
* **Impact:** An owner may take 'Same schema: nothing is lost' for the present upgrade. airagctl corrects this before it acts: it says that later work is moved aside, and asks.
* **Evidence:** grep for RC8 and RC9 in the page finds nothing; the procedure was carried out.
* **Reproduction:** grep -nE 'RC8|RC9' docs/rc7/UPGRADE_AND_ROLLBACK.md
* **Recommended correction:** Add the rows for RC7 and RC8 and move the warning into this page.
* **Recommended test:** none

## CLAUDE-091

**One test of the suite fails on Python 3.14, because the standard library reads with larger buffers**

P4, test coverage gap, confidence high, component: tests / backup

Files: `tests/integration/test_rc7_long_run.py:114`, `pyproject.toml:11`

* **Expected:** requires-python is '>=3.11' without an upper end, so the suite passes on 3.14, or the supported versions are named.
* **Observed:** test_small_files_are_read_with_small_buffers fails: 1,004,738 bytes for 'backup', the limit is 700,000. It passes on 3.11, 3.12 and 3.13.
* **Impact:** None for the application. io.DEFAULT_BUFFER_SIZE is 131,072 since 3.14 (8,192 before), and the archive reader takes such buffers once for an archive, not for every file. The owner of a 3.14 installation sees a red test.
* **Evidence:** The same test in four virtual environments. A separate measurement of the standard library with archives of 1 and 20,000 entries: peak 0.16 and 0.33 MB on 3.12 and 3.13, 0.44 and 0.70 MB on 3.14.
* **Reproduction:** python3.14 -m pytest tests/integration/test_rc7_long_run.py -k small_buffers
* **Recommended correction:** Measure the reading of one file more against the reading of one, not a fixed total; run the suite on the newest supported Python in CI.
* **Recommended test:** The same test on 3.14.

## CLAUDE-099

**Some texts at a limit are hard to understand or do not name the way out**

P4, confirmed defect, confidence high, component: coding assistant: messages at limits

Files: `backend/airag/agent/budget.py:20`, `backend/airag/agent/context.py:35`, `backend/airag/agent/report.py:30`, `backend/airag/agent/service.py:1545`

* **Expected:** The reason is a clear sentence, and the next step names the limit to raise.
* **Observed:** (1) Output tokens: "the limit of 500 output tokens in total; looked at before each request, so the last one can go beyond it is reached". (2) A very small window: "has room for about -44". (3) Too many files or lines: the reason names the limit, but the next step says "Continue to try again, choose another model, or leave the step out"; raising the limit is what helped. (4) If the next request would exceed the input tokens, "continue" without a higher limit is accepted and stops again at once; the other three totals refuse it with a reason.
* **Impact:** Small. The limits themselves were kept in every case, and the page opens the list of limits for raising them.
* **Evidence:** review/rc10a/repro/agent/limits.jsonl, review/rc10a/repro/agent/limits2.jsonl, review/rc10a/repro/agent/raise_files.out
* **Reproduction:** python review/rc10a/repro/agent/limits.py; python review/rc10a/repro/agent/limits2.py; python review/rc10a/repro/agent/raise_files.py
* **Recommended correction:** Put the explanation in brackets, show at least 0, name the limit in the next step, and use the same check for all four totals.
* **Recommended test:** Compare the texts of the four cases.

## CLAUDE-101

**The answer of an index run always says 0 redactions**

P4, confirmed defect, confidence high, component: retrieval/service.py

Files: `backend/airag/retrieval/service.py:434`, `backend/airag/retrieval/service.py:604`

* **Expected:** POST /api/projects/{id}/index counts the secrets that were removed in this run in its field `redactions`.
* **Observed:** The counter is set to 0 at the start and nothing ever adds to it. A document with one synthetic key is stored redacted, its row says redactions=1, the answer of the run says 0.
* **Impact:** A person or program that reads the summary is told that no secret was found. The redaction itself works; the number per document is right.
* **Evidence:** review/rc10a/repro/tests/index_redactions_zero.py prints DEFECT
* **Reproduction:** AIRAG_SRC=... python review/rc10a/repro/tests/index_redactions_zero.py
* **Recommended correction:** Add the count of each stored document to the statistics, or leave the field out.
* **Recommended test:** Index one file with a synthetic key and compare the answer with the row of the document.

## CLAUDE-102

**A stale worker whose token was withdrawn is refused but recorded as active again**

P4, confirmed defect, confidence high, component: workers/broker.py

Files: `backend/airag/workers/broker.py:102`, `backend/airag/workers/broker.py:153`

* **Expected:** Withdrawing an enrollment ends all its workers, also those that were not heard of for a while; their status is 'revoked'.
* **Observed:** revoke_enrollment only changes workers with status 'active'. A stale one stays 'stale'; when it asks again, authenticate() sets it to 'active' and then refuses it because of the enrollment.
* **Impact:** Nothing is given to the worker (the refusal works). Until the next clean-up the list shows an active worker and its models are counted for the pool. The refusal hangs on one line (163) that no test protects (mutant J03).
* **Evidence:** status before, after the withdrawal, after the worker came back: stale, stale, active; refused: 'worker enrollment revoked'
* **Reproduction:** AIRAG_SRC=... python review/rc10a/repro/tests/stale_worker_reactivated.py
* **Recommended correction:** status IN ('active','stale') as in revoke_worker, and check the enrollment before the status is changed.
* **Recommended test:** test_J03 in repro/test_for_survivors.py plus the status

## CLAUDE-103

**Six browser tests fail instead of being skipped where Node/Playwright is missing**

P4, test coverage gap, confidence high, component: tests/e2e/test_browser.py

Files: `tests/e2e/test_browser.py:295`, `tests/e2e/test_browser.py:309`, `tests/e2e/test_browser.py:324`, `tests/e2e/test_browser.py:337`, `tests/e2e/test_browser.py:354`, `tests/e2e/test_browser.py:373`

* **Expected:** pyproject.toml: marker `browser` = 'drives headless Chromium via Node.js Playwright (skipped otherwise)'.
* **Observed:** 14 of 20 browser tests carry the skipif mark, the six newest do not: FileNotFoundError.
* **Impact:** A contributor or a host without Node sees 6 failures that mean nothing about the application. (Side effect: they are the only reason why the e2e job of CI would not be green if Playwright were missing.)
* **Evidence:** run with a PATH without node and with one Docker module in the same command: '6 failed, 15 skipped' (14 browser tests and the module), exit 1
* **Reproduction:** PATH=<dir with only python, git, sh> python -m pytest -q -ra tests/e2e
* **Recommended correction:** One skip mark for the module, and in CI an option that turns skips into failures.
* **Recommended test:** -

## CLAUDE-104

**Real-Docker tests disappear without a trace in the result when Docker does not answer**

P4, test coverage gap, confidence high, component: tests/conftest.py, .github/workflows/ci.yml

Files: `tests/conftest.py:99`, `tests/integration/test_sandbox_docker.py:29`, `.github/workflows/ci.yml:79`, `.github/workflows/ci.yml:327`

* **Expected:** Where Docker is expected (CI, the acceptance run) the tests with real containers either run or fail.
* **Observed:** If `docker info` does not answer within 10 s, four modules (21 tests, the only ones that prove the isolation of the sandbox with real containers) are skipped as '4 skipped', exit code 0. CI prints skips (-ra) but does not compare them.
* **Impact:** A CI run without any sandbox test is green.
* **Evidence:** AIRAG_SKIP_DOCKER_TESTS=1 with the four modules and one other: '3 passed, 4 skipped', exit 0
* **Reproduction:** see evidence
* **Recommended correction:** A variable such as AIRAG_REQUIRE_DOCKER=1 in CI that turns these skips into failures.
* **Recommended test:** -

## CLAUDE-105

**One test needs about 8 s of processor time and allows 20 s: it fails on a busy computer**

P4, test coverage gap, confidence high, component: tests/integration/test_rc8_review_providers.py

Files: `tests/integration/test_rc8_review_providers.py:362`

* **Expected:** Tests do not depend on the speed of the computer.
* **Observed:** test_an_answer_of_endless_pieces_is_given_up[piece1] sends empty lines until 16 MB are reached, line by line: 8.1 s alone at load 4, 15 s at load 16, and TimeoutError after 20 s in 2 of 9 runs (both at a load of 8 to 20). The event loop is not blocked meanwhile (longest pause 0.02 s), so this is no defect of the application.
* **Impact:** A false alarm on a slow or busy computer (the owner's MacBook of 2015, a shared CI runner).
* **Evidence:** baseline runs of the mutation groups
* **Reproduction:** PYTHONPATH=backend python -m pytest tests/integration/test_rc8_review_providers.py -k endless --durations=1 (with other load on the computer)
* **Recommended correction:** Lower MAX_BODY_BYTES in the test with monkeypatch.
* **Recommended test:** -

## CLAUDE-106

**Assertions that cannot fail, or that check nothing at present**

P4, test coverage gap, confidence high, component: tests

Files: `tests/integration/test_orchestration.py:80`, `tests/integration/test_orchestration.py:70`, `tests/integration/test_agent_review.py:172`, `tests/integration/test_sandbox_docker.py:167`, `tests/integration/test_rc6_review_context.py:303`, `tests/integration/test_rc5_review_state.py:281`

* **Expected:** Every assertion can fail if the behaviour it names is broken.
* **Observed:** orchestration:80 `"cloudy" in r.text or "b" in r.text` (nearly every text has a b); orchestration:70 `any(run id in ... or t["revision"])` is true for any task; agent_review:172 `... or found(run)`, found(run) was asserted above; sandbox_docker:167 `n >= 0` and no orphan is made before; rc6_review_context:303 `all(... for t in asked)` runs over an empty list, so 'a correction always shows what failed' only checks its alternative `context_too_small`; rc5_review_state (b11) checks only inside `if "/ 100" in ...` (the branch is taken today).
* **Impact:** Small: the neighbouring assertions of these tests are real. The names promise more than is checked.
* **Evidence:** Census of 4,816 assert statements in 2,044 functions; plugin review/rc10a/repro/tests/shuffle_plugin/vacuous_all.py saw the empty all() while running
* **Reproduction:** read the lines; VACUOUS_LOG=... pytest -p vacuous_all tests/integration/test_rc6_review_context.py
* **Recommended correction:** Say exactly what is expected (the reviewer's name in the reasons, the run id in the task, an orphan container that is made first).
* **Recommended test:** -

## CLAUDE-107

**The network guard of the tests does not cover every process that a test starts**

P4, test coverage gap, confidence high, component: tests/netguard/sitecustomize.py

Files: `tests/netguard/sitecustomize.py:1`, `tests/netguard/sitecustomize.py:98`, `backend/airag/retrieval/parsers.py:309`, `tests/fixtures/agent_harness.py:99`

* **Expected:** Its description: 'No test reaches a real service. Imported by conftest.py and, through PYTHONPATH, by every Python process that a test starts.'
* **Observed:** Not guarded: Python with -I or -S or with its own PYTHONPATH (the document parser, the projects that the agent tests run), socket.sendmsg, and programs that are not Python (git, curl, node, Chromium, docker).
* **Impact:** None seen: 940 tests in random order pass in a network namespace that has only 127.0.0.1. The guard is a second line that promises a little too much.
* **Evidence:** review/rc10a/repro/tests/netguard_gaps.py; order run D (review/rc10a/repro/tests/only_loopback.py)
* **Reproduction:** AIRAG_SRC=... unshare -n python review/rc10a/repro/tests/netguard_gaps.py
* **Recommended correction:** Guard sendmsg, correct the description, and run the suite in CI once in `unshare -n`.
* **Recommended test:** repro/netguard_gaps.py
