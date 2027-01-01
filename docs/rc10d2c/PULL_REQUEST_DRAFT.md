# Text of the pull request

**The owner has approved a draft for the state after the second review, once its last commit has passed on GitHub.** The description on GitHub also has the numbers of its own run.

**Title:** RC10D.2C: a full or failing storage changes nothing by halves, and says what it did

**Base:** `claude/great-allen-mz9tc5` (RC10D.2B, pull request 12) — **Head:** `claude/adoring-cerf-v8uog2` — to be opened as **draft**

---

## What this does

Corrects CLAUDE-038, -042, -043, -044, CODEX-07 and the waiting of `/healthz`, and twelve more mistakes on or beside the same paths.

* **A failure is reported as what it is**: `rejected`, `partial` with names, or `unknown`. A repetition is recommended only in the first case. A missing audit entry no longer turns a success into an error; it waits, is announced, and is written later.
* **A patch changes all its files or none.** Everything that needs room happens before the first file is touched; putting back needs none.
* **What somebody else saves at the same moment is not lost** (second review, SR-1 to SR-3). Files change places in one step and are looked at afterwards; whose file it is does not depend on its content; originals are independent copies and are compared. An undo that meets newer work stops, and names which files are as before, which are
  not, and which one was changed. The import of archives had the same mistake. A few moments that no program can close on a usual file system are listed in `CONSISTENCY_GUARANTEES.md`.
* **No model is asked when its answer could not be kept**, no request that may cost money is repeated, and no answer, review or index update stays "under way".
* **A server on a full disk waits with the reason** (503) and starts by itself when there is room. `prune` and `cleanup` work meanwhile.
* **`/healthz` does not wait for the write lock.** New: `/livez`, and `/readyz` for monitoring.

## What an operator notices

* Messages on a full disk are longer and say what to do.
* `GET /readyz` should be asked by the monitoring. The health check of the container is unchanged.
* On a full disk: make room, do not restart.
* A patch that did not fit stays a proposal and can be applied again.
* An undo can answer 409 with a list of files, if somebody has changed one of them. Nothing newer is replaced, however often it is repeated.
* An applied patch now keeps its originals twice, until it is undone or its project is deleted.
* An index whose update broke off says `interrupted`.

## Evidence

* First submission: 118 new tests; 103 of them fail on RC10D.2B, the other 15 are controls. Second review: 228 more; 208 of them fail on `40b56b4`. 50 mistakes put into the code one by one: 50 of 50 noticed.
* In the development container, Python 3.12 with Docker: 4,617 passed, 14 skipped, 2 expected failures (RC10D.2B on GitHub: 4,271 / 14 / 2). Browser: 22 passed (21). The numbers of GitHub: in the description there.
* Drills A to O with the real server on file systems that are really full: 15 of 15. The recovery drills of RC10D.2B: 12 of 12.
* A process ended at each of 305 steps of a patch, its undo, its way back and its recovery, on one and on two file systems, also with files that somebody else has made, saved again or deleted (1,537 ends): always one side or the other, and nothing of somebody else was touched.
* A second real program that saves while patches are applied and undone: `40b56b4` lost work in 24 and 31 of 150 rounds, now in none (two runs each).

Reports:

`docs/rc10d2c/REMEDIATION_REPORT.md`, `docs/rc10d2c/DRILLS.md`, `docs/rc10d2c/PERFORMANCE.md`.

## Not done

No loss of power, no broken disk, no real quota, no real machine, no provider. On a disk without a free byte nobody can sign in, and a stopped server does not work before there is room. **No migration; the schema stays 18.** Not an independent audit, and not a claim of readiness for production.
