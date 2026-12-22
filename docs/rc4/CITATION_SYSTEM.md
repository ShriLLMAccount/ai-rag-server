# Citations and evidence (RC4)

## Five things that are not the same

| Question | How it is decided | Where |
|---|---|---|
| Does the answer contain a citation? | a marker such as `[2]` is in the text | `markers.py` |
| Is it **valid**? | source 2 was given to the model | `markers.valid / invalid / malformed` |
| Is the source **relevant**? | it covers the words of the question | `relevance.py`; used in strict mode |
| Does the source **support** the sentence? | the facts of the sentence stand there, about the same thing | `verify.py`; `confirmed / unconfirmed` |
| Is the answer **correct**? | only a person or a reference answer can tell: the document may be wrong, or the sentence may misread it | measured in the evaluation, never claimed by the application |

RC3 showed the second as if it were the fourth. RC4 keeps them apart, in the data and on the screen.

## What is stored with an answer

For each source given to the model: number, `document_id`, `document_sha256`, `path`, `title`, `start_line`, `end_line`,
`page`, `symbol`, retrievers, the excerpt as the model saw it, and why the document calls itself outdated, if it does.
`chunk_id` is stored as well but changes with every re-index; document id, hash and excerpt are the stable parts.

For the answer (`messages.grounding_json`): mode, outcome, reason, the checked statements with their position, status,
confirming passages (literal text and lines) and issues; the statements that were withheld; conflicts; notices (outdated
source, instructions found in a source); for every marker its number, state and position in the text; and the duration of
the check.

Line numbers appear only where the document's lines are known. Text extracted from PDF, DOCX or HTML has none, and PDF
passages name a page only if the whole passage is on it. Nothing in a citation comes from the model except the number, and
the number is checked.

## Markers

* `[1]`, `[1, 3]`, `[2-4]`, `[source 1]` and `84 kg[1]` are understood; other bracket styles (`【1】`) are counted as
  malformed. Array indexes (`x[1]`, `row[1] = 5`) and links are not mistaken for markers.
* The browser does not look for markers in a checked answer. It draws those the server reports, at their positions, so a
  mark cannot slip to the next sentence.
* A number without a source is shown as invalid and never linked.
* In strict mode the application places the markers: each kept sentence carries the numbers of the passages that confirmed
  it, whatever the model wrote. In assisted mode the model's markers stay where they are, each with its state.
* A source is never listed as "used" merely because it was retrieved.

## On the screen

The panel under an answer shows: the outcome in words; the sources the answer refers to and those only retrieved; for each
statement its status, the confirming passage and the lines; what was withheld and why; documents that disagree, both
quoted; and whether a cited document was changed or removed since. Colours are accompanied by words.

## Changed and deleted documents

The excerpt and hash stay with the message, so an old answer remains explainable. When a conversation is opened, each
source is compared with the index as it is now: `current`; `moved` (the document changed or was renamed, the passage is
still there, with its present lines); `changed` (the passage is gone); `deleted`. A re-index keeps document ids.

## Limits

* The check compares facts and words. It can confirm a sentence that reuses a passage's words but twists its meaning (roles
  swapped within one sentence, "from 17:00 to 08:30" for "from 08:30 to 17:00"), and does not recognise a correct paraphrase in completely different words (shown as *uncertain*).
* Assisted mode marks statements from general knowledge as *not found in the documents*. That is not a verdict on their truth.
* Conflicts are found only between numbers that count the same thing, in passages that both match the question. On the
  development split that finds 4 of 6; contradictions in words, or between a date and a duration, are not noticed.
