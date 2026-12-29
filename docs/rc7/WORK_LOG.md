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

## 2026-12-27: administration page, upgrades

* Admin → Status: what needs attention, backups and their checks, storage, memory and processor of the container beside those of the whole machine, waiting work, what speaks against an upgrade. Browser test with a phone, light and dark.
* `scripts/upgrade_drill.py`: an upgrade that is refused (setting, full disk), that does not start, that is killed at six moments, and the way back.
* CI: installation, move and upgrades from RC5 and RC6 on x86-64 and on native ARM64.

## 2026-12-27: six reviews

Six reviewers with a fresh context each looked at commit `1b06872`: backup and recovery, security and privacy, deployment, reliability, performance, page and documents. They ran their own experiments. None of the findings lost
data for good; several could have misled the owner in an emergency. All were corrected, except where the table says otherwise. `test_rc7_reviews.py` and the new tests in `test_rc7_airagctl.py` hold them; 26 tests fail on the reviewed
version, and the 11 that begin with `test_defect_` fail on RC6 too.

| Finding | Now |
|---|---|
| `restore FILE` took an older backup with the same name, and said that all was well | The file is always imported, checked first, and gets another name if necessary |
| A workspace that was missing, or a `workspaces` directory that is a link to another disk, was left out without a word, and `prune` then deleted the last complete backup | Said, marked in the archive, on the page; the last complete backup is kept; links to other disks are followed |
| The documented way back from a wrong restore mixed old and new data | `undo-restore`, with the same journal; killed at every step in a test |
| A restore of a backup without workspaces moved the present ones away | They stay |
| Restored accounts, passwords and approvals of providers were not mentioned | The restore names them |
| A second `rollback`, an upgrade that was made twice, or `build` before `upgrade`: the "previous version" was the wrong one | The version of the running container is recorded, and that one is started |
| A dropped SSH connection stopped `upgrade` between stopping and starting | It goes on, and writes a log |
| A second checkout took over the containers of the first | Refused |
| Newer `airagctl` with RC6's image: errors without a reason | It says so, and does what is possible |
| `preflight` accepted a Docker that cannot build; a wrong `.env` line was printed, possibly with a key | Checked; only the number of the line |
| The report for problems contained names of files and providers from log messages | Only the fixed part of a message is used, never what was filled in |
| An archive of 300 KB could fill the memory (also in RC6) | Refused after 1 MB |
| Connections of ended threads stayed open: the process ran out of files after days (also in RC6) | Closed; there is a test and a measurement in the long run |
| A command or a patch that ended while the disk was full stayed "in progress" (also in RC6) | Written later, or undone at once |
| A power cut could take back what had been confirmed (also in RC6) | Database and uploads are flushed first. A write takes 0.16 ms instead of 0.01 ms here |
| Twenty browsers at once were ten times slower than one (also in RC6) | Two threads read at a time: 150 instead of 27 answers per second for a list of 200 conversations, and no change for one |
| The timer kept 14 complete backups; the page measured all files again and again | Seven, and room is made first; measured every few minutes |
| The page: a screen reader was offered everything again every 15 seconds; the focus was lost; a damaged backup was "in order" | One status line; the focus stays; it says so |
| The sandbox broker gets all variables of `.env` | Not changed: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 22 |

Found while the corrections were tested: Git repositories in archives that **RC6** made can be unusable after a restore, because these archives lack empty directories. RC7 makes the ones that Git needs when it restores such an archive.

## 2026-12-27: seventh review, of the corrected version

A new reviewer looked for regressions in the corrections, at commit `9534004`: verdict "not yet", with six findings that had to be corrected first. None destroyed data; four were in code that was written after the six reviews. All are
corrected. `test_rc7_last_review.py` and new tests in `test_rc7_airagctl.py` hold them; they failed before (16 of 16).

| Finding | Now |
|---|---|
| In the timer, a `prune` that failed (damaged newest backup, full disk, after a return to RC6) stopped the daily backup, every day | The backup is made in any case; `prune` names the damaged archive, and the page shows it |
| `prune` needed free space, on the full disk that it should help with | It reads the archives without unpacking anything |
| `ssh machine ./airagctl --yes upgrade` without a terminal stopped half way when the connection dropped: nobody read the pipe | It goes on; the log is complete |
| A mistake in `.env` made most commands end without a word | They name the line, never its content |
| `start` refused with less than 1 GB free, also when the space was taken by data that one wanted to look at | A warning; `upgrade` still refuses |
| An installation that was started through a symbolic link was taken for somebody else's | It is the same directory |
| The hourly clean-up could delete the copy of an `upgrade --dry-run` that was running | The rehearsal holds the lock |
| After a return to RC5, unfinished runs do not wait, although the restore said so | Said correctly: [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md) |

