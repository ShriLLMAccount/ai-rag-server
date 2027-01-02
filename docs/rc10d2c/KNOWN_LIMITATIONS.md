# What this does not do

## On a full disk

1. **No full service.** On a disk without a free byte nobody can sign in, and a server that was stopped does not work before there is room. Deletions in the database need some room too. Files can be deleted for ever, patches undone, backups pruned.
2. **An import of an archive that is *killed* in the middle leaves a part of its files.** A failure without a kill takes them back. Each file is whole, and importing again with "overwrite" completes it. The files that it had replaced until then are gone, as "overwrite" says.
3. **What waits in memory is lost with a kill**: answers and audit entries. The log of the server names the entries, not the texts.
4. A patch is refused if less than about 1 MB plus its contents and twice its record is free, also if it might just have fitted.
5. A file system that can only be read when the server starts ends it, with the reason. Waiting would hide a fault of the device. Docker or systemd then try again with growing pauses.
6. Quotas are noticed by failing, not by numbers. The server then looks again when 8 MB more are free, or every minute.

## Files

7. If `patch-backups/` and `workspaces/` are on different file systems, an undo needs room for the originals there, and what somebody writes into an already replaced file after the patch was applied is not kept ([PATCH_RECOVERY.md](PATCH_RECOVERY.md#if-patch-backups-and-workspaces-are-on-two-file-systems)).
8. An undone patch can leave empty folders that it had made. Originals of patches whose end is not clear are never removed by themselves; they go with the project. Git operations (commit, checkout, clone) are as safe as git: its own message is shown, and it is not said what was changed. An applied patch keeps its originals twice until it is undone or its project is deleted: about 1.7 MB for 100 files of 8 kB.
8a. Some moments in which another program works on the same file cannot be closed: [CONSISTENCY_GUARANTEES.md](CONSISTENCY_GUARANTEES.md#where-they-end). Git operations, and files that a command of the agent writes, are not protected this way.
8b. Saving a file in the editor of the application (`PUT …/files/content`), deleting and renaming it there were not part of the three findings. They compare the version first, if the page sends it, and replace then; between the two a few microseconds remain.

## Waiting for the database

9. Steps of the coding agent, reviews, commands, indexing and the reservation of costs still write on the event loop. (Decision of the owner: left for RC10D.3 and RC10D.6.) If another *program* holds the write lock while one of them runs, all requests, also `/healthz`, can wait for up to ten seconds for each write. Docker needs three failures in a row to call the container unhealthy, and does not restart it for that.
10. A very long transaction of the application itself is not interrupted. None was found that takes longer than a fraction of a second with the sizes that were measured.

## What was not tested

11. **No loss of power**, no real broken disk, no network disk, no real quota (the kernel here has none; its error was simulated), no btrfs or ZFS. "Killed" means SIGKILL: what the kernel has taken over is not lost. Full file systems were real: all drills in memory (tmpfs), six of them also on ext4 in a disk image.
12. **No real hardware.** x86-64 in a development container and on runners of GitHub, ARM64 on a runner. Not the MacBook.
13. No provider outside was asked, and nothing was paid.
14. No independent person has reviewed this batch.

## Known, and not part of this batch

15. CODEX-23: a test of the browser asks for a state too early ([../KNOWN_ISSUES.md](../KNOWN_ISSUES.md), 46).
16. The redesign of the passwords after a recovery ([../rc10d2b/SIGN_IN_AFTER_RECOVERY.md](../rc10d2b/SIGN_IN_AFTER_RECOVERY.md)) stays RC10D.3, like the findings about confidentiality.
