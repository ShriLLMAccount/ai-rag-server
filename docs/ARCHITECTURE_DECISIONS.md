# Architecture decisions

Short records of the main decisions, their reasons and their costs. Status of all: **accepted** for
`0.1.0rc1`, open to revision once the platform runs on the target hardware.

## Overview

```
 browser ──HTTPS via SSH/Tailscale/tunnel──▶ 127.0.0.1:8080  UI + user API (FastAPI)
                                                   │
                        ┌──────────────────────────┼─────────────────────────────┐
                        ▼                          ▼                             ▼
              SQLite (WAL, FTS5)          provider registry ──▶ simulated / OpenAI-compatible
              conversations, files,        routing + privacy       (llama.cpp, Ollama, vLLM,
              chunks, vectors, runs,                               OpenRouter, Gemini compat …)
              jobs, audit                         │
                        ▲                         └──▶ worker pool ◀── jobs table
                        │                                               ▲
 sandbox broker ◀─HTTP+token── app        127.0.0.1:8081 worker API ◀───┘ outbound long-poll
 (holds Docker socket) ─▶ locked-down containers          ▲
                                                          └── Kaggle/Colab notebook or local box
```

## ADR-001 — One Python process, two listeners

**Decision:** a single FastAPI application (Python ≥ 3.11) serves the UI and user API on one listener
and the worker API on a second listener (`8080` / `8081`, both loopback by default).
**Why:** smallest footprint on a 4-core / 16 GB machine; one deployable; the worker API can be exposed
(through TLS) without exposing the UI. **Cost:** no horizontal scaling; in-process rate limits.

## ADR-002 — SQLite (WAL) for everything, FTS5 for keyword search, in-process vectors

**Decision:** one SQLite database in WAL mode holds application data, FTS5 indexes and embedding
vectors (float32 blobs). Vector search is a brute-force NumPy dot product over a per-project cache;
keyword and vector results are fused with reciprocal rank fusion (k = 60).
**Why:** no extra services, trivial backups (online backup API), adequate for personal-scale corpora
(the perf test searches 2,250 chunks in milliseconds). **Cost:** brute force grows linearly; very large
corpora would need an ANN index. **Pinecone** was optional in the brief and is not implemented; the
retrieval interfaces keep it possible.

## ADR-003 — Default embeddings are deterministic hash vectors, clearly labelled

**Decision:** the default embedder is feature hashing over words and character trigrams. It is
**lexical, not semantic**, and is marked as simulated wherever it appears. A provider embedder
(`/embeddings` on an OpenAI-compatible server) is available and goes through privacy routing.
**Why:** retrieval works offline, tests are deterministic, and nobody mistakes the default for semantic
search. **Cost:** weaker recall for paraphrases until a real embedding model is configured.

## ADR-004 — The OpenAI-compatible chat API as the common wire format

**Decision:** one adapter covers llama.cpp, Ollama, vLLM, LM Studio, OpenRouter, the Gemini
OpenAI-compatibility endpoint and OpenAI, with presets and per-provider configuration. A simulated
provider exists for tests and demos; a worker-pool provider maps requests to queued jobs.
**Why:** almost every local and hosted server speaks it; one well-tested code path instead of many.
**Cost:** provider-specific features (native tool formats, Gemini-specific options) are not exposed.

## ADR-005 — Workers connect outbound and pull jobs; the server never connects to them

**Decision:** notebooks and inference boxes enroll with a short-lived token, then long-poll for jobs of
their own pool, stream output with sequence numbers under a fenced lease, and heartbeat. Stale leases are
reaped; jobs with no output are re-queued (bounded); jobs with partial output fail.
**Why:** notebooks cannot accept inbound connections without tunnels, and tunnels into notebooks raise
policy questions. Outbound polling needs only HTTPS from the notebook. **Cost:** some polling latency;
the worker API must be reachable from the internet if remote notebooks are used (separate listener, TLS).

## ADR-006 — Explicit privacy classifications; no implicit fallback

**Decision:** four classifications; each provider is approved for an explicit set. `local_only` only on
local providers. Fallbacks must be configured and are re-checked; a failure mid-answer never switches
provider. **Why:** "never silently route confidential data to an unapproved provider". **Cost:** more
configuration and more visible failures, by design.

## ADR-007 — No build step for the frontend; textarea editor instead of Monaco/code-server

**Decision:** vanilla ES modules served as static files, DOM built with `textContent`, strict CSP. The
editor is a textarea with a syntax-highlight overlay. **Why:** Monaco needs a bundler or a large
vendored distribution plus web workers; code-server is a full VS Code server with an integrated
terminal and extension host, which conflicts with "no unrestricted host terminal" and costs hundreds of
megabytes of RAM. **Cost:** a basic editing experience (no IntelliSense, multi-cursor). Swapping in
Monaco later is contained to `frontend/static/js/code.js`.