Also found meanwhile:

* On GitHub's machines the upgrade drill failed when the connection dropped at another moment than here: `docker compose run` hands the signal on to the container, so the step inside ended, although the script went on. Docker now runs in a
  session of its own. A test drops the connection at each of the six steps, the drill at up to five moments, with real containers. If a command fails in the middle of an exchange, the script now always says so.
* A check that had no room to unpack an archive marked it as damaged.
* 15,257 archives with one changed bit each were checked: all were refused, except 66 whose content is byte for byte the same (gzip has bits that mean nothing).
* A browser test waited for something that is only on another tab, and four tests depended on the machine or on chance.

A small synthetic archive from x86-64 and one from ARM64 are in `tests/fixtures/archives/`; `test_rc7_archives.py` restores both wherever the tests run.

## 2026-12-27: measurements and long run

* All drills were repeated with the code of `01e6b0d`, and all checks passed. The raw data is in [results/](results/).
* **A comparison with RC6 was thrown away.** It showed that RC7 starts 0.5 s later and needs 7 MB more. Both had the same cause, and it was in the measurement: RC7 was measured in a new checkout without compiled Python files, RC6 in an
  old one that had them. With equal conditions the difference was gone. The scripts now compile both first, and everything was measured again. The Docker image contains the compiled files.
* **The first start of the long run was ended after 8 minutes**, because the script took "rate limit exceeded" for an error: the application allows 600 requests a minute for one person, and a simulated person with three jobs asked more
  often. The people wait now, and the report counts how often. A trial beside the old run was refused by `airagctl`, because both had the same project name, which is what this protection is for.

## 2026-12-28: what the long run found

* **The application grew by 40 MB per hour under load**, evenly, in both long stretches between restarts (118 to 165 MB and 118 to 167 MB in 70 minutes). Nothing failed, and a restart gave the memory back. It was looked into while the run went on.
* Every kind of work was repeated alone against a server outside of containers, then all together. The mix grew in the same way; no kind of work alone did. Objects of Python: about 1 MB more, in caches with a limit. SQLite: always about 10 MB.
  The rest was **memory that had been given back to the C library but not to the system**: glibc keeps separate pools for the threads, up to eight per processor core, and they fill up with gaps.
* Two suspicions were wrong: finished answers that stay for five minutes (on purpose, so that a browser can connect again), and the vectors of deleted projects (they are removed).
* Corrected: `MALLOC_ARENA_MAX=2` in the image and in the systemd unit. Also corrected: one small object for every project that had ever been indexed stayed for ever (about 200 bytes). Both have a test that failed before.
* RC6 is worse: with the same work it grew evenly from 112 to 200 MB and did not level off. It also never closed the database connections of ended threads (corrected in RC7 earlier).
* **The first long run ended in order** after 5.0 hours: 24 backups, 6 restarts, 17 outages, nothing lost, nothing run twice, nothing in the log. Two numbers did not fit all the same, and both were followed:
  * The data had grown to 292 MB, although old projects are deleted. 201 MB of it were **files as they were before a patch, of projects that no longer exist**: 17,524 directories. They also went into every backup, which took 2.5 seconds
    at first and 19 at the end. This is as old as patches are. They are deleted with the project now, and `cleanup`, the start of the server and the hourly clean-up remove what earlier versions left behind. On a copy of this data 14,106
    directories went (the others were less than an hour old), and nothing that a patch still needs.
  * One backup took 62 seconds. That was the script: it had counted an outage of 45 seconds in the same step. It does not any more.
* What also grows, on purpose: the audit log, about 200 bytes for each action. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

**The upgrade drill failed once on GitHub** (x86-64, commit `d3e3540`, which changed documents only): after a kill at 0.5 seconds the next `upgrade` said "another ./airagctl is at work". The drill was at fault. It made a list of all processes
and killed them one after another; a Docker command started in between lived on for a moment and rightly held the lock. A small script showed the same in 48 of 150 tries, and the lock was free each time that process had ended. The drill now
stops all processes before it kills them: no survivor in 300 tries. `airagctl` did not change.

**The second long run** (5.0 hours, 200 minutes of them without a restart) had one unexpected event, an error of the script ([STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md)). The memory grew by 14 MB per hour instead of 35, but it had not
levelled off when the run ended. That was not good enough:

* The first repetition of the work outside of the container was not faithful: it had no Git and no open browser tabs, and showed a flat curve. The second one is the long run itself, in the real image, without most of its waiting: six times as
  much work per minute. It showed the growth.
* What Python and SQLite hold is constant after some hours of work. The rest was again free memory in the C library. By default it raises the size from which a block is kept apart whenever such a block is given back, and from then on large blocks are
  put into the pools too, where they leave gaps. A fixed limit (`MALLOC_MMAP_THRESHOLD_=131072`, the value it starts with) stops that.
