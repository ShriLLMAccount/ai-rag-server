# RC7 implementation plan

Based on [BASELINE_AUDIT.md](BASELINE_AUDIT.md). Order of work = order of priority. No new database migration and no new runtime dependency: RC6 can then open the data of RC7, which makes going back simple.

## P0: data, moves, upgrades

1. **One owner of the data directory** (R1, B2, U1). `ops/datadir.py`: every process that uses the data holds a shared lock, the server an exclusive "server" lock, restore and upgrade the data exclusively. An older
   version takes no locks; it is noticed because SQLite refuses to leave WAL mode while another process has the database open.
2. **Restore that survives a kill** (B3, B4). Extract, check and flush everything first; write a journal; then only renames. A journal that is found at the next start is carried out to the end. A write-ahead log of a
   crashed server is moved aside together with its database.
3. **Backups that are complete** (B1, B7, B8, B11). Empty directories, links and times in the manifest; database and files are compared; what changed during the backup is repeated or reported. The format number stays 1 and
   RC6 can still read the archives; additions have a minor number.
4. **Nothing runs by itself after a restore** (B5, B6). In the restored database: no sessions, no worker tokens, jobs ended, reviews and agent runs paused, a command that was approved but not finished is asked for again.
   Pending approvals stay pending.
5. **Upgrade** (U1, U2, U3). Only `airag serve` and `airag upgrade` migrate. Both make and verify a backup first, migrate a copy, check it, and put it in place with one rename. A start that fails again does not make another backup.
6. **Migration drill** with containers: host A, host B with another path, user and limits, then host C.

## P1: running it

7. `airagctl`, a shell script for the host: preflight, init, start, stop, status, health, diagnostics, backup, verify, restore, prune, upgrade, rollback, uninstall. Bash, because a minimal Debian has it for sure. It asks nothing
   of the system by itself: no packages, no firewall, no ports.
8. `compose.yaml`: user, memory and processors from `.env` (P1, P2, P3); time to stop; sandbox containers belong to an installation (P5).
9. Locked dependencies with hashes (U4). ARM64: emulated here, native on a GitHub runner (P4).
10. Faults: `/healthz` (R2), missing data (R3), leftovers (B10, R4, R5), misspelt settings (R6), clear messages for full and read-only storage.
11. Measurements against RC6, then a run of several hours with mixed load.

## P2: seeing it

12. Admin page: health, backups (make, verify, list), maintenance hints, what waits for a person, what is measured inside the container and what on the host.

## Deliberately not planned

* A backup button that restores: a restore needs a stopped server and belongs to the shell.
* Own encryption. `age` and `gpg` do that; the guide shows how.
* Signed manifests: the checksums find damage, not forgery. Whoever can replace the file can replace the manifest.
* Any change to the coding agent's strategy, to models or to the evaluation data of RC6.
