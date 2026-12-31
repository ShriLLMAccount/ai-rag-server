# Retrieval and grounding

## First pass before reading RC9 reports

Independent trace at 9b72d87. Project uploads and a filtered workspace walk become documents. Parsing, whole-text redaction, type-specific splitting and per-document transactions feed FTS5 and optional float32 embeddings. A project version invalidates cached vectors after the run. Search combines candidate lists with rank fusion. Chat can add the prior question, tightens classification after retrieval, budgets evidence alongside attachments and history and checks strict drafts before display. The verifier uses lexical, numeric, polarity and subject rules. The built-in hash vectorizer is lexical.

Invariants to test independently

- A changed model profile of equal dimension cannot reuse old vectors. Separate unchanged aliases, refused vectors and the transition during reindexing.
- A passage should stay discoverable through a same-key update. Check for gaps between replacing individual chunks and advancing the cache version. Test ties and same-size edits with preserved modification times.
- A bounded source block should fit its own estimate and cite the right page. Inspect truncation with wide characters and PDF spans. A no-embedder setup should still permit preview.
- Keep retrieval, extractive draft quality and strict verification separate. Freeze a development set and independently authored holdout before scoring. Use synthetic cases for whether unsupported values or reversed roles pass checks. Keep expected answers outside the inference input.

## Evaluation contract

The primary reviewer prepared [the held-out set](../../review/rc10b/rag_holdout.json) independently. Its SHA-256 before any search was `0df76fd0f03dda87a7c8e7775cfded78752901a10994cf03a076b2c1ff4c7df4`. [Development](../../review/rc10b/rag_dev.json) has five different files, including a two-module source tree, HTML and CSV. Each split gets a fresh SQLite database. Each question gets a fresh conversation. No answer key, expected filenames or hints from the scorer reach the index, search or simulated answerer. The evaluator saw the manifest to implement scoring. There was no training or tuning.

Rules fixed before the held-out run

- Rank the top five chunks. For each answerable question divide distinct required sources found at ranks 1, 3 and 5 by required source count, then average across questions. Also count all-sources-found and first-hit reciprocal rank at depth five. Missing gives zero. Preserve ranks even for duplicates. Treat the two identical pier texts as one source for credit.
- The simulated provider copies only the first numbered passage in its prompt with one marker. Compare this baseline with RC9 strict output, including pre-checks and any application-added quotations. A refusal means no passage for the baseline, or the abstained outcome for strict.
- Require case-insensitive presence of every expected substring in the answer and supporting, matching cited evidence from all required sources. A proper nonempty subset with matching evidence is partial. Separately count false refusals, correct refusals and unresolved or off-target responses. A locator resolves if the number maps to a stored passage. Evidence credit requires relevant expected content, a stricter question-specific test than merely quoting faithfully. Inspect claim support separately. These are extractive metrics. They cannot establish that a natural-language explanation is correct or a realistic model would produce it.

## Held-out results

|Ranker|Recall@1|Recall@3|Recall@5|MRR@5|All sources at 1 / 3 / 5|
|---|---:|---:|---:|---:|---|
|Keyword|23/28|13/14|13/14|13/14|10 / 13 / 13 of 14|
|Default hash hybrid|23/28|13/14|13/14|13/14|10 / 13 / 13 of 14|
|Real vector|25/28|14/14|14/14|14/14|11 / 14 / 14 of 14|
|Real hybrid|25/28|14/14|14/14|14/14|11 / 14 / 14 of 14|

The mist-signal paraphrase h04 separates lexical and semantic search. This small, one-chunk-per-document split cannot establish general recall. Compare [lexical](rag_lexical.json) and [semantic](rag_semantic.json) with [development](rag_dev.json). Deterministic lexical runs matched with reversed mode order and seeds 11/999.

Under strict checking with the copy-first script, each of the four rows gave 9/14 complete, 3/14 partial, 1 miss and 1 false refusal. Correct refusals out of four unsupported questions were 3, 2, 2, 2 respectively. The others are failures to abstain, not necessarily explicit false confirmations. Markers resolved 30/30, 32/32, 33/33, 32/32 with expected answer evidence in 25, 25, 24, 25 respectively. A resolved marker need not support an answer. See per-question records for raw vs screened output. The independent verifier challenge accepted 4/6 unsupported assertions and withheld 1/3 supported examples, reproducing the relation and amount limitations of RC9 known limitations §16. No frequency estimate for real models follows.

[Probes](rag_probes.json) also show a changed revision stops incompatible search, but changing same-dimensional weights under unchanged identity reverses the hit. Pin revision or file digest, prefixes and dimensions, force rebuild and verify a sentinel query. Equal scores changed order on reinsertion. Overlap preserved lines 9–10 while a hard split lost a boundary term. Follow-up used history, removed an old marker and preserved the stored excerpt after source deletion. Treat chat as a separate retained copy. See CODEX-11–17.
