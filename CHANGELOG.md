# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow semantic versioning.

## [Unreleased] — 0.1.0rc1

Experimental release candidate — development-environment tested, physical deployment and live-provider
validation pending. Not published as a release.

### Added
- Chat with persistent conversations, project threads, rename/delete/export, streaming with
  cancellation and resume, markdown and code highlighting, attachments (text, PDF, code, images for
  vision-capable providers), citations, system instructions, provider availability indicators.
- Retrieval: ingestion of text, Markdown, code and PDF; repository indexing with code symbols;
  configurable chunking; SQLite FTS5 keyword search, vector search and hybrid fusion; incremental
  re-indexing and deletion; per-project isolation; secret redaction before indexing. Deterministic hash
  embeddings (not semantic) by default, provider embeddings optional.
- Browser coding workspace: file tree, editor, upload, ZIP import/export, assistant panel, patch
  proposals with diff preview, approval, drift detection, atomic apply, revert and audit; sandboxed
  command runner (disabled by default) through a separate sandbox broker; git integration with
  hardening and push guards; per-project search.
- Provider-agnostic inference: simulated provider, OpenAI-compatible adapter (llama.cpp, Ollama, vLLM,
  OpenRouter, Gemini compatibility endpoint, OpenAI), worker pools; discovery, health, capabilities,
  concurrency limits, timeouts, bounded retries, usage and daily limits, circuit breaker, explicit
  fallback.
- Privacy classifications (`public`, `private`, `sensitive`, `local_only`) and routing policies with no
  implicit fallback.
- Distributed workers: enrollment tokens, outbound long-polling, leases with fencing, idempotent
  streaming, reaping, revocation; standalone worker client; Kaggle GPU, Kaggle TPU and Colab notebook
  templates (unverified) and local inference box configuration.
- Multi-model review orchestration: roles, independent reviews, cross-review, synthesis, findings,
  reports, budgets, checkpoints, cancel/resume, handoff records.
- Operations: WAL-consistent backups with verify and restore, admin monitoring, audit log, structured
  JSON logs with redaction, CLI, Dockerfile, hardened compose file, systemd guidance.
- Security: sessions, CSRF and Origin checks, Host allowlist (DNS-rebinding protection), rate limits,
  security headers and CSP, request-size limits, workspace and archive attack protections.
- CI without third-party actions: lint, tests on Python 3.11 and 3.12, Docker sandbox tests, browser
  E2E, image smoke test, secret scanning (tree and history), pip-audit and npm audit.
- Documentation set under `docs/`, notebook generator, secret scanner and opt-in pre-commit hook.

### Fixed during development (with regression tests)
- Sandbox broker rejected every request (FastAPI annotation resolution).
- In-place restore failed on read-only parents; backup verification used the small system temp dir.
- Provider health probes were callable by non-admin users.
- The UI listener accepted any `Host` header (DNS rebinding).
- Several UI issues found by the browser walkthrough (stale views after navigation, error formatting).
