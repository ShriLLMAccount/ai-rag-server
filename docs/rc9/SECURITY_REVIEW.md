# RC9: security and privacy

What RC9 adds to the attack surface, how it is contained, what the internal review found, and what the next review should look at. The model of the whole application is [../SECURITY_MODEL.md](../SECURITY_MODEL.md).

**What this is not:** an audit by somebody else. The same AI-assisted process wrote and reviewed the code. No penetration test and no fuzzing campaign took place.

## What is new, and what holds it in

| New in RC9 | What could go wrong | What stands against it | Evidence |
|---|---|---|---|
| Record of costs, budgets, stop of an account ([COST_CONTROLS.md](COST_CONTROLS.md)) | a request that costs money leaves without permission; several at once pass a budget together | one gate before every request to a provider, written in one transaction with the check; no decision means no request; an unknown cost is unknown and never zero | `test_rc9_costs.py`, `test_rc9_review_costs.py` |
| Offline mode | something contacts the outside by another way | the switch is asked in every place that opens a connection (models, embeddings, search, Git, workers, sandbox network), again after waiting; a local name that leads to a public address is refused | `test_rc9_connections.py` |
| Web research ([WEB_RESEARCH.md](WEB_RESEARCH.md)) | private text leaves in a question; text of strangers gives orders | off by default; only public conversations; one approval for one exact request; no page is opened; excerpts are marked as data; a model can start nothing | `test_rc9_research.py`, `test_rc9_review_memory.py` |
| More kinds of files (Office, notebooks, HTML, UTF-16) | a small file that becomes huge; a file that breaks or occupies its reader; external entities | binary formats are read in a **process of its own** without a shell, with limits for time, memory and output, at most two at once; XML without a document type; limits for unpacked size | `test_rc9_documents.py`, `test_rc9_review_security.py` |
| Pictures for models | place, time and device of a photo leave with it | these data are removed; a picture that cannot be cleaned for sure is refused | `test_rc9_review_security.py` |
| Editor, search and replace, several files, archives | writing outside the project, losing files without a copy | the same `safefs` functions as before; every change that replaces something keeps a copy or refuses; what is saved is compared with what was opened | `test_rc9_workspace.py`, `test_rc9_review_workspace.py` |
| Project memory in conversations | what a model claims becomes a "fact"; memory of one project appears in another | only entries that a person wrote or confirmed are used; bound to project and owner; each answer lists what it was given | `test_rc9_conversations.py`, `test_rc9_review_memory.py` |
| Specifications and milestones | a model says "done" and it counts | states are computed from tests, approvals and the hash of the files; a change afterwards takes the state back | `test_rc9_milestones.py` |
| Evaluation ([EVALUATION_FRAMEWORK.md](EVALUATION_FRAMEWORK.md)) | many requests that cost money; code of a model runs by itself; private data in a report | a preview with a token for every start; a limit; public sets only; code waits for a person and runs in the sandbox; reports hold no paths, addresses and notes | `test_rc9_evaluation.py`, `test_rc9_review_evaluation.py` |
| Reranking | passages go to another model | only a server on this computer, or built-in words; off by default | `test_rc9_reranking.py` |
| Demonstration | invented answers are taken for real ones | the provider is marked as simulated in every answer, export and evaluation | `test_rc9_demonstration.py`, `start_walk.cjs` |

Unchanged: approval by a person before any change of files and any command; the sandbox (no network, no rights, read-only system, limits) and its separate broker; no host terminal; no key in the database, in logs, exports or the page;
the interface only on this computer by default; accounts, sessions, protection against requests from other pages; every address of the interface is tested with a second user (`tests/security/test_authorization_matrix.py`; an address without a decision fails the test).

**New dependencies: none.** The list in `pyproject.toml` is that of RC8. No script, font or picture is loaded from another host.

## What the internal review found

Its eight contexts reported about 135 findings on all subjects, each with its state in [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md). The ones that mattered most, all corrected and tested:

* A file given along was cut into pieces before secrets were blacked out, so a private key across a cut was sent in part (R3-1).
* One normal user could stop the server for everybody with a text that made the search for secrets, or for sources, very slow (S2, S3).
* A picture with a small defect was sent with its place and time (S7).
* An evaluation did not count a paid embedding model (F1), and a question on its way was sent a second time after a stop (D1).
* An older backup switched offline mode off and set the budgets back to zero (D3).
* Switching off a user did not end the work they had started (S8).

No access to the data of another user was found.

## Assumptions

1. The administrator is trusted, and so is whoever can write to the data directory, `.env` and the Docker socket.
2. Users of one installation know each other. There are limits against accidents, not against a user who wants to occupy the machine.
3. Whatever a model, a document, a web excerpt, a repository or a worker says is data.
4. A provider follows its own documentation. If it charges against its own price list, AIRAG cannot prevent it and can only notice it, if the provider reports it.
5. A server that the owner declares as local or as another computer of theirs is one. AIRAG refuses names of known services and public addresses in offline mode, not in normal operation.

## What remains

* **Text can still mislead a model** (prompt injection). It can start nothing, but it can be wrong. The control is the person who approves.
* The blacking out of secrets knows common forms, not every form.
* The process that reads files has limits, but no isolation of the kind that the sandbox has: it runs as the user of the application. A flaw in the PDF or XML reader that allows running code would have the rights of the application. (Without network in the reader itself; it opens no connection.)
* Backups are not encrypted by AIRAG, and their list of files is not signed.
* Results of notebooks carry no signature.
* The check whether an address is public has a gap in time between looking up the name and connecting, for Git (closed by `curloptResolve` from Git 2.37 on) and for providers.
* No limit for how many reviews or specifications one user starts.

See also [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) and [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

## For the independent review

Where a mistake would cost most, in this order: `backend/airag/providers/costs.py` (gate, budgets, account stop), `core/connections.py` and `core/netpolicy.py`, `core/redaction.py`, `core/prompt.py` (what a model gets),
`research/service.py`, `retrieval/parsers.py` with `retrieval/office.py`, `workspace/`, `agent/` (approval and hash of what is approved), `ops/restored.py`, `evaluation/service.py`.
Questions that this process could answer least: is there a way to the outside that does not ask the switch; can two processes (server and command) together exceed a budget; can text of a document close its frame in the prompt.
