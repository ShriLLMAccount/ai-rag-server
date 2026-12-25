# Performance (RC6)

**In short.** RC6 starts, searches and chats as fast as RC5 and needs about 1.5 MB more memory. Its new work (points of the task, evidence, completion report) takes milliseconds. Checking a change takes longer than
in RC5, but still only a fraction of a second. What decides how long a run takes is the model.

**These numbers describe a cloud container** (4 virtual CPUs, 16 GB, Python 3.13), not the target laptop. Compare columns, not documents: this container was faster than the one of the RC5 report. Raw data:
[results/performance.json](results/performance.json). RC5 is `fc962ef`, RC6 is `6426e6b`; the check of a change was measured again after its correction.

Method: `scripts/bench_agent.py` (a stand-in answers at once, no sandbox), `scripts/bench_scale.py` (search, chat), and the real server started and stopped five times. RC5 and RC6 ran alternately, with nothing
else running: agent three rounds, search and chat two. Medians. Differences below about 20 % are within the spread of single rounds.

## The server when nothing happens

| | RC5 | RC6 |
|---|---|---|
| start until the first answer | 0.7 s | 0.7 s |
| the same with 200 stored runs | 0.7 s | 0.8 s |
| memory of the process | 81 MB | 82 MB |
| processor | 0.3 % of one core | 0.3 % of one core |
| orderly stop | 0.4 s | 0.4 s |

Search over 3,000 documents took up to 111 MB, 20 clients at once 96 MB. The application itself stays far below the limit of 6 GB; a local model needs its own memory on top (measured here: 2 to 12 GB for the files
of the models).

## What the agent costs, without the model

| | RC5 | RC6 |
|---|---|---|
| a complete run without tests (copy, map, plan, change, approvals, result) | 23 ms | 31 ms |
| the same in the database | 15 KB | 18 KB |
| memory of one process after 200 runs | 59 MB | 63 MB |
| copies left on disk after 200 runs | 0 | 0 |
| cancel while a model answers | 0.3 s | 0.3 s |
| twenty clients that ask without a pause | 120 answers a second | 117 |
| check of a change: one edit in a file of 5,000 lines | 48 ms | 123 ms |
| check of a change: twenty new files of 20 KB | 237 ms | 607 ms |
| list of runs, 5,000 stored | 2.6 ms | 3.6 ms |
| runs that wait for me, 5,000 stored | 2.5 ms | 6.3 ms |
| report of a very long run (5,000 events) | 96 ms | 94 ms |
| choose from 2,000 entries of the project memory | 33 ms | 33 ms |

**The check of a change became slower.** RC6 also looks for names that are used but defined nowhere, marks at the end of a file, and answers in a slightly wrong form. The measurement first showed 178 ms; a needless walk through the
file was removed.

**New in RC6: requirements and evidence**

| | 4 requirements | 59 requirements |
|---|---|---|
| find the points in the task | 0.1 ms | 1.8 ms |
| build the page of a finished run | 0.6 ms (14 KB) | 3.3 ms (132 KB) |
| table with evidence | 0.2 ms | 2.9 ms |
| report | 3 ms | 12 ms |
| complete run with tests from the task, two test runs of this small project included | 0.9 s | 1.3 s |
| the same in the database | 40 KB | 272 KB |

Finding the 604 points of a specification of 61 KB takes 22 ms. An open page asks for the short state (less than 0.1 ms) and loads the rest only after a change.

**Growth of the database:** 1,000 small runs take 36 MB (RC5: 34 MB), 5,000 take 177 MB (167 MB). Runs with many requirements take up to a few hundred KB each. Deleting a run frees its space for new ones.

## Map of a repository

| Files | | First time | Nothing changed | One file changed | Rank files for a task, p50 / p95 |
|---|---|---|---|---|---|
| 1,000 | RC5 | 0.23 s | 29 ms | 30 ms | 6 / 31 ms |
| | RC6 | 0.28 s | 35 ms | 36 ms | 7 / 37 ms |
| 5,000 | RC5 | 1.5 s | 203 ms | 187 ms | 49 / 245 ms |
| | RC6 | 1.5 s | 182 ms | 160 ms | 40 / 180 ms |

Following a failing test to its cause takes about 0.2 ms, in a project with 2,000 files too.

## Search and chat

| | RC5 | RC6 |
|---|---|---|
| index 1,000 documents | 2.1 s | 2.1 s |
| index 3,000 documents | 6.1 s | 6.8 s |
| search in 3,000 documents, words and meaning, p50 | 19 ms | 20 ms |
| eight searches at once, answers a second (3,000 documents) | 63 | 61 |
| the application's share of a chat turn after 200 turns, p50 | 48 ms | 45 ms |
| peak memory, 3,000 documents | 110 MB | 111 MB |

## From RC5 to RC6

RC5 itself made a data directory with 200 finished runs and a backup of it; then RC6 took over.

| | |
|---|---|
| RC6 verifies the backup / restores it | 0.25 s / 0.23 s |
| migration of the database (3.7 MB) | 0.12 s |
| runs afterwards | all 200, the server starts in 0.8 s |
| RC5 opens a database that RC6 has used | refuses to start: "database has migrations unknown to this version: [7] (downgrade?)" |

So there is no way back without the backup from before the update.

## Not measured

The target laptop or any other physical computer, a graphics card, several users at work over days, projects with more than 5,000 files, and a sandbox under load. Times of real models are in
[CODING_EVALUATION.md](CODING_EVALUATION.md).