## ADR-008 — Model output becomes patches that a human approves

**Decision:** the model never writes files. Its proposals become patches with per-file base hashes;
applying requires an explicit approval, re-checks hashes (drift → stale), backs up originals, writes
atomically with rollback, and is audited and revertible. **Why:** explicit approval, drift detection,
atomic apply, recovery and audit were all required. **Cost:** an extra click per change.

## ADR-009 — Execution through a separate sandbox broker, disabled by default

**Decision:** the web app has no Docker access. A small broker process holds the Docker socket, accepts
bearer-authenticated requests and starts locked-down containers (no network, read-only rootfs, no
capabilities, uid 1000, limits). **Why:** the socket is root-equivalent; keeping it out of the
internet-facing process limits the blast radius. **Cost:** an extra service; containers are still not a
perfect boundary (rootless Docker or gVisor recommended).

## ADR-010 — Hardened git, nothing merges automatically

**Decision:** git runs with system/global config disabled and dangerous repository options overridden,
hooks off, https-only clones from allowlisted hosts, protected branches never pushed, and pull requests
only as drafts the user opens. **Why:** cloned repositories are untrusted; merging needs the owner.

## ADR-011 — Orchestration as a persisted state machine with hard budgets

**Decision:** review runs are sequences of persisted steps (independent reviews → cross-review →
synthesis) with limits on model requests, tokens, runtime and attempts; every step result is stored
before the next starts, so runs survive restarts and can be cancelled or resumed. **Why:** bounded cost,
no open-ended agent loops, auditable handoff. **Cost:** less flexible than a free-form agent.

## ADR-012 — Backups as a verified tar archive

**Decision:** SQLite online backup API copy + uploads/patch backups/workspaces in a tar.gz with a
manifest of sizes and SHA-256; restore verifies everything first, stages inside the target and keeps the
previous state as `pre-restore-*`. **Why:** consistent while running; restore is safe to retry.

## ADR-013 — CI without third-party actions

**Decision:** the workflow checks out with plain git and installs tools itself; base images are pinned by
digest, Node test dependencies by lockfile. **Why:** pinning third-party actions to verified SHAs was
required; using none removes that supply-chain surface entirely. **Cost:** more shell in the workflow; no
caching actions.

## ADR-014 — Host header allowlist on the UI listener

**Decision:** answer only to loopback names, the host of `public_base_url` and configured
`allowed_hosts`. **Why:** a loopback bind does not stop DNS rebinding from a malicious web page.
**Cost:** names used through a proxy or tailnet must be configured.

## ADR-015 — Notebook launch stays manual

**Decision:** notebook templates are run by a person; no automation of account creation, launching,
CAPTCHA, keepalive or quota handling. Workers exit when the notebook stops. **Why:** provider terms and
the brief both rule out circumventing session or quota limits.

## ADR-008 (RC2): git and sandbox executions are mutually exclusive when `.git` is not protected

**Context.** The sandbox mounts `.git` read-only only if it exists when the container starts. Otherwise sandboxed code can
create `.git/config` and swap it between our verification and git reading it; a `filter.*.clean` command then runs in the
application (reproduced in under 0.1 s). **Decision.** While such an execution runs, git operations on that project (and
`git init/clone`) answer 409, executions are refused while `init/clone` runs, and git always gets explicit
`--git-dir/--work-tree`. **Alternatives considered.** A private git directory outside the workspace (stronger, larger
change to the sandbox mount and backups); a per-project lock around every git call (does not stop the sandbox);
neutralising filter drivers via `--attr-source` (attributes also come from `.git/info/attributes`). **Consequence.**
Git is briefly unavailable in one situation (KNOWN_ISSUES 23).

## ADR-009 (RC2): file access under a workspace always goes through `safefs`

The indexer was the one component that read workspace files by absolute path (symlink swaps followed). All reads, walks
and create-only writes now use fd-relative traversal. New code that touches workspace paths must do the same.

## ADR-010 (RC2): provider approvals are evaluated at use time

Anything that can send project text to a provider (chat, reviews, embeddings) must ask the registry about the *current*
configuration; no approval, provider object or classification list is cached across requests.


## ADR-011 (RC3): native Gemini and Ollama adapters on the hardened HTTP base

**Context.** The OpenAI-compatible layers of Gemini and Ollama hide what matters: Ollama's `/v1` cannot set `num_ctx` (long
RAG prompts are silently truncated); Gemini's compatibility endpoint lacks system instructions, token limits, usage detail
and `RetryInfo`. **Decision.** Add `gemini` and `ollama` provider kinds as subclasses of the OpenAI-compatible adapter, so URL
validation, no-redirect, size bounds, proxy rules and credential-header refusal are inherited rather than re-implemented.
**Consequences.** Two more code paths whose wire shapes come from documentation, not captures; mitigated by loopback fakes,
fixtures labelled by provenance, staged diagnostics and opt-in live tests. `tools`/structured output stay unimplemented and
are never advertised (the capability report is authoritative).

