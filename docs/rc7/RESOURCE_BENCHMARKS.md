# Resource benchmarks

How much processor, memory, disk and time RC7 needs, and what changed since RC6 (`8ec0a6c`). RC7 is commit `bded2bb` (later only the sign-in was changed), with the two settings for the C library that its image has.

**Result:** RC7 needs as much memory as RC6 and starts as fast. A backup takes a third to a quarter of the time, and twenty browsers at once get four times as many answers. Three things cost more: whatever is confirmed is now flushed to
the disk first (0.5 to 1.6 ms), backups of very many small files need more memory, and eight searches at once in 10,000 documents are 11 % slower.

## How it was measured

| | |
|---|---|
| Machine | a cloud development container, x86-64, 4 processors, 16 GB, Python 3.13. **Not the target laptop, not ARM64** |
| Programs | `scripts/bench_server.py` (the real server process, asked over HTTP, and the command line) and `scripts/bench_scale.py` (index, search and chat inside one process). Both use only what RC6 has too |
| Data | invented Markdown, Python and TOML files from a fixed seed, about 1.5 KB each; hash embeddings; answers from the simulated provider |
| Order | four rounds, one measurement after the other, nothing else was running. Rounds 1 and 3 began with RC6, 2 and 4 with RC7 |
| Each number | median of 20 to 200 requests (5 for the simulated provider), of 5 starts, or of 3 backups. **A cell shows the median of the four rounds and, in brackets, the smallest and the largest** |
| Raw data | [results/](results/) `bench-*.json`, with the slowest 5 % and the smallest and largest value of every round |

```bash
export MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072   # as in the image; not for RC6
python scripts/bench_server.py --tree PATH_TO_A_CHECKOUT --docs 0,1000,10000 --json server.json
python scripts/bench_server.py --tree PATH_TO_A_CHECKOUT --files 1000,20000,100000 --json files.json
python scripts/bench_scale.py  --tree PATH_TO_A_CHECKOUT --docs 100,1000,10000 --json scale.json
python scripts/bench_scale.py  --tree PATH_TO_A_CHECKOUT --turns 10,200 --json turns.json
```

What weakens the numbers:

* The rounds of the **same** version differ by up to a third for short requests. This page calls something faster or slower only if all four rounds of one version are on the same side of all four rounds of the other. Such rows are **bold**
  if that holds for both sizes, and have a star if it holds for one.
* The files were in the memory of the system. A backup or an index on a cold or slow disk takes longer.
* The server ran without its container. For memory inside one see [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md).
* Two earlier comparisons were replaced. One had measured a checkout without compiled Python files. The other showed that two late corrections made some things slower; they were improved, and then these numbers were taken
  ([WORK_LOG.md](WORK_LOG.md)).

## Server

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| start until the first answer (s) * | 0.69 (0.69–0.70) | 0.73 (0.72–0.77) | 0.70 (0.64–0.71) | 0.72 (0.71–0.73) |
| orderly stop (s) | 0.36 (0.35–0.37) | 0.36 (0.35–0.38) | 0.36 (0.36–0.37) | 0.35 (0.35–0.37) |
| **memory when idle (MB)** | 77 | 78 | 77 | 78 |
| memory after all this work (MB) * | 107 (107–108) | 106 (106–107) | 159 (159–160) | 156 |
| index of all documents over the API (s) | 2.3 (2.1–2.5) | 2.4 (2.2–2.6) | 24.5 (23.2–25.4) | 24.7 (24.6–27.1) |
| list of projects (ms) | 2.2 (1.9–2.7) | 2.3 (2.0–2.6) | 2.2 (1.9–2.5) | 2.1 (2.0–2.5) |
| list of conversations (ms) | 3.7 (3.4–4.6) | 3.9 (3.5–4.5) | 3.8 (3.6–4.4) | 4.0 (3.8–4.5) |
| hybrid search (ms) * | 7.8 (7.5–8.0) | 9.0 (7.4–11.8) | 45.3 (43.2–46.0) | 46.3 (46.2–56.9) |
| read a file (ms) | 2.4 (2.3–2.4) | 2.6 (2.3–3.1) | 2.8 (2.2–3.1) | 2.5 (2.2–3.1) |
| write a file of 5 KB (ms) | 5.8 (5.7–6.6) | 6.4 (5.9–6.9) | 27.1 (25.8–27.5) | 26.5 (25.7–31.6) |
| new conversation (ms) | 2.4 (2.3–2.8) | 3.0 (2.6–3.3) | 2.3 (2.1–2.7) | 2.8 (2.5–3.2) |
| upload of 100 KB (ms) * | 3.2 (3.2–3.5) | 4.8 (4.3–5.1) | 3.5 (3.2–4.1) | 4.0 (3.9–4.8) |
| **page of the administrator (ms)** | 6.2 (6.0–6.2) | 2.8 (2.4–3.1) | 30.5 (25.3–31.3) | 3.2 (3.1–3.8) |
| **20 browsers at once (answers per second)** | 61 (60–63) | 248 (217–276) | 58 (58–62) | 265 (238–273) |

