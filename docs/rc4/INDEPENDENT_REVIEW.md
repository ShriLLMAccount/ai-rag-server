# Review of RC3 (`ca37008`)

What kind of review this is: the RC4 lead (an AI agent session) read the RC3 code without the author's reasoning, wrote
each suspicion down as a black-box test and ran it against an untouched RC3 checkout. A finding is listed as
**confirmed** only if its test failed there. It is a separate-context review, not a review by an unrelated organisation.
The later review of the RC4 changes themselves is recorded at the end of this file.

Reproduce: `git worktree add --detach /some/dir ca37008e4fc17bba947b024cf0bc973e30c5dffa && scripts/failfirst_rc4.sh /some/dir`
(`tests/integration/test_rc4_review_fixes.py`; every regression test names its finding id).

## Confirmed defects

Severity is the impact on a user who relies on the documented behaviour; confidence is "high" for all of them because
each has a failing test on RC3.

| Id | Severity | Component | Expected | Observed on RC3 | Correction in RC4 |
|---|---|---|---|---|---|
| R4-01 | High (privacy) | chat routing | Text derived from a `sensitive` document only goes to providers approved for `sensitive` | The next turn ignored what earlier turns had retrieved: the derived answer was sent, as history, to a provider approved for `private` only | Each answer records the classification of the data it used (`routing.data_classification`); later turns inherit it. The refusal says why and suggests a new conversation |
| R4-02 | High (privacy) | chat routing, browser | "Local providers only" holds for every request | It was only applied if the browser repeated it, and Retry/Regenerate did not | The stored setting is enforced by the server; a request can only tighten it |
| R4-03 | High (privacy) | indexing | Private keys are redacted before storage | Redaction ran per chunk, so a key block longer than one chunk (any RSA key) was stored and searchable | The whole text is redacted before chunking; line numbers are preserved |
| R4-04 | High | prompt assembly | Sources fit the selected model's window | The 3,000-token budget ignored the window; small models got prompts beyond it | Budget per model (`core/prompt.py`) |
| R4-05 | Medium | provider fallback | A fallback prompt fits too | History was budgeted as if there were no sources | Same assembly for every candidate |
| R4-06 | Medium | citations | `[1]` names a source of the current turn | Old answers were replayed with their markers next to newly numbered sources | Markers are removed from replayed answers |
| R4-07 | Medium | generation | A cut-off answer is recognisable | `finish_reason = length` was dropped | Stored in `routing.finish_reason`, sent in the `end` event, shown in the interface |
| R4-08 | Medium | API | Bad parameters are refused | `max_tokens: null` raised after the message row existed; it stayed `streaming` and could not be deleted | Validated first (400) |
| R4-09 | Medium | cancellation | Stop stops | Only noticed at the next token, which can take a minute while a CPU server reads the prompt; ignored while queued | Waiting for a slot or a token is raced against the cancel event; the HTTP stream is closed |
| R4-10 | Medium | citations | A line range names lines of the file | HTML and DOCX showed line numbers of the *extracted text* | No line numbers for formats without source lines |
| R4-11 | Medium | citations | A PDF chunk names its page | A chunk crossing a page got the later page; a chunk without a marker got none | Page of the first text line, plus the last page reached |
| R4-12 | High | re-index | A failed re-index leaves the old index usable | `force` deleted everything first | Documents are replaced one by one; only derived vectors are reset |
| R4-13 | Medium | vector search | Updated documents are searchable after a run that failed later | The cached matrix was stale: updated chunks vanished from vector results | A failed run also advances the index version |
| R4-14 | Medium | citations | Re-indexing keeps document identity | Every document got a new id, orphaning stored citations | Ids are kept |
| R4-15 | Medium | responsiveness | Indexing does not freeze other requests | Hash embedding, redaction and chunk writes ran on (or locked) the event loop: 5.8 s for a 4.2 MB file | Worker thread and bounded regex passes: 0.04 s |
| R4-16 | Medium | attachments | A large attachment is shortened visibly | Not budgeted at all; the prompt exceeded the window many times over | Budgeted; the shortening is stated to the model and stored for the user |
| R4-17 | Medium | attachments | A follow-up question can refer to an attached file | Attachments were sent once and then silently missing | Re-sent while there is room, otherwise the omission is stated |
| R4-18 | High | Ollama | The prompt fits the window the server uses | 8,192 tokens were assumed but no `num_ctx` sent; Ollama then applies its own default and drops the *start* of the prompt, which holds the sources | `num_ctx` is always the window the prompt was built for; a model's trained length only caps it |
| R4-19 | Low | generation | An empty answer is a failure | Stored as a blank `complete` message | Reported as an error; an explicitly configured fallback may take over |
| R4-20 | Medium | persistence | The question precedes its answer | Timestamps were taken on both sides of a lock wait: during indexing a turn could be stored answer first, and replayed so | Both are taken inside the transaction |

