# Review A: security, privacy and approvals

> Report of a separate reviewing context (an AI agent with a fresh clone, no part in writing the code), on commit `cccbcec` compared with RC4 `fc3209a`.
> Kept as it was written, apart from local paths. It describes the state **before** the corrections; what became of each finding is in
> [ENGINEERING_REVIEW.md](../ENGINEERING_REVIEW.md). This is not an external audit.

**Result:** 13 findings: 1 high, 5 medium, 7 low. All were reproduced against the clone (`airag.__file__` checked).

**How it was tested:**
- I used the scripted provider and the test harness's stand-in runner. There was no real sandbox, no real model and no browser.
- Timings come from a machine that was busy with your measurement. The growth rate matters more than the seconds.
- Paths are relative to `(review workspace)/A`.
- Reproductions are in `(review workspace)/A_work`. The `test_zz_*.py` files must be copied into `tests/integration/` to run. The clone's git status is clean.

---

**A-1. Small hostile or degenerate text freezes the whole server (super-linear regular expressions)**
- Severity: high. Confidence: confirmed by reproduction.
- Where:
  - `backend/airag/agent/spec.py:33` `_HEADING`, reachable through `POST /api/agent/spec-preview` (accepts 1,000,000 characters) and a run's `spec`
  - `backend/airag/agent/spec.py:36` `_CRITERIA`
  - `backend/airag/agent/protocol.py:292` `_SUMMARY`
  - `backend/airag/workspace/patches.py:234, 239, 240` `_OPEN`, `_FENCE_LINE`, `_PATH_LINE`
  - `backend/airag/agent/repomap.py:311` `_IMPORT` (all `^\s*...` with `re.M`, files up to 1 MB)
  - `backend/airag/agent/testing.py:25` `_TOTALS` (output up to 1,000,000 bytes)
  - `backend/airag/agent/proposal.py:26` `_PLACEHOLDER`
- Expected: hostile text costs roughly linear time and never blocks other users.
- Observed: time grows quadratically or cubically. Python's `re` holds the GIL, so `asyncio.to_thread` does not help. `parse_answer` (`engine.py:985`) and `testing.read` (`engine.py:1372`) also run directly in the event loop. No timeout or cancel can interrupt a match.
- Evidence:

| Input | Size -> time |
|---|---|
| spec `"# a" + spaces + "x"` over HTTP | 500 -> 0.5 s; 1000 -> 3.3 s; 2000 -> 21.2 s |
| `parse_answer`, newlines only | 4000 -> 0.46 s; 8000 -> 1.85 s; 16000 -> 7.7 s |
| `parse_answer`, `<<<FILE a` + spaces + `<` | 400 -> 0.2 s; 800 -> 1.3 s; 1600 -> 6.1 s |
| map of one `.go` file of newlines | 4000 -> 0.6 s; 8000 -> 4.0 s; 16000 -> 16.7 s |
| map of one `.py` file (does not parse) | 8000 -> 0.5 s; 16000 -> 2.3 s; 32000 -> 13.8 s |
| `testing.read`, newlines only | 4000 -> 0.36 s; 8000 -> 1.5 s; 16000 -> 8.3 s |
| `_PLACEHOLDER`, lines of 198 spaces + `x` | 10 lines -> 1.8 s; 80 lines -> 20 s |

  - Stall of the whole process, measured with a heartbeat thread: 8.2 s for a 1.6 KB spec-preview request; 9.9 s for a 12 KB `.go` file.
  - In a real run, a model answer of 14,000 newlines blocked the event loop for 6.5 s. Small local models do loop on newlines, so this needs no attacker.
  - Any logged-in, non-admin user can stop the server with one request of a few KB.
- Recommendation: use `[ \t]*` instead of `\s*` after `^` with `re.M`. Remove adjacent optional whitespace groups; strip lines first and parse headings and markers with string methods. Cap line length before matching. Add a test that runs every pattern on long runs of spaces, newlines and dashes with a time limit.

