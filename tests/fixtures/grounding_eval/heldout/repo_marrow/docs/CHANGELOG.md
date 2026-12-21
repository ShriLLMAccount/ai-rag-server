# Changelog

Notable changes per version, newest first. Dates are the dates of the tag.

## Unreleased

- `marrow doctor` will get a `--json` switch.
- Work on 0.20 has started on the main line. Nothing on disk is expected to change.

## 0.19.2 - 2026-03-04

- Fixed: `marrow tail` printed buried frames when the tombstone sat in the same strand.
- Fixed: the dashboard asked for the station list twice when it was opened in two tabs.

## 0.19.1 - 2026-01-22

- Fixed: a hub restarted in the middle of a graft threw away `.part` files instead of continuing them.
- The container image is about a third smaller.

## 0.19.0 - 2025-12-09

- The HTTP contract went from 4 to 5. A dashboard or hub that still sends 4 is turned away with status 409, so update
  both sides together.
- The dashboard shows stations it has not heard from in grey.
- Station names may contain dashes.

## 0.18.1 - 2025-10-30

- Fixed: a graft of an ossicle the station had retired in the meantime was reported as failed.

## 0.18.0 - 2025-10-14

- Removed push mode: the `marrow push` command, the hub's `/intake` endpoint and the `[push]` section are gone. The
  hub fetches from the stations instead, see `[graft]` in the configuration. A leftover `[push]` section is an error.
- New exit codes 69 and 70 for refused and exhausted grafts.

## 0.17.1 - 2025-08-19

- Tombstones are now dropped after 19 days instead of 30. Buried frames were filling the cards of small stations, and
  no hub has been away for longer than a fortnight.

## 0.17.0 - 2025-07-28

- `graft.max_tries` is now called `graft.attempts`. The old name keeps working for the time being, with a warning, and
  will be refused from 0.21.0 on.
- Settings can be given as environment variables.
- Payloads may be up to 768 KiB, up from 512 KiB, for stations with cameras.

## 0.16.0 - 2025-05-06

- Writing no longer waits for the disk after every single frame. `strand.sync_every` sets how many frames may pass in
  between. Set it to 1 to get the old behaviour back.
- `strand.fsync_every`, which only existed in the release candidates, is accepted with a warning and will be refused
  from 0.20.0 on.
- The payload checksum changed from Adler-32 to CRC-32, and the magic from `MRW2` to `MRW3`. Run `marrow compact` with
  0.15 before updating, because 0.16 cannot read `MRW2` strands.

## 0.15.0 - 2025-03-11

- The PID file is gone. A lease file, the splint, guards the data directory; see ADR 0007.
- New command `marrow doctor`.
- `marrow compact` learned `--dry-run`.

## 0.14.0 - 2024-12-02

- First version that ran unattended through a winter storm. Earlier versions are not listed here.
