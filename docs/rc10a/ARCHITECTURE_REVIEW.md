# Architecture review

Frozen commit `9b72d87`. Read from the code; the diagrams were not drawn from the project's own documents. Findings: CLAUDE-006 to CLAUDE-014 in [FINDINGS.md](FINDINGS.md).

## Short answer

The program is one process with one database, consistently wired in one place (`core/context.py build_context`), with the authoritative state in SQLite and compare-and-swap for everything that a person approves. Page and server fit together: none of
the addresses that the page uses is missing on the server. What does not hold together is **configuration**: a provider taken out of its file goes on working, values that cannot work pass the check, five settings have no effect or a second name, and more
than half of all settings are explained nowhere. The largest long-term risk is not a defect but the shape: decisive rules in very large functions, written in lines that hide how large they are.

## Structure

* **Entry points:** `airag` (serve, user, worker-token, provider-check, connections, check-config, upgrade/migrate, status, preflight, diagnostics, backup, cleanup, try, reindex, eval, sandbox-broker); `airagctl` (28 commands, bash around Compose);
  two listeners in one process (UI 8080, workers 8081); the broker as a second process; two systemd units and a timer; notebook and worker scripts.
* **Modules:** 155; 567 import edges at load time, 635 with imports inside functions, 649 with imports for types. No circle at load time. With deferred imports 4 circles (largest 7: api.app, routes_admin, routes_evaluations, core.context, evaluation.lab,
  scenarios, service), with types 6 (largest 23). Packages: 12 are in one circle already at load time (agent, config, core, grounding, ops, orchestration, providers, research, retrieval, sandbox, workers, workspace).
* **Imported by most:** db 46, providers.base 33, core.redaction 26, config 23, auth.service 16, core.audit 15. **Import most:** core.context, agent.service, agent.engine 28 each, core.chat 24, cli 20, api.app 16.
* **Provider interface** (`providers/base.py`): check, list_models, stream_chat, embed, capabilities; adapters openai_compatible, ollama, gemini, worker_pool, batch_export, simulated. Every request passes `approved()` (class, enabled, connections, at the time of
  use) and the ledger in `costs.py`; the HTTP client refuses a request without a record. That is the strongest invariant of the design, and it is enforced at the lowest place.
* **Background work** (`AppContext.startup`): recovery of messages, index, workers, costs, patches, executions, reviews, agent, evaluations, research, then `restored.hold`; loops: accounts 5 s, health of own servers 120 s, housekeeping hourly, worker reaper, agent and
  review engines. Research holds no tasks, so its missing `aclose` is right. A CLI command builds the same context without recovery (right: the server may be running).

### Where the truth is
| Subject | Truth | Second place | Consequence |
|---|---|---|---|
| Providers in the interface | table providers | – | – |
| Providers in the file | file, copied at each start | table providers | removal is not copied: CLAUDE-006 |
| Connections | the stricter of configuration and settings.connections | – | good |
| Embedding model | settings.embedding wins over the configuration | configuration | `check-config` prints the one of the configuration, which may not be the one in use; the page shows the source |
| Reranking | settings only | – | – |
| Use of providers | provider_requests (budgets, costs) | provider_usage per day (daily limit, usage page) | two counts of the same events; no difference was looked for |
| Agent run | agent_runs.state + rev, agent_events | work_json for steps that cross files and database | reconciled at start |
| Files of a project | workspaces/ on the disk | patches, versions, index | hashes compared at apply; index state shown as outdated |
| Statement checks | messages.grounding_json, citations stored with the answer | – | an old answer can be explained after the document has changed |

Configuration order, checked by runs: defaults < TOML (`--config` or AIRAG_CONFIG) < environment; the stored choices above; Compose fixes data directory, hosts, ports, sandbox backend and broker address over `.env`. Unknown keys in TOML are refused, unknown AIRAG_* names warned about.

### Tables
55 tables (with chunks_fts, schema_migrations), 18 migrations; every column is named somewhere in the code. One owner: patches, executions, chunks/embeddings/index_state, inference_jobs/workers/enrollments, agent_requirements, agent_evidence, project_memory, roadmaps, research_*,
provider_checks. Written by several modules: agent_runs 7, conversations 7, messages 5, projects 5, documents 4, settings 4, files 3, batch_jobs 3, provider_requests 2, workflow_runs 2. audit_log is never pruned (documented in RC7, about 200 bytes for each action).

