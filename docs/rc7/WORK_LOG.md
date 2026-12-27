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
