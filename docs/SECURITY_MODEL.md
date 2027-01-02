# Security model

This describes what the application defends against, how, and where the defences stop. It was
written for version `0.1.0rc2` (after a second, fresh-context AI-assisted audit, see `docs/audit/`); the sections at the end say what later versions
changed, up to `0.1.0rc9`. Both reviews
are internal to the AI-assisted process; no independent external review has been done. Report vulnerabilities as described in [../SECURITY.md](../SECURITY.md).

## Assets

* Conversations, uploaded documents, project workspaces and indexes (may be private or confidential).
* Provider credentials (API keys), the GitHub push token, worker and enrollment tokens, the sandbox
  broker token.
* The host running the application (especially through the sandbox).

## Trust boundaries and assumptions

| Actor | Trust |
|---|---|
| Administrator (owner) | Trusted. Configures providers, approves data classifications, enrolls workers. |
| Ordinary users | Authenticated; isolated from each other's projects, conversations, files, runs and tasks. |
| Model output, retrieved documents, uploaded files, cloned repositories | **Untrusted data.** Never executed or applied without explicit human approval. |
| Inference providers | Trusted only for the data classifications the administrator approved for each one. |
| Workers (notebooks, inference boxes) | Semi-trusted: authenticated per worker, can only claim jobs of their own pool, see job content of that pool. |
| Code run in the sandbox | Untrusted. |
| The network | Untrusted. The UI binds to loopback; remote access goes through SSH, Tailscale or a tunnel with its own authentication. |

## Controls

### Exposure
* UI/API on `127.0.0.1:8080`, worker API on a **separate listener** `127.0.0.1:8081`. Compose publishes
  both on loopback only. No public exposure by default; no tunnels are created by this project.
* **Host allowlist** on the UI listener (loopback names, the host of `public_base_url`, `allowed_hosts`)
  defeats DNS rebinding against the loopback-bound server.
* `trusted_proxies`: `X-Forwarded-For` is honoured only from configured proxy networks.

### Authentication and sessions
* No default credentials. The first admin is created with the CLI. Passwords: minimum 12 characters,
  scrypt (N=2^15, r=8). Unknown usernames are hashed against a dummy to avoid timing-based enumeration.
* Server-side sessions with random tokens; cookie `HttpOnly`, `SameSite=Strict`, `Secure` when
  configured; absolute (168 h) and idle (24 h) expiry; logout and password change revoke sessions.
* Login throttling (5 failures / 5 minutes per account and client, 10 different names per client) and a per-user API rate limit.
* Everything about accounts, and when a session or a right ends: [rc10d3a/AUTHENTICATION_MODEL.md](rc10d3a/AUTHENTICATION_MODEL.md).

### CSRF and browser hardening
* State-changing requests need the `X-CSRF-Token` header bound to the session, and are refused when the
  browser sends a cross-origin `Origin` header. Login (which has no session yet) is protected by the
  `Origin` check against login CSRF.
* CSP `script-src 'self'` (no inline script), `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy:
  no-referrer`, COOP/CORP. The UI builds the DOM with `textContent`, never `innerHTML`; a browser test
  injects markup through chat and checks it stays inert.
* Uploaded files are served as `attachment` with `nosniff`, except raster images (PNG/JPEG/GIF/WebP);
  SVG is never served inline.

### Authorization
* Every project, conversation, message, file, patch, execution, workflow run and task lookup is scoped
  to the owner. A test drives all 64 identifier-bearing route/method pairs as a second user and checks
  403/404 and that nothing changed; it fails if a new route is added without a decision.
* Provider and worker administration (including active health probes) is admin-only.

### Privacy routing
* Classifications: `public` < `private` < `sensitive` < `local_only`. Each provider lists the
  classifications it is **explicitly** approved for (no implied hierarchy). `local_only` is allowed only
  on providers with `local` locality.
* A request's classification is the most restrictive of project, conversation and attachments.
* Routing never falls back implicitly: fallbacks must be listed, and each candidate is re-checked. A
  stream that fails mid-answer is marked interrupted; it is never silently continued by another
  provider. Multi-model runs pre-flight every role's provider before starting.

