# Known issues and limitations

Status: experimental release candidate. Ordered roughly by impact. "Security" items are also covered in
[SECURITY_MODEL.md](SECURITY_MODEL.md).

## Security limitations

1. **The sandbox broker holds the Docker socket, which is root-equivalent on the host.** The web
   application never touches the socket (it talks to the broker over HTTP with a bearer token), but a
   compromise of the broker process is a host compromise. Ordinary containers are not a perfect
   security boundary: a kernel or runtime escape defeats every container setting used here. Mitigations
   available but not set up here: rootless Docker, gVisor (`sandbox.runtime = "runsc"`), a separate VM.
   Execution stays **disabled by default** for this reason.
2. **DNS-rebinding window in the git clone SSRF check.** Clone URLs are restricted to `https` and an
   allowlist of hosts (default `github.com`), and resolved addresses are checked against private ranges,
   but git resolves the host again when it connects (time-of-check/time-of-use). An attacker who controls
   DNS for an *allowlisted* host could point the second lookup at an internal address. Keep the allowlist
   to hosts you trust.
3. **No independent security review.** Only an internal self-audit (same AI-assisted process) has been
   done. Two issues it found are fixed (provider health probes were callable by any user; no Host header
   validation). Treat the rest as unreviewed.
4. **Prompt injection is mitigated, not solved.** Retrieved text is delimited and labelled as untrusted,
   model output is never executed or applied without explicit human approval, and model-originated
   commands need a second approval. A model can still be steered into giving bad advice or proposing a
   harmful patch; review diffs before approving them.
5. **The `origin` of an execution request (`user` / `model`) is supplied by the browser client.** It
   only adds a second confirmation step in the UI; the actual protection is that the server has no path
   that runs model output by itself.
6. **Single-node rate limiting and sessions** are in-process/SQLite. Fine for one server; not for a
   multi-instance deployment (not supported).

## Unverified integrations (simulated or mocked only)

7. **No real model or hosted API has been called.** The OpenAI-compatible adapter is tested with a mocked
   transport and a loopback fake server only. Request/response details of llama.cpp, Ollama, vLLM,
   OpenRouter and the Gemini compatibility endpoint can differ from what the tests pin.
8. **Kaggle and Colab notebook templates have never been run.** Official Kaggle and Colab documentation
   and terms could not be fetched from the development environment; quotas, session limits, accelerator
   generations, model identifiers and file sizes in the templates are marked UNVERIFIED and come from
   secondary sources. Read the current terms before use (see [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md)).
9. **Default embeddings are not semantic.** Hash embeddings capture lexical overlap only; they exist so
   retrieval works offline. Configure a real embedding model for semantic retrieval.
10. **No GPU or TPU testing** of any kind. Throughput, memory fit of quantized 30B-class models on dual T4,
    and TPU behaviour are unknown.

## Hardware and deployment

11. **Never deployed on the target laptop** (Debian 13, 4 cores, 16 GB). Performance numbers come from a
    development container and a GitHub runner. See [HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md).
12. **The application image's default build installs git from Debian mirrors.** That path was verified
    on the GitHub runner; the development container could only build without git (no mirror access).
    Without git, git features answer `503 git is not installed`.
13. Cloudflare Tunnel, Tailscale and reverse-proxy setups are documented but were **not** exercised.

## Product gaps

14. **The code editor is a textarea with a highlight overlay**, not Monaco or code-server (kept to avoid a
    build step and large vendored bundles; see ADR-007). No IntelliSense, multi-cursor or minimap.
15. **No interactive terminal** — only one-shot commands in the sandbox (by design).
16. **Pinecone adapter not implemented** (optional in the brief).
17. Image/screenshot attachments are sent (as data URLs) only to providers that declare `vision`; others
    are refused up front. Tested with a mocked provider; whether a given real model interprets the
    images well is unverified.
18. PDF extraction uses `pypdf` text extraction only: no OCR, tables or layout.
19. Repository settings: secret scanning and push protection are **enabled**; Dependabot security
    updates are **disabled** pending the owner's decision.

## Test-suite notes

20. `StarletteDeprecationWarning` from the FastAPI test client (`httpx` vs `httpx2`): test-only warning.
21. Performance ceilings in `tests/perf` are deliberately loose (regression guard, not a benchmark).
