# Evaluation results (RC4 against RC3)

How it was measured and what the words mean: [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md). Raw numbers:
[results/](results/). RC3 is commit `ca37008`; RC4 is named with each result. All model results come from **real local
inference** (llama.cpp, 4-bit files, four CPU cores), none from simulation or an external service.

**In short.** Strict mode removes most made-up answers, and more than half of the right ones as well:

| Held-out questions, real local models | RC3 | RC4 strict |
|---|---|---|
| made-up answers to questions the documents do not answer, SmolLM2-1.7B | 54 of 77 (70 %) | **10 of 77 (13 %)** |
| … Granite 4.0 Micro (3B) | 13 of 24 (54 %) | **6 of 24 (25 %)** |
| right answers to questions the documents do answer, SmolLM2-1.7B | **44 of 138 (32 %)** | 17 of 138 (12 %) |
| … Granite 4.0 Micro (3B) | **26 of 48 (54 %)** | 9 of 48 (19 %) |
| handled well overall, SmolLM2-1.7B | 69 of 239 (29 %) | **96 of 239 (40 %)** |
| … Granite 4.0 Micro (3B) | 37 of 80 (46 %) | 34 of 80 (43 %) |
| numbers or codes that are in no document, both models | 43 of 305 answers | 0 of 97 answers |
| source numbers that exist, both models | 147 of 154 | 143 of 143 |
| recall@8 of retrieval, default installation | 75 % | **85 %** |

The aim of keeping right answers was missed. Strict mode is therefore not the default.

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
| **Held-out**, nomic-embed-text, RC4 | .478 | .767 | .835 | .880 | .864 | .735 | .222 |
| difference, 95 % interval | | −.019 … +.080 | | +.008 … +.053 | −.006 … +.049 | −.012 … +.050 | |
| Development, hash, RC3 → RC4 | .307 → .330 | .545 → .659 | .636 → .705 | .705 → .807 | .684 → .772 | .541 → .577 | |
| Development, nomic, RC3 → RC4 | .398 → .420 | .693 → .739 | .739 → .795 | .898 → .909 | .860 → .877 | .686 → .708 | |

* With the default installation (hash vectors) RC4 finds clearly more, also on questions nobody tuned for. Two changes did
  this: question words are looked up in their regular forms, and hash vectors no longer compete with keyword hits but only
  fill up free places.
* With a real embedding model the gain is small: only recall@8 is distinguishable from zero. No measure got worse.
* RC4 with hash vectors finds as much as RC3 did with the embedding model (recall@8 .851 both). Adding the embedding model to RC4 gives
  another 3 points.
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
* What strict mode shows is mostly in the documents, but often does not answer the question: 9 of its 31 answers were right.

A reader who did not know which version wrote what graded 80 of the answers (40 questions, both versions) by hand and agreed with the
rules in 79 cases. By that reader's count 23 of 40 answers of RC3 contained an unsupported statement, and 4 of 40 of RC4. The reader was a
separate agent context, not a person, saw the expected answers, and could recognise the fixed wording of a strict refusal.

This result led to a second round of corrections with new development questions; how that was kept apart from the held-out set is
described in [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md) ("Second look").

## Answers, second held-out result

The same 120 questions, model file and settings; RC4 is commit `f1408d7`, after the second round of corrections. 95 % intervals in
brackets. Numbers: [results/answers_second.json](results/answers_second.json). The answers are among those of all 239 questions below.

