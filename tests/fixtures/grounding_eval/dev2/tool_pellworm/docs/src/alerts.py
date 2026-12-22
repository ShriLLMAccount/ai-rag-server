"""Alert rules. Every rule looks at the readings of one scale and returns an alert or nothing."""

from __future__ import annotations

from dataclasses import dataclass

COOLDOWN_MIN = 40      # the same rule stays silent for this long after an alert
QUIET_FROM = 22
QUIET_TO = 6


@dataclass(frozen=True)
class Alert:
    rule: str
    severity: str      # "info", "warning" or "critical"
    text: str


@dataclass(frozen=True)
class SwarmRule:
    """A swarm takes one and a half to three kilograms of bees along within minutes."""

    drop_g: int = 1800
    window_min: int = 20

    def check(self, weight_then: int, weight_now: int) -> Alert | None:
        if weight_then - weight_now >= self.drop_g:
            return Alert("swarm", "warning", "The colony has probably swarmed.")
        return None


@dataclass(frozen=True)
class LiftRule:
    """Somebody takes the hive off its scale: theft, or the owner forgot to pause the alerts."""

    drop_g: int = 10_000
    window_s: int = 60

    def check(self, weight_then: int, weight_now: int) -> Alert | None:
        if weight_then - weight_now > self.drop_g:
            return Alert("lift", "critical", "The hive was lifted off the scale.")
        return None


@dataclass(frozen=True)
class HeatRule:
    limit_c: float = 38.5

    def check(self, temperature_c: float) -> Alert | None:
        if temperature_c > self.limit_c:
            return Alert("heat", "warning", "The hive is too hot. Check shade and ventilation.")
        return None


def in_quiet_hours(hour: int) -> bool:
    return hour >= QUIET_FROM or hour < QUIET_TO


def route(alert: Alert, hour: int) -> str:
    """Decide what happens to an alert: "send" now or "hold" it for the summary mail at QUIET_TO."""
    if alert.severity == "critical":
        return "send"
    if in_quiet_hours(hour):
        return "hold"
    return "send"


def is_silenced(minutes_since_last: float) -> bool:
    return minutes_since_last < COOLDOWN_MIN
