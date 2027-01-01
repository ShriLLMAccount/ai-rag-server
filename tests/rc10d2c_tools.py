"""What the tests of RC10D.2C share: storage that fails at a chosen step, and a look at what is really stored.

``Faults`` is a simulation: the error is raised by the test at the place where SQLite or the kernel would raise it, with the same codes. The tests on
a file system that is really full (``SmallDisk`` in test_rc7_faults.py, and test_rc10d2c_small_disk.py) are the counterpart."""

from __future__ import annotations

import errno
import hashlib
import os
import sqlite3
import stat
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

SQL = {"full": (sqlite3.SQLITE_FULL, "database or disk is full"), "io": (sqlite3.SQLITE_IOERR, "disk I/O error"), "busy": (sqlite3.SQLITE_BUSY, "database is locked"),
       "read_only": (sqlite3.SQLITE_READONLY, "attempt to write a readonly database")}
SYSTEM = {"full": errno.ENOSPC, "quota": errno.EDQUOT, "io": errno.EIO, "read_only": errno.EROFS}
WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE", "COMMIT")
# Bookkeeping: a request that is repeated writes it again, and nobody takes it for a result.
NOT_COUNTED = {"sessions", "audit_log", "provider_usage", "provider_checks", "provider_failures", "sqlite_sequence", "sqlite_stat1", "login_attempts"}


def sql_error(kind: str) -> sqlite3.OperationalError:
    code, text = SQL["full" if kind == "quota" else kind]
    exc = sqlite3.OperationalError(text)
    exc.sqlite_errorcode = code  # type: ignore[attr-defined]
    return exc


class _Connection:
    """Every statement goes through ``Faults.step`` first."""

    def __init__(self, real: sqlite3.Connection, faults: Faults) -> None:
        self.__dict__.update(real=real, faults=faults)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.real, name, value)

    def execute(self, sql: str, params: Any = ()) -> Any:
        return self.faults.step(sql, lambda: self.real.execute(sql, params))

    def executemany(self, sql: str, params: Any) -> Any:
        return self.faults.step(sql, lambda: self.real.executemany(sql, params))


class Faults:
    """``arm(n)``: the n-th step that stores something fails, and as long as it ``lasts`` every one after it. What needs no room (deleting and renaming
    files, rolling back) goes on working, as it does on a full disk."""

    def __init__(self, ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ctx, self.kind, self.at, self.lasts, self.after, self.only = ctx, "", 0, True, False, ""
        self.count, self.hit, self.steps = 0, False, []  # type: ignore[var-annotated]
        self._lock = threading.Lock()
        connect = ctx.db._connect
        monkeypatch.setattr(ctx.db, "_connect", lambda: _Connection(connect(), self))
        ctx.db._local = threading.local()
        for name in ("open", "mkdir", "link", "fsync", "write"):
            monkeypatch.setattr(os, name, self._system(name, getattr(os, name)))

    def arm(self, at: int = 1, kind: str = "full", *, only: str = "", lasts: bool = True, after: bool = False) -> None:
        """``only``: counts steps that contain this. ``after``: a COMMIT is done, and then reported as failed."""
        self.count, self.hit, self.steps = 0, False, []
        self.at, self.only, self.lasts, self.after, self.kind = at, only, lasts, after, kind

    def disarm(self) -> None:
        self.kind = ""

    def _fails(self, what: str) -> bool:
        with self._lock:
            if not self.kind or (self.only and self.only not in what):
                return False
            self.count += 1
            self.steps.append(what[:90])
            fails = self.count == self.at or (self.lasts and self.count > self.at)
            self.hit = self.hit or fails
            return fails

    def step(self, sql: str, work: Callable[[], Any]) -> Any:
        if sql.lstrip()[:7].upper().startswith(WRITES) and self._fails(sql.strip()):
            if self.after and sql.startswith("COMMIT"):
                work()
            raise sql_error(self.kind)
        return work()

    def _system(self, name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kw: Any) -> Any:
            if self.kind and (name != "open" or args[1] & os.O_CREAT) and "/airag/" in sys._getframe(1).f_code.co_filename \
                    and self._fails(f"{name} {args[0]}" if name not in ("fsync", "write") else name):
                raise OSError(SYSTEM.get(self.kind, errno.EIO), os.strerror(SYSTEM.get(self.kind, errno.EIO)), str(args[0]))
            return real(*args, **kw)
        return call

    @contextmanager
    def armed(self, *args: Any, **kw: Any) -> Iterator[Faults]:
        self.arm(*args, **kw)
        try:
            yield self
        finally:
            self.disarm()


def tree(root: Path) -> dict[str, Any]:
    """Every file and folder below ``root``: content and executable bit."""
    out: dict[str, Any] = {}
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        out[str(p.relative_to(root))] = "folder" if stat.S_ISDIR(st.st_mode) else (hashlib.sha256(p.read_bytes()).hexdigest()[:16], bool(st.st_mode & 0o100))
    return out


def stored(data: Path) -> dict[str, Any]:
    """Everything that a user has stored: all rows, without bookkeeping, and all files."""
    conn = sqlite3.connect(f"file:{data / 'airag.db'}?mode=ro", uri=True)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] not in NOT_COUNTED and "fts" not in r[0]]
        out: dict[str, Any] = {n: sorted(map(repr, conn.execute(f'SELECT * FROM "{n}"'))) for n in names if n != "patches"}  # noqa: S608 - names of the schema
        # When and by whom an attempt was made, and how it ended, is a record of it; the proposal is what has to stay as it was.
        out["patches"] = sorted(map(repr, conn.execute("SELECT id, project_id, status, files_json, diff_text, applied_at FROM patches")))
    finally:
        conn.close()
    return out | {"files": {d: tree(data / d) for d in ("workspaces", "uploads")}}


def difference(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    out = [f"{t}: -{len(set(a[t]) - set(b[t]))} +{len(set(b[t]) - set(a[t]))}" for t in a if t != "files" and a[t] != b[t]]
    for d in a["files"]:
        out += [f"{d}/{p}" for p in sorted({*a["files"][d], *b["files"][d]}) if a["files"][d].get(p) != b["files"][d].get(p)]
    return out


def says(r: Any) -> str:
    """What the answer claims: done | nothing (was changed) | partial | unknown | ? (an error that says nothing about it)."""
    if r.status_code < 400:
        return "done"
    body = r.json()
    text = str(body.get("detail")).lower()
    if body.get("outcome") == "rejected" or "nothing was" in text or "nothing has" in text:
        return "nothing"
    return str(body.get("outcome") or "?")


def audits(ctx: Any, action: str) -> int:
    return int(ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = ?", (action,)))


def caught_up(ctx: Any) -> None:
    """What the server does by itself every few seconds."""
    if hasattr(ctx, "catch_up"):
        ctx.catch_up()
