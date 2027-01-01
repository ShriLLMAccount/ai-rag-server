# What it costs

Measured, not estimated, in the development container (4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, SSD of the host), with nothing else running and the simulated provider. Not measured: the real computer of the owner, where a flush to the disk can take longer.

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
