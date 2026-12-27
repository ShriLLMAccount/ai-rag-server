# RC7 at a glance

**Now:** everything is implemented; measurements, the long run, reviews and the regression are under way.

| | |
|---|---|
| Branch | `claude/relaxed-allen-nysc12`, started from RC6 `8ec0a6cbb4e996b3515aec220041eafabee4740a` |
| Done | [audit](BASELINE_AUDIT.md), [plan](IMPLEMENTATION_PLAN.md); data safety; `airagctl`; migration drill from RC5, RC6 and RC7 data; faults; administration page; systemd units; CI with installation and move on x86-64 and ARM64 |
| Next | benchmarks → [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md); upgrade drill; long run → [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md); seven reviews; regression on Python 3.11, 3.12, 3.13; readiness report |
| Running measurements | `scripts/bench_server.py` and `scripts/bench_scale.py`, RC6 and RC7 by turns |
| Blockers | none |

## How to resume

1. Read this page, then the last section of [WORK_LOG.md](WORK_LOG.md).
2. `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; start Docker; `docker build -t airag-sandbox:latest sandbox/` (behind a proxy see [../rc6/HANDOFF.md](../rc6/HANDOFF.md)).
3. `docker build -t airag:local .`, then
   * `python scripts/migration_drill.py --image airag:local --work /tmp/drill` (two minutes),
   * `python scripts/upgrade_drill.py --old IMAGE_OF_AN_OLDER_VERSION --new airag:local --work /tmp/upgrade` (four minutes),
   * `python scripts/stability.py --image airag:local --work /tmp/stability --hours 5` (can be stopped and continued; gaps are recorded as gaps).
