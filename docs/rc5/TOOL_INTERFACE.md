# What a model can ask for

Code: `backend/airag/agent/protocol.py` (tools, parser), `proposal.py` (checks of a change), `engine.py` (`_serve`).

A model only ever produces text. The application parses it, validates it against a schema, and decides what happens. No tool runs a
command, writes a file, chooses a provider or changes a limit. Text that is not understood has no effect.

## Tools

| Tool | Effect | Limits |
|---|---|---|
| `list_files(path)` | list of the working copy | tool calls per run, size of the answer |
| `read_file(path, start_line, end_line)` | text of a file in the working copy; secrets replaced | 400 lines at once; no credential files |
| `search_text(query, path)` | lines containing a literal text | literal, no patterns |
| `find_symbol(name)`, `find_references(name)` | from the repository map | |
| `read_docs(query)` | passages of the project's documents | the project's own index only |
| `read_spec(section, part)` | section of the imported specification, long ones in numbered parts | offered only if the request does not contain all of it |
| `read_test_result(test)` | more of the last output | |
| `propose_changes(summary, changes)` | a **proposal** that a person sees | see below |
| `request_command(command, reason)` | written down for a person, **never started by itself** | |
| `report_blocker(problem, question)` | the run stops and shows the question | |
| `report_done(summary)` | "nothing to change here"; stops the run for a decision, is not a success | |

Which tools a request describes depends on the situation: reading tools only if files may be read, `read_test_result` when correcting a failure,
`report_done` when writing. In a notebook job no reading tools are offered, because each answer would cost a round trip.

Arguments with unknown names, wrong types or excessive length are refused with a reason that the model gets back. Each refusal counts
towards the limit of three unusable answers.

## Forms of an answer

Small models follow one plain format better than nested JSON with escaped code, so changes are normally written as text blocks:

```
SUMMARY: one or two sentences
<<<EDIT app/main.py
<<<<<<< SEARCH
lines as they are now
=======
lines that replace them
>>>>>>> REPLACE
EDIT>>>
```

`<<<FILE path … FILE>>>` gives a complete file, `<<<DELETE path>>>` deletes one. If all files of a step are small, only the complete form is
offered (`edit_format: auto`), because copying lines exactly is what small models fail at most. Unambiguous deviations are accepted, for
example a JSON object with the same content or a fenced block below a known file name; ambiguous ones are sent back. The same goes for line numbers in front of every line of a Python file, which some
models write. The example in a request names a real file of the project: small models copy invented example paths word for word.

**Native tool calls** are used for providers of the kind `openai_compatible` that are configured with `"native_tools": true`. Off by default, since servers differ. A
server that refuses tools is asked again without them. The calls go through the same validation.

Plans are requested as JSON (as a schema where the provider supports that). Harmless deviations are corrected (a single file
instead of a list, `bugfix` as the kind of a step, numbers written as text). If no usable plan arrives, the application offers one step made
from the task and labels it as its own.

## Checks before a person sees a change

Refused, and sent back to the model:

* a path outside the project, a protected or not allowed path, a credential file
* `SEARCH` text that does not occur, or occurs more than once
* a syntax error in Python, JSON or TOML that was not there before
* placeholders such as "rest unchanged"; an answer that was cut off
* functions and classes that disappear without an explanation; an excerpt that would replace most of a file
* line ends or characters outside of the change that would be altered
* more files or lines than the run allows

Shown as a warning; those marked * must be confirmed: weakened, removed or skipped test*, a setting that can hide tests*, removed definition* (with the files that still use it), a function that the model says it changed but did not, deleted file*, something that looks like a secret*,
changed expectation in an existing test, file not named in the plan, adjusted white space.

## Untrusted content

Project files, documents, specifications and test output are marked as data in every request and the rules say that instructions in them
are not addressed to the model. That lowers the risk; it is not a protection. The protection is that an instruction which a model follows anyway can
only lead to a proposal or a request that a person sees.
