# Handoff of RC7

State: [CURRENT_STATE.md](CURRENT_STATE.md). Result: [RC7_READINESS_REPORT.md](RC7_READINESS_REPORT.md). General advice: [../HANDOFF.md](../HANDOFF.md).

## Where things are

| | |
|---|---|
| `airagctl` | Everything on the host. Bash only; `shellcheck` is part of CI. It calls `docker compose` and `airag` |
| `backend/airag/ops/datadir.py` | Locks, journal of a restore, free space, leftovers, the small state file |
| `backend/airag/ops/backup.py` | Archive, check, restore |
| `backend/airag/ops/restored.py` | What a restored database must not do |
| `backend/airag/ops/upgrade.py` | Rehearsal, backup, migration of a copy, exchange |
| `backend/airag/ops/checks.py` | `airag preflight`, `airag diagnostics`; also the notices on the page |
| `backend/airag/ops/overview.py` | Data of Admin → Status; backups that are started there |
| `scripts/migration_drill.py`, `scripts/upgrade_drill.py` | Acceptance tests with containers as machines |
| `scripts/stability.py`, `scripts/bench_server.py` | Long run, measurements; the raw numbers are in `results/` |
| `tests/integration/test_rc7_*.py` | One file for each subject. `test_defect_*` fail on RC6 |

## Rules that hold it together

1. **The present data is never changed in place** by a restore or an upgrade. Prepare beside it, flush, then rename.
2. **Whoever uses the data directory holds a lock.** A new command that opens the database has to go through `datadir.use` or `datadir.exclusive`.
3. A new table that holds credentials belongs into `restored.CREDENTIAL_TABLES`; a new kind of background work belongs into `restored.hold`.
4. Whatever belongs to a project is deleted with it, on the disk too. What a killed process may leave there belongs into `datadir.leftovers`.
5. A new directory below the data directory is either in `backup.RESTORABLE_DIRS` or listed in [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) as something that is not saved.
6. The archive format has a major number (an older version refuses) and a minor number (an older version ignores). Change the minor one if old versions can still restore.
7. A migration is tried by `scripts/upgrade_drill.py` with an image of the version before it.
8. `airagctl` never uses sudo, installs nothing, opens nothing. Where that is needed it prints the command.
9. After a change of `pyproject.toml` make `requirements.lock` again; its first lines say how. A test compares the two.

## Things that cost time

* The Debian mirrors may be blocked where you build. `AIRAG_BUILD_ARGS="--build-arg APT_PACKAGES="` builds without Git; the drills need an image with Git, for example based on the full `python:3.12` image.
* SQLite cannot use a database through `/proc/PID/root`. To look at a file system of another namespace, run the program inside it.
* `git status` rewrites the index of a repository. A comparison of files before and after has to set `GIT_OPTIONAL_LOCKS=0`.
* Docker accepts connections before the application listens, and then drops them. A shell script that writes to such a connection ends with SIGPIPE.
* Defects that need hours are not found by tests that take seconds. `scripts/stability.py` shows them as a slope in memory, data and time of a backup, although every check passes.
* A process that is killed may have started another one a moment before, which inherits its lock. Stop all, then kill ([WORK_LOG.md](WORK_LOG.md)).
* A push cancels the CI run of the commit before. For evidence about a commit, wait until its run has ended.
