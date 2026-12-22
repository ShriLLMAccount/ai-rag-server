# Design note: storage and radio

Author: Jorun Maltby. Written in October 2022 for version 2.
Status: superseded by version 3.0. Kept because people keep asking why things are the way they are.

## Goal

One small computer in the shed, a few hives in the garden, no cloud. A power cut must not need a visit from an expert.

## Radio

A stick talks to at most 8 scales. Every scale gets a fixed time slot of two seconds, and with eight of them the
schedule is still easy to follow in the log. More scales would need a second stick.

Scales measure every 60 seconds and send each value at once. We know that this is hard on the batteries (four months
in our test), but it keeps the firmware simple.

## Storage

One CSV file per scale and day, for example `slot03-2022-10-14.csv`. Reasons:

* every beekeeper can open it in a spreadsheet,
* no database to look after,
* a damaged file costs one day at most.

Files are kept forever. A year of one scale is about 30 MB.

## Service

The service listens on port 8080 and offers the endpoints under `/api/v1`. There is no authentication, because it only
listens on the local computer. If somebody opens it to the network, that is a different discussion.

## Rejected

* A message broker between radio and storage: one more thing to install.
* An SQLite database: more than we need for eight scales.

## Open questions

1. What happens when two neighbours both use Pellworm? Perhaps channels.
2. Should the button do more than pairing? Idea: hold it longer for a factory reset, perhaps 8 seconds.

## Comment added in February 2024

Most of the above did not survive contact with real apiaries. Version 3.0 uses a database, tokens and another port. See
the changelog.
