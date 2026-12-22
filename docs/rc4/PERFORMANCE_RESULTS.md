# Performance (RC4 against RC3)

**These numbers describe a cloud container** (4 virtual CPUs, 16 GB, no GPU, Python 3.13), not the target laptop. They are
useful for comparing the two versions and for seeing how cost grows. Repeat them on the real machine before relying on them.

Method: `scripts/bench_scale.py` runs the code of either version on the same generated corpus (seeded; Markdown, Python
and TOML of about 1.5 KB each). Every size has its own process, so the peak memory belongs to that size. RC3 and RC4 ran
alternately, three times each, with everything else on the machine suspended; the tables show medians. All runs:
[results/performance.json](results/performance.json).

## Indexing and search (built-in hash vectors)

| Documents (chunks) | | Full index | Second run, nothing changed | Seven files changed | Hybrid search p50 / p95 | 8 parallel searches | Database | Peak memory |
|---|---|---|---|---|---|---|---|---|
| 100 (400) | RC3 | 0.2 s | 0.01 s | 0.02 s | 1.8 / 2.1 ms | 138/s | 5 MB | 81 MB |
| | RC4 | 0.2 s | 0.01 s | 0.02 s | 2.4 / 3.3 ms | 103/s | 5 MB | 85 MB |
| 1,000 (4,000) | RC3 | 1.9 s | 0.05 s | 0.05 s | 7.5 / 16 ms | 154/s | 13 MB | 85 MB |
| | RC4 | 2.1 s | 0.04 s | 0.05 s | 9.3 / 14 ms | 115/s | 13 MB | 87 MB |
| 3,000 (12,000) | RC3 | 5.3 s | 0.12 s | 0.14 s | 18 / 24 ms | 89/s | 31 MB | 108 MB |
| | RC4 | 6.6 s | 0.13 s | 0.16 s | 23 / 33 ms | 67/s | 31 MB | 108 MB |
| 10,000 (40,000) | RC3 | 16.5 s | 0.4 s | 0.4 s | 57 / 70 ms | 36/s | 92 MB | 150 MB |
| | RC4 | 22.0 s | 0.4 s | 0.4 s | 76 / 83 ms | 24/s | 92 MB | 151 MB |

**RC4 searches about a third slower and indexes up to a third slower.** Search: each question word is also looked up in its
regular forms ("closes" for "close"), which is what raised recall with hash vectors (EVALUATION_RESULTS.md). Indexing: a
whole document is redacted before it is cut, and the work runs in a thread so that other requests continue. The corpus is
a hard case for keyword search: it uses 26 words, so every question matches a large part of it. Next to a local model that
needs seconds, neither is noticeable. Cost grows in proportion to the corpus.

## Large embedding collections

100,000 vectors of 768 values (the size of nomic-embed-text), searched completely each time:

| | Matrix alone | Fresh process before loading | **Peak memory** | First search (loads the matrix) | Later searches p50 |
|---|---|---|---|---|---|
| RC3 | 307 MB | 33 MB | **332 MB** | 0.46 s | 5–7 ms |
| RC4 | 307 MB | 33 MB | **332 MB** | 0.46 s | 5–7 ms |

RC3's statement of about 335 MB is confirmed, and RC4 needs the same. (The raw file shows 382 to 390 MB: there the test data
was generated in the same process first.) The running application adds its own 80 MB or so. The cache is limited by
`retrieval.vector_cache_mb`.

## What the application adds to a chat turn

A provider that answers at once, 1,000 indexed documents. So this is search, prompt, check and storage together.

| Earlier questions in the conversation | RC3 | RC4 assisted | RC4 strict | Opening the conversation, RC3 / RC4 |
|---|---|---|---|---|
| 10 | 11 ms | 19 ms | 17 ms | 4 / 12 ms (0.1 / 0.2 MB) |
| 200 | 19 ms | 33 ms | 31 ms | 15 / 31 ms (0.9 / 1.7 MB) |
| 1,000 | 56 ms | 110 ms | 99 ms | 65 / 112 ms (4.2 / 8.2 MB) |
| 8 conversations at once | 98 turns/s | 68 turns/s | | |

RC4 stores the passages an answer was based on and the result of the check, so messages with sources take about twice the
space. Very long conversations could be read more sparingly; at these times it is not worth the complexity yet.

The browser and the API stay responsive during indexing, attachment reading and checking: this work runs in threads. For
RC3's worst case, a 4.2 MB file, other requests waited 5.8 s; now 0.04 s (INDEPENDENT_REVIEW.md, R4-15).

## The check of an answer

Processor time for 168 recorded drafts of the development questions (median 2,750 characters of sources), nothing cached. The machine
was busy with a model, which processor time does not count.

| | half of the drafts | 95 % | slowest |
|---|---|---|---|
| strict | 19 ms | 33 ms | 44 ms |
| assisted | 17 ms | 28 ms | 43 ms |

That is well under 1 % of the time a small model needs for the answer. It grows with the length of the answer times that of the
sources: 1.2 s for an answer of 8,000 characters full of names and numbers against eight passages of the usual size, 4 s for four tables of
8,000 characters each. It runs in a thread, so other requests are not held up.

## Model time

SmolLM2-1.7B (4 bit) and nomic-embed-text in llama.cpp on the same four CPU cores, ten development questions, each asked to all three
applications in changing order, nothing else running (`scripts/grounding_latency.py`, [results/latency.json](results/latency.json)):

| | First text, median (longest) | Complete answer, median (longest) |
|---|---|---|
| RC3 | 7.1 s (17.0 s) | 13.9 s (33.2 s) |
| RC4 assisted | 7.3 s (16.4 s) | 14.0 s (28.0 s) |
| RC4 strict | 12.0 s (21.0 s) | **12.0 s** (21.0 s) |

Strict mode shows nothing before its draft is complete and checked, so the first text comes about five seconds later. The complete answer
comes a little earlier, because drafts are shorter. Reading the prompt takes most of the time before the first text in all three. Ten questions show the
size of the effect, not small differences.

## Not measured

The target laptop, a GPU, Ollama, runs of several days, more than 40,000 chunks with keyword search, and many users.
