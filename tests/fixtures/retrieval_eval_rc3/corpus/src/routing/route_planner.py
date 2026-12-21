"""Plans the sequence of stops for a delivery run."""
from dataclasses import dataclass

MAX_HOPS = 6


@dataclass
class Stop:
    depot_id: str
    eta_minutes: int


class RoutePlanner:
    """Orders the stops of a run so that the total driving time stays small."""

    def __init__(self, distance_lookup):
        self.distance_lookup = distance_lookup

    def plan_route(self, origin, destinations):
        remaining = list(destinations)
        route = [origin]
        while remaining and len(route) <= MAX_HOPS:
            nxt = min(remaining, key=lambda d: self.distance_lookup(route[-1], d))
            route.append(nxt)
            remaining.remove(nxt)
        return route
