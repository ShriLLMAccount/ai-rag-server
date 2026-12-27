# RC7 work log

## 2026-12-27: baseline and audit

* Branch `claude/relaxed-allen-nysc12` moved forward from the first commit of the repository to RC6 `8ec0a6c`; no other branch was touched.
* RC6's own tests on Python 3.13 in a development container: see [../TEST_RESULTS.md](../TEST_RESULTS.md).
* Audit with small programs against RC6's code. The worst: a Git repository does not survive backup and restore after `git gc`; a restore over a running server succeeds; a restore that is killed half way leaves an empty installation;
  any command of a newer version migrates the database without a backup; a second server damages the work of the first.

## 2026-12-27: data safety

* `ops/datadir.py`: locks (one server, one maintenance operation, nobody else during a restore or an upgrade), journal for restores, clean-up of what interrupted operations leave.
* `ops/backup.py`: archive of one point in time with links, empty directories and Git repositories; check in one pass; staged restore that survives a kill at any moment; previous data is moved aside, never deleted.
* `ops/restored.py`: at the first start after a restore nothing continues by itself, and approved commands are asked for again.
* `ops/upgrade.py`: verified backup first, migration on a copy, then an atomic rename. A dry run works on a copy.
* Sandbox: own user id, no more processors than the machine has, orphans only of the own installation, commands end with the application.
* Image: dependencies locked with hashes, the package is built in a separate stage.
* Fail-first: the 18 `test_defect_*` tests of `test_rc7_data_safety.py` and `test_rc7_after_restore.py` fail on RC6's code and pass now.

## 2026-12-27: operator tool and migration drill

* `airagctl` (bash, no other dependency than Docker): preflight, init, start/stop, backups in and out, upgrade with automatic return, rollback, uninstall without data loss. `airag preflight` and `airag diagnostics` inside the application.
* `scripts/migration_drill.py`: machine A is filled through the API, moved to B, used there, moved to C.
* Found by the drill, present in RC6 as well:
  * With the sandbox profile, Docker created `workspaces` as root at the first start; every new project then failed with an error 500.
  * A sandbox container went on when the application or the broker ended, because the web server cancels the clean-up. Fail-first in `test_rc7_sandbox_docker.py`.
  * `AIRAG_WORKER_PORT` in `.env` also changed the port inside the container; the broker could not read `/config`.
* Found in new code: a health check that writes to a connection that Docker drops ended `airagctl` with SIGPIPE in the middle of an upgrade.

## 2026-12-27: faults

`tests/integration/test_rc7_faults.py` uses a small file system of its own for a disk that is really full. Defects of RC6 that it shows, all corrected:

* `/healthz` answered 200 when the database was gone; it is 503 now, so Docker shows the container as unhealthy.
* A full disk gave "internal server error" for everything that is stored in the database; now 507 with a reason, 503 for a busy or read-only database.
* An answer that ended while the disk was full was lost, and the message stayed "in progress" until the next start. It is kept in memory and stored as soon as that works.
* An upload whose record could not be stored stayed on the disk. A kill during a write left `.airag-tmp-…` files in a workspace, where they were listed and indexed; the next start removes them.
* Expired sessions are removed every hour, and little free space is logged. The write-ahead log no longer keeps its largest size.

The drill from data that RC6 itself wrote passes (91 of 91 checks).
