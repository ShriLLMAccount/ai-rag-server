# Migration test report

Does everything arrive when an installation moves from one machine to another, and does nothing start by itself there? `scripts/migration_drill.py` answers that through the real application: containers, `airagctl`, the HTTP API.

**Result: @@SUMMARY@@**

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

@@RUNS@@

"Native" and the kind of machine: [HARDWARE_COMPATIBILITY.md](HARDWARE_COMPATIBILITY.md). The complete lists of checks and measurements are in [results/](results/).

@@MEASURED@@

These times are for small data. Backup and restore of more: [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md).

## Archives across versions

@@CROSS@@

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
