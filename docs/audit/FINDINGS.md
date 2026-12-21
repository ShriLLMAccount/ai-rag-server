# Findings register (RC2 audit)

Recorded **before remediation** against baseline `821916d`; statuses updated as work proceeds (see
[REMEDIATION_TRACKER.md](REMEDIATION_TRACKER.md)). IDs are stable. "Reproduced" means a test or script run
by this audit demonstrated the behaviour on the unmodified baseline; the evidence is quoted. Nothing here was
tested against real providers, real cloud-metadata services or other people's infrastructure: all fixtures
are loopback processes or in-process, all credentials are synthetic and generated at run time.

Severity reflects the intended deployment (one owner, loopback-bound, tunnel optional, sandbox **off** by
default). *Conditional* means the finding needs a non-default feature (sandbox, embedding provider, ...).

| ID | Sev | Conf | Area | One-line summary | Reproduced |
|---|---|---|---|---|---|
| AUD-001 | High | High | Retrieval/files | Indexer follows a directory swapped for a symlink and indexes files outside the workspace | Yes |
| AUD-002 | High | High | Privacy | Embedding approval gate frozen at startup; revoked/disabled providers keep receiving text | Yes |
| AUD-006 | High (cond.) | High | Git/sandbox | `.git` config race with a running sandbox executes attacker commands in the app | Yes (≤4 tries) |
| AUD-003 | Medium | High | Secrets | Credential-like `extra_headers` accepted, stored in clear and shown to every user | Yes |
| AUD-004 | Medium | High | Privacy/network | Environment proxy used for `local` providers by default | Yes |
| AUD-005 | Medium | High | Git | Push validates the fetch URL but git pushes to `pushurl`; askpass answers any host | Yes |
| AUD-008 | Medium (cond.) | High | Sandbox | RW workspace mount is unmetered: container can fill the host disk | Yes (real Docker) |
| AUD-009 | Medium | High | Auth | Any remote party can lock the owner out of login; shared bucket behind a tunnel | Yes |
| AUD-011 | Medium | High | Privacy | Review snapshots are not redacted and include credential files | Yes |
| AUD-013 | Medium | High | Availability | Quadratic regex on model output freezes the process | Yes (7.4 s / 120 KB) |
| AUD-014 | Medium | High | Availability | Provider responses (SSE line, error body, discovery body, total output) unbounded | Yes |
| AUD-015 | Medium | High | Data loss | `regenerate` deletes the user's message before validating | Yes |
| AUD-016 | Medium | High | Backup | Backup can fail its own verification under concurrent writes; restore drops exec bits | Yes |
| AUD-007 | Low–Med | High | SSRF | Guards miss CGNAT/Tailscale space; provider URLs allow metadata/link-local | Yes |
| AUD-010 | Low | High | Auth | Password change is not throttled | Yes |
| AUD-012 | Low | High | Backup | Restore accepts any `data/*` member (forged-backup scope) | Yes |
| AUD-017 | Low | High | Patches | Edit slipping in after the staleness check is overwritten; rollback errors hidden | Yes |
| AUD-018 | Low | High | Orchestration | Parallel steps overshoot `max_model_requests` | Yes (3 vs 1) |
| AUD-019 | Low | High | Robustness | Malformed worker/provider `usage` crashes accounting; stored unsanitised | Yes |
| AUD-021 | Low | High | Deployment | Compose broker mounts the whole data dir and the full `.env` | Yes (rendered compose) |
| AUD-024 | Medium | High | Providers | A stream that ends without `[DONE]`/`finish_reason` is stored as a complete answer (truncated or empty) | Yes |
| AUD-025 | Low | High | Reliability | Disk-full `OSError` escapes as an anonymous 500 on writes and uploads | Yes |
| AUD-020 | Low | High | Availability | gzip/xz tar bombs are decompressed fully before limits apply (1.0 s gzip / 1.9 s xz per GiB declared) | Yes (measured) |
| AUD-023 | Perf | High | Memory | Vector cache bounded by project count, not bytes; 3.1× peak while loading (967 MB for a 307 MB matrix) | Yes (measured) |
| AUD-026 | Low | High | Files | `safefs.write_file(overwrite=False)` replaces a file created after its existence check | Yes |

---

## AUD-001 — Indexer reads through swapped directory symlinks (High)

* **Component:** `backend/airag/retrieval/service.py` — `walk_workspace`, `_read_regular_file`, `_index_one`.
* **Expected:** workspace files are only read through the fd-relative `safefs` helpers that refuse symlinks
  anywhere in the path (the rest of the code base does this).
