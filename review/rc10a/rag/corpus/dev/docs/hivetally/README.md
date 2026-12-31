# Hivetally

Hivetally is the small booking and record program of the Quellmoor Apiary Cooperative. It stores extractor bookings, mite treatments and harvest weights.

## Requirements

- Python 3.10 or newer
- SQLite, which is part of Python

## Start

```
python -m hivetally.serve --settings settings.json
```

The web page is then available on port 7070. The port can be changed with `web_port` in `settings.json`.

## Booking rules

`tally.py` contains the function `can_book`. It refuses a booking if the member would go over the weekly limit. The limit is read from `weekly_limit_hours`.

## Backups

The database file is copied to the backup folder every night at 02:15. Copies older than 30 days are deleted automatically. A restore is done by hand: stop the program, replace the file and start the program again.

## Not included

There is no login for guests, no mobile app and no export to spreadsheets. Hivetally does not send e-mails. If you need an export, ask the treasurer, who can read the database directly.

## Tests

```
python -m unittest
```
