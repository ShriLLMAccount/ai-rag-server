# Errors

An error has a matching HTTP status and a JSON body:

```
{
  "code": "QLN-2031",
  "title": "Seal already applied",
  "detail": "sl_7tqm2v was applied on 2026-04-02",
  "request_id": "rq_58c1"
}
```

Use `code` in your program. `title` and `detail` are meant for people and may be reworded at any time.

## Codes

| Status | Code | Meaning |
|---|---|---|
| 400 | `QLN-1001` | body is not valid JSON, or has unknown fields |
| 401 | `QLN-1003` | key or token not known here |
| 401 | `QLN-1007` | key was revoked |
| 401 | `QLN-1011` | delegated token has expired |
| 403 | `QLN-1020` | scope missing |
| 404 | `QLN-2004` | no such object in this workspace |
| 409 | `QLN-2030` | serial already registered |
| 409 | `QLN-2031` | seal already applied |
| 409 | `QLN-2032` | idempotency key was used before with another body |
| 409 | `QLN-2036` | seal is not in a state that can be inspected |
| 409 | `QLN-2037` | inspection is closed and can no longer be amended |
| 413 | `QLN-2050` | photo too large |
| 415 | `QLN-2051` | photo format not supported |
| 422 | `QLN-2101` | a field has a value we cannot accept, see `detail` |
| 422 | `QLN-2210` | the cursor is not valid any more, see [pagination](pagination.md) |
| 429 | `QLN-3001` | too many requests within a minute |
| 429 | `QLN-3002` | the seals of this month are used up |
| 500 | `QLN-9000` | our fault |
| 503 | `QLN-9003` | maintenance or overload |

## Which errors to repeat

- `QLN-3001` comes with a `Retry-After` header in seconds. Wait that long and send the request again.
- `QLN-3002` has no such header. Waiting a minute does not help; either the month ends or you change the plan.
- 500 and 503 are worth repeating a few times with growing pauses. Send an idempotency key with every `POST`, so that a
  request that went through after all is not carried out twice.
- Everything else will fail again in the same way.

## Errors in batches

`POST /v2/seals/batch` reports problems in `errors`, an array of objects with `index`, `code` and `detail`. The status
is that of the first problem. Indexes count from zero.

## When you ask us about an error

Send the `request_id`, not a screenshot. It is also in the `Quillon-Request-Id` header, for successful requests as
well.
