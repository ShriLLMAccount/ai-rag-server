"""Server-side login sessions."""

import time


class SessionStore:
    def __init__(self, idle_timeout_minutes: int = 45) -> None:
        self.idle_timeout = idle_timeout_minutes * 60
        self._sessions: dict[str, float] = {}

    def touch(self, session_id: str) -> None:
        self._sessions[session_id] = time.time()

    def expire_idle_sessions(self) -> int:
        """Remove sessions that were inactive longer than the idle timeout."""
        cutoff = time.time() - self.idle_timeout
        stale = [s for s, seen in self._sessions.items() if seen < cutoff]
        for s in stale:
            del self._sessions[s]
        return len(stale)
