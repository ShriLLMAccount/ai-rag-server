# Seals

A seal is one physical tag. Its life is short and only goes one way: it is minted, applied, and at some point broken or
voided.

## Fields

| Field | Type | Notes |
|---|---|---|
| `id` | string | given by us, starts with `sl_` |
| `serial` | string | the number printed on the tag, 4 to 32 characters, unique within a workspace |
| `book` | string or null | name of the seal book |
| `state` | string | `minted`, `applied`, `broken` or `void` |
| `applied_to` | string or null | what the tag is on, free text up to 200 characters |
| `applied_at` | time or null | |
| `broken_at` | time or null | set when an inspection reports the seal as broken |
| `labels` | object | up to 16 pairs of your own, keys up to 40 and values up to 120 characters |

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /v2/seals` | register one seal |
| `POST /v2/seals/batch` | register up to 250 seals at once |
| `GET /v2/seals` | list seals, newest first |
| `GET /v2/seals/{id}` | one seal |
| `PATCH /v2/seals/{id}` | change `book`, `applied_to` or `labels` |
| `POST /v2/seals/{id}/apply` | mark a minted seal as applied |
| `POST /v2/seals/{id}/void` | take a seal out of use |
| `GET /v2/seals/{id}/inspections` | the inspections of this seal, newest first |

## Registering

```
POST /v2/seals
{
  "serial": "HX-0093127",
  "book": "spring delivery",
  "labels": {"site": "north quay"}
}
```

The answer is 201 with the full seal. A serial that exists already gives 409 and `QLN-2030`.

A batch is all or nothing. If one serial is taken, none is registered, and `errors` in the answer lists the positions
that were at fault. Batches count as one request against the limit per minute, but every seal counts against the
monthly quota.

## Applying

`POST /v2/seals/{id}/apply` needs `applied_to` and takes an optional `applied_at` for devices that were offline. The
time may be up to 14 days in the past, never in the future. Applying a seal twice gives 409 and `QLN-2031`; if you only
want to correct the text, use `PATCH`.

## Voiding

Void a seal when the tag was lost or damaged before use. A void seal stays in the list, because gaps in a number range
make auditors nervous. There is no way back and no way to delete a seal.

## Listing

`GET /v2/seals` accepts these filters, which can be combined:

- `state`, one or several, separated by commas
- `serial`, exact match only
- `book`
- `label.<key>`, for example `label.site=north quay`
- `applied_after` and `applied_before`

Results come in pages, see [pagination](../pagination.md).

## What the serial is not

The serial is printed by whoever made the tag. We compare it character by character, so `HX-0093127` and `hx-0093127`
are different seals. If your scanners disagree about capital letters, settle it before you register the first book.
