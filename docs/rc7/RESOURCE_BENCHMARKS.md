# Resource benchmarks

How much processor, memory, disk and time RC7 needs, and what changed since RC6 (`8ec0a6c`). RC7 is commit `a7dc3e7`, whose application code is the same as in `01e6b0d`.

**Result:** RC7 needs as much memory as RC6 and starts as fast. A backup takes about a third of the time or less, and twenty browsers at once get four times as many answers. Three things cost more: whatever is confirmed is now flushed to
the disk first (1 to 2 ms for an upload), backups of very many small files need more memory, and eight searches at once in 10,000 documents are 13 % slower.

## How it was measured

| | |
|---|---|
| Machine | a cloud development container, x86-64, 4 processors, 16 GB, Python 3.13. **Not the target laptop, not ARM64** |
| Programs | `scripts/bench_server.py` (the real server process, asked over HTTP, and the command line) and `scripts/bench_scale.py` (index, search and chat inside one process). Both use only what RC6 has too |
| Data | invented Markdown, Python and TOML files from a fixed seed, about 1.5 KB each; hash embeddings; answers from the simulated provider |
| Order | one after the other, nothing else was running. Round 1: RC6 first; round 2: RC7 first |
| Each number | median of 20 to 200 requests (5 for the simulated provider), of 5 starts, or of 3 backups. **Two numbers in a cell are the two rounds** |
| Raw data | [results/](results/) `bench-*.json`, with the slowest 5 % and the smallest and largest value |

```bash
python scripts/bench_server.py --tree PATH_TO_A_CHECKOUT --docs 0,1000,10000 --json server.json
python scripts/bench_server.py --tree PATH_TO_A_CHECKOUT --files 1000,20000,100000 --json files.json
python scripts/bench_scale.py  --tree PATH_TO_A_CHECKOUT --docs 100,1000,10000 --json scale.json
python scripts/bench_scale.py  --tree PATH_TO_A_CHECKOUT --turns 10,200 --json turns.json
```

What weakens the numbers:

* The two rounds of the **same** version differ too: most by less than 10 %, but one value in ten by more than 12 to 19 % for the server, 18 to 33 % for search, and 50 % for chat turns. Two rounds cannot prove a small difference. This page calls
  something faster or slower only if both rounds of one version are on the same side of both rounds of the other.
* The files were in the memory of the system. A backup or an index on a cold or slow disk takes longer.
* The server ran without its container. For memory inside one see [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md).
* A first comparison was thrown away, because RC7 was measured in a checkout without compiled Python files ([WORK_LOG.md](WORK_LOG.md)).

## Server

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| start until the first answer (s) | 0.79 / 0.79 | 0.75 / 0.84 | 0.71 / 0.81 | 0.75 / 0.85 |
| orderly stop (s) | 0.40 / 0.34 | 0.38 / 0.38 | 0.38 / 0.36 | 0.41 / 0.38 |
| memory when idle (MB) | 77 / 77 | 78 / 78 | 77 / 77 | 78 / 78 |
| memory after all this work (MB) | 108 / 107 | 108 / 108 | 159 / 159 | 159 / 160 |
| list of projects (ms) | 2.7 / 2.7 | 2.8 / 2.9 | 2.5 / 2.1 | 2.7 / 2.9 |
| list of conversations (ms) | 4.9 / 4.4 | 4.7 / 4.9 | 4.3 / 4.0 | 4.3 / 5.0 |
| hybrid search (ms) | 8.9 / 10.4 | 10.8 / 10.1 | 47 / 45 | 51 / 46 |
| read a file (ms) | 3.2 / 3.2 | 3.3 / 3.2 | 3.0 / 3.5 | 2.9 / 3.2 |
| write a file of 5 KB (ms) | 7.6 / 7.4 | 7.9 / 8.0 | 27 / 30 | 31 / 34 |
| **new conversation (ms)** | 3.0 / 3.2 | 3.4 / 3.4 | 2.5 / 2.6 | 3.4 / 3.6 |
| **upload of 100 KB (ms)** | 4.0 / 4.1 | 5.4 / 5.1 | 3.9 / 4.3 | 6.1 / 5.2 |
| **page of the administrator (ms)** | 7.0 / 8.3 | 3.3 / 3.0 | 33 / 33 | 4.6 / 4.3 |
| **20 browsers at once (answers per second)** | 57 / 54 | 223 / 241 | 58 / 57 | 222 / 220 |

* **Processor when idle:** 0 or 0.33 % of one processor in both versions. The counter has steps of 0.33 %, so this says "almost nothing" and no more.
* **Twenty browsers:** RC6 let every thread read at the same time, and they hindered each other. RC7 lets two read and the others wait.
* **Page of the administrator:** RC6 measured all files again for each view, RC7 every few minutes.
* An empty installation starts in 0.74 to 0.77 s and needs 78 MB. A new one with its first account takes 0.6 s.

