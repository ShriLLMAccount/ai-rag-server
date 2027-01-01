# What recovery costs

`tests/rc10d2b_measure.py`, in the development container (4 vCPU, 16 GB, Python 3.12.3). The versions ran in turn on copies of the same data, each step in a process of its own, nothing else was running. Time: median of five rounds, in brackets the fastest and the slowest. Memory and disk: the highest
value during the step, one further round.

* **Many small:** 6,000 workspace files and 2,000 uploads, about 4 KB each.
* **Large:** 40 uploads of 5 MB that cannot be compressed, 200 MB.

## Many small files

| | `6f8cabb` | now | Memory before / now | Extra disk before / now |
|---|---|---|---|---|
| Backup, with its check | 1.38 s (1.31–1.41) | 1.40 s (1.35–1.42) | 55 / 56 MB | 6 / 6 MB |
| Check of an archive | 0.44 s (0.44–0.45) | 0.46 s (0.44–0.47) | 49 / 49 MB | 1 / 1 MB |
| Restore over the present data | 0.89 s (0.88–1.06) | 0.92 s (0.90–1.13) | 49 / 50 MB | 35 / 34 MB |
| Trial of an upgrade (`--dry-run`) | 0.14 s (0.13–0.15) | 0.21 s (0.21–0.23) | 40 / 40 MB | 1 / 1 MB |
| Upgrade: recovery point and migration | 1.61 s (1.56–1.62) | 1.66 s (1.60–1.68) | 55 / 56 MB | 6 / 6 MB |
| Upgrade repeated after an interruption | 0.23 s (0.22–0.24) | 0.70 s (0.68–0.72) | 46 / 50 MB | 1 / 1 MB |

## Large files

| | `6f8cabb` | now | Memory before / now | Extra disk before / now |
|---|---|---|---|---|
| Backup, with its check | 5.05 s (5.01–5.08) | 5.08 s (5.01–5.13) | 31 / 31 MB | 209 / 208 MB |
| Check of an archive | 0.33 s (0.32–0.34) | 0.33 s (0.32–0.34) | 31 / 31 MB | 0 / 1 MB |
| Restore over the present data | 0.47 s (0.46–0.49) | 0.49 s (0.47–0.50) | 31 / 31 MB | 201 / 201 MB |
| Trial of an upgrade (`--dry-run`) | 0.13 s (0.13–0.14) | 0.29 s (0.29–0.30) | 40 / 40 MB | 1 / 1 MB |
| Upgrade: recovery point and migration | 5.21 s (5.19–5.38) | 5.30 s (5.14–5.60) | 31 / 31 MB | 209 / 209 MB |
| Upgrade repeated after an interruption | 0.17 s (0.17–0.18) | 0.66 s (0.65–0.68) | 31 / 31 MB | 1 / 0 MB |

## What is slower, and why

* **The trial of an upgrade** reads every upload once, to find out whether the backup would be complete *before* the application is stopped. It grows with the uploads: about 1 s for each GB here, more on a slow disk. The application runs meanwhile.
* **A recovery point that is used again** is read completely, twice: its own checksum, and every file in it. Before, only its existence was asked. That is the correction of CODEX-09. It happens only when an upgrade is repeated after an interruption, and it is still faster than a new backup.

## What is not

Backup, check, restore and the upgrade itself differ by 0.09 s at most, 1 to 4 percent, about as much as two rounds of the same version do. The checksum of every upload was computed before too; now it is compared as well. Memory does not grow with the size of files: 31 MB with 200 MB of uploads.

**`verify --trial-restore`** is new and takes as long as a restore, with room for everything in the archive.

**Not measured:** slow disks, the target laptop, tens of gigabytes. An earlier run of this comparison reported the memory of the program that started the steps (112 MB for each); the numbers above are those of the steps themselves.

## Many backups

`tests/rc10d2b_measure_many.py`, after the independent review: this version against `5eb0230`, each step in a process of its own, median of three rounds (fastest to slowest). One archive is 50 MB and is there many times under the names of other days. The files were in the memory of the system, so the disk is not in the numbers.

| | Backups | `5eb0230` | now | Memory before / now |
|---|---|---|---|---|
| List (also the one of the page) | 10 | 0.001 s | 0.001 s | 29 / 29 MB |
| | 100 | 0.003 s | 0.003 s | 29 / 29 MB |
| | 400 | 0.008 s (0.008–0.008) | 0.008 s (0.008–0.013) | 30 / 30 MB |
| `preflight` | 10 | 0.121 s (0.120–0.126) | 0.128 s (0.121–0.174) | 40 / 40 MB |
| | 400 | 0.131 s (0.127–0.133) | 0.127 s (0.127–0.153) | 40 / 41 MB |
| `prune 7`, the newest is complete | 10 | 0.54 s (0.54–0.56) | 0.63 s (0.61–0.65) | 30 / 32 MB |
| | 100 | 0.54 s (0.53–0.54) | 0.62 s (0.62–0.63) | 30 / 32 MB |
| `prune 7`, the 20 newest lack a file | 100 | 1.48 s (1.44–1.49) | 1.60 s (1.57–1.66) | 30 / 32 MB |

* **The list and the page open no archive.** They ask the file system for one more property of a file that they asked for before.
* **`prune` looks into the database of each archive that it relies on**, which it did before only for some: 0.09 s more for seven. How many it reads depends on how many it keeps, not on how many there are, unless the newest ones are incomplete: then it reads on to the newest complete one. In the worst case, when none is complete, it reads all, once a day with
  the timer. About 0.08 s for each 50 MB here, if the disk keeps up.
* **`export-backup`** reads the archive once more: as long as a `verify`.
