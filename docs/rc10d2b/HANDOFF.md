# Handoff of RC10D.2B

Backup integrity, recovery, safe upgrades, and rules that do not go back in time. Built on the exact commit `6f8cabb` (RC10D.2A) on branch `claude/great-allen-mz9tc5`, the name that the environment assigned. **No pull request was opened**; its text is in
[PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md). Nothing was merged, released, tagged or deployed. RC10D.2C was not begun.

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
| **Simulated** | providers and their costs, a second machine (directories and containers), a full disk in some tests, a disk error, a clock that was set back |
| **Documented, not run** | `age`, `gpg`, the copy to another disk |
| **Not tested** | loss of power, the target laptop, large real data, a storage service |

## Decisions for the owner

1. **Is it right that nothing leaves the own network after a restore on another machine, until `airagctl reconcile --confirm`?** It is the careful answer to "nobody knows what was spent"; it costs one step at each move.
2. **Is it right that an upgrade that changes the schema refuses damaged or missing uploads?** `--accept-incomplete-backup` is the way past it. One file that was lost long ago is enough to be asked at each such upgrade.
3. **Passwords go back with a restore.** The alternative, keeping the present ones, protects better against an old password and can lock everybody out if the present data is the problem.
4. **Whether and how archives are encrypted**, and where the second copy lives.
5. Whether to merge the chain RC10D.1 → RC10D.2A → RC10D.2B, and in which order.

## To go on working

```bash
.venv/bin/python -m pytest -q -ra -m "not browser"      # everything except the browser
```

```bash
.venv/bin/python scripts/recovery_drill.py              # drills A to L, about three minutes
```

```bash
.venv/bin/python tests/rc10d2b_mutations.py             # puts 28 faults back, one by one; each has to be noticed
```

```bash
.venv/bin/python tests/rc10d2b_measure.py OTHER_CHECKOUT EMPTY_DIRECTORY
```

A new kind of permission, limit or counter in the database has to be added to `ops/policy.py` (`read`, `stricter`, `write`, or `COUNTERS`); otherwise a restore brings the old one back. A new way to connect to something outside has to ask `Connections`; otherwise the wait after a restore does not hold for it.
