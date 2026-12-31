# ai-rag-server

> **Experimental release candidate (0.1.0rc9, conversations, development workspace, costs and evaluation) — development-environment
> validated; small real local models (llama.cpp, Ollama) have worked through the whole application,
> but no external provider, no GPU/TPU/Kaggle/Colab session and no physical deployment has been
> validated, and no independent review has taken place.** This is an AI-assisted development effort.
> Do not expose it to the public internet or trust it with data you cannot afford to lose or leak.
> Status and evidence: [docs/rc9/RC9_READINESS_REPORT.md](docs/rc9/RC9_READINESS_REPORT.md).

A lightweight, self-hosted AI development platform that combines:

- **Chat** with persistent conversations, streaming, citations, attachments, search, versions of questions and answers, and a memory
  for each project that you fill and see; every answer says what it is based on.
- **Retrieval-augmented generation (RAG)** over project documents and code
  (SQLite FTS5 keyword search + local vector search, hybrid fusion), with three answer modes:
  *general*, *assisted* (the default: every statement is marked as confirmed or not) and *strict* (only what the
  documents confirm is shown; with small models that also hides many right answers, see the
  [measurements](docs/rc4/EVALUATION_RESULTS.md)).
- **A browser-based coding workspace** (file explorer, editor, find and replace, comparison side by side, approval of
  changes file by file, isolated test execution, Git): [guide](docs/rc9/DEVELOPMENT_WORKSPACE.md).
- **Specifications with milestones** over several runs, and one page with everything that runs or waits for you: [guide](docs/rc9/SPECIFICATIONS_AND_TASKS.md).
- **Costs and connections under control**: nothing in the cloud is asked before you decided whether it may cost money, *unknown* is never
  shown as zero, and one switch cuts every connection to the outside: [what holds and what cannot be guaranteed](docs/rc9/COST_CONTROLS.md).
- **Evaluation** of the application (deterministic, without a model) and of your own models: [guide](docs/rc9/EVALUATION_FRAMEWORK.md).
- **A coding agent** that lists every single point of a task or an imported specification, has tests written from
  those points *before* the change, and says for each point what shows that it is met. You decide about the plan, the
  tests, every change, every command and the result; it works in a copy and survives restarts. Works with small local
  models, whose limits are [measured](docs/rc6/CODING_EVALUATION.md). See the [guide](docs/rc6/USER_GUIDE.md).
- **Provider-agnostic inference**: local servers (llama.cpp, Ollama, vLLM, …), Google AI Studio, OpenRouter with free
  models only, Groq and Cloudflare (tested with imitations only), notebooks by jobs that you carry by hand, an outbound-polling worker pool, and a simulated provider for
  trying things out. Set up, tested and changed in the browser, without losing a conversation: [guide](docs/rc8/PROVIDER_SETUP_GUIDE.md).
  The page always says what is proven for a provider and what leaves your computer.
- **Privacy-aware routing**: data classifications (`public`, `private`,
  `sensitive`, `local_only`) decide which providers may receive which data.
- **Multi-model review orchestration** with independent reviewers,
  cross-review, synthesis, budgets, checkpoints and agent handoff records.

It is designed for modest hardware (e.g. a 4-core / 16 GB laptop running
Debian) and does **not** need a local GPU: heavy inference runs on external
or separate machines.

## AI-assisted development notice

This repository is developed with substantial assistance from AI coding
agents under human direction, using a dedicated account to separate
AI-generated work. All code should be independently reviewed before use.
See [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md) for what has and has
not been verified.

## Status at a glance

| Area | Status |
| --- | --- |
| Chat, workspace, documents, reviews, tasks, browser UI | Implemented; automated tests, and 20 journeys through the real application in a headless browser ([report](docs/rc9/ACCEPTANCE_TEST_REPORT.md)) |
| Costs, budgets, offline mode | Implemented; tested with imitations of providers, **never with a real account** ([what holds](docs/rc9/COST_CONTROLS.md)) |
| Evaluation | Implemented; 29 deterministic scenarios; two small real models measured ([results](docs/rc9/EVALUATION_RESULTS.md)) |
| Research on the web | Off by default; excerpts by hand work; search services tested with imitations only ([details](docs/rc9/WEB_RESEARCH.md)) |
| Local RAG (FTS5 + hash vectors) | Implemented; hash embeddings are lexical, **not semantic**; an embedding model is optional |
| Checked answers (assisted, strict) | Implemented; measured with small real local models on synthetic documents ([results](docs/rc4/EVALUATION_RESULTS.md)) |
| Coding agent (requirements, tests from the task, change, evidence, correction, review) | Implemented; measured with real local models on invented tasks ([results](docs/rc6/CODING_EVALUATION.md)); needs the sandbox to test |
| Worker-pool protocol | Implemented; tested with the real worker client and a fake inference server |
| Kaggle / Colab notebooks | Jobs by hand; the Colab notebook ran on a computer without a GPU; **never run on Kaggle, Colab, a GPU or a TPU** |
| llama.cpp and Ollama | Implemented; run with real small models: chat, embeddings, stops, crashes ([results](docs/rc8/LOCAL_INFERENCE.md)) |
| Gemini, OpenRouter (free only), Groq, Cloudflare, vLLM and others | Implemented; compared with the vendors' documentation (Gemini, OpenRouter), prepared servers only, **never tried with a key** ([RC8](docs/rc8/PROVIDER_COMPATIBILITY.md), [new ones](docs/rc9/PROVIDER_COMPATIBILITY.md)) |
| Coding sandbox (Docker via broker) | Experimental, **disabled by default**; isolation tests pass in containers |
| Backup, restore, move to another machine, upgrade and return | Implemented; tested with containers as machines, on x86-64 and ARM64 runners ([report](docs/rc7/MIGRATION_TEST_REPORT.md)) |
| CI | Lint, tests (Python 3.11/3.12), Docker, browser, image, installation and move on x86-64 and ARM64, secret + dependency scans |
| Physical MacBook deployment | **Not validated** |

