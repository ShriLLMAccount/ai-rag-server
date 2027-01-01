# RC10D.2A: deletion and the search agree with each other

Second batch of corrections after the two reviews of RC9 (RC10A, "CLAUDE-", and RC10B, "CODEX-"). Built on RC10D.1, commit `8e006b2`. The findings themselves stand in the reports of the reviews and are not repeated here.
The rules that hold now: [OWNERSHIP_AND_DELETION.md](OWNERSHIP_AND_DELETION.md).

Everything below ran in a development container (4 vCPU, 16 GB, Linux, Python 3.13, SQLite 3.55 unless said otherwise) with simulated or scripted providers and invented texts. **Not run:** any provider outside, the target laptop, a real power
failure (the process was ended, the machine was not).

## The common cause

A document exists several times: as a file, a record, passages, vectors, words in the full-text index, vectors in memory, text in a prompt, a summary, a job, a citation. RC9 deleted and changed these one after the other, in separate steps,
and trusted the copy until somebody updated the index. Three rules replace that:

1. **One transaction** changes the record and everything made of it. Contents on the disk go afterwards, and what resists is said and tried again.
2. **The file counts, the index is a copy.** What a search finds is compared with its file before anybody gets it.
3. **What is sent is looked at once more when it leaves.**

## Findings

| Finding | State | Cause | What was done | Shown by |
|---|---|---|---|---|
| CLAUDE-035: deleted text in the full-text index and in new backups | **corrected** | FTS5 only marks a deletion; `VACUUM INTO` copies the old words | `core/forget.py`: the index is written anew in short steps, owed from the deleting transaction on; at a stop, and completely in the copy that becomes a backup | search byte by byte through the data directory, a new archive and an installation restored from it; reviewer's `fts_remains.py` 1/3 → 3/3 |
| CLAUDE-036, CODEX-03: workspaces of deleted projects stay and enter backups | **corrected** | errors of `rmtree` were ignored; the clean-up did not know workspaces | directories without write permission are deleted; the answer has `left` and `note`; the clean-up finishes what the audit log names as deleted; a backup leaves out what no project leads to, and names what is unclear | reviewers' `workspace_after_project_deletion.py` 0/3 → 3/3, `recovery.py residue`: restored from a new backup before, not any more |
| CLAUDE-039: attachments outlive every conversation | **corrected** for deletions from now on (with RC10D.1); **earlier ones are shown and deleted on request** | the record lost its conversation but stayed | `airag cleanup --dry-run` names them, `--unused-attachments` deletes them | integration tests |
| CLAUDE-040: attachment, summary, notebook job stay after a question was deleted | **corrected** | only the message was deleted | all three go in the same transaction. An attachment that another message uses stays, also in another conversation or an earlier version | reviewer's `message_deletion.py` 0/3 → 3/3 |
| CLAUDE-041: prompts for workers stay for a week | **corrected** | the text was kept with the ended job | the text goes when the job ends or its question is deleted; ended jobs lose it at the first start | reviewer's `worker_job_after_deletion.py` 0/1 → 1/1 |
| CLAUDE-045, CODEX-06: an interruption brings a deleted or replaced document back | **corrected** | three transactions | one; a replaced document is empty at once and waits for the index; what earlier versions left is found at the start | the process was ended before every single step, see below; reviewer's `recovery.py interrupted_delete`: 1 hit before, none now |
| CLAUDE-047: overwriting depends on how SQLite was built | **corrected** for what is deleted from now on; **earlier free pages** need the procedure in the rules | not asked for | `PRAGMA secure_delete=ON` on every connection | test, and with SQLite 3.40.1 and 3.55.0, whose defaults differ |
| CLAUDE-052: changed, renamed and deleted workspace files are found and cited as current | **corrected** | nothing compared the index with the files | comparison at each search, answer and view of sources; the application's own changes at once; others every hour. The pages, the search, the answer and a strict refusal say how many files wait | 81 tests; before each kind of change, in each way of searching, with and without vectors in memory |
| CODEX-11: vectors in memory miss a document that was just updated | **corrected** | memory was thrown away only at the end of a run | every change of passages raises the version of the index, in its transaction | reviewer's `rag_probes.py`: warm and cold agree |
| CODEX-15: same size and time hide a change | **corrected** where the file system keeps the time of the last change of a file (`ctime`) | only size and modification time were compared | `ctime` as well, then the content | the same script: `current` before, `changed` now |
| RC10D.1: `DELETE /api/files/{id}` takes an attachment from other conversations | **corrected** | no question was asked | 409 with their names, unless `anyway=true` | integration test |
| RC10D.1: a document that changes between the search and the storing or sending is used | **corrected** | only attachments were looked at again | passages, attachments, earlier messages and classes are looked at before storing and whenever a request leaves, both orders | integration tests with fixed order |

