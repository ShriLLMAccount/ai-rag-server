"""A lease file that keeps two processes from changing the same data directory.

The file holds the name of the owner and the time of the last renewal, as JSON. Whoever holds the lease renews it from
a background thread. If the holder dies, the lease simply gets old and the next process takes it over. The reasons for
doing it this way are in adr/0007-lease-files.md.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from marrow.errors import SplintHeld, SplintLost

log = logging.getLogger("marrow.splint")

FILE_NAME = "marrow.splint"

# Extra patience on top of the lease time before a stale lease is taken over, for clocks that disagree a little.
TAKEOVER_SLACK_S = 5.0


@dataclass(frozen=True)
class Lease:
    owner: str
    renewed_at: float


def default_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


class Splint:
    """Use as a context manager around anything that renames or deletes files below `root`."""

    def __init__(
        self,
        root: Path,
        ttl_s: float = 45.0,
        owner: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = root / FILE_NAME
        self.ttl_s = ttl_s
        self.owner = owner or default_owner()
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.lost = False

    # -- the lease itself ------------------------------------------------------------------------------------------

    def peek(self) -> Lease | None:
        """The current lease, or None when there is none or the file cannot be parsed."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return Lease(str(data["owner"]), float(data["renewed_at"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def acquire(self) -> None:
        """Take the lease or raise SplintHeld. Does not wait: callers have better things to do than block."""
        current = self.peek()
        if current is not None and current.owner != self.owner:
            age = self._clock() - current.renewed_at
            if age < self.ttl_s + TAKEOVER_SLACK_S:
                raise SplintHeld(f"{current.owner} holds {self.path}, renewed {age:.0f} s ago")
            log.warning("taking over the lease of %s after %.0f s of silence", current.owner, age)
        self._write()
        self.lost = False

    def renew(self) -> None:
        """Refresh the time stamp. Raises SplintLost if the file now names somebody else, or is gone."""
        current = self.peek()
        if current is None or current.owner != self.owner:
            self.lost = True
            raise SplintLost(f"{self.path} now belongs to {current.owner if current else 'nobody'}")
        self._write()

    def release(self) -> bool:
        """Give the lease back. Returns False, and leaves the file alone, if it was no longer ours."""
        current = self.peek()
        if current is None or current.owner != self.owner:
            return False
        self.path.unlink(missing_ok=True)
        return True

    def _write(self) -> None:
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"owner": self.owner, "renewed_at": self._clock()}), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- keeping it alive ------------------------------------------------------------------------------------------

    def _keep_alive(self) -> None:
        while not self._stop.wait(self.ttl_s / 3):
            try:
                self.renew()
            except SplintLost:
                log.error("lost the lease on %s", self.path)
                return

    def __enter__(self) -> Splint:
        self.acquire()
        self._stop.clear()
        self._thread = threading.Thread(target=self._keep_alive, name="splint", daemon=True)
        self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.release()
