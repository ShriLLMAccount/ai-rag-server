# Database, concurrency, backup and recovery

Frozen commit `9b72d87`. Invented data only, on one x86-64 cloud machine. Findings: CLAUDE-035 to CLAUDE-051 (database), CLAUDE-068 to CLAUDE-081 (concurrency, backup) in [FINDINGS.md](FINDINGS.md).
Scripts: `review/rc10a/repro/db`, `conc`, `dr`.

## Verdict

| Question | Verdict | Basis |
|---|---|---|
| Is the database consistent in ordinary life and after an abrupt end? | PASS | 31 of 31 checks after every step; 15 kills under load; 8 abrupt ends during the upgrade |
| Do migrations 10 to 18 keep the data? | PASS | an error before each of 39 statements; data of RC2 to RC8 upgraded |
| Does a new machine get everything back from a backup? | PASS, in containers | two moves with different users and paths: 52 of 55 tables and 218 of 220 files identical, the rest different on purpose |
| Is a damaged backup noticed? | PASS | 40 damaged archives, none restored wrongly |
| Is deleted text gone? | FAIL | it stays in the full-text index and in later backups (CLAUDE-035) |
| Does the server stay responsive? | CONDITIONAL PASS | yes in ordinary work; no while a very large project is deleted (CLAUDE-069) |
| SQLite itself | CONDITIONAL PASS | the image has a version with a known, rare fault (CLAUDE-051) |
| Power cut, failing disk, ARM64, the real laptop | INSUFFICIENT EVIDENCE | not possible here |

## Where the truth is

Schema 18: 55 tables (without the shadow tables of the full-text index), 60 foreign keys, 51 indexes, 3 triggers (`schema_facts.py`).

| What | Authority | Derived, can be made again |
|---|---|---|
| Accounts, sessions, projects, conversations, messages | airag.db | – |
| Uploaded files | bytes in uploads/, meaning in `files` | – |
| Source code | workspaces/<project>/ | `documents`, `repo_*` |
| Documents for search | uploads/ and workspaces/ | `documents`, `chunks`, `chunks_fts`, `embeddings`, `index_state` |
| Patches | `patches` (new text); originals in patch-backups/ | – |
| Agent run | `agent_*`; working copy is a hidden project | report |
| Evaluation in progress | `evaluations`, and evaluation/<id>/airag.db | summary |
| Costs | `provider_requests` (no foreign key on purpose) | – |

Deletion: users -> 13 tables, projects -> 15, conversations -> 5, all CASCADE. SET NULL: files/patches.conversation_id, research_excerpts.query_id, task_records.run_id, workers.enrollment_id.
References without a foreign key (the checker looks at them): messages.replaced_by, attachments_json, citations_json (may point to deleted documents by design), documents.source_ref -> files, conversation_summaries.message_ids_json, batch_jobs.message_id, inference_jobs.message_id, agent_runs.copy_id/test_copy_id/part_id/item_id, workflow_runs.again_of, project_memory.run_id, chunks/embeddings.project_id, conversations.title (= run id for hidden agent conversations), projects.description (= run id for scratch copies).

## Database: what holds

| Checked | Result |
|---|---|
| Connection settings on 5 threads, also after a relaxed transaction | WAL, synchronous FULL, foreign_keys on, busy_timeout 10 s, secure_delete on (by the build) |
| `await`/`yield` inside a transaction (syntax tree) | none in 107 blocks |
| Consistency after each step of a normal life: upload, index, force, replace, stop, delete, versions, fork, bin, evaluation, agent run, restart, disabled user, project deletion | 31 of 31, on both SQLite versions |
| Server and `airag reindex` index the same project, with deletions and questions beside it | 66 requests all 200, 80 documents for 80 files, no error |
| Project deleted while it is indexed | nothing left in 5 tables |
| SIGKILL during mixed work of 4 threads | 15 times, 0 errors before and after the start |
| Migration 9 -> 18: a row in each of 40 tables | only `documents` changed, as migration 12 says; same 113 schema objects as a new database |
| Error before each of the 39 statements of migrations 10-18 | whole steps only; second run gives the same result |
| Abrupt end at 8 stages of `airag upgrade` with the RC8 data | old data intact before the exchange; second attempt succeeds in all 8 |
| Changed checksum, newer schema | refused without a change by upgrade and by migrate() on current data |
| 0 bytes free (tmpfs): upload, project, save, question, index, patch, login (storage_full.py, 20 of 20) | 507, no row added, reading and searching work; goes on without a restart |
| Read-only database (injected: PRAGMA query_only) | 5 of 5 answers 503, no file left, goes on afterwards |
| Three more starts | no row changes |
| Same document 3 times with once=true; same archive 3 times; second index run | stored once; same files; 0 read again |
| Conversation deletion | no byte of the marker left after a stop (attachment, versions, summary included), if SQLite was built with secure delete |

