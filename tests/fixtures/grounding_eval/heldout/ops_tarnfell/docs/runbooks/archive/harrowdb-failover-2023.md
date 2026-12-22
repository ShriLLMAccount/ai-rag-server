# harrowdb failover (version 2)

> SUPERSEDED on 2025-05-20 by version 3 in the parent folder. Kept because two old postmortems link here.

Owner: platform
Approved: 2023-04-11

## Preconditions

- One person can do this alone.
- The replica may be behind by up to 90 seconds. Forecast data can be recomputed, so a small loss is acceptable.
- You need a root shell on both machines.

## Steps

1. Log in to silt-02 and run `/opt/harrow/bin/lag.sh`. Continue if the number is within the limit above.
2. On silt-01 run `/opt/harrow/bin/stop_primary.sh`.
3. On silt-02 run `/opt/harrow/bin/promote_standby.sh`.
4. Edit the hosts files on marl-01, marl-03 and fen-03 so that `db` points at silt-02.
5. Restart every service that uses the database.
6. Wait 15 minutes, then check the dashboards.

Expected interruption: 20 to 25 minutes, most of it spent editing hosts files.

## Known problems

- `stop_primary.sh` hangs when a backup is running. Kill the backup first.
- After step 4 somebody always forgets fen-03.
- ebbtable needs a cache flush after the switch or it shows yesterday's tables.
