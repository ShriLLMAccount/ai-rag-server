# ai-rag-server

> **Experimental — not production-ready.** This project is an experimental,
> AI-assisted development effort. It has been tested only in a development
> container. Physical-hardware deployment and live inference-provider
> integrations have **not** been validated. Do not expose it to the public
> internet or trust it with data you cannot afford to lose or leak.

A lightweight, self-hosted AI development platform that combines:

- **Chat** with persistent conversations, streaming, citations and file attachments.
- **Retrieval-augmented generation (RAG)** over project documents and code
  (SQLite FTS5 keyword search + local vector search, hybrid fusion).
- **A browser-based coding workspace** (file explorer, editor, diff/patch
  approval, isolated test execution, Git).
- **Provider-agnostic inference**: a simulated offline provider,
  OpenAI-compatible servers (llama.cpp, Ollama, vLLM, OpenRouter, Gemini
  compatibility endpoint) and an **outbound-polling worker pool** for
  temporary GPU/TPU notebooks (e.g. Kaggle) or a future local inference box.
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
| Chat, persistence, auth | Implemented, automated tests in dev container |
| Local RAG (FTS5 + hash vectors) | Implemented; hash embeddings are lexical, **not semantic** |
| Worker-pool protocol | Implemented, tested with simulated workers only |
| Kaggle / Colab workers | Scaffolding only — **live use unverified** |
| OpenAI-compatible adapters | Implemented, tested against mocked HTTP only |
| Coding sandbox (Docker) | Experimental, **disabled by default** |
| Physical MacBook deployment | **Not validated** |

The authoritative and current detail lives in
[`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md) and
[`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md).

## Quick start (development)

Requirements: Linux x86-64, Python 3.11+ (3.13 recommended), Git.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
export AIRAG_DATA_DIR=./data
.venv/bin/airag user create --admin admin     # prompts for a password (min 12 chars)
.venv/bin/airag serve                          # UI on http://127.0.0.1:8080
```

There are no default credentials. The UI listener binds to `127.0.0.1` by
default; the worker API binds to `127.0.0.1:8081`.

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for Docker Compose,
Cloudflare Tunnel/Access and Tailscale guidance.

## Documentation

- [Architecture decisions](docs/ARCHITECTURE_DECISIONS.md)
- [Security model](docs/SECURITY_MODEL.md) and [SECURITY.md](SECURITY.md)
- [Provider compatibility](docs/PROVIDER_COMPATIBILITY.md)
- [Project status](docs/PROJECT_STATUS.md) · [Known issues](docs/KNOWN_ISSUES.md)
- [Test results](docs/TEST_RESULTS.md)
- [Hardware validation required](docs/HARDWARE_VALIDATION_REQUIRED.md)
- [Handoff notes for the next agent](docs/HANDOFF.md)

## License

MIT — see [LICENSE](LICENSE). Third-party components are listed in
[`docs/THIRD_PARTY_LICENSES.md`](docs/THIRD_PARTY_LICENSES.md).
