# Restore, undo, upgrade and the way back

## What happens in which case

| Operation | Checked before anything stops or moves | If interrupted |
|---|---|---|
| `restore` | archive complete and undamaged, schema known migration by migration, room on the disk, names safe | before the journal: the present data is untouched. After it: the next start finishes it |
| `undo-restore` | the schema of what would come back, its database | the same |
| `upgrade` | the trial on a copy, the configuration, and since RC10D.2B whether the backup would be complete | the old data, and the next attempt goes on; or the new one |
| `rollback` with the same schema | the schema, with the version that runs | only the image is exchanged |
| `rollback` with another schema | since RC10D.2B: an undamaged recovery point with the schema that the older version needs exists | as `restore` |
| A failed upgrade goes back by itself | the recovery point was verified when it was made, and it is checked again by the restore | as `restore` |

## The recovery point of an upgrade

`airag-before-upgrade-…` is made and verified while the application stands still. Attempts on unchanged data share one. Before RC10D.2B it was enough that the file existed. Now it is used again only if

1. it lies in `backups/` and is a file, not a link,
2. its SHA-256 is the one that was written down,
3. it passes the complete check, and
4. it has the schema of the data and includes the workspaces.

Otherwise a new one is made before the first migration, the old file stays, and its failed check is noted. If there is no room for the check or for a new one, the upgrade stops and the data is as it was.

**Incomplete data:** if an upload or a workspace is missing or damaged, the recovery point lacks it too. Then only `--accept-incomplete-backup` starts a migration; the command, its result and the log name then what cannot be brought back. Nothing sets it by itself. A server that finds older data stops with the same message and decides nothing.

## Undoing a restore

* Refused, with exit code 1 and before `airagctl` stops the application, if what would come back has a newer schema, another migration, no database, or a damaged one. `--force` only helps for a database that is damaged and can still be read.
* The earlier data learns first what was decided and used since: [PRIVACY_AND_SPENDING.md](PRIVACY_AND_SPENDING.md).
* Who can sign in with which password: [../rc10d3a/SIGN_IN_AFTER_RECOVERY.md](../rc10d3a/SIGN_IN_AFTER_RECOVERY.md).
* All sessions, worker tokens and enrolments end, and unfinished runs wait, as after a restore.
* Any number of times in both directions.

## Compatibility

Measured with real archives and data of each version; *CI*: with container images on x86-64 and ARM64.

| Data or archive of | Schema | Restore with this version | Upgrade to this version | Way back | Evidence |
|---|---|---|---|---|---|
| RC5 | 6 | yes, migrated at the next start | yes | recovery point, schema 6 | drill K, `upgrade_drill.py` (CI) |
| RC6, RC7 | 7 | yes | yes | recovery point, schema 7 | `migration_drill.py` (CI) |
| RC8 | 9 | yes; waits for a reconciliation if it has used providers outside, because RC8 recorded no costs | yes | recovery point, schema 9 | drill K, `migration_drill.py` (CI), review of RC10B |
| RC9, RC10D.1, RC10D.2A | 18 | yes | no migration | the image only | [DRILLS.md](DRILLS.md) |
| a newer schema | > 18 | refused, nothing is changed | refused | – | drill L |
| another migration with a known number | – | refused | refused | – | tests |

| An archive of this version | |
|---|---|
| read by RC9, RC10D.1, RC10D.2A | yes. The new fields of the manifest (`damaged`, `lacking`, `minor` 2) are ignored there |
| read by RC8 and older | refused there, because the schema is newer |

**What an older version does not know.** `recovery_hold` and `recovery_base` are rows in `settings` that it ignores: read by RC9, RC10D.1 or RC10D.2A, data that waits for a reconciliation is in the normal mode at once. So `./airagctl rollback` is refused as long as
the data waits, unless offline mode was chosen, which these versions respect. Who starts an older version on such data by hand has to think of it.

## Database

**No migration; the schema stays 18.** Two optional rows in `settings`: `recovery_hold` (why nothing leaves the own network) and `recovery_base` (what a restored database had instead, for a later `undo-restore`, at most five). `ops/state.json` has more fields for each
check and for the recovery point. Without these fields the values of older versions are read as "not known".
