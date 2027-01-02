# Injected faults and drills

What is **real**: file systems of a few megabytes that are full or have no inodes left, processes ended with SIGKILL or `_exit`, SQLite, files, the server and the commands as processes of their own. What is **simulated**: an error that a drill or a test raises instead of the kernel (input/output error, quota, a refused
audit entry alone), and the model, a small program on the same computer that counts what it is asked. No disk of the development container was filled, nothing went outside.

## Fifteen drills

`scripts/storage_drill.py`, about one minute; on GitHub on x86-64 and ARM64. Each ends with a look at everything that is stored: contents, duplicates, missing files, files without an owner, leftovers in `tmp/`, states that do not end, and how often the model was asked.

| | Drill | | Result |
|---|---|---|---|
| A | Creating a project is killed, at three moments | killed | not there, and made by the repetition; after the confirmation: there, whole |
| B | The project is stored, its audit entry is refused | simulated | refused together; the repetition makes one. A file is confirmed, the missing entry is announced and written later |
| C | A patch to six files does not fit | really full | refused 6 times with all files as before; applied with 5 MB free; never a mixture |
| D | The way back has no room, or stops | really full, and simulated | undoing needs no room for contents. With a device error 3 files are named, and one click puts them back |
| E | The server is killed while it applies a patch, and while it recovers | killed | all files as before after each of five moments, also with the recovery itself killed; then applied |
| F | The question is stored, the answer cannot begin | simulated | refused as a whole, or "was not asked"; the model was asked once, for the question that went through |
| G | An answer is interrupted | killed, and really full | `interrupted`, not asked again; on the full disk shown in full and stored later; asked once |
| H | An upload is killed before and after its record | killed, and really full | not there, or there with its content; refused without a remainder |
| I | A file is deleted, its audit entry is refused | simulated | refused as a whole if it can be undone; for ever: done, the entry is announced and written later |
| J | Start on a full disk after an orderly stop | really full | 503 with the reason, the same process, goes on 3.6 s after there is room |
| K | The same after a kill | really full, killed | the same |
| L | Backup and restore without room | really full | refused; the data and the only backup are untouched; with room that backup restores everything |
| M | Work after room was made | really full | five kinds of requests refused as a whole, then all done, without a restart |
| N | Four clients compete for the last room | really full | of 240 requests 35 were confirmed and are there, 205 were refused and are not there (the split differs from run to run) |
| O | Health while the database is locked for 7 s | real lock | 128 looks, the slowest 14 ms; project and question went through afterwards |

**All 15 passed** in one run. C, D, J, K, M and N also on **ext4** in a disk image (`AIRAG_DRILL_FS=ext4`, as root, only here).

The **twelve drills of RC10D.2B** (`scripts/recovery_drill.py`) were run again: 12 of 12.

## Every step

| | Real or simulated | Extent | Result |
|---|---|---|---|
| The same, and before the next start somebody makes by hand what the patch had not done yet (same content, new files), or saves all its files again without a change, or deletes them | the same | 357 steps, three times each: 1,071 ends | every one of these files is still there, still the same file; what was deleted stays deleted |
| Somebody saves right before a file is moved, and the process ends after each change of a name from there on; applying, taking back, undoing; files changed, made and deleted; also without an exchange in one step and without hard links | ended by an exception that nothing catches | 27 combinations, every step | what was saved last is in its place after the next start, also if somebody saves once more after the end and that file gets the number of the original; an earlier version that the application had in its hands is kept and named |
| A patch is applied, undone, put back after a failure, recovered at a start; on one and on two file systems | process ended with `_exit` before each write, flush, link, exchange, move and removal | 353 steps, each once alone and once with an edit by somebody else in between: 706 ends | always all files as before or all as after; never a mixture, never a lost original |
| 23 kinds of requests | the statement or file operation fails, and so does everything after it; "full" and "device error" | every step of each | what the answer claims is what is stored; a repetition after `rejected` does it once |
| A question, streamed and not | the same | every step | the model is asked at most once; a given answer is never lost; no answer stays "being written" |
| Updating the index, a review by several models | the same | every step | ends with a state; nobody is asked twice |
| Uploads, archives, patches, backups with a few kB more or less | really full | see `test_rc10d2c_small_disk.py`, `test_rc10d2c_patches.py` | no half file, nothing left in `tmp/` |

**In the browser** (`test_what_the_page_says_when_the_storage_refuses`, simulated): a patch that stops half way names its file, the button fails as long as nothing can be moved and then puts it back; a saved file with a missing audit entry; an answer that is not stored is shown, marked, still there after reloading the page, and stored when there is room.