## ADR-012 (RC3): embedding identity is part of the vector key; partial indexes are never searched

**Decision.** Vectors are stored under `emb:<provider>:<model>:<fingerprint of the profile>`; each document records the key it
was embedded with (or `skip:<key>` when the embedder is not approved for its classification). The index names a new embedder
only when every document is accounted for, so an interrupted re-embedding resumes per document and a half-built index is never
mixed into results. **Rejected:** a second index per model (disk and complexity), and silently using partial vectors (hides
missing documents in RRF).

## ADR-013 (RC3): manual batch jobs instead of (unverified) persistent notebook connectivity

**Context.** Whether Kaggle/Colab permit a notebook to poll an external server is unverified and could not be checked.
**Decision.** Default notebooks to `MODE = "batch"`: a job file produced through the normal provider/privacy pipeline
(`batch_export` provider), one bounded run in a session the operator starts, a result file imported once. Worker mode remains,
behind an explicit terms flag. **Consequences.** The result cannot be authenticated (a notebook holds no secret): it is
treated as untrusted model output. Latency is human-in-the-loop by design.
**RC8:** the rules were read on 2026-12-29. Colab forbids "running distributed computing workers" in sessions free of charge, and no rule of Kaggle that
permits a worker was found ([rc8/COLAB.md](rc8/COLAB.md), [rc8/KAGGLE_GPU.md](rc8/KAGGLE_GPU.md)). The decision stands.

## ADR-014 (RC4): the application decides what a grounded answer says; the model only drafts

**Context.** Told to answer only from numbered sources and to cite them, small models invent values, cite the wrong number or
repeat the prompt. An interface that lists retrieved sources next to such an answer makes it look supported. **Decision.** In
strict mode the draft stays on the server. Ordinary code compares each statement with the passages, places the citations
itself and shows only what is confirmed, otherwise the reason. Assisted mode uses the same check only to mark the text.
**Rejected:** a second model as judge (doubles latency on the target machine, no more reliable at that size); regenerating
until a check passes (unbounded cost, and rewards answers that happen to pass); similarity scores shown as confidence (not
calibrated). **Consequences.** Verdicts are explainable and repeatable, but literal: correct answers in very different words are
withheld. Limits: `rc4/KNOWN_LIMITATIONS.md`.

## ADR-015 (RC4): evidence is stored with the answer

**Context.** Documents change after an answer was given; a chunk id from RC3 pointed nowhere after a re-index.
**Decision.** A message keeps the excerpt as the model saw it, the document's id and content hash, and the full report of the
check. The state of a cited document (current, moved, changed, deleted) is worked out when a conversation is opened.
**Consequences.** Messages take a few kilobytes more, and deleting a document does not delete excerpts in old answers; delete
the conversation as well if that matters.

## ADR-016 (RC5): a coding agent is a state machine in the application, not a loop around a model

**Context.** The usual design lets a model call tools until it says that it is done. With small models that means endless loops, and with any model the
history lives in a conversation that a restart or a small context window destroys. **Decision.** A run is a row in SQLite. Ordinary code decides what
happens next, asks a model one bounded question at a time, and builds every request from stored facts. **Rejected:** agent frameworks (large
dependencies, their own process and permission models); keeping the conversation as the state. **Consequences.** A run survives restarts, can continue with
another model, and works with context windows of 4,000 tokens. It is less free: the model cannot invent a way of working that the
states do not offer. Details: [rc5/ARCHITECTURE.md](rc5/ARCHITECTURE.md).

## ADR-017 (RC5): an agent works in hidden copies of the project; its result is one ordinary patch

**Decision.** Two scratch projects for each run: one that only `PatchService` writes, and one that is made again for each execution. The user's project
changes once, at the end, through a normal patch with drift detection, backup and revert. **Rejected:** working in the project itself (code under test
could change what is offered as the result, and the user could not go on working), `git worktree` (needs a repository, runs git on
untrusted content). **Consequences.** Two copies on disk while a run is unfinished, and one copying for each test run.

## ADR-018 (RC5): approvals are for one thing, and "passed" is decided by the application

**Decision.** A decision stores a digest of what was shown and is valid once. One click may cover a change together with one run of a named command on it, but
nothing standing. Whether tests passed is read from the execution (exit code, counts, comparison with the run before), never from the model's words.
**Rejected:** an "approve everything" mode, also as an option, because it would be used on projects where it does harm; a model as judge of its own
result. **Consequences.** More clicks. A person can still accept bad code; the application only makes sure that they saw it.
