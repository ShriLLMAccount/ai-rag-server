# What a backup proves, and what it does not

The rules that hold since RC10D.2B, for whoever works on the code. For operators: [../rc7/BACKUP_AND_RECOVERY.md](../rc7/BACKUP_AND_RECOVERY.md).

## Six properties

"The backup is fine" can mean six different things. RC10D.2A had one word for all of them (`ok`).

| | Property | Where it is checked | If it does not hold |
|---|---|---|---|
| 1 | The archive can be read to its end | every check, `verify_backup` | `BackupError`; condition `damaged` |
| 2 | Every file is what the manifest says: names, sizes, SHA-256, nothing more and nothing less | every check | the same |
| 3 | The database is sound (`PRAGMA integrity_check`) | every check | the same |
| 4 | Every upload is what was uploaded: its content has the SHA-256 that the database has had of it since then | when a backup is made, in every check, and before an upgrade on the data itself | `state: degraded`, `damaged: N`, named in `problems`; condition `incomplete` |
| 5 | Every upload and every workspace that the database knows is there | the same | `state: degraded`, `missing: N`; condition `incomplete` |
| 6 | An installation comes out of it | `verify --trial-restore`: restored, migrated, database and full-text index checked, every upload compared, thrown away | `BackupError`, or `uploads_not_as_recorded` |

And one that belongs to the reader, not to the archive: **this version can use it** (`restorable_here`, `why_not`). Every migration is compared, not only the highest number.

Where it is shown: `airag backup create`, `verify`, `list`; `./airagctl backup`, `verify`, `backups`; `GET /api/admin/overview` (`backups.files[].condition`, `.check`, `last_result.state`); Admin → Status; `airag preflight`.

## Decisions

* **A damaged upload does not stop a backup.** Everything else would stay without a backup until a person has dealt with one file. The backup is made, is called incomplete, and names the file.
* **A file that cannot be read stops it** (a bad sector, for example). Its content is unknown, and the disk may be failing. The message names the file; what was there before stays.
* **Nothing damaged is deleted, repaired or replaced** by the application: no upload, no backup, no recovery point.
* **A manifest is not believed if it knows less than can be seen.** The check counts what is missing itself. If the manifest says more, that counts.
* **A result belongs to one file, and to the past.** It is stored with size, time of modification, time of the last change of the entry (`ctime`) and the number of the file, as they were before the check began to read, and is void if one of them differs. It is shown as what was found then.
* **Nobody relies on a stored result.** Restore, trial, upgrade, `prune` and `export-backup` read the archive. The list, the page and the reminder open none.
* **Missing originals of a patch** make a remark, not an incomplete backup: no work is lost, only an "undo".

## What this does not prove

* **That no byte of the file is another one.** What is compared is what comes out of it. A few bytes can differ without any effect (the time in the head of the file, for example); then the check says `ok`, and that is right.
* **That a backup that was good is good now.** A disk can damage it without changing any time. Only reading it says so: `./airagctl verify NAME`.
* **Who wrote an archive.** Checksums are in the archive; whoever changes one changes the other. There is no signature. Restore only what you have made.
* **That a file in a workspace is right.** The database has no checksum of it. Git has its own (`git fsck`).
* **That the search finds what it should.** The structure of the index is checked, not its quality.
* **That an old archive was whole when it was made**, if it is from a version before RC10D.2B: it is found out now, when it is checked.
