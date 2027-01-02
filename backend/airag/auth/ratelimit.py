"""Small in-memory rate limiters.

These protect a single-process deployment. They reset on restart, which is
acceptable for a single-user home server; documented in KNOWN_ISSUES.
"""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    """Allow at most ``limit`` events per ``window_s`` per key."""

    def __init__(self, limit: int, window_s: float, max_keys: int = 50_000) -> None:
        self.limit = limit
        self.window_s = window_s
        self.max_keys = max_keys
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, t: float) -> deque[float]:
        """Asking about a key leaves nothing behind: whoever is refused can go on asking about other names for ever."""
        q = self._events.get(key)
        if q is None:
            return deque()
        while q and q[0] <= t - self.window_s:
            q.popleft()
        if not q:
            del self._events[key]
        return q

    def _append(self, key: str, q: deque[float], t: float) -> None:
        q.append(t)
        self._events[key] = q

    def hit(self, key: str) -> None:
        t = time.monotonic()
        with self._lock:
            if len(self._events) > self.max_keys:
                self._events.clear()  # crude bound on memory under key-spraying
            self._append(key, self._prune(key, t), t)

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
            self._append(key, q, t)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


class DistinctLimiter:
    """Allow at most ``limit`` different things per ``window_s`` per key: names that one address has failed to sign in with, for example.

    Behind an SSH tunnel or a router everybody has the same address. Somebody who mistypes one password several times is one name here, and is stopped by the
    limit for that name; somebody who tries one password on many names is stopped by this one."""

    def __init__(self, limit: int, window_s: float, max_keys: int = 50_000) -> None:
        self.limit, self.window_s, self.max_keys = limit, window_s, max_keys
        self._seen: dict[str, dict[str, float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, t: float) -> dict[str, float]:
        seen = {k: at for k, at in self._seen.get(key, {}).items() if at > t - self.window_s}
        if seen:
            self._seen[key] = seen
        else:
            self._seen.pop(key, None)
        return seen

    def hit(self, key: str, thing: str) -> None:
        t = time.monotonic()
        with self._lock:
            if len(self._seen) > self.max_keys:
                self._seen.clear()
            seen = self._prune(key, t)
            if thing in seen or len(seen) < self.limit:  # otherwise it is refused already, and there is no need to remember more
                seen[thing] = t
                self._seen[key] = seen

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.limit

    def retry_after(self, key: str) -> int:
        t = time.monotonic()
        with self._lock:
            seen = self._prune(key, t)
            return max(1, int(min(seen.values()) + self.window_s - t) + 1) if len(seen) >= self.limit else 0

    def reset(self, key: str, thing: str) -> None:
        with self._lock:
            if seen := self._seen.get(key):
                seen.pop(thing, None)
