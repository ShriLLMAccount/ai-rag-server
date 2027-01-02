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

## 2026-12-21 — Task 6: Packaging, compose, worker templates, configuration examples

**Objective:** Phase 7 packaging and Phase 4 notebook worker scaffolding, validated by
actually building and running the containers rather than by inspection.

**Intended changes:** app `Dockerfile`, `compose.yaml` (loopback-only, hardened, optional
sandbox profile), `.env.example`, `configuration/*.example`, notebook templates for Kaggle
GPU/TPU and Colab, worker READMEs, `docs/DEPLOYMENT.md`.

**Changes:**

- `Dockerfile` (uid 1000, digest-pinned base, healthcheck, no credentials), `.dockerignore`.
  `APT_PACKAGES` build argument (default `git`): this environment cannot reach Debian mirrors,
  so local builds used `APT_PACKAGES=""`; git features then report a clear 503 (new handling)
  instead of an unhandled error.
- `compose.yaml`: ports on 127.0.0.1 only, read-only root filesystem, `cap_drop: ALL`,
  `no-new-privileges`, init, memory/CPU/pids limits; sandbox broker behind
  `--profile sandbox` with its own healthcheck; Cloudflare Tunnel shown only as a commented,
  digest-placeholder example.
- `configuration/airag.toml.example`, `configuration/providers.toml.example` (fictional hosts,
  every example disabled, cloud examples approved for `public` only).
- `scripts/build_notebooks.py` generates `workers/{kaggle-gpu,kaggle-tpu,colab}/*.ipynb`
  (terms gate defaulting to False, secrets from the platform secret store, loopback-only
  inference servers, worker client fetched only with SHA-256 verification, no keepalive).
- `workers/README.md`, `workers/local/README.md` (laptop inference box as configuration only),
  `docs/DEPLOYMENT.md`.

**Real bugs found by running the containers, fixed with regression tests:**

1. **Sandbox broker rejected every request (422).** `fastapi.Request` was imported inside the
   factory function; with postponed annotations FastAPI resolved `request: Request` against
   module globals, failed, and treated it as a required query parameter. Unit tests used a fake
   backend and never exercised the broker HTTP layer. New `tests/integration/test_sandbox_broker.py`
   (16 tests: auth on every endpoint, limit clamping, policy rejections, app → broker over the
   real HTTP client); 14 of them fail against the old code.
2. **Restore failed inside the container.** It staged files in the target's *parent* (`/`,
   read-only). Staging now happens inside the target (same filesystem, atomic renames).
3. **Backup verification wrote the database copy to the system temp dir** (a 256 MB tmpfs in the
   container); it now uses disk next to the archive or the restore staging area.

**Tests executed:**

- `docker compose` stack (built image tagged `airag:local`): app healthy; sandbox broker healthy;
  real execution app → broker → sandbox container: `pytest` passed (exit 0), process uid 1000,
  outbound network blocked, root filesystem read-only.
- Hardened single container: healthy, uid 1000, UI only on 8080, worker API only on 8081.
- Documented backup → verify → restore procedure run in the container: post-backup changes
  rolled back, previous state preserved in `pre-restore-*`.
- `pytest tests`: **207 passed, 0 skipped** (Docker daemon running, so the 11 real-container
  sandbox tests ran). New: broker (16), templates and configuration examples (8), in-place restore.

**Limitations:** the image was built without `git` here (no Debian mirror access); the default
build installs it but that path was not exercised in this environment. Notebooks were never run on
Kaggle/Colab; model ids, package versions and session limits are marked UNVERIFIED.

**Next action:** commit; then CI workflows with pinned actions and secret/dependency scanning,
then the documentation set and the self-audit.

## 2026-12-21 — Task 7: CI, secret and dependency scanning, performance tests, internal self-audit

**Objective:** continuous integration that cannot leak credentials or be hijacked through a pull
request; local and CI secret scanning; dependency auditing; performance measurements; an internal
security self-audit of the highest-risk code paths with regression tests for every finding.

**Intended changes / relevant files:** `.github/workflows/ci.yml`, `scripts/secret_scan.py`,
`.secret-scan-ignore`, `scripts/git-hooks/pre-commit`, `tests/e2e/package{,-lock}.json`,
`tests/perf/`, `tests/security/test_authorization_matrix.py`, `backend/airag/api/middleware.py`,
`backend/airag/api/routes_providers.py`, `backend/airag/config.py`.

**Expected validation:** actionlint + shellcheck on the workflow; each CI job's script run locally
where the environment allows; full suite green as root and the Docker tests as a non-root user;
new security tests fail against the old code.

**Changes:**

- **CI** (`.github/workflows/ci.yml`): five jobs — lint + tests on Python 3.12 with the Docker
  sandbox image built; tests on Python 3.11 in a digest-pinned `python:3.11-slim` container;
  browser E2E with Playwright pinned by `tests/e2e/package-lock.json` (integrity hashes); secret
  scan of tracked files and full history plus `pip-audit` and `npm audit`; application image
  build with a hardened smoke test (read-only rootfs, cap-drop ALL, uid 1000, `git` present,
  worker routes absent from the UI port). **No third-party actions at all** (checkout is plain
  git), `permissions: contents: read`, no `pull_request_target`, no secrets used, token passed to
  `git fetch` through `GIT_CONFIG_*` env for that command only (never written to `.git/config`
  nor visible to steps that run repository code), concurrency cancellation, per-job timeouts.
- **Secret scanner** (`scripts/secret_scan.py`): shares its patterns with runtime redaction;
  also flags personal e-mail addresses; modes: tracked files, `--staged`, `--history`; masked
  output; reviewed fingerprints in `.secret-scan-ignore` (two synthetic test fixtures).
  Opt-in pre-commit hook `scripts/git-hooks/pre-commit` (`git config core.hooksPath scripts/git-hooks`).
- **Dependabot not added** on purpose: once on `main` it opens pull requests by itself, and
  creating pull requests needs the owner's approval. Recorded as an outstanding decision.
