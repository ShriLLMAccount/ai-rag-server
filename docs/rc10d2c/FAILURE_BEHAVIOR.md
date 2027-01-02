# What happens when the storage fails

For whoever reads an error message, writes a client, or looks after the server. What is promised and why: [CONSISTENCY_GUARANTEES.md](CONSISTENCY_GUARANTEES.md).

## The five ways in which a request can end

| | Status | `outcome` in the answer | What was changed | Repeat it? |
|---|---|---|---|---|
| 1 | 507 (full, quota), 503 (not writable, busy) | `rejected` | nothing | yes, when the cause is gone |
| 2 | 200 | – | everything that was asked for | – |
| 3 | 200, header `X-AIRAG-Incomplete: audit` or `answer` | – | everything that was asked for; what is named in the header is not stored yet and waits in the memory of the server | **no** |
| 4 | 507, 503, 500 | `partial`; `made` (kind and id), `files` | a part, which is named | **look first** |
| 5 | 503 | `unknown` | nobody can say: the device reported an error while the change was being confirmed | **look first** |

`rejected` is claimed only if nothing at all was noted that the request has made permanent. Every transaction and every change to a file of a workspace is noted
where it happens (`backend/airag/outcome.py`), not where the message is written, so that a new kind of request cannot forget it.

The page shows the texts as they are. For way 3 it says at most once a minute that an entry is missing. After ways 4 and 5 it does not send a question again by itself.

Old clients: the field `detail` is still a text, and the status numbers are those of before. `outcome`, `made`, `files` and the header are new. The sentence "nothing was partially saved" does not exist any more.

## By operation

"Full" means that SQLite or the file system refuses; "device error" means an input/output error.

| Operation | Full | Device error at the worst moment | Killed |
|---|---|---|---|
| Create a project, the sample project | nothing is there: record, folder, files and audit entry are one unit | `unknown` at the confirmation; its folder stays then | there as a whole or not at all. An empty folder can stay; it is removed after an hour |
| Delete a project | refused, or deleted; files that could not be removed are named in `left` and tried again | same | the record decides; the files go at the next start |
| Write, create, rename a file | refused; the old content stays | the file is there and the audit entry waits (way 3) | old or new content, never a mixture |
| Delete a file (can be undone) | refused; the file is there | refused; the file is there | there, or deleted and can be brought back |
| Delete a file for ever | works, because it needs no room; the audit entry waits | same | there or not |
| Upload | refused; nothing stays of it | `unknown` at the confirmation | there as a whole, or not. Content without a record is removed after an hour |
| Import an archive | refused, and what was written is taken back; otherwise `partial` with names | same | **a part can be there** ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 2) |
| Replace a document | the old one or the new one, never both, never none | same | same |
| Update the index | 507; what was indexed stays; the state becomes `interrupted` within half a minute after there is room | same, 503 | goes on at the next update |
| Propose a patch | refused; no proposal stays | same | there or not |
| Apply a patch | **refused before the first file is changed**; it stays a proposal | files are put back; if that fails: `partial` with names, and the server goes on trying. A file that somebody else has changed meanwhile is not touched, and named | all files as before, patch `failed` ([PATCH_RECOVERY.md](PATCH_RECOVERY.md)) |
| Undo a patch | works: the originals are moved, not copied | `partial` with names. If somebody saves one of the files meanwhile: 409, `partial`, and the undo stops before that file | can be repeated; the next start says how far it came |
| Ask a question | refused as a whole; **no model is asked** | same | question and answer are both there, or neither |
| – the model is about to be asked, and its answer could not be kept | the answer ends with "… was not asked"; the question is stored | same | `interrupted`; nobody is asked again by itself |
| – the answer is complete and cannot be stored | it is shown in full, marked "not stored yet" (`stored: false`), and stored when there is room | same | **lost** if the server is killed before there is room |
| Stop an answer | works | works | – |
| A review by several models | answers that arrived wait in memory and are stored; the review ends with a state | same | a step at a provider outside waits for you; it is not asked again by itself |
| The coding agent, commands, evaluation, worker jobs | as before this batch: the last stored state holds; a request that may have been paid for is not repeated by itself | same | same |
| Sign in | **refused on a completely full disk**: a session has to be stored | 503 | – |
| Read, search, download, use an existing session | works | works as far as the device can be read | – |
| Create a backup | refused early (100 MB stay free); nothing stays of it | same | the unfinished file is removed at the next start |
| Delete backups (`prune`) | works. The last complete one is never deleted | – | – |
| Restore | refused before anything is moved | same | finished at the next start, or not begun |
| Start | the server answers 503 with the reason and goes on by itself when there is room ([FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md)) | ends with the reason | – |

## Three pages for supervision

None of them needs a sign-in, writes to the database, or waits for whoever writes. Each answers within about two seconds, also if the device hangs.

| Page | Question | 200 | 503 |
|---|---|---|---|
| `/livez` | Does the process answer? | always | never |
| `/healthz` | Can the database be read? | `{"ok": true, "version": …}`, as before | `{"ok": false, …}` |
| `/readyz` | Can something be stored? | `{"ready": true, "database": "ok", "storage": "ok" or "low"}` (`low`: below 2 GB) | `database`: `unreadable`, `no_answer`, `not_opened`; `storage`: `full`, `no_files`, `read_only`, `not_writable`, `unreachable`, `no_answer` |

* **Restart on `/livez` only, if at all.** A restart makes no room on a disk, and it loses what waits in memory.
* **The health check of the container stays on `/healthz`.** With a full disk a running application is healthy by that question: it reads, shows and explains. Docker does not restart an unhealthy container in any case.
* **Let a monitoring system ask `/readyz`** and tell a person.

`/readyz` tries at most every ten seconds whether 4 kB can be written to `tmp/`, because a quota and a broken device do not show in the numbers of the file system.
