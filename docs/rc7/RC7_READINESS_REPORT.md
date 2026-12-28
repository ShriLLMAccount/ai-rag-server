# RC7 readiness report

**Status: experimental release candidate (`0.1.0rc7`), not production-ready.** Built with substantial AI assistance on the exact RC6 commit `8ec0a6cbb4e996b3515aec220041eafabee4740a`. RC7 is about one question: *can one person install the
platform on an ordinary machine, keep it running, repair it, and take everything to another machine?* No physical machine, outside provider or real data was used, and nobody outside this project has audited it.

## 1. Summary

**An installation can be moved, repaired and upgraded without losing data, as far as containers can show it.** Data that RC5, RC6 and RC7 wrote arrived completely on a second and a third "machine", and nothing started there by itself.
Upgrades that failed, were killed or lost their connection ended either in the new version or in the old one, always with all data.

**It runs on x86-64 and ARM64.** Both are built, installed and tested natively at every push, and an archive of one can be restored on the other.

**It costs little.** Memory and start are as in RC6, a backup takes a third to a quarter of the time, and twenty browsers get four times as many answers. Storing something takes 0.5 to 1.6 ms more, because it is on the disk before it is confirmed.

**It keeps running under mixed work, for five hours at a time.** Three such runs lost nothing and did nothing twice. The first two showed growing memory and growing backups, which were corrected; the third had no unexpected
event, and memory rose from 95 to 122 MB in 200 minutes. After it only the sign-in was changed.

**RC6 had serious defects here**, and they are the reason for RC7: a Git repository could be lost in a backup, a restore could run over a working server or leave an empty installation behind, and any command of a newer version changed the
database without a backup. They are corrected, each with a test that fails on RC6.

**What is not shown:** that it works on a physical machine. Nobody has pulled a plug, closed a lid or used it for weeks.

## 2. How to read the evidence

| Word | Meaning here |
|---|---|
| integration tested | automatic tests in one process or with real processes on the same machine |
| container tested | real containers, set up with `airagctl` as a person would, used through the HTTP API |
| native, emulated | on a real processor of that kind; under QEMU |
| simulated | a script answers instead of a model or a provider |
| measured | a number from a run, with its raw data in [results/](results/) |
| **not tested** | nobody has seen it work |

## 3. What the assignment asked for

| Goal | State | Evidence |
|---|---|---|
| Install from a clean checkout | done, container tested, native on x86-64 and ARM64 | CI job "Installation and move of data"; [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) |
| Without Docker | done, tested by hand in a fresh Debian 13 container; the sandbox needs Docker | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) |
| Backup and restore | done, integration and container tested; killed at every step | [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) |
| Move over three machines | done, container tested from RC5, RC6 and RC7 data | [MIGRATION_TEST_REPORT.md](MIGRATION_TEST_REPORT.md) |
| Upgrade and return | done, container tested with data that RC5 and RC6 wrote | [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md) |
| Failures: kills, full or read-only disk, busy database, lost provider | done, integration tested, on a small file system that is really full | [OPERATIONAL_RUNBOOK.md](OPERATIONAL_RUNBOOK.md), `test_rc7_faults.py` |
| Administration page | done, browser tested: desktop and phone, light and dark | `tests/e2e/admin_walk.cjs` |
| Measurements against RC6 | done | [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md) |
| Hours of mixed work | done: three separate runs of 5.0 hours; no unexpected event in the last one. After it only the sign-in was changed, and 46 minutes with that code were in order too. Weeks of use are not shown | [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md) |
| Security review | done by AI reviewers, not by an independent person | [SECURITY_REVIEW.md](SECURITY_REVIEW.md) |

## 4. Tests

| Where | Passed | Skipped | Expected failures | Failed |
|---|---|---|---|---|
| Development container, x86-64, Python 3.13, without containers and browser | 2,515 | 9 | 2 | 0 |
| the same, tests that start containers | 21 | 0 | 0 | 0 |
| the same, browser (Chromium) | 6 | 0 | 0 | 0 |
| GitHub, x86-64, Python 3.12, with the Docker sandbox | 2,536 | 9 | 2 | 0 |
| GitHub, **ARM64 native**, Python 3.12, with the Docker sandbox | 2,536 | 9 | 2 | 0 |
| GitHub, x86-64, Python 3.11 in a container without Git and Docker | 2,468 | 60 | 2 | 0 |
| GitHub, browser | 6 | 0 | 0 | 0 |

