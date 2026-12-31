# Determinism and quality of the tests

Frozen commit `9b72d87`. Findings CLAUDE-100 to CLAUDE-107, CLAUDE-111 and CLAUDE-091 in [FINDINGS.md](FINDINGS.md). Scripts: `review/rc10a/repro/tests`.

## Four kinds of tests that must not be mixed

| Kind | What it can show | Repeatable? | Result here |
|---|---|---|---|
| 1. Behaviour of the application (storage, permissions, budgets, patches, recovery) | that the program does what it should | yes, exactly | equal in 19 of 19 compared parts under every condition that was tried |
| 2. Search with keywords or stored vectors | which passage comes, and why | yes; among passages with the same score the order of upload decides (CLAUDE-066) | equal, except for that |
| 3. Simulated inference (scripted answers) | how the application handles an answer, never how good answers are | yes, exactly | equal |
| 4. Real language models | quality, with a number of cases and an interval | **no**: temperature 0 and a fixed seed do not guarantee the same text with other threads, versions, processors or batches | reported separately in [RAG_QUALITY_REPORT.md](RAG_QUALITY_REPORT.md) |

**Verdict: PASS** for kinds 1 to 3 on x86-64 with Python 3.11 to 3.13. INSUFFICIENT EVIDENCE for ARM64 and for the Turkish locale.
A passing suite is a reliable sign here: no test without meaning was found in a systematic sample of 51, order and environment do not matter. It is not a complete one: 26 of 77 deliberate, meaningful changes of the program were noticed by no test (CLAUDE-100).

## The runner

review/rc10a/review/rc10a/repro/tests/tests/deterministic_runner.py is reusable: standard library plus the application, `AIRAG_SRC=... python deterministic_runner.py [--quick] [--python NAME=PATH] [--locale X] [--json FILE]`, exit code 1 on an unexpected difference. About 5 s per run.
It builds a new installation, uploads 12 documents, indexes with fixed vectors from a small local server, searches 8 questions in 3 modes, asks a scripted model (assisted, strict), spends a budget, applies and rejects patches, drives an agent run to COMPLETED and leaves one waiting, restarts, makes a backup and restores it. 19 parts are compared.
Normalized (reasons in its docstring): random ids (numbered in order of appearance), times and durations, row numbers in citations, digests of approvals (they contain random ids), the temporary path; scores to 9 decimals. Not normalized: texts, hashes of documents and patches, bytes of the vectors, order, scores, states, messages, costs.
| Condition | Result (determinism_results.txt) |
|---|---|
| 5 runs in the same way | equal, 19 of 19 parts |
| PYTHONHASHSEED 0, 1, random | equal |
| TZ UTC, America/New_York, Asia/Kolkata | equal |
| LC_ALL C, C.UTF-8 | equal. **tr_TR is not installed here: not tested** (a Turkish text was among the documents) |
| Python 3.11.18, 3.12.3, 3.13.18 | equal (same locked packages) |
| clock at noon, 5 s before 00:00 UTC, begin and end of summer time in New York | equal |
| budget after a jump over 00:00 UTC, 3 time zones | the day begins again, the month goes on |
| after a restart; after backup and restore | equal: documents, passages, vectors, answers, money, patches, runs, events, approvals, files, search |
| documents uploaded in reversed order | **different in 4 parts: row numbers, search, citations of answers, stored messages** |

The last one comes from ties. Passages with the same score are ordered by row number, that is by the order of upload: keyword search has no second key (search.py:238); vector search keeps the newer ones at the limit (331-339) but shows the older ones first (344-346); fusion gives points
for ranks, so among equal passages the rank and with it the fused score changes (0.03128 / 0.03105). With three identical documents another copy was cited. No difference between passages of different score was seen. Acceptable, but answers from identical copies name one of them by chance of the upload.
Not covered: ARM64, other BLAS kernels, a real embedding model, concurrent requests, more than 18 passages.

## Order, hash seed, time zone

25 of the test files (every 5th in alphabetical order, without Docker files), 943 tests, only the outer run shuffled (review/rc10a/review/rc10a/repro/tests/tests/shuffle_plugin/shuffle_outer.py):
| Run | Order | Environment | Result |
|---|---|---|---|
| A | files and tests shuffled, seed 1 | hash seed 0, Asia/Kolkata | 940 passed, 3 skipped |
| B | the same, seed 2 | hash seed 1, America/New_York | 940 passed, 3 skipped |
| C | all tests mixed, seed 3 | hash seed 12345, UTC, LC_ALL=C | 940 passed, 3 skipped |
| D | all tests mixed, seed 4, spread over 2 processes | random hash seed, Asia/Kolkata, **only 127.0.0.1 exists** | 940 passed, 3 skipped |
Two earlier attempts at D failed by my own setup (temporary directory; loopback interface was down) and do not count. In C the tests of a file stayed together (`--dist loadfile`).
No dependence on order found in this quarter of the suite. The plugin pytest-randomly itself is no fair test here: projects that the agent tests run use the same Python and are shuffled as well.