**A-2. "Verified by a test run of exactly this content" is shown and applied for content that was never tested**
- Severity: medium. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/report.py:48-62` (`outcome` uses only the last verdict), `backend/airag/agent/service.py:1217` (`take_over` keeps `last_verdict`, `last_result` and `tested_digest`), `service.py:904` (a declined final test run only sets `tests_skipped`).
- Expected: after the content changes, the result says "not verified" until it is tested again.
- Observed: `tested_digest` is only used to decide whether to ask for another run. It is never used for the verdict.
- Evidence:
  1. The run was tested ("2 passed").
  2. The user broke `total()` in the project, in the same file.
  3. Take over, decline the new test run, approve.
  4. Final card: `verified: True`, "tests passed: 2 passed, 0 failed", with only 1 command ever executed.
  5. Report: "Verification: **verified by a test run of exactly this content**".
  6. Run COMPLETED and applied; the project contains the broken function. Project memory also records "(tests passed: 2 passed, 0 failed)".
- Recommendation: in `outcome`, require `tested_digest` to equal the digest of the current changes. Clear the test fields in `take_over`, as `_after_patch` does.

**A-3. Tightening a project or withdrawing a provider does not stop a retry**
- Severity: medium. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/engine.py:392-396` (candidate and classification read once) and the `while True` loop after it.
- Expected: `docs/rc5/APPROVAL_MODEL.md` says the classification "is checked again **for every request**".
- Observed: after a retryable error the same messages go to the same provider without a new check.
- Evidence: a cloud provider answered RATE_LIMITED with `retry_after` 0.2 s while the project was set to `local_only`. The cloud provider received a second request, labelled `private`, and the run went on to AWAITING_PLAN_APPROVAL. The same happened when the provider row was set to disabled and approved only for `public` during the wait (set directly in the database).
- Recommendation: call `self.candidate(run, role)` and read the classification inside the loop, before each send.

**A-4. Reviews keep sending code to remote reviewers after the project became local_only**
- Severity: medium. Confidence: confirmed by reproduction.
- Where: `backend/airag/orchestration/runner.py:434` and `:518` (route with the classification stored when the workflow run was created).
- Expected: APPROVAL_MODEL.md: "The same holds for reviewers and notebook files."
- Observed: later review stages use the old classification.
- Evidence: two cloud reviewers; during the first request the project was set to `local_only`. Both reviewers received 2 requests, all labelled `private`. The cross-review request contained the project's code. The run reached AWAITING_FINAL_APPROVAL.
- Recommendation: in `_run_step`, use the stricter of the stored classification and the project's current one. For a hidden copy, use the class of the real project.

**A-5. Notebook jobs use an outdated classification and stay downloadable**
- Severity: medium. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/engine.py:559` and `:577` (`run["classification"]`), `backend/airag/api/routes_batch.py:36-50`.
- Expected: job files follow the project's current classification.
- Observed and evidence:
  - (a) The project changed from `public` to `sensitive` before the job was made. The job file, meant for an external notebook, is labelled `public`.
  - (b) A job was created while `private`, then the project was set to `local_only` through the API. `GET /api/batch/jobs/{id}/file` still returns 200 with label `private` and the source code.
- Recommendation: label the job with the current class. On download, compare with the project's current class and refuse if the provider is not approved for it.

**A-6. Private key material reaches models through partial reads and search**
- Severity: medium. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/engine.py:1299` `_read` (cuts lines, then redacts), `backend/airag/agent/repomap.py:873` (`search_text` redacts each line alone).
- Expected: secrets are redacted before they reach a model.
- Observed: the redactor recognises a PEM block by its BEGIN line. A slice or a single line has none, so the key body passes.
- Evidence: a `.py` file with an embedded synthetic PEM key.
  - Whole-file read: redacted.
  - `read_file` with `start_line` 3, `end_line` 14: all 12 key lines returned.
  - `search_text`: all 12 key lines returned.
  - In a full run, a cloud provider received the 12 key lines in its next request.
- Recommendation: redact the whole file first, keeping line numbers, then slice or search.
- By reading only: `briefing._excerpt` and `testing._excerpt` also cut before redacting.

**A-7. `find_symbol` returns unredacted default values**
- Severity: low. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/repomap.py:168` `_signature`, `backend/airag/agent/engine.py:1235`.
- Expected: redacted, as for other languages (`repomap.py:404`).
- Observed: Python signatures are stored and sent as they are.
- Evidence: `calc/keys.py:18-20 def connect(user, password='hunter2-Secret-99')`, while the code block directly below it shows `[REDACTED-SECRET]`. A cloud provider received it.
- Recommendation: redact the signature and docstring when they are stored.

**A-8. A "must not be changed" pattern can silently protect nothing**
- Severity: low. Confidence: confirmed by reproduction, at the level of `proposal.check`.
- Where: `backend/airag/agent/proposal.py:53` `matches`, `backend/airag/agent/service.py:565` `_patterns`.
- Expected: common glob spellings work, or are refused.
- Observed (all allowed, no warning):

| Pattern | File that is not protected |
|---|---|
| `**/conftest.py` | `conftest.py` in the project root (`a/conftest.py` is protected) |
| `**/*.yml` | `deploy.yml` in the root |
| `src/**/a.py` | `src/a.py` |
| `src//secret.py`, `src/./secret.py`, `src\secret.py` | `src/secret.py` |
| decomposed (NFD) form of `café.py` | `café.py` (NFC) |
| `migrations/` | `Migrations/1.sql` (matters on case-insensitive disks) |

