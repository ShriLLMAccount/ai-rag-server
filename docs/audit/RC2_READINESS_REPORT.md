# RC2 readiness report

**Status: Hardened experimental release candidate — development-environment validated; independent external review
and physical deployment validation pending. No live provider has been validated.**

Version `0.1.0rc2`. Branch `claude/adoring-bardeen-cjsdo1`, created by fast-forwarding from `main` (`783debc`) to the
baseline commit `821916d262f738a23f7910d63c88de94f6ad0756` and then adding commits (no history rewritten, original branch
`claude/sharp-hypatia-8a9to6` and PR #1 untouched, nothing merged, no PR opened, no release). The preferred branch name
`audit-hardening-rc2` could not be used because this environment only permits pushes to its assigned branch.

This was a **second AI-assisted review by the same model family** as the original implementation. It is not an independent
external audit; a different-model-family or human review remains desirable. Companion documents: [INITIAL_ASSESSMENT](INITIAL_ASSESSMENT.md),
[FINDINGS](FINDINGS.md), [REMEDIATION_TRACKER](REMEDIATION_TRACKER.md), [SECURITY_REVIEW](SECURITY_REVIEW.md),
[RELIABILITY_RESULTS](RELIABILITY_RESULTS.md), [PERFORMANCE_BASELINE](PERFORMANCE_BASELINE.md),
[PERFORMANCE_COMPARISON](PERFORMANCE_COMPARISON.md), [PROVIDER_VALIDATION](PROVIDER_VALIDATION.md),
[RETRIEVAL_EVALUATION](RETRIEVAL_EVALUATION.md).

## 1. Baseline comparison

| | Baseline `821916d` | RC2 head |
|---|---|---|
| Commit | `821916d262f738a23f7910d63c88de94f6ad0756` | the head of `claude/adoring-bardeen-cjsdo1` (`git log -1`; 21 commits above the baseline including this correction; draft PR #2 on the original branch) |
| Claimed result | 238 passed, CI green | not run on GitHub Actions |
| **Reproduced here** | **238 passed, 0 skipped** (Docker daemon + sandbox image started locally; without Docker: 227 passed + 1 module skip hiding 11 tests) | **379 passed, 0 skipped** (unit 45, integration 197, security 135, e2e 1, perf 1; 105 s) |
| Lint / generated files / secrets / deps | clean | `ruff` clean, `build_notebooks.py --check` clean, secret scan 0 findings (tree + history), `pip-audit` none, `npm audit` 0 |
| Original claim "~22,000 added lines / 142 files" | measured 21,468 insertions in 142 files (accurate) | — |

**Change size** (RC2 vs baseline, approximate; the PR page is authoritative): 79 files, about +4,800 / −265. Backend 23 files (+1,029 / −229), tests 24 files (+2,287), docs 20 files (+1,174 / −19), scripts 2 (+175 / −4), notebooks/worker client 4 (+92 / −7), compose, example config, README, CHANGELOG, SECURITY and `pyproject.toml` a few lines each; 35 files added, none deleted. 141 tests added. Largest backend changes: provider adapter (+193), git service (+141), patch service (+110), backup (+107), retrieval service, search/vector cache, archives, embeddings, new `core/netpolicy.py`.

**Architecture:** unchanged in shape (single FastAPI app, SQLite, broker, worker API, vanilla frontend). Significant changes:
fd-relative file access in the indexer (ADR-009); provider approvals evaluated at use time (ADR-010); git ↔ sandbox mutual
exclusion (ADR-008); shared address policy module; bounded provider/response/archive handling; byte-bounded vector cache.
**No schema migration**; no new service; no new dependency.

**Changes to reconsider** (complexity vs demonstrated benefit): the git/sandbox exclusion costs availability in one situation (a
more thorough alternative — a git directory outside the workspace — was documented, not built); the quota watchdog scans the
tree while an execution runs (cost grows with file count; adaptive); the bounded tar wrapper adds a small stream class. Each is
covered by a test that failed before the change; none was found to be unjustified.

## 2. Security findings

26 findings reproduced on the baseline, all fixed with a regression test that **failed on the baseline first** (details,
evidence and reproduction in FINDINGS.md; fixes in REMEDIATION_TRACKER.md).

| Sev | IDs |
|---|---|
| High | **AUD-001** indexer follows swapped symlinks (reads outside the workspace); **AUD-002** embedding approvals stale after revoke/disable; **AUD-006** `.git` race lets a running sandbox execute commands in the app (reproduced in ≤ 4 attempts) |
| Medium | AUD-003 credential headers stored/exposed; AUD-004 env proxy for local providers; AUD-005 push to unvalidated `pushurl`; AUD-008 sandbox disk fill (80 MiB / 200 MiB against an 8 MB quota); AUD-009 remote login lock-out; AUD-011 reviews not redacted; AUD-013 quadratic regex freezes the process; AUD-014 unbounded provider responses; AUD-015 regenerate loses the user's message; AUD-016 inconsistent backups; AUD-024 truncated stream stored as complete |
| Low | AUD-007 CGNAT/metadata/legacy-IP SSRF gaps; AUD-010; AUD-012; AUD-017; AUD-018; AUD-019; AUD-020; AUD-021; AUD-025; AUD-026 |

**Investigated and rejected / corrected** (not counted above): fence regexes are linear; most suspected address ranges were
already refused; "`trusted_proxies` undocumented" was wrong (its consequences were undocumented); the "110 MB peak RSS" figure was
the pytest process; an early retrieval query set flattered the embedder. **Unresolved risks:** SECURITY_REVIEW §10.

## 3. Reliability

Fault-injection matrix in RELIABILITY_RESULTS.md: real-process `SIGKILL` during streaming then restart (recovers), DB lock
contention and concurrent writers, interrupted migration, restart during indexing, failed-restore atomicity, disk-full,
malformed worker messages and competing workers over real HTTP, restart with a leased job, failed clone, container cleanup.
Confirmed bugs: AUD-013/014/015/016/017/018/019/024/025/026. Remaining failure modes: OS crash/power loss can lose recent
commits (WAL + `synchronous=NORMAL`); SQLite-full is still an anonymous 500; a failed `kill` can leave a container beyond its
execution record; no real-network-fault or soak testing.

## 4. Performance (dev container only — not the laptop)

Idle server 71–78 MB RSS, 0.15 % CPU, 0.6–0.7 s start. Indexing **−37 … −42 %** (memoised hash features; bit-identical
output), 3,000 files in 7.4 s vs 12.7 s; vector-cache load for 100k × 768-d **967 → 364 MB** peak. Cost: +19 MB peak while
indexing a very large corpus. Everything else within noise. Full tables and limits: PERFORMANCE_COMPARISON.md. A fixed 4-vCPU
cloud container says little about a 2015 laptop.

## 5. Retrieval

Synthetic 19-query evaluation (`scripts/eval_retrieval.py`): keyword success@1 0.61 → 0.83, MRR 0.74 → 0.86, citation line
accuracy 0.60 → 1.00; hybrid MRR 0.83 → 0.86 after a query-builder change (adjacent words tried as identifiers). Queries
sharing no words with the answer succeed 33 % of the time (hybrid): **semantic retrieval is untested and needs a real
embedding model**. Vector/hybrid still return the nearest chunks for a nonsense query (no calibrated threshold). Small data
set: a regression guard, not a benchmark.

## 6. Provider compatibility

Implemented: simulated, OpenAI-compatible (llama.cpp, Ollama, vLLM, OpenRouter, Gemini compat, OpenAI), worker pools.
**Executed only against mocked transports and loopback fixtures; no live provider and no real inference.** Official
Kaggle/Colab terms **could not be fetched** (DNS failure for `research.google.com`, `www.kaggle.com` from this environment):
all platform limits/policies remain UNVERIFIED. Templates reviewed statically (T4 + vLLM version risk, llama.cpp preferred on 2× T4,
TPU compile time vs job deadlines); model downloads now require a pinned commit and optional SHA-256. No keep-alive, quota
avoidance or tunnelling code exists or was added. Requirements before any live claim: PROVIDER_VALIDATION.md §8.

## 7. Deployment readiness

| Validation | Result |
|---|---|
| Image build from the Dockerfile (no git: Debian mirrors unreachable) | built; uid 1000; healthy; UI only on 8080, worker API only on 8081; read-only rootfs, caps dropped, limits enforced |
| Compose stack with sandbox profile | app + broker healthy; real execution through the broker; broker mounts only `workspaces` (ro) |
| Persistence, graceful stop, backup/verify/restore (documented commands) | passed (stop 0.5 s, exit 0; restored instance logs in, lists projects, searches) |
| Upgrade `821916d` → RC2 and rollback | no migration; data valid in both directions |
| Debian 13 userland | the application image and the CI 3.11 image are Debian 13 (SQLite 3.46.1); suite run inside one: 316 passed / 39 skipped (no git) + a targeted re-run of the one miscopied-file failure. **A container run is not a VM or physical install test.** |
| Remote access (Tailscale, Cloudflare Tunnel/Access, reverse proxy) | documented; **not exercised** (nothing created or exposed). `AIRAG_TRUSTED_PROXIES` guidance improved + start-up warning |
| Physical MacBook | **untouched; not validated.** The checklist (HARDWARE_VALIDATION_REQUIRED.md) now starts with read-only pre-flight checks, a backup step, simulated-inference and local-provider checks, graceful-stop/kill, upgrade/rollback and removal |

**Security configuration required before deployment:** keep execution disabled unless you accept the broker's root-equivalent
socket (prefer rootless Docker/gVisor, untested here); set `AIRAG_TRUSTED_PROXIES` behind any proxy/tunnel; keep the UI loopback-only
and use Tailscale/SSH or Cloudflare Access; use `api_key_ref` for credentials; approve cloud providers for `public` data only unless
their terms were read; keep `.env` and backups private; initialise git before running code in a project.

## 8. Remaining decisions for the operator

1. Open a **draft PR**? Suitability: the branch is coherent, green locally and reviewable in 21 commits grouped by finding — **suitable for
   a separate draft PR**. Proposed comparison base: **`claude/sharp-hypatia-8a9to6`** (shows exactly the audit delta,
   `821916d..HEAD`); alternatively `main` to review the whole project at once. Waiting for approval; nothing has been opened.
2. Merge strategy for PR #1 vs the new work (merge PR #1 first, then this branch on top, or supersede PR #1).
3. Sandbox isolation (rootless Docker / gVisor / separate VM) and whether to enable execution at all.
4. Which providers may receive which classifications; whether any cloud provider is used.
5. Dependency pinning (constraints file with hashes) and Dependabot/code scanning (still pending the owner's decision, per KNOWN_ISSUES 19).
6. Whether to build the stronger git isolation (git directory outside the workspace) — ADR-008.
7. Whether to accept `synchronous=NORMAL` or move to `FULL` (durability vs throughput).
8. A different-model-family or human security review, before any use with confidential data.
9. Reading the current Kaggle/Colab terms (or allowing the two hosts for a future session) before any notebook is run.

## 9. Process notes

* Commits were made without a model identifier, as the repository's AGENTS.md requires; the first commit (`d3a1153`) carries a
  `Co-Authored-By` line naming the model, which conflicts with that rule and was left in place rather than rewriting history.
* Two commits went in with a failing test or a lint error because my own command chaining did not gate them (`4e52564`,
  `f89bdf1`); each was repaired by a follow-up commit (`c935549`, `3039739`).
* GitHub Actions has not run on this branch. Expect CI to execute the same commands used locally; the Docker, browser and
  3.11 jobs were each reproduced locally.
