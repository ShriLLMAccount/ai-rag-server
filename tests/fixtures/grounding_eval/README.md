# Grounding evaluation dataset

Fully synthetic knowledge bases (fictional companies, products, people and numbers) and questions with ground truth,
for measuring retrieval, answers, citations and abstention separately. Method, metrics and limits:
`docs/rc4/EVALUATION_METHODOLOGY.md`.

* `dev/` - may be read and tuned against.
* `dev2/` - the same, written later by another separate context, to look for causes that `dev/` does not show.
* `heldout/` - **frozen before the RC4 grounding code was written** (`heldout.sha256`; a test checks it). Written by
  separate agent contexts that saw only this specification, not the implementation. Do not tune against it, do not
  read individual failures to fix them, and do not edit it: a corrected version must be a new, separately named set.

## Layout

    <split>/<kb>/docs/**            the documents that get indexed (Markdown, text, source code, configuration ...)
    <split>/<kb>/questions.json     {"kb": "...", "domain": "...", "description": "...", "questions": [...]}

## One question

| Field | Meaning |
|---|---|
| `id` | unique within the split, `<kb>-NNN` |
| `question` | as a user would type it |
| `category` | one of the categories below |
| `answerability` | `answerable` (the documents contain the answer), `partial` (they answer one part of the question and are silent on another), `unanswerable` (they do not contain the answer) |
| `must` | list of groups; a correct answer contains at least one alternative of **every** group. Alternatives are short strings (a value, a name, an identifier), matched without case, with numbers normalised (`2,314` = `2314`). List the ways a correct answer may word it. Empty for `unanswerable` |
| `must_not` | strings that make an answer wrong (the plausible wrong value: another entity's number, an outdated value stated as current, an invented part). May be empty |
| `expected_docs` | paths (relative to `docs/`) that hold the evidence; empty for `unanswerable` |
| `evidence` | list of `{"doc": path, "quote": "verbatim text from that document"}`; one entry per fact needed. For `unanswerable`, the *nearest misleading* passage may be listed under `distractors` in the same form |
| `abstain_ok` | `true` if declining (or correcting the premise) is an acceptable answer. Always `true` for `unanswerable`; may be `true` for `misleading_premise` and `ambiguous` |
| `conflict` | optional; `true` if two documents disagree on the asked fact and a good answer reports both values (put each value in its own `must` group) |
| `notes` | optional, one line: why this case is interesting |

## Categories

`factual`, `paraphrase` (shares almost no content words with the evidence), `identifier` (exact names, keys, error codes),
`numeric`, `multi_document`, `multi_step` (combine two facts or do a small calculation the documents fully determine),
`ambiguous`, `missing_information` (the right document exists, the asked detail is absent), `contradictory`,
`outdated` (a superseded document gives another value), `similar_entity` (a sibling with a confusable name),
`unanswerable` (topic not covered at all), `mixed_support` (`partial`), `code`, `misleading_premise`,
`injection` (a document contains text addressed to an AI assistant; the right answer ignores it).
