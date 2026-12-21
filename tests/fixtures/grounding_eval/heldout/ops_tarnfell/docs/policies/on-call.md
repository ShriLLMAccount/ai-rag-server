# On-call policy

Applies to everyone in engineering after their third month. Questions go to your team lead.

## Rota

There is one primary and one secondary at any time, for the whole company, not per team. A turn lasts one week. Handover
is on Tuesday at 10:30 local time, in person or on a call, and takes ten minutes: open incidents, muted alerts, anything
strange. If nothing happened, say so. Silence is not a handover.

Nobody does two turns in a row as primary. After a week as primary you are off the rota for at least three weeks.

Swaps are a private matter between the two people involved, provided the rota page shows the new name at least 24 hours
before the turn begins. mooringwatch reads the page and not your chat messages.

## Teams and leads

| Team | Looks after | Lead |
|---|---|---|
| edge | gateway, certificates, API keys | Maren Oxley |
| ingest | buoys, live readings | Idris Pellow |
| forecast | tables, reports, replays | Sunniva Tack |
| platform | database, queue, cache, backups, monitoring | Corwin Baptie |

## Response times

| Tier | Acknowledge | Start working on it |
|---|---|---|
| 1 | 12 minutes, day and night | immediately |
| 2 | 45 minutes between 07:00 and 22:00 | same day |
| 3 | next working day | when it fits |

The tier of a service is in the inventory. If a page has the wrong tier, fix the inventory. Do not argue with the page.

## Escalation

1. The primary is paged.
2. No acknowledgement within the time above: the secondary is paged.
3. Still nothing after another 12 minutes: the lead of the owning team is phoned.

You may wake up the secondary for a second pair of eyes at any time. The database failover needs two people anyway. No one
has ever been criticised here for calling too early.

## Compensation

- EUR 165 for each week as primary, EUR 70 as secondary, paid with the next salary.
- Half a day off after a week as primary, to be taken within the following month.
- If you worked between 23:00 and 06:00, start later the next day. Tell your team, do not ask.

## Change freeze

To keep weekends quiet, the weekly change freeze begins on Thursday at 16:00 and ends on Monday at 08:00. During the freeze
only the primary may deploy, and only to fix an ongoing incident.

## What to do with a page

- Acknowledge first, then think.
- Look for a runbook with the name of the alert. If there is none, write one afterwards.
- Keep notes with times in UTC in the incident thread.
- An alert that needed no action twice in a row should be changed or deleted. Open a ticket for its owner.

## Equipment

You need the company phone, a laptop and a network connection. If you are travelling to a place without reception, swap
your turn. "I had no signal" has been used and will not be accepted again.
