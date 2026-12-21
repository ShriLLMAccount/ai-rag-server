"""Small in-memory rate limiters.

These protect a single-process deployment. They reset on restart, which is
acceptable for a single-user home server; documented in KNOWN_ISSUES.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """Allow at most ``limit`` events per ``window_s`` per key."""

    def __init__(self, limit: int, window_s: float, max_keys: int = 50_000) -> None:
        self.limit = limit
        self.window_s = window_s
        self.max_keys = max_keys
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, t: float) -> deque[float]:
        q = self._events[key]
        while q and q[0] <= t - self.window_s:
            q.popleft()
        return q

    def hit(self, key: str) -> None:
        t = time.monotonic()
        with self._lock:
            if len(self._events) > self.max_keys:
                self._events.clear()  # crude bound on memory under key-spraying
            self._prune(key, t).append(t)

    def blocked(self, key: str) -> bool:
        t = time.monotonic()
        with self._lock:
            return len(self._prune(key, t)) >= self.limit

    def retry_after(self, key: str) -> int:
        t = time.monotonic()
        with self._lock:
            q = self._prune(key, t)
            if len(q) < self.limit:
                return 0
            return max(1, int(q[0] + self.window_s - t) + 1)

    def check_and_hit(self, key: str) -> bool:
        """Record an event; return False if the key was already over the limit."""
        t = time.monotonic()
        with self._lock:
            if len(self._events) > self.max_keys:
                self._events.clear()
            q = self._prune(key, t)
            if len(q) >= self.limit:
                return False
            q.append(t)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)
