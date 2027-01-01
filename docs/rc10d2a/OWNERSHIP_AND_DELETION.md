# Who owns what, and what a deletion takes along (RC10D.2A)

These are the rules that the code follows since RC10D.2A. If the code and this page say different things, one of them is a defect.

## Words

* **Belongs to**: goes with its owner.
* **Shared**: several things use it. It goes with the last one, and is handed over until then.
* **Made of**: can be made again from something else. It goes, or stops being used, as soon as its source is gone or different.
* **On its own**: stays when what it came from is deleted.

## The things

| Thing | Where | Kind | Rule |
|---|---|---|---|
| User | `users` | on its own | There is no deletion of an account in the interface, only locking it. |
| Project | `projects` | belongs to a user | Takes its workspace, documents, conversations, patches, specifications, runs and project memory along. |
| Conversation | `conversations` | belongs to a user, and to a project if it is in one | Takes its messages, summary, jobs, and the attachments that no other conversation uses. |
| Message | `messages` | belongs to a conversation | A question takes its answers and their earlier versions along. Later messages stay. |
| Attachment | `files`, kind `attachment`; `uploads/` | **shared** by the messages that name it, also in a conversation that goes on from another one | Goes with the last message that names it. Until then the record is handed over to a conversation that uses it. |
| Uploaded document | `files`, kind `document`; `uploads/` | belongs to a project | Goes when it is removed or replaced, or with the project. |
| Workspace file | `workspaces/<project>/` | belongs to a project | It is what counts. What the search knows is a copy. |
| Document record | `documents` | made of an upload or a workspace file | Never without its source. `pending`: the source is new or changed, and the index has not read it yet. |
| Passages, vectors | `chunks` | made of a document | Go with it or with its old content, in the same transaction. |
| Entries of the full-text index | `chunks_fts*` | made of passages | Not found any more at once. Their *words* leave the file a little later, see below. |
| Vectors in memory | — | made of `chunks` | Belong to a version of the index, which every change of passages raises. |
| Summary | `conversation_summaries` | made of messages | Goes with the first message that it covers. |
| Citations | in `messages` | belong to the answer | **Stay with the answer**, with the passage as it was shown to the model. The answer says whether its source has been changed, moved or deleted. |
| Notebook job | `batch_jobs` | made of a question | Its text goes with the question, also from later jobs of the same conversation that repeat it. That there was a job stays in the list. |
| Worker job | `inference_jobs` | made of a question | Its text goes when the job ends, or with the question. |
| Temporary files | `tmp/`, `*.partial` | belong to an operation | Removed by it, and otherwise by the clean-up. |
| Patch, and the files from before it | `patches`, `patch-backups/` | belong to a project | Go with the project. They are what "undo" needs, so they keep text of files that were changed or deleted. |
| Project memory | `project_memory` | on its own inside the project | An entry that was taken from a conversation stays when that conversation is deleted: a person has confirmed it as a statement about the project. |
| Audit log | `audit_log` | on its own | Says who did what, with names of projects and files but no contents. It is not deleted with them. |
| Backup | `backups/` | **on its own** | Never changed afterwards. What was deleted later is still in it until you delete the backup. |

## What each operation does

In every case the records change in **one transaction**. Files on the disk go after it: a file without a record is found by the clean-up, while a record without its file would be lost data. If a file cannot be removed, the
answer says how many (`left`, with a `note`), nothing uses them any more, no new backup takes them along, and the clean-up tries again at every start and every hour. `airag cleanup --dry-run` names them.

| Operation | Goes | Stays | Is refused, or asked first |
|---|---|---|---|
| Remove a document | record, passages, vectors, the file | answers with the passages that they show | asked in the page |
| Replace a document | the old file and its passages, at once | the document keeps its identity, and its stricter class | 404 if one of the two is gone. Until the index has read the new file, the search says that one document waits |
| Delete an attachment by `DELETE /api/files/{id}` (no page does this) | the file | the messages that name it | **409 with the names of the other conversations if they use it too.** `?anyway=true` deletes it for all |
| Delete a question or an answer | its versions, the summary that covers it, text of jobs, attachments that no message uses any more | later messages; an attachment that another message uses | asked |
| Delete a conversation | its messages and everything made of them, as above | conversations that go on from it, with their attachments | asked |
| Delete a project | everything that belongs to it | attachments that a conversation elsewhere uses: they are handed over and keep the stricter class | asked. 409 while something in it is running |
| Change, move or delete a workspace file, in the application, by a patch, an archive, Git or a command | old passages, at once | the document record; a moved file keeps its identity, so answers can say where it is now | as before |
| The same from outside the application | old passages, when a search, an answer or the hourly comparison touches them; until then they are not given out | | — |

