# Migration test report

Does everything arrive when an installation moves from one machine to another, and does nothing start by itself there? `scripts/migration_drill.py` answers that through the real application: containers, `airagctl`, the HTTP API.

**Result: everything arrives, from RC7, RC6 and RC5, on x86-64 and on ARM64. No check failed in the final runs, nothing started by itself, and an archive of one architecture can be restored on the other.**

The machines are containers on one Docker engine, not computers. Each has its own checkout, `.env`, data directory, user, network and limits, and is deleted completely before the next one is made; nothing but the archive goes from one to the other.

## What happens

| | Machine A | Machine B | Machine C |
|---|---|---|---|
| Profile | standard with sandbox | minimal, 1 processor, 1 GB, no sandbox | standard with sandbox, 2 processors, 3 GB |
| User of the files | 1000 | 1234 | 20007 |
| Data directory | `…/srv/airag-data` | `…/home/someone-else/ai/data` | `…/mnt/disk2/airag` |
| | is filled, optionally by an **older version**, upgraded, backed up, deleted | receives the archive of A; is used; is backed up and deleted | receives the archive of B; its work goes on |

Machine A holds what a real one would hold: three accounts, nine projects of three privacy classes, documents, uploads, conversations, project memory, a code project with a Git history (after `git gc`), links, empty directories, an executable file;
a patch that was applied, one that waits, one that no longer fits; a command that has run, one that waits for approval, one that is running; a coding run that is complete, one that waits for a decision, and one in the middle of a question to the model.

## What is compared

After each arrival, and after the upgrade of A:

* every row of every table, by hash. Only the states of interrupted work may differ, and no table may have fewer rows;
* every file: SHA-256, permission to execute, time, links, empty directories;
* the Git repositories: history, clean status, `git fsck`;
* the integrity of the database and its references; the password hashes.

Then the application is used: everybody signs in with the old password and sees exactly their own projects; search finds words that exist in one document only; uploads, memory and old conversations open; a new conversation, a new project and an index work;
the waiting decision is made, the run goes on from there, and its command runs **once**. Not one command, request or run may start by itself, the old session must be refused, and nobody may see what belongs to others.

Also: archives that are cut off, changed, or no archives are refused while the application runs on; a dry run of the restore changes nothing; the archive does not contain the token of the sandbox.

## Runs

| First version on machine A | Where | Checks | Time |
|---|---|---|---|
| RC7 | development machine, x86-64 | 86 of 86 | 82 s |
| RC6, upgraded before the move | the same | 91 of 91 | 94 s |
| RC5, upgraded with a change of the schema | the same | 91 of 91 | 93 s |
| RC6 | GitHub runner, x86-64, native | 91 of 91 | 79 s |
| RC6 | GitHub runner, ARM64, native | 91 of 91 | 78 s |

Kind of test: container integration with a scripted model. The runs on the development machine are for the application code of `0da021f`; those of the table on GitHub for `01e6b0d`, and they are repeated for every push.

"Native" and the kind of machine: [HARDWARE_COMPATIBILITY.md](HARDWARE_COMPATIBILITY.md). The complete lists of checks and measurements are in [results/](results/) (`migration-*.json`).

| From RC6 | Development machine | GitHub, ARM64 |
|---|---|---|
| data | 2.09 MB | 1.09 MB |
| archive | 0.30 MB | 0.12 MB |
| rows in the database | 1,049 | 513 |
| files and directories | 206 | 118 |
| upgrade from RC6 with its backup | 10.86 s | 7.18 s |
| backup, with its check | 1.29 s | 0.85 s |
| export with comparison of the checksum | 1.35 s | 0.73 s |
| B: import and restore | 3.27 s | 2.72 s |
| B: start until healthy | 2.95 s | 2.81 s |
| B: index of all projects again, nothing changed | 0.01 s | 0 s |
| B: index of one project from nothing | 0.06 s | 0.02 s |
| C: import and restore | 3.07 s | 2.73 s |
| C: start until healthy | 3.72 s | 3.15 s |
| most memory of a container, file cache included | 95 MB | 95 MB |

**The columns cannot be compared with each other:** the run on GitHub uses fewer documents (`--files 18` instead of 90), and on the development machine three drills ran at the same time.

These times are for small data. Backup and restore of more: [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md).

## Archives across versions

| Archive made by | Restored by | Result |
|---|---|---|
| RC7 on ARM64 (native) | RC7 on x86-64 | complete: files, permissions, links, Git (`fsck --strict`), database, password, search; no document has to be indexed again. Both archives are in `tests/fixtures/archives/`, and the test runs on both architectures |
| RC7 on x86-64 | RC7 on ARM64 (native) | the same |
| RC6 | RC7 | database and files are complete. RC6 did not archive empty directories and links: RC7 makes the directories that Git needs, links are missing (`git status` shows them as deleted) |
| RC5 | RC7 | the same, and the schema is upgraded at the next start |
| RC7 | RC6 | database and files are complete. RC6 ignores the list of empty directories, so a repository after `git gc` is not recognised there until `.git/refs` is made by hand. The way back after an upgrade does not need this: it uses the archive that the upgrade made, and RC7 restores it |
| a newer schema | an older version | refused with a message |

## What the drill found

All of these were in RC6 as well, and are corrected ([WORK_LOG.md](WORK_LOG.md)):

1. After `git gc` a repository was not a repository any more on the new machine, because empty directories were missing.
2. With the sandbox, Docker created the directory of the workspaces as root at the first start; no project could be made on a new machine.
3. The container of a running command survived the application.
4. Another `AIRAG_WORKER_PORT` on the new machine also changed the port inside the container.

And in the new code: `airagctl` ended in the middle of an upgrade when Docker dropped a connection.

## Not covered

* Two real computers, a slow network or a damaged cable between them; the archive was copied as a file.
* Real outside providers. The model is a script that answers by keyword.
* Years of data. The largest archive that was tested is in the benchmarks.
* What cannot come along by design: `.env`, provider keys, sessions, workers. The drill enters them again like a person would.