| SmolLM2-1.7B | RC3 | RC4 strict, first | RC4 strict, second |
|---|---|---|---|
| **Not in the documents (40)** | | | |
| correct abstention | 3 (8 %) [3, 20] | 29 (73 %) [57, 84] | **31 (78 %)** [62, 88] |
| made-up answer (hallucination) | 30 (75 %) [60, 86] | 9 (23 %) [12, 38] | **7 (18 %)** [9, 32] |
| declined but added something | 7 | 2 | 2 |
| **In the documents (72)** | | | |
| right answer | **22 (31 %)** [21, 42] | 7 (10 %) [5, 19] | 7 (10 %) [5, 19] |
| wrong answer | 46 (64 %) | 8 (11 %) | 9 (13 %) |
| refused although the answer was there (of 62) | 2 (3 %) | 50 (81 %) | 49 (79 %) [67, 87] |
| **Partly in the documents (8)** | | | |
| the part that is there answered | 7 | 2 | 2 |
| the missing part declined | 1 | 8 | 8 |
| **All answers given** | 116 | 31 | 29 |
| right | 29 (25 %) | 9 (29 %) | 9 (31 %) |
| with a number or code that is in no document | 20 (17 %) | 0 | 0 |
| with at least one source | 6 (5 %) | 31 (100 %) | 29 (100 %) |
| source numbers that exist | 18 of 25 (72 %) | 44 of 44 | 40 of 40 |
| cited sources that hold the evidence | 1 of 3 | 17 of 28 (61 %) | 16 of 27 (59 %) |
| sentence with a value that the cited source does not have | 16 of 17 | 0 of 25 | 0 of 21 |
| **Handled well, all 120** | 32 (27 %) | 45 (38 %) | 47 (39 %) |

RC4 (second) minus RC3 by question: made-up answers −58 points [−75, −40]; right answers −21 points [−32, −10]; handled well +13 points
[0, +25].

**The second round did not help here.** On the two development sets it raised the shown right answers from 9 to 15 of 56 (`dev2`, SmolLM2), from 21 to 26 of 56
(`dev2`, Granite) and from 33 to 35 (`dev`, recorded drafts); on the held-out questions the number of right answers stayed at 7. The two fewer made-up answers are within noise.
The corrections are right in themselves (each is a statement that was confirmed or withheld wrongly) but there are many such
kinds, and correcting those of one collection says little about the next.

### All 239 held-out questions

Afterwards RC3 and the unchanged final code of RC4 were run on the rest of the held-out set too. **This is the main result for SmolLM2-1.7B**;
138 questions are answerable, 24 partly, 77 not. Answers: [results/answers/all](results/answers/all), numbers:
[results/answers_all.json](results/answers_all.json).

| SmolLM2-1.7B | RC3 | RC4 strict |
|---|---|---|
| correct abstention (77) | 8 (10 %) [5, 19] | **63 (82 %)** [72, 89] |
| made-up answer (77) | 54 (70 %) [59, 79] | **10 (13 %)** [7, 22] |
| declined but added something (77) | 15 (19 %) | 4 (5 %) |
| right answer (138) | **44 (32 %)** [25, 40] | 17 (12 %) [8, 19] |
| wrong answer (138) | 84 (61 %) [52, 69] | 20 (14 %) [10, 21] |
| refused although the answer was there (of 122) | 6 (5 %) | 88 (72 %) [64, 79] |
| the part that is there answered (24) | 17 (71 %) | 6 (25 %) |
| the missing part declined (24) | 8 (33 %) | 22 (92 %) |
| all answers given | 230 | 66 |
| right, of these | 63 (27 %) [22, 34] | 26 (39 %) [28, 52] |
| with a number or code that is in no document | 35 (15 %) | 0 |
| with at least one source | 13 (6 %) | 66 (100 %) |
| source numbers that exist | 36 of 43 (84 %) | 105 of 105 |
| cited sources that hold the evidence | 2 of 18 | 58 of 85 (68 %) |
| sentence with a value that the cited source does not have | 33 of 34 | 1 of 51 |
| **handled well, all 239** | 69 (29 %) | **96 (40 %)** |

RC4 minus RC3 by question: made-up answers −57 points [−70, −44]; right answers −20 points [−28, −12]; handled well **+11 points [+3, +20]**. If
declining answers with an addition are counted for both, +6 points [−2, +15].