* **Observed:** the indexer lists files with `os.scandir`, later opens the **absolute path** with
  `O_NOFOLLOW`, which only protects the *last* component. A directory replaced by a symlink between the walk
  and the read (sandboxed code can do this) makes the indexer read, parse, chunk and store any file the app can
  read (`/proc/self/environ`, other projects, `airag.db` if small enough), searchable by the project owner.
* **Reproduction:** `tests/security/test_audit_rc2_security.py::test_indexer_does_not_follow_directory_symlink_swapped_after_walk`
  — swaps `d/` for a symlink after `_sources` returns. Baseline: canary from an outside file ended up in
  `chunks.text`.
* **Consequences:** disclosure of application secrets and other users' files to a user whose sandbox code
  wins a (widely controllable) race; cross-project read.
* **Remediation:** read via `safefs.read_file` (fd traversal with `O_NOFOLLOW` per component); treat refusal as
  a skip. Also bound the `.gitignore` read.

## AUD-002 — Embedding privacy gate is stale and bypasses provider eligibility (High)

* **Component:** `core/context.py` (`embedder_classifications` captured once), `retrieval/embeddings.py`
  (`ProviderEmbedder` holds a provider object), `retrieval/service.py` (`_index_one`, `search`).
* **Expected:** SECURITY_MODEL: embedding text "is subject to the same privacy routing rules as chat". Approval
  revocation, disabling or deleting the provider takes effect immediately.
* **Observed:** the list of approved classifications is copied at startup, and the embedder keeps the provider
  object it was built with, so later changes in the admin UI/API are ignored until restart.
* **Reproduction:** `test_embeddings_stop_when_provider_approval_is_revoked`,
  `test_query_embedding_stops_when_provider_approval_is_revoked`, `test_embeddings_stop_when_provider_is_disabled`.
  Baseline: private document text and a private search query reached the embedding endpoint after approval for
  `private` was revoked and after the provider was disabled.
* **Consequences:** private/sensitive text sent to a provider the operator believes is no longer approved.
* **Remediation:** resolve the provider and its approvals from the registry at every use; embed only when the
  provider is enabled and approved for the data's classification; otherwise skip vectors (keyword search still works).

## AUD-006 — `.git` config race against a running sandbox executes commands in the app (High, conditional)

* **Component:** `gitops/service.py` (`_repo`/`verify_config` then a separate `git` process), `sandbox/spec.py`
  (`.git` is bind-mounted read-only **only if it exists when the container starts**), `sandbox/service.py`.