Negative controls: with room, and without a fault, each of these goes through. Damage of the database is still reported as damage and not as a full disk.

## A second program that really saves

`tests/rc10d2c_rivals.py`: two processes, the real kernel, nothing arranged. In each of 150 rounds one program saves a file at a random moment while a patch to 25 files is applied and undone.

| | `40b56b4` | now |
|---|---|---|
| Rounds in which the version that was saved last is nowhere any more | 24 and 31 of 150, in two runs | 0 of 150, in both |

## Tests on the version before

The new test files were run unchanged on `b754d85`:

| File | Tests | Fail there | Why |
|---|---|---|---|
| `test_rc10d2c_outcomes.py` | 57 | 49 | "nothing was partially saved" although something was; a second project after the repetition; a success reported as 507; 400 or no statement for files that were changed in part; reading refused on a full disk |
| `test_rc10d2c_patches.py` | 22 | 18 | mixtures of old and new files, `applying` until a restart, later edits called restored, a link gives 500, folders and proposals left behind |
| `test_rc10d2c_answers.py` | 15 | 15 | an error without a statement, a model asked although nothing could be kept, `streaming`, `indexing`, `running` that do not end, a paid answer lost, the server blocked for 10.3 s |
| `test_rc10d2c_small_disk.py` | 10 | 9 | the server ends with "disk I/O error"; mixtures; a full disk called damage |
| `test_rc10d2c_health.py` | 13 | 11 | no `/livez`, `/readyz`, `storage`; the page waits for the device |
| **Together** | **117** | **102** | |

88 of the 102 show a wrong behaviour (`test_defect_…`). The other 14 fail because they test something that did not exist there, for example the order of waiting audit entries; they say nothing about the older version. One more test, in `test_rc9_reviews.py` (a finished review loses a finding), fails there as well. 15 hold on both: seven kinds of requests that were one transaction already, and controls.

The tests of the second review, unchanged on `40b56b4`: of 285 in `test_rc10d2c_independent.py` 257 fail, and the one about two real file systems in `test_rc10d2c_small_disk.py` fails. Most run three times, on the real file system and on two imitated ones that lack a step of the kernel; `40b56b4` does not use that step, so for it
these are one case and not three. Ten fail only because they test something that did not exist there (the room for copies, the part beside the workspaces, versions that are kept).

## Do the tests notice a mistake?

`tests/rc10d2c_mutations.py` puts 53 mistakes into a copy of the code, one at a time. **53 of 53 are noticed.** 20 of them are corrections of SR-1 to SR-3 that look right and are not: looking before and not after; keeping what was taken by mistake instead of giving it back; telling files apart by content; hard links as originals; originals that are not compared. Two of these were not
noticed at first. In one a second check caught the mistake, so the wrong place had been chosen; the other showed that the test of the room did not test the room for the originals. In the first run of the 33 older ones four were not noticed:

* *Changes of files are not noted*: no test had a failure after a change of files alone. Looking for one showed a mistake: an import that could not be taken back was answered with 400, like a wrong archive. Corrected; two tests.
* *The end of a stream does not say that the answer is not stored*: a test now.
* *The end of an answer is stored on the event loop*: another write that waited before it hid that; now there is a direct test.
* *A model is asked although its answer cannot be kept*: the mistake itself was written wrongly; then a check was missing, too.

## Scripts of the reviewers

Unchanged, on both versions, each on its own small file system.

| Script | `b754d85` | now |
|---|---|---|
| RC10B `recovery.py full` (CODEX-07) | invariant broken, 2 projects after the repetition | holds, 1 project |
| RC10A `almost_full.py` (CLAUDE-038, -044) | a mixture at 20 of 27 amounts of room, 24 patches stay `applying` | 27 amounts: no mixture, no answer stays; **one DEFECT line that is none any more**: it expects the old files after "apply again", and the patch is applied, because nothing stood in its way |
| RC10A `start_on_full_disk.py` (CLAUDE-042) | the process ends with "disk I/O error" | waits with 503. **Still says DEFECT**, because it waits for a 200 on the full disk, which is not possible |
| RC10A `startup_and_pragmas.py` (CLAUDE-043) | 507 three times although file, document and project were stored | ends with a `KeyError`: it looks for an error text in an answer that is now a success. Its two other DEFECT lines (room inside the database file, deleting a review) are the same on both and not part of this batch |
| RC10A `long_transaction.py` | `/healthz` waits 1.05 s while a large project is deleted | passes |
| RC10A `storage_full.py`, `interruptions.py` | 20 of 20, 9 of 9 | the same |
| RC10A `concurrency_and_kill.py` | 4 of 5 (two processes index at once: 409) | the same; not part of this batch |