**Not corrected, and not meant to be here:**

* `interruptions.py` of RC10A has one more point that fails, before and now: while *another program* holds the write lock of the database, `/healthz` waits. That is no matter of deletion.
* `deletion_search.py` of RC10A: 0/6 → 5/6. The sixth is on purpose: the audit log keeps that a project was deleted, and under which file names things were done.
* CODEX-23 (a test, not the application), see below.

## Decisions

* **The option `secure-delete` of FTS5 is not used.** SQLite 3.40 (Debian 12, Python 3.11 image) does not know it, and with 3.45 an index that used it fails its own check. Writing the index anew with `merge` works everywhere and in steps of about 20 ms.
* **No run of the index starts by itself** after a change. It could send text to a paid embedding model. The old text goes at once, and the application says that the new one is waiting.
* **No migration.** The schema stays 18. That cleaning is owed is a row in `settings`, and its absence means "owed", so that data of every earlier version is cleaned once. RC10D.1 can still open the database.
* **What is ambiguous is shown, not deleted.** A workspace without a project can also come from a database that was exchanged.
* **The original stays in the answer.** Citations are part of an answer that was given; they are marked, not removed.
* **A comparison writes nothing** if the content is the same. The first form noted new times in the database; the installation drill on GitHub refused that, rightly, because a restore then changed user data.

## Changed code

New: `core/forget.py`. Main changes: `retrieval/service.py`, `core/files.py`, `core/conversations.py`, `core/chat.py`, `core/context.py`, `api/routes_chat.py`, `ops/backup.py`, `ops/datadir.py`, `workers/broker.py`, `workers/batch.py`, `cli.py`. Smaller ones: a hook in
`workspace/service.py`, `workspace/patches.py`, `gitops/service.py` and `sandbox/service.py` that tells the search about changes; `providers/registry.py`, `providers/worker_pool.py`; `db/database.py`; `airagctl`; five files of the pages.
Interface: new `left`, `note`, `pending_documents`, `?anyway=`; 409 and 410 where a source or a text is gone. **Database schema: unchanged (18).**

## Tests

| What | Before (`8e006b2`) | Now |
|---|---|---|
| New: `test_rc10d2a_deletion.py`, 36 | 32 failed, 4 passed | 36 passed |
| New: `test_rc10d2a_consistency.py`, 81 | 77 failed, 4 passed | 81 passed |
| New: `test_rc10d2a_interruptions.py`, 11 | 9 failed, 2 passed | 11 passed |
| The 72 tests of RC10D.1, unchanged | 72 passed | 72 passed |
| Everything except the browser, with the Docker sandbox | 3,921 passed, 16 skipped, 2 expected failures | 4,049 passed, 0 failed, 16 skipped, 2 expected failures, on `a5e189f` |
| The 20 tests of the browser, with the acceptance journeys | not run here before the work | 20 passed, on `a5e189f` |
| `ruff`, `secret_scan.py`, `build_notebooks.py --check` | clean | clean |

Of the 16 that are skipped, 14 need real models or servers and two need `shellcheck`; with it installed the 50 tests of `airagctl` passed. The two expected failures are those of RC10D.1. Compared with it only the 128 new tests differ (3,921 + 128 = 4,049). None was deselected
except the browser tests in the first row, which are the second.

**GitHub.** The first run (`e28f231`) refused the change of times in the database that is described above; it failed for RC8 data on x86-64 and ARM64. On `a5e189f` the installation, and the drills with data of RC8, RC7, RC6 and RC5, passed on
ARM64; the same job on x86-64 ended earlier, while Git fetched the old versions ("shallow file has changed since we read it"). On `de7ba07` (the same code)
five of the seven jobs passed: the browser (20), the installation and all drills on x86-64, the image, Python 3.11 (3,974 passed) and the scans. The drills on ARM64 passed too. The tests with Python 3.12 on x86-64 and ARM64 had one failure each (4,050 passed): the test of an interrupted backup expected at least
five steps and counted two. The application was right at both; the script was not good enough. It saw only the removal of temporary files, and how many of these there are depends on the version of Python. It counts the real steps of a backup now, 30 or
more, and restores what was made. The expectation was not lowered. The results for the commit that holds this text are on its page of GitHub Actions.

What passes before as well are safeguards: they show that the corrections do not delete or refuse too much. A few of the failures before have the reason that a function or a field does not exist there. No existing test was changed or skipped.

