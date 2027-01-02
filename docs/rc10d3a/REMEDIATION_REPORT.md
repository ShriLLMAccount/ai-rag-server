# Remediation report of RC10D.3A

Accounts, sign-in, sessions, and what somebody may do. Built on the exact commit `6d63082` (RC10D.2C), on branch `claude/beautiful-bardeen-4cx3x2`, the name that the environment assigned. The review branches were read, not merged. Each finding: [FINDINGS.md](FINDINGS.md). Numbers: [TEST_RESULTS.md](TEST_RESULTS.md).

## What the findings had in common

1. **"Who it was, it still is."** Somebody was looked at once, and then something that takes time followed: checking a password, waiting for work, looking up a name on the network. What had been withdrawn meanwhile was given all the same.
2. **"A right is a field of the account."** What had been made with it (workers, enrolments, evaluations) went on after the field had changed.
3. **"The data that comes back is the truth."** For content it is. For passwords nobody can know, and the application did not say so to those whom it concerned.
4. **"One browser, one person."** Nothing in a tab said whose it was.

## What changed

| | Before | Now |
|---|---|---|
| **A restore on another machine** | the passwords of the backup were valid at once | they let nobody in until they are confirmed or replaced at the machine, one by one or all after a question |
| **Undoing a restore** | the later time decided | what the restore had put in place is known; anything else was changed since |
| **Deleted accounts in a backup** | could come back enabled under a name that another one has now | come back disabled, and wait |
| **Signing in** | check, then a session | check, look again, session and audit entry in one transaction; the former session of the browser ends |
| **Pushing** | everybody, with the credential of the owner | administrators, and whom they name; asked again right before sending |
| **Workers** | looked at when they came | also when they get or send something; they end with the rights of who let them in |
| **Large bodies** | read from anybody, up to the largest upload | 64 KB from strangers |
| **Limits for failed sign-ins** | ten failures per address, whoever they were about | ten names per address, five failures per name |
| **Accounts on the command line** | create, set-password, disable, enable, list, without a trace | the whole life of an account, for the host too, in the audit log; the last administrator is protected |
| **The page** | one message for everything; other tabs broke; things of the former person stayed | says what is wrong; tabs follow each other; the next person gets nothing |

Main places: `auth/service.py`, `auth/passwords.py`, `auth/ratelimit.py`, `ops/policy.py` and `ops/restored.py`, `api/middleware.py`, `workers/broker.py`, `gitops/service.py`, `cli.py`, `airagctl`, `frontend/static/js/app.js` and `api.js`. How it works: [AUTHENTICATION_MODEL.md](AUTHENTICATION_MODEL.md).

**No change of the database schema (18), of the format of backups, or of any setting; no new dependency.** The wait is a prefix of the stored password, the right to push a list in `settings`. New in the interface, additive: `may_push` in `/api/auth/me`, `POST /api/auth/logout-everywhere`, `code` in refusals, the header `X-AIRAG-User`, which may be missing.

## Earlier guarantees

Patches, files, deletion, backups, recovery points, spending, reconciliation and the behaviour on a full disk were not changed, except that a restore also decides about passwords in the transaction in which it carries over the other rules. All their tests pass, and the twelve recovery drills and fifteen storage drills too. Patches keep their originals for ever, as decided.

## Older tests that were changed, and why

The owner's decision changes what some tests had expected: *a password of a backup works at once on another machine*. They now expect that it does **not**, confirm it, and then ask everything they asked before.

| Test | Change |
|---|---|
| `test_backup_restore.py`, `test_rc7_archives.py`, `test_rc10d1_durable_files.py`, `test_rc10d2a_backup_index.py`, `test_rc10d2a_deletion.py` | refused first, then confirmed, then as before (`login_after_restore` in `tests/conftest.py`) |
| `test_rc10d2b_review.py` (4), `test_rc7_reviews.py` (1) | "has the earlier password again" is now "waits"; who cannot be compared gets in with neither password |
| `test_rc7_upgrade.py` (1) | knows the note by which passwords are recognised, and that nothing else was written |
| `test_rc9_review_security.py` (1) | disables the only administrator on purpose, and has to say so |
| `tests/rc10d2b_crash.py` | asks more: the newest password holds at every step, and a fourth operation, a restore on a fresh machine |
| `tests/rc10d2b_mutations.py` (5) | the same mistakes in the new place |
| `tests/e2e/test_acceptance.py`, `test_browser.py` | confirm after the restore |
| `tests/e2e/routing_walk.cjs` | waited for an answer that was there before the choice; now for the right one. Unrelated, met under load |
| `scripts/migration_drill.py`, `recovery_drill.py` | the earlier password is refused on a new machine, then confirmed. Passwords are compared by themselves, all other columns as before. New: drill M |

No test was removed or skipped, and no tolerance was raised.

## Changes of the development environment

Nothing outside the container: a second checkout of `6d63082` with a Python environment of its own, a Docker daemon with the images of the sandbox and the application, `shellcheck` from PyPI in two versions (GitHub has the older one and is stricter in one place). Stopped and removed at the end. No change of the workflow on GitHub.
