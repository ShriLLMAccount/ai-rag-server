# Review B: state machine, concurrency, recovery, data integrity

> Report of a separate reviewing context (an AI agent with a fresh clone, no part in writing the code), on commit `cccbcec` compared with RC4 `fc3209a`.
> Kept as it was written, apart from local paths. It describes the state **before** the corrections; what became of each finding is in
> [ENGINEERING_REVIEW.md](../ENGINEERING_REVIEW.md). This is not an external audit.

**24 findings:** 3 high, 11 medium, 10 low, no critical. Each was reproduced in my clone unless its entry says otherwise. `airag.__file__` was checked first.

- **Reproductions:** `(review workspace)/B/tests/integration/test_zz_b1.py` to `test_zz_b7.py`, plus `test_zz_fuzz.py`. They print what happens rather than assert it, so a green run does not mean "fixed". They are untracked in my clone. Nothing was pushed.
- **How to run:** `(review workspace)/B-scratch/rt.sh tests/integration/test_zz_bN.py`
- **Simulated crashes:** an exception was injected at the named point, then a second application context was opened on the same data, as your own recovery tests do. Where a finding needs such an injection, I say so.

Paths are relative to `backend/airag/`.

---

## High

### B-1. The server no longer starts after cancelling a run that was restored without workspaces
**Severity:** high. **Confidence:** confirmed.
**Where:** `agent/service.py:115` (`recover_on_startup` calls `engine.close`), `agent/engine.py:850` and `:1564`, called unguarded from `core/context.py:75`
- **Expected:** a run whose working copy is gone can be cancelled and never affects startup.
- **Observed:** `close()` calls `total_changes()`, which raises `CopyError`. The run becomes CANCELLED but is never marked `closed`, so every later start raises again.
- **Evidence:** `test_zz_b3.py::test_restore_without_workspaces_cancel_restart`. It uses the real `create_backup(include_workspaces=False)`, `restore_backup` and HTTP API. The result is the same from AWAITING_FINAL_APPROVAL, BLOCKED and AWAITING_PLAN_APPROVAL:
```
get /diff 500   get /report 500   post /cancel 500   get / 200 CANCELLED
next start of the server FAILS: CopyError - the working copy of this run no longer exists
```
- **Recommendation:**
  - `close()` must tolerate a missing copy: record "content not available" and set `closed`.
  - Guard each run separately in `recover_on_startup`, so one bad run cannot stop the server. `_ask_again` → `patches.propose` can also raise there (by reading).
  - Map `CopyError` to 409 in `diff`, `report` and `cancel`.

### B-2. "Verified: this exact content was tested" although tests fail, when the last step changes nothing
**Severity:** high. **Confidence:** confirmed.
**Where:** `agent/engine.py:818` and `:1420-1430`, `agent/report.py:60`
- **Expected (APPROVAL_MODEL.md):** "The final run after the last step must be completely clean."
- **Observed:** a step in the middle is judged with `last=False`, so failures from before the change are only noted. `passed=True` and `tested_digest` are stored. If the remaining steps end with `report_done` or are skipped, the digest is unchanged. No final run is requested and the lenient verdict becomes the final one.
- **Evidence:** `test_zz_b1.py::test_known_failure_then_nothing` (both `done` and `skip`). Baseline has one failing test, step 1 is tested, step 2 changes nothing:
```
state=AWAITING_FINAL_APPROVAL verified=True text='tests passed: 2 passed, 1 failed'
report: "verified by a test run of exactly this content (tests passed: 2 passed, 1 failed)"; exit code 1
```
- **Recommendation:** store whether the verdict was judged with `last=True`. In `_ready`, accept `tested_digest` only for such a verdict, or judge the stored result again with `last=True`.

### B-3. Old test evidence is shown for new content after "Take my changes over"
**Severity:** high. **Confidence:** confirmed.
**Where:** `agent/service.py:1217` (`take_over` leaves `result_json` as it is), `agent/report.py:60` (`outcome` never compares `tested_digest`)
- **Expected:** "verified" only if exactly this content was tested.
- **Observed, case 1:** tests pass, the user edits the same file and clicks the take-over button. The app asks to run the tests and the user declines. The final page still says verified. This path needs only UI buttons.
- **Observed, case 2:** if the user changed only files that the agent did not touch, the digest stays the same and no new test is requested at all.
- **Evidence:** `test_zz_b1.py::test_take_over_then_refuse` and `::test_take_over_other_file_only`:
```
[refused to test] verified=True 'tests passed: 2 passed, 0 failed'
[applied] COMPLETED verified=True
the project's own tests now: 1 failed, 1 passed
```
  Case 2: the taken-over file is a failing test. Test runs before and after are 1 and 1, and the result is `verified=True`.
