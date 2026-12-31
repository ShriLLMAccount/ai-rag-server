# Changelog

All dates are release dates. Newest version first.

## 2.3.0 (9 June 2025)

- The departure screen shows a yellow banner when its data is older than 90 seconds.
- The `check` command now ends with exit code 3 when it finds a conflict. Before, it ended with exit code 1.
- Fixed: sailings after midnight were sorted before the first morning sailing.

## 2.2.0 (17 February 2025)

- The default port changed from 8400 to 8417, because 8400 is used by the ticket printer service.
- The default under-keel clearance was lowered from 0.8 m to 0.6 m after the new depth survey was ordered. The harbour master agreed in writing.
- HTTP status 429 from the tide service is no longer retried.

## 2.1.0 (4 November 2024)

- New: plans are stored as JSON. The old text format can still be read but is no longer written.
- Turnaround time can be set in the configuration. The default is 20 minutes.

## 2.0.0 (12 August 2024)

- Rewritten in Python. The spreadsheet that was used before is retired.
- Requires Python 3.11. Support for Python 3.9 has ended.
- The option `--force` was removed. Conflicts must be solved in the sailing list.

## 1.6.0 (2 April 2024)

- Last version based on the spreadsheet. No further fixes will be made.
