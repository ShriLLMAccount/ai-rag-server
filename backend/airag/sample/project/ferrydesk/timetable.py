"""Departures from Port Ostrel."""

from __future__ import annotations

from datetime import time

SUMMER = [time(7, 15), time(10, 40), time(14, 5), time(18, 30)]
WINTER = [time(8, 20), time(15, 45)]


def next_departure(now: time, summer: bool) -> time | None:
    """The next departure of the same day, or None after the last one."""
    for departure in SUMMER if summer else WINTER:
        if departure >= now:
            return departure
    return None
