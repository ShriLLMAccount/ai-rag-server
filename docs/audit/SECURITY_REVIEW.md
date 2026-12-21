# Security review (RC2 audit)

Scope: the categories of the audit brief, in its order. For each: what was examined and how, what was **confirmed**
(finding IDs, see [FINDINGS.md](FINDINGS.md)), what was **investigated and found sound**, and what remains. This is a
second AI-assisted review (same model family as the author of the code): it found real defects the first review missed,
which is evidence that a review by a different model family or a human is still needed. It is **not** a penetration
test, fuzzing campaign or formal threat-model review.

Method: static reading of the security-relevant code, then dynamic reproduction with loopback fixtures only (no real
providers, no real metadata endpoints, synthetic credentials generated at run time). "Reviewed, no defect" means no
defect was found in what was examined — not that none exists.

## 1. Authentication and authorization

| Topic | Result |
|---|---|
| Session fixation / revocation / expiry | Login always mints a new random token; logout, password change and disable delete sessions; idle and absolute expiry enforced. Reviewed, no defect. |
| Login throttling | **AUD-009** (any remote party could lock the owner out with ~10 failures; a success reset the IP-wide counter), **AUD-010** (password change unthrottled). Fixed. Residual: distributed attackers can still disrupt one username; behind a same-host tunnel without `trusted_proxies` all clients share a bucket (start-up warning added). |
| CSRF / Origin / Host | Header token bound to session, Origin check on unsafe methods and login, Host allowlist. Reviewed, no defect (existing tests re-run). |
| Object-ID authorization | The 64-route cross-user matrix test (existing) still passes after all changes; new routes/behaviours added by this audit introduce no new identifiers. Reviewed, no defect. Not re-fuzzed. |
| Races between check and action | Patch apply (**AUD-017**) and create-only writes (**AUD-026**) had windows; fixed. Execution approval and patch decisions already claim state inside a transaction. |

## 2. Distributed worker security

Examined `workers/broker.py` and `api/routes_worker.py` and exercised them over real HTTP (malformed bodies, competing
workers, restart with a leased job). Enrollment accounting, per-pool job scoping, lease fencing, idempotent sequence numbers,
size caps and revocation behave as documented. Defects: worker-reported `usage` was stored unfiltered and could break
accounting (**AUD-019**). Not tested: a hostile worker returning *plausible but wrong* output (inherent — workers are
semi-trusted for the content of their answers); tokens over a real TLS tunnel; behaviour at scale.

## 3. Privacy and provider routing

| Topic | Result |
|---|---|
| Classification and approval enforcement for chat | Reviewed and exercised; no implicit fallback found. Reviewed, no defect. |
| Embedding provider routing | **AUD-002 (High):** approvals copied at start-up; revocation/disable/delete ignored; fixed to be evaluated per use. |
| Reviewer routing, exports | Review inputs were not redacted and could include credential files (**AUD-011**); fixed. Conversation/report exports are the owner's own data (unchanged, documented). |
| Provider credentials | **AUD-003:** a key in `extra_headers` was stored in clear and shown to every user; fixed. |
| Proxies and `local_only` | **AUD-004:** environment proxies were used for local providers by default; fixed. |
| Logging, backups | Backups contain all data (0600, documented). Logging redaction unchanged; no new log of prompts. |

## 4. SSRF and network

**AUD-007:** CGNAT/Tailscale space and IPv4-mapped CGNAT were treated as public; provider URLs accepted
link-local/metadata/unspecified targets, internal addresses for cloud providers and legacy IPv4 spellings
(`2130706433`, `0x7f.1`). Fixed with a shared address policy (`core/netpolicy.py`); git clone/push now pin the validated
addresses (closing the DNS time-of-check/time-of-use window for git). Redirects are not followed (already true).
**Residual:** provider hostnames are not resolved/pinned at connect time (admin-configured; KNOWN_ISSUES 2); an older
git ignores pinning; Worker endpoint validation is not applicable (workers connect outbound).

## 5. Files, archives, backups

