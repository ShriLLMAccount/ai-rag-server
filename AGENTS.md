# Instructions for AI coding agents

This repository is developed with AI assistance under human direction. These rules apply to every agent
working in it. If anything here conflicts with an explicit instruction from the repository owner, ask.

## Start here

1. Read `docs/HANDOFF.md` (current state and next actions), then `docs/PROJECT_STATUS.md` and
   `docs/KNOWN_ISSUES.md`.
2. Read the latest entries of `docs/WORK_LOG.md`.
3. Run the checks below to confirm the tree is green before changing anything.

## Layout

| Path | What |
|---|---|
| `backend/airag/` | Python package: `api/` (FastAPI routes, middleware), `auth/`, `core/` (chat, files, redaction, logging), `db/` (SQLite + migrations), `providers/` (registry, adapters), `privacy/`, `retrieval/`, `workspace/` (safe FS, archives, patches), `sandbox/` (backends, broker), `gitops/`, `orchestration/`, `workers/` (job broker), `ops/` (backups), `cli.py`, `config.py` |
| `frontend/static/` | Vanilla ES modules, no build step |
| `workers/` | Worker client (`common/airag_worker.py`) and generated notebook templates |
| `sandbox/` | Sandbox container image |
| `scripts/` | Notebook generator, secret scanner, git hooks |
| `tests/` | `unit/`, `integration/`, `security/`, `e2e/`, `perf/`, `fixtures/` |
| `configuration/` | Sanitized configuration examples (fictional hosts, everything disabled) |
| `docs/` | Status, security, architecture, deployment, test results, handoff |

## Commands

```bash
.venv/bin/ruff check .
```

```bash
.venv/bin/python -m pytest -q -ra
```

```bash
.venv/bin/python scripts/build_notebooks.py --check
```

```bash
python3 scripts/secret_scan.py --staged
```

## Non-negotiable rules

* **Never commit** real API keys, tokens, passwords, SSH keys, tunnel or VPN credentials, personal
  network details, real hostnames or IP addresses of any deployment, real user conversations, private
  documents, production logs or databases, or private project names. Use `example.invalid` hosts and
  obvious placeholders. Inspect `git diff --cached` and run the secret scanner before every commit.
  Deleting a secret in a later commit does not remove it from history: the secret must be revoked.
* Do not weaken security defaults (loopback binding, no default credentials, sandbox disabled, Host and
  Origin checks, CSRF, explicit approvals, privacy routing) and never disable a protection or a test to
  make a check pass.
* Never route data to a provider not approved for its classification; never add implicit fallback.
* Never execute model output or apply model-generated changes without an explicit human approval step.
  No interactive host terminal.
* Never add keepalive, anti-idle, quota- or session-limit-avoidance code to workers or notebooks, and do
  not automate account creation or CAPTCHA solving. Notebook launch stays manual.
* Do not create paid resources, tunnels, DNS records or public deployments. Do not publish releases,
  open or merge pull requests, or merge into `main` without the owner's approval. Develop on the
  assigned branch.
* CI must not use third-party actions or secrets, and must not use `pull_request_target`.
* Do not include AI model identifiers in commits, code or documentation.

## Honesty in results

* Never claim a test passed unless it ran and passed. Say where it ran (dev container, CI runner,
  real hardware) and what kind it is (unit, simulated, mocked, containerized, browser, live).
* Development-container or CI performance numbers say nothing about the target laptop.
* Do not call the project production-ready or deployed. Internal self-audits are not independent reviews.
* Do not invent findings or make changes just to look busy.

## When you finish a piece of work

Update `docs/WORK_LOG.md` (objective, changes, tests run with results, limitations, next action) and
any affected status documents, then commit with a clear message after inspecting the staged diff.
