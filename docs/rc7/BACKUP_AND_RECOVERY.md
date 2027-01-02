# Backup and recovery

## In short

```bash
./airagctl backup                          # while the application runs; checked at once
./airagctl export-backup NAME /mnt/usb/    # and away from this disk
./airagctl restore NAME                    # or a file; the present data is moved aside, not deleted
./airagctl undo-restore                    # and back again
./airagctl reconcile                       # after a restore on another machine: say what was used in the meantime
```

A backup on the same disk does not survive that disk. Copy it to another machine, and try a restore there once.

## What is in a backup

| In the archive | Not in the archive, and why |
|---|---|
| Database: accounts with password hashes, projects, conversations, documents, search index, runs of the agent, patches, approvals, audit log, provider entries | **Sessions, worker tokens, enrolments**: they belong to one installation. They are also gone from the free pages of the copied database |
| Uploaded files | **`.env`, `configuration/`**: keys, addresses, limits of this machine. The archive has the names of the variables that hold keys, and a few harmless settings that differed from the defaults, such as the log level; `./airagctl verify NAME` shows them |
| Workspaces with their Git repositories, links, empty directories, times and execute permission | Logs, temporary files, other backups, data from before earlier restores, test copies of the coding agent (made anew before every use) |
| Saved originals of patches | Images and the program itself: the archive names the version (`app_version`), not the commit. Write the commit down (`git rev-parse HEAD`) |

`./airagctl backup --no-workspaces` leaves the workspaces out, for example when they are clones that exist elsewhere. Such an archive is called `airag-backup-without-workspaces-…`, does not count as a backup
for the reminder on the page, and a restore of it leaves the present workspaces where they are.

