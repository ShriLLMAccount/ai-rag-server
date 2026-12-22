# Runbook: tidewell ingest stalled or lagging

Applies to: tidewell on marl-01. For anything about re-publishing old readings, see the last section.
Owner: ingest

## When this fires

`TidewellLagHigh` pages when the backlog on `tide.raw` stays above 9,000 messages for 10 minutes. The threshold used to
be 40,000; it was lowered after the March 2025 backlog because nobody was told until customers rang.

`TidewellSpoolFilling` is the second alert that ends up here. It fires at 70 percent of the spool limit.

## First five minutes

1. Open the *Ingest* board in mooringwatch and check whether all harbours are affected or just one.
2. One harbour only: look at its tunnel on marl-01 (`ip -s link show tunN`). A dead tunnel is the carrier's problem. Mute
   the harbour's buoys, open a carrier ticket and stop here.
3. All harbours: check that lanternq on silt-03 accepts connections. If it does not, go to "Queue is down".
4. Look at the last 200 log lines on marl-01 and search for a `TW-E` code.

## Error codes

| Code | Meaning | What to do |
|---|---|---|
| TW-E31 | spool limit reached, new readings are being refused | free space or drain, see below |
| TW-E34 | the buoy's clock is more than 8 minutes away from ours | reading is quarantined; ask the harbour to resync the unit |
| TW-E38 | payload does not match its checksum | usually radio noise, ignore below 1 percent |
| TW-E52 | lanternq refused the login | the service account was rotated; redeploy to pick up the new one |

## Restarting

```
tfctl restart tidewell
```

A restart is safe, the spool survives it. Do not do it more than twice in an hour, though. Every restart polls all buoys
at once, and the carrier answers that with throttling, which looks exactly like the original problem.

## Draining before maintenance

```
tfctl drain tidewell --keep-spool --wait 180
```

`--keep-spool` leaves unsent readings on disk so that they go out after the next start. Without a spool option the command
refuses to run. The other one, `--purge-spool`, deletes them and exists only for test machines.

## Queue is down

tidewell keeps polling and writes to the spool. At normal volume the spool lasts for about 19 hours, so there is no need
to rush. Fix lanternq first, following the platform team's notes, then watch the spool empty itself. Expect the lag graph
to look alarming while it does.

## Things that look bad but are not

- A saw-tooth in the lag graph every 45 seconds. That is the poll cycle.
- `wrackholm-02` reported as missing. It is on shore for the winter.
- Short lag spikes at 02:40 UTC, when tidemark starts its nightly run on the same queue host.

## Afterwards: filling the gap

If readings were lost for more than 15 minutes, ask forecast to start a replay with tidewell-replay. They need the start
and end time in UTC and the list of harbours. The replay refuses to start while the queue is still behind.

## Related incidents

- INC-0412, March 2025: slow buoys at Corriemar, see the postmortem.
- INC-0437, August 2025: reports missing for Port Anstey Mor. Handled by forecast; mentioned here only because the first
  page came from `TidewellLagHigh`.
