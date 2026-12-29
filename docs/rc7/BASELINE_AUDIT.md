# RC7 baseline audit

What the system could and could not do at RC6, commit `8ec0a6cbb4e996b3515aec220041eafabee4740a`, seen from the question "can I run, repair and move this?". Written before any change.
Every finding marked **run** was reproduced with RC6's own code in a development container; **read** means it follows from the code and was not executed. What was done about each finding is in
[IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) and, at the end, in [WORK_LOG.md](WORK_LOG.md).

## What already exists and is reused

| Area | RC6 |
|---|---|
| Deployment | `Dockerfile` (uid 1000, read-only root, digest-pinned base image that exists for amd64 and arm64), `compose.yaml` (loopback only, sandbox off, no capabilities), `.env.example`, a systemd example in `docs/DEPLOYMENT.md` |
| Administration | `airag serve, user, status, check-config, migrate, backup create/verify/restore, reindex, provider-check, worker-token` |
| Backup | gzip tar with a manifest, SHA-256 of every member, safe member names, SQLite's online backup, staging inside the target, earlier data moved aside instead of deleted |
| Migrations | forward only, numbered, checksummed; an older version refuses a newer database |
| Recovery at start | interrupted messages, index runs, jobs, patches, executions, reviews and agent runs are marked, rolled back or asked for again |
| Admin page | version, memory, load, storage, providers, workers, jobs, index state, recent errors, audit log |
| Path independence | the database holds no absolute paths; a data directory can be opened anywhere |

## Findings

Severity: **critical** = data can be lost or an approval bypassed in normal operation; **high** = recovery, upgrade or a move fails; **medium** = unclear or fragile; **low** = inconvenient.

### Backup and restore

| # | Severity | Finding | Evidence |
|---|---|---|---|
| B1 | critical | **A restored Git repository can be unusable.** Empty directories are not archived. After `git gc` (Git does it by itself) `.git/refs/` holds only empty directories; without them Git says "not a git repository". History and files are there, but the application and Git refuse the project | run |
| B2 | critical | **Restoring over a running server succeeds.** The only check is whether the write-ahead log has content; it is empty when a server has just started. The server goes on writing into the files that were moved aside | run |
| B3 | critical | **A restore that is killed half way loses the installation without a word.** The database was moved aside, the new one is not there yet; the next start creates an empty installation and reports itself healthy | run |
| B4 | high | **After a crash nothing can be restored.** A crash leaves a write-ahead log with content; restore then says "stop the application", although it is stopped. If the database is damaged, the application cannot be started to clear it either | run |
| B5 | high | **Work continues by itself after a restore.** Reviews that ran at the time of the backup are queued again and ask providers; agent runs go on; an approved command that had not started yet is started. On another machine, later, that is not what was approved | read |
| B6 | high | Sessions, worker tokens and enrolments are in the backup and valid again after a restore, also those that were revoked after the backup | read |
| B7 | high | Database and files are not compared. A file that is deleted between the copy of the database and the copy of the files is missing in the archive, and nobody is told; the archive "verifies" | read |
| B8 | medium | Symbolic links and other special files are left out silently; modification times are lost, so everything is read and compared again at the next index update | run |
| B9 | medium | No check of the free space. The copy of the database, the archive and the check need space at the same time; on a full disk the command ends with a Python traceback | run |
| B10 | medium | A backup that is killed leaves a full copy of the database in `tmp/` and a `.partial` file for ever | read |
| B11 | medium | The archive is flushed to the disk before its last blocks are written, so a power failure can leave a damaged file under its final name | read |
| B12 | medium | Errors of `airag backup` are tracebacks, and `backup create` on a wrong path first creates an empty installation there | run |
| B13 | low | Compression level 9 takes 1.8 times as long as level 6 for 1 % less | run |
| B14 | low | No retention, no record of the last backup, nothing about backups on the admin page | read |

### Upgrade

| # | Severity | Finding | Evidence |
|---|---|---|---|
| U1 | critical | **Every command migrates the database, without a backup.** `airag status` or `airag user list` of a newer version is enough to make the data unreadable for the version that is in use | run |
| U2 | high | Several migrations are separate transactions; if the third fails, the first two stay, and no version can open the result | read |
| U3 | medium | A failed start (unknown migration, damaged database, read-only disk) ends in a traceback | run |
| U4 | medium | The image is built with whatever versions of the dependencies exist that day; the same commit built twice differs, and a rollback by rebuilding is not one | read |

### Start, stop, faults

| # | Severity | Finding | Evidence |
|---|---|---|---|
| R1 | critical | **A second `airag serve` on the same data damages the work of the first.** It runs the recovery (marks answers as interrupted, fails jobs, rolls back patches) before it notices that the port is taken | run |
| R2 | high | `/healthz` answers 200 also when the database cannot be read (`{"ok": false}`); the container health check looks at the status only and stays "healthy" | read, then run |
| R3 | medium | A wrong or unmounted data directory gives a new empty installation instead of an error, also for commands that only read | run |
| R4 | medium | A killed upload can leave a file in `uploads/` that no record knows; a failed insert does the same. Import files in `tmp/` stay after a kill | read |
| R5 | medium | Expired sessions are never deleted (`purge_expired` is not called by anything) | read |
| R6 | low | Misspelt `AIRAG_*` variables are ignored without a word | run |

### Portability

| # | Severity | Finding | Evidence |
|---|---|---|---|
| P1 | high | **`compose.yaml` does not start on a machine with two processors.** `cpus: 3` is refused by Docker when the machine has fewer. The same holds for the sandbox (up to 3) | run (limit above the number of processors) |
| P2 | high | User 1000 is fixed in the image, in `compose.yaml` and in the sandbox. A data directory of another user cannot be used | read |
| P3 | medium | Memory limits are fixed at 6 GB; nothing says what fits a small machine | read |
| P4 | medium | ARM64 was never built or run. The base image exists for it; the README asks for x86-64 | read |
| P5 | medium | Two installations on one Docker engine remove each other's sandbox containers (known issue 39). It hits anyone who tries a restore next to the running installation | read |
| P6 | low | The CPU features that the compiled dependencies need are not written down | read |

## Dependencies by architecture

`fastapi`, `uvicorn`, `httpx`, `python-multipart`, `pypdf` are pure Python. Compiled: `numpy` and `pydantic-core`. Both publish wheels for Linux on x86-64 and ARM64. What was really
built and run where is recorded in [HARDWARE_COMPATIBILITY.md](HARDWARE_COMPATIBILITY.md).

## Not a problem

* Absolute paths: none are stored. Host names: only in configuration (`AIRAG_ALLOWED_HOSTS`, `AIRAG_PUBLIC_BASE_URL`).
* An orderly stop with an open answer stream took 0.5 s and lost nothing (run).
* Commands that a crash interrupted are not repeated; the agent asks again (read, and covered by tests of RC5).
