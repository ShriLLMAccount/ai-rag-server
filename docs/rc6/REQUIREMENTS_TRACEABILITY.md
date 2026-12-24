# Requirements traceability

Implemented in `requirements.py`, `evidence.py`, migration `0007`; page: tab **Requirements** of a run.

## The chain

```
words of the task ─▶ requirement R3 ─▶ step 2 "covers R3" ─▶ approved patch ─▶ test for R3, result, files ─▶ state of R3 ─▶ completion report
```

Each link is a stored row, so the chain survives a restart, a pause, another model, a new plan and shortened requests.

## How requirements are found

No model is involved. Every sentence, list entry, table and code block of the request, every section of a Markdown specification, every acceptance criterion and
every restriction becomes a row with

| Field | Content |
|---|---|
| key | `R1`, `R2` …, stable for the whole run |
| quote, source, position | the original words and where they stand; never changed |
| text | the wording that counts; you can correct it. Entries of a list get the sentence that introduces the list |
| type | behaviour, what has to stay as it is, speed or memory, tests, documentation, restriction, not part of the task, explanation |
| priority | must, or optional ("nice to have", "if possible") |
| question | what cannot be decided from the text ("appropriate", "as discussed") and your answer |
| decision | confirmed, waived or does not apply, with a note, who, when, and for which files |
| revision | raised by each change of the wording; evidence for an older wording no longer counts |

If in doubt a sentence is a requirement. Sentences that are read as an explanation or as out of scope are listed below the table and can be moved.
A specification with more than 300 points is summed up by section, visibly.

## What you can do

At any time: correct, add, waive, answer a question. After the plan you can also confirm by your own judgement, or name an existing test for a requirement. A new wording
ends the evidence for the old one; a point that is added after the plan has no step, and the table says what you can do about it. A decision counts only for the list and
the files that you saw: from an old window it is refused. A change of the list makes an open approval of the plan invalid, because the approval was for another list.

## What a model may do

It sees the task with the keys in the text (`[R3] An empty list returns 0.`) and says which step is for which key. If no step names a point, the application
gives it to the step that fits best and says so; it never invents a step. A model cannot delete, reword or fulfil a requirement.

## States

| State | Meaning |
|---|---|
| not started, planned, a test is ready | nothing was changed yet |
| **verified** | shown for the present files, see [ACCEPTANCE_VERIFICATION.md](ACCEPTANCE_VERIFICATION.md) |
| confirmed by you | your judgement, valid until a file changes |
| changed, please look at it | the application found the change (for example the README), but cannot judge it |
| no test of its own | tests of other points use what it names |
| changed, not verified | nothing shows it |
| its test also passes without the change | the test shows nothing, or it was true before |
| to be tested again | files changed since |
| failed | a test or a look-up contradicts it |
| left out or stopped | its step was skipped or did not succeed |
| waived by you, does not apply | your decision |

## Limits

* The rules know English and a little German. Other languages become one requirement for each sentence, of the type "behaviour".
* One sentence with several demands is one requirement. It is verified when its tests pass, even if they look at only one of the demands. The page lists
  values and names of the sentence that no test mentions ("not looked at").
* Requirements that follow from the task without being written down are not found.
