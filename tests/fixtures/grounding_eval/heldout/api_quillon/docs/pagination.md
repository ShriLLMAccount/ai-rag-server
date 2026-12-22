# Pagination

All list endpoints of version 2 work the same way. They return a page of objects and a cursor for the next one.

```
GET /v2/seals?state=applied&limit=100

{
  "items": [ ... ],
  "next_cursor": "c_Zk81vQ"
}
```

Ask for the next page by sending the cursor along:

```
GET /v2/seals?cursor=c_Zk81vQ
```

The last page has `"next_cursor": null`. Do not conclude from a short page that it is the last one. We sometimes return
fewer objects than you asked for, even none, while there is more to come.

## Parameters

| Parameter | Notes |
|---|---|
| `limit` | objects per page, 40 if you leave it out, 175 at most. A larger value is lowered without an error |
| `cursor` | from the previous page |

The cursor remembers the filters and the limit of the first request. Filters sent together with a cursor are ignored.

## How long a cursor lasts

A cursor can be used for 20 minutes after we handed it out. After that the answer is 422 with `QLN-2210` and you have to
start over from the first page. If your program does slow work for each object, collect the identifiers of the whole list
first and do the work afterwards.

A cursor can be used more than once within that time, so repeating a failed request is fine.

## Objects that change while you read

The list is not a snapshot. A seal that is registered while you read may or may not turn up. A seal that changes its
state may be missing from a list that filters by state. If you need an exact copy, compare again with
`applied_after` set to the time you started.

## Totals

There is no total. Counting is slow for large workspaces, and the number would be wrong by the time you see it. The
console shows a count that is refreshed once per hour.

## Version 1

Version 1 used `page` and `per_page`, with up to 500 objects per page. Neither parameter exists in version 2; sending
one is an error (`QLN-2101`).