**Interruptions.** `tests/rc10d2a_crash.py` ends a real process (`_exit`, nothing is cleaned up) before every writing statement, every file that is flushed, gets its final name or is removed, and every entry of an archive, in eleven operations. Then it starts the application
again and looks: 215 ends with Python 3.13 and 211 with 3.12, no half state found, every operation could be repeated, a new backup was right. Of the 9 operations that fail on `8e006b2`, 7 leave a wrong state there; cleaning the index does not
exist there, and a move has only one step there and is right in this test. **At the same time:** five threads change things, two search, one indexes, one cleans; no search that began after a confirmed change returned the old text. The version before
returned it 138 to 191 times in each of three trials.

**Upgrade.** Data written by the code of RC9 (`9b72d87`) and of RC10D.1, with a half deleted document, a workspace left by a deleted project and one of unknown origin, then opened by the new code: 20 of 20 checks each, with backup and restore. The
old backup is the same byte for byte.

**SQLite 3.40.1 and Python 3.11** (`python:3.11-slim-bookworm`): the 128 new tests and the 72 of RC10D.1: 199 passed, 1 skipped because that image has no git.

## What it costs

`tests/rc10d2a_measure.py`: 1,200 workspace files and 250 uploads, 21,763 passages, 74 MB of database, built-in embedder. Median of three rounds, both versions at the same time on the same
machine. In brackets: the longest time that another connection waited for the write lock.

| | `8e006b2` | now |
|---|---|---|
| Index everything | 13.7 s (79 ms) | 13.9 s (59 ms) |
| Index again, nothing changed | 98 ms | 113 ms |
| Index again, 20 / 300 files changed | 347 ms / 4.3 s (80 ms) | 323 ms / 3.0 s (79 ms) |
| Search, keywords / hybrid | 9 / 14 ms | 14 / 22 ms |
| Search after 20 files were changed in the application | 8 / 20 ms | 8 / 27 ms |
| Search after 300 more were changed by hand, before the index is updated | 9 / 21 ms, **with the old text** | 16 / 149 ms |
| Write a file | 8 ms (9 ms) | 10 ms (12 ms) |
| Delete one uploaded document | 4.5 ms (8 ms) | 4.6 ms (4 ms) |
| Delete 230, one after the other | 1.28 s (54 ms) | 1.23 s (34 ms) |
| Clean the full-text index afterwards, in the background | — | 0.5 s (34 ms) |
| Backup | 3.7 s, 20.2 MB | 3.1 s, 17.3 MB |
| Delete the whole project | 1.1 s (1.0 s) | 0.9 s (0.8 s) |
| Size of the database at the end | 78.4 MB | 78.2 MB |
| Highest memory of the process | 232 MB | 260 MB |


* A search with hundreds of files that were changed by hand is slower, because it removes them and looks again; once, or until the index is updated.
* A search compares only what it found, at most some dozens of files, normally by their times alone.
* Cleaning the full-text index after a deletion reads and writes the whole index once, in short transactions, and then rests for 50 times as long as that took. It runs beside the normal work, and 18 MB of index took 0.3 s.
* Vectors of a project are read again after a change of its passages, and the old ones are in memory until then. That is the difference in memory.
* Deleting a large project holds the write lock for about a second, as before. It is one transaction on purpose.
* The target laptop is slower than this container; the order of size is what counts here. It was not measured there.

## The browser journey, step I (CODEX-23)

The helper `decide` in `tests/e2e/acceptance_walk.cjs` asks for the state of the run right after "Continue" was pressed. If the request `/resume` has not arrived yet, the state is still `PAUSED`; the helper returns without any decision, and the
test fails with "Cannot read properties of undefined (reading 'startsWith')". Shown on purpose: on `8e006b2`, with nothing changed but `/resume` held back for 1.5 seconds in the browser, step I fails with exactly this message (and step J after it, because it uses the same run). In the runs of
this batch without that delay it did not happen. The application is right, the run goes on. It is not corrected in this batch; the correction is one line that waits until the state is no longer `PAUSED`.

## What stays

* **This is not forensic erasure**, see the rules for what is not promised.
* Old backups keep what they had, and restoring one brings it back.
* What was sent before a deletion cannot be taken back.
* If a file changes in the moments between the last look and the bytes that leave, the text of a moment ago is sent. That cannot be closed without stopping every writer.
* `ctime` does not exist on every file system in the same quality (some network shares). There the index is only as good as size and time, until the next run with `force`.
* New content is found when the index has read it, not earlier.

## For the owner

1. Look at the changes and decide about merging. Nothing was merged and no pull request opened.
2. On an existing installation: make a backup, upgrade, `./airagctl cleanup --dry-run`, look at what belongs to nobody. If earlier deletions must also leave the live files: the procedure in the [rules](OWNERSHIP_AND_DELETION.md#an-existing-installation).
3. Decide how long old backups are kept; they are the longest living copy of deleted text.