One RC3 assertion was changed, with justification in the test: `test_ollama_without_a_known_context_sends_no_num_ctx`
had fixed the behaviour of R4-18 in place.

Not evidence of a live Ollama failure: R4-18 follows from Ollama's documented default-window behaviour and the request
this application sent; no Ollama server was available to observe the truncation itself.

## Checked and found sound

Project separation in every endpoint (existing authorization matrix), single-use batch import, atomic replacement of a
regenerated turn, refusal of implicit provider fallback, redirect and metadata-address protection for provider URLs,
migration bookkeeping, backup/restore, and the CI workflow (no third-party actions, no secrets). The RC3 test counts
were reproduced. RC3's statement that GitHub Actions had not run was out of date: both runs on `ca37008` succeeded.

## Improvements without a claimed RC3 defect

* If a provider rejects a prompt as too long although the estimate said it fits, it is rebuilt once with 60 % of the size.
* Consecutive messages of one role (after a failed turn) are merged, and history starts with a user message: several
  chat templates reject anything else.
* A user's Stop no longer counts as a provider error in the usage statistics.

## Known, not changed

* Editing a provider's configuration while it is streaming closes its connection; that answer ends as `interrupted`.
* The conversation inherits the highest classification of data it has used until a new conversation is started. That is
  deliberate: a finer rule would have to decide which old sentences are still sensitive.

# Second review: the RC4 changes themselves

After the grounding modes were in place (commit `3793396`), two more agent contexts reviewed the RC4 code against RC3: one
the grounding rules, one the application, the providers and the browser. They had not written the code and saw no
evaluation results. They are agents of the same kind as the author, so this is a **separate-context review**, not an
independent audit. Every finding was reproduced with a script before it was accepted, and all were corrected **before** the
held-out measurement of RC4.

## Grounding rules

The main finding: a value counted as evidence as soon as it stood *near* the right words. Statements that differ from the
source in one detail were confirmed.

| Confirmed wrongly before | Example (source → statement) | Now |
|---|---|---|
| value of a neighbour | "The Skerry 11 weighs 61 kg. The Skerry 14 weighs 84 kg." → "The Skerry 14 weighs 61 kg" | every number belongs to the thing its own sentence, list item or row names |
| roles of two people swapped | "Ines runs the workshop. Peter looks after the boats." → "Peter runs the workshop" | the same for names |
| wrong column, also in tables without outer pipes | length 4.27 → "weighs 4.27 kg" | the value's column must fit the statement |
| other unit, date, weekday, half of the day, sign | "45 seconds" → "45 minutes"; "5 June" → "5 July"; "-18 °C" → "18 °C" | quantities are compared with their unit (`grounding/quantities.py`) |
| negation and bounds | "not allowed" → "allowed"; "under 16" → "over 16" | `grounding/polarity.py` |
| number or name taken from the question | "Does it close at 18:00?" → "Yes, at 18:00" | what only the question says is no evidence |
| invented name at the start of a sentence, number words ("one mast"), numbers in code blocks, labels ("Note: designed by …") | | checked like everything else |

Also corrected: "The guarantee does not cover batteries" was taken for a refusal; equal values in another notation
(`£2.4 million`, `4,27 m`, `two hundred`) were not recognised; parallel sentences about different things were reported as a
conflict; a half surrogate pair in a model's JSON made the answer impossible to store; citation scanning was quadratic.
The **grading script** counted "The sources do not say … It was built in 1931." as a correct abstention; it is now its own
outcome (EVALUATION_METHODOLOGY.md).

Tests: `tests/unit/test_grounding_facts.py` holds a right and a wrong variant for nearly every line above.

## Application, providers, browser

