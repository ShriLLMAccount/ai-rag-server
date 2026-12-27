# RC7 readiness report

**Status: experimental release candidate (`0.1.0rc7`), not production-ready.** Built with substantial AI assistance on the exact RC6 commit `8ec0a6cbb4e996b3515aec220041eafabee4740a`. RC7 is about one question: *can one person install the
platform on an ordinary machine, keep it running, repair it, and take everything to another machine?* No physical machine, outside provider or real data was used, and nobody outside this project has audited it.

## 1. Summary

@@SUMMARY@@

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
| Hours of mixed work | @@STAB_ROW@@ | [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md) |
| Security review | done by AI reviewers, not by an independent person | [SECURITY_REVIEW.md](SECURITY_REVIEW.md) |

## 4. Tests

@@TESTS@@

Skipped everywhere: eight tests against a running model or provider, and one that needs a model file of RC3. The two expected failures are known gaps of RC5 in the check of answers. On Python 3.11 the tests that need Docker, Git or
`shellcheck` are skipped too, because that container has none of them; they run in the other jobs. No test was removed or weakened; three were made independent of the machine, and one that asked for too much was made exact
([WORK_LOG.md](WORK_LOG.md)).

## 5. Defects

Corrected in RC7: defects that RC6 already had ([CHANGELOG](../../CHANGELOG.md), "Fixed"; the tests named `test_defect_*` fail on RC6), and those that seven reviews found in the new code ([WORK_LOG.md](WORK_LOG.md)).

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
