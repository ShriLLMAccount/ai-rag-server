# Finding by finding

"Before" is commit `6f8cabb` (RC10D.2A). The tests whose names begin with `test_defect_` were written against that commit first, and fail there. The scripts of the reviewers were run on both versions, unchanged.

| Finding | Kind | State |
|---|---|---|
| [CODEX-05](#codex-05) undoing a restore brings older rules for privacy back and lowers spending | defect | **corrected** |
| [CODEX-08](#codex-08) a backup passes although an upload is not what its checksum says | defect, and a word that promised too much | **corrected** for uploads; files in workspaces have no checksum |
| [CODEX-09](#codex-09) an interrupted upgrade uses a damaged recovery point again | defect | **corrected** |
| [CODEX-10](#codex-10) a restore begins the daily counters again | defect | **corrected** |
| [CLAUDE-077](#claude-077) undoing a restore brings a newer schema back, and `rollback` recommends it | defect, and a documentation defect | **corrected** |
| [CLAUDE-078](#claude-078) imported and renamed backups vanish | defect | **corrected** |
| [CLAUDE-080](#claude-080) the documented decryption leaves a readable copy | documentation defect; the means to do better were missing | **corrected**; what a tool writes elsewhere stays the owner's matter |
| [CLAUDE-081](#claude-081) the guide for upgrades ends at RC7 | documentation defect | **corrected** |
| [CODEX-27](#codex-27) SQLite connections in tests are not closed | test defect | **corrected** |

## CODEX-05

**Before.** Restore, choose offline mode, spend $0.50, undo: the mode is normal again and $0.50 is gone from the record. Providers that were switched off, lower budgets, stricter confidentiality and locked accounts went the same way, and the sessions of the earlier data were valid again.
**Cause.** `undo_restore` only exchanged directories. What a restore carries over was not applied in the other direction.
**Now.** Both use the same rule, in one transaction of the coming database, before anything moves ([PRIVACY_AND_SPENDING.md](PRIVACY_AND_SPENDING.md)). If the coming database cannot be written, the undoing is refused.
**Shown by.** `recovery_drill.py undo` of the review: `invariant` false → true. Tests in `test_rc10d2b_policy.py`; processes ended before every step of an undo; drills E, I, J.

## CODEX-08

**Before.** One changed byte in an upload, same length: `backup create` and `verify` said `ok`. The manifest had the checksum of the damaged file, so everything agreed.
**Cause.** Only name and size were compared with the database.
**Now.** SHA-256 of every upload against the record made at the upload, when a backup is made, in every check, in `restore`, in `verify --trial-restore`, and on the data itself before an upgrade. Such a backup is `degraded`/`incomplete`, in the command line, the interface, the page and
`preflight`, and old archives are recognised too. Six properties are told apart ([INTEGRITY_AND_GUARANTEES.md](INTEGRITY_AND_GUARANTEES.md)).
**A fixture was wrong:** `fill()` in `test_rc7_data_safety.py` wrote `'x'` as checksum. It writes the real one now.
**Stays.** Files in workspaces and originals of patches have no checksum in the database. A checksum is no signature.
**Shown by.** `test_rc10d2b_integrity.py`; drill A and F.

## CODEX-09

**Before.** An upgrade is killed after its backup, the backup is cut off, the upgrade is repeated: it takes the damaged file as its way back and migrates.
**Cause.** `_recovery_point` asked only whether the file exists.
**Now.** Checksum, complete check, schema and place are asked again at each attempt. If anything is wrong, a new recovery point is made before the first migration, and the old file stays.
**Shown by.** `recovery_drill.py migration`: `retry_backup_valid` false → true, `reused_damaged_file` true → false. `test_rc10d2b_upgrade.py`, drills D and G.

## CODEX-10

**Before.** A limit of one request a day, used up; restore; one more is possible, for providers and for search services.
**Cause.** `provider_usage` and `research_usage` were not carried over.
**Now.** For each day the greater count of both. Repeating it changes nothing.
**Shown by.** `recovery_drill.py counters`: after the restore `[0, 0]` → `[1, 1]`. Tests, drill I.

## CLAUDE-077

**Before.** After a rollback with a changed schema, `undo-restore` put the newer database under the older version, which then did not start; the trial did not mention it, and the output of the rollback recommended exactly this.
**Now.** The schema of what would come back is compared, migration by migration, before the application is stopped. The refusal says which version can use it. After a restore that leaves such data aside, the output says that this version has no way back to it.
**Related, found here.** `rollback` stopped the application first and looked for a usable backup afterwards; a damaged one left the installation standing. Now it looks first, and starts the present version again if the restore fails.
**Stays.** RC9 and older exchange it all the same when *they* run `undo-restore`.
**Shown by.** `recovery_defects.py` of the review: DEFECT → PASS. Tests in `test_rc10d2b_upgrade.py` and `test_rc10d2b_airagctl.py`, drills K and L.

## CLAUDE-078

**Before.** "imported and verified: from-old-laptop.tar.gz", then the list said "no backups" and `preflight` "there is no backup yet"; `prune` never mentioned it.
**Cause.** Only names of the application's own pattern were listed.
**Now.** Every archive in `backups/` that begins like one is listed, with kind `imported`, its date from the archive, and the result of its check. It counts for the reminder once it was checked. `prune` never takes it along; `prune N --imported` does, on request. What only looks like an
archive is named apart and never deleted.
**Related, found here.** A damaged archive counted as one of the newest N that `prune` keeps, so the only good one could be deleted; now it does not. A check was remembered by name and held for another file with the same name; now it belongs to size and time.
**Shown by.** `recovery_defects.py`: DEFECT → PASS; `test_rc10d2b_integrity.py`.

## CLAUDE-080

**Before.** `age -d -o backup.tar.gz` leaves a file that everybody on the machine can read, and nothing said to remove it. The same for the original after encrypting.
**Now.** `export-backup NAME -` and `import-backup -` work through a pipe, so no readable file is needed on either side. The guide shows that way first, the way with files with `umask 077` and the removal, and a table of every place where data lies readable and until when.
**Related, found here.** An unpacked copy of the whole database stayed for up to 24 hours when a check was killed, or when it was stopped by a signal (`docker stop`, a closed terminal). It goes at once with a signal, and at the next start after a sudden
end. `NAME.part` of an interrupted export goes too. `backups/` has mode 0700.
**Stays.** `age` and `gpg` were not run here. `rm` does not overwrite.
**Shown by.** `test_rc10d2b_confidentiality.py`: success, failure, signals, `kill -9`, and the permissions of every temporary copy.

## CLAUDE-081

**Now.** [UPGRADE_AND_ROLLBACK.md](../rc7/UPGRADE_AND_ROLLBACK.md) has the schema of every version up to RC10D.2B, which upgrades change it, what a rollback does in each case, incomplete backups, and the messages. The schema numbers are those of the migrations in the repository.

## CODEX-27

**Cause.** `with sqlite3.connect(…)` ends the transaction and not the connection. Two places: `test_rc9_late_review.py:143` and, not named by the review, `fixtures/rc5_data/make.py:48`.
**Now.** `contextlib.closing`. A test reads the source of all tests and finds such places.
**Shown by.** Python 3.13 with `-W always::ResourceWarning`: 2 warnings "unclosed database" before, none now, 129 tests passed both times.

## Found on the way, in the same paths

| What | State |
|---|---|
| A provider or search service that was deleted after the backup came back switched on | comes back switched off |
| Consent to send all documents to an embedding model came back | does not |
| A backup of RC8 has no record of costs; a restore over used data counted from zero, with a remark only | nothing leaves the own network until somebody has confirmed it |
| Restored on another machine, a provider that costs money was asked at once, with budgets as of the backup | the same |
| A clock that was set back gives a new allowance for the day | noticed at a restore |
| A file that cannot be read (bad sector) ended a backup with an error that did not name it | named |
| An upgrade whose recovery point would be incomplete went ahead with a remark in the log | refused before anything is stopped, unless accepted |
| `rollback` by image only would have made an older version forget that a reconciliation is owed (an effect of this batch itself) | refused while it is owed |

## The review of RC10D.2B itself

An independent review of `5eb0230` found three mistakes in this batch. All three were confirmed through the real commands and the page before anything was changed, and are **corrected**. "Before" in this section is `5eb0230`.

### R1: `prune` could delete the last complete backup (P1)

**Cause.** `_to_keep` stopped when the kept ones *together* had every file that the newest lacks. The oldest backup complete, the middle one without B, the newest without A: with "keep 1" and "keep 2" the complete one was to be deleted, although neither of the others brings back an installation. On a full disk an archive of an older version that says "none missing" was
taken for complete, although it says nothing about damaged files.
**Now.** Of each kind the newest backup that is undamaged, lacks nothing and can be used by this version stays (`kept_as_last_complete`); in addition, as before, the newest one for each file that the newest lacks. Each archive that is relied on is read then and there, database included. An archive of this version can also be judged on a full disk, because what was missing is
written in it. If an older one would have to be unpacked and there is no room, nothing is deleted. Imported or renamed backups without the files of projects do not replace one that has them. If none is complete, at least the newest usable one stays.
**The same way everywhere.** The command, `--dry-run`, `./airagctl prune` and the daily timer (`deploy/systemd/airag-backup.service`) use one function. There is no other place that deletes backups.
**Does not grow without end.** When a complete backup is among those kept, nothing else stays longer than before.
**Shown by.** `test_rc10d2b_review.py`, first part: one to five incomplete ones in a row with different and overlapping files, damaged ones between them, each of the four kinds, archives in the format of older versions, a newer schema, a full disk; dry run and real run compared each time.

### R2: a clock that is one day behind opened the allowance again (P2)

**Cause.** `clock_is_behind` asked for days after *tomorrow*. The test of it said "tomorrow" and used the day after. **Worse, found while confirming it:** also where it was noticed, the limits themselves asked only for the count of *today*, so after `reconcile`, and without any restore, the allowance was open again.
**Now.** A day after today (UTC) is enough. The record of costs is asked too, and the greatest time in it is the basis when costs are carried over, so a clock that runs ahead does not leave them behind. The limits per day of providers and research services count what lies on days to come as used today. Budgets did that already. `reconcile` adds only the
difference, and says what lies ahead. `preflight` and the page warn.
**Does not stay for ever.** Once those days have passed they count on their own day only. The next day brings a new allowance, as it should.
**Stays.** A clock that runs *ahead* gives a new allowance each "day"; nothing in the machine can know better. The warning comes when it is set right.
**Shown by.** Second part: yesterday, today, tomorrow, two and forty days; seconds before and after midnight; the end of a month; restore, undo, restore again, reconcile; renewal on the next day.

### R3: the result of an old check was shown for changed content (P2)

**Cause.** A result was bound to size and time of modification, and both can stay the same when the content changes. `list` and the page said `good`, the reminder was satisfied. Restore and upgrade were not affected: they read the archive.
**Now.** A result also has the number of the file and the time at which its entry on the disk was last changed (`ctime`), taken *before* the check reads, so a file that is exchanged during its check gets no result. If anything differs, the list and the page say "changed since its check", the earlier result is only in `earlier_check`, the file does not count for the
reminder, and health warns. Results of older versions lack this and count as not checked. What was found is called what was found *then*. `export-backup` reads the archive first, which it did not before.
**No hashing for the page.** The list and the page open no archive: [PERFORMANCE.md](PERFORMANCE.md#many-backups).
**Stays.** A disk that changes content silently changes no time. So the page can show `good when it was checked` for a file that is damaged now. Whoever can write as root to the disk or set the clock can forge it. Therefore everything that relies on a backup reads it.
**Shown by.** Third part: changed in place, replaced, damaged during the check, records of older versions, a backup at another path, and each way in which it is shown; in the browser `recovery_walk.cjs`.

### Decisions of the owner that came with it

* Passwords: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md).
* `--accept-incomplete-backup` stays, is never set by itself (neither by the server nor by `airagctl`), and names after the upgrade once more, and in the log, what cannot be brought back.
* Encrypted second copy outside the machine: [../rc7/BACKUP_AND_RECOVERY.md](../rc7/BACKUP_AND_RECOVERY.md#the-second-copy-on-another-disk).