### Secrets
* Provider keys are referenced (`env:NAME` or `file:/path`), never stored in the database or returned
  by the API; literal keys are rejected. Cloud providers must use HTTPS; credentials in URLs are refused.
* Redaction of common secret formats before indexing, in attachments sent to models, and in logs.
  Prompts and message content are not logged unless `log_prompts = true`. Review reports and
  conversation exports are **not** redacted (they are the owner's own data).
* The GitHub push token is read from an environment variable at push time and given to that one git
  process through `GIT_ASKPASS`; it is never exposed to the sandbox or to model context. It is its owner's:
  only administrators push with it, and accounts to which it was allowed (`airag user allow-push NAME`).
* Repository: `.gitignore` for data, credentials and model files; `scripts/secret_scan.py` (tracked
  files, staged changes, full history) in CI and as an opt-in pre-commit hook; GitHub secret scanning
  and push protection are enabled.

### Files, archives and workspaces
* All workspace paths are resolved under the project root with `O_NOFOLLOW`-style checks; symlinks,
  device files, FIFOs and paths escaping the root are refused. Secret-looking files (`.env`, keys) are
  never indexed.
* ZIP import: entry count, total size, per-file size and compression-ratio limits; no symlinks; no
  absolute or `..` paths.
* Backups: restore accepts only regular files, and links that end inside their workspace, listed in the archive's manifest, with sizes and SHA-256
  checked, staged inside the target and exchanged with a journal, so that an interruption leaves the old or the new state. (The manifest is not signed: it detects
  corruption and malformed archives, not a deliberately forged backup.)

### Patches and execution
* Model output becomes a **patch proposal**. Applying requires an explicit approval call; base hashes
  are re-checked (drift → `stale`, nothing written); originals are backed up; multi-file writes roll back
  on failure; every step is audited; patches can be reverted.
* Execution is **disabled by default**. When enabled, the app sends commands to a separate **sandbox
  broker** (bearer token) that alone holds the Docker socket. Containers run with no network, read-only
  root filesystem, all capabilities dropped, `no-new-privileges`, the user of the application (`AIRAG_UID`, never root), PID/memory/CPU/time limits,
  a size-limited `/tmp`, the project mounted read-write and `.git` read-only. Model-originated commands
  need explicit approval. There is no interactive or host terminal.

### Git
* Clone only over `https` from allowlisted hosts (default `github.com`); resolved addresses must be
  public (SSRF guard, with the TOCTOU caveat below).
* Every git invocation ignores system/global config and repository settings that can execute programs
  (`core.fsmonitor`, pagers, filters, textconv, `core.sshCommand`, includes, aliases, credential helpers);
  hooks never run. Pushing to protected branches (`main`, `master`, `release/*`) is refused; pushes need
  an explicit confirmation. Nothing merges automatically.

### Workers
* Expiring, revocable enrollment tokens per pool (single-use by default, at most 50 uses); per-worker
  tokens stored hashed.
* Workers connect **outbound**; the server never connects to them. Leases with fencing tokens; stale
  leases cannot write; duplicate sequence numbers are ignored; partial output is never silently re-run.
* Notebook templates: no keepalive or anti-idle tricks, inference server bound to `127.0.0.1` inside
  the notebook, worker client downloaded only with a pinned SHA-256, and a terms-review gate that
  defaults to off.

### Supply chain and CI
* Base images pinned by digest; Playwright pinned with integrity hashes; Python dependencies audited
  with `pip-audit` in CI.
* CI uses no third-party actions, a read-only token that is never persisted, no `pull_request_target`,
  no secrets. See `.github/workflows/ci.yml`.
* No telemetry: `opentelemetry-api` is installed only because FastAPI depends on it; no SDK or exporter
  is installed, and the application never configures one.

## RC2 additions (see `docs/audit/SECURITY_REVIEW.md` for evidence)

* **Files:** the indexer walks and reads workspaces through the fd-relative `safefs` helpers; a symlink anywhere in a
  path is skipped. Create-only writes are atomic no-clobber. Tar archives are read through a bounded decompressor.
* **Privacy routing for embeddings** is evaluated against the *current* provider configuration on every use
  (approval revoked, provider disabled or deleted ⇒ no text is sent); an unavailable embedder degrades to local
  keyword search and never falls back to another provider. Review/workflow inputs are redacted and credential-looking
  files are excluded.
* **Provider endpoints:** no provider URL may point at a link-local/metadata, unspecified or multicast address or a
  metadata host name; `cloud` providers must not use loopback/private/CGNAT/`localhost` addresses (including
  `2130706433`/`0x7f.1` spellings). Environment proxies are used only for `cloud` providers unless configured.
  `extra_headers` cannot carry credentials. Responses (lines, bodies, total output, usage numbers) are bounded and
  sanitised; a stream without a finish marker is an error, not an answer.
* **Git:** every push URL (including `pushurl`) passes the host/address policy; clone/push connect to the addresses
  that were validated (`http.curloptResolve`, git ≥ 2.37; older git ignores it); the askpass helper answers only
  prompts naming an approved host; git always runs with explicit `--git-dir/--work-tree`; git operations are refused
  while a sandbox execution that started without a read-only `.git` is running (and executions are refused while
  `git init/clone` runs).
* **Sandbox:** besides the limits above, `RLIMIT_FSIZE` equals the workspace quota and the broker kills an execution
  whose workspace grows beyond the quota (status `quota`). The compose broker mounts the workspaces and `configuration/`, both read-only. It gets
  all variables of `.env`, so also provider keys; it does not use them, and commands in the sandbox do not see them.
* **Login:** failures are throttled per (username, client address), and an address for failing with many names; a successful
  login clears only its own name for that client; password changes share the budget. Two passwords are checked at a time, because each check takes 32 MB, and the limit is asked again before each. Set
  `AIRAG_TRUSTED_PROXIES` behind a tunnel/proxy (a start-up warning appears when `AIRAG_PUBLIC_BASE_URL` is set without it).
* **Backups** are hashed in the same pass that archives them, verified after creation, restored only into the known
  layout, and keep the owner-executable bit. The manifest is still unsigned.

## RC3 additions (evidence: `docs/rc3/RC3_READINESS_REPORT.md` §targeted review; not an independent audit)

* **New provider adapters** (`gemini`, `ollama`) subclass the hardened OpenAI-compatible base, so the RC2 rules apply
  unchanged: URL validation (no metadata/link-local, no embedded credentials, cloud ≠ internal, https for cloud), no
  redirects, bounded reads, no environment proxy for local providers, credential-looking `extra_headers` refused. The Gemini
  key is sent only in `x-goog-api-key` (never in a URL); images are accepted only as inline `data:` URLs (the adapter never
  fetches a URL); model ids are validated before they enter a URL path; error messages are built from typed codes and never
  contain request headers.
* **Cost and fallback safety:** HTTP 402, `insufficient_quota` and daily-quota errors are not retried; `Retry-After` waits
  are capped and cancellable; `free_only` refuses unknown/paid OpenRouter models before sending and drops routing fields;
  fallback remains explicit, ordered and per-classification. **Since RC9** every cloud provider needs a decision about costs, a record is
  written before each request, and nothing outside is contacted by itself; there is an offline mode. None of this can guarantee that nothing is
  charged: [rc9/COST_CONTROLS.md](rc9/COST_CONTROLS.md).
* **Embeddings:** the vector key covers the full embedder profile; dimension/finite-value checks refuse incompatible
  vectors; a partial index is never searched; embedding is skipped (and recorded as skipped) for classifications the embedder
  is not approved for, evaluated live before every request, also in the middle of a long document. Text of a project goes to an
  embedder outside this computer only after its owner agreed to that model at that address; the consent ends with every change of
  either and can be withdrawn. An embedding failure leaves the documents searchable by keyword, says what is missing, and the next
  index run goes on from there.
* **Diagnostics endpoint** (`POST /api/providers/{id}/diagnose`, admin only, audited): sends a fixed synthetic prompt only when
  asked; reports contain no credentials; the admin list shows only whether the key variable is set.
* **Batch jobs:** jobs can only be produced through a `batch_export` provider (locality fixed to `worker_pool`) approved for
  the data's classification; `local_only` is never exported; job and result files hold no credentials; a result must match
  the job id, input digest and nonce and passes digest, size (2 MB), expiry and owner checks; import is atomic and once-only;
  imported text is untrusted model output (control characters stripped, usage clamped, never executed or applied).
  **Digests are not signatures**: whoever holds a job file can forge a result for it.
* **Notebooks:** default `MODE = "batch"` has no code path to the server; worker mode needs the terms flag set by the
  operator; the memory pre-flight refuses oversize models before any download; exactly one pinned, checksummed model is
  fetched; `--max-jobs`, session and idle limits bound every run; no keepalive code (tests assert the absence of common
  patterns).
* **Model supply chain (development tooling only):** `scripts/fetch_oci_model.py` verifies every download against the
  registry's content digest and an optional pinned digest and never executes anything it downloads; weights are git-ignored.

## RC9 additions (evidence and findings: [rc9/SECURITY_REVIEW.md](rc9/SECURITY_REVIEW.md))

* **Costs:** no request to a cloud provider without a decision of an administrator; one gate writes a record in the same transaction as the check, before the request leaves; the HTTP client refuses a request without a record. Unknown is never zero.
  No promise that nothing is charged: [rc9/COST_CONTROLS.md](rc9/COST_CONTROLS.md).
* **Connections:** three modes (everything, own network, this computer only), asked again wherever a connection is opened, also after waiting. Tests run behind a guard that refuses every address outside the machine.
* **Files:** PDF and Office files, and every other binary format, are read in a process of its own with limits for time, memory and output, two at a time. XML with a document type is refused. Place, time and device are removed from pictures before a model gets
  them; a picture that cannot be cleaned for sure is refused.
* **Web research:** off by default, public conversations only, one approval for one exact request, no page is opened, no redirect, excerpts are data. A search service with an account needs the confirmation of an administrator that it cannot be charged.
* **Evaluation:** a preview with a token for every start, public sets only, a limit of costs; programs written by a model wait until a person has read them, and then run in the sandbox.
* **Reranking** goes only to a server on this computer. **Project memory** holds only what a person wrote or confirmed.
* **Work of users:** switching off an account ends its running work; budgets, prices and use of the installation are shown to administrators only.
* **Restore:** an older backup does not loosen the connection mode, the rules about costs or the budgets that hold now. RC10D.2B extends that to everything that protects privacy and money, see below.

## Known gaps (see [KNOWN_ISSUES.md](KNOWN_ISSUES.md))

* The broker's Docker socket is root-equivalent; containers are not a perfect boundary. Prefer rootless
  Docker or gVisor, or keep execution disabled.
* Git clone SSRF check has a DNS time-of-check/time-of-use window.
* Prompt injection can still mislead the model; human review of patches is the control.
* No independent security review; no fuzzing; no formal threat-model review.
* Batch results are unauthenticated (see RC3 additions); small models can fabricate citations or answers (KNOWN_ISSUES 29).

## RC10D.2A additions: deletion

* The records of a deletion and everything made of them change in one transaction. Contents on the disk go after it; what cannot be removed is said, is used by nothing, is in no new backup, and is tried again.
* The files are what counts, the index is a copy: every passage is compared with its file before it is shown or sent, and once more whenever a request leaves, a worker takes a waiting job or a notebook job is downloaded.
* Deleted rows are overwritten (`secure_delete`), and the full-text index is written anew after a deletion. **This is not forensic erasure**; what is not promised is in
  [rc10d2a/OWNERSHIP_AND_DELETION.md](rc10d2a/OWNERSHIP_AND_DELETION.md#how-text-leaves-the-disk).
* What belongs to nobody, and what nobody is known to have deleted, is shown to an administrator and never deleted unasked.

## RC10D.2B additions: recovery

* **A restore, its undoing and the return to an older version do not loosen anything.** Of the present and the coming data the stricter rule applies to connections, providers, search services, budgets, limits, confidentiality, consent, locked accounts and administrators; what was used counts on.
* **If the present state is not known, nothing leaves the own network** until an administrator on the machine has confirmed it (`airag reconcile --confirm`). No page and no request can do that.
* **Passwords:** an account that is surely the same one (same installation, undamaged table of accounts, same number and name) keeps its present password. Elsewhere that of the backup lets nobody in before somebody at the machine has confirmed it (RC10D.3A): [rc10d3a/SIGN_IN_AFTER_RECOVERY.md](rc10d3a/SIGN_IN_AFTER_RECOVERY.md).
  Sessions, worker tokens and enrolments never come back.
* Use that is counted on a day that is still to come counts as used today, so setting the clock back opens no allowance.
* The stored result of a check is history. What relies on a backup reads it.
* A check says separately whether an archive is undamaged, whether it has everything, and whether this version can use it. **None of that is authenticity:** whoever can write an archive can write its checksums.
* Unpacked copies of the database are in directories that only the user of the application can read. They go when the command ends or is stopped, and at the next start after a sudden end. Archives are not encrypted by the application;
  [rc7/BACKUP_AND_RECOVERY.md](rc7/BACKUP_AND_RECOVERY.md#encryption) shows how to encrypt without leaving a readable copy, and names every place where data lies readable. Details: [rc10d2b/REMEDIATION_REPORT.md](rc10d2b/REMEDIATION_REPORT.md).

## RC10D.2C additions: full and failing storage

* **Audit:** the entry of an action is in the transaction of the action where the action is one. Where it comes after (a file is deleted already) and cannot be stored, it waits in memory, is written to the log of the server at once, named in the answer and counted on Admin → Status. A kill meanwhile loses it in the audit log, not in the log of the server.
  Failed sign-ins, which anybody can cause, can take at most a fifth of the places.
* **Costs:** a model is not asked when the storage has just refused the row of its answer. An answer that was given waits for room and is not asked for again; after a restart nothing is asked again by itself. Approvals, budgets and limits are unchanged.
* **`/readyz` needs no sign-in, like `/healthz`.** Both give fixed words (`ok`, `low`, `not_writable`, `no_answer` and the like), no path, size or message of an error.
* **Nothing is deleted to make room.** What belongs to nobody, or has been changed since, is named and left.
* **Files in a project belong to whoever saved them last.** A patch, its undo, its recovery and an import take back only the very files that they have placed. What they take out by mistake goes back or is kept in `patch-backups/`, readable for the account of the server only, and is deleted with the project. Links are moved, never followed.
* A full disk is not a way in: without room nobody can sign in, and no check is left out. Details: [rc10d2c/REMEDIATION_REPORT.md](rc10d2c/REMEDIATION_REPORT.md).

## RC10D.3A additions: accounts and sessions

* **A password that came back with a backup, and cannot be compared with the present one, lets nobody in** until somebody at the machine has confirmed or replaced it. It is part of the stored password, so older versions cannot overlook it. Neither does confirming release what waits for `reconcile`, nor the other way round.
* **Who has the machine decides about accounts.** There is no page for it. The last administrator who can sign in is not disabled, demoted or removed without `--force`, and `create-admin` is always possible.
* **What was decided on is looked at again in the transaction that acts on it**: signing in, changing one's own password, giving work to a worker, taking its answer, pushing. An earlier approval does not outlive the permission.
* **A right ends with everything that hangs on it**: work, evaluations, workers and enrolments of an account that is disabled, demoted or removed.
* **A large body is read only from somebody who is known.** An address is stopped for trying many names, not for one person's typing mistakes.
* **A browser belongs to one person at a time.** Requests name whose page they come from; the next person gets nothing of the one before.
* A disabled account, a wrong password and an unknown name are not told apart. That an account waits is said only to somebody who knows its password.
