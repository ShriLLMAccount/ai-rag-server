# API limits

Valid from 1 April 2025. Replaces the limits of 2023.

## Requests

Limits are counted per client, not per key: two keys of the same client share one budget.

| Plan | Requests per minute | Short burst | Parcels per bulk call |
|---|---|---|---|
| Seedling | 90 | 20 | 50 |
| Copse | 650 | 120 | 400 |
| Timber | 4,200 | 700 | 1,500 |

A request over the limit is answered with status 429 and the error `HL-4290`. The `Retry-After` header says how many
seconds are left until the next free slot. Requests to `/healthz` do not count.

Plans can be changed at the start of a month. Write to your contact at Hollin; there is no self-service page.

## Sizes

* Request body: 3.5 MB. Anything larger is refused before it is read.
* Lists: 25 entries per page, up to 150 with `per_page`.
* Label images: PNG, up to 1,200 x 1,800 pixels.
* Reference fields: 40 characters.

## Reservations

* A client may have as many open reservations as its plan allows requests per minute.
* A reservation is held for 35 minutes. If no parcel has been put in by then, the compartment is given to somebody else.
* A reservation can be extended once, by the same span.

## Webhooks

We call your URL for every status change. If it does not answer with a 2xx status within 5 seconds, we try again up to
19 times, spread over 26 hours. After that the event is dropped; you can still read the status with a normal request.

Calls are signed. The signature header and the way to check it are described in the client libraries.

## Fair use

Please do not poll a parcel more than once a minute. Webhooks are cheaper for both of us.
