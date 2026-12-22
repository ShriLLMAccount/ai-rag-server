# Evaluation results (RC4 against RC3)

How it was measured and what the words mean: [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md). Raw numbers:
[results/](results/). RC3 is commit `ca37008`; RC4 is named with each result. All model results come from **real local
inference** (llama.cpp, 4-bit files, four CPU cores), none from simulation or an external service.

<!-- SUMMARY --> _Measurement running._

## Retrieval alone

162 held-out questions with 249 pieces of evidence; 57 development questions with 88. "All@8" is the share of questions
for which *everything* needed is among the eight passages. No language model is involved. RC4 is commit `6cce701`; the retrieval
code did not change after it (the hash row was measured again on `28b73a9` with the same numbers).

| | Recall@1 | Recall@3 | Recall@5 | Recall@8 | All@8 | MRR | Precision@5 |
|---|---|---|---|---|---|---|---|
| **Held-out**, built-in hash vectors, RC3 | .329 | .590 | .699 | .751 | .716 | .566 | .181 |
| **Held-out**, built-in hash vectors, RC4 | .454 | .691 | .791 | .851 | .815 | .707 | .209 |
| difference, 95 % interval | | +.034 … +.167 | | +.051 … +.156 | +.043 … +.160 | +.089 … +.194 | |
| **Held-out**, nomic-embed-text, RC3 | .470 | .735 | .811 | .851 | .846 | .717 | .217 |
| **Held-out**, nomic-embed-text, RC4 | .478 | .767 | .835 | .879 | .864 | .735 | .222 |
| difference, 95 % interval | | −.019 … +.080 | | +.008 … +.053 | −.006 … +.049 | −.012 … +.050 | |
| Development, hash, RC3 → RC4 | .307 → .330 | .545 → .659 | .636 → .705 | .705 → .807 | .684 → .772 | .541 → .577 | |
| Development, nomic, RC3 → RC4 | .398 → .420 | .693 → .739 | .739 → .795 | .898 → .909 | .860 → .877 | .686 → .708 | |

* With the default installation (hash vectors) RC4 finds clearly more, also on questions nobody tuned for. Two changes did
  this: question words are looked up in their regular forms, and hash vectors no longer compete with keyword hits but only
  fill up free places.
* With a real embedding model the gain is small: only recall@8 is distinguishable from zero. No measure got worse.
* An embedding model is still the larger step: RC4 with hash vectors roughly reaches RC3 with embeddings.
* No passage appeared twice in either version. Context size is about the same (1,235 to 1,332 tokens).

What was tried on the development split and **not** adopted, because differences were within noise: other fusion weights
(0.5 to 3), other path boosts (0.2 to 1.0), chunks of 900, 1,200 and 2,600 characters, no overlap. Text prefixes for the
embedding model were kept as its authors document them.

## Answers, first held-out result

SmolLM2-1.7B-Instruct (4 bit) with nomic-embed-text; 120 held-out questions, 72 answerable, 8 partly, 40 not. RC4 is commit
`28b73a9` in strict mode. Answers and grades: [results/answers/first](results/answers/first), all numbers:
[results/answers_first.json](results/answers_first.json).

| | RC3 | RC4 strict |
|---|---|---|
| **Not in the documents (40)** | | |
| correct abstention | 3 (8 %) | **29 (73 %)** [57, 84] |
| made-up answer (hallucination) | 30 (75 %) | **9 (23 %)** [12, 38] |
| declined but added something | 7 | 2 |
| **In the documents (72)** | | |
| right answer | **22 (31 %)** [21, 42] | 7 (10 %) [5, 19] |
| wrong answer | 46 (64 %) | 8 (11 %) |
| refused although the answer was there (of 62 where refusing is wrong) | 2 (3 %) | 50 (81 %) |
| **All answers given** | 116 | 31 |
| with a number or code that is in no document | 20 (17 %) | 0 |
| with at least one source | 6 (5 %) | 31 (100 %) |
| source numbers that exist | 18 of 25 (72 %) | 44 of 44 |
| sentence with a value that the cited source does not have | 16 of 17 | 0 of 25 |
| **Handled well, all 120** | 32 (27 %) | 45 (38 %) |

Differences by question, RC4 minus RC3, with 95 % intervals: made-up answers −53 points [−70, −35]; right answers
**−21 points [−32, −10]**; handled well +11 points [−2, +23], so not distinguishable from zero.

**Read this as a failure of one goal.** Strict mode was to keep right answers while removing wrong ones. With this small model it
removed most of both:

* The model itself is the largest cause. Before any check, its draft was right for 17 of 72 questions (RC3's answers: 22), although the
  evidence was in the prompt for 58 of them. The check withheld 46 of the 55 wrong drafts, and 10 of the 17 right ones.
* What strict mode shows is nearly always in the documents, but often does not answer the question: 9 of its 31 answers were right.

A reader who did not know which version wrote what graded 80 of the answers (40 questions, both versions) by hand and agreed with the
rules in 79 cases. By that reader's count 23 of 40 answers of RC3 contained an unsupported statement, and 4 of 40 of RC4. The reader was a
separate agent context, not a person, saw the expected answers, and could recognise the fixed wording of a strict refusal.

This result led to a second round of corrections with new development questions; how that was kept apart from the held-out set is
described in [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md) ("Second look").

<!-- ANSWERS --> _Second result: measurement running._