## Backup and restore

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| data (MB) | 17.4 | 17.4 | 104 | 104 |
| archive (MB) | 5.3 | 5.1 | 20.7 | 18.7 |
| **backup (s)** | 2.8 / 2.8 | 1.0 / 1.0 | 22.9 / 20.7 | 6.3 / 5.1 |
| check of a backup (s) | 0.42 / 0.50 | 0.31 / 0.32 | 1.8 / 1.9 | 1.6 / 1.4 |
| restore on a new machine (s) | 0.46 / 0.54 | 0.41 / 0.46 | 2.0 / 2.7 | 1.9 / 1.8 |

RC7 does more in its shorter time: RC6 did not check its backup while making it, and left out links and empty directories.

**Many small files without an index** (one round, each step once) show the limits. Memory grows with the number of files, not with their size:

| Files | | RC6: time, most memory | RC7: time, most memory |
|---|---|---|---|
| 1,000 | backup / check / restore | 0.3 s, 29 MB / 0.2 s, 28 MB / 0.2 s, 28 MB | 0.4 s, 31 MB / 0.3 s, 28 MB / 0.3 s, 29 MB |
| 20,000 | backup / check / restore | 3.6 s, 59 MB / 1.1 s, 52 MB / 1.4 s, 51 MB | 3.7 s, 85 MB / 1.2 s, 61 MB / 2.1 s, 61 MB |
| 100,000 | backup / check / restore | 22 s, 198 MB / 4.1 s, 146 MB / 8.0 s, 146 MB | 18 s, 317 MB / 6.3 s, 208 MB / 10 s, 208 MB |

## Index and search, without HTTP

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| index from nothing (documents per second) | 360 / 357 | 392 / 342 | 355 / 347 | 389 / 339 |
| index again, nothing changed (s) | 0.06 / 0.06 | 0.05 / 0.05 | 0.42 / 0.45 | 0.48 / 0.47 |
| search by words (ms) | 7.1 / 8.2 | 6.9 / 7.8 | 50 / 51 | 50 / 52 |
| search by vectors (ms) | 1.6 / 1.6 | 1.0 / 1.8 | 6.3 / 8.2 | 6.9 / 6.8 |
| hybrid search (ms) | 9.5 / 9.8 | 7.9 / 7.5 | 54 / 72 | 53 / 70 |
| **8 searches at once (per second)** | 79 / 93 | 109 / 99 | 23 / 22 | 21 / 18 |
| most memory (MB) | 89 / 89 | 89 / 90 | 155 / 154 | 156 / 156 |

With 100 documents, eight searches at once are twice as fast (71 / 65 against 168 / 139 per second).

## Chat, without the time of the model

| | RC6, after 10 turns | RC7, after 10 turns | RC6, after 200 turns | RC7, after 200 turns |
|---|---|---|---|---|
| one turn (ms) | 18 / 36 | 28 / 31 | 37 / 59 | 48 / 56 |
| 8 chats at once (turns per second) | 48 / 44 | 49 / 43 | 50 / 44 | 52 / 43 |
| most memory (MB) | 117 / 115 | 116 / 117 | 131 / 128 | 130 / 131 |

One turn varies by a factor of two in the same version. No difference can be seen, and a small one would not have been seen either.

## The smallest profile

A container with 2 processors and 1.25 GB, which is what `init` gives on a machine with 2 GB:

| | |
|---|---|
| start | 3.3 s until `airagctl` says that it is healthy |
| memory when idle, without file cache | 56 MB |
| index of 5,000 documents | 15.6 s, at most 75 MB |
| hybrid search in them | 71 ms |
| 25 answers for 5 people at once | 9.4 s, provider simulated |
| backup, restore with `airagctl` | 3.0 s, 6.9 s |
| most memory in all this, with an upload of 20 MB | 166 MB of 1,280 MB; no process was killed for memory |

## What costs more than in RC6

| What | How much | Why, and why it stays |
|---|---|---|
| Whatever is stored: uploads, new conversations | about 0.2 to 2 ms each | Flushed to the disk before it is confirmed, so that a power cut cannot take it back. On a slow disk it is more |
| Memory for backup, check and restore of very many files | 100,000 files: 317 instead of 198 MB, 208 instead of 146 MB | RC7 keeps a record of every file and compares it. It still fits into the smallest profile |
| Check and restore of very many small files | 100,000 files: 6 instead of 4 s, 10 instead of 8 s | More is compared for each file, and a restore flushes everything before it exchanges anything. With the documents above they are not slower |
| Eight searches at once in 10,000 documents | 19.5 instead of 22.5 per second | Two threads read at a time. The same rule makes twenty browsers four times faster |
| Write a file; list of projects; index again with nothing changed in 10,000 documents | 0.3 to 3 ms; 0.1 to 0.8 ms; 0.04 s | Small, but in both rounds. The reason was not examined |

## What this means for the laptop

**These are expectations, not measurements.** With 16 GB, memory is no limit: the application used 160 MB with 10,000 documents. Its processor is several years older than this cloud machine, so indexing and backups will take longer;
nobody has measured by how much. `scripts/bench_server.py` gives the answer in a few minutes, and [../HARDWARE_VALIDATION_REQUIRED.md](../HARDWARE_VALIDATION_REQUIRED.md) says where to write it down.
