# RC7 at a glance

**Now:** three long runs of five hours have ended ([STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md)). After the last one only the sign-in was changed (`ac433a6`). All tests and drills passed again with that code. A short mixed run with the final image is under way.

| | |
|---|---|
| Branch | `claude/relaxed-allen-nysc12`, started from RC6 `8ec0a6cbb4e996b3515aec220041eafabee4740a` |
| Done | [audit](BASELINE_AUDIT.md), [plan](IMPLEMENTATION_PLAN.md); data safety; `airagctl`; migration and upgrade drills from RC5, RC6 and RC7 data; faults; administration page; systemd units; CI with installation, move and upgrades on x86-64 and ARM64; seven reviews with their corrections |
| Last commit with a complete green CI run | `a7f02ac` (seven jobs, both architectures), with the final application code |
| Next | results of the repetition into [TEST_RESULTS.md](../TEST_RESULTS.md), [MIGRATION_TEST_REPORT.md](MIGRATION_TEST_REPORT.md) and [results/](results/); a short mixed run with the final image; CI of the last commit; clean up |
| Running measurements | none that takes hours |
| Blockers | none |

## How to resume

1. Read this page, then the last section of [WORK_LOG.md](WORK_LOG.md).
2. `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; start Docker; `docker build -t airag-sandbox:latest sandbox/` (behind a proxy see [../rc6/HANDOFF.md](../rc6/HANDOFF.md)).
3. `docker build -t airag:local .`, then
   * `python scripts/migration_drill.py --image airag:local --work /tmp/drill` (two minutes),
   * `python scripts/upgrade_drill.py --old IMAGE_OF_AN_OLDER_VERSION --new airag:local --work /tmp/upgrade` (four minutes),
   * `python scripts/stability.py --image airag:local --work /tmp/stability --hours 5` (can be stopped and continued; gaps are recorded as gaps).
