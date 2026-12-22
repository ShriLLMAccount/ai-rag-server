# Webhooks

Instead of asking again and again, let us tell you. Register an endpoint under *Settings, Webhooks* or with
`POST /v2/webhook-endpoints`, and we send a `POST` request to it whenever something happens that you have subscribed to.

## Events

| Event | Sent when |
|---|---|
| `seal.applied` | a seal was applied |
| `seal.broken` | an inspection reported the seal as broken |
| `seal.voided` | a seal was taken out of use |
| `inspection.recorded` | any inspection was recorded |
| `inspection.amended` | the note or the inspector was changed |
| `spot_check.flagged` | a spot check was recorded with `flag` set |
| `quota.warning` | 80 % of the monthly seals are used up |

Spot checks without a flag do not send anything.

## What you receive

```
POST /hooks/quillon HTTP/1.1
Content-Type: application/json
Quillon-Event: seal.broken
Quillon-Delivery: dl_40c9e2
Quillon-Timestamp: 1778481730
Quillon-Signature: v1=5d0c...e1

{
  "event": "seal.broken",
  "occurred_at": "2026-05-11T06:42:10Z",
  "data": {"seal": "sl_7tqm2v", "inspection": "in_c03kfa"}
}
```

The body only has identifiers. Fetch the object if you need the rest; it may have changed since.

## Checking the signature

Every endpoint has its own signing secret, which the console shows on the page of the endpoint.

1. Take the value of `Quillon-Timestamp`, a full stop, and the raw body as it arrived, and join them without spaces.
2. Compute the HMAC with SHA-256 over the result, using the signing secret.
3. Compare it as lower-case hex with the part after `v1=`, with a comparison that takes constant time.
4. Refuse the request if the timestamp is more than 5 minutes away from your own clock.

Do this before you parse the JSON. Parsing and writing it out again changes the bytes, and the signature will not match.

## Answering

Answer with any 2xx status as soon as you have stored the event, and do the work afterwards. An endpoint that has not
answered within 13 seconds is treated like one that returned an error. We do not read the body of your answer, and we
do not follow redirects.

## Failed deliveries

A failed delivery is repeated with growing pauses:

| Attempt | Pause before it |
|---|---|
| 1 | none |
| 2 | 2 minutes |
| 3 | 10 minutes |
| 4 | 45 minutes |
| 5 | 4 hours |
| 6 | 8 hours |
| 7 | 18 hours |

We stop retrying about 31 hours after the first attempt. The delivery is then marked as lost and stays visible in the
console for 30 days, where you can send it again by hand.

An endpoint that has failed every delivery for a week is switched off, and the owners of the workspace get a message.

## Order and duplicates

Events may arrive out of order and, rarely, twice. Use `Quillon-Delivery` to recognise a duplicate; it stays the same
over all attempts. Do not rely on `occurred_at` for that, two events can happen in the same second.
