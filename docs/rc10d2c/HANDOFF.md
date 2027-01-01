# Handoff of RC10D.2C

Full and failing storage, interrupted writes, and messages that say what has happened. Built on the exact commit `b754d85` (RC10D.2B) on branch `claude/adoring-cerf-v8uog2`, the name that the environment assigned. Nothing was merged, released, tagged or deployed, and no pull request was opened; its text is in
[PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md). RC10D.3 was not begun.

## Read in this order

1. [REMEDIATION_REPORT.md](REMEDIATION_REPORT.md): what was wrong in common, what changed, tests, numbers.
2. [FINDINGS.md](FINDINGS.md): each finding with its cause, evidence and what stays.
3. [FAILURE_BEHAVIOR.md](FAILURE_BEHAVIOR.md) and [CONSISTENCY_GUARANTEES.md](CONSISTENCY_GUARANTEES.md): what every operation does when the storage fails, and what is promised.
4. For the operator: [FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md), [PATCH_RECOVERY.md](PATCH_RECOVERY.md), [TROUBLESHOOTING_CHECKLIST.md](TROUBLESHOOTING_CHECKLIST.md).
5. [DRILLS.md](DRILLS.md), [PERFORMANCE.md](PERFORMANCE.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## How sure is what

| | |
|---|---|
| **Verified on a file system that was really full** | patches, questions, uploads, archives, backups, restore, start, commands, competing clients; in memory, six drills also on ext4 |
| **Verified with processes that were really ended** | every step of a patch; projects, uploads, answers, start |
| **Simulated** | input/output errors, quotas, a device that does not answer, a refused audit entry alone, every model |
| **Not tested** | loss of power, a broken disk, a real quota, network disks, btrfs and ZFS, the computer of the owner |

## Decisions for the owner

1. **Whether the draft pull request may be opened**, on top of RC10D.2B (#12).
2. **A reserve file?** A file of, say, 16 MB that is given up when the disk is full would allow a start and a sign-in in that state. It was not built: it takes room for ever, works once, and hides the cause. Recommended: no, but a volume of its own for `data/` and a monitoring system that asks `/readyz`.
3. **Who is told** when `/readyz` is 503. AIRAG sends no messages.
4. **Whether the steps of the coding agent, reviews and indexing should leave the event loop** ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 9). It concerns the order in which costs are reserved, and should be a step of its own.

## To go on working

```bash
.venv/bin/python -m pytest -q -ra -m "not browser"      # everything except the browser
```

```bash
.venv/bin/python scripts/storage_drill.py               # drills A to O, about one minute
```

```bash
.venv/bin/python tests/rc10d2c_mutations.py             # puts 33 mistakes into a copy, one by one; each has to be noticed
```

```bash
.venv/bin/python tests/rc10d2c_versions.py OTHER_CHECKOUT EMPTY_DIRECTORY     # data left by one version in the middle of its work, opened by the other
```

```bash
.venv/bin/python tests/rc10d2c_measure.py EMPTY_DIRECTORY
```

Rules for new code: whatever makes something permanent outside of `Database.tx` and `safefs` has to say so (`outcome.file_changed`, `outcome.made`), or a failure after it is called "nothing was changed". An action and its audit entry belong in one transaction where the action is one. A state that means "under way" needs somebody who ends it
while the server runs, not only at its start. What somebody has paid for goes through `Later`.
