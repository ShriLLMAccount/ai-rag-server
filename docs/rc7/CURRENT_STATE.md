# RC7 at a glance

**Now:** the first long run (5 hours) ended in order and led to three corrections ([STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md)). A second one with the corrected image is under way, from 2026-12-28 03:04 to about 08:05 UTC. Then only reports are left. A word between two pairs of `@` in a report is a place where a result will stand.

| | |
|---|---|
| Branch | `claude/relaxed-allen-nysc12`, started from RC6 `8ec0a6cbb4e996b3515aec220041eafabee4740a` |
| Done | [audit](BASELINE_AUDIT.md), [plan](IMPLEMENTATION_PLAN.md); data safety; `airagctl`; migration and upgrade drills from RC5, RC6 and RC7 data; faults; administration page; systemd units; CI with installation, move and upgrades on x86-64 and ARM64; seven reviews with their corrections |
| Last commit with a complete green CI run | `08ad0fd` (seven jobs, both architectures) |
| Next | when the second long run has ended: [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md), its places in [RC7_READINESS_REPORT.md](RC7_READINESS_REPORT.md) and [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); CI of the last commit; clean up |
| Running measurements | `scripts/stability.py --hours 5 --restart-every 200`, application code of `0da021f`. If it was interrupted, the same command goes on with a new segment |
| Blockers | none |

## How to resume

1. Read this page, then the last section of [WORK_LOG.md](WORK_LOG.md).
2. `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`; start Docker; `docker build -t airag-sandbox:latest sandbox/` (behind a proxy see [../rc6/HANDOFF.md](../rc6/HANDOFF.md)).
3. `docker build -t airag:local .`, then
   * `python scripts/migration_drill.py --image airag:local --work /tmp/drill` (two minutes),
   * `python scripts/upgrade_drill.py --old IMAGE_OF_AN_OLDER_VERSION --new airag:local --work /tmp/upgrade` (four minutes),
   * `python scripts/stability.py --image airag:local --work /tmp/stability --hours 5` (can be stopped and continued; gaps are recorded as gaps).
