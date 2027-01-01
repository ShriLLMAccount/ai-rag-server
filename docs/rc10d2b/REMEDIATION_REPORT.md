# RC10D.2B: recovery that loses no protection

Third batch of corrections after the two reviews of RC9 (RC10A, "CLAUDE-", and RC10B, "CODEX-"). Built on RC10D.2A, commit `6f8cabb`. The findings themselves stand in the reports of the reviews. One by one, with cause, evidence and what stays: [FINDINGS.md](FINDINGS.md).

Everything below ran in a development container (4 vCPU, 16 GB, Linux, Python 3.12.3, SQLite 3.45.1 unless said otherwise) and on GitHub's runners, with simulated providers and invented content. **Not run:** any provider, any storage service, `age` or `gpg`, the target laptop, a real loss of
power. This is no independent audit, and it says nothing about readiness for production.

## The common cause

A backup is a picture of the past. RC9 and RC10D.2A treated it as the truth in three ways:

1. **The past overwrote decisions.** What was forbidden, limited or spent after the backup was carried over in one direction, in parts, and not at all where nothing could be compared.
2. **"It can be read" was taken for "it is right".** Checksums were made from files that were not questioned, and a recovery point was trusted because it existed.
3. **The question came after the act.** Whether something can work was found out when the application had been stopped.

## What holds now

| Rule | Where |
|---|---|
| Of the present and the coming data the stricter rule holds, and use counts on, once. In both directions | `ops/policy.py`, `ops/restored.py`, [PRIVACY_AND_SPENDING.md](PRIVACY_AND_SPENDING.md) |
| Not known is not zero: nothing leaves the own network until somebody has said what applies | `core/connections.py`, `ops/reconcile.py` |
| Six properties of a backup are told apart, and it says what it lacks | `ops/backup.py`, [INTEGRITY_AND_GUARANTEES.md](INTEGRITY_AND_GUARANTEES.md) |
| A recovery point is read completely before it is trusted. One that lacks something does not permit an upgrade by itself | `ops/upgrade.py`, [RECOVERY_AND_ROLLBACK.md](RECOVERY_AND_ROLLBACK.md) |
| What cannot work is refused before anything stops | `ops/schema.py`, `airagctl` |
| Nothing unknown is deleted without being asked for, a damaged backup is named, and the newest complete one always stays | `prune`, `--imported` |
| A limit counts what lies on a day that is still to come as used today | `providers/registry.py`, `research/service.py`, `ops/policy.py` |
| A copy of the data in the clear ends with the command that made it | `ops/datadir.py`, `cli.py`, `airagctl` |

## Interface

New: `airag reconcile`, `airag backup recovery-point`, `verify --trial-restore`, `prune --imported`, `undo-restore --force`, `upgrade --accept-incomplete-backup`, `airagctl export-backup NAME -`, `airagctl import-backup -`; fields `state`, `properties`, `missing`, `damaged`, `lacking`, `why_not`,
`schema` of a check, `condition`, `created_known`, `kind: imported` in the list, `held` in `GET /api/connections`.

Different from before, and noticed by an operator:

* `undo-restore` ends all sessions, and refuses a schema that this version does not know.
* `upgrade` refuses if its backup would be incomplete and the schema changes.
* `rollback` refuses before it stops the application if no usable recovery point exists, or while a reconciliation is owed.
* After a restore on another machine nothing leaves the own network until `reconcile --confirm`.

**Database schema: unchanged (18), no migration.** Two optional rows in `settings`. **Environment: no new variable, no new dependency, no change of an image.** CI has one more step (the drills), and fetches the old versions in one call, because Git has stopped there twice with "shallow file has changed
since we read it"; the cause of that is not proven, and it did not appear in 12 local repetitions of each way.

## Tests