## Numbers of the suite

| Number | Source |
|---|---|
| 3,887 tests collected, 137 files with tests, 2,044 test functions (1.9 tests per function) | `pytest --collect-only -q`; AST census |
| 4,816 `assert` statements in these functions | review/rc10a/repro/tests/test_suite_census.py |
| 56 tests with a marker docker, browser, live or perf; 3,831 without | `--collect-only -m "docker or browser or live or perf"` |
| 3,830 tests run for the combined mutants: 3,824 passed, 1 failed (wanted), 3 skipped, 2 xfailed, 758 s with 2 processes | section 3; 1 test was left out (it needs a git checkout) |

The count is inflated by parameters in the grounding tests: test_grounding_statements.py 181 tests of 3 functions, test_grounding_binding.py 168 of 12, test_grounding_answers.py 103 of 36,
test_grounding_facts.py 96 of 16, test_grounding_rc5.py 54 of 4. These are different sentences through the same function, so they are examples, not behaviours. 2,044 functions is the better number to quote.

## Static review

Method: (a) an AST census over every test function for 15 patterns, every hit of the small groups read; (b) a systematic sample, every 40th function from the 18th in order of path and line (51 of 2,031 outside of tests/live), read in full;
(c) a plugin that reports `all(...)` over nothing while the tests run (1,945 tests in two runs, among them all test files with `all()` that need no Docker or browser).
| Pattern | Hits | Result of reading |
|---|---|---|
| constant assertions, identical bodies | 0, 0 | |
| `>= 0`, nothing checked, raises(Exception) | 1, 1, 1 | test_sandbox_docker:167 is empty of meaning; test_usual_names_are_accepted is fine (no exception is the check); test_agent_recovery:104 catches BaseException, but the state afterwards is checked |
| `or` in an assertion | 26 | 3 cannot fail: test_orchestration:70 and :80, test_agent_review:172 |
| `all(...)` | 43 | 1 is always empty and matters: test_rc6_review_context:303. test_web_security:137 is empty because the list is rightly empty |
| assertion only under if/except | 65 | test_rc5_review_state:281 (b11) is fragile, its branch is taken today |
| except: pass | 10 | each checks a state afterwards |
| monkeypatch / patch / mocks | 183 | mostly faults that are injected (fsync, disk full, clock, name lookup) and HTTP PATCH calls; little is replaced that is under test |
| private attributes | 125 in 84 functions | about 4 % of the functions know internals; these break at a refactoring |
| sleep | 49 in 41 functions | mostly waiting for a condition; see section 6 |
Sample of 51: 45 check behaviour at a public place (HTTP, command line, function of a module) with exact values; 2 drive private methods of the agent (test_agent_recovery:96, test_rc6_review_context:280);
2 look for text in source files (test_rc8_review_interface:49, test_rc7_deployment_files:72; 33 test files read files in some way); 1 is a browser walk whose checks are in its script; 1 depends on speed (test_rc4_review_fixes:394, event loop pause < 0.5 s). None was a tautology.

xfail: 2, both `strict=True`, both in tests/unit/test_grounding_rc5.py:112 and :117, each with one sentence. They are isolated: each covers one wording, not a group of parameters. Run with `--runxfail` both still fail for the stated reason.
Documented in docs/rc5/KNOWN_LIMITATIONS.md no. 14. One is a wrongly confirmed value ("How long is the long course?"), one a right answer that is withheld.

Skips: 3 in my runs (2 shellcheck, 1 a real model file). Others depend on git, Docker, Node/Playwright, user namespaces. See the findings on Docker and on six browser tests. CI has no job with Python 3.13, no random order and no limit of time per test
(only faulthandler_timeout). test_secret_scan::test_this_repository_is_clean fails outside of a git checkout (traceback of git) instead of being skipped.

## Mutation testing

**Planned 194 mutants by hand in 21 areas (review/rc10a/review/rc10a/repro/tests/tests/mutants.py), executed 80.** Order: the areas take turns (position i/n of each area), fixed before the run; the first 80 were taken when the time was limited, whatever they showed. 114 were not run.
Per mutant: first the 2 closest test files, then the rest of its group (3 to 10 files); survivors again with 2 to 13 further files that mention the subject; at last all survivors of that together against the whole suite without Docker, browser, live and speed tests.
| Result | Number |
|---|---|
| killed by the closest files / by further files / only by the whole suite | 46 / 4 / 1 = 51 |
| equivalent (read by hand) | 3: P01 (control), N06 (is_global is already False for 2002::/16 in Python 3.11, 3.12 and 3.13), H04 (set again in line 486; both lines together are caught) |
| survived everything | **26 of 77** (34 %) |