**What this does not do on purpose.** An ordinary "delete" of a workspace file can be undone, so its text stays in the patch. "Delete it for good" (`forever`) leaves none. Deleting a document does not change answers that were given before.

## What is sent

Between the search and the moment in which a request leaves, things can change. So the sources are looked at again

1. before the question is stored (409, and nothing of it is stored),
2. whenever a request is about to leave, also for a repeated attempt, a next provider, or a worker that takes a waiting job (the answer ends with an error that says why, and no other provider is asked),
3. when a notebook job is downloaded (409).

Looked at are: passages (deleted, changed, moved, more confidential), attachments, earlier messages, and the class of the conversation and the project. **If the change comes first, the old text is not sent. If the request comes first, it has
been sent, and a deletion cannot take it back**: the answer stays with its citations, and they say what has happened to the source.

## How text leaves the disk

* **SQLite** overwrites deleted rows (`PRAGMA secure_delete=ON`, set by the application since RC10D.2A, whatever the SQLite in use has as its default).
* **The full-text index** only notes a deletion; the words stay in older parts of the index. The application writes these parts anew in small steps: from ten seconds after a deletion on, at an orderly stop, and at the latest after an hour of
  steady indexing. That it still has to is stored in the deleting transaction, so an interruption does not lose it. `airag cleanup` does it at once and says `deleted_text_in_search_index: removed`.
* **A backup** is written from a copy of its own, in which this is done completely, whatever state the running database is in. Of the files in workspaces it has only the passages that belong to the content which is in the same archive, compared by SHA-256. Size and time
  are not trusted. If a workspace is missing, its passages are not in the archive either, and the archive names the workspace. A restore does the same with archives of older versions; the archive stays as it is.

This is deletion **by the application**. It is **not forensic erasure**. No promise is made about: blocks that an SSD, a file system with copies on write, a snapshot or a virtual disk has kept; swap; backups and copies made before; what
a provider, a worker or a browser has received; and what somebody has copied. If that matters, use an encrypted disk and destroy the key.

## An existing installation

Nothing has to be migrated: the database schema stays 18. The first start does the following by itself, and a search works at once:

* documents whose upload is gone (from an interrupted deletion) leave the index;
* every workspace is compared with the index;
* remains of earlier deletions leave the full-text index;
* the text of worker jobs that have ended is removed;
* workspaces of projects that the audit log names as deleted.

It does **not** touch what it cannot explain. `airag cleanup --dry-run` (or `./airagctl cleanup --dry-run`) shows

* `workspaces_without_project`: no project leads to them, and nothing says that somebody deleted it. This also happens if a database was exchanged for an older one, and then the files may be wanted. A backup leaves them out **and names them**.
  Look at them, then delete them with `cleanup --unknown-workspaces`.
* `attachments_without_message`: no conversation and no message has used them for more than a day. `cleanup --unused-attachments` deletes them.

**If earlier deletions have to be out of the live files too:** versions up to RC10D.1 did not ask SQLite to overwrite. If their SQLite did not do so by itself (the one in the image and those of Debian and Ubuntu do), free pages of the
database can still hold old text. A backup does not take free pages along. So:

1. `./airagctl cleanup`, then `./airagctl backup`, and `./airagctl verify` the new archive.
2. `./airagctl restore` it. The former data is moved aside and not deleted; look whether everything is there.
3. `./airagctl cleanup --previous-data` deletes the former data. **After that no restore can be undone.**
4. Decide about older backups yourself. They hold what they held on their day, nothing deletes them because of a deletion here, and restoring one brings back what was deleted since.
