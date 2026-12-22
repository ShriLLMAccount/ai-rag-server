# Backup and restore

## What is saved

| Data | How | When | Kept |
|---|---|---|---|
| Larch Ledger database | full copy | every night, 01:20 | 35 days |
| Larch Ledger database | changes since the last copy | every 4 hours | 7 days |
| Customer database (plans, keys) | full copy | every night, 01:50 | 35 days |
| Marlpit metadata | dump | every night, 03:15 | 14 days |
| Marlpost records | not saved | - | - |
| Configuration | in version control | on every change | for ever |

Copies are encrypted and written to the second site. The first site keeps the two most recent ones so that a restore
does not have to wait for the line between the sites.

## Restoring the Ledger database

You need two people: one works, one reads this page aloud and writes down the time of each step.

1. Tell the duty manager and set Larch Gateway to maintenance (`HL-5033`).
2. Stop Larch Ledger on both machines. Check that no connection is left.
3. Fetch the last full copy: `ledgerctl restore fetch --latest`.
4. Copy it back: `ledgerctl restore load`. This runs at about 1.2 GB per minute. The database was 84 GB at the last
   count.
5. Apply the changes since then: `ledgerctl restore apply`.
6. Compare the control totals with the last statement run. **Stop here if they differ** and call Team Sedge.
7. Start Larch Ledger, wait for `/healthz`, end the maintenance.

Events that arrived in the meantime are still in Marlpit and are booked by themselves.

## Restoring Marlpit metadata

Only needed when all partitions have lost their metadata at once, which has never happened. Load the last dump with
`marlctl meta load`, then let every consumer group start from the oldest message. Expect duplicates.

## Drills

The Ledger restore is practised once a quarter on a spare machine. The last drill, on 14 May 2025, took 96 minutes
including all checks. Two findings:

* The fetch step needs a key that had expired. A reminder is now in the calendar.
* Step 6 was unclear. It has been rewritten.

## Not covered here

The object store with parcel photos has its own procedure, kept by Team Furrow.
