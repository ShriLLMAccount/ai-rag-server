# Remediation tracker (RC2 audit)

State of every finding in [FINDINGS.md](FINDINGS.md). Each regression test was first run against the unmodified
baseline `821916d` and failed there (evidence in FINDINGS.md); the commit that fixes a finding removed it from the
temporary strict-xfail list (`tests/audit_pending.txt`, since deleted) so a fix could not be forgotten.

| ID | Sev | Status | Regression tests | Commit |
|---|---|---|---|---|
| AUD-001 | High | **fixed** | `test_indexer_does_not_follow_directory_symlink_swapped_after_walk` | 6c6884f |
| AUD-002 | High | **fixed** | `test_embeddings_stop_when_*`, `test_query_embedding_stops_*` | 6c6884f |
| AUD-006 | High (cond.) | **fixed** | `test_git_refuses_while_unprotected_execution_runs_then_recovers`, `test_git_keeps_working_while_execution_runs_when_git_dir_was_mounted_readonly`, `test_git_ignores_core_worktree_redirection` | 2bbb48c |
| AUD-005 | Medium | **fixed** | `test_push_refuses_unvalidated_pushurl`, `test_askpass_prints_the_token_only_for_approved_hosts` | 2bbb48c |
| AUD-007 | Low–Med | **fixed** | `test_git_url_check_*`, `test_provider_base_url_*`, `test_clone_and_push_pin_the_validated_addresses` | 2bbb48c |
| AUD-003 | Medium | **fixed** | `test_provider_extra_headers_*` | 90aa009 |
| AUD-004 | Medium | **fixed** | `test_local_provider_ignores_environment_proxy_by_default` | 90aa009 |
| AUD-014 | Medium | **fixed** | `test_streaming_line_*`, `test_error_body_*`, `test_discovery_body_*`, `test_chat_output_is_capped` | 90aa009 |
| AUD-019 | Low | **fixed** | `test_malformed_provider_usage_*`, `test_worker_usage_is_sanitised_*` | 90aa009 |
| AUD-013 | Medium | **fixed** | `test_extract_edits_*` (also found: the `<<<DELETE` regex was quadratic too) | d166983 |
| AUD-015 | Medium | **fixed** | `test_regenerate_failure_keeps_the_user_message` | d166983 |
| AUD-011 | Medium | **fixed** | `test_review_input_is_redacted_and_secret_files_are_excluded` | d166983 |
| AUD-018 | Low | **fixed** | `test_parallel_steps_cannot_exceed_the_request_budget` | d166983 |
| AUD-017 | Low | **fixed** | `test_patch_apply_detects_*`, `test_patch_rollback_failure_is_reported_honestly` | d166983 |
| AUD-009 | Medium | **fixed** | `test_remote_failures_*`, `test_single_source_is_still_throttled_*`, `test_missing_trusted_proxies_*` | 4e52564, 90aa009 |
| AUD-010 | Low | **fixed** | `test_password_change_attempts_are_throttled` | 4e52564 |
| AUD-012 | Low | **fixed** | `test_restore_rejects_members_outside_the_known_layout` | 4e52564 |
| AUD-016 | Medium | **fixed** | `test_backup_is_consistent_*`, `test_backup_fails_cleanly_*`, `test_backup_recovers_*`, `test_restore_preserves_executable_bit` | 4e52564, c935549 |
| AUD-008 | Medium | **fixed** | `tests/integration/test_audit_rc2_sandbox.py` (real Docker) | 274d2ab |
| AUD-021 | Low | **fixed** | `test_compose_broker_mounts_only_the_workspaces` | 81f0eab, 0195f3f |
| AUD-024 | Medium | **fixed** | `test_stream_cut_off_*`, `test_empty_stream_*`, `test_chat_marks_a_truncated_answer_*` | f89bdf1 |
| AUD-025 | Low | **fixed** | `test_disk_full_*` | f89bdf1 |
| AUD-023 | Perf | **fixed** | `tests/unit/test_vector_cache.py`, `test_hash_embed_stability.py` | 8665802 |
| AUD-020 | Low | **fixed** | `test_compressed_tar_bomb_is_rejected_quickly`, `test_legitimate_tar_archives_still_import`, `test_corrupt_compressed_tar_*` | ec62f27 |
| AUD-026 | Low | **fixed** | `test_no_clobber_write_keeps_a_file_created_in_the_race_window` | d076c46 |

Final full suite: **379 passed, 0 skipped** (dev container, Python 3.13, Docker daemon + sandbox image, headless
Chromium); ruff clean; notebooks check clean; secret scan (tree and history) 0 findings.

**All 26 findings with a reproducer are fixed.** Items deliberately *not* changed (with reasons) are in FINDINGS.md
"Investigated", RETRIEVAL_EVALUATION.md and KNOWN_ISSUES.md. Re-review fixes after the main groups: askpass host
matching (substring → delimited), quota-scan error handling, ignored-credential-header warning (commit ec62f27).

## Work log (newest first)

* **Fix groups 1–6.** Objective: fix every reproduced finding with a fail-first test. Files: retrieval, gitops,
  sandbox (spec/backends/service), providers (openai_compatible/registry/base), core (chat/context/config/netpolicy),
  workspace (patches/safefs), orchestration, ops/backup, api/routes_auth, compose.yaml, docs. Tests: full suite 318
  passed. Limitations: see FINDINGS.md "Not yet reproduced". Next: reliability tests over real HTTP processes,
  performance baseline, retrieval evaluation, provider/deployment validation.
* **Evidence.** 59 audit tests added (43 failing on baseline, 16 guards); FINDINGS.md written before any fix.