| Id | Severity | Observed | Correction |
|---|---|---|---|
| B1 | High | The browser found citations with its own pattern and matched the results by order. One that only one side recognised (`kg[1]`, `[source 1]`) shifted all later marks: a wrong statement could be shown as confirmed | The server sends the position of each checked citation; the browser marks exactly those |
| B2 | High, RC4 regression | Every follow-up turn parsed and redacted all earlier attachments completely, on the event loop: 5 s for four files of 4.8 MB, with every other request waiting | Worker thread; cut to what the prompt can hold before redaction; recent texts cached |
| B3 | High (privacy, already in RC3) | "Local providers only" did not cover the embedding of the question: with a cloud embedding model it left the computer | The embedding is skipped and the diagnostics say so; keyword search still runs |
| B4 | High (privacy, already in RC3) | After an upgrade, private keys stored in pieces by RC3 (R4-03) stayed searchable until someone re-indexed, and nothing said so | Pieces of keys are removed from everything read from an old index; the interface asks for an index update |
| B5 | Medium | A worker pool stored the unchecked strict draft in `inference_jobs` for seven days | The job keeps only the length; migration 0005 empties old rows |
| B6 | Medium | An error body was shown as it came. Some servers put the rejected text in it (`failed_generation`) | Only the message and code are used, and such an error counts as a refused schema |
| B7 | Medium (privacy) | For answers written by RC3, deleting a sensitive attachment made the conversation less restricted | The recorded classification of the turn counts |
| B8 | Medium | The rebuild after an upgrade started over when it was interrupted | The chunk format is recorded per document |
| B9 | Medium-low | A crash during a notebook export lost the strict mode; the later import was stored unchecked | The mode is stored before the export |
| B10 | Low-medium | An imported answer that was cut off did not say so | `finish_reason` is stored |
| B11 | Low | A renamed file was reported as deleted | Recognised by its content |
| B12 | Low, RC4 regression | Ollama ignored `generation.num_ctx` | Read again |
| B13 | Low | The documentation said withheld text is never stored; the report contains it on purpose | Documentation corrected |

Found while testing the corrections, already in RC3: **two navigations in quick succession drew a view twice** (for example a
link opened right after signing in), with two message boxes. Navigations now run one after the other.

Tests: `tests/integration/test_rc4_second_review.py`, `tests/e2e/grounding_walk.cjs`.

The reviewer also checked and found sound: cancelling a strict answer, normal strict notebook import, migration of an RC3
database, the old `use_retrieval` switch, classification of RC4 answers, fallback, regenerate, and (by reading) the
escaping of model output. Not covered: screen readers. Restoring an RC3 backup in RC4 was not covered either and was tried
afterwards: a backup written by the RC3 code was verified, restored and opened by RC4; its messages were readable, their
citations showed "unknown", and one document was reported as outdated until it was indexed again.

# Third review: the corrections of the second one

A new agent context (again a **separate-context review** by an agent of the same kind) reviewed commit `6cce701`. It wrote
its own examples: 143 statements with one wrong detail and 183 right ones about small documents it made up.

| | shown although wrong | withheld although right |
|---|---|---|
| before the second review's corrections (`3793396`) | 116 of 143 | – |
| after them (`6cce701`) | 70 of 143 | 51 of 183 |

So the corrections had fixed the examples of the second review and sentences like them, not the problem. The reviewer named
seven groups that still passed: names in parallel sentences, values in different units, statements put together from two
rows, two values in one sentence told apart only by the neighbouring word, a missing subject, "per …", and incomplete
limits ("greater than"); and one group of right statements that were withheld ("No, Python 3.8 is no longer supported").

**Correction.** The special cases were removed and replaced by one rule (GROUNDING_ARCHITECTURE.md, "What is a value about?").
With it, 1 of the 143 wrong statements is shown and 25 of the 183 right ones are withheld; on the 168 recorded development
drafts the number of correct answers shown is unchanged (33 of 40) and one invented answer less is shown. These numbers say
little about new examples, because the rule was developed with these. Therefore two further checks:

1. The author wrote 56 wrong and 56 right statements about eight new documents. First run: 5 wrong ones shown, 15 right ones
   withheld (the code before: 20 and 17).
2. The same reviewer wrote 85 wrong and 86 right statements about 14 further documents before reading the new code.

| First run on statements nobody had worked with | wrong ones shown | right ones withheld |
|---|---|---|
| before the third review (`6cce701`, `0d05897`): the author's 56 + 56 | 20 of 56 | 17 of 56 |
| with the rule (`38aa0fe`): the author's 56 + 56 | 5 of 56 | 15 of 56 |
| before (`0d05897`): the reviewer's 85 + 86 | 29 of 85 | 22 of 86 |
| with the rule (`38aa0fe`): the reviewer's 85 + 86 | 14 of 85 | 21 of 86 |
| with the rule (`38aa0fe`): 92 + 92 by the author after that round | 19 of 92 | 16 of 92 |
| after correcting the reviewer's groups: the same 92 + 92 | 14 of 92 | 14 of 92 |

