# RC8 and RC9: speed and size

Measured on 2026-12-30 in the development container (x86-64, 4 processors of a cloud server, 16 GB, Python 3.13) with nothing else running, three rounds each in the order 8 9 9 8 8 9. **No model took part**: this is what the application itself adds. Middle value, in
brackets the smallest and the largest. The laptop of the owner will be slower; compare only columns, not with other machines. Raw numbers: [results/bench-rc8-rc9.json](results/bench-rc8-rc9.json).

**In short:** RC9 keeps a record of every request, checks more and shows more. That costs about 4 MB of memory, some milliseconds for each question and page, and 100 to 160 KB of page code. Nobody waits longer because of it when a model answers, which takes
seconds. Nothing grew with the size of the data that did not grow in RC8.

| Server, 1,000 documents | RC8 | RC9 |
|---|---|---|
| Start until the first answer | 1.05 s (0.91–1.12) | 1.01 s (0.96–1.07) |
| Memory when idle / after indexing / after all requests | 79 / 91 / 110 MB | 82 / 96 / 115 MB |
| Processor when idle | below 0.4 % of one core | the same |
| Index 1,000 documents | 3.1 s (2.6–3.4) | 2.6 s (2.6–2.8) |
| Search, middle / 95th percentile | 11.5 / 28 ms | 11.6 / 22 ms |
| Write a file of 5 KB | 6.8 ms (6.8–6.9) | 7.2 ms (7.2–7.8) |
| Answers per second, 20 browsers at once | 246 (228–257) | 233 (229–243) |
| Backup / restore | 1.2 / 0.5 s | 1.2 / 0.4 s |
| Size of the backup / of the data | 5.1 / 17.4 MB | 5.1 / 17.5 MB |

| Conversations: time of the application for one question with search, without the model | RC8 | RC9 |
|---|---|---|
| after 10 earlier ones, assisted / strict | 25 (24–38) / 24 (18–28) ms | 33 (28–33) / 22 (21–29) ms |
| after 200 earlier ones, assisted / strict | 39 (39–47) / 39 (37–40) ms | 62 (43–62) / 40 (39–60) ms |
| eight conversations at once | 46 (40–48) questions per second | 42 (40–43) |
| a conversation with 200 questions, as it is sent to the page | 1.74 MB | 1.85 MB |
| growth of the database for each question with sources | 15.7 KB | 16.3 KB |

| Pages in Chromium, first visit / again | RC8 | RC9 |
|---|---|---|
| Conversations | 161 / 110 ms, 146 KB | 178 / 134 ms, 247 KB |
| A conversation with 60 questions | 242 / 216 ms | 286 / 264 ms |
| Files of a project with 1,000 files | 163 / 109 ms, 280 KB | 176 / 116 ms, 436 KB |
| Administration | 127 / 106 ms, 113 KB | 173 / 156 ms, 206 KB |

| Size | RC8 | RC9 |
|---|---|---|
| Dependencies of the application, with those that they need | 21 packages | the same 21, the same versions |
| Image (the same base for both; **not** the usual small base, which this container could not complete) | 1,734 MB | 1,737 MB |
| Page code, all files together | 318 KB | 587 KB (a page loads what it needs) |
| Python code of the application | 38,400 lines | 47,800 lines |
| Database schema | 9 | 18 |

The first number of a start (1.05 and 1.01 s) contains the start of Python. The evaluation of the application, 29 situations, takes about 9 seconds; RC8 has nothing to compare it with.

## How to repeat this

```
python scripts/bench_server.py --tree <directory of a version> --docs 0,1000 --json server.json
python scripts/bench_page.py   --tree <directory of a version> --json page.json          # needs Node, Playwright, Chromium
python scripts/bench_scale.py  --tree <directory of a version> --turns 10,200 --json turns.json
```

## What was not measured

A model together with the application on the laptop, heat, days of operation, a slow disk, a slow connection. The multi-hour test of RC7 ([../rc7/STABILITY_TEST_REPORT.md](../rc7/STABILITY_TEST_REPORT.md)) was not repeated.