* **Processor when idle:** 0 or 0.33 % of one processor in both versions. The counter has steps of 0.33 %, so this says "almost nothing" and no more.
* **Twenty browsers:** RC6 let every thread read at the same time, and they hindered each other. RC7 lets two read and the others wait.
* **Page of the administrator:** RC6 measured all files again for each view, RC7 every few minutes.
* An empty installation starts in 0.7 s and needs 78 MB. A new one with its first account takes 0.5 s.

## Backup and restore

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| data (MB) | 17.4 | 17.4 | 104 | 104 |
| **archive (MB)** | 5.3 | 5.1 | 20.7 | 18.7 |
| **backup (s)** | 2.59 (2.51–2.63) | 0.90 (0.86–0.95) | 21.1 (20.7–21.5) | 4.9 (4.8–4.9) |
| **check of a backup (s)** | 0.40 (0.39–0.42) | 0.30 (0.30–0.31) | 1.66 (1.57–1.70) | 1.22 (1.15–1.29) |
| **restore on a new machine (s)** | 0.45 (0.44–0.46) | 0.39 (0.39–0.40) | 2.04 (1.86–2.69) | 1.80 (1.79–1.85) |
| **most memory of a backup (MB)** | 31 | 32 | 45 | 57 |

RC7 does more in its shorter time: RC6 did not check its backup while making it, and left out links and empty directories.

**Many small files without an index** show the limits. Memory grows with the number of files, not with their size (medians of the four rounds):

| Files | | RC6: time, most memory | RC7: time, most memory |
|---|---|---|---|
| 1,000 | backup / check / restore | 0.3 s, 29 MB / 0.2 s, 28 MB / 0.2 s, 28 MB | 0.3 s, 30 MB / 0.2 s, 28 MB / 0.3 s, 29 MB |
| 20,000 | backup / check / restore | 3.6 s, 60 MB / 0.9 s, 52 MB / 1.7 s, 51 MB | 3.3 s, 85 MB / 1.1 s, 61 MB / 2.2 s, 60 MB |
| 100,000 | backup / check / restore | 17 s, 199 MB / 4.3 s, 146 MB / 8.0 s, 146 MB | 18 s, 314 MB / 5.0 s, 209 MB / 9.9 s, 209 MB |

## Index and search, without HTTP

