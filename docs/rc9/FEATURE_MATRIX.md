# Features: what RC8 had, what RC9 has

**Words used.** *Validated*: complete and tested through the interface or the real application. *Partly validated*: complete, but a part was only tested with simulations. *Partial*: works, something named is missing.
*Backend only*, *interface only*: the other half is missing. *Absent*: did not exist, even if a document mentions it. *Unsupported on purpose*: a decision. *Deferred*: with a reason.
"Partly validated" for providers means: against simulated servers that follow the public documentation, not against the real service.

## Conversations

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| New, rename, delete, export, streaming, stop | validated | validated | `chat_walk`, `ui_walk` |
| Pin, search in the text, move to a project, copy from a place | absent | validated | `test_rc9_conversations`, `chat_walk` |
| Change a question; earlier versions stay | absent | validated | same |
| Ask again | partial (the old answer was deleted) | validated | same |
| Drafts, answer after a lost connection | partial | validated | `chat_walk` |
| Markdown, tables, code, copy | validated | validated | `ui_walk`, `chat_walk` |
| Formulas | absent | partial: common notation, no `\newcommand` | `chat_walk` |
| Citations, checks of statements | validated | validated | `grounding_walk` |
| What an answer is based on | absent | validated | `test_rc9_conversations` |
| Previews of attachments | absent | validated | `chat_walk` |
| Summary of a long conversation, look at what the model gets | absent | validated with simulated models | `test_rc9_conversations` |

## Workspace

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| Tree, tabs, colours, line numbers, save with check for conflicts | validated | validated | `ui_walk`, `code_walk` |
| Find and replace, go to a line, undo over buttons, unsaved text survives | absent | validated | `code_walk` |
| Search in the project | validated | validated | `ui_walk` |
| Compare (saved, commit, side by side) | partial | validated | `code_walk` |
| Patches: propose, accept, revert | validated | validated | `test_patches` |
| Accept some files of a patch | absent | validated | `test_rc9_workspace` |
| Bring back a deleted file or folder | absent | validated | same |
| Git: status, commit, branches | validated | validated | `test_git_hardening`, `test_patches` |
| Git: history of a file, what a commit changed | absent | validated | `test_rc9_workspace` |
| Commands in the sandbox after approval, output, history | validated | validated | `test_executions`, sandbox tests with Docker |
| Questions about a file or lines | absent | validated | `test_rc9_workspace`, `code_walk` |
| Read-only project | absent | validated | same |
| Terminal of the host | unsupported on purpose | unsupported on purpose | – |
| Folding, several cursors, language servers | absent | deferred: needs a large editor, see [DEVELOPMENT_WORKSPACE.md](DEVELOPMENT_WORKSPACE.md) | – |

## Documents

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| Text, Markdown, source, configuration, CSV, PDF (text), DOCX, ZIP, Git | validated; DOCX without headings and tables, later passages of a table without the names of the columns | validated | `test_retrieval_units`, `test_rc9_documents` |
| XLSX, PPTX, notebooks as cells | absent | validated with files made for the tests; not with files of real Office programs | `test_rc9_documents` |
| Page with all documents, state, reasons, passages, removal, new versions, duplicates | absent (a list in the API) | validated | `documents_walk` |
| Progress and stopping of a run | partial (numbers in the API) | validated | `test_rc9_documents` |
| PDF and Office files are read in a limited process | absent | validated | same |
| Photos without place and device | absent | validated | same |
| Text recognition in pictures (OCR) | absent | deferred: a large program that reads untrusted pictures; the interface says what to do instead | – |

## Money and connections

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| `free_only` | partial, see [BASELINE_AUDIT.md](BASELINE_AUDIT.md) | partly validated, limits in [COST_CONTROLS.md](COST_CONTROLS.md) | `test_rc9_costs` |
| Record per request, unknown costs, budgets | absent | partly validated | same |
| Offline and local-network mode, one place that shows and stops connections | absent | validated | `test_rc9_connections` |
| Tests cannot reach a real service | absent | validated | `test_rc9_connections` |