* Both settings ran side by side for 95 minutes. After 35 minutes both seemed to have levelled off, at 155 and 141 MB. That was too early to say so: the old setting went on to 182 MB. The new one ended at 150 MB, with full caches and no further growth.
* On the way: **caches that count entries and not bytes.** The check of answers remembered up to 16,384 texts, whole passages among them; full of those, one cache is 645 MB. The search remembered words of any length: one of 2,000 letters took 180 KB.
  This is as old as RC4 and has nothing to do with the growth above, because nobody asked documents in the long run. `core/memo.py` limits them by length. The 2,306 checks of the evaluation questions with recorded answers give the same results as
  before, need half the memory (21 instead of 41 MB) and 3 to 7 % more time, 1 to 2 ms for an answer.

**The price of these corrections was measured before the last long run, and two parts of it were too high:**

* With the setting for large blocks the check of a backup of 20,000 files took 35 % longer, a restore 16 % and a backup 9 %. The cause was older than the setting: 1 MB was reserved for every file that is read, however small it is. That memory now came
  from the system each time. Files are read in pieces of 64 KB instead, and the setting costs nothing (backup -3 %, check -1 %, restore -2 %; five rounds). `test_small_files_are_read_with_small_buffers` fails with the old code.
* The new limit for remembered words was asked through a function of its own, for every word of every document: word vectors took 52 instead of 29 ms, indexing 7 % more processor time than in RC6. The question now stands in the loop: 33 ms, and
  indexing is within 2 % of RC6. The vectors are the same, bit for bit.
* The first measurement had also shown 10 % for small requests. It was wrong: the versions had been measured one after the other. With fresh servers by turns, ten times each, the difference is 0 to 2 %, less than between two starts of the same server.

**A test that failed once was right.** In the complete run after these changes `test_defect_ended_threads_leave_no_open_files` failed; alone it failed in one of five runs, although it had passed in every run before. The clean-up of database connections asked
twice whether a thread is alive, once to close its connection and once to keep it. A thread that ended in between lost its connection without closing it, and SQLite then holds back the files of the others too: 36 of 150 tries, 0 of 300 after the
correction. This was a defect of RC7, not of RC6, which never closed these connections. The new test fails without the correction.

**The drills with the final image** (application code of `bded2bb`): the three moves passed, the upgrades from RC5 too. The one from RC6 found something new. An upgrade was killed while it made its backup, and the next `./airagctl upgrade` ended with an error and
without a word. `airagctl` asks Docker for the container of the application and hides Docker's own message. While Docker still removes another container of the project, here that of the killed command, it can answer "No such container" to this question:
7 of 150 times in a small experiment, 0 of 150 now. No data was in danger, and the same command a second later would have worked; but nobody could have known that. The question is asked up to four times now, and an upgrade, a rollback or a restore that
ends with an error always says so. `test_defect_docker_is_asked_again_while_it_removes_a_container` lets each of the questions of an upgrade and a rollback fail once. `airagctl` is not part of the image, so the application did not change.

**The third long run** (application code of `bded2bb`, five hours, 200 minutes of them without a restart) had no unexpected event, and memory rose from 95 to 122 MB. The upgrade drills with the corrected `airagctl` then passed: 42 of 42 from RC6, 43 of 43 from RC5.

**One more defect, found by a number that did not fit.** The smallest profile was measured again, because its table was from earlier code: 242 MB at most instead of 166. Neither the image nor the upload was the reason. The script had looked at the memory once
per second and usually missed a short peak; read a hundred times per second, it was there in every run and with the older image too. It was five people who signed in at the same moment: each check of a password takes 32 MB on purpose. That led to the question
what sixty do:

* 1.1 GB with correct passwords, 1.28 GB with wrong ones, which is all that the smallest profile has. The kernel killed RC6 there, and RC7 in one of two tries. Anybody who reaches the sign-in page can do it.
* 44 of 60 wrong passwords were checked, where the limit allows five: failures were counted only after the check.

Now two passwords are checked at a time, and the limit is asked again when it is the turn of a request: 142 MB, six wrong passwords checked, and sixty correct sign-ins take as long as before, because the processor was the limit already.
`test_defect_many_who_sign_in_at_once_neither_fill_the_memory_nor_guess_more_often` fails with the old code. This is the only change of the application after the third long run.

**At the end** everything ran once more with the final code (`ac433a6`), one after the other: 2,515 tests without containers, 21 with containers, 6 in the browser, three moves (86 of 86, 91 of 91, 91 of 91), two upgrade drills (42 of 42, 43 of 43), a mixed run of 46 minutes.
CI passed on both architectures. The images, containers, worktrees and copies of these tests were removed.
