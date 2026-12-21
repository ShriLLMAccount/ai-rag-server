# Moving from version 1 to version 2

This guide was written for the release of version 2 in November 2025. It goes through everything that is different. Most
teams needed between two days and a week, and nearly all of the time went into the renamed objects.

Version 1 will be switched off on 30 September 2026. Until then both versions work on the same data: a seal registered
through one is visible through the other at once.

## Before you start

- Create new keys. Version 1 used a user name and a pass phrase with HTTP basic authentication, and these do not work
  with version 2. See [authentication](authentication.md).
- Update the SDK first if you use one. Both official SDKs speak version 2 since their 2.0 releases.
- Look for places that compare error texts. Version 1 had words such as `seal_taken`, version 2 has codes.

## Renamed and moved

| Version 1 | Version 2 |
|---|---|
| tag | seal |
| tag series | seal book |
| `POST /v1/tags` | `POST /v2/seals` |
| `GET /v1/tags/{id}` | `GET /v2/seals/{id}` |
| `GET /v1/tags/{id}/events` | `GET /v2/seals/{id}/inspections` |
| `POST /v1/tags/{id}/check` | `POST /v2/inspections` |
| `DELETE /v1/tags/{id}` | `POST /v2/seals/{id}/void` |
| `X-Request-Token` header | `Quillon-Idempotency-Key` header |

Identifiers have changed as well. Look up a seal by its serial with `GET /v2/seals?serial=...` and store the new
identifier next to the old one while you are moving.

## Different behaviour

- **Times.** Version 1 used seconds since the epoch, version 2 uses RFC 3339.
- **Lists.** Pages are fetched with a cursor. `page` and `per_page` are gone, see [pagination](pagination.md).
- **Repeating requests.** Version 1 remembered a request token for 24 hours. Version 2 remembers the key for longer, see
  the [overview](overview.md).
- **Unknown fields** in a request were ignored and are now an error. This finds typing mistakes, and it is the most
  frequent cause of trouble in the first hour.
- **Checks.** Version 1 did not distinguish between inspections and spot checks. All old checks have become inspections.
  Where no name had been recorded, `inspector` says `unknown (v1)`.
- **Webhooks.** Version 1 sent the whole object, version 2 only sends identifiers. The signature is computed in another
  way, too. Version 1 endpoints keep getting version 1 bodies until you register them again.

## A plan that has worked

1. Register a second webhook endpoint for version 2 and log what arrives.
2. Move everything that only reads.
3. Move the scripts that register seals.
4. Move the handheld devices, which now get delegated tokens instead of the shared pass phrase.
5. Delete the version 1 user in the console. If something still uses it, you will find out in a controlled way, and the
   user can be restored for a fortnight.
