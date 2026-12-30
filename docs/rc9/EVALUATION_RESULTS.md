# RC9: results of evaluations

## Test of the application

Development container (x86-64, 4 processors, Python 3.13), 2026-12-30: **29 of 29 situations passed**, and two complete runs observed exactly the same. No model took part.
The test suite runs every situation twice as well, on every machine where it runs (`test_rc9_evaluation.py`).

## Models

Everything here was measured by the application itself with `airag eval run`, with **real models**. The numbers belong to exactly these settings and to small data sets.

| | |
|---|---|
| Where | the development container: 4 processors of a cloud server, 15.7 GiB, no GPU. **Not** the owner's laptop |
| Server | llama.cpp, on the same machine, 8,192 tokens of context |
| Models | A: `ai/granite4.1:3b-q4_K_M` (2.0 GB file, server used up to 5.1 GiB); B: `ai/smollm2:1.7b-q4_K_M` (1.0 GB file). Both fetched from Docker Hub with a checked digest |
| Settings | temperature 0, seed 1, one repetition, strict answers, hybrid search with the built-in embedder |
| Code | commit `c3c1d27` of this branch |
| Grading | by rules (`rules/1`), no model as a judge, no human review |
| Data | the development sets `basics-development` (10 questions) and `harbour-development` (14 questions about 6 invented documents). The held-out sets were not touched |

| | A: 3 billion | B: 1.7 billion |
|---|---|---|
| **Basics, without documents**: handled well | 8 of 10 (95 % interval 49 to 94 %) | 3 of 10 (11 to 60 %) |
| **Documents, strict**: handled well | 9 of 14 (39 to 84 %) | 6 of 14 (21 to 67 %) |
| right answers where there is one | 6 of 11 | 4 of 11 |
| refused although the answer was there | 3 of 10 | 5 of 10 |
| refused where the documents say nothing | 2 of 2 | 2 of 2 |
| answers with an unsupported claim | 0 of 9 | 0 of 7 |
| sources named that exist / that hold the evidence | 12 of 12 / 10 of 12 | 7 of 7 / 7 of 7 |
| the right document among the first 1 / 3 / 5 found | 0.875 / 1.0 / 1.0 (mean reciprocal rank 0.94; the same search for both) | the same |

What can be read from this, and what not:

* The interval of A begins where that of B ends for the basics; for the documents the two overlap widely. **With 14 questions, nobody can say that A is better there.**
* The search found the document with the answer every time. What went wrong afterwards were models that are too small for the strict format: their draft could not be confirmed and was withheld.
  The strict mode did what it promises: no unsupported claim got through, at the price of refusals.
* The programming tasks have no result. Both models wrote answers to the 4 tasks, and those **wait for a person to read and approve them**; nobody has approved them.
* **Speed is not reported.** The test suite ran on the same four processors for a part of the time. The order of magnitude: 9 to 19 tokens per second, and half a minute to a minute until a
  strict answer from documents begins, because the evidence has to be read first.

### What the evaluation found in the application

Reading the answers of model A showed a mistake of the application, not of the model: asked for the depth at berth **East 1**, it added "The documents disagree here" and compared the table's
row for East 1 with a note about **East 2**. Asked for East 2, it compared the note with the row for East 1. Corrected (`grounding/conflicts.py`), with a regression test on the same documents.
The numbers above are from before the correction.

## How to repeat this

```
airag eval app --report app.json
airag eval datasets
airag eval run harbour-development <provider id> --model <name> --seed 1 --report mine.json
airag eval compare mine.json other.json
```

The same model, settings and seed do not promise the same words: servers calculate in parallel. Compare rates and their intervals, not single answers.