| | RC6, 1,000 documents | RC7, 1,000 documents | RC6, 10,000 documents | RC7, 10,000 documents |
|---|---|---|---|---|
| index from nothing (documents per second) | 433 (388–457) | 450 (418–481) | 414 (404–430) | 407 (404–422) |
| index again, nothing changed (s) | 0.04 (0.03–0.04) | 0.04 (0.04–0.05) | 0.40 (0.36–0.40) | 0.42 (0.38–0.44) |
| search by words (ms) | 6.3 (5.8–6.8) | 6.1 (6.0–6.2) | 48.0 (44.8–49.3) | 47.5 (46.1–49.7) |
| search by vectors (ms) | 1.2 (1.2–4.0) | 1.3 (1.1–1.4) | 5.8 (5.4–6.6) | 6.3 (5.6–6.5) |
| hybrid search (ms) | 7.2 (7.1–7.7) | 7.5 (7.1–7.7) | 52.6 (47.8–54.6) | 53.1 (50.4–54.9) |
| 8 searches at once (per second) * | 107 (106–116) | 110 (105–112) | 23 (22–25) | 20 (19–21) |
| most memory (MB) * | 89 (89–90) | 89 (88–89) | 155 (154–155) | 151 |

With 100 documents, eight searches at once are twice as fast (76 against 162 per second).

## Chat, without the time of the model

| | RC6, after 10 turns | RC7, after 10 turns | RC6, after 200 turns | RC7, after 200 turns |
|---|---|---|---|---|
| one turn (ms) | 20 (16–29) | 28 (24–33) | 39 (37–41) | 39 (37–46) |
| one turn, strict mode (ms) | 19 (15–25) | 21 (17–26) | 34 (32–41) | 34 (30–36) |
| 8 chats at once (turns per second) | 55 (53–57) | 54 (50–56) | 55 (51–57) | 55 (54–59) |
| **most memory (MB)** | 117 (115–119) | 111 (110–112) | 132 (131–132) | 120 (118–122) |

One turn varies by a factor of two in the same version, so a small difference would not have been seen.

## The smallest profile

A container with 2 processors and 1.25 GB, which is what `init` gives on a machine with 2 GB:

| | |
|---|---|
| start | 3.0 s until `airagctl` says that it is healthy |
| memory when idle, without file cache | 56 MB |
| index of 5,000 documents | 12.5 s, at most 75 MB |
| hybrid search in them | 47 ms |
| 25 answers for 5 people who sign in at the same moment | 9.2 s, provider simulated; at most 161 MB |
| backup, restore with `airagctl` | 3.0 s, at most 128 MB; 6.9 s, at most 95 MB |
| most memory in all this, with an upload of 20 MB | 161 MB of 1,280 MB; no process was killed for memory |
| 60 sign-ins at the same moment | at most 142 MB, the slowest took 3.0 s. **RC6: 1,124 MB, and with wrong passwords the server was killed** |

Measured with commit `ac433a6`; memory without file cache, read about 100 times per second. An earlier table said 166 MB: it had looked only once per second and missed peaks of 260 MB. They were the check of passwords, which takes 32 MB
each time on purpose; two run at a time now. Raw data: [results/minimal-profile.json](results/minimal-profile.json).

## What costs more than in RC6

| What | How much | Why, and why it stays |
|---|---|---|
| Whatever is stored: uploads, new conversations | 0.5 to 1.6 ms each | Flushed to the disk before it is confirmed, so that a power cut cannot take it back. On a slow disk it is more |
| Memory for backup, check and restore of very many files | 100,000 files: 314 instead of 199 MB, 209 instead of 146 MB | RC7 keeps a record of every file and compares it. It still fits into the smallest profile |
| Check and restore of very many small files | 100,000 files: 5.0 instead of 4.3 s, 9.9 instead of 8.0 s | More is compared for each file, and a restore flushes everything before it exchanges anything. With the documents above they are faster than in RC6 |
| Eight searches at once in 10,000 documents | 20 instead of 23 per second | Two threads read at a time. The same rule makes twenty browsers four times faster |
| Start of the server | 0.02 to 0.04 s | It looks at the data directory and at what a restore left to do |

## What this means for the laptop

**These are expectations, not measurements.** With 16 GB, memory is no limit: the application used 160 MB with 10,000 documents. Its processor is several years older than this cloud machine, so indexing and backups will take longer;
nobody has measured by how much. `scripts/bench_server.py` gives the answer in a few minutes, and [../HARDWARE_VALIDATION_REQUIRED.md](../HARDWARE_VALIDATION_REQUIRED.md) says where to write it down.
