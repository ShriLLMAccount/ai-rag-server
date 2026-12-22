# Changelog

Dates are release dates. The scale firmware has its own version numbers.

## 3.4.1 (2025-05-19)

* Fixed: the hourly means were one hour off after the change to summer time.
* Fixed: `pellctl doctor` no longer complains about a missing stick when the service is using it.

## 3.4.0 (2025-04-02)

* New: `pellctl backup` and the nightly backup.
* New: alerts can be acknowledged with a note.
* Changed: a tare is refused while the weight is moving (`E_TARE_MOVING`).
* Fixed: memory grew slowly when the dashboard stayed open for days. Reported by Odile Sarkany.

## 3.3.0 (2024-11-26)

* New: support for the PW-20X and its external temperature probe.
* New: quiet hours for alerts that are not critical.
* Changed: the factory reset takes 12 seconds on the button instead of 8. Too many scales were reset by accident.

## 3.2.0 (2024-08-13)

* New: TypeScript client.
* New: metrics port.
* Changed: tokens are now valid for 90 days instead of 30.

## 3.1.0 (2024-05-07)

* New: heat alert.
* Fixed: a scale with a dead clock no longer writes readings into the year 1970.

## 3.0.0 (2024-02-14)

* Breaking: API v1 was removed. Use `/api/v2`.
* Breaking: the default port is 8471 instead of 8080, which was taken on most computers.
* Breaking: readings live in an SQLite database. The daily CSV files of version 2 were damaged whenever the power
  failed while a line was being written. `pellctl init --import-csv` takes over old files.
* Changed: one stick serves 24 scales.

## 2.6.0 (2023-09-21)

* New: API v2, next to v1. API v1 is deprecated and logs a warning.
* New: swarm alert.

## 2.5.0 (2023-06-08)

* New: `pellctl scales` shows the battery level.
* Fixed: weights above 100 kg were cut off on the dashboard.
