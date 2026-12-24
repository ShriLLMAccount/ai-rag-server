# RC5 architecture: bounded, resumable coding agents

Written before the implementation and corrected as it was built. What exists and what was tested is in
[CURRENT_STATE.md](CURRENT_STATE.md); this file explains how the parts fit together and why.

## The idea in one paragraph

A coding task is a **run**: a row in SQLite with a state, a plan, a budget and a list of everything that happened. Ordinary
Python code drives it. A model is asked one bounded question at a time (make a plan, write this change, explain this failure)
and its answer is only ever text that the application validates. Every change becomes a normal patch, every command a normal
sandbox execution, and both wait for a person. Nothing depends on an open browser tab or on one particular provider.

```
 specification ─▶ parse (no model) ─▶ working copy + repository map ─▶ PLANNING ─▶ [you approve the plan]
                                                                                        │
   ┌────────────────────────── next work item ◀─────────────────────────────────────────┤
   ▼                                                                                    │
 GENERATING ─▶ validated proposal ─▶ [you approve the diff] ─▶ applied to the working copy
                                                                   │
                         [you approve the exact command] ─▶ TESTING in a fresh throw-away copy (no network)
                                                                   │
              REPAIRING ◀─ ANALYZING_FAILURE ◀── failed ───────────┴── passed ─▶ item done, evidence stored
                                                                                        │
   optional independent review (existing orchestrator) ─▶ [you see the total diff] ─▶ normal patch on your project
```

## What is reused, what is new

| Need | Reused | New |
|---|---|---|
| Validate, show, apply, back up, revert changes | `workspace/patches.py` `PatchService` | search/replace blocks as a third edit format |
| Run commands | `sandbox/service.py` `ExecutionService`, broker, limits | test-output parsing, "did the tests really pass" |
| File access | `workspace/safefs.py`, `WorkspaceService` | copying a project into a scratch project |
| Models, privacy, no implicit fallback | `providers/registry.py` | finish reason in `complete()`, roles, optional native tool calls |
| Reviews | `orchestration/runner.py` `Orchestrator` | starting it from a run, classifying findings |
| Document retrieval | `retrieval/service.py` | repository map and symbol search |
| Manual notebook jobs | `workers/batch.py` | waiting for a result file inside a run |

New package: `backend/airag/agent/`. It contains no file access, provider or container code of its own.

| Module | Job |
|---|---|
| `states.py` | the states, the allowed transitions and the one function that changes a state |
| `spec.py` | reads a Markdown specification (sections, requirements, acceptance criteria, file limits) without a model |
| `repomap.py` | incremental map of files, symbols, imports, calls and test relations (`ast` for Python, patterns elsewhere) |
| `context.py` | decides what one request contains, within the model's window, and records what was left out |
| `protocol.py` | the tools, their schemas, and the tolerant but validating parser for model answers |
| `proposal.py` | checks a proposed change before a person sees it (limits, syntax, dropped code, weakened tests) |
| `testing.py` | test command detection, output parsing, comparison with the run before the change |
| `workcopy.py` | the two scratch projects of a run |
| `budget.py` | limits and accounting |
| `memory.py` | project memory with provenance |
| `engine.py` | the loop: one handler per state |
| `service.py` | what the API calls: create, decide, pause, resume, cancel, report |

## Decisions

**1. Two scratch projects per run instead of a private worktree mechanism.** The sandbox, the broker, the patch service and
the execution table all work on "a project". A run therefore owns two hidden rows in `projects` (`kind = 'agent_copy'`):
the *working copy*, which only `PatchService.apply` writes, and the *test copy*, which is made afresh from the working copy
before each execution and is the only thing sandboxed code can touch. Code under test can therefore never alter what is
later offered to you as the result. Alternatives: `git worktree` (needs a repository, runs git on untrusted content, and
the broker would need a new mount rule) and an overlay mount (needs privileges). Cost: disk space and one copy per test run.
`.git`, credential files, symlinks and caches are not copied.

**2. The final result is one ordinary patch on the real project.** It has base hashes, drift detection, a backup and *Revert*,
because it is a `PatchService` patch. Its content is taken from the patches you approved, not from a directory listing.

**3. State changes are compare-and-swap.** `UPDATE … WHERE id = ? AND state = ? AND rev = ?`. Two clicks, two browser tabs or a
late answer from a model cannot make the same step happen twice; the loser gets a 409 or is discarded.

**4. An approval names exactly what was approved.** It stores a digest of the diff, or of the command and the state of the
files. If either changed, the approval no longer fits and a new one is needed. There is no "approve everything" switch.

**5. The model has no execution tool, only a request.** Its command is shown with its origin, and is stored as
`origin = 'agent'`, which `ExecutionService` already refuses to start without approval.

**6. Whole requests are rebuilt, not a growing chat.** Each request is assembled from stored facts (task, item, current files,
last failure). This keeps small context windows usable, makes a restart harmless, and lets another provider continue. Within
one step, tool results are appended, and a file that was already shown unchanged is not sent twice.

**7. Success is decided from evidence.** "Tests passed" needs an approved execution with exit code 0, at least one passed
test, complete output, no test that ran before and is now missing or skipped, and no weakened existing test. What a model
says about its own work is stored and shown as a claim.

**8. A plan that a small model cannot write is replaced by a plain one.** If no valid plan is produced within the limits, the
application offers a single work item made from the specification and says that it did so.

## Failure and restart rules

| Interrupted during | After the restart |
|---|---|
| Waiting for a decision | nothing was lost, still waiting |
| Model request | the request is counted. Local provider: asked again, visibly, as a new attempt. Any other provider: the run pauses, because repeating could cost money or quota |
| Applying a patch | `PatchService` rolls back or keeps it; the run reads the patch's stored status and continues from there |
| Running tests | the outcome is unknown. It is recorded as such, and the command needs a new approval |
| Copying files | the copy is discarded and made again |

## Not done on purpose

Automatic approval of any kind; pushing or merging; a terminal; letting a model choose providers; documentation research on the
internet (designed in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), not built).
