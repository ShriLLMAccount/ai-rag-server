# Handoff of RC10D.2B

Backup integrity, recovery, safe upgrades, and rules that do not go back in time. Built on the exact commit `6f8cabb` (RC10D.2A) on branch `claude/great-allen-mz9tc5`, the name that the environment assigned. An independent review
of `5eb0230` found three more mistakes, which are corrected: [FINDINGS.md](FINDINGS.md#the-review-of-rc10d2b-itself). The owner has permitted a **draft** pull request once everything is green; its text is in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md). Nothing was merged, released, tagged or deployed. RC10D.2C was not begun.

## Read in this order

1. [REMEDIATION_REPORT.md](REMEDIATION_REPORT.md): what was wrong in common, what changed, tests, numbers.
2. [FINDINGS.md](FINDINGS.md): each finding with its cause, evidence and what stays.
3. [RECOVERY_AND_ROLLBACK.md](RECOVERY_AND_ROLLBACK.md), [PRIVACY_AND_SPENDING.md](PRIVACY_AND_SPENDING.md), [INTEGRITY_AND_GUARANTEES.md](INTEGRITY_AND_GUARANTEES.md): the rules, with the table of compatible versions.
4. [DRILLS.md](DRILLS.md), [PERFORMANCE.md](PERFORMANCE.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
5. [OWNER_RECOVERY_CHECKLIST.md](OWNER_RECOVERY_CHECKLIST.md): what only the owner can do.

## How sure is what

| | |
|---|---|
| **Verified with real commands** | restore, undo, upgrade by the server and by `airag`, all drills; `airagctl` with real containers in `upgrade_drill.py` and `migration_drill.py` |
| **Simulated** | providers and their costs, a second machine (directories and containers), a full disk in some tests, a disk error, a clock that was set back, the silent damage of an archive |
| **Documented, not run** | `age`, `gpg`, the copy to another disk |
| **Not tested** | loss of power, the target laptop, large real data, a storage service |

## What the owner has decided

1. After a move to another machine, or when the present state is not known, `airagctl reconcile --confirm` is needed before anything leaves the own network.
2. An upgrade that changes the schema refuses an incomplete recovery point. `--accept-incomplete-backup` stays and names what cannot be brought back. Nothing sets it by itself.
3. The present passwords stay where it is surely the same installation and account. Elsewhere there is a procedure by hand, and a design for RC10D.3: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md).
4. There will be an encrypted second copy outside the machine, with what opens it kept apart. [How](../rc7/BACKUP_AND_RECOVERY.md#the-second-copy-on-another-disk).

## Open for the owner

1. **Which disk or place** holds the second copy, before the application is put to use.
2. **The proposal for RC10D.3** about sign-in on another machine, and whether it is one step with the reconciliation.
3. Whether to merge the chain RC10D.1 → RC10D.2A → RC10D.2B, and in which order.

## To go on working

```bash
.venv/bin/python -m pytest -q -ra -m "not browser"      # everything except the browser
```

```bash
.venv/bin/python scripts/recovery_drill.py              # drills A to L, about three minutes
```

```bash
.venv/bin/python tests/rc10d2b_mutations.py             # puts 46 faults back, one by one; each has to be noticed
```

```bash
.venv/bin/python tests/rc10d2b_measure.py OTHER_CHECKOUT EMPTY_DIRECTORY
```

```bash
.venv/bin/python tests/rc10d2b_measure_many.py OTHER_CHECKOUT EMPTY_DIRECTORY     # many backups
```

A new kind of permission, limit or counter in the database has to be added to `ops/policy.py` (`read`, `stricter`, `write`, or `COUNTERS`); otherwise a restore brings the old one back. A limit per day has to count `day >= today`, not `=`. A new way to connect to something outside has to ask `Connections`; otherwise the wait after a restore does not hold for it.
