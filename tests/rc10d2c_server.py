"""The real server, which fails, waits or is killed at a step that is named from outside: python rc10d2c_server.py <directory with the orders> serve

A step is an SQL statement that writes, a COMMIT (with the statements of its transaction, so that one can be told from another), or opening for writing, making a directory, linking, renaming, flushing and removing
a file. Started by ``Disk.serve(obeys=True)``; see ``Disk.order``. Killed means SIGKILL: no ``finally``, no commit. What the kernel has got is not lost."""

from __future__ import annotations

import errno
import json
import os
import signal
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend")]

ORDERS = Path(sys.argv[1])
LOCK = threading.Lock()
SEEN: dict[float, int] = {}
SQL = {"full": (sqlite3.SQLITE_FULL, "database or disk is full"), "io": (sqlite3.SQLITE_IOERR, "disk I/O error")}
WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE", "COMMIT", "ROLLBACK")
REAL = {name: getattr(os, name) for name in ("open", "mkdir", "link", "rename", "replace", "fsync", "unlink", "rmdir")}


def step(what: str) -> tuple[str, bool]:
    """What is to be done at this step: an error, or nothing; and whether the process ends after it."""
    try:
        with open(ORDERS / "order") as fh:
            order = json.load(fh)
    except (OSError, ValueError):
        return "", False
    if not all(m in what for m in order["match"]):
        return "", False
    with LOCK:
        n = SEEN[order["id"]] = SEEN.get(order["id"], 0) + 1
    if n != order["nth"] and not (order["lasts"] and n > order["nth"]):
        return "", False
    with open(ORDERS / "done", "a") as fh:
        fh.write(what[:200] + "\n")
    if order["do"] == "kill":
        os.kill(os.getpid(), signal.SIGKILL)
    if order["do"] == "hold":
        while (ORDERS / "order").exists():
            time.sleep(0.01)
    return order["do"] if order["do"] in SQL else "", order["do"] == "kill after"


class Connection:
    def __init__(self, real: sqlite3.Connection) -> None:
        self.__dict__.update(real=real, since=[])

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self.real, name, value)

    def execute(self, sql: str, params: Any = ()) -> Any:
        return self._do(sql, params, self.real.execute)

    def executemany(self, sql: str, params: Any) -> Any:
        return self._do(sql, (), lambda s, _: self.real.executemany(s, params))

    def _do(self, sql: str, params: Any, work: Any) -> Any:
        if not sql.lstrip()[:8].upper().startswith(WRITES):
            if sql.startswith("BEGIN"):
                self.since.clear()
            return work(sql, params)
        what = " ".join(sql.split())
        self.since.append(what)
        error, ends = step(" of ".join([what, " | ".join(self.since[:-1])]) if what == "COMMIT" else what)
        if error:
            exc = sqlite3.OperationalError(SQL[error][1])
            exc.sqlite_errorcode = SQL[error][0]  # type: ignore[attr-defined]
            raise exc
        out = work(sql, params)
        if ends:
            os.kill(os.getpid(), signal.SIGKILL)
        return out


def system(name: str) -> Any:
    def call(*args: Any, **kw: Any) -> Any:
        if (name == "open" and not args[1] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR)) or "/airag/" not in sys._getframe(1).f_code.co_filename:
            return REAL[name](*args, **kw)
        error, ends = step(f"{name} {' '.join(str(a) for a in args[:2])}")
        if error:
            code = errno.ENOSPC if error == "full" else errno.EIO
            raise OSError(code, os.strerror(code), str(args[0]))
        out = REAL[name](*args, **kw)
        if ends:
            os.kill(os.getpid(), signal.SIGKILL)
        return out
    return call


if __name__ == "__main__":
    from airag.cli import main
    from airag.db.database import Database
    from airag.workspace import safefs

    connect = Database._connect
    Database._connect = lambda self: Connection(connect(self))  # type: ignore[method-assign, assignment, return-value]
    for name in REAL:
        setattr(os, name, system(name))
    move = safefs._renameat2  # files that change places: a renaming, too

    def call(src_fd: int, src: Any, dst_fd: int, dst: Any, flags: int) -> None:
        error, ends = step(f"rename {src} {dst}")
        if error:
            raise OSError(errno.ENOSPC if error == "full" else errno.EIO, "synthetic", str(dst))
        move(src_fd, src, dst_fd, dst, flags)
        if ends:
            os.kill(os.getpid(), signal.SIGKILL)
    safefs._renameat2 = call
    sys.exit(main(sys.argv[2:]))