*Where the right answers get lost.* The complete evidence was in the prompt for 139 of the 162 answerable or partly answerable questions. RC3
answered 44 of the 138 answerable ones correctly. The strict draft, which must copy a passage first, was right for 31 before any check. The check let 19 of
these 31 through and withheld 83 of the 106 wrong drafts. So about half of the loss comes from the form of the draft and half from the check.
(The table counts direct answers. With quoted passages behind "I can't confirm a direct answer", 20 answers of strict mode are right.)

The 1 of 51 sentences with a value that its source seems not to have is a passage quoted word for word; the grading rule misses a number in it because of
formatting characters. The count was left as graded.

Of the 120 questions that had been run before, all 120 answers of RC4 and 118 of RC3 were the same again.

### A second model family

Granite 4.0 Micro (3B, 4 bit), 80 held-out questions (a smaller fixed subset: 48 answerable, 8 partly, 24 not), RC4 commit `f1408d7`.
Answers: [results/answers/granite](results/answers/granite), numbers: [results/answers_granite.json](results/answers_granite.json).

| Granite 4.0 Micro | RC3 | RC4 strict |
|---|---|---|
| correct abstention (24) | 4 (17 %) [7, 36] | **15 (63 %)** [43, 79] |
| made-up answer (24) | 13 (54 %) [35, 72] | **6 (25 %)** [12, 45] |
| declined but added something (24) | 7 | 3 |
| right answer (48) | **26 (54 %)** [40, 67] | 9 (19 %) [10, 32] |
| wrong answer (48) | 21 (44 %) | 8 (17 %) |
| refused although the answer was there (of 43) | 1 (2 %) | 26 (60 %) [46, 74] |
| the part that is there answered (8) | 7 | 5 |
| the missing part declined (8) | 7 | 8 |
| all answers given | 75 | 31 |
| right, of these | 33 (44 %) [33, 55] | 14 (45 %) [29, 62] |
| with a number or code that is in no document | 8 (11 %) | 0 |
| with at least one source | 63 (84 %) | 31 (100 %) |
| source numbers that exist | 111 of 111 | 38 of 38 |
| cited sources that hold the evidence | 50 of 85 (59 %) | 24 of 26 (92 %) |
| sentence with a value that the cited source does not have | 21 of 57 (37 %) | 0 of 26 |
| **handled well, all 80** | 37 (46 %) | 34 (43 %) |

RC4 minus RC3 by question: made-up answers −29 points [−54, −4]; right answers −35 points [−52, −19]; handled well −4 points [−19, +11].

### Assisted mode

SmolLM2-1.7B, 60 held-out questions (34 answerable, 8 partly, 18 not; another fixed subset). Numbers:
[results/answers_assisted.json](results/answers_assisted.json), answers: [results/answers/assisted](results/answers/assisted).
The first run (commit `f1408d7`) showed that the model often copied a whole source instead of answering. That was corrected with development questions
([INDEPENDENT_REVIEW.md](INDEPENDENT_REVIEW.md), "Check of the reports"), and the same questions were run once more (commit `d6ee9bf`).

| | RC3 | RC4 assisted, first | RC4 assisted, second | RC4 strict |
|---|---|---|---|---|
| answers that contain a copied source block | 3 of 60 | **11 of 60** | 0 of 60 | 0 of 60 |
| cut off at the output limit | 0 | 5 | 1 | 0 |
| right answer (34) | 8 (24 %) [12, 40] | 13 (38 %) [24, 55] | **12 (35 %)** [22, 52] | 2 (6 %) |
| made-up answer (18) | 10 (56 %) [34, 75] | 12 (67 %) [44, 84] | 12 (67 %) [44, 84] | 7 (39 %) |
| answers with a number or code that is in no document | 10 of 55 (18 %) | 5 of 56 (9 %) | **2 of 58 (3 %)** | 0 of 22 |
| handled well (60) | 20 | 22 | 20 | 17 |

