# Finding by finding

"Before" is commit `b754d85` (RC10D.2B). Each finding was reproduced there first, in a checkout of its own, with the reviewers' scripts unchanged and on file systems of a few megabytes in memory. Tests whose names begin with `test_defect_` fail on that commit; the few others hold on both, or
test something that did not exist ([DRILLS.md](DRILLS.md#tests-on-the-version-before)).

| Finding | Before | State |
|---|---|---|
| [CLAUDE-038](#claude-038) an almost full disk leaves a patch half applied | reproduced | **corrected** |
| [CLAUDE-042](#claude-042) after an orderly stop the server does not start on a full disk | reproduced | **corrected as far as possible**: it waits, explains, and starts by itself. It does not work without room |
| [CLAUDE-043](#claude-043) 507 says "nothing was partially saved" when something was | reproduced | **corrected** |
| [CLAUDE-044](#claude-044) an answer stays `streaming` although nobody writes it | the original cause was already corrected in RC9 (`6799445`); three remaining ways found | **corrected** |
| [CODEX-07](#codex-07) a project is created, 507 is reported, a repetition makes a second one | reproduced | **corrected** |
| [`/healthz` waits for the write lock](#healthz) | reproduced, two causes | **corrected** |
| [Found on the way](#found-on-the-way) | – | twelve more, corrected |

## CLAUDE-038

**Before.** With 0.9 to 1.5 MB free a patch to five files changed some of them, the answer was 507 with "nothing was partially saved", and the patch stayed `applying` until a restart. Undoing was refused (409).
**Cause.** Files were written one after the other, each needing room at that moment. The way back needed room as well, and so did writing down that it had failed.
**Now.** Everything that needs room is done before the first file is touched; exchanging and putting back only move files. A patch that the storage refuses stays a proposal. Where putting back fails all the same, the files are named, and the server tries again every 20 seconds and on request
([PATCH_RECOVERY.md](PATCH_RECOVERY.md)).
**Shown by.** `almost_full.py` of the review: 27 amounts of free space, before a mixture in several, now none. Its last check still prints DEFECT, because it expects the old contents after applying again; there is nothing to repair any more, so the patch is simply applied, as asked. Processes killed at every single step of applying, undoing, putting back and recovering, on one and on two file systems; drills C, D, E.

## CLAUDE-042

**Before.** `error: the database cannot be opened: disk I/O error`, and the process ends; its supervisor starts it again and again.
**Cause.** After an orderly stop SQLite has to create its two files beside the database again.
**Now.** The file system is asked. If it is full, out of files, or a quota is used up, the server stays, answers 503 with the reason, and goes on with the start when there is room. The commands `status`, `preflight`, `cleanup` say that this is no sign of damage, and `prune` and `cleanup` work meanwhile ([FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md)).
**Not promised.** Reading, or signing in, on such a disk before there is room. A reserve file that is given up in an emergency was considered and left to the owner, who has decided against one for now ([HANDOFF.md](HANDOFF.md#what-the-owner-has-decided)).
**Shown by.** Tests and drills J, K on a file system without a free byte and without free inodes; damage is still called damage. `start_on_full_disk.py` of the review still says "does not start", because it waits for a 200 of `/healthz` on the full disk.

## CLAUDE-043

**Before.** One sentence for every 507, whatever had happened.
**Cause.** The handler of the error did not know what the request had done.
**Now.** Each transaction and each change to a file is noted where it happens. The answer says nothing / a part, with names / cannot be said, and recommends a repetition only in the first case ([FAILURE_BEHAVIOR.md](FAILURE_BEHAVIOR.md)).
**Shown by.** 23 kinds of requests, each repeated with a failure at its first, second, … last storing step, for "full" and "device error". After each the database and all files are compared with those of before, and with what the answer claims.

## CLAUDE-044

**Before.** The cause in the review, a failing write right after the question was stored, was already handled in RC9. What was left: the one who asked disappeared between the stored question and the start of the answer; a failure between two writes showed `internal: OperationalError` or a 500; and a row that was left by an older version stayed until a restart.
**Now.** Question and start of the answer belong together and cannot be separated by a lost connection. If the storage refuses right before the model is asked, **it is not asked**, and the answer says so. An answer that cannot be stored is shown in full, marked as not stored, and stored later. A row without a writer becomes `interrupted` when the conversation is opened.
**Shown by.** A failure at every step of a question, streamed and not, with a count of what the model was asked; drills F and G with a model on this computer that counts.

## CODEX-07

**Before.** One project after the failure, two after the repetition.
**Cause.** Record, folder and audit entry were three steps, and the last one turned a success into an error.
**Now.** One unit. For actions that are no transaction, such as writing a file, a missing audit entry does not turn the success into an error any more: it waits and is announced.
**Shown by.** `recovery.py full` of the review: `invariant` false → true, projects after the repetition 2 → 1. Drills A, B.

## healthz

Two causes, neither of them that of the other findings. **First**, `/healthz` ran in the same pool of threads as requests that wait for the write lock. **Second**, and worse, storing a question or an answer waited for the lock on the event loop, which stopped *every* request.
**Now.** Health has a thread of its own and a limit of two seconds. Questions, answers and usage of providers are stored in threads. `/livez` and `/readyz` are new. Measured: [PERFORMANCE.md](PERFORMANCE.md#health-while-another-program-holds-the-write-lock).
**Left.** Steps of the coding agent, reviews, commands, indexing and the cost reservation still write on the event loop: another program that holds the lock for ten seconds can stop requests for that long while one of these runs. Changing them means changing the order in which costs are reserved, which is no narrow correction ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 9).

## The second review: SR-1, SR-2, SR-3

After the first submission (`40b56b4`) a second independent review found three ways in which a patch loses the work of somebody else. All three were reproduced at `40b56b4` through the interface of the real application, in a checkout of its own, before anything was changed; then the tests were written, then the correction.
"Somebody else" is a program that knows nothing of the locks of the application. A fourth case, the import of archives, was found by looking for the same assumption.

**What they had in common.** The code compared a file and then replaced or removed it, and took two files with the same content for the same file.

### SR-1

**An undo replaces what is saved while it goes on (P1).** All files were compared first, and then treated one after the other without a further look.
**At `40b56b4`.** `b.py` is saved after `a.py` was restored: 200, `reverted`, and the saved work is gone. If the patch had made `b.py`, the saved file is deleted. With a real second process that saves at random moments, many of 150 rounds lost what was saved last (`tests/rc10d2c_rivals.py`).
**Now.** The file is exchanged in one step of the kernel and looked at afterwards; what belongs to somebody else goes back. The undo stops there with 409, `partial`, and three lists: as before, still as the patch left them, changed by somebody. The patch stays `applied` and says the same. Originals stay, and repeating never replaces newer work.
No lock of the database is held meanwhile. What no program can close: [CONSISTENCY_GUARANTEES.md](CONSISTENCY_GUARANTEES.md#where-they-end).

### SR-2

**Taking a patch back removes files that it had not made (P1).** `_put_back` removed or replaced each file that had the content of the patch; that the patch had not come to it was known (`reached`) and used only for files with *other* content.
**At `40b56b4`.** Somebody makes `b.py` with exactly the proposed content before the patch comes to it: `stale`, "nothing was written", and `b.py` is gone. The same after a kill, where not even `reached` is known. Besides: a file that somebody had deleted at that moment was made again by the patch.
**Now.** The prepared file has a second name until the patch has come to its end. Only a file that *is* that one is taken back. Which file was reached is read from names that change in the same step as the file, so that a recovery after a kill knows as much as the running server. What cannot be known stays and is named.
**Also in the import of archives:** a failed import took back every file that it had placed, whatever somebody had done to it since, and replaced what had been saved between the copy and the exchange. Corrected with the same means; the original of a file that somebody has changed since stays beside it (`….before-import`).
Looked through as well: restoring from the bin (an undo, so corrected), granting single files of a patch (a patch of its own), work copies of the agent (nobody else works in them), restore of a backup (the server is stopped). Saving in the editor of the page: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 8b.

### SR-3

**Originals can change after the patch (P2; the loss is broader than reported).** `i.orig` was a second name of the file. Whoever had that open, or knew it under another name, changed the original too. For such originals the undo did not compare the digest.
**At `40b56b4`.** A program writes into the file that it had opened before: the undo puts that there and says `reverted`. The same with a hard link, and in the recovery after an interruption. The true original was nowhere any more, so this was a loss of data and not only a wrong message.
**Now.** `i.orig` is an independent copy, made and flushed before the first file is touched, with its room asked for. Every original is compared whenever it is used. What was written into the replaced file is kept and named. Without a good original nothing is touched, and nothing is called restored.

| Possibility | Room | Safe against later writing | Decision |
|---|---|---|---|
| Hard link, not compared (`40b56b4`) | none | no | wrong |
| Hard link, compared | none | it is noticed, but the original is gone | only for patches that an older version has applied |
| Refuse when the file has several names, or is open | none | no: nobody can see reliably whether a file is open | not chosen |
| Copy on write (`FICLONE`) | none until something changes | yes | not chosen now: only btrfs and XFS have it, none of them could be tested here, and the files of a patch are at most 5 MB each. Can be added in `safefs.keep` without any other change |
| **Independent copy** | the size of the originals, for as long as the patch can be undone | yes | **chosen** |

The advantages of the first submission stay: putting back and undoing need no room, also on a disk that is full; a patch that does not fit is refused before its first file.

### Found by GitHub in the correction itself

**After an interruption, an older version took the place of the newest (`5792084`, never released).** Somebody saves right before the exchange, the process ends, somebody saves again, the server starts. The recovery recognised "the original" by the number that its file had had. But the original has been an independent copy since SR-3, so its
file was gone after the first save, and the file system gave its number to the second one. The recovery took the newest version for the original and put the first one in its place. The newest was still in the folder of the patch, but not named, and the message said "not touched". The undo had the same mistake.
One new test met this, depending on which number the file system gave: it passed when it was written, and failed in all three long jobs on GitHub. **Now** the original has a second name as long as it matters, so that its number stays taken, and it must also have its content; an earlier version that cannot get its place is kept under a name
and given in the message. Tests arrange the number, so that they no longer depend on chance: after an interruption at every step, with a new file and with writing into the one that is there.
**The same in the import of archives:** the number of an imported file was given to the second file that somebody saved in its place, really and at the first attempt. With the same content, a failed import would have removed it. Corrected with the same means.

## Found on the way

1. A failed deletion (that can be undone) left its internal proposal behind.
2. A patch that stopped because of a device error became `failed` although it could be applied unchanged later.
3. A symbolic link in the place of a file: 500, and the patch stayed `applying` until a restart.
4. Originals of undone patches stayed for ever.
5. An index whose update broke off on a full disk was shown as "indexing" until a restart, was not compared with its files, and delayed the removal of deleted text.
6. A review whose step could not be stored stayed "running" until a restart; an answer that had arrived, perhaps a paid one, was lost.
7. Cancelling a run of the coding agent on a full disk was refused although nothing stood in its way.
8. A probe file that was left in `tmp/` by a kill was not cleaned up.
9. `preflight` and `status` called a full disk a database that cannot be opened.
10. An import that failed and could not be taken back was answered with 400, like a wrong archive. Found by putting mistakes into the code.
11. An answer that waited for room was not in the conversation when that was opened: the page showed an empty one that was "streaming", again and again. Found by looking at the page in a browser. Now it is there in full, marked "not stored yet".
12. **A finished review could lose a finding.** Opening a running review joins what was reported so far; if that took longer than the rest of the review, its incomplete list replaced the complete one, for good. The same gap is in `b754d85`. Seen because the browser test of the reviews
    failed once on GitHub (job 164699655959). Whether the changes of this batch to the order of writing in a review made it likelier was not measured. Whoever joins now looks again inside the transaction. `test_who_opens_a_running_review_does_not_take_away_a_finding` fails on both versions without the correction.