### Rules that exist more than once
* Folders that are left out: search about 30, agent copy 13, file tree 4 (CLAUDE-010).
* Size of a text in tokens: four estimates (chunking /4, costs /2 on purpose high, briefing /3.5, engine //4). The difference is deliberate for costs; the other three could be one.
* Data classes and the password length are repeated in JavaScript; equal today, not tested against the server.
* A class `XxxError(message, status)` in about seven services. Harmless.
* CLI and API share the same functions for users, enrolment tokens (0 to 168 h, 1 to 50 uses), backup, upgrade and diagnostics: no difference in the checks was found. Limits of commands are clamped by the server and checked again by the broker.

## Diagrams and workflows

### System context
```mermaid
flowchart LR
  Owner((Owner, few users)) -->|browser, 127.0.0.1:8080, cookie + CSRF| App[airag serve: one process]
  Op[airagctl / airag CLI] -->|same data directory, lock files| Data[(data directory: airag.db, uploads, workspaces, patch-backups, backups)]
  App --> Data
  App -->|HTTP| Local[Model server on this computer or in the network]
  App -->|HTTPS, only after approval of class + decision about costs| Cloud[Cloud providers]
  App -->|question approved word for word, public data| Search[Search service, off by default]
  App -->|git clone / push, allowed hosts| Git[Git host]
  Worker[Notebook or other worker] -->|outbound polling, 127.0.0.1:8081, token| App
  App -->|HTTP + bearer token| Broker[sandbox-broker, holds the Docker socket]
  Broker --> Box[One container for each command: no network, read only root]
  Box -->|bind mount| Data
```
### Components (packages; arrows = main imports; 12 packages form one circle, so this is not a layering)
```mermaid
flowchart TB
  cli --> context[core/context: builds everything]
  api --> context
  context --> chat[core/chat, prompt, conversations] & agent & orchestration & evaluation & retrieval & providers & sandbox & workers & workspace & gitops & research
  chat --> grounding & retrieval & providers
  agent --> workspace & sandbox & providers & grounding
  orchestration --> providers & workspace
  evaluation --> chat
  providers --> workers & connections[core/connections]
  ops[ops: backup, upgrade, checks] --> datadir[lock files, journal] & db
  chat & agent & orchestration & retrieval & providers & workspace & workers & research --> db[(db)] & redaction[core/redaction] & privacy
```
### A question about documents (strict)
```mermaid
sequenceDiagram
  participant P as page (chat.js)
  participant R as routes_chat.send
  participant C as ChatService
  participant S as RetrievalService
  participant G as provider + CostLedger
  participant D as SQLite
  P->>R: POST /conversations/{id}/messages (request_id)
  R->>C: send -> _prepare
  C->>D: read conversations, messages, files, projects
  C->>C: class = strictest of conversation, project, history, attachments; route()
  C->>S: search (chunks_fts + embeddings); may ask an embedding model (consent)
  C->>C: class again with the passages, route() again; _precheck may answer without a model
  C->>D: one transaction: question + answer row "streaming" (messages)
  C-->>P: ids; the answer runs as a task of its own
  P->>R: GET /messages/{id}/stream (SSE, can be resumed)
  C->>G: approved() then stream_chat
  G->>D: provider_requests "in_flight" before the request leaves
  G-->>C: text (strict: hidden)
  C->>C: ground(): each statement against the passages
  C->>D: messages: text, status, usage, routing, citations, report; provider_usage
  C-->>P: checked text, end
  Note over C,D: killed in between: at the next start mark_interrupted -> "interrupted", request -> unknown cost
```
### Upload to search
```mermaid
flowchart LR
  U[POST /files kind=document] --> FS[FileStore.save: size, type, sha256] --> F[(files + uploads/)]
  W[(workspaces/project)] --> SRC
  F --> SRC[_sources: walk, .gitignore, fixed list of folders, credential names]
  SRC -->|left out without a trace: CLAUDE-010| X[not indexed]
  SRC --> RD[_read_document: unchanged? else parse, PDF/Office in a child process] --> RED[redact] --> CH[chunk]
  CH --> EM{embedder}
  EM -->|hash| ST
  EM -->|model: consent, class, connections, costs| ST[_store: documents, chunks, chunks_fts, embeddings in one transaction]
  ST --> IS[(index_state: version + 1)] --> Q[search: FTS5 + cosine -> RRF -> optional rerank]
```
### States of an agent run (agent/states.py; every change is compare-and-swap on state + rev, with an event)
```mermaid
stateDiagram-v2
  CREATED --> ANALYZING --> PLANNING
  [*] --> CREATED
  PLANNING --> AWAITING_PLAN_APPROVAL
  AWAITING_PLAN_APPROVAL --> PLANNING: other plan
  AWAITING_PLAN_APPROVAL --> READY
  AWAITING_PLAN_APPROVAL --> TESTING
  READY --> GENERATING
  READY --> REVIEWING
  READY --> ANALYZING_FAILURE
  READY --> AWAITING_EXECUTION_APPROVAL
  READY --> AWAITING_FINAL_APPROVAL
  GENERATING --> AWAITING_PATCH_APPROVAL
  GENERATING --> READY
  AWAITING_PATCH_APPROVAL --> GENERATING: rejected with a note
  AWAITING_PATCH_APPROVAL --> REPAIRING
  AWAITING_PATCH_APPROVAL --> AWAITING_EXECUTION_APPROVAL
  AWAITING_PATCH_APPROVAL --> TESTING: accepted with command
  AWAITING_PATCH_APPROVAL --> READY
  AWAITING_EXECUTION_APPROVAL --> TESTING
  AWAITING_EXECUTION_APPROVAL --> READY
  TESTING --> READY: passed
  TESTING --> ANALYZING_FAILURE
  TESTING --> AWAITING_EXECUTION_APPROVAL
  ANALYZING_FAILURE --> REPAIRING
  ANALYZING_FAILURE --> READY
  REPAIRING --> AWAITING_PATCH_APPROVAL
  REPAIRING --> READY
  REVIEWING --> AWAITING_FINAL_APPROVAL
  AWAITING_FINAL_APPROVAL --> READY: more is missing
  AWAITING_FINAL_APPROVAL --> AWAITING_EXECUTION_APPROVAL
  AWAITING_FINAL_APPROVAL --> COMPLETED
  COMPLETED --> [*]
  note right of READY: from every open state also PAUSED, BLOCKED (both return to the stored state), FAILED, CANCELLED
```
### Backup, restore, upgrade (ops/)
```mermaid
flowchart TB
  B[run_backup] --> V1[VACUUM INTO copy, sessions and tokens removed] --> T[tar.gz: db, uploads, workspaces, patch-backups; manifest last] --> V2[verify, rename]
  T -->|a tree changed meanwhile| B
  R[restore_backup --force] --> L[server stopped: lock files] --> E[unpack to staging, check hashes] --> CO[carry_over: offline mode, costs of 62 days] --> J[write journal] --> M[move old data to pre-restore-*, new in place] --> H[first start: restored.hold pauses runs]
  J -->|killed| J2[next start finishes from the journal]
  U[bring_up_to_date] --> BP[verified backup] --> C2[copy of the database: migrate, integrity check, fsync] --> RP[os.replace]
  C2 -->|failure| OLD[old database untouched]
```

### Five workflows: functions and tables

| Workflow | Functions in order | Tables written |
|---|---|---|
| Question, strict | routes_chat.send -> ChatService._send, _prepare, route, RetrievalService.search, _precheck, _first_that_fits; task _run, _answer, _generate, ProviderRegistry.slot/approved, CostLedger, ground, _check | messages, conversations, provider_requests, provider_usage, provider_failures, project_memory (use counter) |
| Upload, index, search | routes_chat.upload_file, FileStore.save; index_project, _sources, _read_document, _index_document, _embed, _store; search | files, audit_log; index_state, documents, chunks (+ chunks_fts by trigger), embeddings, provider_requests |
| Agent change | AgentService.create, Engine (plan, tests, change), decide -> _decide_plan / _decide_patch / _decide_execution / _decide_final; PatchService.propose, apply; ExecutionService | agent_runs, agent_events, agent_items, agent_approvals, agent_steps, agent_requirements, agent_evidence, patches, executions, project_memory, audit_log |
| Provider added, used, costs | routes_providers.upsert_provider -> registry.upsert, settle_consent; diagnose; gate in costs before each request; overview | providers, provider_checks, provider_requests, provider_usage, audit_log |
| Backup, restore | run_backup, verify_backup; restore_backup, restored.prepare / carry_over, put_in_place; AppContext.startup, restored.hold | archive; in the restored database settings, provider_requests; then agent_runs, workflow_runs, audit_log |

Read for these traces; the first four were also run (HTTP client, simulated provider, small test selections). Restore was read only.

## Documents compared with the code

181 Markdown files (with those beside code), 723 relative links, 0 broken, anchors included. 94 claims: 69 supported, 8 contradicted, 9 stale or only partly true, 8 not verifiable here. The RC9 reports are careful: numbers agree with their raw data where compared (3,887 tests; answers of the four
runs), and simulated results are called simulated. What ages are the **living** documents: KNOWN_ISSUES keeps closed items as open text; the instructions that an owner needs today lie in rc4, rc6, rc7, rc8 and rc9.

### Features of FEATURE_MATRIX, classified by this review
"Run" = the tests named were run here (439 passed). "Code" = found complete in the code, its own tests not run here. No feature is documented but missing.

| Feature | Class | Basis |
|---|---|---|
| Conversations: new, rename, delete, export, stream, stop | implemented | run |
| Pin, search, move, change a question with versions, ask again, summary, what an answer is based on | implemented | run (test_rc9_conversations) |
| Drafts, copy, previews, formulas | implemented; formulas partial | code; browser walks not run |
| Citations and checks of statements | implemented, experimental | code; quality is the subject of another reviewer |
| Files, editor, find, compare, patches, partial acceptance, bin, read-only, history | implemented | run (test_patches, test_rc9_workspace); editor code only |
| Git | implemented; real push never tried | code |
| Commands in the sandbox | implemented, off by default | code; containers not run by me |
| Documents: text, PDF, DOCX, XLSX, PPTX, notebooks; page, reasons | implemented; real Office files insufficiently tested; folders left out are not shown (CLAUDE-010) | run (test_rc9_documents) |
| free_only, record of costs, budgets | implemented, **simulated** servers only; hole for providers removed from the file | run (test_rc9_costs) |
| Offline and own-network mode | implemented | run (test_rc9_connections) |
| Coding agent | implemented; quality measured with small models in RC6 only | run (api, recovery, faults) |
| Specifications, milestones, activity page | implemented | run |
| Project memory | implemented | run in part |
| Reviews by several models | implemented; usefulness **unknown** | run (test_rc9_reviews), scripted |
| llama.cpp, Ollama | implemented; real servers in RC8 | documents only |
| OpenRouter, Gemini, Groq, Cloudflare | implemented, **simulated only** | run in part |
| Workers, notebooks by hand | implemented, never on Kaggle or Colab; TPU experimental | code |
| Order of providers, who would be asked, settings of a project, usage | implemented | run (test_rc9_routing) |
| Reranking | experimental, off | run |
| airag_fit | estimates | run |
| Demonstration without a model | simulated, labelled so | run |
| Web research by a service / by hand | off, simulated only / implemented | run |
| Evaluation | implemented; sets small and all seen | run |
| Backup, restore, upgrade, move | implemented; never on the owner's machine | code; another reviewer runs it |
| Several users | partial on purpose: separated, no roles or shared projects | run (authorization matrix, 144 routes with identifiers) |
| Repository map in the API (`/map*`) | works, unused by the page | code |

## Found good

No circle at load time. All 204 UI routes compared with the page: no dead address. Authorization matrix takes its routes from OpenAPI, so a new route cannot be forgotten. The class of data is computed from everything in the prompt and again after the search.
Approvals are bound to a hash of the content. Patches: back up, write, mark, or roll back; a crash is repaired at start without touching files that changed since. Upgrades work on a copy. Restore works with a journal.
Suspicion refuted: Python 3.12 warns that numbered SQL parameters (7 statements) will fail with 3.14; on a real 3.14.11 all 7 work.

## Not examined

Speed and memory; real models; the browser; backup, restore and upgrade by running them; sandbox containers; attacks; accuracy of the statement check; accessibility. CI runs and pull requests (no access). The documents of audit and rc3 to rc8 only by links, paths and searches, not claim by claim.
Dynamic use could hide a "dead" name; each was searched for as text. provider_usage and provider_requests were not compared under load. Of the 107 settings, 20 combinations of 19 settings were tried. radon, vulture, jscpd and prettier are heuristics.
