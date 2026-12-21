# Postmortem: expired certificate on the gateway, 2 July 2025 (INC-0429)

Status: closed
Author: Maren Oxley
Severity: 1
Duration: 74 minutes

## Summary

The TLS certificate on one of the two quillgate machines, fen-02, expired at 07:06 UTC. Clients that connected to that
machine were refused. fen-01 had a valid certificate and worked throughout. Which clients had trouble was a matter of
which address they happened to pick.

## Impact

- 41,300 requests failed with `QG-495`.
- Clients that try the second address after a failure recovered on their own.
- No data was lost. harrowdb and the ingest path were not involved.

## Timeline (UTC)

| Time | Event |
|---|---|
| 19 June, 13:20 | fen-02 is set to maintenance for a disk swap. The flag is not removed afterwards |
| 24 June, 03:00 | edge-renew renews the certificate on fen-01 and skips fen-02 because of the flag |
| 2 July, 07:06 | The old certificate on fen-02 expires |
| 07:31 | `GatewayErrorRate` pages. It averages over both machines and over 20 minutes, hence the delay |
| 07:34 | Primary acknowledges, suspects the application because "the certificate was renewed last week" |
| 07:58 | Second person looks at each machine separately and sees the expired certificate |
| 08:14 | Maintenance flag removed, renewal started by hand |
| 08:20 | fen-02 serves the new certificate, errors stop |

## Root cause

The renewal job skips machines in maintenance without telling anybody. The flag had been forgotten for 13 days.

## Contributing factors

- `edge-renew` reported success as soon as one machine had been renewed.
- The monitoring check connected to the public name and therefore usually tested fen-01.

## What went well

- Good clients and two public addresses hid the problem for many users.
- Everything needed for the manual renewal was in the job's own help text.

## Actions

| Action | Owner | State |
|---|---|---|
| Check the certificate on each machine, alert 18 days before expiry | Maren Oxley | done |
| `edge-renew` fails if any machine was skipped | Maren Oxley | done |
| Maintenance flags expire after 72 hours | Corwin Baptie | done |
| Split `GatewayErrorRate` by machine | Ottoline Crabbe | open |

## Appendix: message sent to customers

> This morning part of our API could not be reached because of an expired certificate on our side. The problem was fixed at
> 08:20 UTC. You do not need to do anything. We are sorry for the trouble.