| What | Before (`6f8cabb`) | Now |
|---|---|---|
| The reviewers' `recovery_drill.py --strict` (RC10B), unchanged | exit 1; three of three invariants false | exit 0; all true |
| The reviewers' `recovery_defects.py` (RC10A), unchanged | 2 DEFECT, 1 PASS | 3 PASS |
| The reviewers' `backup_faults.py` (RC10A), unchanged | PASS, 4 of 4 | PASS, 4 of 4 |
| New tests of this batch: 120, and one in the browser | 95 failed, 25 passed | all pass |
| Faults put back one by one (`tests/rc10d2b_mutations.py`) | | 28 of 28 noticed |
| Everything except the browser, here | 4,079 passed, 14 skipped, 2 expected failures | 4,199 passed, 0 failed, 14 skipped, 2 expected failures |
| Browser and acceptance journeys | 20 passed | 21 passed |
| `upgrade_drill.py` from RC5, real containers, here | | 29 of 29 |
| `ruff`, `shellcheck`, `secret_scan.py`, `build_notebooks.py --check` | clean | clean |

4,199 is 4,079 and the 120 new ones; 21 in the browser is 20 and one. Of the 14 that are skipped every one needs a real model, server or account. The 72 tests of RC10D.1 and the 156 of RC10D.2A are unchanged and among those that passed.

Of the 95, 83 have `test_defect_` in their name and show a fault of that version; 12 others fail there because a function, a field or an option does not exist. The 25 that pass on both are safeguards against correcting too much; three of them are single values of a `test_defect_` with several (Ctrl-C and a recovery point
that is gone were handled right before).

**Existing tests that were changed**, and why. None was skipped or weakened:

| Test | Change |
|---|---|
| `test_rc7_data_safety.py`, `fill()` | the fixture had `'x'` as SHA-256 of its upload; it has the real one |
| `test_rc7_reviews.py`, `test_rc9_review_deployment.py` | two tests expected that a restore brings withdrawn permissions back and only names them. They expect now that they stay withdrawn and are named |
| `test_rc7_admin.py` | an exact comparison has the three new fields |
| `test_rc9_late_review.py`, `fixtures/rc5_data/make.py` | the connection is closed (CODEX-27) |
| `tests/e2e/test_browser.py`, `test_admin_walkthrough` | its project had no workspace on the disk, so the page rightly said "incomplete"; it has one now. What the page says in the other case has a test of its own |
| `scripts/migration_drill.py` | three more checks: waiting after the move, and the end of it |

**What the runs found in this batch itself**, before it was finished: with a full disk `prune` could not delete backups of older versions any more, because it unpacked them to find out *which* files they lack; two installations without any account were taken for different ones; a rollback by image only would
have ended the wait for a reconciliation; what a recovery point lacks was asked again and not written down. All are corrected and have tests.

**GitHub.** The first run (`71fff89`) failed twice: on x86-64 while Git fetched the old versions, see above, and in the browser at the walkthrough whose project had no workspace. On `40b5b1e` the image, the scans, the browser (21), Python 3.12 on x86-64 (4,199 passed, 14 skipped, 2 expected failures), and on x86-64 the installation,
all moves (100 of 100 checks each with data of RC8, RC7 and RC6), the upgrades from RC5 (34 of 34) and the twelve drills passed. Python 3.11 had 4,117 passed and 5 failures, all in one new test: it expected the words `airag reconcile`, and in a container the
application rightly says `./airagctl reconcile`. The test takes both now, and all new tests were run with and without the sign of a container.
ARM64 passed the same moves, upgrades and drills, and had 4,198 tests passed and one failure: a new test wrote into the first file that the file system names, and there that was one in a test copy of a run of the coding agent. A backup leaves these out on purpose (since RC7), because they are made anew before every use, so the change was
rightly not in it. With file names in random order the failure appeared here in 3 of 8 orders. The test writes into the project of a user now and passes in all eight, and so do all new tests in two random orders. The results for the commit that holds this text are on its page of GitHub Actions.

## What it costs

[PERFORMANCE.md](PERFORMANCE.md). In short: backups, checks, restores and upgrades differ by 1 to 4 percent, about as much as two rounds of the same version do. The trial before an upgrade reads every upload (0.07 to 0.2 s with 6,000 small files or 200 MB), and a recovery point that is used again is read completely (0.5 s). Memory and disk are the same.

## Decisions

