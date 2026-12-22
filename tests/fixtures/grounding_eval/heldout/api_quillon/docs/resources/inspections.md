# Inspections

An inspection is a complete look at a seal by a named person who signs for it. It is the record that counts in an
audit. For a quick look in passing use a [spot check](spot-checks.md).

## Fields

| Field | Type | Notes |
|---|---|---|
| `id` | string | starts with `in_` |
| `seal` | string | id of the seal |
| `result` | string | `intact`, `broken` or `unreadable` |
| `inspector` | string | full name, required |
| `signed_at` | time | when the inspector signed |
| `note` | string or null | up to 4,000 characters |
| `photos` | array | see below |
| `amended_at` | time or null | |

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /v2/inspections` | record an inspection |
| `GET /v2/inspections` | list inspections of the workspace |
| `GET /v2/inspections/{id}` | one inspection |
| `PATCH /v2/inspections/{id}` | amend an inspection |
| `POST /v2/inspections/{id}/photos` | add a photo |
| `DELETE /v2/inspections/{id}/photos/{n}` | take a photo off again |

## Recording

```
POST /v2/inspections
{
  "seal": "sl_7tqm2v",
  "result": "intact",
  "inspector": "Oriane Tellwright",
  "signed_at": "2026-05-11T06:42:10Z",
  "note": "Slight scratch on the housing, seal itself fine."
}
```

An inspection with the result `broken` also sets the state of the seal. That cannot be taken back by amending the
inspection. `unreadable` leaves the seal as it was.

Only seals in the state `applied` can be inspected. For all others the answer is 409 with `QLN-2036`.

## Amending

People mistype. `note` and `inspector` can be changed for 45 minutes after the inspection was recorded; after that the
record is closed and `PATCH` gives 409 with `QLN-2037`. `amended_at` shows that it happened, and the console shows the
earlier wording. To correct a closed inspection, record another one and say so in the note.

## Photos

Send the image as the body of the request with its own content type.

- At most 8 photos per inspection.
- JPEG and WebP. Pictures in other formats get 415 with `QLN-2051`; phones that take HEIC have to convert first.
- Up to 11 MB each, otherwise 413 with `QLN-2050`.
- We strip the location and the camera data. If you need the position, put it into the note.

Photos count against the storage of your plan. Links to photos in a response work for ten minutes and can be opened
without a key, so treat them with care.

## Listing

Filters: `result`, `inspector`, `signed_after`, `signed_before` and `seal`. How long inspections are kept depends on
your plan, see `inspection_retention_days` in [limits.yaml](../limits.yaml). They disappear together with their photos.
Export them in time if you have to keep them longer.
