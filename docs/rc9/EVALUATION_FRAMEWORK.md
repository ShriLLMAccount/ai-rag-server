# RC9: evaluation

Two different questions, never mixed:

| | Question | Answers come from | Same result every time |
|---|---|---|---|
| **Test of the application** | Does AIRAG do what it says? | fixed scripts, a clock that the test moves | yes, and that is checked |
| **Quality of a model** | How good are the answers of this model with these settings? | a provider that you choose | no; see *Consistency* |

Results of the second kind say what they are everywhere (page, export, command line, comparison): **simulated**, **real model on your own machine**, or **real model of an outside provider**. A simulated run is never a statement about a model.

Where: **Evaluation** in the navigation (administrators), `airag eval …` in a terminal. Code: `backend/airag/evaluation/`, `api/routes_evaluations.py`, `frontend/static/js/evaluation.js`, migration 15.

## Part A: the application

29 situations (`scenarios.py`). Each one has an installation of its own in a temporary directory, scripted providers, a controlled clock, and a list of checks with what was observed and what was expected.

| Area | Situations |
|---|---|
| conversations | persistence after a crash, interrupted stream, cancellation, restart in the middle of an answer, nine questions at once |
| documents | retrieval, association of citations, wrong and invented sources, missing evidence, unanswerable question, change of the embedding model |
| providers | switching, fallbacks, request of unknown completion, daily limit, unexpected cost |
| privacy | classes of data with a permission that is taken back, offline mode |
| notebooks | export and import, the same result twice and too late |
| code | approvals of the agent, rejection, tests that fail after a change, tests that pass although the code is wrong, proposal from an answer, rejected and outdated proposal, crash of the server, crash during a cloud request |
| research | approval of a question word for word, origin of excerpts, instructions of strangers, private text, daily limit |

* **No waiting for time.** Situations are built with events (a request *is there*, half an answer *was sent*) and with a clock that is moved. Nothing is repeated until it passes.
* **The same twice.** Everything that was observed has a fingerprint. Two runs must have the same one; the page and the test suite compare them.
* **No network.** A connection attempt fails, and fails the situation. Neither the configuration nor the database of the installation is read. On the page it runs as a process of its own without environment variables of the server.
* A situation without checks, or one that breaks, is not passed.

```
airag eval app                         # all; about 20 s; needs no installation
airag eval app cancellation task-recovery --report result.json
```

## Part B: a model

**Data sets** (`evaluation/data/`, format `airag-dataset/1`, checked by `datasets.py`: unknown documents, quotations that are not there, missing facts and equal names are errors):

| Set | Split | Contents |
|---|---|---|
| `harbour-development` | development | 14 questions about invented documents |
| `observatory-validation` | validation | 14 questions |
| `bakery-held-out` | held out | 14 questions |
| `basics-development` | development | 10 questions without documents: arithmetic, order, logic, form |
| `code-development`, `code-validation` | development, validation | 4 programming tasks each, with tests that the model does not see and a solution that proves the tests can pass |

Questions name what a right answer contains (with other spellings), what it must not say, the document and the quotation with the evidence, whether the documents answer it (fully, partly, not at all), a category and a difficulty.
They include misleading premises, outdated and contradictory documents, similar names, instructions hidden in a document, and code.

* Work on the application with *development*, choose settings with *validation*, and measure at the end with *held out*. **The held-out set was written by the same author as the application, in the same session.** It was not used to tune anything,
  but it is not independent; an independent one needs somebody else. Its checksum is frozen in a test, so that a change needs a new version.
* The frozen sets of RC6 are unchanged. `datasets.load` reads their format too.
* To add a set: a directory with `dataset.json` (or `questions.json`) and `docs/` beside the others. Data sets are part of the application and must be free of private text: they are treated as **public**.

**Before anything is sent** the preview says how many requests and texts to embed go to which provider and model, estimated tokens, what is known about the cost (nothing, free only, estimated, *nobody can say*), and why it is not possible if it is not.
The start needs exactly this preview: a changed price, address, set or setting makes a new one necessary. At most 5 repetitions and 1,000 requests.