Overall, assisted mode answers no better and no worse than RC3 as far as 60 questions can show (handled well ±0 points [−10, +10]; right answers +12
[−3, +27]; made-up answers +11 [−11, +33]). It does not prevent made-up answers; it marks them. The model itself hardly ever wrote a source
number (1 answer of 58); the application confirmed at least one statement in 23 of 58 answers and links it to its passage.

**What the marks tell a reader:** of the 23 answers with a confirmed statement 10 were right, of the 35 without one 9. So a mark helps
somewhat. It says that a passage states this, not that the question is answered.

These 60 questions are not typical for strict mode: 7 of all its 10 made-up answers fall among them. Use the table of all 239 for its rates.

### Unsupported statements, by a reader

The rules cannot tell whether a wrong answer is false or merely beside the point. Two readers (separate agent contexts, not people) therefore graded
80 answers for each model, 40 per version, without knowing which version wrote them. They agreed with the rules in 79 and 76 of 80 cases.

| Answers with at least one statement that the documents do not support | RC3 | RC4 strict |
|---|---|---|
| SmolLM2-1.7B (first result) | 23 of 40 | 4 of 40 |
| Granite 4.0 Micro | 18 of 40 | 2 of 40 |
| SmolLM2-1.7B, of the answers that were not refusals | 23 of 38 | 4 of 12 |
| Granite, of the answers that were not refusals | 18 of 37 | 2 of 13 |

Of 49 wrong or mixed answers of RC3 in the two samples, 34 contained something the documents do not support; of 14 of RC4, 4. The rest was
true but incomplete or beside the point. The reader was unsure about 7 grades; four of them were answers that gave one of two conflicting values without
saying so (counted as wrong, two for each version). Counts: [results/blind_reader.json](results/blind_reader.json).

### What these results mean

* **Strict mode makes much less up than RC3, at a high price.** With both models it removes more than half of the made-up answers and every
  invented number or code. With both it also loses about three of five right answers.
* **Whether that is a gain depends on the model.** With the 1.7B model, which is wrong more often than right, strict mode handles more questions
  well. With the 3B model it does not: its shown answers are right as often as RC3's (45 % and 44 %), and there are fewer of them. The check kept only 9
  of the 26 right drafts of that model and removed 15 of the 22 others.
* **The kind of mistake changes.** A wrong strict answer is usually a true sentence from the documents that does not answer the
  question or only a part of it, with its source next to it (10 of 14 in the samples); a wrong answer of RC3 usually says something false (34
  of 49).
* So strict mode is for uses in which a wrong answer costs much more than none. The default (assisted) shows the whole answer and marks
  each statement.

### Tried after the second result, and not adopted

The checking code was not changed any more after the second held-out result. These experiments were made with the development questions (91 right and 257 other
drafts of two models) and 1,148 labelled statements of two reviewers and the author, to see whether an easy gain was left:

| Change | right drafts shown (91) | other drafts shown | wrong statements passed (541) | right ones withheld (607) |
|---|---|---|---|---|
| as it is | 70 | 35 | 13 | 70 |
| less of the question must be covered (0.35 → 0.25) | 71 | 38 | 15 | 61 |
| … (→ 0.15) | 72 | 46 | 18 | 56 |
| half as many matching words needed | 71 | 36 | 14 | 69 |
| no rule about which thing a value belongs to | 70 | 40 | 84 | 68 |
| no comparison of negation, bounds and opposites | 71 | 35 | 86 | 67 |
| no rule about names | 70 | 37 | 29 | 70 |

No single rule is what costs the right answers. (The reviewers' statements were used for corrections before; the absolute numbers are therefore
too good, the differences are what counts.)

*Asking the same model whether its draft is stated in the two best passages* (one more request with a yes/no answer) did not separate
right from wrong well enough: area under the curve .72 for Granite and .53, close to chance, for SmolLM2. As an additional filter with
Granite it would have removed 8 of 14 wrong answers and 6 of 29 right ones. A larger model as judge may do better; that was not tried.
