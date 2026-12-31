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
| Code | commit `ddb537d` of this branch (the reports say "unknown" because they were made in a second working copy; since corrected) |
| Grading | by rules (`rules/2`), no model as a judge, no human review. Graded again with `rules/4`: the same grade for every answer |
| Data | the development sets `basics-development` (10 questions) and `harbour-development` version 2 (14 questions about 8 invented documents). The held-out sets were not touched |
| Evidence | [results/](results/): the four complete reports with every answer and its grade |

| | A: 3 billion | B: 1.7 billion |
|---|---|---|
| **Basics, without documents**: handled well | 8 of 10 (95 % interval 49 to 94 %) | 3 of 10 (11 to 60 %) |
| **Documents, strict**: handled well | 10 of 14 (45 to 88 %) | 5 of 14 (16 to 61 %) |
| right answers where there is one | 7 of 11 | 4 of 11 |
| refused although the answer was there | 3 of 10 | 6 of 10 |
| refused where the documents say nothing | 2 of 2 | 1 of 2 |
| answers with an unsupported claim | 0 of 8 | **1 of 7** |
| sources named that exist / that hold the evidence | 10 of 10 / 9 of 10 | 8 of 8 / 7 of 7 |
| the right document among the first 1 / 3 / 5 found | 0.875 / 1.0 / 1.0 (mean reciprocal rank 0.94; the same search for both) | the same |

What can be read from this, and what not:

* In both sets, A did better on 5 questions and B on none. The comparison of the application says: *within what chance alone can produce* (sign test, p = 0.06 in each set). The intervals overlap. **With 10 and 14 questions, nobody can say how much better A is.**
* The search found the document with the answer every time. What went wrong afterwards were models that are too small for the strict format: their draft could not be confirmed and was withheld.
* **Strict mode let one wrong statement through**: asked for the name of a restaurant that no document mentions, B wrote "The restaurant at the quay stops when the wind is stronger than 17 metres per second" and named the passage about work on the quay. The
  check compares words, and four of five fit. For questions that ask for a name this is refused since the measurement (`tests/unit/test_grounding_facts.py`; of 2,599 sentences of stored answers of real models, exactly this one is judged differently). The general case
  stays a limit: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), point 16.
* **The rules are kinder to B than a reader is.** One of its five good answers repeats the wrong assumption of the question ("Ingrid Solberg is responsible for the cranes") beside the right name, and another one mixes the limits for work and for cranes in one
  sentence. The AI assistant that develops this application noticed it while reading; no person has graded the answers.
* The programming tasks have no result. In an earlier run both models wrote answers to the 4 tasks, and those **wait for a person to read and approve them**; nobody has approved them.
* **Speed**, as an order of magnitude on this server: A 11 to 17 and B 14 to 28 tokens per second; from a question about documents to the first word 19 and 11 seconds (middle values), because the evidence has to be read first. The laptop will be different.

### Interrupted for real

These runs were not only killed by a test. The virtual computer was stopped while B was at question 10 of 14, and for A the server was still loading its model, so three questions in a row were refused. After the restart the page said "paused, the server was
stopped" with 9 answers kept, and "paused, three questions in a row were not answered". *Go on* finished both. The question that was on its way was asked again, because the model runs on the same computer; at a provider outside it would have been listed as *unknown* instead.

### The first measurement

An earlier one (commit `c3c1d27`, rules version 1, set version 1) gave 8 of 10 and 9 of 14 for A, 3 of 10 and 6 of 14 for B. The internal review found mistakes in those rules and in the questions, so its numbers must not be compared with the ones above.

### What the evaluation found in the application

Reading the answers of model A showed a mistake of the application, not of the model: asked for the depth at berth **East 1**, it added "The documents disagree here" and compared the table's
row for East 1 with a note about **East 2**. Asked for East 2, it compared the note with the row for East 1. Corrected (`grounding/conflicts.py`), with a regression test on the same documents.
The second one is the restaurant above.

## How to repeat this

```
airag eval app --report app.json
airag eval datasets
airag eval run harbour-development <provider id> --model <name> --seed 1 --report mine.json
airag eval compare mine.json other.json
```

The same model, settings and seed do not promise the same words: servers calculate in parallel. Compare rates and their intervals, not single answers.
