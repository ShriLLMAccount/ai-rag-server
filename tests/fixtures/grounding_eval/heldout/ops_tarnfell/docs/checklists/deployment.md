# Deployment checklist

Copy this into the change ticket and tick the boxes. Yes, every time.

## Before

- [ ] The change has a ticket, and the ticket says how to undo it.
- [ ] Reviews: one approval for tier 2 and 3 services, two for tier 1.
- [ ] The build is tagged `ops-YYYYMMDD-n`, where n counts the builds of that day.
- [ ] Database migrations run separately, at least one day before the code that needs them.
- [ ] No open incident. Check the *tide-ops* channel, not your memory.
- [ ] We are not inside the freeze. Nothing ships from Friday 14:00 until Monday 08:00.
- [ ] For tidemark: not between 02:00 and 04:00 UTC, the nightly reports are being rendered.

## During

Announce the start in *tide-ops* with the ticket number and the tag.

```
tfctl deploy <service> --tag ops-YYYYMMDD-n
```

| Service | Order | Watch before going on |
|---|---|---|
| quillgate | fen-02 first, then fen-01 | 35 minutes, error rate below 0.4 percent |
| quillgate-admin | single host | log in once |
| tidewell | drain first, single host | two poll cycles for every harbour |
| tidewell-replay | single host | nothing, it is idle |
| tidemark | single host | render one test table for Skelbeck (feet and metres) |

Anything on silt-* is not deployed with this checklist. Talk to platform.

## If something looks wrong

```
tfctl rollback <service> --to previous
```

Roll back first and investigate afterwards. Rolling back needs no approval. `--to previous` goes back exactly one build;
for anything older, give the tag.

A rollback does not undo a database migration. That is why migrations must work with both the old and the new code.

## After

- [ ] Dashboards look the same as before for 15 minutes.
- [ ] The version page shows the new tag on all hosts of the service.
- [ ] The ticket has the end time, and the person on call knows about the change.
- [ ] If you changed a port, an owner or a host: update the inventory in the same change.

## Notes

Large deployments on a day with a spring tide are a bad idea. Traffic doubles and everybody is watching. The dates are on
the wall calendar in the kitchen.