- **Performance test** (`tests/perf/test_perf.py`, marker `perf`): 300-file corpus through the
  HTTP API. Development container (4 vCPU): full index 1.7 s (2,250 chunks, ~170 files/s);
  unchanged re-index 21 ms; 5 changed files 63 ms; search p95 keyword 8 ms / vector 5 ms /
  hybrid 12 ms; one non-streamed chat turn with retrieval ~0.37 s (dominated by the simulated
  provider's token delay); peak RSS 110 MB. **Not** a measurement of the target laptop.
- `requires_git` skip marker: git-dependent tests now skip (instead of failing) where git is
  absent, and a new test checks the API answers 503 "git is not installed" rather than 500.
- Docker sandbox tests no longer assume root (`_own()` helper); verified as uid 1001 in the
  docker group, like a GitHub runner.

**Self-audit (internal; not an independent review).** Areas reviewed and the result:

| Area | Result |
|---|---|
| Authorization on every identifier-bearing route | New matrix test drives all 64 identifier-bearing route/method pairs as a second user with valid bodies → **finding F1** |
| Identifiers carried in request bodies (attachments, uploads, run project/patch, tasks, patch-from-message) | Owner-scoped; covered by a new test |
| Host header / DNS rebinding | **Finding F2** |
| Backup archive extraction | OK: regular files only, validated names, manifest-listed, size/duplicate checks, exclusive create |
| Token and password comparisons | OK: constant time; unknown users hash a dummy password (no timing enumeration) |
| Serving uploaded files | OK: only raster images inline (no SVG); everything else `attachment` + `nosniff` + CSP |
| Model output → execution / patch application | OK: no server-side path executes or applies model output; model-originated executions start `pending_approval` |
| Error responses | OK: generic 500, validation errors do not echo submitted values |
| Privacy routing in multi-model runs | OK: existing pre-flight, no-implicit-fallback and `local_only` tests |

- **F1 (low, fixed):** any logged-in user could call `POST /api/providers/{id}/health`, making the
  server send probes to (possibly metered) cloud providers and resetting circuit-breaker state.
  Now admin-only and audit-logged. The matrix test fails on the old code.
- **F2 (medium, fixed):** the UI listener accepted any `Host` header. A web page using DNS
  rebinding could reach the loopback-bound server's unauthenticated endpoints (login attempts
  from the victim's browser, status, the static UI). Added `HostAllowlistMiddleware`: loopback
  names + host of `public_base_url` + `allowed_hosts`; `"*"` disables it with a config warning.
  The worker listener is unaffected (token-authenticated, not browser-facing). Docs and config
  examples updated.

**Tests executed:**

- `actionlint` 1.7.7 with shellcheck: clean.
- Locally emulated CI steps: anonymous checkout by SHA (nothing written to `.git/config`);
  `docker compose config` with and without the sandbox profile; image build + hardened smoke
  test (passed except the `git --version` step: this environment builds with `APT_PACKAGES=""`);
  `npm ci` from the lockfile + browser test resolving Playwright from `tests/e2e/node_modules`
  with the global path removed: passed; `npm audit`: 0 vulnerabilities.
- Python 3.11.18 container: **172 passed, 30 skipped** (git and Docker absent in that image);
  ruff `--target-version py311` clean.
- Docker sandbox tests as non-root uid 1001: 11 passed.
- Full suite as root with Docker: **219 passed, 0 skipped** (includes browser, Docker and perf).

**Limitations:** the workflow has not run on GitHub yet — it will on the next push; first-run
problems specific to the hosted runner (e.g. package availability) are possible.
`StarletteDeprecationWarning` (test client and `httpx`) is a test-only warning.

**Next action:** commit and push; watch the first CI run; then the Phase 9 documentation set and
the readiness report.

## 2026-12-21 — Task 8: Documentation set, readiness report, adapter test coverage

**Objective:** produce the required documentation (status, architecture decisions, test results, known
issues, security model, provider compatibility, hardware validation, handoff, licences, security policy,
contributing, changelog, agent instructions) and the final readiness report, each claim checked
against the code and recorded test runs.

**Relevant files:** `docs/*.md`, `README.md`, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`,
`AGENTS.md`, `CLAUDE.md`, `tests/integration/test_openai_compatible.py`.

**Expected validation:** every factual statement traced to code, configuration or a recorded run; all
relative links resolve; full suite green.

**Self-audit finding while documenting (coverage gap, fixed):** the README claimed the
OpenAI-compatible adapter was "tested against mocked HTTP", but no test exercised it beyond
configuration validation. Added `tests/integration/test_openai_compatible.py` (19 tests): request
shape and auth header from a secret reference (extra headers cannot replace it), SSE parsing with
trailing usage, HTTP error mapping (incl. no redirect following), mid-stream errors, cancellation,
timeouts, connection errors, model discovery incl. Ollama tags, embeddings order/count, base URL
validation, the full registry → adapter → loopback HTTP → chat API path, bounded retries only before
output (and none after partial output, partial text kept), and image attachments sent only to providers
that declare `vision` (others refused up front). No adapter bug was found; the gap was coverage.

**Corrections made while checking drafts against the code:** sandbox default limits (2 GB / 2 CPUs,
not 1 GB / 1 CPU); test counts per directory; the browser walk's actual 19 steps; deployment section
numbers; and security-model wording (no `Referer` fallback; reports and exports are not redacted; the
backup manifest is not signed; enrollment tokens are single-use by default, up to 50 uses).

**Provider research status:** the Kaggle and Colab pages could not be fetched from this environment
(DNS blocked); the documentation says so and marks every platform limit as UNVERIFIED secondary-source
information.

**Tests executed:** full suite in the dev container: **238 passed, 0 skipped** (Docker, browser, perf
included); ruff clean; markdown link check: 20 files, 0 broken links.

**CI:** run `50712432429` on `af52a02` green — 237 passed on Python 3.12 with Docker (plus the browser
job), 196 passed / 31 skipped on Python 3.11, secret and dependency scans clean, image smoke test passed.

**Limitations:** documentation describes the code at this commit.

**Next action:** owner decisions and hardware validation (see `docs/HANDOFF.md`).

---

## RC2 audit (2026-12-21) — fresh-context review, reliability engineering and hardening

**Objective.** Independently verify baseline `821916d`, audit security/reliability/performance/provider/deployment, fix
what is reproducible with fail-first tests, and produce a hardened 0.1.0rc2 on `claude/adoring-bardeen-cjsdo1`.
**Where the detail lives:** `docs/audit/` (INITIAL_ASSESSMENT, FINDINGS, REMEDIATION_TRACKER, SECURITY_REVIEW,
RELIABILITY_RESULTS, PERFORMANCE_*, PROVIDER_VALIDATION, RETRIEVAL_EVALUATION, RC2_READINESS_REPORT).

**Changes.** 26 findings (AUD-001 … AUD-026) fixed, each with a test that failed on the baseline; memoised hash embeddings and a
streaming byte-bounded vector cache; identifier-aware keyword queries; pinned/verified model downloads in notebooks; compose broker
mount narrowed; version 0.1.0rc2; documentation updated (SECURITY_MODEL, KNOWN_ISSUES, TEST_RESULTS, HANDOFF, CHANGELOG, ADR-008…010).

**Tests executed (dev container).** Baseline reproduced: 238 passed. RC2: **379 passed, 0 skipped** (Docker, browser, perf
included). Container runs: hardened image, compose + sandbox broker, Debian 13 userland, Python 3.11 CI command, upgrade/rollback.
Not run: GitHub Actions, physical hardware, live providers, GPU/TPU.

**Limitations.** Same model family as the author (not independent); no live provider; Kaggle/Colab policies unreadable from the
environment; performance numbers are from a cloud container; semantic retrieval untested.

**Next action.** Owner decisions in RC2_READINESS_REPORT §8 (draft PR, isolation choice, provider approvals); then hardware
validation section 0/A of HARDWARE_VALIDATION_REQUIRED.md; then a first live local provider.

---

## RC3 (2026-12-21) — inference integration, semantic retrieval, provider compatibility

Branch `claude/zen-volta-w0iqkz`, fast-forwarded from `main` to the exact RC2 commit `ab501f8` before any change (the
environment permits pushes to this branch only). Detail lives in `docs/rc3/`.

### Task 1 — baseline, environment probe, real local inference (done)

**Objective.** Verify RC2, establish the branch, learn what the environment allows, and run an actual pretrained model
through the whole application path.
**Changes.** `docs/rc3/INITIAL_ASSESSMENT.md`, `IMPLEMENTATION_PLAN.md`, `REAL_INFERENCE_RESULTS.md`;
`scripts/fetch_oci_model.py` (digest-verified GGUF fetch from OCI registries); `scripts/real_inference_smoke.py`
(opt-in whole-path harness with a recording proxy).
**Tests executed.** Baseline suite: 364 passed, 2 skipped (no Docker daemon). Real run: SmolLM2-1.7B Q4_K_M via a
llama.cpp server built from a hash-verified PyPI sdist; all required stages passed; one defect (context-overflow
mapping) and two gaps found. Ruff clean.
**Limitations.** Dev-container hardware, 1.7B model, no live external provider, no GPU/TPU.
**Next action.** Fix what real inference exposed; provider adapters (Retry-After, capabilities, Gemini/Ollama native).

### Task 2 — provider adapters, honest capabilities, diagnostics (done; live external services NOT validated)

**Objective.** Fix what real inference exposed; add native Gemini and Ollama adapters; `Retry-After`; OpenRouter free-only
guard; staged diagnostics and an operator validation script; protocol fixtures; opt-in live tests.
**Changes.** `providers/http_common.py` (shared bounded readers, `Retry-After`/duration parsing, context-overflow
detection), `gemini.py`, `ollama.py`, `diagnostics.py`; `openai_compatible.py` (status mapping: 402 → policy, 408/529,
llama.cpp `exceed_context_size_error` → context length, in-stream error codes, discovery of served context/vision/
pricing, `free_only`); `base.py` (`retry_after_s`, `retry_delay`, honest `Capabilities.report()`, `models` accepts bare
strings); chat and orchestration retries honour `Retry-After` (capped at 30 s, cancellable); `POST
/api/providers/{id}/diagnose`, `airag provider-check`, `scripts/validate_provider.py`; `tests/live/` (opt-in).
**Tests executed (dev container).** Full suite 473 passed, 2 skipped (no Docker daemon); new: 74 mocked-protocol, 23
loopback, 12 diagnostics; live local (real llama.cpp + nomic embeddings): 5 passed; external live tests skipped (no keys).
**Limitations.** Gemini/Ollama/OpenRouter fixtures follow documentation as remembered, not captures; no live external
service contacted. `tools`/`json_mode` are deliberately reported as not implemented.
**Next action.** Embedding profile/consistency, hybrid ranking, evaluation with real embeddings.

### Task 3 — semantic retrieval, embedding consistency, evaluation (done)

**Objective.** Genuine optional semantic embeddings without a heavy dependency; never compare incompatible vectors;
safe interrupted re-embedding; explainable hybrid ranking; reproducible evaluation with a real embedding model.
**Changes.** Migration `0002_embedding_profiles.sql` (per-document `embedding_key`, stored profile; backfill from RC2
vectors); `EmbeddingProfile` (provider, model, revision, declared dimensions, normalisation, prefixes, truncation, text
format → fingerprint in the vector key); document/query prefixes; vector validation (finite, consistent, declared and
previously seen dimensions); per-document resumable re-embedding (the index names the new model only when every document
is accounted for; partial indexes are never searched); `vector_coverage`; loud dimension/coverage notes in `vector_skipped`;
weighted RRF, optional path/symbol boost, optional cosine floor (all default off); index route returns 502 with a
resumable message instead of an unhandled 500 when the embedder fails; Tideline dataset + `scripts/eval_retrieval_semantic.py`.
**Tests executed.** 16 consistency tests, 5 offline Tideline guard tests; evaluation run with real nomic-embed-text-v1.5.
**Limitations.** Tiny synthetic datasets, one model, dev-container hardware; see SEMANTIC_RETRIEVAL_EVALUATION.md.
**Next action.** End-to-end RAG with the real LLM + real embeddings; then notebooks, policy review, batch workflow.

### Task 4 — end-to-end RAG with real LLM + real embeddings (done)

**Objective.** Validate ingestion → semantic retrieval → context delivery → real generation → citations → persistence,
with negative questions, grading each outcome separately.
**Changes.** `scripts/real_rag_e2e.py` (+ `--regrade`), `tests/unit/test_rag_e2e_grader.py`, results in `docs/rc3/results/`.
**Results.** Retrieval 9/9 at rank 1; context delivered 9/9; generated 9/9; correct 9/9 (substring); model-emitted
citation 0/9; negatives 0/3 abstained (invented answers). A grounding-reminder prompt change was tried, scored well with a
naive grader, was shown by reading the answers to make the model echo its prompt and invent a source, and was **reverted**;
the grader was hardened. One run, one small model: anecdote, not an evaluation.
**Next action.** Notebooks, policy review attempt, batch workflow.

### Task 5 — notebooks, policy review, batch workflow (done; nothing run on Kaggle/Colab)

**Objective.** Make the notebooks hardware-aware and safe to fail; verify the platform policies if reachable; provide a
policy-safe manual alternative to outbound worker connectivity.
**Changes.** `workers/common/airag_runtime.py` (hardware detection, KV/weights/overhead estimate with per-chip TPU
sharding and replication, catalogue, real-GGUF header reader, disk and smoke-test helpers), `airag_batch.py`;
`airag_worker.py --max-jobs`; notebooks regenerated (single configuration cell, `MODE = "batch"` default, pre-flight that
refuses before any download, one pinned+checksummed model, re-check from the file header, smoke test before any job,
bounded run, safe shutdown); `batch_export` provider + `workers/batch.py` + `/api/batch/*` + migration 0003.
**Verified.** KV-cache formula against a real llama.cpp run (768 MiB at 4096 tokens); GGUF reader against the real file;
notebook cells *executed* with simulated hardware (found and fixed: the inlined batch module's `__main__` guard would have
run in a notebook). Policy pages unreachable (DNS/egress block): UNVERIFIED, recorded in PROVIDER_POLICY_REVIEW.md.
**Tests.** Full suite 556 passed, 10 skipped (8 opt-in live + 2 Docker modules) at that point; 572 passed at the end of RC3.
**Limitations.** No GPU/TPU/Kaggle/Colab execution; per-GPU/chip overheads are heuristics; llama.cpp/vLLM tags, GGUF repo
and file names are UNVERIFIED placeholders; split (sharded) GGUF models need extra handling.
**Next action.** Provider setup UI, deployment docs, status/known-issues updates, final targeted audit.

### Task 6 — provider UI/diagnostics, deployment docs, final targeted review, version 0.1.0rc3 (done)

**Objective.** Operator-facing setup and diagnostics; documentation; a targeted review of the RC3 diff against RC2; the report.
**Changes.** Admin UI: quick presets (cloud presets start `public`-only), credential status (variable set/not set, never the key),
capability badges, staged **Diagnose…** dialog with troubleshooting hints, Batch jobs tab; `scripts/fetch_oci_model.py` made testable;
version `0.1.0rc3`; docs: PROVIDER_COMPATIBILITY, DEPLOYMENT_SEQUENCE, PERFORMANCE_RESULTS, RC3_READINESS_REPORT, ADR-011..013,
status/known-issues/security/licences/changelog/handoff/test-results updated; example configurations extended.
**Found by the review and fixed (each with a test):** `free_only` did not guard embedding calls; the cosine floor's off value (0) dropped
negative similarities; the simulated provider could be reported as verified inference; the inlined batch module's `__main__` guard
would have exited a notebook. Fail-first cross-check: 6 behaviours fail on exact RC2, pass on RC3.
**Tests.** 572 passed, 10 skipped on Python 3.13 and 3.11; browser walk passed; ruff clean; notebooks current; secret scan clean.
**Limitations.** GitHub Actions not run; Docker sandbox/image not re-run here; no external provider, accelerator or laptop.
**Next action.** Owner: review the report, open the draft PR (base RC2 branch) if wanted; then validate one external provider.

## RC4 (2026-12-21 to 2026-12-22) — grounded answers, evidence, measured against RC3

Branch `claude/elegant-davinci-6vs6b0`, based on RC3 `ca37008`. The detailed log, with what was tried and dropped, is
[rc4/WORK_LOG.md](rc4/WORK_LOG.md); the report is [rc4/RC4_READINESS_REPORT.md](rc4/RC4_READINESS_REPORT.md).

1. **Baseline.** RC3 suite reproduced (571 passed, 11 skipped); its two GitHub Actions runs read and found green.
2. **Evaluation first.** 323 questions on eleven invented collections; the held-out part was written by separate contexts
   and frozen by hash before the grounding code existed. A second development set (90 questions, two collections) was added later.
3. **Review of RC3.** 20 defects confirmed with tests that fail on RC3, all fixed (privacy of derived answers, keys split
   over chunks, prompts larger than the window, stop, re-index, citations).
4. **Answer modes** general, assisted and strict; a check of every statement without a second model; evidence panel.
5. **Retrieval** measured with hash vectors and with a real embedding model; only changes with a measurable gain kept.
6. **Review of RC4** by three separate contexts in four rounds; 54 findings corrected before the held-out results were looked at.
   After the third one, the special cases of the check were replaced by one rule (`grounding/binding.py`). A fourth reviewer checked the
   corrections made after the first held-out result: 22 findings, most of them corrected, the rest listed in
   [rc4/INDEPENDENT_REVIEW.md](rc4/INDEPENDENT_REVIEW.md).
7. **Measurements** with real local models, RC3 against RC4 on the same questions, and at 100 to 10,000 documents. Strict mode made up far fewer
   answers and lost about three of five right ones; the goal of keeping them was missed and is reported as missed
   ([rc4/EVALUATION_RESULTS.md](rc4/EVALUATION_RESULTS.md)).

## RC5 (2026-12-22 to 2026-12-23) — a coding agent that asks before every step

Branch `claude/stoic-lamport-7bolsc`, based on RC4 `fc3209a`. The detailed log is [rc5/WORK_LOG.md](rc5/WORK_LOG.md); the report is
[rc5/RC5_READINESS_REPORT.md](rc5/RC5_READINESS_REPORT.md).

1. **Baseline and plan.** RC4 reproduced, its pull request and CI read, a plan written with one usable result per milestone.
2. **The agent.** States in SQLite, hidden working copies, four kinds of approval, corrections from test results, optional review, memory, page and dashboard.
3. **Open points of RC4.** Cost of hostile text, the two expected failures of the check, slower search and indexing.
4. **Benchmark.** 42 invented tasks with hidden tests, 24 of them held out, against a single request to the same model.
5. **Engineering review** of the whole difference by three reviewer agents: 64 findings, all corrected with tests.
6. **Real models.** Granite 4.1 3B solved 10 of 24 held-out tasks with the agent and 7 with a single request; two other models worked on 8 of them. 11 of 21 results with passed tests were wrong, so the page no longer says
   "verified" ([rc5/CODING_EVALUATION.md](rc5/CODING_EVALUATION.md)).
7. **Performance** against RC4 in a container ([rc5/PERFORMANCE_RESULTS.md](rc5/PERFORMANCE_RESULTS.md)); nothing was measured on the target laptop.

## RC6 (since 2026-12-23) — requirements, tests from the task, evidence

Branch `claude/practical-einstein-e6w4x2`, based on RC5 `fc962ef`. The detailed log is [rc6/WORK_LOG.md](rc6/WORK_LOG.md); the report is
[rc6/RC6_READINESS_REPORT.md](rc6/RC6_READINESS_REPORT.md).

1. **Baseline and plan.** RC5 reproduced, its CI read, the plan and the checkpoints written into `docs/rc6/`.
2. **Benchmark first.** 66 new invented tasks with 315 requirements and hidden tests, 34 of them held out, frozen by hash before the agent was changed.
3. **The agent.** A task becomes stored requirements; tests are written from them before the change and run without it; evidence is bound to exact files; the
   result says "verified" only if every point was shown. Strategies, diagnosis of failures, shorter requests, memory with sources.
4. **Engineering review** by five separate contexts: 73 findings, all corrected with tests.
5. **First comparison with a real model** on 17 unseen tasks: RC6 was not better than RC5 (3 against 5 solved, which can be chance). Main cause: wrong tests, written by the
   model itself, bent right programs. ([rc6/CODING_EVALUATION.md](rc6/CODING_EVALUATION.md))
6. **Correction and its review.** Such a test may steer a correction only if its value was confirmed blind. A sixth context found 19 faults in that correction and,
   after it was written anew, 13 more; all corrected with tests.
7. **Second comparison** on the 17 other held-out tasks with the corrected version: RC6 solved 8, RC5 2, a single request 4 (RC6 against RC5: p = 0.07), with 25 % fewer input tokens than RC5. 6 of 13 results with passing tests were still wrong.
8. **Strategies on the same 17 tasks.** *Quick* solved 7 with a third of the tokens of the automatic choice (8), *thorough* 7 with 41 % more. That more effort helps is not shown; the default was not changed.

## RC7 (2026-12-27) — installation, recovery, move to another machine, operation

Branch `claude/relaxed-allen-nysc12`, from RC6 commit `8ec0a6c`. The detailed log is [rc7/WORK_LOG.md](rc7/WORK_LOG.md); it is not repeated here.

**Objective:** one person can install the platform on an ordinary machine, keep it running, repair it, and take everything to another machine.

**Changes:** `airagctl` for everything on the host; backups of one moment that are checked when they are made; restores and upgrades that never change the present data in place; nothing continues by itself after a restore;
Admin → Status; locked dependencies; x86-64 and ARM64 in CI. Search, models, coding agent and database schema did not change.

**Validation:** drills with containers as machines from data that RC5, RC6 and RC7 wrote, faults on a small file system that is really full, kills and lost connections at every step, seven reviews with fresh contexts, a comparison
with RC6 and three long runs of five hours each. The curves of the first two showed growing memory and growing backups although every check passed; the third had no unexpected event. Results: [TEST_RESULTS.md](TEST_RESULTS.md) and [rc7/RC7_READINESS_REPORT.md](rc7/RC7_READINESS_REPORT.md).

**Limits:** no physical machine, no real power cut, no outside provider, no real data: [rc7/KNOWN_LIMITATIONS.md](rc7/KNOWN_LIMITATIONS.md).

**Next action:** the owner decides about the pull request, then a trial on the laptop.

## RC8 (2026-12-28 and 29) — providers, local models, notebooks

Branch `claude/funny-knuth-efkleq`, from RC7 commit `7f52600`. The detailed log is [rc8/WORK_LOG.md](rc8/WORK_LOG.md); it is not repeated here.

**Objective:** a person can connect a model, know what is proven about it, ask documents, change the provider without losing a conversation, and know what
leaves the computer, without editing files.

**Changes:** providers and embedding models in the browser; honest states instead of "healthy"; `airag try` and a sample project; costs, consent and repeating under
control; jobs for notebooks that are carried by hand; many corrections in the adapters. Database schema 9.

**Validation:** real small models with llama.cpp and Ollama, prepared servers for everything else, a comparison with the vendors' documentation, a notebook run on a computer without a GPU, internal reviews with
fresh contexts: [rc8/INTEGRATION_TEST_REPORT.md](rc8/INTEGRATION_TEST_REPORT.md).

**Limits:** no key was used and no model of Gemini or OpenRouter asked, nothing ran on Kaggle or Colab, no GPU or TPU was used: [rc8/KNOWN_LIMITATIONS.md](rc8/KNOWN_LIMITATIONS.md).

**Next action:** the owner's checklist, [rc8/OWNER_TEST_CHECKLIST.md](rc8/OWNER_TEST_CHECKLIST.md).

## RC9 (2026-12-29 and 30) — costs, conversations, workspace, evaluation, acceptance

Branch `claude/quirky-babbage-8603mm`, from RC8 commit `a2778e1`. The detailed log is [rc9/WORK_LOG.md](rc9/WORK_LOG.md); it is not repeated here.

**Objective:** close what RC8 left open about costs and connections, complete the conversations and the development workspace in the browser, make long work and evaluations possible, and show with whole journeys that the parts work together.

**Changes:** a record of every request that can cost something, budgets and an offline mode; conversations with pins, search, earlier versions, drafts, memory of the project and what an answer is based on; a workspace with search, comparison, partial
acceptance and history; more kinds of documents; web research with excerpts by hand or approved questions; reviews, specifications and tasks over several runs; Groq and Cloudflare as presets; routing and usage; an evaluation of the application and of
models; first steps and a demonstration. Database schema 18.

**Validation:** journeys A to T with a real application and a real browser, 29 fixed situations of the application, two small real models, upgrade and move drills from RC8, twelve internal reviews with about 180 findings:
[rc9/ACCEPTANCE_TEST_REPORT.md](rc9/ACCEPTANCE_TEST_REPORT.md), [rc9/EVALUATION_RESULTS.md](rc9/EVALUATION_RESULTS.md), [rc9/REVIEW_FINDINGS.md](rc9/REVIEW_FINDINGS.md).

**Limits:** no key was used, no outside provider and no search service was asked, nothing ran on the computer of the owner or on a GPU: [rc9/KNOWN_LIMITATIONS.md](rc9/KNOWN_LIMITATIONS.md).

**Next action:** independent reviews ([rc9/HANDOFF.md](rc9/HANDOFF.md)), then the owner's checklist ([rc9/OWNER_TEST_CHECKLIST.md](rc9/OWNER_TEST_CHECKLIST.md)).

## RC10D.1 (2026-12-31) — a stored file stays as long as somebody needs it

Branch `claude/rc10d1-document-durability`, from the frozen RC9 commit `9b72d87`. First batch of corrections after the two reviews of RC9 (RC10A, RC10B). The review branches were read, not merged. No change of the database schema.

**Objective:** only CODEX-01 (identical documents that arrive at the same moment) and CODEX-02 / CLAUDE-037 (attachments of a conversation that goes on in another project).

**Changes:**

* `FileStore.save(once=True)` looks for the same content and records the new file in one write transaction. Of several requests one stores the document, the others get it. The answer describes the document that is there. If the
  document is sent with a stricter class, the stored one gets that class. A record whose content is missing or damaged does not stand for the document; it is not removed.
* `FileStore.release` decides, in the transaction that deletes a project or a conversation, by the messages of the conversations that stay: a file that one of them uses goes to that conversation and its project; the records of the others
  are deleted in the same transaction, and their contents after it.
* A conversation can use an attachment of another project again if one of its own messages has it. All others are refused as before.
* An attachment that leaves a project takes the class of that project along (`hand_over`).
* The download of a file whose content is gone answers 404 and says so; it was an internal error.

**Validation (development container, simulated provider, invented data):** `tests/integration/test_rc10d1_durable_files.py`, 36 tests. On the code of RC9 25 of them fail and 11 pass (safeguards that must stay; one of
them, many requests without coordination, failed there in one of three runs). With the corrections all pass. The whole suite, with the Docker sandbox and
the browser: 3,905 passed, 16 skipped, 2 expected failures. RC9 on the same machine: 3,868 passed, 1 failed, 16 skipped, 2 expected failures; the failure was step I of the acceptance journeys, which passed when it was repeated. The
skipped ones need real models or servers. A process that really ends before or after the commit of a deletion was tried with a script, four cases.

**Limits:** what RC9 has already deleted cannot be brought back; the message still names it, and the application says that it is gone. Files that RC9 left without a project and a conversation stay in the list of files; they are
not removed unasked. `DELETE /api/files/{id}` and the replacement of a document delete the file for every conversation, as before. Not run: other architectures and Python versions, a physical machine, a real power cut.

**Next action:** the owner looks at the commit. Nothing was pushed and no pull request opened.

### RC10D.1, second part (2026-12-31) — the first use of an attachment while its conversation is deleted (RC10D1-R1)

**Objective:** only the race that the first part left open (`docs/KNOWN_ISSUES.md`, item 44).

**Changes:**

* `ChatService._check_again` runs in the transaction that stores a question: the conversation is there and in the same project, its attachments are there and allowed (the rules of `_load_attachments`), and nothing became stricter than what
  the prompt was made for. Otherwise 409, and nothing is stored. The search, the prompt and the model stay outside the transaction.
* The same check for a question that is stored although no provider may answer it.
* The title, the time of the conversation and the count of used memory entries belong to the same transaction. When one of them failed, a question stayed there with an answer that nobody was writing.
* `Conversations.fork` reads the original in the transaction that stores the copy. When the original was deleted between the two, the answer was an internal error.

**Validation (development container, simulated provider, invented data):** 36 new tests in `tests/integration/test_rc10d1_durable_files.py`. On the code before (`1e8b116`) 23 of them fail and 13 pass; with the correction all pass, and so do the
36 of the first part, which were not changed. With the check outside the transaction two of them fail. The whole suite, with the Docker sandbox and the browser: 3,941 passed, 0 failed, 16 skipped, 2 expected failures; compared with
`f039762` test by test, only the new ones differ. Of the skipped ones 14 need real models or servers; two need shellcheck and passed when it was there. A process that really ends before or after the commit of a question was tried with a script, six cases. The check takes about 15 ms in a conversation with 5,000 messages that all name a file.

**Limits:** `DELETE /api/files/{id}` and the replacement of a document still delete the file for every conversation. A document of the project that is deleted or gets a stricter class between the search and the storing is not looked at again.

**Next action:** a draft pull request into the RC9 branch, for the owner to look at.

## RC10D.2A (2026-12-31) — deletion and the search agree with each other

Branch `claude/dazzling-dijkstra-nr200u`, from the exact RC10D.1 commit `8e006b2`. The review branches were read, not merged. No change of the database schema.

**Objective:** CLAUDE-035, -036, -039, -040, -041, -045, -047, -052 and CODEX-03, -06, -11, -15, and what RC10D.1 had left open about deleted files and replaced documents. Nothing else.

**Changes, tests, measurements, limits:** [rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md). **Rules that hold now:** [rc10d2a/OWNERSHIP_AND_DELETION.md](rc10d2a/OWNERSHIP_AND_DELETION.md).

**What was learned on the way:**

* The option `secure-delete` of FTS5 looked like the short way. It is unknown to SQLite 3.40, and with 3.45 the index fails its own check afterwards.
* A first form of the comparison noted new times for unchanged files in the database. All tests here passed; the installation drill on GitHub did not, because a restore then changed records of the user.
* Text that waits to be cleaned out of the index survived an orderly stop, which a script of the review showed. A stop finishes it now.

**Next action:** see the next entry.

### RC10D.2A, after the independent review (2027-01-01) — the index in a backup fits the files in it

**Objective:** one finding of ChatGPT's review of `b51b365`, and nothing beside it: `clean_copy` took the same size and modification time for the same content, so a new backup could hold text from before a change.

**Result:** confirmed with the real backup, check and restore. The same assumption stood in six more places of backups, restores and upgrades; the list, the correction, the measurements and what stays are in
[rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md#the-finding-of-the-independent-review-after-b51b365).

**Changes:** `core/forget.py`, `ops/backup.py`, `ops/upgrade.py`. An archive gets the files first and the database last, with the passages of exactly the bytes that were archived. No change of the format or of the database schema.

**What was learned on the way:**

* The comparison in the search had been corrected for this (CODEX-15), and the same shortcut was written again for backups in the same batch. A rule that holds in one place has to be looked for in the others.
* A first form of the test for a file that changes during a backup passed on the old code, because the file was different already at the last attempt. The change has to happen within the last attempt.

**Next action:** the owner looks at the draft pull request. Nothing was merged, and RC10D.2B was not begun.

## RC10D.2B (2027-01-01) — recovery that loses no protection

Branch `claude/great-allen-mz9tc5` (assigned by the environment), from the exact RC10D.2A commit `6f8cabb`. The review branches were read, not merged. No change of the database schema.

**Objective:** CODEX-05, -08, -09, -10, -27 and CLAUDE-077, -078, -080, -081, and faults in the same paths of backup, restore, upgrade and return. Nothing else.

**Changes, tests, measurements:** [rc10d2b/REMEDIATION_REPORT.md](rc10d2b/REMEDIATION_REPORT.md). **Each finding:** [rc10d2b/FINDINGS.md](rc10d2b/FINDINGS.md). **Limits:** [rc10d2b/KNOWN_LIMITATIONS.md](rc10d2b/KNOWN_LIMITATIONS.md).

**What was learned on the way:**

* A fixture that had been used since RC7 had a wrong checksum for its upload. Nobody noticed, because nobody compared it: the fixture showed the finding before the test did.
* Carrying over the stricter rule in both directions makes an undo punish: limits that were lower only because the backup was old would have stayed. The restored data has to remember what nobody has decided.
* A marker file beside an unpacked copy is no proof that somebody works on it: if the process is ended while it cleans up, the marker goes first. A lock on the directory ends with its process.
* A correction can open the gap that it closes: data that waits for a reconciliation would have been free again after a rollback to a version that does not know the wait. Exchanging archives with the older versions showed it.
* To look more closely needs room. `prune`, which one runs because the disk is full, could not look any more; the test from RC7 found that.
* The measuring script reported the same memory for every step; it was that of the program that had started them.


### After the independent review of `5eb0230` (the same day)

**Objective:** three findings of the review (the last complete backup could be pruned, a clock one day behind was not noticed, an old result was shown for changed content), and four decisions of the owner. Nothing else. Confirmed with the real commands first; then 72 tests, then the corrections.
Details: [rc10d2b/FINDINGS.md](rc10d2b/FINDINGS.md#the-review-of-rc10d2b-itself), numbers: [rc10d2b/REMEDIATION_REPORT.md](rc10d2b/REMEDIATION_REPORT.md).

**What was learned on the way:**

* A test can say one thing and do another: it was called "tomorrow" and used the day after, and it passed for that reason. Two helpers with the same name counted in opposite directions. The limit itself has to be in a test, not a day well beyond it.
* A warning is no protection. The wait after a restore noticed a clock that was two days behind, and after the confirmation the limit was open all the same, because it asked only for the count of today.
* "Together they have everything" is true for files and not for an installation.
* A test that damages something has to make sure that it did. One byte in about six thousand of a compressed archive can be another one without any effect, and GitHub found one.
* A message about the past that reads like one about the present is wrong even if every word was true once.
* SQLite's `integrity_check` can answer differently through a read-only connection when only a rule (`CHECK`) is broken. Damaged pages and indexes, which are what matters here, it finds both ways. A first test used the former and showed nothing.

**Next action:** the owner looks at the draft pull request. RC10D.2C was not begun.

## RC10D.2C (2027-01-01) — full and failing storage

Branch `claude/adoring-cerf-v8uog2` (assigned by the environment), from the exact RC10D.2B commit `b754d85`. The review branches were read, not merged. No change of the database schema.

**Objective:** CLAUDE-038, -042, -043, -044, CODEX-07, the waiting of `/healthz`, and faults in the same paths. Nothing else.

**Changes, tests, measurements:** [rc10d2c/REMEDIATION_REPORT.md](rc10d2c/REMEDIATION_REPORT.md). **Each finding:** [rc10d2c/FINDINGS.md](rc10d2c/FINDINGS.md). **Limits:** [rc10d2c/KNOWN_LIMITATIONS.md](rc10d2c/KNOWN_LIMITATIONS.md).

**What was learned on the way:**

* A sentence about an error is a claim like any other. "Nothing was saved" has to be known by whoever says it, and the handler at the edge of the application knows nothing.
* The way back must not need what has run out. Names and moves need no room, contents do.
* SQLite promises that a transaction is not stored when it says "full" or "busy". When it says "input/output error" at a commit, it promises nothing.
* `/healthz` had two causes, and the one that was reported (a full pool of threads) was the smaller one: a write on the event loop stopped everything.
* Mistakes that nobody noticed were worth more than those that were: looking for a test that would notice one showed a real fault in the import of archives.
* All tests of the interface were green, and the page still showed an empty answer with the advice to copy it. Somebody has to look at the page.
* A simulated fault has to be put where the code works now. After a change of the way patches write, three older tests simulated a fault that nobody met any more. They failed for that reason, which is how it was seen; a test that only asks that nothing bad happens would have stayed green.
* A browser test that failed once on GitHub looked like a slow machine. It was a finding of a finished review that was lost for good, and the gap is in `b754d85` too.
* The ARM64 job was stopped by its own time limit of 45 minutes. Its log, compared with that of RC10D.2B test by test, shows that nothing became slower: the new tests take about five minutes, and 41 were used before.
* `asyncio.wait_for` must not be used here (Python 3.11 can swallow a cancellation), and a test said so.

### After the second review, of `40b56b4` (the same day)

**Objective:** three findings about patches (an undo that replaces what is saved meanwhile, a way back that removes files the patch had not made, originals that can change), the same assumption elsewhere, and four decisions of the owner. Nothing else. Confirmed first through the interface of the real application in a checkout of `40b56b4`;
then the tests, then the correction. Details: [rc10d2c/FINDINGS.md](rc10d2c/FINDINGS.md#the-second-review-sr-1-sr-2-sr-3), numbers: [rc10d2c/REMEDIATION_REPORT.md](rc10d2c/REMEDIATION_REPORT.md).

**What was learned on the way:**

* To look and then to act is always a guess about the time between. To act in a way that can be turned back, and to look then, is not.
* The same content is no proof of the same file. The number of a file is one only as long as another name keeps it from being given away.
* The first design took a file to a new name when it had to go back. A new name can need room, and the disk was full. Everything that a way back uses has to be there before the way out begins.
* A hard link as a copy had been the clever part of the first submission: no room, no time. It was not a copy.
* A marker that says "this is under way" needs room, too. The drill with the disk that is really full found that; the tests with a simulated one had not. It is a change of name now.
* What an installation is when it has been restored from a backup is not what it was: every file has another number. It cannot prove anything then, and says so.
* The number of a file proves something only while a name holds it. That was written down in this list, applied to the new files, and forgotten for the originals. GitHub found it: a test that passed here by chance failed there.
* A sum is not a run. `5792084` said "4,617 passed" for this container; that was 4,593 from one run plus what was expected of the rest, and two late tests had only been run alone. One of them was the one that failed.
* Two of the mistakes that were put into the code on purpose were not noticed. One was caught by a second check; the other showed a test that had never tested its subject.

**Next action:** the draft pull request on top of RC10D.2B, when the last commit has passed on GitHub; then the owner looks at it. RC10D.3 was not begun.


## RC10D.3A (2027-01-02) — accounts, sign-in, sessions and permissions

Branch `claude/beautiful-bardeen-4cx3x2` (assigned by the environment), from the exact RC10D.2C commit `6d63082`. The review branches were read, not merged. No change of the database schema.

**Objective:** CLAUDE-018, -022, -023, -024, -083, -084, -086, -102, the owner's decision about passwords after a restore, and faults in the same paths. Nothing else.

**Changes:** [rc10d3a/REMEDIATION_REPORT.md](rc10d3a/REMEDIATION_REPORT.md). **Each finding:** [rc10d3a/FINDINGS.md](rc10d3a/FINDINGS.md). **Tests and measurements:** [rc10d3a/TEST_RESULTS.md](rc10d3a/TEST_RESULTS.md). **Limits:** [rc10d3a/KNOWN_LIMITATIONS.md](rc10d3a/KNOWN_LIMITATIONS.md).

**What was learned on the way:**

* A rule that older versions should obey has to be where they look already. The wait is part of the stored password: an older version cannot read it, and refuses.
* "Later" is no proof of "changed on purpose". What a restore has put in place has to be written down, then the clock is not needed.
* Checking a password takes a tenth of a second on purpose, and that is a tenth of a second in which an account can be locked.
* Whoever takes a right away thinks of the person, not of what the person has made with it: workers, enrolments, evaluations.
* A request that the server has refused before doing anything may be sent again. One whose answer was lost may not. The page did not tell the two apart.
* Two of the mistakes that were put into the code on purpose were not noticed: one test called only the first of two functions, and one mistake changed nothing that can happen. Test and mistake were corrected.
* A drill compared whole rows of the table of accounts, and was right to complain: the change was meant, the comparison is now done column by column.
* ShellCheck on GitHub is older than the one from PyPI, and stricter in one place. Both are used now.
* A browser test failed once on GitHub with "conversation not found". It was not the machine: a page read its own address from the bar after it had been left.

**Next action:** the owner reads [rc10d3a/HANDOFF.md](rc10d3a/HANDOFF.md) and decides about a draft pull request. RC10D.3B was not begun.
