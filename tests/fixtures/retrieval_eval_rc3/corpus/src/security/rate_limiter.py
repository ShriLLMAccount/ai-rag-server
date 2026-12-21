"""Protects the public interface from floods of calls."""
import time
from collections import deque


class SlidingWindowLimiter:
    """Allows each client a fixed number of calls per time window and refuses the rest."""

    def __init__(self, max_calls, window_seconds):
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._calls = {}

    def allow(self, client_id):
        q = self._calls.setdefault(client_id, deque())
        now = time.time()
        while q and now - q[0] > self.window_seconds:
            q.popleft()
        if len(q) >= self.max_calls:
            return False
        q.append(now)
        return True