If a workspace or an upload that the database knows is missing on the disk, or an upload is not what was uploaded any more, the backup is made all the same, says `INCOMPLETE`, and is marked, see
[below](#what-a-check-proves-and-what-not). `prune` keeps the newest complete backup in any case, and the newest ones that have what the newest one lacks.

Everything that can be made again: the search index (`airag reindex`; it is in the archive all the same, because making it again costs time and, with an embedding provider, money), images, logs, `tmp/`.

**The archive is confidential.** It contains everything that you typed and uploaded, and its permission is 0600. It contains no keys of providers, unless somebody wrote one into a chat or a file.

## Keep these yourself

1. `.env` and the TOML files that you made in `configuration/`, in a password manager or on an encrypted disk.
2. The address and commit of the repository, and with changes of your own a copy of the checkout.
3. Where provider keys can be made again. After a move to another machine that you do not trust fully, make new ones.

## The second copy, on another disk

What lies in `backups/` dies with the disk of the machine. The owner has decided that there is an encrypted copy outside the machine, and that what opens it is kept apart from it. **Which disk or place that is, is chosen before the application is put to use.** The intervals are a suggestion:

1. Once a week, and before every upgrade, one backup that is called `good` goes to a disk that is not in the machine, **encrypted** with a tool made for it (next section). `export-backup` reads the whole backup first and refuses a damaged one.
2. **What opens it is kept somewhere else than the copy**: the passphrase in a password manager that does not depend on this machine, or written down in another building. Not on the same disk, and not only in a backup.
3. Keep two disks and change them, so that one is never connected. Keep as many old copies as fit, at least two; the application does not count or delete them.
4. Every three months, and after each change of passphrase or disk: get one back, `verify NAME --trial-restore`, and write the day down. **A copy that was never read back is a hope.**
5. `.env` and `configuration/` go the same way, in a file of their own. They hold keys, so never without encryption.

Nothing of that is done by the application, nothing is sent anywhere, and no service is needed. A storage service would be one more place that has your data; encrypted before it leaves, it learns only size and time.

## Encryption

The application does not encrypt archives; that is optional and your decision. Use a tool that was made for it. The archive can go into it and come back without ever lying on a disk of the
other side in the clear (`-` is standard output and input; `age -p` and `gpg` ask for the passphrase):

```bash
./airagctl export-backup NAME - | age -p -o /mnt/usb/NAME.age
age -d /mnt/usb/NAME.age | ./airagctl import-backup -
```

```bash
./airagctl export-backup NAME - | gpg --symmetric --cipher-algo AES256 -o /mnt/usb/NAME.gpg
gpg --decrypt /mnt/usb/NAME.gpg | ./airagctl import-backup -
```

Import one and restore it once as a test, on another machine if you can. Without the passphrase there is no way back. `import-backup -` names it `imported-<time>.tar.gz`; `./airagctl backups` shows it.

**If you work with files instead, readable copies stay behind**, and nobody but you removes them: `age -o` and `gpg` leave the original where it was, `age -d -o FILE` and `gpg --decrypt -o FILE` make a readable file with the
usual permissions, mostly 0644. Then:

```bash
umask 077                                                # before, so that only you can read the new file
age -d -o /root/restore/NAME.tar.gz /mnt/usb/NAME.age
./airagctl restore /root/restore/NAME.tar.gz
rm /root/restore/NAME.tar.gz                             # the readable copy, and the original after encrypting
```

`rm` frees the space; it does not overwrite it. On an SSD, and on file systems that copy on write, no command can promise that. If that matters, decrypt only on an encrypted disk or in a RAM disk (`/dev/shm`), or not to a file at all.

### What lies readable on the machine

| What | Where | Until |
|---|---|---|
| The data itself and all backups | the data directory, `backups/` (0600, in a directory with 0700) | you delete them |
| Data from before a restore | `pre-restore-<time>/` (0700) | `./airagctl cleanup --previous-data` |
| A backup that was imported, also by `restore FILE` | `backups/` | `./airagctl prune N --imported`, or you delete it |
| The unpacked database while a backup is made, checked or restored | `tmp/`, `.restore-…/` (0700) | the end of the command, also if it fails or is stopped (Ctrl-C, `docker stop`, a closed terminal). After a sudden end (`kill -9`, power): the next start of the application, its hourly clean-up, or `./airagctl cleanup` |
| `NAME.part` of `export-backup` | where you copy it to (0600) | the end of the command, also if it is stopped. After a sudden end it stays; the next attempt names it |
| What `unpack`, `--target-dir` or a tool for encryption has written | where you said | you delete it |

## How a backup is made

1. The disk needs room for a copy of the database; otherwise the backup stops before it writes. If the disk becomes full later, the backup stops and removes what it wrote.
2. SQLite makes a copy of the database of one point in time (`VACUUM INTO`), while the application works on.
3. Files are read and hashed. If a file changes meanwhile, it is tried again; what still changed after two minutes is named in the archive and in the output.
   The database is added last. Its search index keeps only passages of exactly the file contents that are in the archive (without workspaces: that are on the disk).
4. Every upload that was read is compared with the SHA-256 that the database has of it since it was uploaded. If the disk has changed one meanwhile, the backup says so; if a file cannot be read, there is no backup, and the message names the file.
5. The archive is written as `….partial`, flushed to the disk, read again completely (every SHA-256, the integrity of the database, every upload that the database knows), and only then gets its name.

A backup that is killed leaves nothing that looks like one; the next start removes the rest. Two backups cannot run at the same time.

**How much disk?** Every backup is complete; nothing is shared between them. `backups × size of one archive` for the backups, once the size of the data for a restore, and as much again while the former data is still
beside it. Text and code shrink to about a quarter, PDF files and pictures hardly at all: look at the size of the first one. `./airagctl prune 7` deletes all but the newest seven; those that upgrades made
(`airag-before-upgrade-…`) are only deleted by `./airagctl prune 1 --before-upgrade`, and those that came from elsewhere or that somebody has renamed only by `./airagctl prune 1 --imported`. First with `--dry-run`: it names what would go.
A damaged archive that `prune` comes upon does not count as one that is kept and is not deleted; its name is under `damaged`. What is older than all that stays is deleted without a look. If the newest backup is damaged, nothing is deleted at all.

**What stays although it is older than asked for.** Of each kind (daily, without workspaces, before upgrades, imported or renamed) the newest backup that is complete and that this version can use, named under `kept_as_last_complete`. Two that lack different files do not replace it, also if they have
everything together, because neither of them brings back an installation. And the newest one for each file that the newest backup lacks. As soon as a new complete backup exists the old ones go as usual, so at most a few stay longer. `prune` reads each of these archives; what a check has found earlier is not
enough for it. If the disk is too full to look into an archive of a version before RC10D.2B, and that could be the only complete one, nothing is deleted: move an old one to another disk yourself.

## What a check proves, and what not

Six things are different, and a backup can have one without the other. `./airagctl verify NAME` says each of them under `properties`:

| Property | Question | If not |
|---|---|---|
| `readable` | Can the archive be read from the first to the last byte? | error, the backup is **damaged** |
| `matches_manifest` | Is every file what the archive says about itself (SHA-256, size, nothing more and nothing less)? | the same |
| `database` | Does the database pass the check of SQLite? | the same |
| `records_match_files` | Is every upload what was uploaded, by the SHA-256 in the database? | `state: degraded`; `damaged` counts them and `problems` names them |
| `complete` | Is every upload and every workspace there that the database knows? | `state: degraded`; `missing` counts them |
| `restorable_here` | Does this version know the schema of the database, migration by migration? | `why_not` says why; another version may |

That an installation really comes out is proved only by trying it: `./airagctl verify NAME --trial-restore` restores into a temporary directory, brings that to this version, looks at the database, the search index and every upload, and throws it away.
It needs room for everything in the archive.

**Degraded** (`incomplete` in the list and on the page Admin → Status) means: the archive is undamaged and holds everything that there was, but a file was missing or damaged on the disk already. It can be restored; what is missing stays missing. Look whether an older
backup has the file: `verify` names it, `unpack` gets it out. The application does not repair and does not delete such an upload.

Not compared is what the database has no checksum of: files in workspaces (Git has its own, `git fsck`) and the originals of patches. And a checksum is no signature, see [Limits](#limits-said-plainly).

`./airagctl backups` shows for each backup its kind, when it was made, and what its last check has found **at that time**: `good when it was checked`, `incomplete`, `damaged`, or `not checked`. That is history and no guarantee: a disk can damage a file without any trace. So restoring, upgrading, `prune` and `export-backup`
read an archive from beginning to end, whatever an earlier check has said. A result belongs to one file: if its size, its times or its place on the disk is another one, the list and the page say that it has changed since its check, and it does not count for the reminder; `verify` it. Also harmless things change that: `chown`, `chmod`, a hard link, a file that was
copied back. What an older version has checked is `not checked`, because it did not write down well enough which file it was. A backup with a foreign name
counts for the reminder about old backups after it was checked once; before that nobody knows what it is or when it was made.

## How a restore works

1. The archive is checked completely and unpacked beside the present data, which needs that much free disk. **Nothing has changed until here**, and most failures end here: a damaged or cut-off archive, one from a newer version, one with unsafe names, a full disk. A file from outside is first copied to the other backups, checked, and gets another name if there is a different backup with the same one.
2. What will be renamed is written down and flushed. Then the present data moves into `pre-restore-<time>/`, and the restored takes its place.
3. If that is interrupted, the next start of the application finishes it. The application does not start on half a restore.

The first start after a restore:

* Everybody signs in again. Workers are enrolled again.
* **Accounts are those of the backup**, with exceptions: somebody whom you locked out or deleted since then stays locked out (`airag user enable NAME`), and who lost the rights of an administrator does not get them back.
* **Passwords: the present ones stay** if it is surely the same account: the same installation, its table of accounts undamaged, the same number and the same name. Otherwise, on a new machine for example, nobody can know whether a password was changed since. Then those of the backup
  wait: they let nobody in until you have confirmed them or set new ones. The restore names the accounts. What to do then: [below](#passwords-after-a-restore-on-another-machine).
* **What protects privacy and money does not go back in time** (since RC10D.2B). Of the present and the restored data the stricter applies, and every difference is named:
  * offline mode; providers and search services that were switched off or deleted; what a provider may receive; "only free" and "nobody has decided"; budgets and limits; a provider whose address, kind or key has changed is switched off until you have looked at it;
  * the confidentiality of projects, conversations and files, and the consent to send documents to an embedding model;
  * what was used: costs request by request, requests and questions per day. Nothing is counted twice, however often you restore.
* **If the present state is not known, nothing leaves your own network.** That is so on another machine, in an empty directory, over a damaged database, over the data of another installation, with a backup from before 0.1.0rc9 over data that has used
  providers, and if the clock was set back. Everything local works. `./airagctl reconcile` shows why, what is recorded, and how to enter what was used in the meantime (`--spent-today NAME=1.50 --spent-month NAME=20 --requests-today NAME=40`); look at the account at the
  provider for that, and at Admin → Providers and Users. Then `./airagctl reconcile --confirm`. Numbers can only be raised. Nothing else ends it, and it stays in later backups until then.
* Runs, reviews and jobs that were unfinished are paused or ended. A command that was approved but had not finished is asked for again: the approval was given for the past. No question and no text is sent to a provider by itself. The usual health check does ask every enabled provider whether it is there; if that is not wanted, start without network.
* The page Admin → Status shows what waits for you.

When all is well, `./airagctl cleanup --previous-data` removes the data that was moved aside. Until then it needs its space, and `./airagctl undo-restore` exchanges it with the present data as often as you like.
That is one step too: an interruption leaves the one or the other, never a mixture. Do not move the files by hand; the database and the files belong together.
The same rules apply to it: what was decided and used since the restore holds, everybody signs in again, and unfinished work waits. What was stricter only because the backup was older is loosened again; nobody had decided that.
It is refused, before the application is stopped, if this version cannot use the data that would come back: a newer schema, another migration, no database. A database that is damaged but can be read comes back only with `--force`.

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
| The newest backup is incomplete | It can be restored. Look with `verify` whether an older one has the missing file, and take that single file from there with `unpack` |
| After a restore no provider outside answers | "offline mode … since data was restored": `./airagctl reconcile` |
| No administrator can sign in after a restore | The one in the backup was locked out since. On the machine: `./airagctl user list` says who is disabled and who waits; `./airagctl user enable NAME`, `./airagctl user confirm NAME`, or `./airagctl create-admin NAME` |
| "Your password is right, but this account came back with a backup" | `./airagctl user confirm`: [passwords after a restore](#passwords-after-a-restore-on-another-machine) |
| The restore says that the server uses the data | Stop it. `airagctl restore` does that itself |

## Passwords after a restore on another machine

They let nobody in until you have said at the machine that they are still right, because one of them may have been changed since for a good reason (since RC10D.3A; before, they were valid at once). The restore names the accounts. The same holds for single accounts when a restore over present data could not compare them.

1. `./airagctl start`, if the restore has not done it. Then `./airagctl user confirm`: who waits, and what each account may do.
2. The password is still the right one: `./airagctl user confirm NAME`. You are not sure, or nobody knows it: `./airagctl user set-password NAME`. The person should not come in any more: `./airagctl user disable NAME`. All of them at once, after a question: `./airagctl user confirm --all`.
3. No password is known, or no administrator is left: `./airagctl create-admin NAME`. That needs access to the machine and nothing else, so nobody is locked out for good.
4. Sessions have ended with the restore. Workers need new tokens.

This is a question of its own: `./airagctl reconcile`, about providers and costs, lets nobody in, and confirming a password releases no request. Every case in a table, and the checklist: [../rc10d3a/SIGN_IN_AFTER_RECOVERY.md](../rc10d3a/SIGN_IN_AFTER_RECOVERY.md).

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
