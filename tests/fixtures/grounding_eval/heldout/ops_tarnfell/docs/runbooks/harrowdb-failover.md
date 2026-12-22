# Runbook: harrowdb failover (version 3)

Owner: platform
Approved: 2025-05-20
Replaces: `archive/harrowdb-failover-2023.md`

## Before you start

- Two people are required. One types, the other reads the steps aloud and keeps the clock. The second person does not have
  to be from platform.
- Fail over when silt-01 is dead, or when it has been unhealthy for more than 6 minutes and nobody has a better idea. Do
  not fail over for a slow query.
- Tell the *tide-ops* channel before step 1, not after step 5.

## Checks

| Check | How | Go if |
|---|---|---|
| Replica alive | `tfctl db status silt-02` | `role=replica state=streaming` |
| Replication lag | `tfctl db lag silt-02` | 25 seconds or less |
| Disk on silt-02 | `df -h /srv/harrow` | more than 15 percent free |
| No backup running | `stowctl jobs` | nothing with `harrowdb` in it |

If the lag is higher, wait and check again. If silt-01 is gone for good and the lag no longer shrinks, promoting means
losing the difference. That decision belongs to Corwin Baptie, or to his deputy when he is away, not to whoever is on call.

## Steps

1. Stop writers: `tfctl stop tidemark tidewell-replay quillgate-admin`. The gateway and tidewell can keep running.
2. Fence the old primary: `tfctl db fence silt-01`. If the machine does not answer, switch off its outlet on the rack A
   power strip.
3. Promote: `tfctl db promote silt-02 --confirm-lag`.
4. Move the alias: `tfctl dns point db silt-02`. The alias has a lifetime of 30 seconds.
5. Start the writers again in this order: quillgate-admin, tidemark, tidewell-replay.
6. Run `tfctl db smoke`. It writes and deletes one row in `ops_probe`.

Customers see stale tide tables, not errors, while this is going on. In the last three exercises the whole procedure took
between 3 and 5 minutes.

## After the failover

- The former primary must not simply be started again. It has to be rebuilt as a replica from a fresh copy, which is done in
  working hours by platform.
- Until then there is no replica. Set the *single database* banner in mooringwatch so that nobody plans risky work.
- tidewell-replay reads from silt-02 directly. Its configuration needs a change if a replay is due before the rebuild.
- Write down the times. If customers could have noticed, a postmortem is due within 5 working days.

## Do not

- Do not promote with `--force`. The option skips the lag check and is there for the exercise environment.
- Do not point the alias back "just to test".

## History

| Version | Date | Change |
|---|---|---|
| 3 | 2025-05-20 | `tfctl` replaces the shell scripts, stricter lag limit, second person required |
| 2 | 2023-04-11 | first version with a streaming replica |
| 1 | 2021-09-02 | restore from backup, no replica |
