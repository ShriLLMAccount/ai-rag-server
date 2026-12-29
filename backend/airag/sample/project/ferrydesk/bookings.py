"""The bookings of one sailing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta


class SailingFull(Exception):
    """There are not enough free seats."""


class TooLate(Exception):
    """The time for a free cancellation is over."""


@dataclass
class Sailing:
    departure: datetime
    seats: int
    free_cancellation_hours: int
    booked: dict[str, int] = field(default_factory=dict)

    def free_seats(self) -> int:
        return self.seats - sum(self.booked.values())

    def book(self, reference: str, passengers: int) -> None:
        if passengers > self.free_seats():
            raise SailingFull(f"{passengers} seats wanted, {self.free_seats()} free")
        self.booked[reference] = self.booked.get(reference, 0) + passengers

    def cancel(self, reference: str, now: datetime) -> int:
        """Give the seats back and return how many there were."""
        if self.departure - now < timedelta(hours=self.free_cancellation_hours):
            raise TooLate(f"free of charge only until {self.free_cancellation_hours} hours before departure")
        return self.booked.pop(reference)
