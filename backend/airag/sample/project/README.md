# Ferry desk

Booking desk software of the Skerry Line, a small ferry company in Port Ostrel. The company, the prices and the people are
invented: this project exists to try out a program that answers questions about files.

* `ferrydesk/fares.py` works out prices.
* `ferrydesk/bookings.py` keeps the bookings of one sailing.
* `ferrydesk/timetable.py` finds the next departure.
* `config/desk.toml` holds everything that the office changes itself.

Passengers may cancel free of charge up to 24 hours before departure.

## Tests

    python -m unittest discover -s tests

The project needs Python 3.11 or newer and nothing else.
