# RC7 at a glance

**Now:** the first long run (5 hours, from 2026-12-27 21:41 UTC) found that the memory grows by 40 MB per hour. The cause is corrected ([WORK_LOG.md](WORK_LOG.md), last section). A second long run with the corrected image comes next, then only reports are left. A word between two pairs of `@` in a report is a place where a result will stand.

| | |
|---|---|
| Branch | `claude/relaxed-allen-nysc12`, started from RC6 `8ec0a6cbb4e996b3515aec220041eafabee4740a` |
| Done | [audit](BASELINE_AUDIT.md), [plan](IMPLEMENTATION_PLAN.md); data safety; `airagctl`; migration and upgrade drills from RC5, RC6 and RC7 data; faults; administration page; systemd units; CI with installation, move and upgrades on x86-64 and ARM64; seven reviews with their corrections |
| Last commit with a complete green CI run | `60f83f6` (seven jobs, both architectures) |
| Next | build the corrected image; second long run, `--hours 5 --restart-every 200`, so that the memory is seen for three hours without a restart; then [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md), its places in [RC7_READINESS_REPORT.md](RC7_READINESS_REPORT.md) and [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); CI of the last commit; clean up |
| Running measurements | first long run until about 02:45 UTC, application code of `01e6b0d`; then the second one. If it was interrupted, the same command goes on with a new segment |
| Blockers | none |

## How to resume

1. Read this page, then the last section of [WORK_LOG.md](WORK_LOG.md).
2. `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; start Docker; `docker build -t airag-sandbox:latest sandbox/` (behind a proxy see [../rc6/HANDOFF.md](../rc6/HANDOFF.md)).
3. `docker build -t airag:local .`, then
   * `python scripts/migration_drill.py --image airag:local --work /tmp/drill` (two minutes),
   * `python scripts/upgrade_drill.py --old IMAGE_OF_AN_OLDER_VERSION --new airag:local --work /tmp/upgrade` (four minutes),
   * `python scripts/stability.py --image airag:local --work /tmp/stability --hours 5` (can be stopped and continued; gaps are recorded as gaps).
