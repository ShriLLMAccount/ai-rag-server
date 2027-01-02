# Project status

**Status: Experimental release candidate with a coding agent — small real local models (llama.cpp, Ollama) and real embedding
models have run through the application and were measured; no external provider, accelerator session or physical deployment
has been validated; no independent review.**

Version `0.1.0rc9` (built on `0.1.0rc8`, commit `a2778e1`; before that `0.1.0rc7`, commit `7f52600`; before that `0.1.0rc6`, `8ec0a6c`; `0.1.0rc5`, `fc962ef`; `0.1.0rc4`, `fc3209a`, `0.1.0rc3`, `ca37008`, `0.1.0rc2`, `ab501f8`, and `0.1.0rc1`, `821916d`;
see [rc9/RC9_READINESS_REPORT.md](rc9/RC9_READINESS_REPORT.md), [rc8/RC8_READINESS_REPORT.md](rc8/RC8_READINESS_REPORT.md), [rc7/RC7_READINESS_REPORT.md](rc7/RC7_READINESS_REPORT.md), [rc6/RC6_READINESS_REPORT.md](rc6/RC6_READINESS_REPORT.md), [rc5/RC5_READINESS_REPORT.md](rc5/RC5_READINESS_REPORT.md), [rc4/RC4_READINESS_REPORT.md](rc4/RC4_READINESS_REPORT.md), [rc3/RC3_READINESS_REPORT.md](rc3/RC3_READINESS_REPORT.md) and
[audit/RC2_READINESS_REPORT.md](audit/RC2_READINESS_REPORT.md)). Not production-ready. Built with substantial AI assistance; nothing here has had an
independent (external) security review. See [KNOWN_ISSUES.md](KNOWN_ISSUES.md) before using it.

## How to read the evidence columns

| Term | Meaning |
|---|---|
| **Unit / integration** | Automated pytest run in-process (FastAPI test client) or against loopback HTTP servers. |
| **Simulated** | Exercised only with the simulated provider, simulated (hash) embeddings, fake workers or a fake OpenAI-compatible server. Says nothing about real model quality or real services. |
| **Containerized** | Real Docker containers in the development container or on a GitHub-hosted runner. |
| **Browser** | Headless Chromium driving the real UI (Playwright), simulated provider. |
| **Live-unverified** | Code exists; never run against the real external service or hardware. |
| **Hardware-dependent** | Behaviour or performance depends on the target laptop or a GPU/TPU and must be measured there ([HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md)). |

Every "tested" claim below refers to runs recorded in [TEST_RESULTS.md](TEST_RESULTS.md).

## Feature matrix

