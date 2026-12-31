# RC10B review ledger

## Intake and independent first pass

- Only the requested source ref was cloned (single branch, no tags). Both it and refs/pull/9/head resolved to 9b72d872ca64fb5bd80943173f8c0432e879d9ab. Tree 51aeccc792025e6128b3e5935cc057b4a0b63cf0, clean, pyproject 0.1.0rc9 with backend, frontend, workers, sandbox, tests and CLI. RC8 a2778e1c2ae1a0524bec107c8b2054464c0174dd is an ancestor. No remote target ref initially. Switched locally with git switch -c codex/rc10b-independent-review at RC9. No PR discussion or other review read.
- Review-only scope takes precedence over repository-wide log edits. This ledger serves as the work log. Deferred prior status reading until after initial observations. No production edits.
- Independent implementation observations before prior reports. The main app and worker listener are separate ASGI factories. A single AppContext wires DB, search, providers, workflow and agent services. Ordered interruption handling and restore holds precede background tasks. Important invariants to test are durable and honest completion, no cross-project retrieval, policy before transmission, and safe transfer of authority across restarts. Static resolution depends on a source tree or configured frontend path. A non-editable distribution needs a smoke test. DB and external files require separate consistency checks.
- Work split into persistence/DR, retrieval, agent/provider, and coordinating review of integration, security, tests, host portability, models, measurements and UX. Independent held-out questions defined by coordinator. Compare fixed fixtures across runtime variants and fault boundaries. Review material results again before publication.
- In progress at checkpoint 1. Installed requirements.lock in a disposable Python 3.12 venv with pytest, pytest-asyncio, coverage, psutil and ruff. Preparing fresh README setup, browser and sandbox prerequisites. Next run tests and independent probes, compare prior claims, adjudicate, validate sanitized deliverables and verify remote ref.

## Resumption checkpoint

Full coverage run survived interruption. 3,858 passed, 7 failed, 20 skipped, 2 expected failures, one warning. Command with locked Python 3.12 environment, Playwright 1.63 and sandbox image present was python -m coverage run --source=backend/airag -m pytest -q -ra --basetemp=<new-directory> --junitxml=<outside-tree>. Preserve failed cases for targeted recheck, no broad rerun. Browser I failure screenshot showed continued work, database later showed AWAITING_PATCH_APPROVAL.

Rechecked concurrent duplicate uploads, fork deletion, orphan workspace, stale deleted index, undo, rollback, and fee omission. See storage.json and ac_cost_api.json. Completed lexical and semantic held-out evaluation, 12 replay trials and four disposable mutations. See review/rc10b scripts. Remaining work includes fresh host drill results, browser and generation checks, targeted failure triage, performance, finding adjudication and final reports. No other reviewer material accessed.

## Evidence checkpoint

Published first checkpoint 63702c9. Fresh host, crash and counter experiments completed. Real embedding and real generation finished and processes stopped. Five failed cases rechecked, 3.14 subset complete, independent browser and sequential scale trials completed through 10,000 files. See TEST_RESULTS, scale.json and findings.json. Next integrate architecture, operator guidance, coverage and handoff. No remediation.

## Final review checkpoint

Second publication ff822ea. Repeated both storage scripts after review-only lint cleanup. All 13 result groups matched the saved JSON. Python 3.14 warning trace located two unclosed handles in a test. Independent local proxy verified source delivery, history and continued keyword access during outage. Development CLI account, effective strict offline policy and verified backup succeeded. Final reports, reproduction instructions, matrix, owner plan and machine-readable evidence prepared. No managed deployment, external inference, production source changes or open PR. Remaining physical, cross-architecture and longer-duration validation belongs to the owner trial and subsequent authorized work.
