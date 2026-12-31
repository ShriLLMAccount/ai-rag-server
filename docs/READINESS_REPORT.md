# Readiness report — 0.1.0rc1

> **Historical.** This is the original implementation's report (commit `821916d`). The hardened release candidate is
> described in [audit/RC2_READINESS_REPORT.md](audit/RC2_READINESS_REPORT.md); where they differ, that one is newer. The present version: [rc9/RC9_READINESS_REPORT.md](rc9/RC9_READINESS_REPORT.md).

**Status: Experimental release candidate — development-environment tested, physical deployment and
live-provider validation pending.**

Date: 2026-12-21. Branch: `claude/sharp-hypatia-8a9to6`. This is not a production-readiness statement;
the platform has not been deployed on any physical machine.

## 1. Implemented

All functional areas of the brief have an implementation: chat; retrieval over documents and code;
the browser coding workspace with patches, sandboxed execution and git; provider-agnostic inference with
privacy-aware routing; distributed worker protocol and notebook templates; multi-model review
orchestration; backups; monitoring; packaging; CI. The per-feature matrix is in
[PROJECT_STATUS.md](PROJECT_STATUS.md). Not implemented: the optional Pinecone adapter; Monaco/code-server
(a simpler editor is used, ADR-007); an interactive terminal (deliberately excluded).

## 2. Tested (and how)

| Kind | Where | Result |
|---|---|---|
| Unit, integration, security (in-process and loopback HTTP) | Dev container, Python 3.13 | 238 passed in the full run (with the items below) |
| Real Docker containers (sandbox isolation, compose stack, hardened app container, backup/restore procedure) | Dev container; GitHub runner (non-root) | Passed |
| Browser (headless Chromium, 19 UI steps incl. an XSS probe) | Dev container; GitHub runner | Passed |
| Python 3.11 / 3.12 compatibility | Container / GitHub runner | Passed (git/Docker tests skip on 3.11 image) |
| Secret scanning (tree + history), dependency audit | Dev container; GitHub runner | 0 findings; no known vulnerabilities |
| Performance (300-file corpus) | Dev container only | Index 1.75 s; search p95 ≤ 12 ms — not representative of the laptop |

Details and exact counts: [TEST_RESULTS.md](TEST_RESULTS.md).

## 3. Simulated only

* Inference: the simulated provider, a fake OpenAI-compatible server and mocked HTTP responses. No real
  model has generated any text for this project.
* Embeddings: deterministic hash vectors (lexical, not semantic).
* Workers: the real worker client against a fake inference server over loopback.
* Multi-model reviews: simulated reviewers; review quality is unknown.

## 4. Live-unverified

llama.cpp, Ollama, vLLM, LM Studio, OpenRouter, the Gemini compatibility endpoint, OpenAI; Kaggle GPU,
Kaggle TPU and Colab notebooks (templates never run; official policies could not be read from the
development environment); real GitHub pushes; Cloudflare Tunnel, Tailscale and reverse proxies.

## 5. Hardware-dependent

Performance and stability on the 2015 MacBook Pro (Debian 13, 4 cores, 16 GB); model fit and throughput
on 2× T4 and TPU; the future local inference laptop; rootless Docker / gVisor on the host. Checklist:
[HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md).

## 6. Known bugs and limitations

No known functional bugs are open. Limitations and risks are listed in [KNOWN_ISSUES.md](KNOWN_ISSUES.md);
the most important are the Docker socket held by the sandbox broker (root-equivalent), the git clone
DNS time-of-check/time-of-use window, prompt injection (mitigated by human approval, not solved),
non-semantic default embeddings, and the unverified provider and notebook integrations.

## 7. Security limits

See [SECURITY_MODEL.md](SECURITY_MODEL.md). The application is designed for a single owner on a
loopback-bound server reached through a private channel. It is not hardened for public exposure, and
containers are not treated as a perfect isolation boundary (execution is off by default).

## 8. Outstanding decisions (owner)

Merge to `main`; Dependabot security and version updates; code scanning; provider approvals per data
classification; sandbox isolation choice; remote-access method. See [PROJECT_STATUS.md](PROJECT_STATUS.md).

## 9. Independent review status

**None.** An internal self-audit was performed by the same AI-assisted process that wrote the code
(authorization matrix over all identifier-bearing routes, DNS rebinding, archive extraction, token
comparison, file serving, execution and patch paths, privacy routing, provider adapter coverage). It
found and fixed two security issues (non-admin provider health probes; missing Host validation) and one
test-coverage gap (OpenAI-compatible adapter). An independent human or external review is recommended
before any use with confidential data.

## 10. Next steps

1. Owner decisions above. 2. Hardware validation section A. 3. First live local provider.
4. Notebook workers after reading current terms. 5. Engineering follow-ups in [HANDOFF.md](HANDOFF.md).
