# Backup and recovery

## In short

```bash
./airagctl backup                          # while the application runs; checked at once
./airagctl export-backup NAME /mnt/usb/    # and away from this disk
./airagctl restore NAME                    # or a file; the present data is moved aside, not deleted
./airagctl undo-restore                    # and back again
```

A backup on the same disk does not survive that disk. Copy it to another machine, and try a restore there once.

## What is in a backup

| In the archive | Not in the archive, and why |
|---|---|
| Database: accounts with password hashes, projects, conversations, documents, search index, runs of the agent, patches, approvals, audit log, provider entries | **Sessions, worker tokens, enrolments**: they belong to one installation. They are also gone from the free pages of the copied database |
| Uploaded files | **`.env`, `configuration/`**: keys, addresses, limits of this machine. The archive has the names of the variables that hold keys, and a few harmless settings that differed from the defaults, such as the log level; `./airagctl verify NAME` shows them |
| Workspaces with their Git repositories, links, empty directories, times and execute permission | Logs, temporary files, other backups, data from before earlier restores |
| Saved originals of patches | Images and the program itself: the archive names the version (`app_version`), not the commit. Write the commit down (`git rev-parse HEAD`) |

`./airagctl backup --no-workspaces` leaves the workspaces out, for example when they are clones that exist elsewhere. Such an archive is called `airag-backup-without-workspaces-…`, does not count as a backup
for the reminder on the page, and a restore of it leaves the present workspaces where they are.

If a workspace or an upload that the database knows is missing on the disk, the backup is made all the same, says so, and is marked. `prune` keeps the newest backup that has everything.

Everything that can be made again: the search index (`airag reindex`; it is in the archive all the same, because making it again costs time and, with an embedding provider, money), images, logs, `tmp/`.

**The archive is confidential.** It contains everything that you typed and uploaded, and its permission is 0600. It contains no keys of providers, unless somebody wrote one into a chat or a file.

## Keep these yourself

1. `.env` and the TOML files that you made in `configuration/`, in a password manager or on an encrypted disk.
2. The address and commit of the repository, and with changes of your own a copy of the checkout.
3. Where provider keys can be made again. After a move to another machine that you do not trust fully, make new ones.

## Encryption

The application does not encrypt archives. Use a tool that was made for it, before an archive leaves the machine:

```bash
age -p -o backup.tar.gz.age backup.tar.gz          # with a passphrase; decrypt with: age -d
gpg --symmetric --cipher-algo AES256 backup.tar.gz # the same with GnuPG
```

Decrypt and restore it once as a test. Without the passphrase there is no way back.

## How a backup is made

1. The disk needs room for a copy of the database; otherwise the backup stops before it writes. If the disk becomes full later, the backup stops and removes what it wrote.
2. SQLite makes a copy of the database of one point in time (`VACUUM INTO`), while the application works on.
3. Files are read and hashed. If a file changes meanwhile, it is tried again; what still changed after two minutes is named in the archive and in the output.
   The database is added last. Its search index keeps only passages of exactly the file contents that are in the archive (without workspaces: that are on the disk).
4. The archive is written as `….partial`, flushed to the disk, read again completely (every SHA-256, the integrity of the database, every upload that the database knows), and only then gets its name.

A backup that is killed leaves nothing that looks like one; the next start removes the rest. Two backups cannot run at the same time.

**How much disk?** Every backup is complete; nothing is shared between them. `backups × size of one archive` for the backups, once the size of the data for a restore, and as much again while the former data is still
beside it. Text and code shrink to about a quarter, PDF files and pictures hardly at all: look at the size of the first one. `./airagctl prune 7` deletes all but the newest seven; those that upgrades made
(`airag-before-upgrade-…`) are only deleted by `./airagctl prune 1 --before-upgrade`.

## How a restore works

1. The archive is checked completely and unpacked beside the present data, which needs that much free disk. **Nothing has changed until here**, and most failures end here: a damaged or cut-off archive, one from a newer version, one with unsafe names, a full disk. A file from outside is first copied to the other backups, checked, and gets another name if there is a different backup with the same one.
2. What will be renamed is written down and flushed. Then the present data moves into `pre-restore-<time>/`, and the restored takes its place.
3. If that is interrupted, the next start of the application finishes it. The application does not start on half a restore.

The first start after a restore:

