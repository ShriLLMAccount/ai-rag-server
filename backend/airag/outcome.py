"""What a request has changed so far, so that a failure is reported as what it is.

A full disk can stop a request at any point: before anything was stored, between two steps, or after everything was done and only its entry in
the audit log is missing. "Nothing was saved, try again" is right in the first case alone; in the others a repetition makes a second project or
asks a paid model twice. Whatever makes something permanent says so here (``Database.tx`` for every transaction, ``safefs`` for every file of a
workspace), and what answers a failed request (``api/app.py``) says what it finds.

Everything here is about one request and lives as long as it does. Without a request nothing is noted.
"""

from __future__ import annotations

import contextlib
import contextvars
import errno
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field

# What can be said of a request that ended with an error. The first is claimed only if nothing at all was noted.
REJECTED, PARTIAL, UNKNOWN = "rejected", "partial", "unknown"

FULL, NOT_WRITABLE, BUSY, DAMAGED = "full", "not_writable", "busy", "damaged"
_SQLITE = {5: BUSY, 6: BUSY, 8: NOT_WRITABLE, 10: NOT_WRITABLE, 11: DAMAGED, 13: FULL, 14: DAMAGED, 26: DAMAGED}
_SYSTEM = {errno.ENOSPC: FULL, errno.EDQUOT: FULL, errno.EROFS: NOT_WRITABLE, errno.EIO: NOT_WRITABLE}


def storage_trouble(exc: BaseException | None) -> str:
    """Which kind of trouble with the storage this is, or "" if it is none. An error that was raised because of another one counts as that one."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, sqlite3.Error):
            kind = _SQLITE.get((getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF, "")
        else:
            kind = _SYSTEM.get(exc.errno or 0, "") if isinstance(exc, OSError) else ""
        if kind:
            return kind
        exc = exc.__cause__
    return ""


@dataclass
class Outcome:
    commits: int = 0  # transactions that are in the database
    files: list[str] = field(default_factory=list)  # what was done to files of a workspace, in order
    unknown: bool = False  # a commit ended with an error that does not say whether it is on the disk
    made: dict[str, str] = field(default_factory=dict)  # kind -> id of what the request has created and the caller should know
    missing: list[str] = field(default_factory=list)  # what was done is complete, and this beside it is not

    def kind(self) -> str:
        return UNKNOWN if self.unknown else PARTIAL if self.commits or self.files else REJECTED


_current: contextvars.ContextVar[Outcome | None] = contextvars.ContextVar("airag_outcome", default=None)


def current() -> Outcome | None:
    return _current.get()


@contextlib.contextmanager
def request() -> Iterator[Outcome]:
    """Work that is done in threads or tasks for this request notes in the same place."""
    o = Outcome()
    token = _current.set(o)
    try:
        yield o
    finally:
        _current.reset(token)


@contextlib.contextmanager
def aside() -> Iterator[None]:
    """For bookkeeping that a repeated request would do again without harm, such as when a session was last seen."""
    token = _current.set(None)
    try:
        yield
    finally:
        _current.reset(token)


def committed() -> None:
    if (o := _current.get()) is not None:
        o.commits += 1


def uncertain() -> None:
    if (o := _current.get()) is not None:
        o.unknown = True


def file_changed(what: str) -> None:
    if (o := _current.get()) is not None and len(o.files) < 1000:
        o.files.append(what)


def undone(mark: int) -> None:
    """The files that were changed since ``mark`` (the length of the list then) are as they were before."""
    if (o := _current.get()) is not None:
        del o.files[mark:]


def files_so_far() -> int:
    return len(o.files) if (o := _current.get()) is not None else 0


def made(kind: str, id_: str) -> None:
    if (o := _current.get()) is not None:
        o.made[kind] = id_


def missing(what: str) -> None:
    if (o := _current.get()) is not None and what not in o.missing:
        o.missing.append(what)
