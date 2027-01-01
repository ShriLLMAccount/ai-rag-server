# Text of the pull request

**Permitted by the owner as a draft, after all checks are green. Not to be merged without a further decision.** The description on GitHub has the final evidence.

**Title:** RC10D.2B: recovery that loses no protection, and backups that say what they lack

**Base:** `claude/dazzling-dijkstra-nr200u` (RC10D.2A, pull request 11) — **Head:** `claude/great-allen-mz9tc5` — open as **draft**

---

## What this does

Corrects nine findings of the two reviews of RC9 about backup, restore, upgrade and the way back, and proves each with the reviewers' own scripts, tests that failed before, and drills.

* **Undoing a restore, and restoring, do not loosen anything** (CODEX-05, CODEX-10). The stricter rule of both sides holds for offline mode, providers, search services, budgets, limits, confidentiality, consent and locked accounts. Costs and daily counters count on, once.
* **Not known is not zero.** On another machine, or over damaged data, nothing leaves the own network until `airagctl reconcile --confirm`.
* **A backup says what it lacks** (CODEX-08). Every upload is compared with the checksum of its upload. Six properties are told apart; `verify --trial-restore` proves the last one.
* **An upgrade trusts no recovery point that it has not read** (CODEX-09), and does not begin if its way back would be incomplete, unless that is accepted.
* **`undo-restore` and `rollback` refuse what cannot work, before anything stops** (CLAUDE-077).
* **Imported and renamed backups are listed, checked and counted** (CLAUDE-078), and deleted only on request.
* **After an independent review of this batch:** `prune` always keeps the newest complete backup; use on a day that is still to come holds connections and counts as used today; the result of a check belongs to one file and is called what was found then. Confirmed on `5eb0230` first, with 42 failing tests.
* **Passwords:** the present one stays for an account that is surely the same. On another machine: a procedure, and a design for RC10D.3.
* **No readable copy is left** by stopped commands; encryption through a pipe; a guide that says what lies readable where (CLAUDE-080). Upgrade guide up to this version (CLAUDE-081). Connections in tests are closed (CODEX-27).

## What an operator notices

* After a move to another machine: one more step, `./airagctl reconcile`.
* A backup can say `INCOMPLETE` that said `ok` before.
* `./airagctl upgrade` can refuse because of a damaged upload; `--accept-incomplete-backup`.
* `./airagctl prune` can keep one or a few more than asked for, and says why.
* Backups that an older version has checked are shown as not checked until the next `verify`.
* `./airagctl export-backup` takes as long as a `verify` more.

## Evidence

`docs/rc10d2b/REMEDIATION_REPORT.md`, `docs/rc10d2b/DRILLS.md`, `docs/rc10d2b/PERFORMANCE.md`.

## Not done

No real loss of power, no real machine, no provider, no encryption tool. Archives are neither signed nor encrypted by the application. **No migration; the schema stays 18.** Not an independent audit, and not a claim of readiness for production.
