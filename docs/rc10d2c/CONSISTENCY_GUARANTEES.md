# What holds between the database and the files

SQLite can undo its own changes. It cannot undo a file that was written, moved or deleted, and no transaction covers both. Everything here follows from that.

## Guarantees

1. **What is stored only in the database is stored as a whole or not at all.** The audit entry of an action is in the same transaction wherever the action is one: projects, patches, deletions that can be undone.
2. **A project is created as a whole.** The folder and the first files are made inside the transaction of the record, and removed if it fails. A repetition after `rejected` makes one project, not two.
3. **"Nothing was changed" is said only if it is known.** Each transaction and each change to a file of a workspace is counted during the request. If a confirmation ends with a device error, the answer is "cannot be said". With "full" and "busy" SQLite guarantees that the
   transaction was not stored; with an input/output error it does not.
4. **No file is half written.** New content is written beside the old one, flushed, and then takes its place in one step.
5. **A patch changes all its files or none, as long as the server runs and files can be renamed.** Everything that needs room happens before the first file is touched ([PATCH_RECOVERY.md](PATCH_RECOVERY.md)).
6. **What somebody else has saved is not replaced and not removed**, by a patch, its undo, its recovery or an import of an archive, also if it is saved between two steps. Files change places and are looked at afterwards; what does not belong to the patch goes back, or is kept and named if something
   newer has its place. Putting back touches only the very file that the patch has placed: the same content is not enough. Where that cannot be known, the file stays and is named. A symbolic link in the place of a file is never followed. Limits: below.
7. **"Restored" means compared.** An original is an independent copy, and is used only if its digest is the one that was noted when the patch was proposed. Without a good original the undo refuses before it changes anything.
8. **No originals are deleted while a patch is not in order.** What the application cannot decide stays and is named.
9. **No model is asked before the question is stored, nor when its answer could not be kept at that moment.**
10. **A request that may have been paid for is never repeated by itself**: not after a failure of the storage, not after a restart.
11. **No answer, index or review stays "under way" while the server runs and nobody works on it.** An answer without a writer becomes `interrupted` when the conversation is opened, at the earliest after a minute.
12. **An audit entry that cannot be written is not dropped silently.** It waits in memory with its original time, is written to the log of the server at once, is named in the answer (`X-AIRAG-Incomplete: audit`), is counted on Admin → Status, and is stored when the storage takes it.
13. **Nothing of a user is deleted to make room**: no document, conversation, original of a patch or backup. Only remains of killed operations are removed by themselves, and folders that are empty, belong to no project and are older than an hour.

## Where they end

* **Audit entries wait in memory.** If the server is killed meanwhile they are missing from the audit log; the log of the server names them. Up to 5000 wait, up to 1000 of them about failed sign-ins of strangers; beyond that they are counted, and the number is stored.
* **An answer that waits for room is in memory too**, and is lost with a kill.
* **A confirmed change is flushed to the device** (`synchronous=FULL`, `fsync` of file and folder). Whether the device keeps its promise when the power fails depends on the device. No test here switches the power off.
* **The workspace belongs to the user, and no transaction covers it.** Several files of a patch change one after the other; a program that reads meanwhile can see some new and some old ones. After an undo that was stopped by somebody's change, a part of the files is as before and a part is not; the patch says which.
* **Moments that no program can close on a usual file system:**
  1. While somebody's file is moved away by mistake and goes back, its place holds the other file, or none if the patch deletes it, for some microseconds. A program that opens it exactly then sees that. If it saves, its version stays.
  2. A program that has a replaced file *open* and writes into it after the last look, writes into a file that is not in the project any more. After an applied patch this is noticed by the undo and kept; after a file of the patch was taken back, it is lost, as with any editor that saves by replacing.
  3. On file systems that cannot let two files change places in one step (`renameat2` with `RENAME_EXCHANGE`: old NFS, some FUSE file systems, not ext4, XFS, btrfs or tmpfs), the file is missing for a moment in each exchange. An interruption in it is put right at the next start. Without hard links either, files are told
     apart by number and content: a file that somebody saves later with the same content as the original or the new one, and that gets the freed number, is taken for it; and a new file is placed after a look whether the place is free.
  4. After a restore from a backup no file is the one of before. An interrupted patch is then taken back by content, and what is taken away is kept.

## Order of the steps, where it matters

| Operation | Order |
|---|---|
| Create a project | begin, record, audit entry, folder, files, confirm |
| Upload | content to `tmp/`, flush, final name, record (confirm). Without the record the content is removed at once, or after an hour |
| Apply a patch | claim (confirm); then copies of the originals, new contents and list in `patch-backups/`, flush; then the files change places, each looked at afterwards; then flush the folders; then all replaced files are looked at again; then `applied` with audit entry (confirm) |
| Delete for ever | the file, then the audit entry |
| A question | question, empty answer and title in one transaction (confirm); then provider and sources of the answer (confirm); **then the model is asked**; then the answer (confirm) |
