# API changelog

Changes that you may notice, newest first. Fixes without effect on callers are not listed.

## 2026-07-02

- `GET /v2/seals` accepts several states at once, separated by commas.
- `Quillon-Request-Id` is now sent with successful answers as well.

## 2026-06-18

- Reed Plus: photo storage raised from 250 GB to 400 GB.
- The switch-off of version 1 has been put back. Version 1 now stays available until 31 January 2027. Several customers
  have scanners in the field that only get new firmware during the yearly service. There will be no further extension.

## 2026-05-20

- New event `quota.warning`.
- Webhook deliveries can be repeated by hand from the console.

## 2026-04-08

- Photos: WebP is accepted. HEIC is still not.
- The limit of `note` in inspections went from 2,000 to 4,000 characters.

## 2026-02-25

- `POST /v2/seals/batch` takes 250 seals per request, up from 100.
- Delegated tokens can carry `spot-checks:write`.

## 2026-01-14

- Spot checks are available to all workspaces. They were in a closed trial before.
- A `limit` above the maximum is lowered instead of refused.

## 2025-11-19

- Version 2 is generally available. Version 1 gets no new features from now on.
- Error codes have the form `QLN-` and four digits. The words used by version 1 are gone.

## 2025-09-03

- Version 2 opened as a preview for customers who asked for it.
