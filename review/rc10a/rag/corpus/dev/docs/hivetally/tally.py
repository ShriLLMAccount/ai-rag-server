"""Booking and harvest helpers for Hivetally."""

from dataclasses import dataclass
from datetime import date, timedelta


class BookingRefused(Exception):
    """Raised when a booking breaks a rule."""


@dataclass(frozen=True)
class Booking:
    member_id: int
    day: date
    hours: float


def week_start(day: date) -> date:
    """Return the Monday of the week that contains day."""
    return day - timedelta(days=day.weekday())


def booked_hours(bookings, member_id: int, day: date) -> float:
    """Sum the hours a member has booked in the week of day."""
    start = week_start(day)
    end = start + timedelta(days=7)
    return sum(
        b.hours
        for b in bookings
        if b.member_id == member_id and start <= b.day < end
    )


def can_book(bookings, new: Booking, weekly_limit: float) -> bool:
    """True if the new booking keeps the member within the weekly limit."""
    if new.hours <= 0:
        raise BookingRefused("hours must be positive")
    used = booked_hours(bookings, new.member_id, new.day)
    return used + new.hours <= weekly_limit


def sellable(batch_prefix: str, moisture: float, limits: dict) -> bool:
    """Check the moisture of a batch against the limit of its product.

    An unknown prefix is never sellable, so a typing error cannot
    release a wet batch by accident.
    """
    limit = limits.get(batch_prefix)
    if limit is None:
        return False
    return moisture <= limit
