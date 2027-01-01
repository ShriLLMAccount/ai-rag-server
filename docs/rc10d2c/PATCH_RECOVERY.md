# A patch that was interrupted

## What the application does

Applying a patch has two parts.

1. **Preparing.** For each file the original gets a second name in `patch-backups/<patch>/` (a hard link, which needs no room for contents), the new content is written there, and a list with paths and rights is stored. If there is not enough room for all of it and for the record in the
   database, the patch is refused here. No file of the project was touched, and the patch stays a proposal: apply it again when there is room.
2. **Exchanging.** The prepared files are moved to their places one after the other, and the patch becomes `applied`. Moving needs no room for contents.

If the second part fails, the files are moved back, newest first. That needs no room either.

| You see | It means | What to do |
|---|---|---|
| 507, "not applied … All files are as they were before" | part 1 or 2 failed, everything is as before | make room, apply again |
| `failed`, "interrupted while applying (server restart); changes were rolled back" | the server was killed; its next start has put everything back | propose it again |
| `applying`, with a message that names files | some files could not be put back. They still have the content of the patch; all others are as before | nothing: the server tries it again every 20 seconds and at each start. **Put the files back** on the page tries it at once (`POST /api/projects/{p}/patches/{id}/finish`) |
| `failed`, "… changed in the meantime and were not touched" | somebody has changed these files after the patch wrote them. They were **not** touched | compare them with the patch and decide; the originals are in `patch-backups/<patch>/` |
| `failed`, "… there is no complete original to put back" | the original is missing or damaged | take the file from a backup |

Recovery can be interrupted and repeated as often as you like; it only touches files that hold exactly what the patch wrote.

## By hand

Only if the page cannot do it, for example because the database is lost. Stop the application first.

`patch-backups/<patch>/manifest.json` lists for each file its number `i`, the `path` in the workspace, `op` (`create`, `modify`, `delete`) and `mode`. `<i>.orig` is the original, `<i>.new` the new content if it was not moved yet.

```bash
python3 -m json.tool data/patch-backups/PATCH/manifest.json
```

```bash
diff data/patch-backups/PATCH/0.orig data/workspaces/PROJECT/path/of/the/file
```

Copy an `.orig` back only after you have looked at the difference: it may be your own later work. A file with `op: create` did not exist before.

## If `patch-backups/` and `workspaces/` are on two file systems

Then neither links nor moves are possible, and everything is copied. Preparing still comes first, so a full disk is still noticed before the first change. But **putting a file back needs room for that file** on the disk of the workspaces. If there is none, the patch stays `applying`, the files
are named, and it is finished when there is room. Keep both on one file system, as `data/` is by default.

## What is kept, and what goes

The originals stay as long as the patch can be undone, and always when its end is not clear (`applying`, or `failed` with files that were not put back). They go after an undo that has put everything back, when nothing was changed, and with their project. They are never removed to make room.

Rights: the executable bit is kept. Times are kept where the original is moved back, not where it is copied. Owner and extended attributes are not treated in any way.
