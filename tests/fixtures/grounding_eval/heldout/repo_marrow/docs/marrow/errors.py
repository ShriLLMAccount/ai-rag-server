"""Exceptions raised by Marrow, and the exit codes the command line tool turns them into.

Every error derives from MarrowError. The numbers follow the convention of sysexits where one fits, so that a cron
wrapper can tell "try again later" (75) from "somebody has to look at this" (65).
"""

from __future__ import annotations


class MarrowError(Exception):
    """Base class. Catch this to catch everything Marrow raises on purpose."""

    exit_code = 1


class ConfigError(MarrowError):
    """A configuration file or environment variable cannot be used as it is."""

    exit_code = 78


class FrameTooLarge(MarrowError):
    """The payload does not fit into one frame."""

    exit_code = 64

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"payload of {size} bytes is over the limit of {limit} bytes")
        self.size = size
        self.limit = limit


class StrandCorrupt(MarrowError):
    """The structure of a strand is broken: wrong magic, or a header that points past the end of the file."""

    exit_code = 65

    def __init__(self, path: str, offset: int, why: str) -> None:
        super().__init__(f"{path} at byte {offset}: {why}")
        self.offset = offset


class SplintHeld(MarrowError):
    """Another process holds the lease on the data directory. Trying again later usually helps."""

    exit_code = 75


class SplintLost(MarrowError):
    """We held the lease, but somebody else took it over. Stop writing at once."""

    exit_code = 76


class GraftRejected(MarrowError):
    """The station answered and said no. Asking again will not change that."""

    exit_code = 69

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"station refused with {status}: {detail}")
        self.status = status


class GraftExhausted(MarrowError):
    """All attempts to fetch an ossicle failed."""

    exit_code = 70

    def __init__(self, ossicle_id: str, attempts: int, last: str) -> None:
        super().__init__(f"gave up on {ossicle_id} after {attempts} attempts, last problem: {last}")
        self.ossicle_id = ossicle_id
        self.attempts = attempts
