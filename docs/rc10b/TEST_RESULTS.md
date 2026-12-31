# RC9 verification record

[Statement summary](coverage.json) covers 29,547 of 31,937 backend statements (92.52%) in the instrumented parent. No branch, browser JS or comprehensive subprocess coverage. Full run 3381.96 s, 3,858 passed, 7 failed, 20 skipped, 0 deselected, 2 expected failures, 0 unexpected passes and one warning (Starlette TestClient httpx deprecation). Total 3,887 outcomes. JUnit counts the two expected failures among its 22 skipped outcomes. Skips split into 13 live opt-ins, one runtime fixture, two shellcheck and four namespace prerequisites. Expected failures involve ambiguous length/name and relative quantity in test_grounding_rc5. RC9 reported journeys are distinct from pytest items.

|Case|Full run and disposition|
|---|---|
|restart|test_acceptance_journeys I failed, CODEX-23. Later database AWAITING_PATCH_APPROVAL. Other journey steps continued. No full second journey run.|
|provider|test_provider_walkthrough failed twice. Both databases showed box / small-chat for the very next response, CODEX-26.|
|memory|test_memory_limit failed twice. Docker 29.9.2 rootless, cgroup v2 driver none. Environment cannot certify limits.|
|orphan|test_orphan_cleanup failed twice on the same Created container from test_cancel_removes_the_container_and_ends_the_execution. Removed that disposable residue after inspection. The assertion lists all installations, cleanup filters by workspace.|
|stream|test_an_answer_of_endless_pieces_is_given_up piece1 exceeded 20 s, passed uninstrumented.|
|reader|test_no_new_reader_is_slow_for_degenerate_text for model-written tests exceeded threshold, passed uninstrumented.|
|notebook|test_a_model_file_of_ones_own_works_and_is_named_in_the_result reported 1 GiB free against 3 required. Capacity failure, underlying notebook flow unverified.|

Targeted 3.12 rerun of five excluding restart and notebook gave two passes, three failures, one warning. No retroactive changes. Python 3.14.10 with locked runtime and pytest 9.2.0 ran test_rc9_late_review, test_backup_restore and test_chat_and_retrieval (integration) with 152 passes, one identical Starlette warning. No SQLite warning there. No matching Python 3.14 description located in RC9 Markdown. Audit explicit closure, especially tests/integration/test_rc9_late_review.py:143 where connection context handles transaction but does not itself close. Require full 3.14 and warning-strict CI before expanding support.

## Real CPU smoke

[Recorded stages](real.json) with verified publisher GGUF revisions. llama.cpp b13849 commit 43f93ee8f, official ubuntu-x64 release archive SHA-256 cc294fe6527703937fcf8698149759e12c1ccf59b33eef0dc4420ea9d7d33c6e. Qwen/Qwen2.5-1.5B-Instruct-GGUF revision 91cad51170dc346986eccefdc2dd33a9da36ead9 Q4_K_M, file SHA-256 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e. nomic-ai/nomic-embed-text-v1.5-GGUF revision 0188c9bf409793f810680a5a431e7b899c46104c Q4_K_M SHA-256 d4e388894e09cf3816e8b0896d81d265b55e7a9fff9ab03fe8bf4ef5e11295ac. Both Apache-2.0 per publisher metadata. Verified files before use. Identifiers included to reproduce the requested inference tests.

Run one loopback server at a time. Use llama-server -m FILE --host 127.0.0.1 -c 4096 -np 1 -t 2 -ngl 0 --no-webui with --alias review --port 18760 for generation or --alias embedding --embedding --pooling mean --port 18761 for search (runtime caps slot at 2048). Stop after each. Run scripts/real_inference_smoke.py via Python with --upstream http://127.0.0.1:18760/v1 --model review --context-length 4096 --slots-url http://127.0.0.1:18760/slots. No key. Temperature 0 for factual questions, 0.7 cancellation, no fixed seed.

Registration, discovery, six streamed deltas on arithmetic, restart persistence, correct second Tuesday at 03:40 UTC, top zephyr.md and appropriate negative answer observed. The model omitted an inline marker. Context stage 5b failed (CODEX-24). Strong indirect evidence for delivery, exact recorded payload not retained. Cancelled after five deltas and server idle confirmed. Long input 413. Unknown alias still generated. Missing-key stage is conditional and unknown-model and long-input stages are observational. The script's aggregate was false. Only two document questions. No external provider, larger generation model or real-model outage series. Disk space below the larger weight size.

### sqlite recheck

With the same 3.14 interpreter run `python -X tracemalloc=3 -m pytest -q -W always::ResourceWarning tests/integration/test_rc9_late_review.py::test_a_cost_that_was_learned_after_the_backup_is_not_unknown_again`. Both development mode and allocation-traced runs showed two unclosed database ResourceWarnings at GC outside the pytest warning summary. Allocation trace twice points to line 143. Each reported one passed and one captured Starlette warning. This reconciles the ordinary subset with the warning investigation (CODEX-27).

### Independent context and outage control

[context.json](context.json) records a second synthetic fixture via context_probe.py and the same local generation runtime. Recorded outbound messages contained the actual numbered source tag and the 37-hour fact, lacked legacy SOURCE 1 and included the prior assistant response on follow-up. First answer had [1], second preserved the fact. Stopping the private recording proxy before the next turn gave HTTP 200 SSE with terminal error. Keyword search still returned one result. Inspect terminal state, not HTTP status alone. This verifies delivery independently without altering the original failed assertion.