Existing tests run: test_rc9_conversations, test_rc9_documents, test_rc7_data_safety, test_rc6_migration: 96 passed, 0 failed (79 s). An earlier run that included tests/unit was cut off by the restart; it has no result.

## What is left after a deletion

| Deleted | Left |
|---|---|
| Document (and index run) | words and positions in chunks_fts_data; WAL until the stop. Text could be put together again, also from a new backup |
| Document used in an answer | the same, plus the passages in the answer (the dialog says so) |
| Conversation | nothing; with a worker pool the prompt in inference_jobs up to 7 days after the end of the job |
| Question with its answer | attachment, hidden summary, cancelled notebook job with the prompt |
| Project | chunks_fts_data; file names in audit_log; workspace, if it could not be removed or the process ended |
| Workspace file for good | chunks_fts_data after the index run |

While the server runs, airag.db-wal also holds deleted text (journal_size_limit 64 MB); it was gone after an orderly stop.
Older backups naturally still contain what was deleted later.

## End of the server in the middle of work

| Work | kill -9, then restart | SIGTERM, then restart |
|---|---|---|
| Answer (cloud, 2 open) | question kept, `interrupted`, 0 of 2 sent again, ledger 2 `unknown`; after 5 s of flowing text (about 100 pieces) 81 kept | 10.8-10.9 s until the end; text kept; wrongly `cancelled`, no reason (see the findings) |
| Index, 30 documents | state `interrupted`; 9 of 10 sent were kept; next run sent 21; only the one in flight was sent twice | waits for the request: ended whole in 3.6 s |
| Review, 3 reviewers, on this computer | goes on by itself, `completed`, the open step asked again (2 -> 4 requests) | the same, 0.63 s |
| Review, cloud | `paused` with a reason, nothing sent by itself (2/2), completes after Go on (4) | the same, 0.42 s |
| Evaluation, 10 questions, on this computer | `paused`, 4 kept, 0 sent by itself, 11 requests in all | the same, 0.97 s |
| Evaluation, cloud | `paused`, 4 kept, 1 `uncertain`, repeated only on request | the same, 0.82 s |

Restart until healthy: 1.2-2.8 s. No lock stayed after any kill. SIGTERM without work: 0.5-0.7 s, exit 0.
A feared defect was refuted: SIGTERM does not turn a running review into `cancelled` (rows stay `running` and are recovered).
Text of an answer is written when a piece arrives more than about 1 s after the last writing. If a model pauses, the last pieces before the pause are only in
memory: with 2 pieces and then a pause of more than 1.5 s, nothing was stored at a kill -9 (observation, small loss).

## Overlapping actions

Good: Stop before the first piece, in the middle (0.3 s, connection closed) and during the search (model never asked); page goes away -> answer finished and
stored; edit / new answer while one is written -> 409, nothing changed; 3 requests for a new answer at once -> one works, 1 model request; settings changed
during an answer -> finished; provider switched off -> running answer finishes, the waiting one is not sent; upload during an index -> shown as `waiting`
(the running index does not take it; the page says "being updated already"); search during the index; project deleted during the index -> no rows left.
Observation: two questions sent to one conversation at the same time are both accepted; the history then has question, answer, question, answer in the order of arrival.
Not good: deletion during the search or for a client that waits (500), the same request_id twice (2 model requests), command and server index together (all documents twice).

## Budgets under parallel requests

Reservation 0.02015 dollars for max_tokens 20000 at 1 dollar per million (covers what was really sent). Room for 3 and 20 requests at once from 3 processes (server 8,
two others 6 each): 3 passed, held back 0.060 of 0.071. Server alone, room for 7, 8 at once: exactly 7 left. After the end the real size counts, nothing open.
Limit of this check: in the 3-process round the other processes won all 3 places, so the restart in that script had no open server request;
that a killed server's requests become `unknown` was shown in `kill_chat.py` (2 of 2) and in an earlier run of `budget.py` (8 of 8).