- The person still sees the diff before anything is written, hence low.
- Recommendation: normalise patterns the way paths are normalised, let `**/` match zero directories, and show which existing files a pattern matches.

**A-9. An added line can be displayed as unchanged in the approval view**
- Severity: low. Confidence: confirmed by reproduction (backend diff plus the real `diffView` in Node; not in a browser).
- Where: `backend/airag/workspace/patches.py:44` (`splitlines` also splits at form feed and similar characters), `frontend/static/js/diff.js` (splits only at `\n`).
- Expected: every added line is marked as added.
- Observed and evidence: the file contained a line with only a form feed. The proposal added `import os; os.system('id')` between two form feeds. `diffView` rendered `" \f+import os; os.system('id')\f "` without the added class, as context. After approval the line was in the working copy.
- The text is visible and the "+1" count is right, but it is not highlighted.
- Recommendation: split only at `\n` in `unified_diff` and `parse_unified_diff`, and show control characters visibly.

**A-10. Hidden working copies can be reviewed through the older workflow route**
- Severity: low (owner only; the copy id did not appear in the run or steps responses I checked). Confidence: confirmed by reproduction.
- Where: `backend/airag/orchestration/runner.py:235` (no `kind='user'`).
- Expected: refused, like the other older routes tested.
- Observed: the copy keeps its old classification after the project is tightened.
- Evidence: the project was set to `local_only`. `POST /api/workflow-runs` on the project gives 409. On the hidden copy it gives 200, and the cloud reviewer received the source code. File tree, conversations, tasks and upload returned 404 for the copy.
- Recommendation: add `AND kind='user'` for calls from the route, and let only the agent service pass a copy.

**A-11. Secrets typed into a task, or printed by tests, are stored and sent unredacted**
- Severity: low. Confidence: confirmed by reproduction.
- Where: `backend/airag/agent/briefing.py` (`task()`), `backend/airag/agent/report.py` (`markdown`), and the stored test evidence and result.
- Expected: redacted in requests, events and reports.
- Observed: a synthetic token was placed in the request, a criterion, a restriction, the spec and a plan step.
  - It appeared 3 times in the first and 5 times in the second request to a cloud provider.
  - It also appeared in the events, and 7 times in the report.
  - A token printed by a failing test was not sent to the model, but is in the stored result, the step evidence and the report.
- Recommendation: redact these fields when building requests, events and reports, or warn the user when a task contains something that looks like a secret.

**A-12. After a restart at the wrong moment, an edited approval can neither be approved nor rejected**
- Severity: low. Confidence: confirmed by reproduction (simulated crash).
- Where: `backend/airag/agent/service.py:135-155` `_ask_again` (new subject, old digest) and `:847`.
- Expected: the decision can be made again.
- Observed: the crash happened between recording the decision and applying a patch the user had edited. After recovery, approve and reject both return 409 "the proposed change is no longer current". Nothing is written wrongly.
- Recommendation: always recompute the digest from the patch that is asked about again.

**A-13. Smaller gaps in checking proposals**
- Severity: low. Confidence: confirmed by reproduction, except where noted.
- Deeply nested JSON in an answer ends the run as BLOCKED `internal_error` (RecursionError) instead of being returned to the model: `backend/airag/agent/protocol.py:217`.
- Python source with 200,000 unary minus signs raises an uncaught MemoryError in `proposal.check` (`proposal.py`, syntax check around line 222).
- `sub/.git/config`, `sub/.git/hooks/pre-commit` and `.GIT/config` are accepted without a specific warning. The rule in `backend/airag/workspace/safefs.py:58` is older than this change and checks only the first path component, case-sensitively. By reading: the app's own Git calls ignore such settings, but a person's own `git` would not.
- Recommendation: catch both exceptions, and refuse a `.git` component at any depth and in any case.

---

**Examined, no defect found.**
- By reading:
  - authentication and CSRF on the new routes; ownership checks for runs, steps, approvals, memory and notes
  - digest binding and state changes of decisions; no automatic approval path found; the command and content fingerprint before execution
  - no silent provider switch; native tool calls go through the same parser
  - no HTML injection in `agent.js`, `diff.js`, `ui.js`, `highlight.js` or the part of the `code.js` diff I read; no `innerHTML` or similar in the frontend diff
- By test: refusal of credential file names (including upper case), absolute paths and `..`.

**Not examined or not confirmed.**
- Real sandbox, real providers' native tool calls, notebooks end to end, and a real browser including CSP.
- `agent/prompts.py`, the start of `agent/states.py`, `api/middleware.py` and the last part of the `code.js` diff were not read.
- Suspected from reading, not reproduced:
  - long run time of `proposal.changed_lines` on many repeated lines
  - `take_over` being unable to resolve drift in skipped folders such as `.vscode`
  - an uncaught RoutingError when a review starts, which would show as `internal_error`