Each survivor is real: review/rc10a/repro/tests/test_for_survivors.py has a test for each that passes with the baseline and fails with the mutant (review/rc10a/repro/tests/check_survivors.py; F04, D04 and the others all "caught"). So the source is right and only unprotected.
Killed without exception: agent/service.py 4 of 4, sandbox/spec.py 4 of 4, ops/restored.py 3 of 3, evaluation/grading.py 3 of 3, core/connections.py 2 of 2. Costs 7 of 9. Weak: ops/backup.py 2 of 6, auth/service.py 1 of 3, api/middleware.py 1 of 3, retrieval/chunking.py 1 of 3.
With 2 to 9 mutants per file these are hints and no measurement. The mutants were chosen by a reader who looked for important lines, so 66 % is not comparable with scores of tools that change every operator.
Limits: mutants applied together could hide each other; Docker and browser tests did not run against them.

| Id | Place | Without this line | Remark |
|---|---|---|---|
| B01 | ops/backup.py:106 | missing references are not noticed | foreign keys are on, so such records should not arise |
| D01 | workspace/patches.py:136 | a hunk may be applied before the one in front of it | only for diffs whose hunks are out of order; text would be doubled |
| S03 | retrieval/search.py:237 | names of symbols do not count | ranking of code |
| J02 | workers/broker.py:128 | a worker outlives its enrollment | no other line limits it |
| A02 | auth/service.py:95 | disabled accounts can sign in | login says 200; get_session still refuses at the next request (second line) |
| W02 | api/middleware.py:86 | a request without a Host passes | no test sends a request without a Host |
| B03 | ops/backup.py:309 | links out of the workspace are kept | the only link that the tests expect to be refused has an absolute target |
| K02 | retrieval/chunking.py:59 | passages do not overlap | context at the borders of passages |
| X02 | core/redaction.py:102 | .SSH/ is no place of secrets | only for unusual spelling |
| C05 | providers/costs.py:112 | pictures are not counted before a request | estimate for budgets too low with pictures |
| J03 | workers/broker.py:163 | workers of a withdrawn token go on | only line that stops a stale worker |
| H03 | core/chat.py:299 | attachments of another project | the class of the file still counts, so nothing goes to a forbidden provider |
| Q03 | db/database.py:107 | a replaced file is not noticed | detects a volume that went away |
| G05 | agent/acceptance.py:409 | tests that always pass are used | whole file is asked again instead of one test taken out |
| A03 | auth/service.py:125 | sessions do not end after a pause | only line that ends an idle session |
| W03 | api/middleware.py:109 | no limit for the body of PATCH | the tests check the limit with other methods |
| B05 | ops/backup.py:354 | rests of failed uploads are in the backup | space only |
| S07 | retrieval/search.py:321 | cosines are too large by a ninth | the shown score; the order is the same |
| K03 | retrieval/chunking.py:79 | # in code blocks is a heading | heading shown with a passage |
| X03 | core/redaction.py:115 | **** is redacted | readability only |
| C08 | providers/costs.py:230 | ended requests stay among the open ones | an entry too much in the memory; ids are never used again |
| S08 | retrieval/search.py:337 | the least score takes everything | off by default (0.0) |
| G02 | agent/arbiter.py:116 | 3.14 equals 3.1 | arbiter could call a wrong expected number right |
| B06 | ops/backup.py:384 | no second try if files changed | a backup could hold a half-changed tree without a word |
| D04 | workspace/patches.py:592 | binary files are patched | text with NUL bytes that is valid UTF-8 |
| F04 | workspace/safefs.py:141 | a file that grows while it is read is given in part | size is checked before; race only |

All 80 with the test that killed them: mutation_results.json.

## Tests that depend on the speed of the computer

* test_rc8_review_providers.py:362 [piece1]: 8.1 s alone at load 4, 15 s at load 16, limit 20 s; failed in 2 of 9 runs. See findings.
* 18 limits on elapsed time in 14 test files (`grep "monotonic() - .* <"` and similar), the tightest: test_audit_rc2_security:510 (0.4 s), test_rc4_third_review:45 (0.5 s), test_rc4_review_fixes:394 (pause of the event loop 0.5 s), test_audit_rc2_reliability:57 and :66 (1 s). None failed in my runs.
* `docker_available()` waits 10 s; after that Docker tests are skipped.

## Guard against network access

review/rc10a/repro/tests/netguard_gaps.py: connect, sendto, name lookups and asyncio are refused in this process and in normal children. Not covered: `sendmsg`, Python with -I or -S, programs in other languages. Run D shows that this quarter of the suite needs no other computer.

## Not examined

114 of the 194 mutants; Docker and browser tests against mutants; order of the other 80 % of the files; the browser scripts (*.cjs) as code; tests/live and tests/perf; coverage by lines; Turkish locale; ARM64; JavaScript, shell and worker code were not mutated.