| Topic | Result |
|---|---|
| Workspace API | fd-relative `safefs`; existing attack tests (traversal, symlinks, FIFOs, bombs) re-run and pass. |
| **Indexer** | **AUD-001 (High):** read by absolute path; a directory swapped for a symlink led outside the workspace. Fixed. |
| ZIP / TAR import | Entry/size/ratio/link/special-file/duplicate/case-collision checks sound. **AUD-020:** compressed tar bombs cost seconds of CPU per GiB before rejection; fixed. |
| Create-only writes | **AUD-026** fixed. |
| Backup / restore | **AUD-016** (inconsistent archives under concurrent writes; exec bits lost), **AUD-012** (unexpected members restored). Fixed. The manifest is still unsigned: a forged backup is out of scope. |
| Disk exhaustion | Sandbox: **AUD-008** fixed; API writes: **AUD-025** (clean 507). Temporary directories were not stress-tested. |

## 6. Code execution and sandbox

Examined `sandbox/spec.py`, `backends.py`, `broker.py`, `service.py` and ran real containers: no network, read-only root,
all capabilities dropped, `no-new-privileges`, uid 1000, PID/memory/CPU/time/output limits, image allowlist, broker bearer
token (constant-time compare), spec re-validation inside the broker, cancel and orphan cleanup. All behave as documented.
Defects: unmetered read-write workspace mount (**AUD-008**); `.git` writable by the sandbox whenever it did not exist at start
→ command execution in the application via git (**AUD-006**, the most serious finding); broker saw the whole data directory
(**AUD-021**). **Not changed:** the broker holds the Docker socket (root-equivalent), containers are not a perfect boundary,
and no stronger isolation (rootless Docker, gVisor `runsc`) could be tested here (neither is installed in this
environment; `sandbox.runtime = "runsc"` remains the documented option). Execution stays disabled by default and should
stay so until the operator has decided on isolation.

## 7. Git

| Topic | Result |
|---|---|
| Hooks, filters, credential helpers, config keys | Existing parametrised tests pass. **AUD-006:** verification and use were separate steps, exploitable by a concurrently running sandbox; fixed by exclusion + explicit `--git-dir/--work-tree`. |
| Push | **AUD-005:** `pushurl` unvalidated, askpass answered any host; fixed (re-review also tightened the host match to a delimited token). |
| Clone | Allowlisted https hosts, no submodules, empty template, pinned addresses; a failed clone leaves the workspace empty (tested). |
| Protected branches, confirmation | Reviewed, no defect. Real GitHub pushes were never performed. |

## 8. Frontend

Reviewed `markdown.js`/`ui.js`/CSP/headers/upload serving and the existing browser XSS probe. No `innerHTML`; links limited
to `http(s):`, `mailto:`, `#` with `rel="noopener noreferrer nofollow"`; uploads served as attachments with `nosniff`
(raster images inline); CSP `script-src 'self'`. Reviewed, no defect. **Not done:** independent XSS fuzzing, accessibility
audit, and the UI changes this audit implies (the new `quota` status goes through the generic `statusBadge` and 507/409 messages through `errorToast`, by code reading only — not
checked visually in a browser; no UI work was done because security and reliability took priority).

## 9. Supply chain and public repository

| Item | Result |
|---|---|
| Python dependencies | `pip-audit`: no known vulnerabilities (floating versions at audit time: fastapi 0.168.3, starlette 1.11.2, httpx 0.29.0, pydantic 2.14.4, numpy 2.5.5, pypdf 7.4.2, uvicorn 0.58.0). **No lockfile**: builds are not reproducible; recommendation: constraints file with hashes once versions are chosen. |
| Node (test tooling) | `npm audit`: 0 vulnerabilities; Playwright pinned with integrity hashes (existing). |
| Images | Application and sandbox base images pinned by digest; both Debian 13 (trixie). |
| CI | Reviewed: read-only token, no third-party actions, no `pull_request_target`, no secrets. No change needed; not run for this branch. |
| Secrets | Scanner clean on tree and full history; new tests generate synthetic credentials at run time; the scanner itself flagged two of this audit's own docstring/test strings (an e-mail-looking prompt example), which were reworded. |
| Notebook model downloads | **Changed:** pinned Hub commit required, optional SHA-256 verification, tested helper. |
| Licences | No dependency was added; `docs/THIRD_PARTY_LICENSES.md` unchanged. |

## 10. Unresolved risks (summary)

Container escape (item 6); a compromised broker is a host compromise; provider DNS rebinding (item 4); workers can return
wrong answers; prompt injection is mitigated, not solved; unsigned backup manifests; floating dependency versions; no
independent external review; official Kaggle/Colab terms unread; nothing exercised on the target hardware or a live provider.
