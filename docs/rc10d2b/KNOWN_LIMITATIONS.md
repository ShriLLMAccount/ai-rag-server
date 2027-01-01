# Known limitations after RC10D.2B

## Not tested

1. **No real loss of power and no real machine.** Processes were ended at every step; the kernel and the disk went on. The target laptop was not used.
2. **No encryption tool was used.** That `export-backup NAME -` and `import-backup -` pass exactly the bytes through a pipe is tested; `age` and `gpg` themselves were not run.
3. **No provider was contacted.** Costs, limits and answers were written into the record or came from programs of the tests.
4. **No copy to a storage service.**
5. Two machines were two directories or two containers on one computer.
6. Recovery with many gigabytes. What was measured is in [PERFORMANCE.md](PERFORMANCE.md).

## By design

7. **Archives are neither signed nor encrypted by the application.** A check finds damage, not forgery. Whoever can write an archive decides who is an administrator after its restore.
8. **On another machine, or if the present accounts are damaged, the passwords of the backup are valid**, also one that was given up since. It is said, with the commands, and nothing enforces it: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md) has the design for RC10D.3. Over the same, undamaged installation the present passwords stay.
9. **What was deleted comes back** with a restore: documents, conversations, projects.
10. **Files in workspaces have no checksum in the database.** If a disk changes one silently, a backup takes it as it is. The same holds for the saved originals of patches.
11. **A damaged upload is named, not repaired.** An older backup may have it; `unpack` gets it out.
12. **On another machine nobody knows what happened since the backup.** The application waits for the operator and believes their numbers.
13. Whether data belongs to the same installation is decided by common accounts.
14. **An incomplete recovery point can be accepted** with `--accept-incomplete-backup`. Then the way back lacks what it names.
15. After a sudden end (`kill -9`) an unpacked copy of the database lies in `tmp/` (only readable for the user of the application) until the next start, the hourly clean-up or `airag cleanup`. `NAME.part` of an interrupted `export-backup` outside the data directory is found by nobody but you.
16. Deleting does not overwrite what was on the disk.
17. `verify --trial-restore` needs room for everything in the archive and does not start a server on it.
18. A backup with a foreign name is not known by its date until it was checked once.

19. **`good` in the list is what a check has found, not what the disk holds now.** Silent damage changes no time. Everything that relies on a backup reads it again. Whoever can write to the disk as root can also forge the record.
20. Harmless changes void a result too: `chown`, `chmod`, a hard link (`rsync --link-dest`, for example), a file system without lasting inode numbers. `verify` renews it.
21. **A clock that runs ahead** gives a new allowance each "day". It is noticed when it is set right; then the use of those days counts as used today.
22. `prune` reads each archive that it relies on, and reads on through incomplete ones until it finds a complete one: [PERFORMANCE.md](PERFORMANCE.md#many-backups).

## Older versions

23. They do not know that a reconciliation is still owed. `./airagctl rollback` is therefore refused as long as it is; starting an older version by hand is not.
24. They still have the faults that this batch corrects: under RC9, RC10D.1 and RC10D.2A `undo-restore` loosens rules and accepts a newer schema, and checks do not see a damaged upload.
25. Archives of versions before RC10D.2B say how many files are missing, not which; damaged uploads are found when this version checks them. With a full disk `prune` deletes nothing if one of them might be the only complete one.

## Known, and not part of this batch

26. CODEX-23: a test of the browser asks for a state too early ([../KNOWN_ISSUES.md](../KNOWN_ISSUES.md), 46).
27. `/healthz` waits while another program holds the write lock of the database.
28. The other findings of the reviews of RC9.
