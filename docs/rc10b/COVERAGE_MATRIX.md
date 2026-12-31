# Review coverage

All inherited RC1–9 paths were in scope. Full-suite outcomes and subsystem statement counts are in [coverage.json](coverage.json). Rows give representative verification and residual uncertainty. Scripts under review/rc10b unless otherwise stated.

|Component and purpose|Invariant|Method and executed checks|Evidence|Limit|
|---|---|---|---|---|
|CLI, install, config|Private usable bootstrap|Fresh archive, editable admin, verify, image build and check-config|PORTABILITY_REPORT|No persistent deployment|
|Session and project access|Owner scoped, CSRF|tests/security, 12 replay trials|replays.json|Trusted private host only|
|Database and migration|Schema and FK consistency|recovery_drill, real RC8 archive, FTS integrity|storage.json, drills.json|No physical power loss|
|Uploads, history and deletion|All surviving references resolve|recovery, barriers, permission fault, child exit|storage.json|Several violations, no secure erasure claim|
|Backup and recovery|Travel without original disk|Two restores, retries, damage, low space, undo|drills.json, storage.json|Same host and account|
|Parsing and retrieval|Relevant current passages|rag_eval, rag_probes, index overlap|rag_*.json|Small multilingual set, no OCR|
|Chat and grounding|Context, SSE, history, citations|replay, verifier pairs, smoke, context_probe|real.json, context.json|Few real prompts|
|Provider and cost|Policy before dispatch, accurate settlement|ac_providers, ac_cost_api, concurrent holds|ac_*.json|No vendor calls|
|Workspace, Git and patches|Original protected, changes reversible|Scripted agent, browser F, recovery tree|ac_agent.json, drills.json|No external Git operations|
|Agent, plan and review|Approval and task success|ac_agent, browser E–I|CODING_AGENT_REPORT|No real coding model grade|
|Sandbox|Bounded, stoppable commands|Inherited Docker, targeted repeat|TEST_RESULTS|Memory and orphan failures|
|Workers and notebook|Leases and cost routing|Full tests and broker source|TEST_RESULTS, ARCHITECTURE_REVIEW|No hosted runtime, disk failure|
|Research and evaluation|Quota and history survive|recovery_drill counters and roundtrip, browser M/O/P|drills.json|Synthetic services only|
|Frontend|Visible state agrees with server|Playwright, two tabs, DB comparison|browser.json, UI_AND_ACCESSIBILITY|Chromium only|
|Performance|Bounded resource growth|measure sequential processes|scale.json|No physical soak|
|Tests and maintainability|Meaningful regression detection|coverage, mutations, 3.14 trace, inventory|mutations.json, TEST_RESULTS, FUTURE_OPTIMIZATION|Selected mutants, parent process|
