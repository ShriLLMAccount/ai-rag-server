# Spot checks

A spot check is a quick look at a seal in passing: a guard on a round, a driver at the gate. Nobody signs for it.

## Fields

| Field | Type | Notes |
|---|---|---|
| `id` | string | starts with `sp_` |
| `seal` | string | id or serial of the seal, we find out which |
| `flag` | boolean | `true` if something looked wrong |
| `recorded_by` | string | filled in by us from the token or the name of the key |
| `recorded_at` | time | |
| `note` | string or null | up to 280 characters |
| `photo` | string or null | link to the photo |

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /v2/spot-checks` | record a spot check |
| `GET /v2/spot-checks` | list spot checks |
| `GET /v2/spot-checks/{id}` | one spot check |

## Recording

```
POST /v2/spot-checks
{
  "seal": "HX-0093127",
  "flag": true,
  "note": "tail of the seal is bent"
}
```

One photo can be sent along, as the second part of a multipart request. The same formats as for inspections are
accepted.

A flagged spot check does not change the state of the seal. It sends the event `spot_check.flagged`, and it is up to
you to have somebody look properly. If that person finds the seal broken, they record an inspection.

## Devices without a connection

Scanners may collect spot checks and send them later. Set `recorded_at` in that case. We accept times of up to 14 days
ago and sort the list by `recorded_at`, not by arrival, so an entry can turn up in the middle of a list you have
already read. If you copy spot checks to another system, use the webhook rather than polling the list.