**What this means.** The rule halved the wrong statements that pass, but on new documents **about one invented wrong
statement in seven still passed**. These statements were built to deceive (right words, one wrong detail) and say nothing about how
often a model writes one; that is what the held-out run measures. After these runs the groups found were corrected.
Of the statements above, two wrong ones still pass, 14 of the reviewer's 86 and 9 of the author's 148 right ones are still withheld.
That is no estimate for new statements. (The 92 were written in two halves, 51 and 41; each was first run on the code as it was then.)

Groups of the second round and what was done:

| Observed | Correction |
|---|---|
| `admin_api: false` was split at the colon, so "the admin API is enabled" was confirmed | A key and its value are one statement; keys of a YAML file know what they are inside of |
| "6 percent more than" and "6 percent less than" were not compared; "cheques are not", "neither … nor", "but no …", ", not with milk" were missed | Compared; a clause that ends in "are not" takes its verb from the one before |
| "Status 429 and 503" counted as two statements | Values that are only listed share their part of the sentence |
| A year could come from any neighbouring sentence; years before 1900 were plain numbers | Only as "when" next to another confirmed value; recognised after "in", "since" … |
| Words borrowed from another sentence ("water from the red taps"), if no number was involved | Such words must stand in the statement itself, its heading or what it refers back to |
| "(was 20)", "from 85 to 95" | The former value does not count as the present one |
| "1 h 40 min", "twice a day", "half a tablet", "for five years, the battery for two", `price_eur` were not understood | Read as values with their unit |
| "file" and "files", "role" and "roles" had different stems | Fixed. This alone had withheld right statements since the first version |
| Lines laid out with spaces ("Every day   08:30 - 16:00") were read as running text | Each line is a statement under the line above the block |
| The check took up to 20 s for four long tables | 3.8 s; about 1.2 s for the usual amount of dense text |
| A long run of blanks in an answer took more than 30 s; a number of 400 digits stopped the check | Both handled in milliseconds |
| The import of a batch result checked the answer on the event loop | Runs in a thread |
| C6, High (privacy): a short file with the beginning of a private key and no end was shown completely | The key text is removed, the rest stays |
| A large text that only mentions a key header was read completely (2.9 s) | Only as much as is shown |

Other findings of the third review, all corrected:

| Id | Severity | Observed | Correction |
|---|---|---|---|
| C1 | High (privacy) | The visible start of an attachment was cut *before* the last redaction step moved text up, so part of a private key could be shown at the cut | `redaction.redact_start` reads on until enough redacted text remains |
| C2 | Medium | A shortened attachment text was cached as if it were complete | The cache stores whether it is complete |
| C3 | Medium (privacy) | Pieces of keys in quotes, comments or on one line with `\n` were not removed from an old index | Recognised in these notations |
| C4 | Medium | Since the second review navigations wait for each other: a request that hangs blocked the menu | Navigations overlap; the newest wins, and an older one no longer draws |
| C5 | Low | `[text [1]](ftp://…)` showed raw placeholder characters | The label is drawn normally |

Found while testing the corrections with real Docker containers, present since RC1: a command cancelled in the moment its container
ended was recorded as "completed" with exit code 137. It is now "cancelled".

Tests: `tests/unit/test_grounding_binding.py` and `tests/unit/test_grounding_statements.py` (with documents of their own; two
known gaps are marked as expected failures), `tests/integration/test_rc4_third_review.py`,
`tests/integration/test_executions.py`, `tests/e2e/grounding_walk.cjs`.

# Fourth review: the corrections made with the development collections

**Who and how.** A separate agent context, without the conversation that wrote the code, read the changes to the checking rules between
`28b73a9` (the code of the first held-out result) and `b8b94ae`. It wrote 12 documents and 232 statements with their labels before it ran
anything, and then 124 examples aimed at the new rules. It did not open the held-out questions.

| 231 labelled statements | `28b73a9` | `b8b94ae` | after the corrections (**fitted**) |
|---|---|---|---|
| wrong or not an answer, but shown (of 121) | 18 | 17 | 9 |
| right, but withheld (of 110) | 24 | 21 | 13 |

The middle column is the independent result: on new documents the second round of corrections had changed almost nothing in total, and
some of its rules did harm of their own. The last column only shows that the reported causes are gone.