- **Recommendation:**
  - In `take_over`, drop `last_verdict`, `last_result`, `tested_digest`, `tests_skipped` and `review`, as `_after_patch` does.
  - Let `outcome()` require `tested_digest` to equal the current digest.
  - Base "tested" on the fingerprint of the whole copy, not only on the agent's files.

---

## Medium

### B-4. The missing-copy guard is switched off by `ensure()`, and a file is then deleted from the project
**Severity:** medium. **Confidence:** confirmed. I removed the copy by hand. The realistic trigger is a restore without workspaces followed by re-importing the project.
**Where:** `agent/workcopy.py:205` (`exists`), `workspace/service.py:46` (`ensure` creates the directory), `agent/engine.py:850`
- **Expected:** as `test_a_missing_working_copy_is_noticed` puts it, nothing may look as if the agent had deleted everything.
- **Observed:** any read through `fingerprint` or `text_of` creates an empty directory. `exists()` is then true and every changed file counts as deleted.
- **Evidence:** `test_zz_b5.py::test_missing_copy_guard`. At AWAITING_EXECUTION_APPROVAL, "approve" gives 409, then "do not run" gives:
```
files: [{'op': 'delete', 'path': 'calc/prices.py'}]  drift []
[approved] COMPLETED -> file in the project: None
```
  The deletion is visible in the diff the person approves, and the patch can be reverted.
- **Recommendation:** put a marker in the copy, or compare its files with `agent_base_files`. Never create a run's copy outside `WorkCopies.create`.

### B-5. TESTING has a dead end: "no approved command is stored for this step", forever
**Severity:** medium. **Confidence:** confirmed.
**Where:** `agent/engine.py:1385` (`work_json` is cleared before the result is judged), `:1343`, `:1483`; `agent/service.py:1179`
- **Expected:** a stopped run can always go on.
- **Observed:** after `set_work(run)`, any stop or error before the next change of state leaves TESTING without a command. "Continue" returns to TESTING and blocks again each time. Without a current step, accept and skip answer 409, so only cancel is left and the work is lost.
- **Three ways in:**
  1. **No fault needed.** The only step was left out, the user takes over an edit, and the final test fails. The code is `tests_failed`, which is not in the documents (`test_zz_b2.py::test_skip_keeps_change`). The fuzz test found this one by itself, too.
  2. One "database is locked" while judging (`::test_judge_error_then_continue`, injected).
  3. A crash between result and verdict (`::test_crash_between_result_and_judgement`, injected).
- **Recommendation:**
  - Clear `work_json` in the same transaction as the change of state. The finished execution is still stored and can be judged again.
  - Treat `tests_failed`, and TESTING without a command, like `execution_failed`: ask for the command again.

### B-6. A user's save between the drift check and the apply is overwritten without a word
**Severity:** medium (small time window, but it breaks a central promise). **Confidence:** confirmed by injecting the save.
**Where:** `agent/service.py:957` to `:980`
- **Expected:** "If you changed one of the files in the meantime, nothing is written."
- **Observed:** `drift()` runs first. `patches.propose()` then takes its base hash from the project as it is at that moment, so the stale check passes for a file saved in between.
- **Evidence:** `test_zz_b3.py::test_lost_update_between_check_and_apply` → `approve: ok -> COMPLETED`, `the user's function is still there: False`.
- **Recommendation:** after `propose`, compare each file's `base_sha256` with the run's `c["base_sha256"]` and refuse if they differ.

### B-7. Failing tests count as passed when one command starts the test runner more than once
**Severity:** medium. **Confidence:** confirmed.
**Where:** `agent/testing.py:145` (only the last totals line counts), `:290` (`regressions` is never a reason), `:318`. By reading, `_unittest` has the same problem.
- **Observed:** with `pytest a; pytest b`, only the counts and exit code of the last call matter. A named regression is found and then ignored.
- **Evidence:** `test_zz_b4.py::test_judge_regression_hidden` → `passed: True regressions: ['tests/test_a.py::test_one'] reasons: []`. `test_zz_b1.py::test_chain_of_commands` runs it end to end and shows `verified=True` with `failed_ids=['tests/test_prices.py::test_discounted']`.
- **Recommendation:** add up all totals lines. Any entry in `failed_ids` or `regressions` must be a reason, apart from the allowed known failures.

