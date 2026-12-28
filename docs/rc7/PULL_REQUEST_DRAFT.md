# Text of the pull request

**Not opened. It waits for the owner's approval.**

**Title:** RC7: install, move, repair and run the platform on an ordinary machine

**Base:** `claude/practical-einstein-e6w4x2` (RC6) — **Head:** `claude/relaxed-allen-nysc12` — open as **draft**

---

## What this does

RC6 could be started, but moving it to another machine, returning from a failed upgrade or recovering after a crash was left to the reader. RC7 makes that part of the application. Search, models, the coding agent and the database schema
are unchanged.

* **`./airagctl`**: check a machine, write a configuration for it, build, start, stop, back up, restore, upgrade, return, report a problem. Bash and Docker are enough. It installs nothing, opens nothing and never uses `sudo`.
* **Backups of one moment in time**, checked when they are made, without sessions, tokens and keys. A restore moves the present data aside, survives a kill at any step and can be undone.
* **Nothing starts by itself after a restore**: unfinished work waits, and approved commands are asked for again.
* **Upgrades on a copy** after a checked backup. A version that does not start is replaced by the one before.
* **Admin → Status** says what needs attention: backups, space, memory, waiting work, whether an upgrade is possible.
* **Two architectures**: x86-64 and ARM64 are built, installed and tested natively in CI.

**Defects of RC6 that are corrected**, each with a test (all of them: `CHANGELOG.md`, "Fixed"):

* A Git repository could be unusable after a restore; a restore could run over a working server; a newer version changed the database without a backup.
* After a restore, unfinished work asked providers again by itself, and old sessions were valid again.
* The server grew until it was restarted, and ran out of open files after days.
* Many sign-ins at the same moment could stop a small server without an account, and more wrong passwords were checked than the limit allows.

The defaults stay: loopback only, no default account, no sandbox, no Docker socket in the application, no telemetry, no paid service.

## Results

| | |
|---|---|
| Tests on GitHub | Python 3.12 with Docker sandbox: 2,536 passed on x86-64 and 2,536 on **native ARM64**; Python 3.11: 2,468 passed; browser: 6 passed; none failed |
| Move over three machines (containers) | from RC7, RC6 and RC5: 86 of 86, 91 of 91, 91 of 91 checks |
| Upgrades that fail, are killed or lose the connection | from RC6 and RC5: 42 of 42 and 43 of 43 checks |
| Against RC6 | same memory and start; backup in a third to a quarter of the time; 20 browsers at once four times faster; storing 0.5 to 1.6 ms slower, because it is flushed to the disk first |
| Hours of mixed work | three runs of five hours in containers. The first two led to corrections (growing memory, growing backups). The third, after which only the sign-in was changed: 24 backups, 5 restarts (2 kills), 17 outages, nothing lost, nothing done twice, no unexpected event; memory 95 to 122 MB in 200 minutes |
| Reviews | seven, by AI reviewers with fresh contexts; findings corrected with tests, or listed as limits in `docs/rc7/KNOWN_LIMITATIONS.md` |

Details: `docs/rc7/RC7_READINESS_REPORT.md`.

## Upgrade

```bash
git fetch && git checkout <this version>
./airagctl preflight && ./airagctl upgrade
```

The schema stays at 7, so `./airagctl rollback` returns to RC6 without loss. From RC5 the schema changes; the way back then restores the backup that the upgrade made. New: there is no processor limit unless `AIRAG_CPUS` is set, and a
missing data directory is not created silently. No new dependency.

## Please look at

* `backend/airag/ops/backup.py`, `datadir.py`, `upgrade.py`, `restored.py`: everything that moves data
* `airagctl`: everything that runs on the host
* `docs/rc7/SECURITY_REVIEW.md` and `docs/rc7/KNOWN_LIMITATIONS.md`

Not production-ready: no physical machine, no real power cut, no outside provider and no real data have been used.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_018uPxKkxeabcXdRu5KfpZY6
