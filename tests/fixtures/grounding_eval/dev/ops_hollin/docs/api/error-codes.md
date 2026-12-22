# Error codes

Errors are JSON objects with `code`, `message` and `trace`. The code never changes its meaning; the message may be
reworded at any time, so do not parse it. The first three digits are the HTTP status.

## Caused by the request (HL-4xxx)

| Code | Meaning | What to do |
|---|---|---|
| HL-4001 | A field is missing or has the wrong type | Fix the request; `field` names the culprit |
| HL-4007 | Parcel does not fit into any compartment of this locker | Pick another locker |
| HL-4011 | Unknown or withdrawn key | Ask for a new key |
| HL-4030 | The key is valid but not allowed to use this locker | Contact Hollin |
| HL-4041 | No such parcel | Check the number; parcels disappear 60 days after collection |
| HL-4042 | No such locker | The locker may have been moved, load the list again |
| HL-4091 | The reservation has run out | Make a new one |
| HL-4092 | The parcel was already collected | Nothing, the shopper has it |
| HL-4093 | The door is open at the moment | Try again in a minute |
| HL-4130 | Body too large | Split the call |
| HL-4290 | Too many requests | Wait as long as `Retry-After` says |
| HL-4291 | Too many parcels in one bulk call | Split the call |

## Caused by us (HL-5xxx)

| Code | Meaning | What to do |
|---|---|---|
| HL-5000 | Unexpected error | Report it with the trace |
| HL-5031 | Locker is offline | Try again later or pick another locker |
| HL-5032 | Larch Ledger did not answer in time | Try again; nothing was booked |
| HL-5033 | Planned maintenance | See the status page |

## Notes for client authors

* Treat an unknown code like the generic one with the same first three digits.
* Codes ending in 0 are general, the others are specific.
* Repeating a request with the same `Idempotency-Key` within 24 hours returns the first answer again.
