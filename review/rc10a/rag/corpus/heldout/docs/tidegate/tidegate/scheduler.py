"""Berth assignment for Tidegate."""

from dataclasses import dataclass
from datetime import datetime, timedelta


class BerthConflictError(Exception):
    """Raised when no berth is free and deep enough for a sailing."""


@dataclass(frozen=True)
class Vessel:
    code: str
    draught_m: float
    freight: bool = False


@dataclass(frozen=True)
class Berth:
    name: str
    depth_m: float
    freight: bool = False


@dataclass(frozen=True)
class Sailing:
    service: str
    vessel: Vessel
    arrives: datetime
    departs: datetime


def is_deep_enough(vessel: Vessel, berth: Berth, tide_m: float, clearance_m: float) -> bool:
    """Compare available water with draught plus clearance."""
    return berth.depth_m + tide_m >= vessel.draught_m + clearance_m


def sort_key(sailing: Sailing):
    """Earlier arrivals first; on a tie the deeper vessel goes first."""
    return (sailing.arrives, -sailing.vessel.draught_m)


def assign_berths(sailings, berths, tide_at, clearance_m=0.6, turnaround_min=20):
    """Return a dict that maps each service number to a berth name.

    ``tide_at`` is a function that takes a datetime and returns the
    height of tide in metres. The lowest tide during the whole stay is
    used, not the tide at arrival, so a vessel can never sit on the
    bottom while it is loading.
    """
    gap = timedelta(minutes=turnaround_min)
    free_from = {berth.name: datetime.min for berth in berths}
    plan = {}
    for sailing in sorted(sailings, key=sort_key):
        tide = min(tide_at(sailing.arrives), tide_at(sailing.departs))
        candidates = [
            b
            for b in berths
            if b.freight == sailing.vessel.freight
            and free_from[b.name] <= sailing.arrives
            and is_deep_enough(sailing.vessel, b, tide, clearance_m)
        ]
        if not candidates:
            raise BerthConflictError(sailing.service)
        # Take the shallowest berth that fits, to keep deep water free.
        best = min(candidates, key=lambda b: b.depth_m)
        plan[sailing.service] = best.name
        free_from[best.name] = sailing.departs + gap
    return plan