* Everybody signs in again. Workers are enrolled again.
* **Accounts are those of the backup.** Somebody whom you removed or locked out since then can sign in again, an old password is valid again, and a provider that you switched off, or allowed less, is as before. The restore
  names every such account and provider that it can compare; on a new machine there is nothing to compare, so look at Admin → Users and Admin → Providers.
  Since 0.1.0rc9 it also names looser cost rules, budgets and limits, and search services that would be switched on again.
* **Two things do not go back in time** (since 0.1.0rc9): offline mode, if it is stricter now than in the backup, and the record of what requests to cloud providers have cost, without which a budget would
  begin again at zero. A backup from a version before 0.1.0rc9 has no such record; the restore says how many requests count in no budget any more.
* Runs, reviews and jobs that were unfinished are paused or ended. A command that was approved but had not finished is asked for again: the approval was given for the past. No question and no text is sent to a provider by itself. The usual health check does ask every enabled provider whether it is there; if that is not wanted, start without network.
* The page Admin → Status shows what waits for you.

When all is well, `./airagctl cleanup --previous-data` removes the data that was moved aside. Until then it needs its space, and `./airagctl undo-restore` exchanges it with the present data as often as you like.
That is one step too: an interruption leaves the one or the other, never a mixture. Do not move the files by hand; the database and the files belong together.

### An interrupted restore that does not finish by itself

If the start says that `.restore-journal.json` cannot be read, the disk has lost what was written to it. Nothing is deleted in that case. In the data directory are then: the former data in `pre-restore-<time>/` (or still in its
place), and the restored data in `.restore-…/` (or already in its place). Stop the application, copy the whole directory somewhere safe, move `.restore-journal.json` away, and restore the archive again into a **new, empty** data
directory; set `AIRAG_HOST_DATA_DIR` to it.

## When something is broken

| Situation | Way |
|---|---|
| One file is needed back | `./airagctl unpack NAME DIR` puts the backup into an empty directory that belongs to the user of the application; the running installation is not touched. The files of a project are in `DIR/workspaces/<id>/`; the id is in the address of the project's page. Without Docker: `airag backup restore ARCHIVE --target-dir DIR` |
| "database disk image is malformed" | Stop, `./airagctl restore` of the newest good backup. The damaged database is kept in `pre-restore-<time>/`; `sqlite3 airag.db .recover` may get more out of it |
| The machine is gone, a backup is elsewhere | New machine: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md), second checklist, from "On the new machine". Without the old `.env`: `init` makes a new one; provider keys have to be entered again, everything else comes with the backup |
| The machine is dead, its disk can be read | Copy the whole data directory, with `airag.db-wal` and `airag.db-shm`, as root to the new machine (`cp -a`), `chown -R` it to the new user, and start the same or a newer version on it. It is a complete installation, also after a sudden end. Make a backup at once. The copy keeps sessions and worker tokens, so use it only instead of the old machine, not beside it |
| A restore was the wrong idea | `./airagctl undo-restore` |
| The newest backup is damaged | `verify` names the file. Take the one before |
| The restore says that the server uses the data | Stop it. `airagctl restore` does that itself |

## Limits, said plainly

* **What happened after the last backup is lost** if the disk dies. There is no replication. How often you make backups decides how much that is.
* **A backup keeps what it had on its day.** What you delete later is still in it, nothing deletes it because of that, and restoring it brings back what was deleted since. A **new** backup does not take along what was deleted before
  it: neither remains in the search index, nor workspaces that no project leads to. The latter are named as "not kept"; `./airagctl cleanup --dry-run` says more. How deleted text also leaves the live files of an existing installation:
  [../rc10d2a/OWNERSHIP_AND_DELETION.md](../rc10d2a/OWNERSHIP_AND_DELETION.md#an-existing-installation).
* **Checksums find damage, not forgery.** Someone who can change an archive can also change its checksums. Restore only archives that you made yourself; an archive decides who is an administrator.
* A backup of files that somebody edits at that moment, outside the application, can hold one file from before and one from after the change. The database is always from one moment, and its search index fits the files in the archive.
* Owners, access control lists, hard links, device files and sockets in workspaces are not kept. Restored files belong to the user of the application.
* An archive of a newer version is refused by an older one. The other way round works: see [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md).
* RC6 can read archives of RC7, but it does not restore empty directories and links, which breaks some Git repositories. Return with `./airagctl rollback` instead.
* Links inside a workspace are kept only if they end inside the same workspace. The archive names the others.
