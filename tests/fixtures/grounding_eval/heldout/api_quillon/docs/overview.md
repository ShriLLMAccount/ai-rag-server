# Quillon API overview

Quillon keeps track of tamper-evident seals: the numbered tags on containers, meter cabinets, medicine trolleys and
sample boxes. Your software registers seals, records who looked at them and when, and gets told when one is found
broken. This documentation describes version 2 of the HTTP interface. Version 1 is only covered by the
[migration guide](migration-v1-to-v2.md).

## Base addresses

| Environment | Address |
|---|---|
| Production | `https://quillon.example.invalid/v2` |
| Sandbox | `https://sandbox.quillon.example.invalid/v2` |

The two do not share anything. A key made for the sandbox is refused in production and the other way round.

## The nouns

- **Workspace** - everything your organisation stores with us. Most customers have one, some have one per site.
- **Seal** - one physical tag with a number printed on it. See [seals](resources/seals.md).
- **Seal book** - a named group of seals that were ordered or handed out together.
- **Inspection** - a full, signed-off look at a seal by a named person. See [inspections](resources/inspections.md).
- **Spot check** - a quick look in passing, without sign-off. See [spot checks](resources/spot-checks.md).

Inspections and spot checks are stored separately and do not appear in each other's lists. If you are not sure which
one you want: an auditor will ask for inspections.

## Regions

You choose a region when you create a workspace, and everything in the workspace stays there, photos and backups
included. The region cannot be changed later. If you picked the wrong one, create a new workspace and import your seals
again.

## Requests

- Send and accept JSON in UTF-8. Photos are the exception, they are sent as they are.
- Times are RFC 3339 in UTC, for example `2026-05-11T06:42:10Z`. We ignore fractions of a second.
- Identifiers are opaque strings. Seals start with `sl_`, inspections with `in_`, spot checks with `sp_`. Do not take
  them apart, the part after the underscore has no meaning.
- Unknown fields in a request are an error. Unknown fields in a response are not: we add fields without notice.

## Repeating a request safely

Any `POST` may carry the header `Quillon-Idempotency-Key` with a value of your choice, up to 80 characters. If we
see the same value again from the same workspace within 36 hours, we do not do the work twice but send the first answer
once more. A repeated value with a different body is refused with `QLN-2032`.

We recommend a random value per logical operation. Counting up or using the time of day has gone wrong for several
customers with more than one server.

## Plans

There are two plans, Reed and Reed Plus. The interface is the same for both, the limits are not; they are listed in
[limits.yaml](limits.yaml). A workspace can move up at any time and move down at the end of a billing month.

## Getting help

The status page shows current incidents. For anything else open a ticket in the console under *Help*; include the
value of the `Quillon-Request-Id` response header if you have it. We keep request logs for eleven days, so do not wait
too long.
