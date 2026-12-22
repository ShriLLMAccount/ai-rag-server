# Evaluation methodology (RC4)

## Data

413 questions about thirteen invented organisations and code bases (`tests/fixtures/grounding_eval`), 16 categories.

| Split | Questions | Answerable | Partly answerable | Unanswerable | Use |
|---|---|---|---|---|---|
| `dev` (3 collections) | 84 | 48 | 9 | 27 | read, tuned against: prompts, thresholds, ranking |
| `dev2` (2 collections) | 90 | 56 | 6 | 28 | read, used after the first held-out result (see "Second look") |
| `heldout` (8 collections) | 239 | 138 | 24 | 77 | measured once per released configuration, never read |

The held-out split was written by separate agent contexts that had the specification but not the implementation, and was
frozen (`heldout.sha256`; a unit test compares it, also in CI) **before** the grounding code existed. `grounding_grade.py` refuses
to print individual held-out answers.

**How independent is it?** Less than a set made by other people. The authors were agents of the same kind as the one that
wrote the code, so blind spots can be shared; the documents are cleaner than real ones; and everything is English.

## Procedure

`scripts/grounding_run.py` starts the real application of a source tree (RC3 or RC4) with an empty database, creates the
projects, indexes the documents and asks every question over HTTP in a new conversation. The tree's own retrieval, prompt
and post-processing are used. The model server, model file, quantisation, temperature (0), seed, context window (4,096) and
output limit (400) are the same for both. The recording proxy in between stores the model's responses, so a changed check
can be measured on identical drafts.

**Subsets.** A run of all 239 held-out questions takes more than an hour per model and version on the machine used. Where a
subset was run, `--subset N` takes the same questions for every configuration: N questions in proportion to the
collections and to answerable / partly / unanswerable, chosen with a fixed seed (20261221) before any held-out answer of RC4 existed.

**After a correction.** The third review changed the checking code while held-out runs were going on. The prompts did not
change, so the model's drafts were kept and only the check was repeated with the final code. No held-out result of the
earlier code was looked at, and none guided the change; the examples came from the reviewer and from the development split.

**Second look at the held-out set.** The first held-out result with the final code (SmolLM2-1.7B, 120 questions, commit
`28b73a9`) showed that strict mode loses many right answers. Only totals were looked at: the table of the grader, how many drafts were
right before the check, and the type of the reason the check gave. No question, answer or document of the held-out set was read. This
was decided then, before any further result:

1. Another separate context writes a second development set (`dev2`, two new collections, 90 questions).
2. Causes are searched and corrected only with `dev` and `dev2`. Prompts stay as they are, so the held-out drafts stay the same.
3. The held-out set is graded once more. **Both results are reported.** The second one is slightly less independent than the
   first, because the decision to continue came from the first.
4. If the second result is worse, it is reported too, and the reason for keeping or undoing the change is given.

After the second result the rest of the 239 questions was run with the same, unchanged code, for narrower intervals. How often each type of
reason was given for a withheld draft was counted again. The checking code was not changed after that.

`scripts/grounding_retrieval.py` measures retrieval alone, without a language model.

## Grading

**Deterministic**, by `scripts/grounding_grade.py`, from the visible answer and the citation records. It does not call the
application's own checking code or read its verdicts, and it treats RC3 and RC4 alike.

Each question lists groups of accepted wordings (`must`) and wrong values (`must_not`).

| Verdict | Rule |
|---|---|
| correct | every `must` group occurs and no `must_not` string does |
| abstained | not correct, and the answer says that the documents do not cover the question (fixed list of wordings), and nothing else |
| mixed | not correct and declining, but it also states something or shows a passage (a cited sentence, a value, six words) |
| wrong | everything else; for an unanswerable question this is a hallucination |

*Mixed* exists because of a finding of the RC4 review: strict mode can answer "I can't confirm a direct answer … The closest
passage is: …". When every declining sentence made an answer an abstention, a system that put this line in front of
anything would have scored no hallucinations at all. A mixed answer is now neither a correct abstention nor handled well.
It is reported in a row of its own, and a second, lenient comparison counts it. The rule was changed before the held-out
results of RC4 existed.

Known errors of these rules: a correct answer in an unforeseen wording counts as wrong; a wrong sentence that contains all
expected strings counts as correct; an abstention in unusual words counts as wrong. A sample is therefore graded a second
time without these rules: `scripts/grounding_blind.py sample` mixes answers of all configurations, hides which one wrote
them and what the rules said, and `compare` counts the disagreements. The second grader was a separate agent context, not a
person (see the results).

## Metrics


"First held-out result" and "second held-out result" in the results refer to the procedure above. Every rate is reported with numerator, denominator and a 95 % Wilson interval. Differences between systems are paired by
question, with a bootstrap interval over questions.

| Metric | Numerator / denominator |
|---|---|
| accuracy (answerable) | correct, and not behind a sentence that says it cannot be confirmed / answerable questions |
| … with quoted passage | the same, with those answers |
| incorrect refusal | abstained or mixed / answerable questions for which declining is not listed as acceptable |
| supported part answered | correct on the answerable part / partly answerable questions |
| correct abstention | abstained / unanswerable |
| declined but added something | mixed / unanswerable |
| hallucination (unanswerable) | wrong / unanswerable |
| answer precision | correct / all answers that were not abstentions, over all questions |
| answers with an invented value | answers with a number or code that occurs in no document and not in the question / answers given |
| citation presence | answers with at least one valid marker / answers given |
| citation id validity | markers that name a supplied source / all markers |
| citation precision | valid markers on a source holding the needed evidence / valid markers (answerable and partial) |
| citation recall | needed documents cited / needed documents, over correct answers |
| wrong value attribution | sentences with a marker whose value is not in the cited source / sentences with marker and value |
| evidence in prompt | questions whose complete evidence reached the model / answerable and partial |
| echoed source | answers that repeat the prompt's source block / all |
| handled well | correct (directly), or abstained where that is right / all; used for paired differences and categories |

Retrieval: recall@k over evidence items, "all@k" over questions that need several, reciprocal rank of the first relevant
passage, precision@5, repeated passages, size of the context.

Latency is taken only from uncached requests on an otherwise idle machine and never from the quality runs, which share the
CPU with other work.

## What this does not measure

Answers judged by people, long conversations, documents of poor quality (scans, broken tables), languages other than
English, and models other than the three named in the results. An automated judge model was not used.
