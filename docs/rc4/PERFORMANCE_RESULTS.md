# Performance (RC4 against RC3)

**These numbers describe a cloud container** (4 virtual CPUs, 16 GB, no GPU, Python 3.13), not the target laptop. They are
useful for comparing the two versions and for seeing how cost grows. Repeat them on the real machine before relying on them.

Method: `scripts/bench_scale.py` runs the code of either version on the same generated corpus (seeded; Markdown, Python
and TOML of about 1.5 KB each). Every size has its own process, so the peak memory belongs to that size. RC3 and RC4 ran
alternately, three times each, with everything else on the machine suspended; the tables show medians. All runs:
[results/performance.json](results/performance.json). RC4 is commit `d6ee9bf`, except for
the large vector collections (`6cce701`; that code did not change afterwards).

## Indexing and search (built-in hash vectors)

| Documents (chunks) | | Full index | Second run, nothing changed | Seven files changed | Hybrid search p50 / p95 | 8 parallel searches | Database | Peak memory |
|---|---|---|---|---|---|---|---|---|
| 100 (400) | RC3 | 0.2 s | 0.01 s | 0.02 s | 2.1 / 3.3 ms | 121/s | 5 MB | 82 MB |
| | RC4 | 0.3 s | 0.01 s | 0.03 s | 3.8 / 5.3 ms | 97/s | 5 MB | 83 MB |
| 1,000 (4,000) | RC3 | 2.1 s | 0.05 s | 0.07 s | 9.5 / 19.4 ms | 152/s | 13 MB | 86 MB |
| | RC4 | 2.6 s | 0.05 s | 0.06 s | 11.3 / 16.3 ms | 117/s | 13 MB | 87 MB |
| 3,000 (12,000) | RC3 | 6.3 s | 0.15 s | 0.17 s | 19.4 / 27 ms | 75/s | 31 MB | 108 MB |
| | RC4 | 8.0 s | 0.19 s | 0.20 s | 24 / 40 ms | 67/s | 31 MB | 109 MB |
| 10,000 (40,000) | RC3 | 23.1 s | 0.48 s | 0.63 s | 66 / 94 ms | 30/s | 93 MB | 150 MB |
| | RC4 | 29.7 s | 0.56 s | 0.48 s | 105 / 128 ms | 22/s | 93 MB | 153 MB |

> **Update 2026-12-22 (RC5):** both causes were found and corrected without changing a single search result; see
> [../rc5/PERFORMANCE_RESULTS.md](../rc5/PERFORMANCE_RESULTS.md).

**RC4 indexes about a third slower; from 1,000 documents on it searches 20 to 60 % slower.** (An earlier run with commit `6cce701`, while the container was
faster, gave 57 and 76 ms for a search in 10,000 documents, and 16.5 and 22.0 s for indexing them.) Search: each question word is also looked up in its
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

A provider that answers at once, 1,000 indexed documents. So this is search, prompt, check and storage together. RC3 and RC4 (commit `d6ee9bf`)
alternately, three runs each.

| Earlier questions in the conversation | RC3 | RC4 assisted | RC4 strict | Opening the conversation, RC3 / RC4 | Peak memory, RC3 / RC4 |
|---|---|---|---|---|---|
| 10 | 15 ms | 25 ms | 28 ms | 12 / 19 ms (0.1 / 0.2 MB) | 110 / 114 MB |
| 200 | 28 ms | 56 ms | 42 ms | 15 / 56 ms (0.9 / 1.7 MB) | 117 / 129 MB |
| 1,000 | 96 ms | 134 ms | 132 ms | 73 / 122 ms (4.2 / 8.2 MB) | 143 / 181 MB |
| 8 conversations at once | 75 turns/s | 52 turns/s | | | |

RC4 stores the passages an answer was based on and the result of the check, so messages with sources take about twice the
space. Very long conversations could be read more sparingly; at these times it is not worth the complexity yet.

The browser and the API stay responsive during indexing, attachment reading and checking: this work runs in threads. For
RC3's worst case, a 4.2 MB file, other requests waited 5.8 s; now 0.04 s (INDEPENDENT_REVIEW.md, R4-15).

## The check of an answer

Processor time for 168 recorded drafts of the development questions (median 2,750 characters of sources), nothing cached. Measured on
commit `d6ee9bf`.

| | half of the drafts | 95 % | slowest |
|---|---|---|---|
| strict | 25 ms | 46 ms | 64 ms |
| assisted | 21 ms | 36 ms | 52 ms |

That is well under 1 % of the time a small model needs for the answer. It grows with the length of the answer times that of the
sources: 1.5 s for an answer of 8,000 characters full of names and numbers against eight passages of the usual size, 6 s for four tables of
8,000 characters each. It runs in a thread, so other requests are not held up.

## Model time

SmolLM2-1.7B (4 bit) and nomic-embed-text in llama.cpp on the same four CPU cores, ten development questions, each asked to all three
applications in changing order, nothing else running (`scripts/grounding_latency.py`, [results/latency.json](results/latency.json)):

| | First text, median (longest) | Complete answer, median (longest) |
|---|---|---|
| RC3 | 8.3 s (16.7 s) | 15.9 s (37.0 s) |
| RC4 assisted | 8.3 s (17.4 s) | **12.7 s** (37.9 s) |
| RC4 strict | 12.6 s (19.0 s) | **12.6 s** (19.0 s) |

Strict mode shows nothing before its draft is complete and checked, so the first text comes about four seconds later. The complete answer
comes earlier than with RC3 in both modes, because the answers are shorter. **All ten strict drafts of this sample were wrong and withheld**, so the text shown was a refusal; the
time is the same for a confirmed answer, because the draft and the check come first in both cases. Reading the prompt takes most of the time before the first text in all three. Ten questions show the
size of the effect, not small differences.

## Not measured

The target laptop, a GPU, Ollama, runs of several days, more than 40,000 chunks with keyword search, and many users.
