# RC10B handoff

Frozen application 0.1.0rc9 at 9b72d872ca64fb5bd80943173f8c0432e879d9ab. Review branch codex/rc10b-independent-review. The published review tip is identified in the accompanying delivery message. No application patch or PR.

Start with [the decision](EXECUTIVE_SUMMARY.md), [findings](FINDINGS.md), [machine-readable findings](findings.json), [coverage](COVERAGE_MATRIX.md), [statement counts](coverage.json), [reproduction](../../review/rc10b/README.md) and [test outcomes](TEST_RESULTS.md).

- [Architecture](ARCHITECTURE_REVIEW.md), [recovery drill](DATABASE_AND_RECOVERY.md), [determinism](DETERMINISTIC_TESTING.md)
- [Retrieval](RAG_QUALITY_REPORT.md), [agent](CODING_AGENT_REPORT.md), [provider costs](PROVIDER_AND_COST_REVIEW.md)
- [Security](DEFENSIVE_SECURITY_REVIEW.md), [browser](UI_AND_ACCESSIBILITY.md), [scale](PERFORMANCE_REPORT.md), [portability](PORTABILITY_REPORT.md)
- [MacBook plan](MACBOOK_TRIAL_PLAN.md), [remediation sequence](REMEDIATION_PRIORITIES.md), [later optimization](FUTURE_OPTIMIZATION.md), [checkpoints](PROGRESS.md)

Before changing code retain this evidence. Recheck each critical invariant independently on any candidate fix. Keep unresolved platform gates visible, especially host resources, off-machine recovery, large workloads, sandbox constraints and private data handling.
