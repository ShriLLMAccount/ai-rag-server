# HTTP API reference

Base address: `http://<host>:8471/api/v2`. All bodies are JSON in UTF-8. Weights are integers in grams, times are ISO
8601 in UTC.

## Authentication

Every request except `GET /health` needs a token in the header `X-Pellworm-Token`. Create one with
`pellctl token new`. Tokens are valid for 90 days. There are three scopes:

| Scope | Allows |
|---|---|
| `read` | all GET requests |
| `write` | as `read`, plus tare and acknowledging alerts |
| `admin` | as `write`, plus removing scales |

## Endpoints

### GET /scales

Lists the scales: `slot`, `model`, `name`, `battery_percent`, `last_report`.

### GET /scales/{slot}/readings

| Parameter | Meaning | Default |
|---|---|---|
| `from`, `to` | time range | the last 24 hours |
| `kind` | `raw` or `hourly` | `raw` |
| `limit` | readings per response, at most 5000 | 500 |
| `cursor` | value of `next_cursor` from the previous response | none |

If there is more data than fits into one response, the response contains `next_cursor`.

### POST /scales/{slot}/tare

Sets the current weight to zero. The hive must stand still. Answers `202` and the slot number. A scale accepts at most
6 tare requests per hour, to spare its battery.

### DELETE /scales/{slot}

Removes the scale from the slot. Its readings stay in the database.

### GET /alerts

Parameter `open=true` returns only alerts nobody has acknowledged yet.

### POST /alerts/{id}/ack

Acknowledges an alert. The optional field `note` holds up to 280 characters.

### GET /health

Answers `{"status": "ok"}` or status `503` while the database is being checked after a crash.

## Limits

120 requests per minute and token. After that the API answers `429` until the minute is over. The metrics port is a
separate listener and not part of this API.

## Errors

Errors have the form `{"error": "<code>", "message": "<text>"}`.

| Code | Status | Meaning |
|---|---|---|
| `E_TOKEN_EXPIRED` | 401 | the token is older than 90 days |
| `E_TOKEN_SCOPE` | 403 | the token is valid but its scope is too small |
| `E_SCALE_UNKNOWN` | 404 | nothing is paired with this slot |
| `E_SCALE_OFFLINE` | 409 | the scale has not reported lately |
| `E_TARE_MOVING` | 409 | the weight changed during the tare |
| `E_RANGE_INVALID` | 422 | `from` lies after `to`, or `limit` is too large |
| `E_RATE_LIMIT` | 429 | too many requests with this token |
| `E_STORAGE_BUSY` | 503 | the database is locked, try again |
