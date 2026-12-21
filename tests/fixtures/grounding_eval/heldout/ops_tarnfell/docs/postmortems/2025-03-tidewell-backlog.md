# Postmortem: tidewell backlog, 11 March 2025 (INC-0412)

Status: closed
Author: Idris Pellow
Severity: 1
Duration: 6 h 20 min

## Summary

Buoys at Corriemar started answering slowly after a firmware change by the manufacturer. tidewell gave up on them after
5 seconds, retried, and tied up its workers. Readings from all harbours fell behind. Tide levels shown to customers were
up to five hours old. Three harbours called us, and that is how we found out.

## Impact

- Live levels stale for all harbours between 04:10 and 10:30 UTC.
- 3 customers affected badly enough to complain: Corriemar, Skelbeck and Port Anstey Mor.
- 145,000 messages had to be replayed afterwards.
- No reading was lost for good. The spool on marl-01 reached 31 GiB of its limit.

## Timeline (UTC)

| Time | Event |
|---|---|
| 04:10 | The first Corriemar buoy comes back with the new firmware, answers take 8 to 10 seconds |
| 05:25 | All 14 Corriemar buoys updated, tidewell workers permanently busy |
| 08:05 | The harbour master at Skelbeck phones: "the tide has not moved since breakfast" |
| 08:12 | Incident opened, primary on call joins |
| 08:40 | tidewell restarted, no improvement |
| 08:55 | Second restart. The carrier starts to throttle us, which makes it worse |
| 09:35 | Slow answers from Corriemar spotted in the debug log |
| 09:50 | Read timeout raised from 5 to 12 seconds and deployed |
| 10:30 | Backlog gone, live levels current |
| 14:00 | Replay for the gap started by forecast |

## Root cause

The read timeout was shorter than the time the new buoy firmware needs. Because every timeout was retried seven times, one
slow harbour could occupy all workers.

## Contributing factors

- The lag alert was set to 40,000 messages. We peaked just under 39,000.
- The manufacturer's change notice went to a mailbox of someone who left in 2023.
- Restarting felt like progress and was not.

## What went well

- The spool did its job.
- The replay worked the first time, which surprised everyone.

## Actions

| Action | Owner | State |
|---|---|---|
| Lower the lag alert to something useful | Idris Pellow | done |
| Limit the number of workers a single harbour can use | Tobin Ferrish | done |
| Move vendor notices to a shared mailbox | Ottoline Crabbe | done |
| Say in the runbook why more than two restarts hurt | Idris Pellow | done |
| Ask the manufacturer for a test unit with new firmware | Tobin Ferrish | open |