* **Carry over, do not ask.** A restore happens in a bad moment. The stricter rule needs no answer and can be loosened in peace.
* **One wait for everything unknown** instead of many limits of zero. It uses offline mode, which every way out already asks.
* **A damaged upload does not stop a backup, and an unreadable one does.** See [INTEGRITY_AND_GUARANTEES.md](INTEGRITY_AND_GUARANTEES.md#decisions).
* **Keep the present password where it is surely the same account** (the owner's decision after the review): [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md).
* **What a check has found is history.** Whatever relies on a backup reads it again; what only shows it says when it was found.
* **Encryption stays outside**, with tools made for it. The application only makes it possible without a file in the clear.
* **No signature.** It would need a key that is kept somewhere else, and that is the owner's decision.

## After the independent review

The review of commit `5eb0230` accepted the batch for the time being and found three more mistakes. The numbers above are those of `5eb0230`; these are of the corrected version. Cause, correction and limits of each: [FINDINGS.md](FINDINGS.md#the-review-of-rc10d2b-itself).

| Finding | On `5eb0230`, by the real commands | Now |
|---|---|---|
| `prune` with the oldest backup complete, the next without B, the newest without A | "keep 1" and "keep 2" would delete the complete one | it stays, `kept_as_last_complete` |
| 50 requests counted tomorrow | no wait after a restore; 0 used today. Two days ahead: a wait, and still 0 used today | a wait; 50 used today |
| An archive with one other byte, or another file, and the same size and time | list and page `good`, health "ok" | "changed since its check", health warns; `verify` finds the damage, as before |

| Test, in the development container unless said otherwise | Result |
|---|---|
| The 72 new tests (70 and 2 for the export) on `5eb0230` | 44 failed, 28 passed |
| The same now | all pass |
| Everything except the browser | 4,271 passed, 0 failed, 14 skipped, 2 expected failures |
| Browser: the two walks that show backups | pass; one has a new step for a file that was changed since its check |
| Faults put back, 18 new ones among them | 46 of 46 noticed |
| Drills A to L; F is longer now | 12 of 12 |
| `ruff`, `shellcheck`, `secret_scan.py`, `build_notebooks.py --check` | clean |

Of the 28 that pass on both, most are controls: yesterday and today, renewal on the next day, a complete one among those kept, accounts that are not the same. They guard against correcting too much.

**Tests that were changed**, none of them weakened: the test "a clock that was set back" uses the next day now, as its text always said; `test_rc7_reviews.py` says why an account with an unreadable password gets that of the backup; and one test of this batch is turned round. It had demanded that on a full disk archives of older versions are deleted if they say "none is
missing", which was the guess that the review objected to. It now demands that nothing is deleted there, and that with room the same archives are.

**Results on GitHub** are in the description of the pull request, because a commit cannot hold those of itself. Commit `1251f1b`, which has all corrections of the code: on Python 3.11 4,192 tests passed and one new one failed, and the browser, the image, the scans and the installation on x86-64 passed.
The test looked for a line in the log, and an earlier test in the same process had switched that logger to "critical only". The application was right; the test sets the level itself now. The whole suite here had found the same a little earlier.
Commit `9daa8d2`, with that corrected: six of seven jobs passed (Python 3.12: 4,270 tests, 3.11: 4,193, browser 21, image 29, moves 3 × 100 of 100, upgrades 34 of 34). On ARM64 the same moves, upgrades and the twelve drills passed, and one of 4,270 tests failed: an archive with one other byte had been restored. That would be a hole, so it was looked into before
anything else: each of the 18,524 bytes of a real archive was changed once. The application refused all but nine: six in the head of the file that only say when and where it was packed, and three after which every file in it unpacks exactly as before (in a row of zeros, two references back to earlier text give the same). So what was restored was right, and the test
had damaged nothing. The tests and drills of this batch now look for a byte that matters, and a new test demands that a changed byte is noticed or changes nothing. `test_rc7_last_review.py` has the same small chance to fail (about 1 in 6,000) and was left as it is.

**Cost:** the list and the page take as long as before, also with 400 backups; `prune` 0.1 s more for seven backups of 50 MB: [PERFORMANCE.md](PERFORMANCE.md#many-backups). No migration, no new dependency, no new variable.
