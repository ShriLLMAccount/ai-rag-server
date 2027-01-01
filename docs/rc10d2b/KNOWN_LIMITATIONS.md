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
8. **Passwords are those of the data that comes back.** An old password works again; the accounts are named. Keeping the newer one could lock out everybody if the present data is the damaged one.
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

## Older versions

19. They do not know that a reconciliation is still owed. `./airagctl rollback` is therefore refused as long as it is; starting an older version by hand is not.
20. They still have the faults that this batch corrects: under RC9, RC10D.1 and RC10D.2A `undo-restore` loosens rules and accepts a newer schema, and checks do not see a damaged upload.
21. Archives of versions before RC10D.2B say how many files are missing, not which; damaged uploads are found when this version checks them. With a full disk `prune` goes by the number only.

## Known, and not part of this batch

22. CODEX-23: a test of the browser asks for a state too early ([../KNOWN_ISSUES.md](../KNOWN_ISSUES.md), 46).
23. `/healthz` waits while another program holds the write lock of the database.
24. The other findings of the reviews of RC9.
