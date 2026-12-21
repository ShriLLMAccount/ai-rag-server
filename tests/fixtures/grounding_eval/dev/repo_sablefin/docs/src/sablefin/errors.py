"""Exceptions raised by Sablefin.

Every class carries a short code that also appears in the log line, so that a message read over a bad radio link can be
looked up without the traceback. Codes are never reused.
"""

from __future__ import annotations


class SablefinError(Exception):
    """Base class. Catch this one at the edge of your program."""

    code = "SF-000"
    retryable = False

    def __str__(self) -> str:
        return f"[{self.code}] {super().__str__()}"


# 1xx: configuration -------------------------------------------------------


class SettingsError(SablefinError):
    """A key is unknown, has the wrong type or a value outside its range."""

    code = "SF-101"


# 2xx: spool ---------------------------------------------------------------


class SpoolFull(SablefinError):
    """The segment limit is reached and the spool is configured to refuse new readings."""

    code = "SF-203"


class SegmentCorrupt(SablefinError):
    """A record does not match its checksum or a header is not readable."""

    code = "SF-207"


class SpoolLocked(SablefinError):
    """Another process owns the spool directory."""

    code = "SF-209"


# 3xx: relay ---------------------------------------------------------------


class RelayTimeout(SablefinError):
    """No connection, or no acknowledgement in time."""

    code = "SF-311"
    retryable = True


class RelayRejected(SablefinError):
    """The shore station understood the batch and refused it. Sending it again will not help."""

    code = "SF-314"


class RelayBusy(SablefinError):
    """The shore station asked us to come back later."""

    code = "SF-317"
    retryable = True

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
