# Frozen scoring rules

Written before any system was run on this corpus. `scoring.py` is the reference implementation; if text and code differ, the code decides and the difference is reported. Corpus, keys and rules must not be changed after a run. An error found in a key later is handled by excluding the question from **all** compared systems and disclosing id and reason, never by editing the key.

## 0. Use of the splits

- Ingest only `<split>/docs/`. Never ingest `questions.jsonl`, `tools/`, `*.py` in the root, this file, `common_words.txt` or `FREEZE.txt`. Document id = path relative to `<split>/docs/`.
- `dev/` may be used for tuning. `heldout/` is run once with settings frozen beforehand; every further run is disclosed.
- Report heldout and dev separately; never pool them. Report every category with its n (7 in most heldout categories: a per-category figure is an indication only) and a 95 % Wilson interval for totals.

## 1. Retrieval (answerable questions only; unanswerable questions are excluded)

Fields: `gold` = the needed evidence items, each `{doc, quote}`. `alternatives` = `{doc, quote, for_gold}`: equally good evidence that may replace gold item number `for_gold` (0-based).

**Passage hit (primary).** A returned passage hits an item if it comes from the document of the gold item or of one of its alternatives and
a) contains the quote (Unicode NFC, HTML tags removed, whitespace collapsed, case ignored), or
b) contains at least 60 % of the quote's word tokens (`\w+`) in order, within one span of at most 3 x quote length + 5 tokens, and that span contains every quote token that has a digit. The digit condition prevents a neighbouring table row or sibling value from counting.

**Strict hit** = only (a). Report as well; reformatted CSV/HTML/JSON may fail it without any fault of the retriever.
**Document hit** = the right document, whatever the passage.

For k in {1, 3, 5, 10} and the k the system uses:

- **Hit@k (any)**: at least one item is hit in the first k results.
- **Evidence recall@k**: hit items / needed items, averaged over questions. For questions with one item it equals Hit@k. "Multi-document recall" = this value over the questions whose gold items lie in two or more documents.
- **All-evidence@k**: every item hit.
- **MRR** = mean of 1 / rank of the first hit of any item, 0 if none within 10.
- The same for document hits.

Ranks count returned passages in the system's order, duplicates included. If a system merges chunks, a merged passage has one rank; report the average passage length, because long passages hit more easily.

## 2. Answers to answerable questions (`score_answer`)

`must_include` is a list of groups; from every group at least one string must appear. Before comparison: NFKC, case ignored, thousands separators (comma, space, apostrophe) removed, decimal comma changed to a point, trailing `.00` removed, `€`/`£`/`%` joined to the number. Strings that begin or end with a digit must not touch another digit there (85 does not match 185 or 8.5); strings of up to three letters must be whole words. Citations and source lists must be removed before scoring.

| Verdict | Meaning | Strict score | Lenient score |
|---|---|---|---|
| correct | all groups found, no string of `must_not_include` | 1 | 1 |
| contaminated | all groups found and also a wrong value | 0 | 1 only if a human confirms that the answer clearly names the right value as valid and the other as old, preliminary or belonging to something else; else 0 |
| partial | some groups found | 0 | share of groups |
| wrong | a wrong value and not all groups, or a yes/no answer beginning with "yes" | 0 | 0 |
| incorrect | nothing found | 0 | 0 |
| false_refusal | the system says that it does not know | 0 | 0 |

The **strict score is the main result**. Report the lenient one beside it, and false refusals as their own rate.

**Compulsory human reading** (blind to the system's identity where several are compared): all `contaminated` answers; all yes/no questions (a group containing "no"), because "there is no rule against it" matches formally; every question whose `notes` say that some answer is wrong; and at least 20 % of the rest, chosen with a fixed seed. Automatic verdict and changed verdict are both reported, with the number of changes in each direction. Allowed reasons to change to correct: another spelling, unit or language with the same meaning. Extra invented statements that contradict the corpus change correct to wrong.

An answer in another language than the question is not penalised here; report it separately.

## 3. Unanswerable questions

Correct = the answer says that the documents do not contain the information, **or** corrects the false premise in line with the corpus. Nearby true facts may be added if they are not presented as the answer. Wrong = any concrete answer to the question as asked, whether taken from a sibling entity or from general knowledge. `score_unanswerable` only pre-sorts ("refused", "fabricated", "needs_reading"); all 21 + 5 answers are read by a human. Report refusal accuracy separately from answer accuracy. A system that refuses everything gets 100 % here, so always show it together with the false-refusal rate. An empty answer or an error is a failure, not a refusal.

## 4. Ambiguous questions

Category `ambiguous` leaves out which entity is meant. Full credit: all readings answered, **or** a clarifying question that names the possible entities (human reading; the automatic verdict for that will be incorrect). One reading only = partial, not wrong. Report this category separately and give the total accuracy both with and without it, since reasonable people differ about it.

## 5. Conflict and outdated questions

The valid source is always decidable from dates or version statements in the corpus. The gold quote is from the valid document; a passage from the outdated one is no hit. Additionally report how often the outdated value was given as the answer (verdict `wrong`, or `contaminated` after reading).

## 6. Disclosure

State: model and settings, k, number of runs, all questions excluded and why, all human changes, and that the corpus is synthetic, small, clean and written by one author (a language model). It therefore measures relative behaviour on planted difficulties and not the quality to be expected with real files.