## Reviews by several models

`review_required_lost.py`: control paused; kill -9 -> `completed` without the required reviewer; cost limit, no restart -> the same. Report has one line that names it.
`review_deleted.py`: Stop 0.32 s, connection closed. Project deleted: open request goes on to its end, TypeError in the log, no further request.
`locked_end.py`: lock 24 s: answer, review and index end rightly. Lock 48 s: review `running` until a restart; Stop and Go on do nothing.

## Waiting times during heavy work

| During | took | /healthz p50 / p95 / max | longest gap |
|---|---|---|---|
| nothing | 3 s | 2 / 7 / 13 ms | 60 ms |
| upload 45 MB | 0.65 s | 3 / 26 / 93 ms | 110 ms |
| 4 uploads of 20 MB at once | 0.76 s | 4 / 28 / 125 ms | 121 ms |
| index of 400 documents (8 MB, 5,599 passages) | 8.6-15.8 s | 16 / 43 / 125 ms | 166 ms |
| index of one text of 4.9 MB | 6.8 s | 14 / 69 / 284 ms | 319 ms |
| question with a 4.9 MB attachment | 0.7 s | 3 / 42 / 109 ms | 119 ms |
| conversation of 300 messages: 10 questions | 0.9 s | 6 / 41 / 158 ms | 202 ms |
| export, activity | < 0.1 s | max 32 ms | 59 ms |
| check of answers of 10,000 to 200,000 characters | 0.1-0.2 s | max 38 ms | 70 ms |
| deletion, 5,599 passages | 0.9-1.1 s | max 25 ms | 73 ms |
| deletion, 59,640 passages, and a question | 4.6 / 7.9 s | max 4.2 / 7.1 s | not measured |
| another writer 5 s / 14 s, and a question | | max 4.8-5.1 / 10.3 s | not measured |

The check of answers used synthetic sentences; other forms of text could be slower. All uploads and the index run without holding up the loop.
Soak: 330 answers (a third left, a third stopped): memory 88 -> 91 MB, threads 6 -> 8, files 16 -> 15, no open stream.

## Installation by the guide

* **With Docker:** preflight, init, build, create-admin, start, status, check-config worked in the documented order as an unprivileged user in the group docker. Healthy after 3 s. No undocumented step apart from the limits of this environment.
* **Without Docker:** in a clean container (Debian 12 with Python 3.12). Every command worked up to a verified backup, including the two lines for the backup service. Debian's own python3 needs `python3-venv` first (see the findings).
  The service was started by hand with the user and variables of the unit. `systemd-analyze verify` complained only that the program is not installed on this host. The unit's hardening was not run.
* `init` without rights to make the data directory prints the exact `sudo install` line, and preflight repeats it. Good.

## Moving to another machine

Source: 2 users, 3 projects, 16 uploaded files (txt, csv, html, docx, pdf, json, a name with umlauts), 16 messages in 4 conversations with a new version and attachments, Git repository with 3 commits and a branch, an uncommitted file, 3 patches (one is a deleted file in the bin),
4 memory entries, a run waiting for approval of its plan, one finished review and one in the middle of a request, an evaluation of 29 items, a specification, a provider with an env key reference, 2 worker enrolments, odd file names, links, a fifo.

| | Move 1 | Move 2 |
|---|---|---|
| User | 1000 -> 20007 | 1000 -> 1234 |
| Transfer | renamed file | renamed, gpg-encrypted, decrypted, SHA-256 equal |
| Tables identical, of 55 | 52 | 52 |
| Files and directories identical, of 220 | 218 | 218 |

* The 3 tables are intended: sessions and worker_enrollments are empty, settings has the mark of the restore. The 2 missing entries are a link to /etc/passwd and a fifo; backup, verify and restore name both.
* Move 2, from encryption to healthy: 15 s, 4 s of it an image build from a warm cache. A real first build downloads everything.
* Checked in move 2 through the API: passwords work, the old session cookie gets 401, 7 of 7 uploads of one project equal by SHA-256, Git log and branches, patches, bringing back the deleted file, memory, evaluation, specification. Search gives the same results as on the source.
* **Nothing repeats itself.** The new machine had the key and a recording model server. In the 20 s after the start it got one GET /v1/models and no generation request. The interrupted review was "paused: restored from a backup"; the agent run still waited for its approval.
  Commands in the sandbox were not part of this (sandbox off).
