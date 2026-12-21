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

## 2026-12-21 — Task 5: Browser UI and browser end-to-end test

**Objective:** Phase 2 UI — chat, coding workspace, review workflows and
administration in the browser, with a real browser test.

**Intended changes:** dependency-free ES-module frontend under
`frontend/static/` (no build step, no CDN, CSP `script-src 'self'`); all
DOM built with `textContent` (no `innerHTML`); markdown and syntax
highlighting implemented in-house; Playwright walkthrough as a test.

**Changes:**

- `index.html`, `css/app.css` (light/dark via `prefers-color-scheme`, responsive
  breakpoints), `js/api.js` (CSRF header, FastAPI validation errors rendered
  readably, SSE over `fetch`), `js/ui.js`, `js/markdown.js` (DOM-only renderer;
  only http/https/mailto/# links), `js/highlight.js`, `js/app.js` (router; global
  listeners now registered once — re-entering after sign-out previously
  duplicated them; in-view hash changes no longer remount the chat view, which
  would have aborted an in-flight stream).
- `js/chat.js`: conversations, streaming, cancel, regenerate/retry, re-attach
  to a still-streaming answer after reload, attachments, citations panel,
  provider/model/classification selection with warnings for unapproved or
  simulated providers, settings (system prompt, fallbacks, parameters).
- `js/code.js`: file explorer, textarea editor with highlight overlay and
  conflict handling (409 → overwrite/reload), upload, ZIP/TAR import/export,
  assistant (code-mode chat), patch review with diff, approve/reject/revert,
  sandboxed run console (SSE) with approvals for model-requested commands,
  git (init, clone, branch, checkout, commit, guarded push, PR draft), index
  and search.
- `js/reviews.js`: start runs, follow steps/findings, cancel/resume with a new
  budget, final report, workflow editor (JSON), handoff records.
- `js/admin.js`: resource/status cards, providers (with confirmation before
  approving non-public data for a cloud provider), worker enrollment (token
  shown once), workers, jobs, audit log.
- Backend: code-mode conversations now receive the file-edit format
  instructions (previously defined but never sent to the model).
- Tests: `tests/e2e/test_browser.py` + `tests/e2e/ui_walk.cjs` (19 steps,
  including a check that model output containing `<img onerror>`, `<script>`
  and `javascript:` links is not rendered as active HTML); regression test for
  the code-mode prompt; shared `tests/fixtures/servers.py`.

**Bugs found by the browser test and fixed:** CSS class collision
(`.assistant` pane style applied to assistant chat messages); stale-list
callback after unmount raising a TypeError; token usage field names in the
review view; import-archive confirmation logic inverted; archive report
fields misread.

**Tests executed:** browser walkthrough — 19/19 steps passed in headless
Chromium against a live loopback server (simulated provider only);
`pytest tests/e2e tests/integration/test_worker_e2e.py` 9 passed; ruff clean.

**Limitations:** the editor is a textarea with a highlight overlay, not
Monaco (Monaco would need a bundled copy and a relaxed CSP for its workers;
deferred). No accessibility audit beyond keyboard focus styles and ARIA
labels. Not tested on Safari/Firefox or on the target MacBook.

**Next action:** full test run and commit; then packaging (Dockerfile,
compose), CI, notebooks and documentation.
