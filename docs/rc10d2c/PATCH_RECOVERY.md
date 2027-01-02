# A patch, an undo, and the work of somebody else

"Somebody else" is an editor, a command, another program, or a second person. It knows nothing of the locks of this application, and it can save at any moment.

## What the application does

Applying a patch has two parts.

1. **Preparing.** In `patch-backups/<patch>/` every original gets an independent copy, the new contents are written, and a list is stored. Each file system that will be written to is asked first whether there is room. If there is not, the patch is refused here: no file of the project was
   touched, and it stays a proposal. Apply it again when there is room.
2. **Changing places.** The prepared file and the one in the project change places in one step of the kernel. Then the file that came out is looked at. If it is not the one that the patch was made for, somebody has saved it at that moment: it goes back to its place, and the patch becomes `stale`.

If something fails in the second part, the files change places again, newest first. That needs no room and no new name.

An undo works the same way, one file after the other. If somebody has saved one of the files meanwhile, **the undo stops there**: that file stays as it was saved, and the answer names which files are as before the patch, which are still as the patch left them, and which one was changed.

| You see | It means | What to do |
|---|---|---|
| 507, "not applied … All files are as they were before" | part 1 or 2 failed, everything is as before | make room, apply again |
| `stale`, "files changed while the patch was being applied" | somebody saved one of the files. What they saved is there, everything else is as before | propose it again |
| `failed`, "interrupted while applying (server restart); changes were rolled back" | the server was killed; its next start has put everything back | propose it again |
| `applying`, with a message that names files | some files could not be put back. They still have the content of the patch; all others are as before | nothing: the server tries it again every 20 seconds and at each start. **Put the files back** on the page tries it at once (`POST /api/projects/{p}/patches/{id}/finish`) |
| `failed`, "… changed in the meantime and were not touched" | somebody has changed, saved again or deleted these files after the patch wrote them | compare them with the patch and decide; the originals are in `patch-backups/<patch>/` |
| `failed`, "… nothing shows whether this patch or somebody else has made it as it is" | the file has the content of the patch, but it is not provably its file. Only after a restore from a backup, or for a patch that an older version left | look at it and decide; the originals are there |
| `failed`, "… there is no complete original to put back" | the original is missing or damaged. What is there is kept | take the file from a backup |
| `applied`, "… changed while the patch was being undone" | the undo has stopped; the message names all files in three groups | keep the change, or make the file as the patch had left it, and undo again. Nothing newer is replaced however often you try |
| `applied`, "an undo was interrupted (server restart)" | the same, after a kill | undo again; the rest follows |
| "Kept on the server, because it may be the work of somebody" | a version lost its place to a newer one, or a program went on writing into a file that had been replaced | look at the named file. The application never removes it |

Recovery and undo can be interrupted and repeated as often as you like.

## How the application knows whose file it is

Not by the content: somebody can write the same. The names in `patch-backups/<patch>/` say what has happened to file number `i` of the patch, and they change together with the file, in the same step:

| Name | What it is |
|---|---|
| `manifest.json` | for each file `i`, `path`, `op` (`create`, `modify`, `delete`), rights, and the numbers of the files. It is called `undoing.json` while an undo is under way |
| `i.orig` | the independent copy of the original. Compared with its digest whenever it is used |
| `i.swap` | the file that is *not* in the project at the moment: before the exchange the new one, afterwards the very file that stood there before |
| `i.set` | a second name of the new file, until the patch is applied. Only a file that *is* this one belongs to the patch |
| `i.was` | a second name of the original, while the patch is being applied or undone. It keeps the number of that file from being given to a file that somebody saves later |
| `i.kept-1` … | somebody's file, see above |

| State of a file | How it is seen |
|---|---|
| not reached | `i.swap` is the same file as `i.set` (or, for a deletion, does not exist) |
| tried, and given up | the same as not reached: an exchange that took the wrong file is turned back |
| done | `i.swap` is the old file, and the one in the project is `i.set` |
| taken back | the same as not reached |
| not clear | anything else. It is not touched, and named |

## Writing into a file that is being replaced

A program that has a file **open** goes on writing into that file, wherever it lies by now. So does one that knows it under a second name (a hard link).

* *While the patch is applied*: all replaced files are looked at once more before the patch counts as applied. If one has changed, everything goes back, and the change is in its place.
* *After an interruption*: the recovery puts the old file back with everything in it, and the message says that it holds something newer than the original.
* *After the patch was applied*: `i.orig` is a copy and does not change. An undo restores from it, and what was written into the replaced file is kept as `i.kept-1` and named.

## By hand

Only if the page cannot do it, for example because the database is lost. Stop the application first.

```bash
python3 -m json.tool data/patch-backups/PATCH/manifest.json
```

```bash
diff data/patch-backups/PATCH/0.orig data/workspaces/PROJECT/path/of/the/file
```

Copy an `.orig` back only after you have looked at the difference: it may be your own later work. A file with `op: create` did not exist before. Patches that an older version applied have second names (hard links) as `.orig`; the application compares them too, and refuses if they have changed.

## If `patch-backups/` and `workspaces/` are on two file systems

Files cannot be moved from one to the other. What has to change places lies beside the projects then, in `workspaces/.airag-patch-<patch>/`, until the patch has come to its end. Applying and putting back need no further room there either. **An undo needs room for the originals on the disk of the workspaces**, asks for it first, and
changes nothing if there is none. What somebody writes into an already replaced file after the patch was applied is not kept in this case. Keep both on one file system, as `data/` is by default.

## What is kept, and what goes

The originals stay as long as the patch can be undone, and always when its end is not clear (`applying`, or `failed` with files that were not put back). They go after an undo that has put everything back, when nothing was changed, and with their project. They are never removed to make room. `i.kept-…` stays until the project is deleted.

**Room:** an applied patch keeps its originals twice, as a copy and as the replaced files. Until RC10D.2C's first submission it was once. Numbers: [PERFORMANCE.md](PERFORMANCE.md#a-patch-to-several-files).

Rights and times of a file are kept. An undo gives it the present time, so that a build notices. Owner and extended attributes are not copied; they stay where the replaced file itself is put back, which is the usual case.
