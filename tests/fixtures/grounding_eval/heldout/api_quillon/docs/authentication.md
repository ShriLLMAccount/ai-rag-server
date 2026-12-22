# Authentication

There are two kinds of credentials. Your servers use a **workspace key**. A phone, a browser or a handheld scanner
should never see that key; give it a **delegated token** instead.

## Workspace keys

Create keys in the console under *Settings, Keys*. The key is shown once. Send it in its own header:

```
GET /v2/seals?limit=5 HTTP/1.1
Host: quillon.example.invalid
Quillon-Key: <your workspace key>
```

A workspace can have up to 20 keys at a time. We suggest one per service, so that the audit log tells you which one did
what.

### Scopes

A key can do nothing until you give it scopes. Pick the smallest set that works.

| Scope | Allows |
|---|---|
| `seals:read` | read seals and seal books |
| `seals:write` | create, change and void seals and seal books |
| `inspections:read` | read inspections, including the inspections of a single seal, and their photos |
| `inspections:write` | record and amend inspections, add photos |
| `spot-checks:read` | read spot checks |
| `spot-checks:write` | record spot checks |
| `webhooks:manage` | register, change and remove webhook endpoints |
| `tokens:issue` | create delegated tokens |

A request without the right scope fails with 403 and `QLN-1020`. The `detail` field names the missing scope.

### Rotating a key

*Rotate* in the console creates a successor with the same scopes. The predecessor stays usable for another 72 hours and
then stops for good. If a key has leaked, use *Revoke* instead, which takes effect within a few seconds. Requests with a
revoked key get 401 and `QLN-1007`.

We do not rotate keys on our own, and we do not send reminders. Keys that were not used for 180 days are listed on the
first page of the console.

## Delegated tokens

A delegated token acts for one person or one device and can do less than the key that created it.

```
POST /v2/delegated-tokens
Quillon-Key: <a workspace key with tokens:issue>
Content-Type: application/json

{
  "subject": "scanner-gate-4",
  "scopes": ["seals:read", "spot-checks:write"]
}
```

The answer has the token and the time it runs out. The device sends it as `Authorization: Bearer <token>`.

- A token lives for 40 minutes. The time cannot be changed.
- There is no way to refresh or extend a token. When it has run out, or shortly before, your server asks for a new one.
  An expired token gets 401 and `QLN-1011`.
- A token can only have scopes that the issuing key has. `tokens:issue` and `webhooks:manage` can never be delegated.
- Revoking a key also ends all tokens that it issued.

`subject` is free text of up to 64 characters. It ends up in the audit log and as `recorded_by` in spot checks, so
make it something that a person can recognise.

## Common mistakes

- Sending the key as a bearer token. The answer is 401 with `QLN-1003`, because we cannot find a token with that value.
- Using a sandbox key in production. Same code.
- Putting the key into the query string. We refuse such requests with 400, even if the key is right, and we list the
  key as leaked in the console, since it has very likely been written to a log somewhere.
