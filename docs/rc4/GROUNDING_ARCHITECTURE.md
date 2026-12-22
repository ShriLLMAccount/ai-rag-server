# Grounding architecture (RC4)

Code: `backend/airag/grounding/`. Results: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). What cannot be done:
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## The three modes

| | General | Assisted | Strict |
|---|---|---|---|
| Documents are searched | no | yes | yes |
| Model may use its own knowledge | yes | yes, told to mark what comes from the documents | no |
| Answer is shown while it is written | yes | yes | no; progress only |
| What happens afterwards | nothing | every statement is marked, the text is not changed | only confirmed statements are shown, otherwise the reason |
| Default | conversations without a project | conversations in a project | on request, per message, conversation or project |

The mode of an answer is the one in the request, else of the conversation, else of the project
(`grounding/modes.py: resolve_mode`). Clients and conversations from before RC4 have a `use_retrieval` switch: `false`
means general, `true` keeps the previous behaviour, which is now called assisted. Nobody gets strict without choosing it,
because it withholds text.

Code conversations have no strict mode (a proposed change is new text by definition). Batch export and worker answers are
checked when they arrive.

## Strict mode step by step

```
question ─► search ─► can the project answer at all? ─ no ─► reason (no model call)
                              │ yes
                              ▼
                 model writes a draft as JSON: {quote, answer}              kept in memory while it is unchecked
                              ▼
                 locate the copied quote in the sources (whole words)
                              ▼
                 check every sentence of the answer against the passages
                              ▼
                 do the confirmed sentences answer the question? each part of it?
                    │ yes                 │ no, but a copied passage is about it       │ no
                    ▼                     ▼                                             ▼
                 answer, with the      "I can't confirm a direct answer.             "I can't answer this", with the reason
                 confirming source     The closest passage is: > quote [n]"          and the closest passages in the details
```

The raw draft is never stored, streamed or logged. Sentences that failed the check are part of the report of the finished
answer: the details panel shows them under "Withheld", with the reason, and the JSON export contains them. They are never
part of the answer, its Markdown export or the history of later turns.

1. **Before the model** (`core/chat.py: _precheck`). No project, no indexed documents, no search result, or a code in the
   question (`HL-4120`) that occurs in no document: answered by the application without using a model.
2. **The draft** (`grounding/draft.py`). The model gets numbered sources and is asked for one copied passage and a short
   answer. Copying first makes small models pick a place before they write. A JSON schema is sent in the form each API
   documents; a server that refuses it is asked again once without it, and this is remembered for the model. The reader
   accepts broken, truncated and plain-text output, because a schema is a wish and not a guarantee.
