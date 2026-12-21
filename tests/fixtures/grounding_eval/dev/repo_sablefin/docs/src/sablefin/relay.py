"""Relays: they take batches from the spool and bring them ashore."""

from __future__ import annotations

import json
import logging
import time
import zlib
from typing import Protocol

from .auth import StationAuth
from .backoff import FlatBackoff, TidalBackoff
from .errors import RelayBusy, RelayRejected, RelayTimeout, SablefinError
from .settings import RelaySettings
from .spool import Spool

log = logging.getLogger("sablefin.relay")


class Transport(Protocol):
    """What a relay needs from an HTTP client. ``sablefin.transport`` has the real one, the tests a fake."""

    def post(self, path: str, body: bytes, headers: dict[str, str], connect_s: float, read_s: float
             ) -> tuple[int, dict[str, str]]: ...


def encode(readings: list[bytes], compress_over: int) -> tuple[bytes, dict[str, str]]:
    body = json.dumps([r.decode("utf-8", "replace") for r in readings]).encode()
    headers = {"Content-Type": "application/json"}
    if len(body) > compress_over:
        body = zlib.compress(body, level=4)
        headers["Content-Encoding"] = "deflate"
    return body, headers


class HarborRelay:
    """The main relay. A batch leaves the spool only when the station has acknowledged it."""

    path = "/v3/ingest"
    max_attempts = 14

    def __init__(self, spool: Spool, transport: Transport, auth: StationAuth, settings: RelaySettings) -> None:
        self.spool = spool
        self.transport = transport
        self.auth = auth
        self.settings = settings
        self.backoff = TidalBackoff()

    def flush(self) -> int:
        """Send one batch. Returns the number of readings acknowledged (0 when there was nothing to send)."""
        readings = self.spool.read_batch(self.settings.batch_size)
        if not readings:
            return 0
        body, headers = encode(readings, self.settings.compress_over_bytes)
        headers.update(self.auth.headers())
        for failures in range(1, self.max_attempts + 1):
            try:
                self._send(body, headers)
                self.spool.commit(len(readings))
                return len(readings)
            except (RelayTimeout, RelayBusy) as exc:
                log.warning("attempt %d of %d: %s", failures, self.max_attempts, exc)
                floor = getattr(exc, "retry_after_s", None) or 0.0
                if failures < self.max_attempts:
                    time.sleep(self.backoff.pause(failures, floor))
        return 0

    def _send(self, body: bytes, headers: dict[str, str]) -> None:
        status, answer = self.transport.post(self.path, body, headers, self.settings.connect_timeout_s,
                                             self.settings.ack_timeout_s)
        if status == 202:
            return
        if status in (429, 503):
            raise RelayBusy(f"station answered {status}", float(answer.get("Retry-After", 0)) or None)
        if status >= 500:
            raise RelayTimeout(f"station answered {status}")
        raise RelayRejected(f"station answered {status}")


class MirrorRelay:
    """Best-effort copy of what the main relay sent. Failures are counted, never raised."""

    path = "/v3/mirror"
    max_attempts = 3
    ack_timeout_s = 12.5

    def __init__(self, transport: Transport, settings: RelaySettings) -> None:
        self.transport = transport
        self.settings = settings
        self.backoff = FlatBackoff()
        self.dropped = 0

    def copy(self, body: bytes, headers: dict[str, str]) -> bool:
        for failures in range(1, self.max_attempts + 1):
            try:
                status, _ = self.transport.post(self.path, body, headers, self.settings.connect_timeout_s,
                                                self.ack_timeout_s)
                if status == 202:
                    return True
            except SablefinError as exc:
                log.info("mirror: %s", exc)
            time.sleep(self.backoff.pause(failures))
        self.dropped += 1
        return False
