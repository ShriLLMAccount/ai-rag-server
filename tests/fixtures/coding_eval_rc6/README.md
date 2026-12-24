# Coding tasks for the RC6 evaluation

Invented Python projects with one task each. All data is fictional. `python scripts/coding_tasks.py check --data rc6` proves the properties listed below.

| Split | Use |
|---|---|
| `dev/` | may be read and used to improve the agent |
| `validation/` | results may be looked at to choose between variants; the tasks are not read to improve the agent |
| `heldout/` | frozen by hash (`heldout.sha256`) before any variant of the RC6 agent was measured. Written by one context and reviewed by another; neither worked on the agent. **Do not read them to improve the agent.** |
| `repos/` | projects of about 40 to 100 files that several tasks share |

The tasks of RC5 (`../coding_eval/`) were read after its evaluation. They are only good for regression tests now.

## Format

One file `NN-short-name.txt` for each task: a TOML header between `+++` lines, then files, each after a line `=== <place>/<path>`.

```
+++
id = "h-07"
category = "pagination"
kind = "feature"
size = "small"
request = """
The text that the person types into the application.
"""
criteria = ["optional list of acceptance criteria"]
scope = ["shop/pages.py", "tests/test_pages.py"]
partial_fails = ["R2"]

[[requirement]]
id = "R1"
quote = "exact words from the request, the spec or a criterion"

[[requirement]]
id = "R2"
quote = "an empty list has one page"
+++
=== project/shop/pages.py
...
=== hidden/test_accept.py
...
=== solution/shop/pages.py
...
=== partial/shop/pages.py
...
```

| Key | Meaning |
|---|---|
| `id` | unique: `d-NN`, `v-NN` or `h-NN` |
| `category` | free text, for example "numerical calculation" |
| `kind` | `feature`, `bugfix`, `refactor`, `docs`, `tests`, `performance` |
| `size` | `trivial` (one obvious change), `small` (one or two files), `medium` (several files or several requirements), `large` (the task lives in a project from `repos/`) |
| `request` | what the person types. Natural wording, complete enough that a careful programmer can satisfy every hidden test from the text and the project alone |
| `spec`, `criteria` | optional: an imported specification (Markdown) and a list of acceptance criteria |
| `scope` | files that a good solution may change or create. Others count as unnecessary (new test files are counted separately) |
| `expect` | `change` (default), `ask` (something is missing that only the person can say; then `answer` holds what the person replies), or `none` (the project already does what is asked, or the right result is no change to the program) |
| `restart` | `true`: the application is stopped and started again in the middle |
| `repo` | name of a project in `repos/`; the files under `project/` are laid over it |
| `relevant` | for tasks with `repo`: the files that somebody has to read or change to solve the task |
| `[[requirement]]` | every separate thing that is asked for. `quote`: exact words from `request`, `spec`, `criteria` or `answer`. `optional = true` if the request says so |
| `partial_fails` | the requirements that the incomplete change in `partial/` misses |
| `failing_before` | `true`: a visible test of the project fails before the change, because the task is about it |

| Place | Meaning |
|---|---|
| `project/` | what the agent gets. Has its own visible tests in `tests/`, which pass before the change unless the task is about a failing test |
| `hidden/` | acceptance tests, never shown to the agent. Every test function is named `test_r<N>_...` for the requirement it checks, for example `test_r2_empty_list` |
| `solution/` | a correct solution: only the files that differ from the project. A file whose whole text is `DELETED` is removed |
| `partial/` | a plausible incomplete change, such as a hasty programmer would make. It passes the project's visible tests, but misses the requirements in `partial_fails` |

## What a good task looks like

* The hidden tests check only what the request says (or what every reasonable reader takes for granted, such as not breaking existing behaviour). If a reader can
  understand a sentence in two ways, either the text is made clearer or the tests accept both.
* No test depends on the wording of a message, a private name, or a design that the request does not state.
* At least one requirement is easy to overlook although the text states it: a limit, an empty input, a second place that has to change, a value that must be refused.
* Only the standard library. Python 3.12. No network, no clock, no randomness, no sleep. Every test file runs in under two seconds.
* Projects look like real code: names from an invented domain, docstrings where a person would write them, no hints that this is a test.
