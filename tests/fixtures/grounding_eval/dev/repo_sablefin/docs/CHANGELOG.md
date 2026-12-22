# Changelog

All notable changes. Dates are release dates.

## Unreleased

* New relay profile `shearwater` for the southern array. The payload limit is still being negotiated with the station
  operators, so the profile is not in `relay-profiles.yaml` yet.
* `status` learns `--json`.

## 0.6.2 - 2025-11-04

* Fixed: `quarantine purge` followed symbolic links out of the spool directory.
* Fixed: a reading of exactly zero bytes was accepted and then failed the checksum on reading.
* The mirror now uses its own acknowledgement timeout instead of sharing the one of the main relay.

## 0.6.1 - 2025-08-27

* Added `--dry-run` to `sablefin replay`.
* Fixed: `Retry-After` was ignored when the shore station sent a fraction of a second.
* Fixed: a wrong file mode on the lock file made `status` fail for users outside the `sablefin` group.
* Not included: the Redis spool proposed in issue 212. The proposal was declined because a second daemon on the board
  costs more power than the radio.

## 0.6.0 - 2025-06-12

* **Breaking:** `drain_interval` is now called `flush_interval_s`. The old name stops the start with a hint.
* **Breaking:** `sablefin migrate-spool` was removed. Boards still on spool format 1 must be upgraded to 0.5.1 first,
  converted there, and only then moved to this release.
* **Breaking:** Python 3.11 is no longer supported.
* Batches above a size threshold are compressed.
* Exit statuses are documented and stable from this release on.

## 0.5.1 - 2025-02-19

* `migrate-spool` can be interrupted and resumed.
* Lower memory use while converting large segments.

## 0.5.0 - 2024-12-03

* Spool format 2: binary records with a CRC per record (design note 0007). Appending is about three times as fast as
  with format 1 on the bench board, and a torn write no longer loses the whole segment.
* Added `sablefin migrate-spool` to convert format 1 directories.
* Segments may now be up to 6 MiB.

## 0.4.0 - 2024-07-15

* First release used at sea. Eleven buoys, one shore station.
* Relay profiles.
* Quarantine for unreadable segments.

## 0.3.0 - 2024-04-22

* Internal test release for the bench boards.