## Agent, reviews, long tasks

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| Coding agent: plan, patches, tests, approvals, recovery | validated with scripted models, measured with small real ones in RC6 | unchanged | `test_agent_*`, `docs/rc6` |
| Specification with criteria, one run | validated | unchanged | `test_rc6_flow`, `test_rc6_review_evidence` |
| Long specification: milestones, progress over several runs, handoff | absent | validated | `test_rc9_milestones`, `tasks_walk` |
| Project memory | agent only | agent and conversations | `test_rc9_conversations` |
| Reviews by several models: complete findings, check of quotations, joining, disagreement, independence, decisions, comparison, cost limit | partial | validated | `test_rc9_reviews`, `reviews_walk`; quality with real models unknown |
| One page with everything that runs or waits | absent | validated | `test_rc9_activity`, `tasks_walk` |

## Providers

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| llama.cpp, Ollama | validated with real servers and small models in RC8 | unchanged | `docs/rc8/LOCAL_INFERENCE.md` |
| OpenRouter, Gemini | partly validated | partly validated | provider contract tests |
| Groq, Cloudflare | absent | presets, **simulated only**; [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md) | `test_rc9_routing` |
| Notebook workers, batches | partly validated: run in a container, not at Kaggle or Colab | unchanged | `docs/rc8` |
| Order of providers for a failure | partial: API only | validated: settings of the project and of the conversation; nobody steps in if the first one may have worked on it | `test_privacy_and_routing`, `test_rc9_routing`, browser |
| Who would be asked, and why not the others | absent | validated | `test_rc9_routing` (compared with the real choice), browser |
| Settings of a project (name, class, providers, test command) | backend only | validated | `test_rc9_routing`, browser |
| Usage per provider | partial: today's numbers | validated: 14 days, failures by kind, limits with their source | `test_rc9_routing`, browser |

## Search, research, evaluation

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| Keywords, meaning, both; consent before text leaves; no mixing of models | validated | unchanged | `test_rc8_embeddings`, `test_rc3_embedding_consistency` |
| Reranking | absent | **Fully implemented, experimental, off by default**; built-in words or a model on this computer. The measured gain is small, and the built-in way brings none | `test_rc9_reranking.py`, [EMBEDDING_AND_RERANKING.md](EMBEDDING_AND_RERANKING.md) |
| Which model fits which machine | partial: numbers in the notebooks | command `airag_fit.py`; **estimates**, nothing was run on a GPU or TPU | `test_rc9_fit.py`, the same document |
| Demonstration without a model | partial: a simulated provider that repeats the question | prepared, labelled answers and one prepared coding task on the sample project; everything around it is real | `test_rc9_demonstration.py` |
| Web research with a search service | absent (design only) | **Implemented but partially validated**: off by default, each question approved word for word, only public data; no request to a real service was made | `test_rc9_research.py`, walk `research`, scenario `research-provenance`, [WEB_RESEARCH.md](WEB_RESEARCH.md) |
| Excerpts from the web by hand | absent | **Fully implemented and validated** | the same |
| Opening web pages | absent | **Intentionally unsupported** | needs a process of its own; [WEB_RESEARCH.md](WEB_RESEARCH.md) |
| Evaluation | partial: scripts, no interface | implemented and validated with scripted providers: 29 deterministic situations, six data sets, quality runs with preview, approval, stop and go on, comparison, export, page and command line | `test_rc9_evaluation.py`, `evaluation_walk.cjs`; two real small models: see [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) |

## Operation

| Feature | RC8 | RC9 | Evidence |
|---|---|---|---|
| Installation, Compose, upgrade, backup, restore, move, trial | validated in containers and in CI on x86-64 and ARM64 | unchanged | installation jobs |
| On the owner's computer | not done | not done: comes after RC9 | [HANDOFF.md](HANDOFF.md) |
| Page that shows the state of the server | validated | validated | `test_rc7_admin`, `test_rc7_checks` |
| Several users, roles beyond administrator | partial: users, no roles | unchanged, deferred: one person uses it | – |
