# Incident report: Marlpit backlog, 11 March 2025

Severity S2. Written by Team Bracken, reviewed by Teams Sedge and Teasel.

## Summary

Between 14:05 and 16:50 events piled up in Marlpit because the consumer group of Larch Ledger kept being rebuilt. The
backlog peaked at 318,400 messages at 15:52. As Marlpost shares the same machines, 41,300 notices to shoppers were
delayed, the worst of them by 71 minutes. No message was lost and no booking was wrong. Doors could be opened all the
time with codes that had already been sent.

## Timeline

| Time | Event |
|---|---|
| 13:58 | Larch Ledger 8.3.1 is rolled out |
| 14:05 | First warning: unread messages of the group `ledger` |
| 14:21 | Page to the first person on call, acknowledged after 3 minutes |
| 14:40 | More consumers are started. This makes it worse, each new one triggers another rebuild |
| 15:35 | The new time limit in 8.3.1 is found as the cause |
| 15:52 | Larch Ledger is rolled back to 8.2.4, the backlog starts to shrink |
| 16:50 | Queue empty, all notices sent |

## Cause

Version 8.3.1 confirmed messages in groups of 200 instead of one by one. A full group took longer than the 90 seconds
that Marlpit waits for a confirmation. Marlpit concluded that the consumer was dead, removed it and handed the messages
out again, over and over.

## What went well

* The page arrived before the first carrier called.
* Rolling back took four minutes.

## What did not

* The test system has so little traffic that a group of 200 never filled up.
* Two people started consumers at the same time without telling each other.

## Actions

| Action | Owner | State |
|---|---|---|
| Limit groups to 40 messages, release as 8.3.2 | Sedge | done |
| Run Marlpost on machines of its own | Teasel | planned for the third quarter |
| Alert on repeated rebuilds of a consumer group | Bracken | done |
| Replay a day of real traffic in the test system | Bracken | open |
