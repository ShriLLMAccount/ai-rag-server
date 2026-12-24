# Project memory

Code: `backend/airag/agent/memory.py`, table `project_memory`. Shown under *Agent → Project memory*.

Short statements about a project that outlive a run. Every entry has a kind (requirement, convention, architecture, decision, limitation, task, failed
approach, command, term, history), an origin, optionally the run and file it comes from, and a time.

| Origin | Example | Given to a model as fact |
|---|---|---|
| `user` | written or confirmed by you | yes |
| `verified` | "The tests run with: python -m pytest -q", after they passed | yes |
| `observed` | "Run … was finished on …" | no |
| `suggested`, `assumed` | something a model said, or that nobody checked | no |

* The application writes three kinds of entries by itself, when a run ends: that it ended and with which test result, the test command that worked, and up
  to five approaches that failed. What a model assumed stays in its run and is not copied here.
* A model cannot raise the origin of its own statement. Only you can, with *Confirm*; a text that you edit becomes yours.
* An entry with a source file stores its hash. If the file changes, the entry is marked **outdated** and is no longer used.
* You can edit, retire and delete every entry. Deleting is final.
* Secrets are replaced before storing. An entry has at most 4,000 characters, a project at most 2,000 entries. A request gets conventions and requirements first,
  then what shares words with the task, as far as its share of the context window allows.

Not built: an automatic summary of older entries, and sharing between projects.