**The same rules as everywhere.** Questions go through the same chat, registry, approvals, offline mode, prices, limits, slots and record of costs (purpose *evaluation*) as a normal question. There is no other provider if one fails.
A limit in dollars holds for the whole evaluation. Documents and answers live in a database of their own (`<data>/evaluation/<id>/`), which is deleted at the end and is not part of a backup; the results are.

**Stop, go on, restart.** What arrived is kept. A question without an answer is asked again only after *Go on*. A question that was on its way to an outside provider when the connection or the server stopped is *unknown*, and is asked again only if you say so. An evaluation goes on only under the terms that its preview showed: if the address, the key, the price or the rule about costs of a provider has changed, start a new one. That holds for the embedding model too, which the preview, the limit and `--yes` count as well.
Three errors in a row, a limit, a withdrawn approval or offline mode pause the evaluation. One evaluation works at a time, question after question, so that the times mean something.

**Code of a model** is shown completely, and runs only after your approval, which holds for exactly this text; then each task runs in the sandbox, in a hidden project of its own that is deleted afterwards. Without the sandbox the tasks stay *not tested*, which counts neither as right nor as wrong.

### Numbers

| Number | Exactly |
|---|---|
| handled well | answered correctly, or declined where the documents do not have the answer. Your judgement replaces that of the rule |
| correct answers | of the questions that have an answer: every required fact is there, nothing forbidden, not declined |
| rightly / wrongly declined | declined, of the questions without / with an answer |
| claims without support | of the answers that were given: a value that is in no document, or an answer to a question that the documents do not answer |
| sources that exist / with the evidence / values at the right source | of the source numbers; of those that exist and belong to an answerable question; of the values beside a source number |
| recall at k | share of the documents with evidence among the first *k* different documents of the search, mean over the questions |
| precision at k | share of the first *k* different documents with evidence. Most questions have one such document, so 1/k is the best possible |
| mean reciprocal rank | 1 / rank of the first document with evidence, 0 if it was not found |
| consistency | repeated questions with the same grade every time; the same text is counted apart |
| first word, answer, tokens per second | measured in AIRAG, including the queue of the provider; middle value and 95th percentile |
| tokens | as the provider reports them; answers without a report are counted apart |
| cost | from the record of costs: reported, estimated, unknown |

Shares come with what they were counted from and a Wilson interval at 95 %. **With 14 questions these intervals are wide** (for 12 of 14: 60 to 96 %), and repeated questions are not independent. A comparison says when a difference is within chance.

**Grading** (`grading.py`, moved without a change from the script of RC4 to RC6) uses rules: facts, numbers, words for declining. Rules make mistakes. Every answer can be read beside what was expected, and you can overrule the grade; both are kept, and counted apart.
**No model grades another one.** It would be another source of error, and more requests; if it is ever added, its grades have to stand apart.

**Not measured:** memory use of the model server (AIRAG cannot see it; see the script `real_rag_e2e.py` for a server on the same machine).

### Reproducing

Each evaluation records: version and commit of the application, Python, system, processor type and number, memory, kind and place of the provider, model and the model that the provider says it used, context window, search settings, embedding model or built-in words,
temperature, seed, longest answer, data set with version and checksum, version of the grader, repetitions, dates. Quantization and revision of a model are only known if they are part of its name.
**Temperature 0 and a seed do not guarantee the same answer twice.**

**JSON and CSV** contain no name and no address of a provider or person. Cells that a spreadsheet would run as a formula are marked as text.

```
airag eval datasets
airag eval run harbour-development <provider> --model <name> --times 2 --report a.json     # an outside provider needs --yes
airag eval compare a.json b.json       # exit code 1 if something got worse
```

## Tests

`tests/integration/test_rc9_evaluation.py` (55), the browser walk `evaluation_walk.cjs`, `tests/security/test_authorization_matrix.py`. Results: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md).
