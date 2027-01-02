# What it costs

Measured, not estimated, in the development container (4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, SSD of the host), with nothing else running and the simulated provider. Not measured: the real computer of the owner, where a flush to the disk can take longer.

## A patch to several files

`tests/rc10d2c_patch_measure.py`: the first submission (`40b56b4`) and now, in turn, three times each with two rounds; each step is a process of its own. Median of the three, in brackets the lowest and the highest. "Taken back": the last step fails. "Recovered": the process had ended there.

| | | `40b56b4` | now |
|---|---|---|---|
| **100 files of 8 kB** | applying | 58 ms (54–62) | 79 ms (77–89) |
| | undoing | 29 ms (26–31) | **60 ms** (59–65) |
| | taken back / recovered | 24 / 28 ms | 49 / 53 ms |
| | room beside the project, prepared and applied | 0.8 MB | **1.7 MB** |
| **20 files of 200 kB** | applying | 220 ms (203–227) | 238 ms (223–260) |
| | undoing | 128 ms (119–137) | 174 ms (165–183) |
| | taken back / recovered | 97 / 116 ms | 125 / 143 ms |
| | room | 4.0 MB | **8.0 MB** |
| **5 files of 4 MB** | applying | 936 ms (910–988) | 1,014 ms (966–1,043) |
| | undoing | 562 ms (556–575) | 763 ms (715–799) |
| | taken back / recovered | 427 / 507 ms | 531 / 613 ms |
| | room | 20 MB | **40 MB** |

**The price.** The originals take twice the room, from the preparation until the undo (then nothing is left). Applying takes 8 to 36 % longer in this table, the ways back 21 to 109 %, most with many small files: every file is looked at, compared and flushed once more. In each case here it is less than a third of a second. Highest memory: unchanged (5, 46 and 201 MB above
the application itself; contents and differences of a patch are held in memory, as before). Preparing includes the copies and takes 41 instead of 32 ms, 26 instead of 20, 58 instead of 37.

Measured once more after the correction of what GitHub had found (the original gets a second name, which takes no room), three times two rounds: room and memory the same; 100 files of 8 kB 81 ms to apply and 57 ms to undo (`40b56b4` in the same run: 56 and 26), 20 of 200 kB 201 and 156 (192 and 114), 5 of 4 MB 906 and 691 (822 and 512).
Over both measurements applying takes 5 to 45 % longer, and the ways back 21 to 117 %.

Limits of these numbers: one container, one fast disk, files in the cache. On a disk that flushes slowly the additional flushes weigh more.

## The usual operations

`tests/rc10d2c_measure.py`. The two versions ran in turn, six times each with seven rounds. Median of the six medians, in brackets the lowest and the highest. "Lock": the longest time that another connection waited for the write lock.

| | `b754d85` | now | Lock before / now |
|---|---|---|---|
| Create a project | 5.1 ms (4.7–5.7) | 5.6 ms (4.4–7.1) | 1.9 / 1.8 ms |
| Write a file of 10 kB | 5.3 ms (5.1–5.5) | 5.3 ms (4.7–5.8) | 1.6 / 1.9 ms |
| Apply a patch to 20 files | 37.5 ms (36.9–38.2) | 36.6 ms (32.4–39.8) | 9.5 / 7.3 ms |
| Undo it | 34.8 ms (32.6–37.8) | **22.6 ms** (21.0–24.2) | – |
| Upload 1 MB | 10.1 ms (9.4–13.8) | 10.3 ms (8.8–11.8) | 1.8 / 1.9 ms |
| Question and simulated answer (fixed delays of the simulation included) | 247.0 ms (246.2–248.6) | 247.9 ms (247.5–249.4) | 1.9 / 2.6 ms |
| `/healthz` | 2.8 ms (2.6–3.1) | 2.5 ms (2.4–3.0) | – |
| Start | 723 ms (678–779) | 719 ms (676–913) | – |
| Start that puts back an interrupted patch of 100 files | 816 ms (804–979) | 756 ms (712–967) | – |
| Highest memory of the process | 122 MB | 122 MB | – |
| Room for the originals and contents of a patch to 20 files | 244 kB | 244 kB | – |

Creating a project now makes its folder inside the transaction. Everything except undoing a patch, which is faster because files are moved, is within the scatter.

**That table is of the first submission.** After the second review the same was measured again, `40b56b4` and now in turn, four times each with seven rounds. Changed are only the lines about patches: applying 33.0 → 39.6 ms (38.2–40.9), undoing 18.9 → 33.0 ms (32.4–34.2), which is again about what `b754d85` needed, a start that puts back
100 files 672 → 713 ms (688–724), room 244 → 484 kB. All others are within the scatter (project 4.1 / 4.2 ms, file 4.8 / 4.4 ms, upload 9.1 / 9.3 ms, question 245 / 246 ms, `/healthz` 2.3 / 2.3 ms, start 639 / 637 ms, 121 MB); the lock of the database is not held longer (5.2 / 4.0 ms while a patch is applied).

## Health while another program holds the write lock

The lock was held for a long time by a second program; the page was asked again and again. Slowest answer of `/healthz`:

| | `b754d85` | now |
|---|---|---|
| A question is to be stored meanwhile | 9.97 s | less than 0.01 s |
| An answer is being written meanwhile | 20.49 s | 0.25 s |
| Files, projects, patches, signing in meanwhile | at most 0.06 s | at most 0.06 s |

In drill O, with the real server and the lock held for 7 s: 128 looks, the slowest took 14 ms.

## After a full disk

| | |
|---|---|
| From "there is room" to the running server | 3.6 s (it looks every 3 s) |
| From "there is room" to stored audit entries and patches put in order | at most 20 s |
| From "there is room" to a stored answer | 2 to 30 s, depending on how long it has been waiting |
| Cost of the look every 20 seconds if nothing is open | one query to the database |
