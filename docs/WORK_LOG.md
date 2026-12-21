# Work Log

Chronological log of autonomous development work. Each entry records the
task, objective, intended changes, relevant files and validation before work
starts, then results, tests, limitations and the next action afterwards.

All entries are sanitized: no real hostnames, IPs, credentials or private data.

---

## 2026-12-20 — Task 1: Repository inspection, research, architecture

**Objective:** Establish the development branch, inspect the repository,
research provider constraints and define the architecture, security model,
resource budgets and implementation plan.

**Intended changes:** `.gitignore`, `docs/*` (architecture decisions,
security model, provider compatibility, plan), project skeleton.

**Relevant files:** `README.md`, `LICENSE`, `docs/`.

**Expected validation:** Documentation review; skeleton imports.

**Findings so far:**

- Repository contained only `README.md` (title only) and the MIT `LICENSE`.
- Development branch `claude/sharp-hypatia-8a9to6` already exists and tracks
  `origin`.
- Development container: 4 vCPU, ~15 GB RAM, Python 3.13, Node 22, git 2.43,
  SQLite 3.53 with FTS5. A Docker daemon could be started inside the
  container, so container-based sandbox tests are possible here (this does
  NOT establish behaviour on the target Debian 13 host).
- The container's network allowlist blocks `kaggle.com`,
  `research.google.com` and `colab.research.google.com`; official Kaggle and
  Colab policy pages could not be read. Policy statements in
  `docs/PROVIDER_COMPATIBILITY.md` derived from secondary search results are
  marked **unverified** and require human review before live use.

**Result:** see subsequent entries.

## 2026-12-20 — Task 2: Core application skeleton (committed `f64eaba`)

**Changes:** configuration, SQLite (WAL, forward-only checksummed migrations,
FTS5), authentication (scrypt, server-side sessions, CSRF), provider
abstraction + simulated/OpenAI-compatible adapters, routing with explicit
privacy approvals, generation registry (resumable SSE), chat service,
retrieval (parsers, chunking, hash embeddings, FTS5 + vector + RRF),
worker job broker, API routes, CLI.

**Tests:** migration smoke test and an end-to-end TestClient smoke script
(login → project → upload → index → search → streamed simulated chat with
citations). Both passed. No automated test suite yet at this point.

**Limitations:** UI was a placeholder; workspace/sandbox/git/orchestration not
yet written.

## 2026-12-20 — Task 3: Coding workspace, sandbox, git, orchestration, first test suite

**Objective:** Implement Phase 5 (workspace files, archives, patches with
approval, sandboxed execution, git) and Phase 6 (multi-model review
orchestration), expose them through the API, and add unit, security and
integration tests.

**Intended changes:** `backend/airag/{workspace,sandbox,gitops,orchestration}/`,
`api/routes_code.py`, `api/routes_workflows.py`, `sandbox/Dockerfile`,
`tests/{unit,security,integration}/`.

**Expected validation:** pytest (unit/security/integration), Docker-backed
sandbox tests against real containers in the development container.

**Changes made:**

- Workspace: dir-fd based safe filesystem layer (no symlink following),
  hardened ZIP/TAR import with rollback, streaming ZIP export, upload API.
- Patches: proposal (edits / unified diffs / extraction from assistant
  messages), drift detection by base SHA-256, atomic claim, backups,
  rollback on failure, revert, and **startup recovery** of patches left in
  `applying` by a crash (only restores files still holding the patch's bytes).
- Sandbox: Docker Engine API client over the UNIX socket, container policy,
  separate broker process, execution service with approval for
  model-originated commands. Disabled by default.
- Git: isolated environment and `-c` overrides, dangerous-config detection,
  sanitize, https-only allow-listed remotes with public-IP check, guarded push.
- Orchestration: workflow definitions, independent + cross-review stages,
  budgets, checkpoints, resume/cancel, final report, handoff records.

**Bugs found and fixed while testing (self-audit):**

1. Execution request/approve endpoints were synchronous, so starting the
   background run would fail in the threadpool (no event loop) → made async.
2. Sandbox network requests were silently downgraded to `none` when network
   was not allowed → now an explicit error.
3. Output-truncation flag was not set when a single output chunk exceeded the
   cap → fixed.
4. Login endpoint lacked an Origin check (login CSRF) → added.
5. Simulated providers ignored their declared locality, so remote-routing
   privacy rules could not be exercised offline → locality respected.
6. Git config listing followed `include.path` → `--no-includes`.
7. Patch apply could leave a patch stuck in `applying` if backup creation
   failed → now marked `failed`, nothing changed.

**Tests executed:** `pytest tests` — 105 passed (unit, security, integration
with an in-process fake sandbox). `pytest tests/integration/test_sandbox_docker.py`
— 11 passed against real Docker containers (Docker 29.9.3 inside the
development container; image `airag-sandbox:latest` built from
`sandbox/Dockerfile`). These verify the configured container restrictions
(non-root, no capabilities, no network, read-only rootfs, read-only `.git`,
timeout, memory and pids limits, no socket/secrets inside). They do not prove
containers are a perfect security boundary.

**Remaining issues:** frontend UI, worker client and notebooks, backup/restore
module, Docker/compose packaging, CI, remaining documentation.

**Next action:** commit and push this milestone, then implement backups,
worker client, the browser UI and packaging.

## 2026-12-21 — Task 4: Backups, worker client, broader integration tests

**Objective:** Phase 7 backups and Phase 4 worker client; cover chat,
retrieval, patches, orchestration and the distributed path with tests.

**Changes:**

- `backend/airag/ops/backup.py`: WAL-consistent backup archive with manifest
  checksums, full verification (member-name safety, checksums, DB integrity,
  schema table) and verified restore into a stopped data directory (existing
  files moved aside, never deleted).
- `workers/common/airag_worker.py`: standard-library worker client (outbound
  HTTPS only, single-use enrollment, batching, cancellation, idle exit and
  session-limit stop, no keepalive activity, no content logging).
- Worker API rate limiting is now per authenticated worker plus an IP limiter
  for failed authentication (previously a per-IP limit that streaming workers
  behind one NAT would have exceeded).
- OpenAPI schema no longer served (it was reachable without authentication).
- `regenerate` honours `stream: false` like `send`.
- Orchestration: stage behaviour now keyed on stage *type* rather than stage
  *name* (custom-named cross-review stages previously received the plain
  prompt without the other reviewers' findings — a real bug); stage names are
  validated and defaulted; review input records the actual HEAD commit.

**Tests executed:** `pytest tests` — 169 passed, 1 skipped (Docker module
skipped because the Docker daemon was not running in this session; the 11
Docker tests passed earlier in Task 3). New suites: backup/restore (8), worker
protocol (13), worker end-to-end over real loopback HTTP with uvicorn + fake
OpenAI-compatible server + the real worker client (8), chat & retrieval (13),
orchestration (12), patches (10).

**Limitations:** worker client not exercised on Kaggle/Colab/real GPUs.

**Next action:** commit; then frontend UI, packaging (Dockerfile/compose),
CI, notebooks and documentation.
