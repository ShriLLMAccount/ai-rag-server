# Design note: grafts by push

> Superseded. This describes how versions 0.14 to 0.17 worked. Since 0.18.0 the hub pulls. Kept for the reasoning.

Author: Ilse Varga
Written: September 2024

## Goal

Get ossicles from the stations to the hub soon after they were made, over links that are up for perhaps two thirds of
the day.

## Outline

Each station runs a pusher next to the daemon. Every 10 minutes it looks for ossicles without a `.sent` marker and
offers them to the hub:

1. `POST /intake/offer` with the name, the size and the digest. The hub answers with the number of bytes it already
   has.
2. `PUT /intake/{name}` with the rest, in pieces of 1 MiB.
3. The hub checks the digest and answers 201. The station writes the `.sent` marker.

The hub listens for this on port 7730, apart from the normal interface, so that the firewall rule can be narrow.

If a piece fails, the station tries it 4 times with a fixed pause of 15 seconds and then leaves it for the next round.

## Why push

- The station knows when there is something new. A hub would have to ask.
- Stations behind address translation can reach the hub, but not the other way round.

## Known weak spots

- When the link comes back after a storm, all stations start pushing within the same few minutes and the hub's uplink
  is swamped. We could add a random delay.
- Each station needs to know the address of the hub. Moving the hub means a visit to every station, or trusting a
  remote update to a machine that nobody can reach if it goes wrong.
- The hub cannot tell a station with nothing to say from a dead one.

## Rough numbers

A station makes four to nine ossicles per day, most of them between 3 and 20 MB. At the speed we measured on the slowest
link this is under an hour of transfer per day, which leaves room for repeating things.

## Open questions

- Should the hub be able to refuse a station it does not know?
- Is a `.sent` marker enough, or do we want to ask the hub now and then what it has?
