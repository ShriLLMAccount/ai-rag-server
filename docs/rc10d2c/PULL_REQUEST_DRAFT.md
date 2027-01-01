# Text of the pull request

**Not opened. The owner decides after reading the handoff.**

**Title:** RC10D.2C: a full or failing storage changes nothing by halves, and says what it did

**Base:** `claude/great-allen-mz9tc5` (RC10D.2B, pull request 12) — **Head:** `claude/adoring-cerf-v8uog2` — to be opened as **draft**

---

## What this does

Corrects CLAUDE-038, -042, -043, -044, CODEX-07 and the waiting of `/healthz`, and twelve more mistakes on or beside the same paths.

* **A failure is reported as what it is**: `rejected`, `partial` with names, or `unknown`. A repetition is recommended only in the first case. A missing audit entry no longer turns a success into an error; it waits, is announced, and is written later.
* **A patch changes all its files or none.** Everything that needs room happens before the first file is touched; putting back needs none. Later edits of others are never replaced.
* **No model is asked when its answer could not be kept**, no request that may cost money is repeated, and no answer, review or index update stays "under way".
* **A server on a full disk waits with the reason** (503) and starts by itself when there is room. `prune` and `cleanup` work meanwhile.
* **`/healthz` does not wait for the write lock.** New: `/livez`, and `/readyz` for monitoring.

## What an operator notices

* Messages on a full disk are longer and say what to do.
* `GET /readyz` should be asked by the monitoring. The health check of the container is unchanged.
* On a full disk: make room, do not restart.
* A patch that did not fit stays a proposal and can be applied again.
* An index whose update broke off says `interrupted`.

## Evidence

* 118 new tests; 103 of them fail on RC10D.2B, the other 15 are controls. 33 mistakes put into the code one by one: all noticed.
* Python 3.12, x86-64 and ARM64: 4,389 passed, 14 skipped, 2 expected failures (RC10D.2B: 4,271 / 14 / 2). Python 3.11: 4,302 / 83 / 2 (4,194 / 73 / 2). Browser: 22 passed (21).
* Drills A to O with the real server on file systems that are really full: 15 of 15. The recovery drills of RC10D.2B: 12 of 12.
* A process ended at each of 217 steps of a patch and its way back (434 ends): always one side or the other.

Reports:

`docs/rc10d2c/REMEDIATION_REPORT.md`, `docs/rc10d2c/DRILLS.md`, `docs/rc10d2c/PERFORMANCE.md`.

## Not done

No loss of power, no broken disk, no real quota, no real machine, no provider. On a disk without a free byte nobody can sign in, and a stopped server does not work before there is room. **No migration; the schema stays 18.** Not an independent audit, and not a claim of readiness for production.
