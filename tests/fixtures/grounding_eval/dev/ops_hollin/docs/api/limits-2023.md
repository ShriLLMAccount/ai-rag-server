# API limits (2023)

> Superseded on 1 April 2025 by `limits.md`. Kept because some old contracts refer to it.

## Requests

| Plan | Requests per minute | Short burst | Parcels per bulk call |
|---|---|---|---|
| Seedling | 60 | 10 | 25 |
| Copse | 500 | 80 | 250 |
| Timber | 3,000 | 450 | 1,000 |

Limits are counted per key.

## Sizes

* Request body: 2 MB.
* Lists: 25 entries per page, up to 100 with `per_page`.

## Reservations

* A reservation is held for 20 minutes.
* It cannot be extended.

## Webhooks

Three attempts within one hour.
