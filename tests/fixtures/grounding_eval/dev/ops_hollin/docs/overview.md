# Service overview

Hollin Lockers runs parcel lockers in small towns. Carriers put parcels in, shoppers get a code and take them out. This
page lists the services behind that. It is the first thing to read when you join, and the first thing to update when a
service changes hands.

| Service | What it does | Team | Tier | Port |
|---|---|---|---|---|
| Larch Gateway | Public HTTP API for carriers and shops | Bracken | 1 | 7420 |
| Larch Ledger | Postings, invoices, monthly statements | Sedge | 1 | 7432 |
| Marlpit | Event queue between all other services | Bracken | 1 | 5611 |
| Marlpost | Text messages and e-mails to shoppers | Teasel | 2 | 7455 |
| Cabinet Agent | Runs inside each locker, opens the doors | Furrow | 2 | - |
| Atlas Board | Internal map of all lockers | Furrow | 3 | 7460 |

What a tier means for availability and for the person on call is defined in `runbooks/on-call.md`.

## Names that get mixed up

* **Marlpit** is the queue. **Marlpost** is the sender of notices; it reads from Marlpit like everybody else.
* **Larch Gateway** and **Larch Ledger** share nothing but the name. They were one program until 2022.
* "The Board" means Atlas Board, not the people on the second floor.

## A parcel, from the services' point of view

1. A carrier reserves a compartment through Larch Gateway.
2. The gateway writes `reservation.created` to Marlpit.
3. The Cabinet Agent of that locker picks up the event and keeps a door free.
4. When the parcel is in, the agent sends `parcel.stored`.
5. Marlpost sees the event and tells the shopper; Larch Ledger books the fee.

## House rules

* Every service answers `GET /healthz` without authentication.
* Every log line carries the value of the `X-Hollin-Trace` header.
* No service talks to another one's database.
