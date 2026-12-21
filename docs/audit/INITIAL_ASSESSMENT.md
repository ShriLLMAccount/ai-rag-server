# Initial independent assessment (RC2 audit)

Written **before any remediation**. Scope, method and baseline facts for the fresh-context audit of
`ShriLLMAccount/ai-rag-server`. This is a second AI-assisted review (same model family as the
implementation), **not** an independent external audit. Findings are in [FINDINGS.md](FINDINGS.md); fixes
are tracked in [REMEDIATION_TRACKER.md](REMEDIATION_TRACKER.md).

## 1. Baseline verification

| Item | Result |
|---|---|
| Baseline commit | `821916d262f738a23f7910d63c88de94f6ad0756` — verified on `origin/claude/sharp-hypatia-8a9to6`; identical to `refs/pull/1/head` |
| Parent | `783debc` ("Initial commit" = `main`); baseline is a descendant, so the working branch was **fast-forwarded** (no history rewritten) |
| Working branch | `claude/adoring-bardeen-cjsdo1` (mandated by the environment; the preferred name `audit-hardening-rc2` could not be used because pushes are restricted to the assigned branch). Branch point: exactly `821916d` |
| Claimed size | "~22,000 added lines, 142 files". **Measured:** 142 files changed, 21,468 insertions (backend 10.6k LOC Python, tests 3.8k LOC, docs 1.5k lines). Claim is accurate within rounding |
| Claimed tests | "238 passed, CI green". **Reproduced** (below) |
| PR #1 / original branch | Untouched. Nothing merged, no PR opened by this audit |

## 2. Baseline test run (reproduced by this audit)

Environment: cloud dev container, 4 vCPU, 15.7 GiB RAM, Linux 6.18, Python 3.13.18, SQLite 3.53.1, Node
22.23.5, git 2.43.0, Docker Engine 29.9.3 **started locally inside the container** (cgroup v1, runc only; no
gVisor, no rootless). Python dependency versions float (no lockfile): fastapi 0.168.3, starlette 1.11.2,
httpx 0.29.0, pydantic 2.14.4, pypdf 7.4.2, numpy 2.5.5, uvicorn 0.58.0, pytest 9.2.0, ruff 0.17.8.

| Run | Kind | Result |
|---|---|---|
| `ruff check .` | static | clean |
| `pytest -q -ra`, **no Docker daemon** | unit/integration/security/browser | 227 passed, **1 skipped** (the module-level Docker skip hides 11 sandbox tests) |
| `pytest -q -ra`, **Docker daemon + sandbox image built** | + real Docker containers, headless Chromium | **238 passed, 0 skipped**, wall 79 s, peak RSS of the pytest process tree 229 MB |

Collected tests by directory (Docker module excluded from collection when Docker is absent): unit 32,
integration 110 (+11 Docker), security 83, e2e 1, perf 1.

Not run in this session: GitHub Actions (no CI access from here), Python 3.11 container job, `docker compose`
stack, hardened-image build (no Debian mirror access for `apt`; see KNOWN_ISSUES #12).

## 3. Architecture summary (as found)

* FastAPI app on `127.0.0.1:8080` (UI + API, static vanilla-JS frontend) and a **separate** worker API
  listener on `127.0.0.1:8081`. One SQLite file (WAL, `BEGIN IMMEDIATE` write transactions, per-thread
  connections) holds everything; uploads/workspaces/patch-backups are plain files under the data dir.
* Providers: `simulated`, `openai_compatible` (llama.cpp/Ollama/vLLM/OpenRouter/Gemini-compat/OpenAI) and
  `worker_pool` (jobs leased to outbound-connecting notebook workers with fencing lease ids).
* Privacy routing: classifications `public < private < sensitive < local_only`, explicit per-provider
  approval sets, no implicit fallback, `local_only` only on `locality=local`.
* Coding workspace: fd-based `safefs`, hardened archive import, patch proposals with human approval,
  sandboxed execution through a separate **broker** that holds the Docker socket (disabled by default),
  git integration with config sanitising.
* Multi-model review orchestration persisted in SQLite, resumable.

## 4. Trust boundaries examined

1. Browser ↔ UI listener (cookies, CSRF, Origin/Host checks, CSP, markdown rendering).
2. Worker ↔ worker listener (enrollment tokens, per-worker tokens, leases, payload limits).
3. App ↔ providers (endpoint validation, proxy/redirect behaviour, response handling, privacy routing,
   embeddings).
4. App ↔ untrusted file content (uploads, ZIP/TAR import, workspace files written by sandboxed code, backups).
5. App ↔ sandbox broker ↔ Docker (spec validation, mounts, limits, cleanup).
6. App ↔ git (untrusted repositories/config, clone/push URLs, credentials).
7. Model output ↔ app actions (patch extraction, workflow findings, review reports).
8. Deployment: compose, Dockerfile, CI, secrets handling.

## 5. Method

Static reading of the security-relevant ~60 % of the backend (auth, middleware, worker broker/API, sandbox
spec/backends/service, safefs/archives/patches/workspace, gitops, providers/registry/openai adapter/worker
pool, privacy, retrieval service/search/parsers/embeddings, chat core, orchestrator, backup, config, CLI),
followed by **dynamic reproduction** of each candidate with controlled local fixtures (no real providers,
no external network targets, no real cloud-metadata endpoints). Candidates that could not be reproduced are
recorded as rejected or as design limitations rather than dropped silently.

## 6. Preliminary observations (before reproduction)

Strengths worth preserving: fd-relative file API with `O_NOFOLLOW`; consistent owner scoping with a
64-route authorization matrix test; no implicit provider fallback; fencing leases and idempotent sequence
numbers for workers; pre-validated, clamped sandbox specs; hashed tokens; no third-party CI actions.

Areas that looked under-examined by the previous audit (hence the focus of this one): the **indexer's file
reads** (not using `safefs`), **embedding privacy enforcement after configuration changes**, **provider
response bounds**, **git pushurl/TOCTOU against a live sandbox**, **sandbox disk quota**, **backup consistency
under concurrent writes**, **regex behaviour on hostile model output**, **budget accounting under
parallelism**, and deployment least-privilege.

See [FINDINGS.md](FINDINGS.md) for each candidate with its reproduction status.