* No path, address or host name of the installation was found in any table (searched: /data/, the host path, 127.0.0.1, project and host name, sandbox-broker).

#### Recovery drill for two physical machines

Carried out in this order in containers as move 2; the times and the hardware are the part that is still open.

1. Old machine: `./airagctl backup`, `./airagctl backups`, `./airagctl export-backup NAME /mnt/usb/` (a directory: the file keeps its real name). Write down the SHA-256, `git rev-parse HEAD` and the numbers under `counts` of `./airagctl verify NAME`.
2. `umask 077`, encrypt (`gpg --symmetric --cipher-algo AES256 FILE`). Copy `.env` and `configuration/*.local.toml` separately. Turn the old machine off.
3. New machine: Docker, `git clone`, `git checkout <commit>`, `./airagctl preflight`, `./airagctl init`, the `sudo install` line if it is printed, provider keys into the new `.env`, `./airagctl build`. No `create-admin`.
4. `umask 077`, decrypt **under the original name** `airag-backup-....tar.gz` (else see the finding), compare the SHA-256, `./airagctl restore /path/airag-backup-....tar.gz`.
5. First start without network if nothing may be contacted: the health check asks each enabled provider whether it is there. `./airagctl start`.
6. Check: sign in with the old password; Admin -> Users, Providers, Status; open one conversation, download one upload, look at the Git log, search one word; compare `counts` with step 1; paused work waits.
7. `./airagctl backup` on the new machine, set up the timer, delete the decrypted file, write down the time of every step. Only then give up the old machine.

#### What has to be stored separately

| Not in a backup | Said in the documentation |
|---|---|
| `.env`: provider keys, sandbox token, limits, ports | yes |
| `configuration/*.local.toml`, file with providers | yes |
| files that `file:/...` references point to | only in general ("keys") |
| address and commit of the repository, own changes | yes |
| images; model files of llama.cpp or Ollama | images yes, model files no |
| the passphrase of the encrypted file | yes |
| systemd units, reverse proxy, tunnel | no |

In the backup: password hashes (scrypt), all texts and uploads, names of key variables. Not found in the raw bytes of the copied database: the provider key, the session tokens. The archive is not encrypted (documented), mode 0600.

## Damage, interruption, full disk

`review/rc10a/repro/dr/backup_faults.py`, SIGKILL at each file-system call of the command:

| | Result |
|---|---|
| 40 archives cut off or with one flipped bit | 37 refused, nothing left behind; 3 restored identical data; 0 wrong; 0 tracebacks |
| backup, 23 kill points | no false or damaged backup, the next one works, cleanup removes the rest |
| restore over data, 46 kill points | 23 times exactly the old data, 23 times exactly the new |
| undo-restore, 21 kill points | 2 old, 19 new, no mixture |

* tmpfs of 420 MB: too little space for a backup or a restore is refused beforehand. When the disk filled during writing, the partial file was removed and older backups stayed. `prune` works on a full disk, and a backup works again afterwards.
* uploads owned by root: backup, preflight and start refuse and name the chown command. A single unreadable file stops the backup and is named.
* 4 backups during constant uploads, deletions and writes: 2 were marked "not point in time" and named 5 and 2 missing uploads, exactly those absent. The other 2 were complete. The message "missing on the disk" also covers files that a user deleted meanwhile.
* `prune`: refuses when the newest archive is damaged; otherwise never deleted the newest good one. It checks only the newest. Archives are ordered by the time in their name, so one made with a clock set back counts as the oldest (dry run).
* Backups from before upgrades are never removed by the daily `prune` (documented): 13 were left after the tests.

## Time and memory of a backup

| Data | Archive | Backup with check | Check | Restore | Peak memory |
|---|---|---|---|---|---|
| 1,000 text files of 4 KB | 0.1 MB | 0.4 s | 0.4 s | 0.5 s | 33 MB |
| 20,000 text files of 4 KB | 1.7 MB | 3.9 s | 1.3 s | 2.2 s | 90 MB |
| 300 MB of repetitive text | 1.9 MB | 1.8 s | 0.6 s | 0.8 s | 31 MB |
| 500 MB of random bytes | 500 MB | 12.2 s | 0.9 s | 1.4 s | 31 MB |

