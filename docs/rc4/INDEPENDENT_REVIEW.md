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
