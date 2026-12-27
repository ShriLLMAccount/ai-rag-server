# Backup and recovery

## In short

```bash
./airagctl backup                          # while the application runs; checked at once
./airagctl export-backup NAME /mnt/usb/    # and away from this disk
./airagctl restore NAME                    # or a file; the present data is moved aside, not deleted
```

A backup on the same disk does not survive that disk. Copy it to another machine, and try a restore there once.

## What is in a backup

| In the archive | Not in the archive, and why |
|---|---|
| Database: accounts with password hashes, projects, conversations, documents, search index, runs of the agent, patches, approvals, audit log, provider entries | **Sessions, worker tokens, enrolments**: they belong to one installation. They are also gone from the free pages of the copied database |
| Uploaded files | **`.env`, `configuration/`**: keys, addresses, limits of this machine. The archive lists the *names* of the settings and keys that were in use, never values |
| Workspaces with their Git repositories, links, empty directories, times and execute permission | Logs, temporary files, other backups, data from before earlier restores |
| Saved originals of patches | Images: they are built from the commit that the archive names |

`./airagctl backup --no-workspaces` leaves the workspaces out, for example when they are clones that exist elsewhere.

Everything that can be made again: the search index (`airag reindex`; it is in the archive all the same, because making it again costs time and, with an embedding provider, money), images, logs, `tmp/`.

**The archive is confidential.** It contains everything that you typed and uploaded, and its permission is 0600. It contains no keys of providers, unless somebody wrote one into a chat or a file.

## Keep these yourself

1. `.env` and `configuration/*.local.toml`, in a password manager or on an encrypted disk.
2. The address and commit of the repository.
3. Where provider keys can be made again. After a move to another machine that you do not trust fully, make new ones.

## Encryption

The application does not encrypt archives. Use a tool that was made for it, before an archive leaves the machine:

```bash
age -p -o backup.tar.gz.age backup.tar.gz          # with a passphrase; decrypt with: age -d
gpg --symmetric --cipher-algo AES256 backup.tar.gz # the same with GnuPG
```

Decrypt and restore it once as a test. Without the passphrase there is no way back.

## How a backup is made

1. The disk needs room for a copy of the database and for the archive; otherwise the backup stops before it writes.
2. SQLite makes a copy of the database of one point in time (`VACUUM INTO`), while the application works on.
3. Files are read and hashed. If a file changes meanwhile, it is tried again; what still changed after two minutes is named in the archive and in the output.
4. The archive is written under another name, flushed to the disk, read again completely (every SHA-256, the integrity of the database, every upload that the database knows), and only then renamed.

A backup that is killed leaves nothing that looks like one; the next start removes the rest. Two backups cannot run at the same time.

`./airagctl prune 14` deletes all but the newest 14, and never the backups that upgrades made (`airag-before-upgrade-…`).

## How a restore works

1. The archive is checked completely and unpacked beside the present data, which needs that much free disk. **Nothing has changed until here**, and most failures end here: a damaged or cut-off archive, one from a newer version, one with unsafe names, a full disk.
2. What will be renamed is written down and flushed. Then the present data moves into `pre-restore-<time>/`, and the restored takes its place.
3. If that is interrupted, the next start of the application finishes it. The application does not start on half a restore.

The first start after a restore:

* Everybody signs in again. Workers are enrolled again.
* Runs, reviews and jobs that were unfinished are paused or ended. A command that was approved but had not finished is asked for again: the approval was given for the past. Nothing is sent to a provider by itself.
* The page Admin → Status shows what waits for you.

When all is well, `./airagctl cleanup --previous-data` removes the data that was moved aside. Until then it needs its space.

### An interrupted restore that does not finish by itself

If the start says that `.restore-journal.json` cannot be read, the disk has lost what was written to it. Nothing is deleted in that case. In the data directory are then: the former data in `pre-restore-<time>/` (or still in its
place), and the restored data in `.airag-restore-…/` (or already in its place). Stop the application, copy the whole directory somewhere safe, move `.restore-journal.json` away, and restore the archive again into a **new, empty** data
directory; set `AIRAG_HOST_DATA_DIR` to it.

## When something is broken

| Situation | Way |
|---|---|
| A file was deleted in the application | Restore into a second, empty directory and look there: `airag --config … backup restore ARCHIVE --target-dir /some/empty/dir`. The running installation is not touched |
| "database disk image is malformed" | Stop, `./airagctl restore` of the newest good backup. The damaged database is kept in `pre-restore-<time>/`; `sqlite3 airag.db .recover` may get more out of it |
| The machine is gone | New machine: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md), second checklist |
| A restore was the wrong idea | Stop. The former data is in `pre-restore-<time>/`; move its content back while the application is stopped, or restore a backup from before |
| The newest backup is damaged | `verify` names the file. Take the one before |
| The restore says that the server uses the data | Stop it. `airagctl restore` does that itself |

## Limits, said plainly

* **What happened after the last backup is lost** if the disk dies. There is no replication. How often you make backups decides how much that is.
* **Checksums find damage, not forgery.** Someone who can change an archive can also change its checksums. Restore only archives that you made yourself; an archive decides who is an administrator.
* A backup of files that somebody edits at that moment, outside the application, can hold one file from before and one from after the change. The database is always from one moment.
* Owners, access control lists, hard links, device files and sockets in workspaces are not kept. Restored files belong to the user of the application.
* An archive of a newer version is refused by an older one. The other way round works: see [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md).
* RC6 can read archives of RC7, but it then does not restore empty directories and links, which can break Git repositories. Return with `./airagctl rollback` instead.