### B-8. "Tests passed" although no test exists or ran
**Severity:** medium. **Confidence:** confirmed at the level of `suggest_command`, `read` and `judge`. The Go and Cargo output was written by hand; I did not run those tools.
**Where:** `agent/testing.py:314`, `:375`, `:377`; `agent/report.py:60`
- **Observed:** if the output is not understood, exit code 0 alone gives `passed=True`. The app itself suggests `go test ./...` or `cargo test` for projects without any test.
- **Evidence:** `test_zz_b7.py::test_no_tests_in_other_languages`: `[no test files]` and `running 0 tests … 0 passed` both give `passed: True`. `test_zz_b1.py::test_no_tests`, end to end: `pytest --collect-only -q`, `pytest --version` and `true` all give `verified=True 'tests passed: exit code 0'` for a wrong change.
- **Recommendation:** introduce a separate outcome, "command succeeded, number of tests unknown", that is not called verified. A pytest command without totals should not pass. Recognise the Go and Cargo messages for "no tests".

### B-9. A test that disappeared is not noticed with `pytest -q` or after a small change of the command
**Severity:** medium. **Confidence:** confirmed.
**Where:** `agent/testing.py:297`, `agent/engine.py` `_judge` (`before = None` if the commands differ)
- **Expected:** "no test that passed before is missing".
- **Observed:** with `-q` only the counts are compared, so new tests hide lost ones. If the command differs from the baseline command by one word, the comparison is dropped. Neither case leaves a note.
- **Evidence:** `test_zz_b6.py::test_lost_test_with_q`: `-q` gives `verified=True, notes: []`, while `-v` correctly reports the lost `test_total`. `test_zz_b5.py::test_other_command_drops_the_comparison` shows the second case.
- **Recommendation:** apply `detailed()` to typed plain pytest commands (nothing calls it now). Otherwise add a visible note that missing tests could not be checked.

### B-10. "Leave this step out" leaves the step's change in the result
**Severity:** medium. **Confidence:** confirmed.
**Where:** `agent/service.py:1164`
- **Expected:** a step that is left out contributes nothing, or the user is told that its change stays.
- **Observed:** only the label becomes `skipped`. Changes already applied to the working copy stay and go into the project.
- **Evidence:** `test_zz_b7.py::test_skip_leaves_change_and_dependent`:
```
report: | 1 | Correct discounted | left out | 0 |
project: return price * percent      <- the wrong change of the step that was "left out"
```
- **Recommendation:** revert the step's applied patches when it is skipped, or say clearly that they stay and offer a revert.

### B-11. Decisions that are stored in several parts can leave a run nobody can decide, or a false "the project was not changed"
**Severity:** medium. **Confidence:** confirmed by injected crash or database error; the windows are short.
**Where:** `agent/service.py:139`, `:790`, `:839-847`, `:989-991`, `:998`

| Interruption | Result |
|---|---|
| Partial accept, crash before the apply starts | Asked again with the **old** digest: approve and reject both give 409 forever, also after a restart |
| Partial accept, crash between `reject(old)` and `SET subject_id` | The same: 409 forever |
| "Keep as a patch proposal", or closing without a change, crash after `_close` | AWAITING_FINAL_APPROVAL without any approval, also after a restart |
| Database error during or after the final apply (no restart) | The files **are** written, there is no approval and resume gives 409. Cancel then says "The run was cancelled; the project was not changed." |

- **Evidence:** `test_zz_b7.py::test_partial_accept_and_crash`, `test_zz_b2.py::test_crash_after_final_closed`, `test_zz_b5.py::test_database_error_while_final_is_applied` (`CANCELLED … the project was not changed. | project changed: True | patch: applied`).
- **Recommendation:**
  - Change the subject and the digest together, in the transaction that closes the approval.
  - Close and finish in one transaction for "propose only" and "no change".
  - Handle any exception in `decide`, not only `PatchError`, with the same routine that recovery uses.
  - Refuse to cancel, or reconcile first, while `applying` is set.
  - At startup, ask again for every WAITING run that has no pending approval.