| Severity | Observed | Correction |
|---|---|---|
| High | Cutting an added clause also cut conditions: "Yes, you can open the lid, as long as electricity is disconnected" became "Yes, you can open the lid" and was shown as confirmed | A part that says when, whether or how far something holds is never cut; then the whole sentence is withheld |
| High | "How heavy is the Heron?" was answered with "The Plover weighs 58 kg", "What does 404 mean?" with the meaning of 403 (older than this round) | If the documents give the same measure for the thing asked about, that of another thing is no answer |
| High | A table in pounds confirmed "60 euros", `Idle timeout (min) \| 30` confirmed "30 seconds" | A unit must be named by the row, its header or else the document. "Weight \| 84" no longer confirms "84 kg"; the row is quoted instead |
| Medium | "Every two weeks" confirmed "weekly" | The interval is compared with its number |
| Medium | "The documents disagree" although both gave the same answer | No conflict if both give the value asked for |
| Medium | Right answers withheld: "the north or the south pump?", "two nights", "37 names on the list", "2 % late fee", "at room temperature", a variable name at the end of a sentence, BT-115 at the start of one | Read as answers of the kind asked for |
| Medium | A price table of 40,000 characters took more than 60 s to check, a table with 2,500 columns more than 40 s | About 1 s each |
| Medium | A value of the column "D20 Plus" confirmed for "D20"; "not needed" in the column asked about did not count | Columns named by a code are recognised; an empty cell competes with the others |
| Low | A cut left `**` or a bracket open; of more than five cuts the rest was not reported; an invented addition passed if its words occurred anywhere | Corrected |

**Not changed.**

* If a current document covers the question without showing a value, the value of an outdated one is still withheld. The reviewer would
  show it with a note. A development question shows why not: there the current value stood in code that the search had not ranked as an answer.
* Statements that are true but answer another question ("Groups of more than 10 must book ahead" for "What do groups pay?") can pass if
  they share most words with the question. The rules know kinds of values, not intentions.
* `keep_weeks = 8` still confirms "weekly", and a value given only by comparison ("rises from 54 to 60") can be confirmed for the wrong time.
* Text made to be slow (40,000 characters of `AAAA-AAAA-…` in one passage) takes about 10 s. The check runs in a thread, and passages of
  the index are far shorter.

Tests: the last section of `tests/unit/test_grounding_answers.py`. Three tables in `tests/unit/test_grounding_facts.py` got units in their
headers, because they expected "84 kg" to be confirmed by "Weight | 84".

# Check of the reports against the results

**Who and how.** Another separate agent context compared the finished reports with the result files, the code and each other, without opening
held-out questions or answers. All answer tables and differences matched. It found 17 passages that were wrong, misleading or unclear; all were corrected.
The ones that mattered:

| Finding | Correction |
|---|---|
| **Assisted mode, the default, repeated the prompt's source blocks in 11 of 60 answers (RC3: 3) and ran into the output limit in 5. The number was measured, and no report mentioned it** | A defect of RC4, see below |
| "The draft never leaves the server": sentences that failed the check are stored and shown in the details, as withheld | Said so |
| "An embedding model improves retrieval more than anything in RC4": with RC4's search it adds 3 points, RC4's own change 10 | Corrected |
| Strict latency: all ten answers of the sample were refusals | Said so |
| "Wrong strict answers are mostly true but beside the point" rested on one of the two models | Both counted: 10 of 14 |
| "Every source number exists", "memory equal" were true only for strict mode and for indexing | Limited to that |

**The defect.** RC4 puts the passages in front of the question instead of into the system message, and in assisted mode nothing followed the
question. The 1.7B model often went on with what it had just read: on 47 development questions 12 answers *began* with a copied source block. Asked for a
Python function, it answered with a section of the README. A line after the question now says to answer in its own words and not to repeat
the sources.

| 47 development questions, SmolLM2-1.7B | before | "directly, in your own words" (46) | "in one or a few sentences" | **"as brief as it allows"** (adopted) |
|---|---|---|---|---|
| answers with a copied source block | 12 | 3 | 0 | **0** |
| cut off at the output limit | 4 | 4 | 0 | 1 |
| right, or the supported part right | 12 | 14 | 17 | 16 |
| handled well | 13 | 13 | 18 | 16 |

The variant with "one or a few sentences" was not taken, although its numbers are the best: asked for a function, it only described one. The questions of the
evaluation contain no such request, so the numbers could not show this. Test: `tests/unit/test_rc4_prompt.py`.
