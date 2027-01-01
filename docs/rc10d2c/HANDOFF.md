# Handoff of RC10D.2C

Full and failing storage, interrupted writes, and messages that say what has happened. Built on the exact commit `b754d85` (RC10D.2B) on branch `claude/adoring-cerf-v8uog2`, the name that the environment assigned. Nothing was merged, released, tagged or deployed. RC10D.3 was not begun.
The first submission was `40b56b4`. A second review found three ways in which a patch loses the work of somebody else (SR-1 to SR-3, [FINDINGS.md](FINDINGS.md#the-second-review-sr-1-sr-2-sr-3)); they are corrected. The text of the draft pull request, which the owner has approved for this state: [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md).

## Read in this order

1. [REMEDIATION_REPORT.md](REMEDIATION_REPORT.md): what was wrong in common, what changed, tests, numbers.
2. [FINDINGS.md](FINDINGS.md): each finding with its cause, evidence and what stays.
3. [FAILURE_BEHAVIOR.md](FAILURE_BEHAVIOR.md) and [CONSISTENCY_GUARANTEES.md](CONSISTENCY_GUARANTEES.md): what every operation does when the storage fails, and what is promised.
4. For the operator: [FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md), [PATCH_RECOVERY.md](PATCH_RECOVERY.md), [TROUBLESHOOTING_CHECKLIST.md](TROUBLESHOOTING_CHECKLIST.md).
5. [DRILLS.md](DRILLS.md), [PERFORMANCE.md](PERFORMANCE.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## How sure is what

| | |
|---|---|
| **Verified on a file system that was really full** | patches, questions, uploads, archives, backups, restore, start, commands, competing clients; in memory, six drills also on ext4. A patch also with its originals on a second real file system |
| **Verified with processes that were really ended** | every step of a patch, its undo and its recovery, also with files that somebody else has made, saved again or deleted before the next start; projects, uploads, answers, start |
| **Verified with a second real process** | a program that saves a file at random moments while patches to it are applied and undone |
| **Simulated** | input/output errors, quotas, a device that does not answer, a refused audit entry alone, every model; file systems that cannot exchange two files in one step or have no hard links |
| **Not tested** | loss of power, a broken disk, a real quota, network disks, btrfs, XFS and ZFS, a folder that Docker on a Mac shares with its container, the computer of the owner |

## What the owner has decided

1. **No reserve file** in this batch. Recommended instead: a volume of its own for `data/`, so that nothing else can fill it, and a monitoring system that asks `/readyz` ([FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md)).
2. **No messages to the outside** when the storage is not ready. Readiness, the warnings for administrators on the page and the log of the server stay; anything beyond waits for the tests of the deployment.
3. **The writes that still block other requests** (steps of the coding agent, reviews, commands, indexing, reservation of costs) are left for RC10D.3 and RC10D.6 ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 9).
4. **The draft pull request** may be opened on top of RC10D.2B when the last commit has passed on GitHub.

## Still to be decided

* Whether an applied patch should keep its originals for ever. They now take twice the room ([PERFORMANCE.md](PERFORMANCE.md#a-patch-to-several-files)), and go only with an undo or with the project. A time limit would mean that old patches cannot be undone; nothing was changed here.

## To go on working

```bash
.venv/bin/python -m pytest -q -ra -m "not browser"      # everything except the browser
```

```bash
.venv/bin/python scripts/storage_drill.py               # drills A to O, about one minute
```

```bash
.venv/bin/python tests/rc10d2c_mutations.py             # puts 50 mistakes into a copy, one by one; each has to be noticed
```

```bash
.venv/bin/python tests/rc10d2c_versions.py OTHER_CHECKOUT EMPTY_DIRECTORY     # data left by one version in the middle of its work, opened by the other
```

```bash
.venv/bin/python tests/rc10d2c_measure.py EMPTY_DIRECTORY
```

```bash
.venv/bin/python tests/rc10d2c_patch_measure.py EMPTY_DIRECTORY
```

```bash
.venv/bin/python tests/rc10d2c_rivals.py EMPTY_DIRECTORY     # a second program saves while patches are applied and undone
```

Rules for new code: nothing in a project is replaced or removed after a mere look at it; `workspace/moving.py` moves first and looks then. whatever makes something permanent outside of `Database.tx` and `safefs` has to say so (`outcome.file_changed`, `outcome.made`), or a failure after it is called "nothing was changed". An action and its audit entry belong in one transaction where the action is one. A state that means "under way" needs somebody who ends it
while the server runs, not only at its start. What somebody has paid for goes through `Later`.
