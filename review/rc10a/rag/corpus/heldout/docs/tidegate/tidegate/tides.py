"""Tide heights between high water and low water."""

import math
from datetime import datetime


class TideDataMissing(Exception):
    """Raised when the tide table has no entry around the wanted time."""


# A gap longer than this between two table entries means that the
# table is damaged. Normal gaps are a little more than six hours.
MAX_GAP_HOURS = 9


def height_at(table, when: datetime) -> float:
    """Return the height of tide in metres above chart datum.

    ``table`` is a list of (datetime, height) pairs for high and low
    water, sorted by time. Between two entries the height follows half
    a cosine wave: slow near high and low water, fast in the middle.
    A straight line would be wrong by up to 0.4 m on spring tides.
    """
    for (t0, h0), (t1, h1) in zip(table, table[1:]):
        if t0 <= when <= t1:
            gap_hours = (t1 - t0).total_seconds() / 3600
            if gap_hours > MAX_GAP_HOURS:
                raise TideDataMissing(f"gap of {gap_hours:.1f} h in tide table")
            share = (when - t0) / (t1 - t0)
            return h0 + (h1 - h0) * (1 - math.cos(math.pi * share)) / 2
    raise TideDataMissing(f"no tide data for {when:%Y-%m-%d %H:%M}")


def to_feet(metres: float) -> float:
    """Convert metres to feet for visiting vessels."""
    return round(metres / 0.3048, 1)