The text was repetitive, so its ratios say nothing about real documents. A laptop of 2015 will be slower.

## Versions, upgrade and rollback

An RC9 archive is refused by RC8 with the reason, data unchanged. An RC8 archive restores into RC9 and is upgraded at the first start after a verified backup.

* RC8 -> RC9 with real RC8 data through airagctl: schema 9 -> 18, 197 of 197 files identical, 40 of 42 tables identical in their old columns. The others: schema_migrations, and 2 of 54 documents (DOCX) that migration 0012 marks on purpose to be read again.
* Rollback in 15 s to RC8 with its data; differences only in sessions, audit log and its counter. Work done with RC9 was in pre-restore-... .
* An image that does not start: undone by itself in 17 s, RC8 running with its data.
* airagctl killed (SIGKILL, with its docker clients) 4 to 9 s into the upgrade, 9 valid cases: continued with `upgrade` (4), `start` (3) or `rollback` (2), each ended healthy as RC8 or RC9 with matching schema and data. Not killed: containers, the Docker daemon, the machine.
  For some seconds after a kill the next command says "another ./airagctl is at work"; that is documented.
  Eight further cases do not count: my script did not wait for that lock, or started `upgrade` without the arguments that a build needs here.
* RC2, RC3, RC4, RC5, RC6, RC7 (ab501f8, ca37008, fc3209a, fc962ef, 8ec0a6c, 7f52600), data written by their own code with the present Python packages: schema 1, 3, 5, 6, 7, 7 -> 18, all old columns and files identical, integrity ok. The backup made before each upgrade restores into RC9. A small data set, by the command line, without a rollback.

## Portability of the data

See [PORTABILITY_REPORT.md](PORTABILITY_REPORT.md).

## Injected, not real

Audit insert failing (three of the four actions in the 507 finding), end of the process between steps (attachments (b), document deletion and replacement), read-only database, secure_delete=OFF. Everything else happened with the unmodified code; the full disks were real tmpfs mounts.

## Not examined

Database:

- Power loss and disks that lie about flushing; ext4/xfs/NFS and network volumes (only the container's disk and tmpfs); a file system that becomes read-only in operation (only the SQLite error was injected).
- ARM64, the target MacBook, databases above 281 MB, months of operation.
- Backup and restore as such (only: the content of an archive after a deletion, and the upgrade's own backup).
- Evaluation with documents (`Store`) after a kill; worker pool and notebook imports under load; Git repositories in workspaces.
- The page itself: statements about dialogs come from reading the JavaScript. The state after a stuck 'streaming' answer was not looked at in a browser.
- `airagctl` on a full disk (only `airag` commands).
- Older schemas than 9 with their own data; tests/unit.
- SQLite's published list of fixed errors against 3.40.1 (WAL corrections in particular): not looked up, worth doing because several connections write and checkpoint here.

Concurrency:

- Agent runs, backup/restore (other teams); containers and `docker stop` (`stop_grace_period`), power cut, full disk.
- Workers: broker only read; `workers/batch.py`, `providers/worker_pool.py` not reviewed; no kill of a worker or of the server with leased jobs.
- Kill during cross review, synthesis, the grounding check, a migration; evaluations of the application and from the command line under a kill.
- Stop exactly during the grounding check: only read. A visible (assisted) answer ends `complete`, a hidden (strict) one `cancelled`; no defect seen.
- `free_only` with several requests: only by the existing tests. Expiry of the reservations of a killed command: only read.
- The target laptop, slow disks, ARM64, real models. More than 60,000 passages. Several users under load.
- `VectorCache`: a load that began before `invalidate()` may put back old vectors until the index version changes (read, not reproduced, not in the findings).

Backup and recovery:

Physical machines, power loss, slow or failing disks, ARM64, Debian 13 and the versions of its Docker packages (its package site is blocked here), Compose older than 5.8, the stock Dockerfile, systemd at work, rootless Docker, the sandbox and its image in backup, move and upgrade,
other file systems than ext4, overlay and tmpfs, archives above 500 MB, `scripts/migration_drill.py` and `scripts/upgrade_drill.py` (read in part, not run; their helpers were used), encryption with age.
