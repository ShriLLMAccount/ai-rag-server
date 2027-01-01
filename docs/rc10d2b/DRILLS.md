# Recovery drills

`scripts/recovery_drill.py`: twelve ways in which a recovery can go wrong, with the real `airag` commands and the real server as processes of their own, on invented data. Each ends by looking at the result like a user: sign in, read the conversation, search the text, download the
file and compare its SHA-256. CI runs them on x86-64 and ARM64. What needs Docker is in `scripts/migration_drill.py` and `scripts/upgrade_drill.py`.

| | Drill | Result |
|---|---|---|
| A | Backup and restore over the same installation | content, search, download and conversation of the backup; no reconciliation asked |
| B | Restore into an empty directory | everything there; own network only until reconciled; what the operator entered counts |
| C | Restore ended by force, at 16 of its 43 steps | after the next start either all of before or all of the backup; every decision holds |
| D | Upgrade ended by force, at 8 of 184 steps, twice each | completes at the third attempt, and a verified way back to schema 6 exists |
| E | Undoing ended by force, at 17 of 36 steps | one whole state each time; every decision holds |
| F | The newest backup is damaged, with its size and time unchanged; later two that lack different files | not called good any more, refused and named; `prune` deletes nothing; then it keeps the last complete one, and that one restores |
| G | The recovery point of an upgrade is damaged between two attempts | a second one is made before the migration; `rollback` finds the good one |
| H | Another (simulated) machine, after work on the first one went on | content complete; own network only until the operator entered what was used; lower numbers refused |
| I | Restore and undo, again and again | 8 exchanges and 3 further restores: every cost there once, every decision holds |
| J | Stricter privacy and lower budgets since the backup | after the restore and after undoing it: offline mode, budget, permission, service, confidentiality and use are those of now |
| K | Data of RC5 (schema 6) and RC8 (schema 9) | trial, upgrade, way back, the newer data again, back, upgrade by the server; no row is lost |
| L | A schema that cannot be interpreted | refused in every way, before anything was moved, while the healthy installation served |

All twelve passed in the development container; the run is about three minutes.

**Every step, not only some.** `tests/rc10d2b_crash.py` ends a process (`_exit`, nothing is cleaned up) before each writing statement, flush, rename and removal: 41 steps of a restore, 34 of an undo, 184 of an upgrade (Python 3.12). No half state, no lost decision, no lost cost in any of them. On the version before, a
restore and an undo lost limits, permissions and counters at every step at which they completed, and a killed check left a readable copy of the database.

**Different versions.** Archives of RC9, RC10D.1 and RC10D.2A were verified, restored into an empty directory, restored over the data and undone by this version; and archives of this version by those three: 6 of 6, each with the code of that commit. What those versions had restored was undone by this one, and offline mode
held. Read by them, data that waits for a reconciliation is in the normal mode: this is why `rollback` is refused while it waits.

**With containers, here:** `upgrade_drill.py` from RC5 to this version, with a full disk, processes ended at four moments and a dropped connection: 29 of 29. `migration_drill.py` needs an image with Git, which cannot be built here because the Debian mirrors are not reachable; it runs on GitHub with data of RC8, RC7 and RC6.

**What a drill is not.** Two machines were two directories. A process was ended, never a computer. Nothing was sent to a provider: what was "spent" was written into the record.
