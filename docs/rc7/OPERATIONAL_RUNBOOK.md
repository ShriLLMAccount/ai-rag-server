# Operational runbook

For a running installation. Installation: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).

## Every day, every month

| When | What |
|---|---|
| Daily, by timer | `./airagctl --yes prune 6` and `./airagctl backup`, so there are seven (`deploy/systemd/airag-backup.*`) |
| Weekly | Look at Admin → Status. It names what needs attention: an old backup, little space, paused work |
| Monthly | `./airagctl verify NAME --trial-restore` for the newest backup, then copy it to another machine. Once in a while restore it there, or into an empty directory |
| After a change of `.env` | `./airagctl check-config && ./airagctl restart` |

For monitoring, `./airagctl health` ends with 0 or 1, and `GET /healthz` answers 200 or 503. Both tell whether the server answers and its database can be read; they do not tell whether a provider works. `GET /readyz` also tells whether something can be stored, and names the reason if not: **let a monitoring
system ask this one**. `GET /livez` tells only that the process answers ([../rc10d2c/FAILURE_BEHAVIOR.md](../rc10d2c/FAILURE_BEHAVIOR.md#three-pages-for-supervision)).

## Commands

| | |
|---|---|
| Is it running? | `./airagctl status` |
| What happened? | `./airagctl logs`, `./airagctl logs -f`; one JSON object for each line, without texts of conversations |
| Start, stop, restart | `./airagctl start`, `stop`, `restart`. A stop ends running answers and commands in order; it takes up to 30 seconds |
| Make room | `./airagctl prune N`, `./airagctl prune 1 --before-upgrade`, `./airagctl prune 1 --imported` (each first with `--dry-run`), `./airagctl cleanup --previous-data` (data from before restores), `docker image prune`. What interrupted work and deleted projects have left is removed by itself, at the start and every hour; `./airagctl cleanup --dry-run` shows it |
| Something could not be deleted | The answer to a deletion says so (`left`), and so does the log. Nothing uses it any more, and it is tried again every hour. If it stays: `./airagctl cleanup --dry-run` names it, and `./airagctl cleanup` says under `not_removed` what still resists, usually files of another user |
| What belongs to nobody | `./airagctl cleanup --dry-run` shows `workspaces_without_project` and `attachments_without_message`. **Look at them first**: a workspace without a project can also mean that the database was exchanged for an older one. Then `cleanup --unknown-workspaces`, `cleanup --unused-attachments` |
| Deleted text out of the search index at once | `./airagctl cleanup`; it says `deleted_text_in_search_index`. By itself it happens some seconds after a deletion and at a stop. What that means and what not: [../rc10d2a/OWNERSHIP_AND_DELETION.md](../rc10d2a/OWNERSHIP_AND_DELETION.md#how-text-leaves-the-disk) |
| Report a problem | `./airagctl diagnostics report.json` |
| Remove everything but the data | `./airagctl uninstall` |

`stop` lasts over a restart of the machine; the application comes back by itself only if it was running.

## What the application does by itself after an interruption

A kill and a crash of the application were tested many times. A power cut was not: everything that was confirmed is flushed to the disk first (since RC7; before, the last seconds could be missing), but whether the disk itself keeps
its promise depends on the disk. At the next start:

| Interrupted | Afterwards |
|---|---|
| An answer in a chat | The part that was written stays and is marked as interrupted. It is not asked again |
| Indexing | Goes on with the documents that are missing, when the index is updated the next time |
| An upload | Not there. What was written of it is removed after an hour, also while the server runs |
| A command in the sandbox | Marked as interrupted, its container is removed. It is **not** started again by itself |
| A run of the coding agent | Goes on at its last saved step. A question that a local model was answering is asked again. For a provider elsewhere the run is paused, because the answer may have been charged already: Continue sends it again. A command is asked for again |
| A patch that was half written | Rolled back from its saved originals |
| A review | Goes on with the step that was missing. The question of that step is sent once more, within the number of requests that you allowed for the review |
| A job for a worker | Ended as failed; a late answer is refused. When only the worker was lost, the job is given to another one |
| A backup, an import or a check of one | Its unfinished files, among them an unpacked copy of the database, are removed at the next start, by the hourly clean-up, or by `./airagctl cleanup`. Make a new one |
| A restore | Finished. See [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) |
| An upgrade | Before the exchange: the old data is untouched, and it is tried again. After it: finished |

A browser that loses its connection does not stop an answer; it is there when the page is loaded again.

## Problems

| What you see | Meaning and way |
|---|---|
| "another airag server already uses …", "the application or a command is using …" | A second server, or a restore while the server runs. Stop the other one. The lock ends with its process; there is no file to delete |
| "another ./airagctl is at work in …" | A command is still running, perhaps one that went on when the connection dropped, or what a killed one had started. Wait until it has finished; there is no file to delete |
| "disk: N MB free" at a start | A warning. The application starts all the same, so that you can look at what takes the space. An upgrade and a backup need room. **Without any room** it cannot start: it answers 503 with the reason and goes on by itself when there is room ([../rc10d2c/FULL_DISK_RUNBOOK.md](../rc10d2c/FULL_DISK_RUNBOOK.md)) |
| 507 "the server's storage is full" | The disk is full. Reading works, nothing is damaged, answers and audit entries under way are kept in memory and stored when there is room. Make room and **do not restart**. The message says whether anything was changed: only after "Nothing was changed" is it safe to repeat without looking. [../rc10d2c/FULL_DISK_RUNBOOK.md](../rc10d2c/FULL_DISK_RUNBOOK.md) |
| "… the entry in the audit log … is missing" | The action is done; do not repeat it. The entry is written when there is room |
| A patch is "applying", and the message names files | They could not be put back yet. It is tried again every 20 seconds, and with **Put the files back**: [../rc10d2c/PATCH_RECOVERY.md](../rc10d2c/PATCH_RECOVERY.md) |
| An index is "interrupted" | Its last update broke off. Update it again |
| 503 "the database is busy" | Another program holds the database, for example a copy tool. It is tried for 10 seconds first |
| 503 "the server's storage cannot be written", or `/healthz` 503 | The disk went read-only, was unmounted or is broken. `dmesg`, `mount`; repair, then restart |
| "holds uploaded files or workspaces, but no database" | The wrong directory, a disk that is not mounted, or `airag.db` was deleted. Restore a backup |
| "was used by a newer version" | [UPGRADE_AND_ROLLBACK.md](UPGRADE_AND_ROLLBACK.md) |
| The container is restarted again and again | `./airagctl logs`. The first line with `ERROR` or `error:` is the reason |
| The container is "unhealthy" | Docker does not restart it for that reason. `./airagctl restart` after you have looked at the log |
| A provider is "down" | Admin → Providers → Diagnose. Nothing is sent to another provider instead. After several failures in a row requests are refused for a short time ("repeated failures") |
| The sandbox is "unavailable" | `./airagctl preflight`, and `docker compose --profile sandbox logs sandbox-broker` |
| Containers `airag-exec-…` are left | They are removed at the next start of the broker, those of this installation only |
| Forgotten password | `./airagctl user set-password <name>`. All commands for accounts: [../rc10d3a/ACCOUNT_MANAGEMENT.md](../rc10d3a/ACCOUNT_MANAGEMENT.md) |

## Not automatic

No backup unless you start it or its timer does. No copy to another machine. No deletion of old backups. No updates. No message when something is wrong: look at the page, or ask `./airagctl health` from your monitoring.
