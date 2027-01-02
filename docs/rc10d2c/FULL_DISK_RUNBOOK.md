# The disk is full

**First: nothing is damaged by that.** Do not restore a backup, do not delete `airag.db`, `airag.db-wal` or `airag.db-shm`, and do not restart again and again.

## While the application runs

It goes on reading, showing and searching. Whatever has to be stored is refused with "the server's storage is full" and says whether anything was changed. **Do not restart it**: answers and audit entries that wait for room are in its memory.

1. See what is full, also the number of files:

   ```bash
   df -h data && df -i data
   ```

2. Make room. In this order:

   | | |
   |---|---|
   | outside of AIRAG | logs, downloads, `docker image prune` |
   | old backups, never the last complete one | `./airagctl prune 2 --dry-run`, then `./airagctl prune 2` |
   | backups from before upgrades | `./airagctl prune 1 --before-upgrade --dry-run` |
   | remains of interrupted work | `./airagctl cleanup` |
   | data from before a restore, when you are sure that you do not need it | `./airagctl cleanup --dry-run`, then `./airagctl cleanup --previous-data` |

   Copy a backup to another machine before you delete it there.
3. Within half a minute the waiting entries and answers are stored. Look whether that is done:

   ```bash
   curl -s http://127.0.0.1:8080/readyz
   ```

   Admin → Status says what still waits. Nothing has to be restarted.

## When it cannot start

After an orderly stop SQLite has to create two small files beside the database before it can even read it. Without a free byte that is impossible, and its own message, "disk I/O error", sounds like a broken disk. The application asks the file system and tells the two apart:

* **Full, no more files, or a quota used up:** the process stays, answers every request with 503 and the reason, and writes one line to its log. It looks every three seconds, and as soon as about 8 MB are free it starts by itself. There is no loop of restarts.
* **Anything else** (a damaged file, a wrong directory, a disk that can only be read): it says so and ends, as before.

Everything of step 2 works meanwhile, also `prune` and `cleanup`. On a disk without a free byte `cleanup` first removes what interrupted work has left, for which it does not need the database.

**This is no full service.** Nobody can sign in while the disk is completely full, and while the server waits for its start nothing can be read either. If you need your data before there is room, copy the directory to another disk:

```bash
./airagctl stop && cp -a data /another/disk/data
```

## When making room did not help

| `readyz` says | Meaning |
|---|---|
| `full` | less than 1 MB is free *for this user*. Ext4 keeps 5 % for root: `df` can show room that the application does not get |
| `no_files` | `df -i`: the inodes are used up. Many small files have to go |
| `read_only` | the kernel has switched the file system to reading after an error: `dmesg`. Repair it, then restart |
| `not_writable` | there is room, and writing fails: a quota, or a broken device. `quota`, `dmesg` |
| `no_answer` | the device hangs, for example a network disk that is gone |

**Is it damage after all?** Only when there is room, and the message is still there:

```bash
./airagctl stop && ./airagctl preflight
```

If it then says that the database is damaged: [../rc10d2b/RECOVERY_AND_ROLLBACK.md](../rc10d2b/RECOVERY_AND_ROLLBACK.md).

## So that it does not happen

* Keep more free than the last backup is large, and at least 2 GB. Below that `/readyz` and Admin → Status say `low`.
* `./airagctl --yes prune 6` before the daily backup, as the timer in `deploy/systemd/` does.
* Ask `/readyz` from outside. AIRAG sends no messages by itself.
* **Recommended: a partition or a volume of its own for `data/`.** Then nothing else can fill it, and it cannot fill the disk of the system.
* There is no reserve file that the application gives up in an emergency; the owner has decided against one for now. What does the same by hand: backups on another disk (`export-backup`), log rotation, `airagctl prune` with a number that fits, a quota or a volume for the other programs, or a file of your own that you delete when `/readyz` says `full`.
* Applied patches keep their originals, twice the size of the files that they changed. They go with an undo or with the project.
