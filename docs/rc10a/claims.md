# Claims in the documents, compared with the program

94 claims from README, CHANGELOG, docs/rc9, PROJECT_STATUS, KNOWN_ISSUES, SECURITY_MODEL, DEPLOYMENT and others: 69 supported, 8 contradicted, 9 stale or only partly true, 8 not verified here.
*run*: executed for this review; *code*: read; *count*: counted by a script; *search*: nothing found in the whole tree. "Supported" by *code* means that the program is written so, not that it was seen to work.

| # | Where | Claim | Verdict | Evidence |
|---|---|---|---|---|
| 1 | README | All parts bind to loopback; UI 8080, worker API 8081 | supported | code: config defaults; compose publishes 127.0.0.1 only |
| 2 | README | No default credentials; passwords have at least 12 characters | supported | code: auth/passwords.py:19 |
| 3 | README | Sandbox disabled by default | supported | run: Settings().sandbox.backend = disabled |
| 4 | README | Default search uses hash vectors, not semantic | supported | run: default embedder = hash; the page says so |
| 5 | README | 29 deterministic scenarios | supported | count: SCENARIOS has 29 |
| 6 | README | 20 journeys through the real application in a browser | stale or only partly true | count: 20 tests = 19 walks and one test with the 20 journeys A to T (23 steps) |
| 7 | README | OpenRouter with free models only / "OpenRouter (free only)" | contradicted | code: may_cost = true is accepted for OpenRouter and shown in providers.toml.example:80; true for RC8 |
| 8 | README | Every statement is marked as confirmed or not (assisted) | not verified here | the check compares words; documented elsewhere as experimental. The reviewer of grounding covers it |
| 9 | README | One switch cuts every connection to the outside | supported | run: 140 tests including test_rc9_connections pass; code: providers, git, research, sandbox network ask Connections |
| 10 | README | unknown cost is never shown as zero | supported | run: test_rc9_costs |
| 11 | README | Agent works in a copy; the result is applied after approval | supported | code: agent/workcopy, _decide_final |
| 12 | README | A task's tests are written before the change | supported | code: role acceptance_author runs first; can be left out by the user (documented) |
| 13 | README | No build step, vanilla ES modules | supported | count: 33 modules, all imports resolve |
| 14 | README | Python 3.11+, 3.12/3.13 tested | supported | own runs on 3.12; the numbered SQL parameters that 3.12 warns about also work on 3.14.11 (tried) |
| 15 | README | "Status and evidence" links | supported | run: 723 relative links in 181 files, 0 broken, anchors included |
| 16 | README | CI covers lint, 3.11/3.12, Docker, browser, image, move on both architectures | supported | code: 7 jobs in ci.yml; the runs themselves not visible here |
| 17 | README | No independent review has taken place | supported | consistent everywhere; this review is the first |
| 18 | CHANGELOG | Schema goes from 9 to 18 | supported | count: 18 migrations, 0010 to 0018 new |
| 19 | CHANGELOG | A cloud provider gets no request until costs are decided | supported | run: test_rc9_costs; code: costs.decide in the gate |
| 20 | CHANGELOG | PDF and Office files are read in a limited process | supported | code: parsers.py:271-309 (RLIMIT_CPU, FSIZE, AS, time) |
| 21 | CHANGELOG | max_cost_usd of a review holds | supported | code: runner.py:789 passes it to the gate; run: test_rc9_reviews |
| 22 | CHANGELOG | Unknown keys in a provider entry are refused | supported | code: CONFIG_KEYS in the API; file entries are switched off |
| 23 | CHANGELOG | airag eval, airag_fit.py exist | supported | code; run: test_rc9_fit |
| 24 | READINESS 1 | 3 B model 10 of 14, 1.7 B model 5 of 14 | supported | the same in EVALUATION_RESULTS and in results/*.json file names; not repeated |
| 25 | READINESS 4 | RC9 has 3,887 tests | supported | run: pytest --collect-only = 3,887 |
| 26 | READINESS 4 | 3,851 passed + 14 skipped + 2 expected = without browser | supported | arithmetic: 3,867 + 20 = 3,887 |
| 27 | READINESS 4 | All seven CI jobs passed on 8cb16c8 | not verified here | no access to GitHub |
| 28 | READINESS 4 | Later commits change documents only | supported | git: files changed after 8cb16c8 checked in the local history |
| 29 | READINESS 4 | Two expected failures, known gaps of the statement check | supported | count: 2 xfail(strict) in test_grounding_rc5.py |
| 30 | READINESS 4 | 92 of 92 and 34 of 34 move checks | not verified here | the reviewer of operation covers it |
| 31 | READINESS 5 | Models graded by rules, one run, temperature 0 | supported | EVALUATION_RESULTS says the same |
| 32 | READINESS 6 | Image 1,737 MB | stale or only partly true | on another base; here 1,604 MB; with python:slim far smaller. The table in PERFORMANCE_COMPARISON says so, the report does not |
| 33 | READINESS 6 | 21 packages | stale or only partly true | count: 20 packages, 21 pins (numpy twice, for two Python versions) |
| 34 | READINESS 6 | Memory 82 / 115 MB | not verified here | the reviewer of performance covers it |
| 35 | READINESS 7 | No open defect is known that loses data or sends private text | not verified here | a statement about knowledge; the removed provider (CLAUDE-006) sends private text after its entry was deleted |
| 36 | READINESS 8 | No dependency added; same list as RC8 | supported | git: pyproject.toml dependencies of a2778e1 and 9b72d87 are equal |
| 37 | READINESS 8 | What worked in RC8 is read as before, one exception | not verified here | not tried beyond the upgrade tests |
| 38 | READINESS 9 | Real models ran on x86-64 only | supported | consistent in all documents |
| 39 | KNOWN_LIMITATIONS 3 | No real model above 2 billion parameters in this version | contradicted | READINESS 1 and 5: one with 3 billion was measured |
| 40 | KNOWN_LIMITATIONS 10 | In a sandbox container there is no network at all | stale or only partly true | true by default; allow_network = true and a request with network give a bridge (spec.py:57) |
| 41 | KNOWN_LIMITATIONS 18 | Only whole files of a change can be accepted | supported | code: paths in _decide_patch, patches.split |
| 42 | KNOWN_LIMITATIONS 23 | Search in conversations folds only A to Z | supported | code: SQL LIKE |
| 43 | KNOWN_LIMITATIONS 30 | One process, SQLite, no groups | supported | code: .server.lock is exclusive |
| 44 | KNOWN_LIMITATIONS 31 | No way back except the backup | supported | code: migrations forward only; _recovery_point |
| 45 | KNOWN_LIMITATIONS 25 | Scans are listed as "no text found" | supported | code: ParseSkip in parsers.py:197 says so in other words |
| 46 | COST_CONTROLS | Price list not older than 60 seconds | supported | code: PRICE_MAX_AGE_S = 60 |
| 47 | COST_CONTROLS | free_only: one request of an account at a time | supported | run: test_rc9_costs |
| 48 | COST_CONTROLS | Stops after three requests of unknown cost | supported | code: UNKNOWN_LIMIT = 3, unknown_cost_limit 1 to 1000 |
| 49 | COST_CONTROLS | The record is written before the request; the HTTP client refuses a request without one | supported | code: costs.py:297, openai_compatible.py:510 |
| 50 | COST_CONTROLS | max_price zero goes with every free_only request | supported | code: openai_compatible.py:851 |
| 51 | COST_CONTROLS | OpenRouter is asked afterwards for the cost of a cancelled answer | supported | code: openai_compatible.py:549; never against the real service |
| 52 | COST_CONTROLS | Lists every 2 minutes only for own servers or background_checks | supported | code: registry.py:692, 699 |
| 53 | COST_CONTROLS | The stricter of configuration and interface applies | supported | code: Connections.mode |
| 54 | COST_CONTROLS | Network of the sandbox stops in offline mode | supported | code: ExecutionService._offline |
| 55 | COST_CONTROLS | A provider switched off or deleted gets nothing more, also if a request waits | supported | code: providers.approved at the time of use. Does not hold for deletion from the file (CLAUDE-006) |
| 56 | COST_CONTROLS | Telemetry, update checks do not exist | supported | search: none; the setting telemetry is dead |
| 57 | COST_CONTROLS | A restore does not switch offline mode off; costs still count | supported | code: restored.carry_over |
| 58 | ACCEPTANCE | 23 of 23 steps | not verified here | not run here (the reviewer of the interface runs the browser) |
| 59 | EVALUATION | Six sets; three splits | supported | count: 6 dataset.json; test_the_built_in_sets |
| 60 | EVALUATION | Grading rules version rules/4 | supported | code: service.py:51 |
| 61 | HANDOFF rc9 | Every new route needs a line in the authorization matrix | supported | run: the matrix passes and takes its routes from OpenAPI |
| 62 | HANDOFF rc9 | aio.wait_for is used instead of asyncio's | supported | search: no asyncio.wait_for outside aio.py |
| 63 | HANDOFF rc9 | pytest-xdist is not a dependency | supported | pyproject.toml |
| 64 | HANDOFF rc9 | New code that changes files goes through safefs | supported | code: patches, workspace, archives; git runs itself |
| 65 | CURRENT_STATE | Findings of reviews that are open: none | not verified here | not provable here |
| 66 | FEATURE_MATRIX | All named tests and walks exist | supported | run: 34 names, 34 found |
| 67 | FEATURE_MATRIX | Settings of a project: name, class, providers, test command | supported | code: PATCH /projects, routing.js |
| 68 | PROJECT_STATUS | Compose caps the application at 6 GB and 3 CPUs | contradicted | compose.yaml:72: cpus ${AIRAG_CPUS:-0} = no limit; init writes a number for the machine |
| 69 | PROJECT_STATUS | Broker 512 MB | supported | compose.yaml:120 |
| 70 | PROJECT_STATUS | Sandbox 2 GB, 2 CPUs, 256 processes, 120 s; ceilings 6 GB, 3 CPUs, 30 min; one at a time | supported | run: all eight defaults match; init lowers the memory ceiling |
| 71 | PROJECT_STATUS | No interactive terminal | supported | search: no route |
| 72 | PROJECT_STATUS | Pinecone not implemented | supported | search: none |
| 73 | KNOWN_ISSUES 7 | Ollama and vLLM were never run | contradicted | for Ollama: PROJECT_STATUS and rc8/LOCAL_INFERENCE say real server and models |
| 74 | KNOWN_ISSUES 31 | Ollama was never contacted | contradicted | the same |
| 75 | KNOWN_ISSUES 24 | Backups are consistent per file, not of one point in time | stale or only partly true | since RC7: VACUUM INTO, comparison before and after, repeated on a change; the changed files are named |
| 76 | KNOWN_ISSUES 25 | synchronous=NORMAL; a power cut can lose the last transactions | contradicted | database.py:73 FULL since RC7 (7f52600); NORMAL only while the index is written |
| 77 | KNOWN_ISSUES 22 | Keys only as Authorization: Bearer | stale or only partly true | Gemini gets x-goog-api-key; true for the OpenAI-compatible adapter |
| 78 | KNOWN_ISSUES 14 | The editor is a textarea | supported | code: code.js, editor.js |
| 79 | KNOWN_ISSUES 1 | Only the broker has the Docker socket | supported | compose.yaml: no such volume at the application |
| 80 | SECURITY_MODEL | A test drives all 64 routes with identifiers | stale or only partly true | count: 144 of 204 now; the test takes all of them, so the document says too little |
| 81 | SECURITY_MODEL | Prompts are logged if log_prompts = true | contradicted | nothing reads it (CLAUDE-008) |
| 82 | SECURITY_MODEL | Cookie HttpOnly, SameSite=Strict; 168 h and 24 h; 5 failures in 5 minutes | supported | code and defaults |
| 83 | SECURITY_MODEL | CSP script-src 'self', no innerHTML | supported | code: middleware.py:14; search: none |
| 84 | SECURITY_MODEL | scrypt N = 2^15 | supported | code: passwords.py:13 |
| 85 | SECURITY_MODEL | Clone only from allowed hosts, protected branches cannot be pushed | supported | code: defaults github.com; main, master, release/* |
| 86 | SECURITY_MODEL | CI without third-party actions | supported | search: no uses: |
| 87 | DEPLOYMENT | Environment overrides the TOML file | supported | run: load_settings; under Compose the file's [sandbox] backend is overruled too (CLAUDE-009) |
| 88 | DEPLOYMENT | A warning at the start if a public URL is set without trusted proxies | supported | code: config.py:407 |
| 89 | DEPLOYMENT | init allows a command a quarter of the memory | supported | code: airagctl:386 |
| 90 | DEPLOYMENT rc7 | .env.example explains every variable | contradicted | count: 9 of 107 settings |
| 91 | DEPLOYMENT rc7 | Commands of airagctl named in the guides exist | supported | compared with airagctl help |
| 92 | DEPLOYMENT rc7 | check-config before a restart finds mistakes | stale or only partly true | finds wrong names and types, not values that cannot work (CLAUDE-007) |
| 93 | AGENTS | Layout of the backend | stale or only partly true | agent/, grounding/, evaluation/, research/ are missing: 21,605 of 47,620 lines |
| 94 | THIRD_PARTY | All packages of the lock file are listed | supported | compared by name |
