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
2. **DNS rebinding for provider URLs.** Git clone/push now connect to the addresses that were validated
   (`http.curloptResolve`, git ≥ 2.37; an older git ignores the option and the old window returns). Provider endpoint
   URLs are validated by *form* (metadata/link-local/internal literals, `cloud` ≠ internal), not by resolved address at
   connect time, and are admin-configured: a provider host name that later resolves to an internal address is not
   detected. Keep provider host names to ones you control.
3. **No independent security review.** Two internal, AI-assisted reviews exist (the original self-audit and the RC2
   audit in `docs/audit/`, same model family). Treat everything not covered by a test as unreviewed.
4. **Prompt injection is mitigated, not solved.** Retrieved text is delimited and labelled as untrusted,
   model output is never executed or applied without explicit human approval, and model-originated
   commands need a second approval. A model can still be steered into giving bad advice or proposing a
   harmful patch; review diffs before approving them.
5. **The `origin` of an execution request (`user` / `model`) is supplied by the browser client.** It
   only adds a second confirmation step in the UI; the actual protection is that the server has no path
   that runs model output by itself.
6. **Single-node rate limiting and sessions** are in-process/SQLite. Fine for one server; not for a
   multi-instance deployment (not supported). Login can still be disrupted by an attacker with many source
   addresses (about 10 sources per 5 minutes for one username); without `trusted_proxies` behind a tunnel all
   clients share one throttle bucket.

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

## Added by the RC2 audit

22. **API keys can only be sent as `Authorization: Bearer`** (`api_key_ref`). Services that need a key in another
    header (`x-api-key` …) are not supported; `extra_headers` deliberately refuses credential-looking names.
23. **Git is unavailable for a project while a sandbox execution that started without a read-only `.git` runs**
    (409 with an explanation). Initialise the repository before running code to avoid it. This closes a real
    command-execution race (AUD-006); the cost is availability during such runs.
24. **Backups are consistent per file, not a point-in-time snapshot of the workspace** (a file can change between two
    files being archived); a file that shrinks mid-copy is retried, then fails the backup. The manifest is unsigned.
25. **Durability:** SQLite runs WAL with `synchronous=NORMAL`. A process kill loses nothing committed (tested); an OS
    crash or power loss can lose the last transactions (never corrupt the database).
26. **Sandbox quota watchdog** polls the workspace size (≥ 0.1 s apart): a container can briefly exceed the quota
    by what it writes in that interval, and very large trees make the scan itself costly. If the sandbox process
    outlives the execution record (a failed `kill`), the git/sandbox exclusion in item 23 does not know about it.
27. **Official Kaggle/Colab policies remain unverified**: the hosts were not reachable from the audit environment.
28. **`http.curloptResolve` pinning needs git ≥ 2.37** (the image installs Debian 13's git 2.47; the development
    container's git 2.43 was tested; the application image itself was built without git here).
