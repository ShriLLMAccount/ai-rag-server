# Backup and restore

Owner: platform
Tool: `stowctl` on bank-01

## What is backed up

| Data | Method | Schedule (UTC) | Kept on site | Kept off site |
|---|---|---|---|---|
| harrowdb | full | daily at 01:15 | 35 days | 13 months (first of each month) |
| harrowdb | incremental | every 4 hours, counted from the full backup | 9 days | no |
| lanternq | snapshot of the queue directory | every 6 hours | 3 days | no |
| tidemark reports | file copy | daily at 04:30 | 35 days | yes, all of them |
| configuration repository | mirror | on every push | forever | yes |

A full backup of harrowdb is currently about 212 GiB. It grows by roughly 4 GiB a month.

Pellcache is deliberately left out. Everything in it is derived, and after a cold start it refills from harrowdb in roughly
9 minutes. The tables are slow during that time but not wrong.

Also not covered: the tidewell spool (short-lived), developer laptops (your own responsibility) and mooringwatch
dashboards (they are in the configuration repository).

## Logs

| Log | Kept |
|---|---|
| system journal, all hosts | 14 days |
| quillgate access logs | 30 days |
| `tfctl` audit trail | 2 years |

## Off-site copies

Off-site copies go to a storage unit we rent in Skerrow. They are encrypted on bank-01 before they leave the building. The
passphrase exists on paper only, in two sealed envelopes: one in the office safe, one with the company's solicitor. If an
envelope has been opened, change the passphrase and re-seal both.

Never test an off-site restore with the only copy of the envelope in the room.

## Targets

- We may lose at most 4 hours of database changes.
- The database must be usable again within 5 hours of the decision to restore.

## Restoring harrowdb

1. Announce it in *tide-ops* and stop everything that writes: `tfctl stop tidemark tidewell-replay quillgate-admin`.
2. Pick the restore point: `stowctl list harrowdb --last 3d`.
3. Restore to an empty directory. Never restore over the old one:
   ```
   stowctl restore harrowdb --at "<time>" --into /srv/harrow-new
   ```
4. Compare the row counts with the report that `stowctl` prints at the end. A difference in `ops_probe` is normal.
5. Swap the directories, start harrowdb, run `tfctl db smoke`.
6. Start the writers again.
7. Rebuild the replica. Until that is done a failover is not possible.

A partial restore of a single table is possible with `--table`, but foreign keys are not checked. Ask someone from platform
first.

## Restoring reports

Copy them back with `stowctl restore tidemark-reports`. File times are preserved, which matters because the clean-up job
looks at them.

## Drills

We practise a full restore on a spare machine once a quarter. The most recent drill, on 19 June 2025, took 2 h 47 min from
the first command to a passing smoke test. The one before it, in March, was abandoned when the spare machine ran out of
disk; it has been given a bigger one since.

Things we learned from the drills:

- Start with the newest full backup, not with "the one that surely works".
- The restore is limited by the disks, not by the network. Running two restores in parallel makes both slower.
- Write down the exact restore point before typing it. Twice it has been typed in local time.

## If a backup fails

`stowctl` retries on its own twice. After that `BackupMissed` pages as a tier 2 alert. One missed incremental is not an
emergency. A missed full backup has to be repeated the same day: `stowctl run harrowdb --full`.
