# Remediation tracker (RC2 audit)

State of every finding in [FINDINGS.md](FINDINGS.md). A finding is **fixed** only when its regression test
passes *and* it was removed from `tests/audit_pending.txt` in the same commit (the pending list marks tests as
strict expected failures, so a fixed-but-still-listed test fails the suite). Fail-first evidence for each test is
recorded in FINDINGS.md.

**Resume instructions:** run `.venv/bin/python -m pytest -q -ra -p no:cacheprovider`; every line still in
`tests/audit_pending.txt` is open work. Pick the first open finding below, make its tests pass, delete its
pending lines, commit.

| ID | Sev | Status | Regression tests | Commit |
|---|---|---|---|---|
| AUD-001 | High | open | `test_indexer_does_not_follow_directory_symlink_swapped_after_walk` | — |
| AUD-002 | High | open | `test_embeddings_stop_when_*`, `test_query_embedding_stops_*` | — |
| AUD-006 | High (cond.) | open | `test_git_refuses_while_unprotected_execution_runs_then_recovers` (+ guard test) | — |
| AUD-003 | Medium | open | `test_provider_extra_headers_*` | — |
| AUD-004 | Medium | open | `test_local_provider_ignores_environment_proxy_by_default` | — |
| AUD-005 | Medium | open | `test_push_refuses_unvalidated_pushurl` | — |
| AUD-008 | Medium | open | `test_audit_rc2_sandbox.py` (Docker) | — |
| AUD-009 | Medium | open | `test_remote_failures_*`, `test_missing_trusted_proxies_*` | — |
| AUD-011 | Medium | open | `test_review_input_is_redacted_and_secret_files_are_excluded` | — |
| AUD-013 | Medium | open | `test_extract_edits_is_linear_on_unterminated_blocks` | — |
| AUD-014 | Medium | open | `test_streaming_line_*`, `test_error_body_*`, `test_discovery_body_*`, `test_chat_output_is_capped` | — |
| AUD-015 | Medium | open | `test_regenerate_failure_keeps_the_user_message` | — |
| AUD-016 | Medium | open | `test_backup_is_consistent_*`, `test_restore_preserves_executable_bit` | — |
| AUD-007 | Low–Med | open | `test_git_url_check_*`, `test_provider_base_url_*` | — |
| AUD-010 | Low | open | `test_password_change_attempts_are_throttled` | — |
| AUD-012 | Low | open | `test_restore_rejects_members_outside_the_known_layout` | — |
| AUD-017 | Low | open | `test_patch_apply_detects_*`, `test_patch_rollback_*` | — |
| AUD-018 | Low | open | `test_parallel_steps_cannot_exceed_the_request_budget` | — |
| AUD-019 | Low | open | `test_malformed_provider_usage_*`, `test_worker_usage_is_sanitised_*` | — |
| AUD-021 | Low | open | validated with `docker compose config` | — |
| AUD-020 / AUD-023 | Low / Perf | candidate | measure first | — |

## Work log (newest first)

* **Task: record evidence.** Objective: preserve fail-first evidence before fixing. Changed: added 59 audit tests
  (43 expected failures on baseline, 16 guards), `tests/audit_pending.txt`, FINDINGS.md. Tests: `pytest` on the
  three audit files → 16 passed, 43 xfailed (strict). Remaining: all fixes. Next: AUD-001.