The authoritative and current detail lives in
[`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md) and
[`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md).

## Quick start (Docker Compose)

```bash
./airagctl preflight          # what this machine lacks; changes nothing
./airagctl init               # writes .env for this machine; if it prints a "sudo install -d ..." line, run that: it makes the data directory
./airagctl build
./airagctl create-admin <name>
./airagctl start              # UI on http://127.0.0.1:8080, reachable from this machine only
```

The same script makes and restores backups, upgrades and returns: [deployment guide](docs/rc7/DEPLOYMENT_GUIDE.md),
[backup and recovery](docs/rc7/BACKUP_AND_RECOVERY.md), [runbook](docs/rc7/OPERATIONAL_RUNBOOK.md). Then connect a model: [setup guide](docs/rc8/PROVIDER_SETUP_GUIDE.md).

## Quick start (development)

Requirements: Linux on x86-64 or ARM64 ([what was tested](docs/rc7/HARDWARE_COMPATIBILITY.md)), Python 3.11+ (3.12/3.13 tested), Git.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
export AIRAG_DATA_DIR=./data
.venv/bin/airag user create --admin admin     # prompts for a password (min 12 chars)
.venv/bin/airag serve                          # UI on http://127.0.0.1:8080
```

There are no default credentials. The UI listener binds to `127.0.0.1` by
default; the worker API binds to `127.0.0.1:8081`.

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for Docker Compose, systemd,
backups and remote-access guidance (SSH, Tailscale, Cloudflare Tunnel + Access).
Run the checks with `.venv/bin/ruff check .` and `.venv/bin/python -m pytest -q`;
see [CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation

- [Readiness report](docs/rc9/RC9_READINESS_REPORT.md) — what is implemented, tested, simulated and unverified · [Known limitations](docs/rc9/KNOWN_LIMITATIONS.md) · [Features](docs/rc9/FEATURE_MATRIX.md)
- [Show it to somebody](docs/rc9/DEMONSTRATION_GUIDE.md), without a model · [Checklist for the owner](docs/rc9/OWNER_TEST_CHECKLIST.md)
- [Memory of a project](docs/rc9/PROJECT_MEMORY.md) · [Reviews by several models](docs/rc9/MULTI_MODEL_REVIEW.md) · [Who is asked](docs/rc9/PROVIDER_ROUTING.md) · [Embeddings and order](docs/rc9/EMBEDDING_AND_RERANKING.md) · [Research on the web](docs/rc9/WEB_RESEARCH.md)
- [Set up a provider](docs/rc8/PROVIDER_SETUP_GUIDE.md) · [Local models](docs/rc8/LOCAL_INFERENCE.md) · [Notebooks by hand](docs/rc8/BATCH_WORKFLOW.md) · [Embeddings](docs/rc8/EMBEDDING_COMPATIBILITY.md) · [Which hardware](docs/rc8/HARDWARE_REQUIREMENTS.md)
- [Installation](docs/rc7/DEPLOYMENT_GUIDE.md) · [Backup and recovery](docs/rc7/BACKUP_AND_RECOVERY.md) · [Upgrade and rollback](docs/rc7/UPGRADE_AND_ROLLBACK.md) · [Runbook](docs/rc7/OPERATIONAL_RUNBOOK.md) · [Hardware](docs/rc7/HARDWARE_COMPATIBILITY.md)
- [Working with the coding agent](docs/rc6/USER_GUIDE.md) · [from a task to evidence](docs/rc6/ARCHITECTURE.md) · [the agent itself](docs/rc5/ARCHITECTURE.md) · [approvals and limits](docs/rc5/APPROVAL_MODEL.md)
- [Remote access and exposure](docs/DEPLOYMENT.md)
- [Architecture decisions](docs/ARCHITECTURE_DECISIONS.md)
- [Security model](docs/SECURITY_MODEL.md) and [SECURITY.md](SECURITY.md)
- [Provider compatibility](docs/rc8/PROVIDER_COMPATIBILITY.md) and [general rules](docs/PROVIDER_COMPATIBILITY.md)
- [Project status](docs/PROJECT_STATUS.md) · [Known issues](docs/KNOWN_ISSUES.md)
- [Test results](docs/TEST_RESULTS.md)
- [Hardware validation required](docs/HARDWARE_VALIDATION_REQUIRED.md)
- [Handoff notes for the next agent](docs/HANDOFF.md) · [Work log](docs/WORK_LOG.md)
- [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Agent instructions](AGENTS.md)

## License

MIT — see [LICENSE](LICENSE). Third-party components are listed in
[`docs/THIRD_PARTY_LICENSES.md`](docs/THIRD_PARTY_LICENSES.md).
