# Performance

Frozen commit `9b72d87`. Measured on a shared cloud machine: 4 virtual x86-64 processors, 15.7 GB of memory, virtual disk, Python 3.12.3, with nothing else running.
**These times must not be carried over to the laptop.** Its processor is older, Turbo Boost is off, its disk is another one. What carries over is the shape: what grows with what, and how much memory is needed.
Two values with a slash are the middle value and the 95th percentile (for start, idle, backup and restore: the middle and the largest of the repeats).

## Verdict

| Question | Verdict |
|---|---|
| Is the application itself small enough for a computer with 16 GB? | PASS: about 80 MB when idle, below 200 MB in all work with up to 10,000 documents |
| Does it stay quick with 1,000 and 10,000 documents? | PASS |
| 100,000 documents | CONDITIONAL PASS: possible, search 0.3 s; more than 50,000 files in one workspace are silently left out (CLAUDE-108) |
| Speed with a language model | decided by the model, see below; the application adds some hundredths of a second, up to 0.3 s after 1,000 questions in one conversation |
| The laptop | INSUFFICIENT EVIDENCE |

## Search and index by number of documents

Generated files of about 1.5 KB, vectors of the built-in hash embedder; the project's script `scripts/bench_scale.py`.

| Documents | Passages | First index | Index again, nothing changed | Keyword search, ms | Hybrid search, ms | Searches per second, 8 at once | Database | Peak memory | Runs |
|---|---|---|---|---|---|---|---|---|---|
| 100 | 400 | 0.2 s | 0.01 s | 1.3 / 1.5 | 2.7 / 3.5 | 146 | 6 MB | 89 MB | 3 |
| 1,000 | 4,000 | 1.9 s | 0.05 s | 6.4 / 11.1 | 9.4 / 17.5 | 97 | 14 MB | 94 MB | 3 |
| 10,000 | 40,000 | 26.6 s | 0.47 s | 47.6 / 66.6 | 69.6 / 81.3 | 18 | 94 MB | 172 MB | 3 |
| 100,000 | 200,000 | 129.7 s | 3.26 s | 229.0 / 254.7 | 296.6 / 357.0 | 4 | 445 MB | 431 MB | 1 |

The last row has only 200,000 passages, because the index took only the first 50,000 files. Its times are those of 50,000 documents. The run with 100,000 was made once.

Time for search grows in proportion to the number of passages, also for keywords. Up to about 10,000 documents nobody notices it.

## The server through its interface

`scripts/bench_server.py`. Chats use the built-in simulated provider, which waits on purpose; that time is left out here.

| | no documents | 1,000 | 10,000 |
|---|---|---|---|
| start until the first answer (s) | 0.8 / 0.82 | 0.79 / 0.88 | 0.8 / 0.83 |
| memory when idle (MB) | 81.0 / 81.1 | 81.0 / 81.1 | 81.1 / 81.2 |
| processor when idle (% of a core) | 0.33 / 0.33 | 0.0 / 0.33 | 0.0 / 0.33 |
| index all documents over the API (s) | 0.01 | 2.02 | 26.67 |
| memory after indexing (MB) | 81.7 | 94.8 | 121.9 |
| memory after all this (MB) | 94.8 | 128.5 | 184.9 |
| search (ms) | 2.2 / 3.4 | 12.1 / 24.9 | 60.0 / 75.4 |
| write a file of 5 KB (ms) | 3.7 / 4.8 | 5.2 / 6.2 | 23.9 / 32.1 |
| upload 100 KB (ms) | 3.7 / 5.3 | 3.3 / 4.3 | 3.6 / 4.9 |
| conversations (ms) | 3.3 / 4.4 | 3.2 / 4.0 | 3.1 / 3.9 |
| 20 clients at once (answers per s) | 295 | 313 | 331 |
| backup (s) | 0.44 / 0.7 | 0.92 / 0.98 | 4.61 / 4.98 |
| check of the backup (s) | 0.18 / 0.19 | 0.31 / 0.35 | 1.13 / 1.22 |
| restore on a new machine (s) | 0.2 / 0.29 | 0.36 / 0.37 | 1.69 / 1.7 |
| data (MB) | 7.8 | 17.5 | 104.3 |
| archive (MB) | 3.5 | 5.0 | 18.6 |