RC6 had 2,313 passing tests at the same place as the first line. Beside the tests:

| Drill | Where | Result |
|---|---|---|
| Move over three machines, from RC7 / RC6 / RC5 | development container | 86 of 86 / 91 of 91 / 91 of 91 checks |
| The same from RC6 | GitHub, x86-64 and ARM64 | 91 of 91 each |
| Upgrades that fail, are killed or lose the connection, from RC6 / RC5 | development container | 42 of 42 / 43 of 43 |
| The same from RC5 | GitHub, x86-64 and ARM64 | 34 of 34 each |

Skipped everywhere: eight tests against a running model or provider, and one that needs a model file of RC3. The two expected failures are known gaps of RC5 in the check of answers. On Python 3.11 the tests that need Docker, Git or
`shellcheck` are skipped too, because that container has none of them; they run in the other jobs. No test was removed or weakened; three were made independent of the machine, and one that asked for too much was made exact
([WORK_LOG.md](WORK_LOG.md)).

## 5. Defects

Corrected in RC7: defects that RC6 already had ([CHANGELOG](../../CHANGELOG.md), "Fixed"; the tests named `test_defect_*` fail on RC6), those that seven reviews found in the new code ([WORK_LOG.md](WORK_LOG.md)), five that only the long runs made visible: three kinds of growing
memory, backups that grew with deleted projects, and caches without a limit in bytes
([STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md)); and three found by the last measurements and drills: many sign-ins at once could stop a small server and guess more often than allowed, and a repeated upgrade could end without a word.

Known and left: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). The ones that matter most:

* A backup on the same disk does not help when the disk fails. RC7 makes and checks backups; copying them away is up to you.
* Archives are neither encrypted nor signed.
* The sandbox broker needs the Docker socket and is as powerful as root on that machine. It is off unless you switch it on.
* After a return to RC5, unfinished agent runs go on by themselves, because RC5 does not know that its data was restored.

## 6. Architectures

x86-64: native. ARM64: native on GitHub's runners, never on a Raspberry Pi, a phone or a rented server. Processors without AVX: emulated. Details and the table: [HARDWARE_COMPATIBILITY.md](HARDWARE_COMPATIBILITY.md).

## 7. Is it ready for the laptop?

**Ready for a trial on the first target machine**, a laptop from 2015 with 16 GB and Debian 13, with data that also exists elsewhere. Every step of the guide was done in containers, but not on that machine. What only the machine can show:

* sleep, lid and battery; heat and speed under load for hours; the disk's behaviour in a power cut
* Debian 13 itself with its own Docker packages, and the systemd units, which passed `systemd-analyze verify` but were never started by systemd
* access from another device through SSH or a private network

The checklist for the first day is in [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).

## 8. Decisions for the owner

1. **Open the pull request?** The text is in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); it has not been opened.
2. **Where do copies of the backups go?** Another disk, another machine, or both. Without that, one broken disk ends everything.
3. **Sandbox on the laptop: on or off?** It is needed for tests of the coding agent, and it means that one container has the Docker socket.
4. **How will you reach the machine?** The application listens on its own machine only. An SSH tunnel needs no change; anything else needs a decision about HTTPS and `AIRAG_ALLOWED_HOSTS`.
5. **When does the trial count as passed?** A suggestion: two weeks with daily backups, one restore on another machine, one power cut, no lost data.

## 9. Next steps

1. Install on the laptop with the guide, run `./airagctl preflight`, keep the first week's `./airagctl diagnostics`.
2. Switch on the backup timer, copy an archive to another machine, restore it there once.
3. Repeat `scripts/bench_server.py` on the laptop: the numbers here are from a cloud machine.
4. Only then connect a provider or a local model.