* **Expected:** untrusted repositories/sandboxed code cannot make the app run commands.
* **Observed:** when a project has no `.git` at execution start (or a `.git` is created later), sandboxed code can
  create/rewrite `.git/config` and `.gitattributes` concurrently. `verify_config` checks the file, then git is
  started a few milliseconds later; a flipping writer wins the race and a `filter.*.clean` command runs in the
  application process (same user, with the app's environment).
* **Reproduction (script, not committed — probabilistic):** a thread atomically alternates a clean and an evil
  config while the app loops `git.commit`; the evil `clean` filter touched a marker file on attempt **4**
  (< 0.1 s). Deterministic regression test: `test_git_refuses_while_unprotected_execution_runs_then_recovers`.
* **Consequences:** host (app-user) command execution from sandboxed code — a sandbox escape; also reachable by
  `core.worktree` redirection.
* **Remediation:** refuse git operations (and `git init/clone`) while an execution that started without a
  protected `.git` is active; pass `--git-dir/--work-tree` explicitly; also verify `info/attributes`. Executions
  that started with a read-only `.git` are unaffected.

## AUD-003 — Credential headers stored and exposed through `extra_headers` (Medium)

* **Component:** `providers/openai_compatible.py::_headers`, `api/routes_providers.py` (`_SAFE_CONFIG_KEYS`
  includes `extra_headers`; `GET /api/providers` returns it to every authenticated user),
  `providers/registry.py::validate_provider_config`.
* **Observed:** `PUT` with `extra_headers: {"X-Api-Key": "<key>"}` returns 200; only `authorization`/`cookie` are
  dropped at send time. The value is stored in plain text in SQLite and returned by the provider list.
* **Reproduction:** `test_provider_extra_headers_reject_credential_headers[*]`,
  `test_provider_extra_headers_reject_secret_shaped_values`.
* **Remediation:** reject credential-named headers and secret-shaped values with an error pointing to
  `api_key_ref`; hide values from non-admins.

## AUD-004 — Environment proxy is used for local providers (Medium)

* **Component:** `providers/openai_compatible.py` (`trust_env=bool(config.get("trust_env_proxy", True))`).
* **Observed:** with `HTTP_PROXY` set (and `NO_PROXY` unset), a request to a `locality=local` provider at
  `127.0.0.1` was sent to the proxy (`GET http://127.0.0.1:<port>/v1/models` seen by the proxy fixture).
* **Consequences:** `local_only` prompts leave the machine for whatever the proxy is; corporate proxies log them.
* **Reproduction:** `test_local_provider_ignores_environment_proxy_by_default`.
* **Remediation:** default `trust_env` to **false** for `local` and `private_remote`; keep it opt-in; keep default
  true only for `cloud`.

## AUD-005 — Push to an unvalidated `pushurl` (Medium)

* **Component:** `gitops/service.py::push`, `verify_config`, `sanitize`.
* **Observed:** `push` validates `remote get-url` (fetch URL) but git pushes to `remote.<n>.pushurl` when set,
  and `verify_config` does not examine it. The askpass script prints the token for **any** prompt.
* **Reproduction:** `test_push_refuses_unvalidated_pushurl` (a local remote plus a `pushurl` to an unapproved
  host: baseline invoked `git push`).
* **Remediation:** validate `get-url --push` and every `remote.*.url|pushurl` key; scope the askpass answer to the
  approved host.

## AUD-007 — SSRF guards (Low–Medium)

* **Component:** `gitops/service.py::check_remote_url`, `providers/openai_compatible.py::validate_base_url`;
  `Settings.ssrf_allow_private_provider_urls` exists but **no code reads it**.
* **Observed:** `is_private`-style tests treat `100.64.0.0/10` (CGNAT; Tailscale) and IPv4-mapped CGNAT as public;
  provider URLs accept `169.254.169.254`, `fe80::/10`, `0.0.0.0`, `metadata.google.internal`, and loopback/private
  literals for *cloud* providers.
* **Reproduced:** `test_git_url_check_rejects_non_global_addresses[100.64.0.7|100.100.100.100|::ffff:100.64.0.1]`,
  `test_provider_base_url_rejects_metadata_and_internal_targets[*]`. **Rejected sub-claims:** `192.0.0.8`,
  `::ffff:10.0.0.5`, NAT64 loopback and ULA were already refused.
* **Remediation:** use `not ip.is_global` (after unwrapping mapped/NAT64/6to4); block link-local, unspecified,
  multicast, reserved and well-known metadata names for every provider; require public literals for `cloud`;
  remove the dead setting. DNS-rebinding at connect time is a documented residual risk for provider URLs
  (admin-configured) and is closed for git by pinning the checked address.

## AUD-008 — Sandbox can fill the host disk through the RW workspace mount (Medium, conditional)

* **Component:** `sandbox/spec.py::container_body`, `sandbox/backends.py::DockerSandbox.run`,
  `workspace/service.py` (quota only checked on API writes).
* **Observed (real Docker):** quota 8 MB; one execution wrote **80 MiB** in small files and another a **200 MiB**
  single file; status `completed`.
* **Reproduction:** `tests/integration/test_audit_rc2_sandbox.py` (2 failures on baseline).
* **Remediation:** `RLIMIT_FSIZE` = quota; the broker polls workspace size while running and kills the container
  with status `quota` when exceeded.

## AUD-009 — Login lock-out is remotely triggerable; shared bucket behind a tunnel (Medium)

* **Component:** `api/routes_auth.py` (`ukey` = username only), `core/context.py` (limiters), `docs/DEPLOYMENT.md`.
* **Observed:** 10 failed logins for `alice` from two different (proxied) addresses made `alice`'s *correct*
  password return 429. Also, `trusted_proxies` is empty by default; DEPLOYMENT.md names `AIRAG_TRUSTED_PROXIES` (in the TLS-proxy
  paragraph) but does not say that without it every client behind a same-host tunnel shares one IP bucket and one
  audit-log address, and nothing warned about it. *(An earlier draft of this register wrongly called the setting
  "undocumented": the audit's first search only looked for the lowercase setting name.)*
* **Reproduction:** `test_remote_failures_for_a_username_do_not_lock_out_the_owner`,
  `test_missing_trusted_proxies_with_public_base_url_is_flagged`.
* **Remediation:** strict limit per (username, client IP); a much higher global per-username ceiling; startup
  warning and DEPLOYMENT section for `trusted_proxies`.

## AUD-010 — Password change not throttled (Low)

`POST /api/auth/password` verifies the current password with no throttling (`login` limiters are bypassed).
Reproduced: 12 wrong attempts all returned 403. Fix: reuse the login throttle keyed per user.

## AUD-011 — Review input not redacted (Medium)

* **Component:** `orchestration/runner.py::_snapshot_input`.
* **Observed:** a file containing an API-key-shaped string and a `.env` were embedded verbatim in the stored review
  input and therefore sent to reviewer providers; chat attachments and retrieval are redacted and never include
  credential files.
* **Reproduction:** `test_review_input_is_redacted_and_secret_files_are_excluded`.
* **Remediation:** `redact()` the snapshot and skip credential-looking paths with a visible note.

## AUD-012 — Restore accepts arbitrary `data/*` members (Low)

Out of scope for non-forged backups (the manifest is unsigned and documented as such), but restore moved *any*
`data/<name>` into the data directory, e.g. a crafted `airag.db-wal`. Reproduced
(`test_restore_rejects_members_outside_the_known_layout`). Fix: restore only `airag.db`, `uploads`,
`patch-backups`, `workspaces`.

## AUD-013 — Quadratic regex on model output (Medium)

`workspace/patches.py::_FILE_BLOCK` (`<<<FILE …\n(.*?)\nFILE>>>`) rescans to end of input for every unterminated
opener. Measured: 16 KB → 0.2 s, 64 KB → 3.3 s, 128 KB → 13 s (test input 120 KB → 7.4 s); worker output may be
400 KB and OpenAI-compatible output is uncapped. `re` holds the GIL, so the whole server stalls. The two fence
regexes (`diff`, `json`) were measured and are **not** affected. A second quadratic pattern was found while
fixing: `<<<DELETE\s+([^\n>]+?)\s*>>>` on a single long line (96 KB → 10.4 s, 192 KB → 40.2 s). Fix: linear
scanners with early exit for both block types.

## AUD-014 — Provider responses unbounded (Medium)

`aiter_lines()` buffers a newline-free body entirely (64 MiB consumed, no error); `resp.aread()` reads an error
body entirely; `r.json()` on discovery/embeddings has no cap and **escapes as `JSONDecodeError`** on malformed
JSON; streamed output is not capped (400 000 chars stored from a runaway provider). Fix: bounded line/body readers,
`ProviderError` on violation, per-message output cap with status `interrupted`.

## AUD-015 — `regenerate` loses the user's message (Medium)

`ChatService.regenerate` deletes the trailing assistant message(s) and the user message, then calls `send`, which
can still fail (missing attachment → 404, retrieval/embedding error). Reproduced: message and previous answer gone.
Fix: validate first and delete only when the new turn has been accepted.

## AUD-016 — Backup consistency and fidelity (Medium)

`create_backup` hashes each file, later archives it with the pre-computed size; a workspace file changed in between
(same size) yields an archive whose own `verify_backup` fails (`checksum mismatch`), discovered only at restore.
Restore also writes every file `0600`, dropping executable bits (mode `0o100600` observed). Fix: hash while
archiving in one pass (manifest last), fail loudly on shrinkage, preserve the owner-exec bit, verify the result.

## AUD-017 — Patch apply: backup/base race and rollback honesty (Low)

The staleness check, backup read and write are separate steps; an edit between check and backup is overwritten
(preserved only inside the backup). A failed rollback is swallowed and the patch is still reported "rolled back".
Fix: compare the backed-up bytes with `base_sha256`; report un-restorable files.

## AUD-018 — Budget overshoot (Low)

`max_model_requests` is checked before and incremented after each call, so `max_parallel` overlapping steps all
pass. Reproduced: 3 requests with a budget of 1. Fix: reserve a request slot atomically before the call.

## AUD-019 — Malformed `usage` (Low)

`int(usage.get("prompt_tokens"))` raises on non-numeric input (`ValueError`) and astronomically large values
overflow SQLite; workers' `usage` dicts are stored unfiltered (`{"evil": {...}}` persisted). Fix: whitelist and
clamp.

## AUD-021 — Compose least privilege (Low, static)

`sandbox-broker` mounts `${AIRAG_HOST_DATA_DIR}:/data:ro` (including `airag.db`) although it only needs
`workspaces/`, and loads the whole `.env` (provider keys, push token). Fix: mount only `workspaces`, pass only the
broker token. Validate with `docker compose config`.

## AUD-024 — Truncated or empty streams stored as complete answers (Medium)

Found by the reliability pass (not by reading the code). `OpenAICompatibleProvider.stream_chat` yielded `done`
after the line iterator ended, whether or not the server had signalled completion. A connection that ends after
`"Hello wor"` produced a *complete* message `Hello wor`; an empty 200 body produced a *complete* empty message
(probe output on the baseline: `[('delta','Hello '), ('delta','wor'), ('done','','stop')]` and `[('done','','stop')]`).
Fix: completion requires a `finish_reason` or `[DONE]`; EOF with partial output raises a non-retryable error with
`started_output=True` (chat marks the message `interrupted` and keeps the text); EOF with no output is a retryable
`unavailable` error (bounded retries, then explicit fallbacks only). Tests: `test_stream_cut_off_*`,
`test_empty_stream_*`, `test_cleanly_finished_streams_still_complete`, `test_chat_marks_a_truncated_answer_*`.

## AUD-025 — Disk-full errors surface as anonymous 500s (Low)

`OSError(ENOSPC)` from workspace writes, uploads and patch/archive operations was not handled anywhere
(`unhandled error ... 500 internal server error`). A full disk is an operator-actionable condition. Fix: an
app-level handler answers `507` with a clear message for ENOSPC/EDQUOT; upload cleanup of the partial file was
already correct and is now covered by a test. Tests: `test_disk_full_*`.

## AUD-020 — Compressed tar bombs (Low) and AUD-026 — create-only write race (Low)

* **AUD-020.** `tarfile.open("r:*")` + `getmembers()` decompresses the entire stream before the per-entry limits are checked.
  Measured on the baseline: a 1 GiB-declared tar of zeros costs **1.02 s** (gzip, 1.04 MB archive) / **1.93 s** (xz, 0.16 MB
  archive) before rejection; with the 50 MB upload cap an xz upload could cost minutes of CPU per request. Fix: tar
  archives are read through a wrapper that refuses to decompress past the allowed total (checked *before* the large seeks
  `tarfile` uses to skip member data — a first attempt that checked afterwards did not help). After: rejected in ~0 s.
  Tests: `test_compressed_tar_bomb_is_rejected_quickly[gz|xz]` (+ legitimate tar/tar.gz/tar.xz/tar.bz2 and corrupt-stream guards).
* **AUD-026.** `write_file(overwrite=False)` stat-checked, then `os.replace`d: a file created in between was silently replaced
  (reproduced deterministically). Fix: publish with `link()` (atomic EEXIST), fallback only on filesystems without hard links.

## AUD-023 — vector cache memory (Perf, fixed)

Measured on the baseline (100k × 768-d): 307 MB matrix, **967 MB peak RSS**, 662 MB retained; the cache kept up to 8 projects
regardless of size. Fixed with a streaming load into a preallocated matrix normalised in place and a byte bound
(`retrieval.vector_cache_mb`): 364 MB peak. See PERFORMANCE_COMPARISON.md.

## Investigated and rejected / corrected

* The fence regexes for ```` ```diff ```` and ```` ```json ```` blocks are **not** quadratic (measured: 16k openers in ms).
* Of the address ranges suspected in AUD-007, only CGNAT (`100.64.0.0/10`, incl. IPv4-mapped) was accepted by the baseline;
  `192.0.0.8`, `::ffff:10.0.0.5`, NAT64 loopback and ULA were already refused.
* "`trusted_proxies` undocumented" (first draft of AUD-009) was wrong: `AIRAG_TRUSTED_PROXIES` was documented; the missing
  parts were the consequence (shared throttle bucket) and a warning.
* The earlier report's "110 MB peak RSS" is the whole pytest process, not the application (the server idles at ~71–78 MB).
* An early "conceptual" retrieval query set shared words with its answers and flattered the hash embedder; rewritten.
* My first version of the shrinking-backup test assumed the retry would fail again; the intended behaviour (retry succeeds
  once the file is stable) is now tested separately.

## Reviewed with no defect found (statically; behaviour covered by existing tests)

Worker lease fencing/pool scoping/enrollment accounting; owner scoping of object IDs in all routers (existing
64-route matrix); CSRF/Origin/Host handling; cookie attributes; markdown rendering (`textContent`, URL allow-list);
upload serving (attachment + nosniff, raster-only inline); archive import checks; git config key list for the
named keys (apart from AUD-005/006); privacy routing for chat (no implicit fallback).