## Conversations

Time of the application for one question with search, without the model:

| Earlier questions in the conversation | assisted, ms | strict, ms | open the conversation | peak memory |
|---|---|---|---|---|
| 10 | 26.5 / 40.0 | 22.3 / 31.7 | 20.7 ms, 0.22 MB | 123.1 MB |
| 200 | 36.2 / 85.2 | 46.3 / 116.7 | 77.6 ms, 1.85 MB | 137.4 MB |
| 1000 | 170.0 / 308.7 | 183.8 / 278.8 | 221.8 ms, 8.73 MB | 197.7 MB |

A conversation is always sent and drawn as a whole: with 1,000 questions that is about 9 MB. Better begin a new conversation from time to time.

## Vectors of a real embedding model (768 numbers each)

| Vectors | Held in memory | First search | Search | Peak memory |
|---|---|---|---|---|
| 40,000 | 122.9 MB | 0.18 s | 4.2 / 4.8 ms | 194.7 MB |
| 400,000 | 1228.8 MB | 1.74 s | 42.4 / 44.9 ms | 1264.1 MB |

All vectors of a project that is searched are held in memory: about 3 MB for each 1,000 passages.

## In containers with limits

`review/rc10a/perf/limited_container.py`, one run each, documents of about 1.2 KB. "Memory" is that of the program alone after start, index, questions and backup; the peak contains the file cache, which the system gives back when it is needed.

| Documents | Memory limit | Processors | Start | Memory | Peak with cache | Index | Search | Backup | Errors or killed |
|---|---|---|---|---|---|---|---|---|---|
| 1,000 | 8g | 4 | 1.43 s | 56 / 67 / 89 / 89 MB | 155 MB | 2.3 s | 13.4 / 20.7 ms | 0.9 s | none |
| 1,000 | 4g | 4 | 1.38 s | 56 / 67 / 89 / 89 MB | 147 MB | 2.7 s | 13.4 / 20.9 ms | 0.9 s | none |
| 1,000 | 4g | 2 | 1.47 s | 56 / 66 / 88 / 88 MB | 147 MB | 2.0 s | 14.2 / 66.1 ms | 0.9 s | none |
| 1,000 | 1g | 2 | 1.36 s | 56 / 66 / 89 / 89 MB | 147 MB | 2.0 s | 15.6 / 67.1 ms | 0.9 s | none |
| 1,000 | 512m | 1 | 1.46 s | 56 / 67 / 88 / 88 MB | 146 MB | 2.2 s | 86.9 / 97.3 ms | 0.9 s | none |
| 10,000 | 8g | 4 | 1.47 s | 56 / 77 / 141 / 141 MB | 481 MB | 24.3 s | 82.4 / 98.7 ms | 4.5 s | none |
| 10,000 | 4g | 4 | 1.37 s | 56 / 78 / 142 / 142 MB | 479 MB | 24.3 s | 83.0 / 99.8 ms | 4.9 s | none |
| 10,000 | 4g | 2 | 1.42 s | 56 / 81 / 142 / 142 MB | 478 MB | 27.5 s | 160.6 / 188.6 ms | 4.6 s | none |
| 10,000 | 1g | 2 | 1.55 s | 56 / 77 / 141 / 141 MB | 480 MB | 23.0 s | 144.8 / 189.5 ms | 4.5 s | none |
| 10,000 | 512m | 1 | 1.6 s | 56 / 78 / 141 / 141 MB | 477 MB | 26.4 s | 200.2 / 253.4 ms | 5.3 s | none |

A machine with 8 processors was not available, so nothing is said about it.

## Hours of mixed work

_Not finished yet._

## With real language models

_Not finished yet._

## The page

See [UI_AND_ACCESSIBILITY.md](UI_AND_ACCESSIBILITY.md): a conversation of 600 messages opens in 0.5 s, a file of 20,000 lines takes about 0.2 s for each key.

## Not measured

The laptop, other disks, 8 processors, ARM64, a real sandbox under a limit of memory (only in the hours of mixed work), more than one user with a real model.