| Area | Implemented | Evidence | Not verified |
|---|---|---|---|
| **RC9 in detail**, feature by feature against RC8 | see [rc9/FEATURE_MATRIX.md](rc9/FEATURE_MATRIX.md) | [rc9/ACCEPTANCE_TEST_REPORT.md](rc9/ACCEPTANCE_TEST_REPORT.md) | [rc9/KNOWN_LIMITATIONS.md](rc9/KNOWN_LIMITATIONS.md) |
| Record of every request that can cost something, `free_only`, budgets, offline and own-network mode | Yes (RC9) | Integration with prepared servers; compared with OpenRouter's public interface description | A real account. **No guarantee that nothing costs money**: [rc9/COST_CONTROLS.md](rc9/COST_CONTROLS.md) |
| Backup, restore, undoing, upgrade and return: the stricter rule holds, what was used counts on, a check says what is missing or damaged, a trial restore | Yes (RC7, RC10D.2B) | Integration, processes ended before every step, drills A to L with the real commands ([rc10d2b/DRILLS.md](rc10d2b/DRILLS.md)), containers | A real loss of power, the target laptop, encryption tools with an operator |
| Full and failing storage: one state or the other, the truth about what happened, going on after room was made | Yes (RC10D.2C) | Integration, file systems that are really full, processes ended at every step of a patch, drills A to O ([rc10d2c/DRILLS.md](rc10d2c/DRILLS.md)) | A loss of power, a broken disk, a real quota, network disks, the target laptop |
| Passwords after a recovery, accounts on the host, rights that end at once, the right to push, several people and tabs | Yes (RC10D.3A) | Integration, browser, processes ended at every step of a restore, drill M ([rc10d3a/TEST_RESULTS.md](rc10d3a/TEST_RESULTS.md)) | A push to a real host, real workers, browsers other than Chromium |
| Conversations with earlier versions, search, memory of the project, what an answer is based on; workspace with comparison, partial acceptance, history | Yes (RC9) | Integration, browser | — |
| Web research: excerpts by hand, or questions approved word for word to a search service; no opening of pages | Yes (RC9), **disabled by default** | Integration with a prepared server, browser | No search service was ever asked |
| Evaluation of the application (29 fixed situations) and of models (six sets), comparison, export, page and command | Yes (RC9) | Integration, browser; **two small real local models** ([rc9/EVALUATION_RESULTS.md](rc9/EVALUATION_RESULTS.md)) | Larger models |
| Groq, Cloudflare Workers AI | Presets (RC9) | **Simulated only** | Live-unverified |
| Reranking | Experimental, off (RC9) | Unit/integration; real small models measured: small gain | Real documents |
| Accounts, sessions, CSRF, Origin + Host checks, rate limits, security headers | Yes | Unit/integration (security suite), browser | External penetration test |
| Conversations: create/rename/delete/export, threads per project, system instructions | Yes | Integration, browser | — |
| Streaming (SSE), cancellation, resume after reconnect, interrupted-response recovery | Yes | Integration, browser (simulated) | Real provider streams |
| Markdown + code highlighting (no `innerHTML`), citations, attachments | Yes | Browser (incl. XSS probe) | — |
| Provider availability indicators, structured errors, explicit fallback | Yes | Integration (simulated + fake HTTP) | Real providers |
| RAG ingestion: text, Markdown, code, PDF (pypdf), repository indexing with symbols | Yes | Unit/integration | Large real-world corpora |
| Answer modes (general, assisted, strict), claim check, evidence panel, conflicts, state of cited documents | Yes (RC4) | Unit/integration, browser, **real local models** ([rc4/EVALUATION_RESULTS.md](rc4/EVALUATION_RESULTS.md)) | Larger models, other languages, real documents |
| Keyword (SQLite FTS5), vector, hybrid (RRF) retrieval; incremental re-index; deletion; project isolation | Yes | Unit/integration, perf (dev container) | Semantic quality (see next row) |
| Embeddings | Hash embeddings (lexical, **not semantic**, default); optional provider embeddings (OpenAI-compatible, Ollama, Gemini) with an embedding profile (model, revision, dimensions, prefixes) so incompatible vectors are never compared; resumable re-embedding | Hash: unit/integration. Provider: integration + loopback; **real model (nomic-embed-text-v1.5): evaluated, single model, tiny synthetic corpora** ([rc3/SEMANTIC_RETRIEVAL_EVALUATION.md](rc3/SEMANTIC_RETRIEVAL_EVALUATION.md)) | Large repositories, other models, the target laptop |
| Secret redaction before indexing and logging | Yes | Unit/integration | — |
| Pinecone | **Not implemented** (optional in the brief; SQLite is the base) | — | — |
| Coding workspace: tree, editor (textarea + highlight overlay), upload, ZIP import/export | Yes | Integration, security (traversal, symlinks, bombs), browser | Monaco/code-server (not used; see ADR-007) |
| Patches: proposal from AI output, diff preview, explicit approval, drift detection, atomic apply, revert, crash recovery, audit | Yes | Integration, browser | — |
| Requirements of a task as stored points; tests written from them before the change and run without it; evidence per point, bound to exact files; completion levels | Yes (RC6) | Unit/integration (faults, restarts, stale evidence), browser, **real local models** ([rc6/CODING_EVALUATION.md](rc6/CODING_EVALUATION.md)) | Real projects, larger models, languages other than Python |
| Strategies quick, standard, thorough; diagnosis of failures; taking back a worse correction | Yes (RC6) | Unit/integration, browser, real local models | That more effort gives better programs: with one real model on 17 tasks it did not, measurably |
| Coding agent: stored state machine, plan, bounded requests, change, tests, correction, pause and resume, approvals bound to the content | Yes (RC5) | Unit/integration (faults, restarts, races), browser, containerized, **real local models** ([rc5/CODING_EVALUATION.md](rc5/CODING_EVALUATION.md)) | Larger models, real projects, external providers |
| Repository map, specification import, context within a limit, project memory, roles, review of a change | Yes (RC5) | Unit/integration, browser; file selection measured on synthetic tasks and one real library | Quality of reviews; large repositories of other languages |
| Sandboxed execution (Docker via separate broker), approval for model-originated commands | Yes, **disabled by default** | Containerized (isolation checks as root and non-root), compose stack | Debian 13 host; rootless Docker; gVisor |
| Terminal | Command runner in the sandbox only. **No interactive or host terminal** (by design) | Containerized | — |
| Git: init/clone (https allowlist)/branch/commit/diff/push guards/PR draft | Yes | Integration, security (hostile repo config, hooks) | Real GitHub push (never performed) |
| Provider registry: discovery, health, capabilities, concurrency, timeouts, bounded retries, usage/quota | Yes | Integration (simulated, fake HTTP, mocked transport) | Real providers |
| OpenAI-compatible adapter (llama.cpp, Ollama `/v1`, vLLM, LM Studio, OpenRouter, Gemini compatibility, OpenAI) | Yes | Mocked + loopback; **llama.cpp: real server + real models** (RC3, RC8) | Live-unverified for every server except llama.cpp and Ollama |
| Native Gemini and Ollama adapters; capability report; `Retry-After`; staged diagnostics (UI, API, CLI, operator script) | Yes (RC3, RC8) | Fixtures (documentation-derived) + loopback fakes + tests; **Ollama: real server + real models** (RC8); compared with Google's documentation | Gemini **never asked** (no key) |
| Providers in the browser: set up, test, state of each level of proof, change without losing a conversation; embedding model chosen and exchanged there, consent before text of a project leaves the computer | Yes (RC8) | Integration, browser (desktop, two phone sizes) | Screen readers |
| `free_only`: price list before every request, stop after a reported cost, no paid fallback | Yes (RC8) | Mocked; rules compared with OpenRouter's documentation and its real list of models | No model there was **ever asked** (no key) |
| `airag try`: ten questions about an invented project through the whole application, with a report | Yes (RC8) | Integration; **real local models** ([rc8/LOCAL_INFERENCE.md](rc8/LOCAL_INFERENCE.md)) | Larger models |
| Manual batch jobs (`batch_export` provider, job/result files, import-once, preview, cancel) | Yes (RC3, RC8) | Real app + real notebook script + fake server; **the same with a real local model** (RC8) | Never run in a notebook |
| Privacy classifications (`public`, `private`, `sensitive`, `local_only`) and routing policies | Yes | Unit/integration | — |
| Distributed worker protocol (enrollment, leases, fencing, idempotent appends, reaping, revocation) | Yes | Integration, loopback E2E with real worker client + fake inference server | Real notebooks over the internet |
| Kaggle GPU / Kaggle TPU / Colab notebooks | Hardware detection, memory pre-flight, one pinned model, smoke test, bounded run; `MODE = "batch"` default (RC3) | Hardware-independent cells **executed** with simulated hardware; KV formula verified against a real llama.cpp run; **whole Colab notebook run on a computer without a GPU** (RC8) | **Never run on Kaggle or Colab**; no GPU/TPU; TPU notebook experimental |
| Local inference box (future laptop) | Configuration only | Example config validated | Hardware-dependent |
| Multi-model review orchestration (roles, independent reviews, cross-review, synthesis, budgets, checkpoints, cancel/resume, handoff records, reports) | Yes | Integration (simulated providers) | Review quality with real models |
| Backups of one point in time, verify, restore that survives a kill, hold after a restore, retention | Yes (RC7) | Unit/integration (kills, full disk, damaged and foreign archives), containerized drill over three machines ([rc7/MIGRATION_TEST_REPORT.md](rc7/MIGRATION_TEST_REPORT.md)) | Target host, power cut |
| Upgrade on a copy, automatic return, rollback | Yes (RC7) | Containerized with data that RC5 and RC6 wrote | Target host |
| `airagctl`: installation, operation, diagnostics | Yes (RC7) | Unit (stub), containerized, GitHub x86-64 and ARM64 runners | Target host |
| Admin monitoring (machine, storage, backups, attention, upgrade readiness), audit log, structured JSON logs | Yes (extended in RC7) | Integration, browser (desktop, phone, light, dark) | — |
| Docker image, compose stack (hardened), systemd guidance | Yes | Containerized (dev container and GitHub runner) | Debian 13 host |
| CI: lint, tests (3.11, 3.12), browser E2E, image smoke test, secret + dependency scanning | Yes | GitHub Actions run on the development branch | — |