### B-12. Time and token limits can be passed
**Severity:** medium. **Confidence:** confirmed.
**Where:** `agent/budget.py` (`active_s` is only added when a handler ends, `engine.py` `drive`), `agent/review.py:59` (only `max_requests` is checked)
- **Observed:** `max_minutes` is not looked at within a step, which can hold 10 requests of 1200 s each. A review starts even when the token and time limits are used up.
- **Evidence:** `test_zz_b3.py::test_time_limit_in_a_step`: the 60 s limit was reached 0.1 s into the step and 7 requests were still sent. `test_zz_b4.py::test_review_ignores_token_limit`: `used 600010 limit 600000, active_s 999999 limit 14400, requests to the reviewer 1`.
- **Also (low):** a request interrupted by a restart is counted, but its tokens and time are never booked (`test_zz_b6.py::test_tokens_of_interrupted_requests`: `input_tokens 0`, estimate 547).
- **Recommendation:** include the running time in `reserve()`. Call `exhausted()` before a review. Book the estimate in `_lost_steps`.

### B-13. A review can run twice, and can go on after the run was cancelled
**Severity:** medium (cost, and data sent after a cancel). **Confidence:** confirmed by timing injection.
**Where:** `agent/engine.py:1555`, `agent/review.py:64` and following
- **Twice:** "stop now" arriving while a finished review is being stored gives PAUSED(REVIEWING) with `work_json` cleared. Continuing starts a second review. `test_zz_b4.py::test_pause_at_the_end_of_a_review_runs_it_twice` → `requests to the reviewer 2 reviews 2`. By reading, a crash between `_store` and `ask_final` does the same.
- **After cancel:** a cancel while `_start` still prepares the review finds no `review_id`. `test_zz_b4.py::test_cancel_while_review_is_started` → `run CANCELLED / review completed, requests sent after the cancellation: 1`.
- **Recommendation:** in `_reviewing`, reuse `result.review` if its digest matches. After `_start`, check the state again and cancel the workflow if the run is over.

### B-14. The executable bit is lost
**Severity:** medium. **Confidence:** confirmed.
**Where:** `workspace/patches.py:595`, `:643`, `:663`, `:687`; `agent/service.py:1260`. `PatchService` behaved like this before RC5, but agent runs now depend on it.
- **Observed:** editing a 0755 script makes it 0644 in the working copy, the test copy and the user's project. The diff does not show it and *Revert* does not restore it. A test command such as `./run.sh` then fails with exit code 126, and the agent starts "repairing" code that is fine.
- **Evidence:** `test_zz_b3.py::test_modes` → `before 0o755, after 0o644, reverted 0o644`. `test_zz_b2.py::test_modes` shows the exit code 126.
- **Recommendation:** keep the mode in `PatchService` as `WorkspaceService.write` already does, and store it in the backup manifest.

---

## Low

### B-15. Take-over problems
**Confidence:** confirmed, except where noted. **Where:** `agent/service.py:1217-1290`, `workspace/patches.py` `parse_unified_diff` and `apply_hunks`
- **A file over 20 MB in the project:** it always counts as drift and `take_over` raises an uncaught `PathError`, which the route does not catch (HTTP 500 by reading). With real drift, neither take-over nor apply is possible (`b3::test_big_file_blocks_take_over`).
- **CRLF files:** always the false message "you and the agent changed the same lines" (`b3::test_crlf_take_over`).
- **A file without a newline at the end:** it gets one, although nobody changed that line (`b3::test_no_newline_take_over`).
- **A crash in the middle (injected):** approve gives 409 and take-over reports a false conflict from then on; only reject or cancel help (`b6::test_crash_in_take_over`).
- **Take-over at AWAITING_EXECUTION_APPROVAL with purpose `step` (API only):** the step that was already applied is generated again (`b4::test_take_over_in_the_middle_of_a_step`).
- **A path that is a symlink in the project:** endless loop of drift and take-over (`b6::test_symlink_path`).

**Recommendation:** prepare all results first and write files and rows in a way that can be repeated. Split lines on `\n` only. Allow take-over only for purpose `final`.

### B-16. An imported notebook answer is thrown away
**Confidence:** confirmed. **Where:** `agent/engine.py:494` and `:600`
- If the project memory changes between export and import, the digest differs, a new job is written and the good answer is ignored (`b5::test_notebook_answer_lost_when_memory_changes`).
- If the budget ends after an answer, that answer becomes `done` and the same question is exported again after raising the limit (`b6::test_notebook_answer_lost_at_budget`: the same `request_sha256` twice).

**Recommendation:** store the exact messages with the waiting step and reuse them. Do not settle on `budget`.