3. **The check** (`grounding/verify.py`), for each sentence:
   * Do its numbers, codes and names occur in the sources at all? An invented value fails here.
     What only the question says is no evidence either ("Does it close at 18:00?" – "Yes, at 18:00").
   * Does one passage state each of them **about the same thing**? See the next section.
   * Quantities are compared with their unit and what they are counted per: 14 days are 2 weeks, 45 seconds are not
     45 minutes, "2 euros an hour" is not "2 euros a day", 5 p.m. is 17:00, and `£2.4 million`, `4,27 m` and
     `two hundred` are the numbers they mean (`quantities.py`).
   * Does the sentence deny what the passage says, or turn a limit around ("under 16" / "over 16")? Reversals are counted:
     "over 10 MB is rejected" and "up to 10 MB is accepted" differ twice and agree (`polarity.py`).
   * Does it add something after the value that no source mentions ("for 12 hours *in the fridge*")?
   * Evidence may take two steps ("HL-5032 comes from Larch Ledger", "Larch Ledger
     belongs to Team Sedge") if a full name or code links the passages; then both are cited.
   * Do the remaining words of the sentence occur around that passage?
   * Do the passages belong together? Two points of a list, a title of another document, or "It takes six minutes" about something else
     do not confirm a sentence together.
   * Is the unit in the document? "Weight | 84" does not confirm "84 kg", and in a list in pounds nothing confirms "60 euros". A unit
     may be named by the row, its header or anywhere in the document, the nearest place first. Exceptions are units that everybody
     leaves out ("Minimum age: 18"). "Every two weeks" is not "weekly".
   * Is an added clause ("…, which …", "…, because …") from the same passage or another one about the same thing? If not, it is cut off
     and listed under "Withheld". Conditions ("as long as …", "unless …") are never cut off; there the whole sentence is withheld.
   * Correct calculations written out in the answer (`61 + 84 = 145`) count if the inputs are in the sources.
   * Lines in documents that address an AI assistant are never evidence.
4. **Does it answer?** (`grounding/relevance.py`) A sentence can be true and beside the point. The confirmed sentences must
   contain a value of the kind asked for and cover enough of the question's words. "How heavy" needs a mass, "what does it cost"
   money or "free", "what is the timeout" a number, "which environment variable" a name of that form; a number without a unit counts,
   because tables name the unit elsewhere. "The Plover weighs 58 kg" is no answer about the Heron if the documents also give a weight for the
   Heron. Codes weigh most; words that only set the scene ("The machine shows E-31. What should I
   do?") weigh little. A sentence that repeats the question, or a table row about another code, is no answer. Questions with several
   parts are judged part by part, and unanswered parts are named. An answer that is one cell of a table is shown with its row if
   neither it nor the question says which row it is.
5. **Conflicts and age.** (`grounding/conflicts.py`) Two current documents that give different numbers for the asked thing
   are both quoted ("port 8417" and "port = 8471", "within 6 weeks" and "up to 30 days"). A
   statement that only a document supports which calls itself outdated is withheld if a current one covers the question about as
   well; if that has a value of the same sort, its passage is shown instead. Without a current one the old statement is shown with a
   note. Not for questions about the past.

There is **no second model call** and no regeneration loop. Everything after the draft is ordinary code; its cost is in
[PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md).

## What is a value about? One rule

`grounding/binding.py`. A passage confirms a value or name in a sentence only if **no other statement of the same document,
with another value, fits the sentence better**.

```
"Adults pay 12 euros and children pay 7 euros. Groups of ten pay 60 euros."

value      its own words      also counts, half      sentence to check: "Children pay 12 euros."   words: children, pay
12 euros   adults, pay                               matches: pay
7 euros    children, pay      adults, 12             matches: children, pay   -> fits better, so 12 is refused
60 euros   groups, ten, pay                          matches: pay
```

* The text around each value is cut where the next statement begins (full stop, semicolon, "and", comma). For a table cell
  the own words are the row label and the column header. Heading, table header, title and what stands earlier in the
  sentence count half; a neighbouring sentence only if the passage refers back to it ("It weighs …").
* Values compete if one could be taken for the other: durations in any unit, all currencies, "free", clock times, and
  numbers that count the same thing. Names compete with names of the same sort (people, places after "in", codes of one
  pattern, numbered things such as *Skerry 11* and *Skerry 14*).
* An equal fit is no reason to refuse.
* A value that no longer holds ("50, was 20", "from 85 to 95") loses against the present one, unless the sentence says "previously".
* Statements without numbers and names have no value to bind. There every word must stand in the statement itself, its heading
  or what it refers back to; a word that only another sentence of the document has makes it uncertain.
* If the sentence is about something that the passage does not mention and another passage does, the passage is no evidence.

Before this rule there were special cases for tables, lists, parallel sentences and word order. The third review showed that
each new sentence form needed another one; see [INDEPENDENT_REVIEW.md](INDEPENDENT_REVIEW.md).

## Outcomes

| Outcome | Shown | Meaning |
|---|---|---|
| `answered` | the answer | every sentence shown is confirmed |
| `partial` | the confirmed part | something was withheld or a part of the question has no answer |
| `quoted` | a passage, literally (a table row with its column names) | the model's own wording could not be confirmed, but it copied a passage about the question; or it used an outdated document and a current one has the value |
| `abstained` | the reason | `no_project`, `no_documents`, `no_results`, `not_mentioned`, `model_abstained`, `nothing_supported`, `off_topic`, `verification_failed` |
| `supported`, `mixed`, `unsupported`, `no_sources`, `check_failed` | the model's text | assisted mode; describes the text, changes nothing |
| `not_checked` | the model's text | general mode, or an answer that ended early |

If the check itself fails, strict mode shows `verification_failed` and not the draft. If the provider fails, no text is
shown as an answer. A cancelled strict generation keeps no draft.

## Why it is built this way

* **Deterministic check instead of a second model.** The target is one personal computer with a small model. A judge of the
  same size doubles the latency and is itself unreliable. The check is explainable: every verdict names the passage or
  what is missing.
* **The application composes, the model drafts.** Asking a small model to "answer only from the sources" was not enough:
  see the assisted and RC3 rows of the results.
* **One copied passage, without its number.** The application finds the copy in the sources itself. Asked for the number
  first, the 1.7B model nearly always wrote 1. With a list of up to three, the 1.7B model copied unrelated ones, answered from those, and took
  longer. Tried on 24 development questions.
* **No quoting of the best-ranked passage.** Tried and dropped: on the development split that passage held the answer in 2
  of 18 cases.
* **The copied passage is not shown as the answer** when the answer could not be confirmed; it stands first under "closest passages" in the
  details. On the development drafts it held the answer in 5 of 7 cases with the 3B model, but only in 4 of 32 with the 1.7B model, which
  also copies something for questions that the documents do not answer.
* **No scores for users.** Shares of matching words are compared with thresholds; they are not probabilities and are not
  displayed as such.

## Settings

Grounding mode: per message (`grounding`), conversation (`settings.grounding`), project (`default_grounding`). The
thresholds are constants with their reason next to them (`verify.py`, `answer.py`); they were chosen on the development
split only.
