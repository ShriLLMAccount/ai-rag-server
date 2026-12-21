# Marlpost

Sends text messages and e-mails to shoppers. Owned by Team Teasel. Marlpost does not decide *whether* a shopper hears
from us, only *when* and *in which language*.

## Notices

| Template | Trigger | Channel |
|---|---|---|
| `door-code` | parcel stored | text message, e-mail as fallback |
| `last-call` | parcel not collected after 48 hours | text message |
| `going-back` | parcel handed back to the carrier | e-mail |
| `apology` | sent by hand after an incident | e-mail |

Templates exist in four languages. The language comes from the order; if it is missing, the language of the locker's
town is used.

## When we stay silent

Nothing is sent between 21:30 and 07:15 in the time zone of the locker. Notices that become due in this window wait and
go out when it ends. The only exception is `apology`, which is sent by hand anyway.

## Double notices

Two events for the same parcel and template within 15 minutes produce one notice. The key is kept in memory, so a
restart may let a duplicate through. This is accepted.

## Provider

Text messages go through Quennock. If Quennock refuses a number, the address is marked and the shopper gets an e-mail
instead. If Quennock does not answer, the notice is tried again with growing pauses; the settings are in
`config/marlpost.toml`.

## Records

For every notice we keep the template, the time and the delivery state for 90 days, so that support can answer "I never
got a code". The text itself and the phone number are not stored.

## Known weaknesses

* E-mails to large providers are sometimes delayed by several minutes. We do not see this in our numbers.
* A town that changes to summer time at night may get its morning notices one hour late.
* The preview tool shows the text without the line breaks.
