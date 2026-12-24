# Performance (RC5)

**These numbers describe a cloud container** (4 virtual CPUs, 15 GB, Python 3.13), not the target laptop. They show what costs how much, how cost grows, and
how RC5 compares with RC4 on the same machine. The machine was about a third slower on this day than when RC4 was measured, and runs differ by 10 to 30 %; compare columns, not
documents. Raw data: [results/performance.json](results/performance.json). RC5 is commit `7b3dacd`.

Method: `scripts/bench_agent.py` (agent; a stand-in answers at once, no sandbox) and `scripts/bench_scale.py` (search, chat). RC4 and RC5 ran alternately, three times
each, with nothing else running. Medians.

## The server when nothing happens

| | RC4 | RC5 |
|---|---|---|
| start until the first answer | 1.0–1.5 s | 0.9–1.2 s |
| memory of the process | 79 MB | 81 MB |
| processor | 0.3 % of one core | 0.3 % of one core |
| orderly stop | 0.4–0.5 s | 0.6 s |

## What the agent costs, without the model

| | |
|---|---|
| a complete run (copy, map, plan, change, approvals, result; without tests) | 44 ms, 15 KB in the database |
| memory after 50, 100, 200, 300 runs in one process | 60, 62, 63, 64 MB; the objects of the application stay at 2.2 MB |
| copies left on disk after 200 runs | 0 |
| cancel while a model answers | 0.3 s until everything has stopped (most of it is time that a provider gets to stop in an orderly way) |
| state of a run, as an open page asks for it | 3–7 ms; twenty clients that ask without a pause: 84 answers a second. A page asks every 1.2 s |
| check of a change: one edit in a file of 5,000 lines | 94 ms |
| check of a change: twenty new files of 20 KB | 380 ms |
| memory of a project: choose from 2,000 entries | 46 ms |

Next to a request to a local model, which takes 30 seconds to several minutes, none of this matters.

**Map of a repository** (generated files of 1.5 KB):

| Files | First time | Nothing changed | One file changed | Rank files for a task, p50 / p95 |
|---|---|---|---|---|
| 100 | 0.05 s | 7 ms | 8 ms | 1 / 5 ms |
| 1,000 | 0.45 s | 58 ms | 60 ms | 13 / 57 ms |
| 5,000 | 3.1 s | 0.3 s | 0.35 s | 76 / 340 ms |

**Many runs, long runs:**

| Stored runs | List of runs | Runs that wait for me | Choose the next run | Database |
|---|---|---|---|---|
| 100 | 5 ms | < 0.1 ms | < 0.1 ms | 4 MB |
| 1,000 | 10 ms | 2 ms | < 0.1 ms | 34 MB |
| 5,000 | 6 ms | 6 ms | < 0.1 ms | 167 MB |

One run with 5,000 events and 1,000 requests: a page of events 2 ms, a page of requests 4 ms, the report 140 ms.

## Search and indexing, against RC4

| Documents (passages) | | Full index | Nothing changed | Keyword search | Vector search | Both, p50 / p95 | Peak memory |
|---|---|---|---|---|---|---|---|
| 1,000 (4,000) | RC4 | 4.0 s | 0.06 s | 13.4 ms | 3.2 ms | 15.8 / 30 ms | 87 MB |
| | RC5 | **3.3 s** | 0.07 s | **10.0 ms** | 3.1 ms | **11.8 / 22 ms** | 88 MB |
| 3,000 (12,000) | RC4 | 12.7 s | 0.24 s | 35.9 ms | 4.5 ms | 35.4 / 75 ms | 109 MB |
| | RC5 | **9.4 s** | 0.19 s | **24.4 ms** | 4.2 ms | **24.5 / 28 ms** | 111 MB |
| 10,000 (40,000) | RC4 | 42.8 s | 0.7 s | 107 ms | 14 ms | 121 / 206 ms | 153 MB |
| | RC5 | 41.7 s | 1.0 s | 89 ms | 16 ms | 97 / 155 ms | 154 MB |

Search takes 20 to 30 % less time, indexing about a quarter less up to 3,000 documents. At 10,000 documents no gain in indexing can be told from the noise of the machine. The passages found are the same, with the
same scores (1,239 searches). At 100 documents everything takes milliseconds; there RC5 answered eight searches at once a little slower (46 instead of 67 a second), within the spread of the
runs.

A chat turn with 200 earlier questions, search and check included, without a model: 97 → 64 ms (assisted), 80 → 69 ms (strict). Peak memory 129 → 132 MB.

## Hostile text

About 70 repeated units in three shapes, 64,000 characters each, through every function that reads text from a model, a specification, a test program or a project
(`tests/unit/test_rc5_hostile_text.py`): the slowest takes well under a second of processor time. The version that was reviewed needed minutes for some (ENGINEERING_REVIEW.md, A-1),
RC4's redaction 14 to 17 s for 60,000 characters of a repeated word.

## Models

Speed of the models used in the evaluation, and memory: [CODING_EVALUATION.md](CODING_EVALUATION.md). The model needs more than 99 % of the time of a run.

## Not measured

The target laptop, a slow disk, several users with runs at the same time, and runs over days.
