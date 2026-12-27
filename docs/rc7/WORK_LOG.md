# RC7 work log

## 2026-12-27: baseline and audit

* Branch `claude/relaxed-allen-nysc12` moved forward from the first commit of the repository to RC6 `8ec0a6c`; no other branch was touched.
* RC6's own tests on Python 3.13 in a development container: see [../TEST_RESULTS.md](../TEST_RESULTS.md).
* Audit with small programs against RC6's code. The worst: a Git repository does not survive backup and restore after `git gc`; a restore over a running server succeeds; a restore that is killed half way leaves an empty installation;
  any command of a newer version migrates the database without a backup; a second server damages the work of the first.
