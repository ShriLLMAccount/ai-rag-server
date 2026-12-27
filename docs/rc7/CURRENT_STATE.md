# RC7 at a glance

**Now:** data safety, backup, restore and upgrade are done and tested; next is the operator tool `airagctl` and the migration drill.

| | |
|---|---|
| Branch | `claude/relaxed-allen-nysc12`, started from RC6 `8ec0a6cbb4e996b3515aec220041eafabee4740a` |
| Done | [baseline audit](BASELINE_AUDIT.md), [plan](IMPLEMENTATION_PLAN.md); locks on the data directory, crash-safe restore, complete backups, hold after a restore, upgrade on a copy; locked dependencies |
| Next | `airagctl` (deployment tool), migration drill A → B → C, resilience tests, dashboard, benchmarks, long run, reviews |
| Running measurements | none |
| Blockers | none |

## How to resume

1. Read this page, then the last section of [WORK_LOG.md](WORK_LOG.md).
2. `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; start Docker; `docker build -t airag-sandbox:latest sandbox/` (behind a proxy see [../rc6/HANDOFF.md](../rc6/HANDOFF.md)).
