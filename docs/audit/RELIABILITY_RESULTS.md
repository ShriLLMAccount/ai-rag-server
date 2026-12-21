# Reliability results (RC2 audit)

What was exercised, how, and what it showed. "Kind" says what actually ran: **real process** (an `airag serve`
subprocess), **real HTTP** (uvicorn on loopback), **real SQLite file**, **real Docker**, **in-process** (FastAPI
TestClient, no network), **injected fault** (a test replaces one function/transport to create the failure). All on the
dev container (Python 3.13); nothing here ran on the target laptop, a GPU, or a live provider.

## Scenarios

| Area | Scenario | Kind | Result |
|---|---|---|---|
| Process | SIGKILL of the server during a streaming answer, restart on the same data dir | real process | DB integrity ok; user message intact; assistant message `interrupted` with a restart note; conversation usable again |
| Database | Writer blocked by another writer's transaction | real SQLite, 2 threads | waits (busy_timeout) then succeeds |
| Database | Blocker outlasts the timeout | real SQLite | `database is locked` after the timeout (bounded), data intact, integrity ok |
| Database | 8 threads × 50 concurrent inserts | real SQLite | 400/400 rows |
| Database | Migration whose 2nd statement fails | real SQLite | whole migration rolled back (no half-created table, version not recorded); retry after fixing succeeds |
| Indexing | Restart while `indexing` | in-process | state → `interrupted`; next index run completes (`idle`) |
| Backup | Backup while a workspace file changes / shrinks | injected fault | **defects found and fixed** (AUD-016): see FINDINGS |
| Backup | Restore of an archive whose DB is not a SQLite file (valid checksums) | real files | refused; existing data untouched; no `pre-restore-*`/staging leftovers |
| Disk | `ENOSPC` on workspace write / upload / document upload | injected fault | **defect found and fixed** (AUD-025): was an anonymous 500, now 507; partial upload file is removed |
| Config | bad port, bad sandbox backend, unknown TOML key | in-process | `ConfigError` with a specific message |
| Providers | stream cut off after partial output; empty 200 stream | injected transport | **defect found and fixed** (AUD-024): was reported as a *complete* answer |
| Providers | endless SSE line / error body / discovery body; runaway output | injected transport | **defects found and fixed** (AUD-014) |
| Providers | malformed `/models` JSON | injected transport | **defect found and fixed** (escaped as `JSONDecodeError`) |
| Providers | 4xx/5xx mapping, bounded retries, no retry after partial output, cancellation, timeouts | injected transport + loopback server | pre-existing tests (kept); pass |
| Workers | malformed messages (bad JSON, negative seq, non-string chunks, 2001 chunks, bad usage, bad lease id, unknown job, oversize body) | real HTTP | 4xx each (422/409/413), never 500; server stays healthy |
| Workers | two workers claim one job | real HTTP, 2 threads | exactly one `200`, one `204` |
| Workers | server restarts while a job is leased | real HTTP + real SQLite | worker token still valid; job `failed` ("application restarted"); late events get `cancel: true` (told to stop) |
| Workers | lease fencing, expiry/requeue, duplicates, cancellation, revocation | in-process + real HTTP | pre-existing tests (kept); pass |
| Workspace | interrupted/rolled-back patch apply, stale patches | in-process | pre-existing + **AUD-017 fixed** (edit between check and backup; honest rollback report) |
| Git | clone from a nonexistent remote, then a valid one | real git | first fails with an empty workspace; retry succeeds |
| Git | repo-config race with a running sandbox | real git + injected fault | **defect found and fixed** (AUD-006) |
| Sandbox | execution outgrowing the workspace quota; huge single file | real Docker | **defect found and fixed** (AUD-008) |
| Sandbox | cancellation of a running container | real Docker | container is removed (no orphan) |
| Sandbox | timeout, OOM, output cap, orphan cleanup, no network, read-only root | real Docker | pre-existing tests (kept); pass |
| Orchestration | optional reviewer fails; required fails → paused → resume; budget exhausted → resume; restart recovery | in-process | pre-existing tests (kept); pass; **AUD-018 fixed** (parallel steps overshot the budget) |

## Defects found in this pass

AUD-024 (truncated/empty stream stored as complete), AUD-025 (disk-full → anonymous 500), and the discovery-body
`JSONDecodeError` leak (AUD-014). Everything else listed above as "found" came from the security/consistency review
(see FINDINGS.md).

## Not tested / remaining failure modes

* **Power loss / OS crash.** SQLite runs WAL with `synchronous=NORMAL`: a crash cannot corrupt the database, but the
  last few committed transactions may be lost. A process kill (tested) loses nothing that was committed. Use
  `synchronous=FULL` if losing the last seconds of conversation text is unacceptable (not changed; throughput cost
  not measured).
* **SQLite itself running out of disk** (`sqlite3.OperationalError: database or disk is full`): not an `OSError`, so it is
  still an anonymous 500; the database remains consistent (transaction rolls back). Not tested.
* **Real network faults** (partitions, slow links, DNS failure to a real provider), long soak runs, memory growth over
  days, behaviour with thousands of conversations: not tested.
* **Docker daemon restart or kill failure** while a container runs (the broker's startup cleanup is tested; a failed
  `kill` is suppressed and the container could outlive an "ended" execution — the git/sandbox exclusion in AUD-006
  assumes a finished execution has stopped).
* **Notebook/Kaggle/Colab workers** and anything involving real accelerators or live providers.
* **Multi-instance deployments** are not supported (in-process rate limits, SQLite).
