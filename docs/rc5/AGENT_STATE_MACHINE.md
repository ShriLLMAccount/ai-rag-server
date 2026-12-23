# States of an agent run

Code: `backend/airag/agent/states.py` (states and transitions), `engine.py` (what the application does in a state), `service.py` (what a
person can do). A run is one row in `agent_runs`; `agent_events` keeps every change of state with time, actor and reason.

| State | Who acts | What happens | Goes on to |
|---|---|---|---|
| `CREATED` | application | the task is stored | `ANALYZING` |
| `ANALYZING` | application | working copy, repository map, test command | `PLANNING` |
| `PLANNING` | model | one bounded request for a plan (or a fixed one-step plan) | `AWAITING_PLAN_APPROVAL` |
| `AWAITING_PLAN_APPROVAL` | **person** | approve, edit steps, answer questions, ask for another plan | `READY`, `TESTING` (tests before the change), `PLANNING` |
| `READY` | application | choose the next step whose predecessors are finished; judge the last test run again if it is still valid | `GENERATING`, `ANALYZING_FAILURE`, `REVIEWING`, `AWAITING_EXECUTION_APPROVAL`, `AWAITING_FINAL_APPROVAL` |
| `GENERATING` | model | write the change for one step; may ask to read files | `AWAITING_PATCH_APPROVAL`, `READY` |
| `AWAITING_PATCH_APPROVAL` | **person** | accept all or some files, edit, reject with a reason | `TESTING`, `AWAITING_EXECUTION_APPROVAL`, `READY`, `GENERATING`, `REPAIRING` |
| `AWAITING_EXECUTION_APPROVAL` | **person** | allow or refuse one command | `TESTING`, `READY` |
| `TESTING` | sandbox | run the approved command in a fresh copy | `READY`, `ANALYZING_FAILURE`, `AWAITING_EXECUTION_APPROVAL` |
| `ANALYZING_FAILURE` | application | compare with earlier results; stop or correct? | `REPAIRING`, `READY` |
| `REPAIRING` | model | write a correction from the failure | `AWAITING_PATCH_APPROVAL`, `READY` |
| `REVIEWING` | other models | optional review of the complete change | `AWAITING_FINAL_APPROVAL` |
| `AWAITING_FINAL_APPROVAL` | **person** | apply to the project, or say what is missing | `COMPLETED`, `READY`, `AWAITING_EXECUTION_APPROVAL` |
| `PAUSED` | person | stopped on purpose, or after a restart | where it was |
| `BLOCKED` | person | cannot go on alone; `reason_code` says why | where it was |
| `COMPLETED`, `FAILED`, `CANCELLED` | nobody | final | – |

Every state that is not final can also change to `PAUSED`, `BLOCKED`, `FAILED` or `CANCELLED`.

## Rules

* A change of state is `UPDATE … WHERE id=? AND state=? AND rev=?`. Of two simultaneous decisions one gets a 409.
* The state is stored before the application starts something and after it ended. Nothing important exists only in memory.
* One run works at a time by default (`agent.max_concurrent`). Runs that wait for a person do not count.
* A stopped run stores where it continues (`return_state`). Continuing repeats that state from its beginning, built from stored facts.

## Why a run is blocked

| `reason_code` | Meaning | Offered |
|---|---|---|
| `budget` | a limit was reached | raise it, continue |
| `question` | the model needs information | answer |
| `provider`, `provider_timeout`, `rate_limited`, `no_provider` | the chosen provider did not answer or may not be used | continue, or choose another one. It is never replaced automatically |
| `unusable_answers` | three answers in one step could not be used. Before the third, the model starts again without seeing its own mistakes | continue, other model, leave the step out |
| `no_result` | the model only asked for more information | name files, other model |
| `no_change` | the model says that nothing has to be changed | hint, keep, leave out |
| `repair_limit`, `no_progress` | corrections used up, or the same failure twice | hint, keep the change although tests fail (recorded as not verified), leave out |
| `context_too_small` | the request does not fit | larger window, shorter task |
| `dependencies` | a step needs a step that was left out | leave out, change |
| `execution_failed` | the sandbox gave no result | check it, continue |
| `copy_failed` | the project cannot be copied (size, disk) | correct, continue |
| `notebook` | waits for a result file from a notebook | import it |
| `restarted` | the application stopped during a remote request | continue sends it again |
| `internal_error` | an unexpected error, with its text | continue |

**Leaving a step out** also takes back the changes of that step that were accepted already. **Keeping a change** although its tests fail marks the step and the
report as not verified.

## After an interruption

| Interrupted | Then |
|---|---|
| waiting for a person | nothing is lost |
| request to a **local** model (restart or broken connection) | counted, marked `interrupted`, sent again |
| request to **any other** provider | counted; the run stops and a person decides, because the work may have been done and charged. An error *before* the first word (busy, rate limit) is repeated at most twice |
| half an answer received | never used, also if its first part looks complete |
| applying a change | `PatchService` finishes or undoes it; the run reads the stored status and never applies twice. If the change was not applied, the same decision is asked again |
| tests running | result unknown; the command needs a new approval |
| test result there, not yet judged | judged after the restart, from the stored output |
| taking over your changes | finished at the start, then the tests are asked for again |
| the working copy is gone (backup restored without workspaces) | the run says so and can be cancelled; it never looks as if files had been deleted |
| command approved but not yet started | started once |
| review running | found again by its id |
| notebook job open | still valid until it expires, then replaced by a new one |
| result cannot be stored (disk full) | if at least the stop can be stored: `internal_error`. Otherwise the run keeps its last stored state, rests 30 seconds, and the open request is treated as after a restart |

Tests: `tests/unit/test_agent_parts.py`, `tests/integration/test_agent_recovery.py`, `test_agent_faults.py`, `test_agent_runs.py`, `test_rc5_review_state.py`.