## Resource budget (target: 4-core / 16 GB laptop, no GPU)

The compose file caps the core application at 6 GB RAM / 3 CPUs and the sandbox broker at 512 MB. Each
sandbox container defaults to 2 GB RAM / 2 CPUs / 256 PIDs / 120 s, with configured ceilings of
6 GB / 3 CPUs / 30 min, and one sandbox runs at a time (`sandbox.max_concurrent = 1`). In the development container a 300-file project
indexed in ~1.7 s and the test process peaked at ~110 MB RSS. **These are not measurements of the
target laptop.**

## Outstanding decisions for the owner

1. Merge into `main` (not done; requires approval).
2. Whether to enable Dependabot security updates and version-update PRs (repository setting and a
   `.github/dependabot.yml`; both open pull requests automatically).
3. Whether to make the repository's code-scanning (CodeQL) available; it would add a GitHub-owned action.
4. Which inference providers to approve for which classifications, after reading each provider's
   current terms (see [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md)).
5. Whether to enable the sandbox on the server, and with which isolation (rootless Docker or gVisor
   recommended over plain Docker).
6. Remote-access method (SSH forwarding, Tailscale, or Cloudflare Tunnel + Access).

## Independent review status

Only an **internal self-audit** by the same AI-assisted process that wrote the code has been done
(see [WORK_LOG.md](WORK_LOG.md), Task 7). No independent human or external security review has taken
place.
