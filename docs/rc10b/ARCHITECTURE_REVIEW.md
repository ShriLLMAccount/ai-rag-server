# Implementation map at 9b72d87

```mermaid
flowchart TD
 Browser[Static ES modules] --> Main[FastAPI main]
 CLI[airag CLI] --> Context[AppContext]
 Main --> Context
 Worker[Manual notebook or worker] --> WorkerAPI[Separate worker API]
 WorkerAPI --> Broker[Job broker]
 Context --> Broker
 Context --> Services[Chat, retrieval, agents, evaluations]
 Services --> State[(SQLite WAL)]
 Broker --> State
 Services --> Files[Uploads and workspaces]
 Services --> Registry[Provider registry and cost ledger]
 Registry --> Models[Approved model endpoints]
 Registry --> Broker
 Services --> Decisions[Patch and execution approvals]
 Decisions --> Sandbox[Optional Docker broker]
 Files --> Archive[Backup and restore]
 State --> Archive
```

Paths below are relative to backend/airag. cli.py:69–129 takes data-directory locks and starts listeners. config.py:312–332 loads defaults, optional TOML then environment. The deployment wrapper airagctl also interprets .env. Compose passes an environment file but overrides internal bind, path and sandbox settings. Check the effective CLI output inside the same runtime as the server. core/context.py wires services with late imports, cross-service callbacks and background lifecycle. api/app.py registers routes, static UI and worker-only app. frontend/static/js/app.js dispatches hash routes. View state, local theme, tab drafts and pending stream DOM can differ from persisted state.

|Authority|Write and read paths|Boundary|
|---|---|---|
|SQLite airag.db, 18 migrations|db/database.py, db/migrate.py, auth/service.py|Thread-local connections, serialized writes, WAL. Users, session hashes, project ownership, conversations, approvals, worker leases, audit, routing and usage.|
|Upload bytes and workspace Git tree|core/files.py, workspace, gitops|Generated storage IDs vs user paths. Patch preimages under patch-backups. No single transaction with SQLite.|
|Derived text and embeddings|retrieval/service.py, search.py|Documents, chunks, FTS5 and vectors in database. Process cache and index_state version may lag individual commits.|
|Provider choice|providers/registry.py, core/connections.py, privacy, providers/costs.py|Seed and file configuration, stored rows, administrator policy, classification, per-turn choice and declared fallbacks. Ledger cannot observe charges outside AIRAG.|
|Long work|agent, orchestration, evaluation, research, workers|Persisted run and decision rows drive recovery. Running tasks, cancellation signals, health and subscriptions are process-local.|
|Archive|ops/backup.py, restored.py, datadir.py, upgrade.py|SQLite snapshot, tree comparisons, manifest, staged extraction and exchange journal. Config, model runtime, secrets and host remain operator responsibilities.|

## End-to-end checks

- Documents page sends multipart upload. routes_chat checks owner and classification, saves bytes and file row then optionally deduplicates. Index walks files, parses, redacts, chunks, embeds under consent and replaces each document transactionally. Search combines candidates, chat constructs source blocks and saves citation snapshots. The page can resolve later source state. Upload success, index freshness and retention differ (01–03,06,11,15).
- Chat provider selection PATCH and send traverse session/CSRF checks. core/chat.py:571–626 records user and streaming assistant in a transaction. Generation emits metadata and deltas over SSE. Strict can withhold a draft. Final status persists. Restart marks unfinished work interrupted. The browser role was briefly generic while the persisted choice was correct.
- Specification → project map and plan → decisions → isolated working copy and tests → proposed patch → human approval → original workspace or revert. Engine and service reconcile runs after patch and execution recovery. An approval authorizes a specific action. Test evidence is a separate and weaker claim (21).
- Batch export transfers a file manually. Connected workers enroll and obtain leased jobs through workers/broker.py with expiry and reaper. Startup also reconciles reservations, disabled accounts, evaluations and research. Background health, cleanup, and account watchers assume a single active server. Do not add independent web workers sharing the directory.

Maintenance concerns include service construction cycles avoided with late imports, untyped optional attributes, repeated transport and pricing decisions, operator defaults split between shell, Compose and Python, and static assets outside the installed package. See FUTURE_OPTIMIZATION. The sample, simulated review rules and evaluation fixtures exercise wiring and can produce impressive output without inference.
