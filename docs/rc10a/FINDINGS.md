# Findings

Written by `review/rc10a/tools/render_findings.py` from `findings.json`; change that file, not this one. Lines refer to the frozen commit `9b72d87`.

| Severity | Meaning | Number | of these confirmed defects |
|---|---|---|---|
| P0 | blocks an isolated trial, or an immediate risk of losing much data | 0 | 0 |
| P1 | must be resolved before real or private data | 1 | 1 |
| P2 | important | 4 | 3 |
| P3 | minor | 17 | 13 |
| P4 | optional | 12 | 6 |
| all | | 34 | 23 |

| Id | Severity | Kind | Finding |
|---|---|---|---|
| [CLAUDE-006](#claude-006) | P1 | confirmed defect | A provider removed from the providers file (or the whole file unset) stays switched on, approved and in use |
| [CLAUDE-002](#claude-002) | P2 | confirmed defect | Strict mode confirms a statement about a thing that no source mentions when the question is worded a little differently |
| [CLAUDE-015](#claude-015) | P2 | confirmed defect | Passwords and keys in JSON (quoted key names) and other common forms are not blacked out; they reach the index and the model |
| [CLAUDE-017](#claude-017) | P2 | confirmed defect | git push ignores the data class: a local_only project can be pushed without a word |
| [CLAUDE-025](#claude-025) | P2 | unverified assumption | The only live evidence is for local llama.cpp and Ollama: no cloud provider, no notebook service, no GPU or TPU and no second computer was ever tried |
| [CLAUDE-001](#claude-001) | P3 | confirmed defect | An error page of a proxy (403, 413, 429, 500) is shown to the user as raw HTML |
| [CLAUDE-003](#claude-003) | P3 | confirmed defect | "Ask" pressed twice while the server is slow stores two sessions |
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
