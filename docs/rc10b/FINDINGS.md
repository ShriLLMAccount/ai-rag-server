# RC9 findings
All references are to frozen RC9. Commands run at repository root with PYTHONPATH=backend unless the reproduction guide specifies otherwise. Evidence keys refer to adjacent JSON files or the named case in TEST_RESULTS.md.

## CODEX-01 · P1 · Both identical uploads disappear

Confirmed defect · High confidence within tested conditions · [backend/airag/api/routes_chat.py:664-667](../../backend/airag/api/routes_chat.py#L664-L667) · [backend/airag/core/files.py:153-157](../../backend/airag/core/files.py#L153-L157)

**Expected** — At least one retrievable file survives once=true.

**Observed** — Two concurrent 200 responses both reported duplicates. Both IDs returned 404 and zero blobs survived.

**Impact** — Silent loss on simultaneous import.

**Evidence** — storage.duplicate. Run python review/rc10b/recovery.py and inspect storage.duplicate.

**Correction** — Serialize lookup and publication per project and digest.

**Regression** — Barrier both SELECTs, require one live shared ID.

## CODEX-02 · P1 · Deleting the original project breaks a moved fork

Confirmed defect · High confidence within tested conditions · [backend/airag/api/routes_chat.py:193-211](../../backend/airag/api/routes_chat.py#L193-L211) · [backend/airag/api/routes_chat.py:622-634](../../backend/airag/api/routes_chat.py#L622-L634)

**Expected** — Attachments of retained history remain available or deletion warns.

**Observed** — After moving the fork and deleting its original project, two messages survived but attachment download changed from 200 to 404.

**Impact** — History loses its evidence.

**Evidence** — storage.fork. Run python review/rc10b/recovery.py and inspect storage.fork.

**Correction** — Track references across projects and require an explicit disposition.

**Regression** — Fork with attachment, move and delete original, verify surviving bytes.

## CODEX-03 · P1 · Deleted workspace enters a new backup

Confirmed defect · High confidence within tested conditions · [backend/airag/api/routes_chat.py:201-212](../../backend/airag/api/routes_chat.py#L201-L212) · [backend/airag/ops/backup.py:340-360](../../backend/airag/ops/backup.py#L340-L360)

**Expected** — Deletion either removes data or reports residuals.

**Observed** — With a readable nonwritable subdirectory, DELETE returned 200. Tidy left files and a new backup restored them with no problems.

**Impact** — Material believed removed can travel to another host.

**Evidence** — storage.residue. Run python review/rc10b/recovery.py and inspect storage.residue.

**Correction** — Report cleanup failures and quarantine orphan trees outside export.

**Regression** — Run unprivileged with a 0500 child and inspect restored paths.

## CODEX-04 · P1 · Image fees omitted from budget

Confirmed defect · High confidence within tested conditions · [backend/airag/providers/openai_compatible.py:250-264](../../backend/airag/providers/openai_compatible.py#L250-L264) · [backend/airag/providers/openai_compatible.py:849-858](../../backend/airag/providers/openai_compatible.py#L849-L858)

**Expected** — Known nonzero fees must count before dispatch.

**Observed** — With may_cost and zero daily budget, two images at advertised $0.40 each went to mock transport and settled as advertised_zero. Text tariff control blocked. Reported charge stopped only the second call.

**Impact** — Optional paid operation exceeds owner ceiling.

**Evidence** — ac_cost_api.image_zero. Run python review/rc10b/ac_cost_api.py and inspect ac_cost_api.image_zero.

**Correction** — Include every applicable price or refuse an unbounded estimate.

**Regression** — Zero and small budgets with and without reported total.

## CODEX-05 · P1 · Undo restores older policy and spend

Design limitation · High confidence within tested conditions · [backend/airag/ops/backup.py:844-846](../../backend/airag/ops/backup.py#L844-L846) · [backend/airag/ops/backup.py:900-914](../../backend/airag/ops/backup.py#L900-L914)

**Expected** — Offline choice and consumed budget should survive recovery operations.

**Observed** — After ordinary restore preserved spend, undo changed database policy from this_computer to normal and daily spend from $1 to $0.50. File exchange is documented. No network call observed.

**Impact** — Without a configuration floor the active policy can loosen and budget reopen.

**Evidence** — storage.undo. Run python review/rc10b/recovery_drill.py and inspect storage.undo.

**Correction** — Carry safety state forward on undo or require explicit reconciliation before restart.

**Regression** — Restore, tighten, charge locally, undo and compare active limits.

## CODEX-06 · P2 · Interruption leaves a deleted document searchable

Confirmed defect · High confidence within tested conditions · [backend/airag/api/routes_chat.py:709-721](../../backend/airag/api/routes_chat.py#L709-L721) · [backend/airag/retrieval/service.py:456-460](../../backend/airag/retrieval/service.py#L456-L460)

**Expected** — Retry or restart reconciles removed uploads.

**Observed** — Process exit after deleting the upload left one search hit with no upload. Retry returned 404. Reindex cleared it.

**Impact** — Stale text can enter prompts.

**Evidence** — storage.interrupted_delete. Run python review/rc10b/recovery.py and inspect storage.interrupted_delete.

**Correction** — Delete relational state in one transaction and reconcile blobs.

**Regression** — Stop after each delete boundary and search on startup.

## CODEX-07 · P2 · Storage error incorrectly promises rollback

Confirmed defect · High confidence within tested conditions · [backend/airag/api/routes_chat.py:116-131](../../backend/airag/api/routes_chat.py#L116-L131) · [backend/airag/api/app.py:28-34](../../backend/airag/api/app.py#L28-L34)

**Expected** — Failure reports the actual commit state.

**Observed** — Injected ENOSPC during workspace creation produced 507 claiming nothing saved. One project existed and retry made two.

**Impact** — Misleading recovery and duplicate projects.

**Evidence** — storage.full. Run python review/rc10b/recovery.py and inspect storage.full.

**Correction** — Roll back or return recoverable project ID.

**Regression** — Fault workspace creation and repeat request.

## CODEX-08 · P2 · Verified backup preserves inconsistent upload

Design limitation · High confidence within tested conditions · [backend/airag/ops/backup.py:340-356](../../backend/airag/ops/backup.py#L340-L356) · [backend/airag/retrieval/service.py:613-621](../../backend/airag/retrieval/service.py#L613-L621)

**Expected** — Distinguish intact archive from intact source.

**Observed** — Same-size damage before backup survived verification and restore. Indexed value 23 disagreed with downloaded 92 and incremental indexing skipped it.

**Impact** — Archive checks alone cannot establish source integrity.

**Evidence** — storage.corrupt. Run python review/rc10b/recovery.py and inspect storage.corrupt.

**Correction** — Compare blobs to recorded digests during verification.

**Regression** — Alter bytes before backup and require an explicit discrepancy.

## CODEX-09 · P2 · Upgrade retry reuses damaged recovery point

Confirmed defect · High confidence within tested conditions · [backend/airag/ops/upgrade.py:127-137](../../backend/airag/ops/upgrade.py#L127-L137) · [backend/airag/ops/upgrade.py:164-187](../../backend/airag/ops/upgrade.py#L164-L187)

**Expected** — A usable rollback archive exists before migration.

**Observed** — After interrupted upgrade and truncation, retry reached schema 18 reusing unreadable archive.

**Impact** — Automatic rollback assurance fails under compound fault.

**Evidence** — storage.migration. Run python review/rc10b/recovery_drill.py and inspect storage.migration.

**Correction** — Reverify reused archive and fail closed.

**Regression** — Kill after checkpoint, truncate then retry.

## CODEX-10 · P2 · Restore resets daily request counters

Design limitation · High confidence within tested conditions · [backend/airag/ops/restored.py:121-171](../../backend/airag/ops/restored.py#L121-L171) · [backend/airag/ops/backup.py:842-846](../../backend/airag/ops/backup.py#L842-L846)

**Expected** — Recent daily quotas should remain consumed.

**Observed** — After restoring an earlier snapshot, provider and research counts went from one to zero against limits of one.

**Impact** — Restoration can allow extra calls despite ledger preservation.

**Evidence** — drills.counters. Run python review/rc10b/recovery_drill.py and inspect drills.counters.

**Correction** — Carry forward quota consumption across snapshots.

**Regression** — Exhaust both quotas then restore and check eligibility.

## CODEX-11 · P2 · Warm vector lookup misses an updated file

Confirmed defect · High confidence within tested conditions · [backend/airag/retrieval/service.py:638-660](../../backend/airag/retrieval/service.py#L638-L660) · [backend/airag/retrieval/service.py:473-479](../../backend/airag/retrieval/service.py#L473-L479) · [backend/airag/retrieval/service.py:754-758](../../backend/airag/retrieval/service.py#L754-L758)

**Expected** — Current cached and cold results agree.

**Observed** — During indexing with complete coverage the warm lookup returned nothing, cold and keyword found a.txt. End of run recovered.

**Impact** — Temporary false negatives.

**Evidence** — rag_probes.cache. Run python review/rc10b/rag_probes.py and inspect rag_probes.cache.

**Correction** — Version the cache at document commit.

**Regression** — Interleave update and warm and cold lookup at the same barrier.

## CODEX-12 · P2 · Keyword-only preview raises an exception

Confirmed defect · High confidence within tested conditions · [backend/airag/core/chat.py:628-635](../../backend/airag/core/chat.py#L628-L635)

**Expected** — Preview works without embeddings.

**Observed** — None embedder dereferenced at semantic, HTTP 500. Hash controls and actual send succeeded.

**Impact** — Cannot inspect context before sending.

**Evidence** — rag_probes.preview. Run python review/rc10b/rag_probes.py and inspect rag_probes.preview.

**Correction** — Guard absent embedder.

**Regression** — Preview with each supported embedder option.

## CODEX-13 · P2 · Source clipping overruns token budget

Confirmed defect · High confidence within tested conditions · [backend/airag/retrieval/service.py:921-938](../../backend/airag/retrieval/service.py#L921-L938)

**Expected** — Estimated source size fits configured budget.

**Observed** — CJK fixture with 400 source tokens produced estimate 1234 and prompt 1381 for 1024 window.

**Impact** — Provider rejection or context loss.

**Evidence** — rag_probes.budget. Run python review/rc10b/rag_probes.py and inspect rag_probes.budget.

**Correction** — Clip using actual estimator including wrapper.

**Regression** — Vary script and check final prompt plus reserved answer.

## CODEX-14 · P2 · Strict mode accepts unsupported conclusions

Design limitation · High confidence within tested conditions · [backend/airag/grounding/verify.py:1163-1192](../../backend/airag/grounding/verify.py#L1163-L1192)

**Expected** — Unsupported claims should not be presented as grounded.

**Observed** — Four of six deliberately unsupported drafts answered, including reversed relations. One of three supported drafts withheld.

**Impact** — Citations can lend false confidence.

**Evidence** — rag_probes.verifier. Run python review/rc10b/rag_probes.py and inspect rag_probes.verifier.

**Correction** — Surface limits and require stronger relation and unit matching.

**Regression** — Keep paired direction, amount and negation controls.

## CODEX-15 · P2 · Same size and timestamp hide changed content

Design limitation · High confidence within tested conditions · [backend/airag/retrieval/service.py:613-621](../../backend/airag/retrieval/service.py#L613-L621)

**Expected** — Changed workspace text is found or marked uncertain.

**Observed** — Restoring modification time after same-length change left citation current and new word absent until forced rebuild.

**Impact** — Stale answers after file sync.

**Evidence** — rag_probes.incremental. Run python review/rc10b/rag_probes.py and inspect rag_probes.incremental.

**Correction** — Offer digest verification on imports and restores.

**Regression** — Change bytes while preserving stat fields.

## CODEX-16 · P3 · PDF citation omits final page

Confirmed defect · High confidence within tested conditions · [backend/airag/retrieval/search.py:130-148](../../backend/airag/retrieval/search.py#L130-L148)

**Expected** — Locator spans supporting pages.

**Observed** — Two-page chunk returned page 1 alone for page 2 evidence.

**Impact** — Manual verification harder.

**Evidence** — rag_probes.pdf. Run python review/rc10b/rag_probes.py and inspect rag_probes.pdf.

**Correction** — Expose page_end or split on pages.

**Regression** — Check page-two-only phrase across boundary.

## CODEX-17 · P3 · Local embedding approval error misidentifies host

Confirmed defect · High confidence within tested conditions · [backend/airag/retrieval/service.py:713-718](../../backend/airag/retrieval/service.py#L713-L718)

**Expected** — Explain classification denial.

**Observed** — Private-only local provider described as nonlocal for local_only query.

**Impact** — Misleading operator guidance.

**Evidence** — rag_probes.local_policy. Run python review/rc10b/rag_probes.py and inspect rag_probes.local_policy.

**Correction** — Separate locality and approval reasons.

**Regression** — Keep denial and verify precise reason.

## CODEX-18 · P2 · Partial usage becomes estimated zero

Confirmed defect · High confidence within tested conditions · [backend/airag/providers/gemini.py:360-378](../../backend/airag/providers/gemini.py#L360-L378) · [backend/airag/providers/costs.py:239-262](../../backend/airag/providers/costs.py#L239-L262)

**Expected** — Missing output usage remains unknown.

**Observed** — Two successful generated responses without output counts booked zero output and estimated zero despite $0.08 reservations.

**Impact** — Spending understated for output-priced models.

**Evidence** — ac_providers.native_partial_usage. Run python review/rc10b/ac_providers.py and inspect ac_providers.native_partial_usage.

**Correction** — Retain unknown fields and conservative hold.

**Regression** — Omit completion counts after output.

## CODEX-19 · P2 · Duplicate vector indices accepted

Confirmed defect · High confidence within tested conditions · [backend/airag/providers/openai_compatible.py:1036-1047](../../backend/airag/providers/openai_compatible.py#L1036-L1047)

**Expected** — Exactly one result per input position.

**Observed** — Duplicate indices returned two usable vectors as if distinct.

**Impact** — Wrong source association possible.

**Evidence** — ac_providers.embed. Run python review/rc10b/ac_providers.py and inspect ac_providers.embed.

**Correction** — Validate complete permutation before returning.

**Regression** — Reject duplicate and missing indices while accepting shuffled results.

## CODEX-20 · P2 · Embedding requests lack chat price cap

Design limitation · High confidence within tested conditions · [backend/airag/providers/openai_compatible.py:849-858](../../backend/airag/providers/openai_compatible.py#L849-L858) · [backend/airag/providers/openai_compatible.py:1026-1047](../../backend/airag/providers/openai_compatible.py#L1026-L1047)

**Expected** — Free-only protection should be explicit for each endpoint.

**Observed** — Mock chat had max_price zero, two embedding payloads lacked it.

**Impact** — List price cannot guarantee final cost. External behavior unverified.

**Evidence** — ac_providers.embed. Run python review/rc10b/ac_providers.py and inspect ac_providers.embed.

**Correction** — Require enforceable endpoint limits or block unsupported routes.

**Regression** — Inspect payloads and admission for each capability.

## CODEX-21 · P2 · Verified label exceeds test evidence

Design limitation · High confidence within tested conditions · [backend/airag/agent/evidence.py:48-53](../../backend/airag/agent/evidence.py#L48-L53) · [backend/airag/agent/evidence.py:706-760](../../backend/airag/agent/evidence.py#L706-L760)

**Expected** — Distinguish a passing example from complete acceptance.

**Observed** — Red passed but rose failed hidden oracle while every requirement was labeled verified.

**Impact** — Owner might approve incorrect change.

**Evidence** — ac_agent.blind. Run python review/rc10b/ac_agent.py and inspect ac_agent.blind.

**Correction** — Scope label to named tests and separate independent criteria.

**Regression** — Pair positive and nearby hidden cases.

## CODEX-22 · P2 · Container memory ceiling ineffective on this host

Unverified assumption · High confidence within tested conditions · [backend/airag/sandbox/spec.py:122-130](../../backend/airag/sandbox/spec.py#L122-L130) · [tests/integration/test_sandbox_docker.py:134-139](../../tests/integration/test_sandbox_docker.py#L134-L139)

**Expected** — 128 MiB limits the test container.

**Observed** — 400 MiB allocation succeeded twice on rootless Docker with cgroup driver none.

**Impact** — Host memory exhaustion if execution enabled.

**Evidence** — suite.memory. Repeat the memory case in TEST_RESULTS.md.

**Correction** — Gate execution on effective resource isolation.

**Regression** — Repeat on delegated cgroups and require bounded failure.

## CODEX-23 · P3 · Restart test races approval state

Test coverage gap · Medium confidence · [tests/e2e/acceptance_walk.cjs:23-33](../../tests/e2e/acceptance_walk.cjs#L23-L33) · [tests/e2e/acceptance_walk.cjs:299-302](../../tests/e2e/acceptance_walk.cjs#L299-L302)

**Expected** — Wait for new approval or report terminal state.

**Observed** — Undefined last title threw after Continue. Screenshot showed writing and database later awaited patch approval.

**Impact** — Journey failure obscures actual outcome.

**Evidence** — suite.restart. Repeat the restart case in TEST_RESULTS.md.

**Correction** — Wait for transition past old pause before deciding.

**Regression** — Delay resume acknowledgement and inspect state.

## CODEX-24 · P3 · Smoke test checks obsolete source wrapper

Test coverage gap · High confidence within tested conditions · [scripts/real_inference_smoke.py:299-305](../../scripts/real_inference_smoke.py#L299-L305) · [backend/airag/retrieval/service.py:895-899](../../backend/airag/retrieval/service.py#L895-L899)

**Expected** — Check actual source markup and fact.

**Observed** — Requires SOURCE 1 and UNTRUSTED while RC9 builds numbered XML-like tags. Stage failed despite correct answer.

**Impact** — Misleading integration signal.

**Evidence** — real.5b. See the loopback smoke procedure in TEST_RESULTS.md.

**Correction** — Parse recorded message structure and check exact excerpt.

**Regression** — Positive captured fixture and missing-context control.

## CODEX-25 · P2 · Cancellation left a created sandbox container

Suspected defect · Medium confidence · [backend/airag/sandbox/backends.py:110-115](../../backend/airag/sandbox/backends.py#L110-L115) · [backend/airag/sandbox/backends.py:213-227](../../backend/airag/sandbox/backends.py#L213-L227) · [tests/integration/test_audit_rc2_sandbox.py:98-115](../../tests/integration/test_audit_rc2_sandbox.py#L98-L115)

**Expected** — Cancellation leaves no owned container.

**Observed** — Later global assertion found a Created container mounted from the earlier cancellation test directory. No running process observed.

**Impact** — Resource residue and order-sensitive tests.

**Evidence** — suite.orphan. Repeat the orphan case in TEST_RESULTS.md.

**Correction** — Reconcile by execution label even if creation was interrupted.

**Regression** — Gate creation response and cancel on either side.

## CODEX-26 · P3 · Provider walk reads a transient role

Test coverage gap · Medium confidence · [tests/e2e/provider_walk.cjs:394-403](../../tests/e2e/provider_walk.cjs#L394-L403) · [frontend/static/js/chat.js:615-642](../../frontend/static/js/chat.js#L615-L642)

**Expected** — Verify routing after settled render.

**Observed** — Both walks read Assistant. Both persisted the answer to Who gets this under box / small-chat.

**Impact** — False alarm about where a message went.

**Evidence** — suite.provider. Repeat the provider case in TEST_RESULTS.md.

**Correction** — Wait for final rendered identity and compare persisted provider.

**Regression** — Delay PATCH and final render independently.

## CODEX-27 · P3 · Cost restoration test leaves two SQLite handles open

Confirmed defect · High confidence within tested conditions · [tests/integration/test_rc9_late_review.py:142-151](../../tests/integration/test_rc9_late_review.py#L142-L151)

**Expected** — Test-owned SQLite handles are explicitly closed.

**Observed** — CPython 3.14 emitted two unclosed database warnings at collection. Both allocations traced to line 143, despite the passing assertion.

**Impact** — Warning-sensitive runs can be noisy or fail. No production leak established.

**Evidence** — suite.sqlite. Repeat the sqlite case in TEST_RESULTS.md.

**Correction** — Wrap both connections in contextlib.closing as well as the transaction context.

**Regression** — Collect after the test under explicit ResourceWarning capture and require silence.
