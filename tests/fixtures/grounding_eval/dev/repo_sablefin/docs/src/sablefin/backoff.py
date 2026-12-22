"""Pauses between attempts.

The numbers come from a week of listening to the Farrow Bank link: most gaps are shorter than ten seconds, and almost
none of the longer ones end before a minute and a half.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class TidalBackoff:
    """Exponential pause with a ceiling and a little randomness."""

    base_s: float = 1.5
    factor: float = 2.2
    cap_s: float = 95.0
    jitter: float = 0.15  # fraction added or removed at random

    def raw(self, failures: int) -> float:
        """Pause in seconds after ``failures`` failed attempts in a row (1 = the first failure), without jitter."""
        if failures < 1:
            raise ValueError("failures starts at 1")
        return min(self.cap_s, self.base_s * self.factor ** (failures - 1))

    def pause(self, failures: int, floor_s: float = 0.0) -> float:
        """Pause with jitter; ``floor_s`` is what the other side asked for, if it asked."""
        spread = random.uniform(1 - self.jitter, 1 + self.jitter)
        return max(floor_s, self.raw(failures) * spread)


@dataclass(frozen=True)
class FlatBackoff:
    """The same pause every time. Used where nobody is waiting for the result."""

    pause_s: float = 4.5

    def pause(self, failures: int, floor_s: float = 0.0) -> float:
        return max(floor_s, self.pause_s)