### B-17. A file that is not UTF-8 ends in `internal_error` each time
**Confidence:** confirmed. **Where:** `workspace/patches.py:444`
- `UnicodeDecodeError` is not a `PatchError`. Every "Continue" asks the model again and fails again, and the UI offers no skip for `internal_error` (`b4::test_latin1`).

**Recommendation:** raise `PatchError("… is not UTF-8 text")`.

### B-18. False "no progress" after a crash
**Confidence:** confirmed (injected). **Where:** `agent/engine.py:1528-1553`
- The note, the counter and the change of state are stored separately. After a restart the same attempt is noted twice and the run stops with "after 2 attempts" after one (`b5::test_crash_in_analyzing_failure`).

**Recommendation:** use one transaction.

### B-19. A pause request survives into the next decision
**Confidence:** confirmed. **Where:** `agent/engine.py:213`, `agent/states.py` `transition`
- If the current operation ends in a state that waits for the user, `pause_requested` stays 1. The run then pauses right after the user approves something (`b3::test_pause_flag_left`).

**Recommendation:** clear the flag on a change to a WAITING state.

### B-20. A test step stays "running" after "stop now"
**Confidence:** confirmed. **Where:** `agent/engine.py` `_testing` (`Interrupted` from `_wait`)
- `output()` keeps answering `running: True` (`b4::test_take_over_in_the_middle_of_a_step`).

**Recommendation:** end the step as `cancelled`.

### B-21. "accept" or "skip" on a paused run silently drops the change that waits for approval
**Confidence:** confirmed; API only, the UI does not offer it. **Where:** `agent/service.py` `resume`
- Paused at AWAITING_PATCH_APPROVAL, `accept` gives "kept although the tests fail" with an empty result (`b4::test_accept_while_paused_before_a_patch`).

**Recommendation:** allow these actions only for the reason codes for which they are offered.

### B-22. Lines that are not part of a change are altered
**Confidence:** confirmed; visible in the diff. **Where:** `agent/proposal.py:118` and `:134`, `workspace/patches.py:266`
- A file with mixed line ends is converted completely.
- In whole-file answers, form feed and U+2028 become line breaks (`b5::test_mixed_line_ends_and_separators`).

**Recommendation:** split on `\n` only, and restore the line ends of unchanged lines.

### B-23. A very large project can be copied partly
**Confidence:** confirmed with a lowered limit. **Where:** `agent/workcopy.py:105`
- `safefs.walk` stops silently at `max_files * 5` entries, directories and links included (100,000 by default). The run starts with some files missing, although the design says such a project is refused (`b6::test_walk_limit`).

**Recommendation:** raise `CopyError` when the limit is reached.

### B-24. The database write lock is held while all files are hashed
**Confidence:** effect confirmed, scale estimated. **Where:** `agent/service.py:755` (`_start_command` inside `db.tx()`)
- With 6000 files (14 MB, warm cache), another write waited 0.33 s instead of 0.001 s (`b5::test_write_lock_while_hashing`). At the allowed 20,000 files and 300 MB I would expect seconds, during which writes on the event loop would block too.

**Recommendation:** compute the fingerprint before the transaction. `_ready` should compute it in a thread.

---

## Examined without finding a defect
- **Races:** the fuzz test had three threads deciding, pausing, resuming, cancelling, taking over and editing files against the real scheduler and a random model. In 9 rounds of 25 s with about 320 runs there was no deadlock, no waiting run without an approval and no unexpected exception. The only impossible state it found was B-5.
- **Decisions and restarts:** double clicks, late answers after a cancel, and restarts during model requests, executions and patch apply (outside the windows above).
- **Deletion:** deleting a project during copying and during tests.
- **Migration 0006:** read, together with its test, which I did not run.
- **Shared code:** `keyword_search` and `hash_embed` gave identical results to the baseline on 300 random queries and 50 texts. The diffs of `runner.py`, `registry.py`, `sandbox/service.py` and `backup.py` were read.
- **Existing tests:** `test_agent_recovery.py` and `test_agent_review.py` pass (29 tests).
- `FAILED` is a declared state that nothing ever sets; the documents list it as if it could occur.

## Not examined
- The Docker and broker sandbox, real models, native tool calls against a real server, and the browser UI (I only read parts of `agent.js`).
- A real process kill or power loss, a disk that is really full, and projects at the size limits.
- The grounding changes, the quality of the repository map, and the benchmark scripts.
- Deleting users: the application has no such function.
