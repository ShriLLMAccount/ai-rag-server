"""SQLite persistence layer (WAL mode).

Design notes:

* One SQLite file holds all application state. WAL mode allows concurrent
  readers with a single writer; ``busy_timeout`` absorbs short write waits.
* Connections are cached per thread. FastAPI runs sync work in a thread pool
  and async handlers on the event loop thread; each gets its own connection.
* Write transactions use ``BEGIN IMMEDIATE`` so lock upgrades cannot deadlock.
* Backups must use :meth:`Database.backup_to` (SQLite online backup API),
  never a raw file copy of a live database.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .. import outcome


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex}"


def now() -> float:
    return time.time()


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, default=str)


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    return json.loads(value)


# Python gives its global lock away and takes it back at every row. With more threads than this doing so at once, they spend their
# time waiting for each other: 20 clients got 30 answers per second where one got 280.
READERS = 2


class Database:
    def __init__(self, path: Path | str, *, timeout_s: float = 10.0) -> None:
        self.path = str(path)
        self.timeout_s = timeout_s
        self._local = threading.local()
        self._all: list[tuple[threading.Thread, sqlite3.Connection]] = []
        self._lock = threading.Lock()
        self._closed = False
        self._readers = threading.BoundedSemaphore(READERS)
        self._file: tuple[int, int] | None = None
        # Entries of the audit log about actions that are done, but that the disk did not take. See core/audit.py.
        self.unaudited: list[tuple[Any, ...]] = []
        self.unaudited_lost = 0
        self.unaudited_lock, self.unaudited_writer = threading.Lock(), threading.Lock()

    # -- connection management -------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path,
            timeout=self.timeout_s,
            isolation_level=None,  # explicit transaction control
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")  # what was confirmed, above all an approval that was used, survives a power cut
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(f"PRAGMA busy_timeout={int(self.timeout_s * 1000)}")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA secure_delete=ON")  # overwrites what is deleted. Debian builds SQLite with this, others do not
        conn.execute("PRAGMA journal_size_limit=67108864")  # a large import leaves no large write-ahead log for ever
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError("database is closed")
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._connect()
            self._local.conn = c
            with self._lock:
                # The web framework ends idle threads and starts new ones. The connections of ended ones are of use to nobody,
                # and each holds open files.
                known = [(t, old, t.is_alive()) for t, old in self._all]  # asked once: a thread can end between two questions
                ended = [old for _, old, alive in known if not alive]
                self._all = [(t, old) for t, old, alive in known if alive] + [(threading.current_thread(), c)]
            for old in ended:
                with contextlib.suppress(sqlite3.Error):
                    old.close()
        return c

    def readable(self) -> bool:
        """Reads from the file, and makes sure that it is still the one that was opened (a volume can go away)."""
        self.conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
        try:
            st = os.stat(self.path)
        except OSError:
            return False
        self._file = self._file or (st.st_dev, st.st_ino)
        return self._file == (st.st_dev, st.st_ino)

    def close(self) -> None:
        self._closed = True
        with self._lock:
            for _, c in self._all:
                with contextlib.suppress(Exception):
                    c.close()
            self._all.clear()
        self._local = threading.local()

    # -- transactions ------------------------------------------------------
    @property
    def in_transaction(self) -> bool:
        """Whether this thread is inside ``tx``: what it writes now is stored together with the rest, or not at all."""
        return getattr(self._local, "depth", 0) > 0

    @contextlib.contextmanager
    def impatient(self, wait_s: float = 0.25) -> Iterator[None]:
        """For writes on the event loop that can be left out this time: they do not wait long for another writer."""
        c = self.conn
        c.execute(f"PRAGMA busy_timeout={int(wait_s * 1000)}")
        try:
            yield
        finally:
            c.execute(f"PRAGMA busy_timeout={int(self.timeout_s * 1000)}")

    @contextlib.contextmanager
    def tx(self, *, relaxed: bool = False) -> Iterator[sqlite3.Connection]:
        """Write transaction (BEGIN IMMEDIATE). Nested use joins the outer one.

        ``relaxed``: for many small transactions with data that can be computed again. A power cut may undo the last ones.
        """
        c = self.conn
        depth = getattr(self._local, "depth", 0)
        if depth > 0:
            self._local.depth = depth + 1
            try:
                yield c
            finally:
                self._local.depth -= 1
            return
        if relaxed:
            c.execute("PRAGMA synchronous=NORMAL")
        try:
            c.execute("BEGIN IMMEDIATE")
            self._local.depth = 1
            try:
                yield c
            except BaseException:
                self._local.depth = 0
                with contextlib.suppress(Exception):
                    c.execute("ROLLBACK")
                raise
            self._local.depth = 0
            try:
                c.execute("COMMIT")
            except BaseException as exc:
                with contextlib.suppress(Exception):  # otherwise the next transaction of this thread could not begin
                    c.execute("ROLLBACK")
                # Full or busy: the end of the transaction was not written, so it is not there. After an error of the device it can be: its last
                # part may be in the write-ahead log although it could not be confirmed, and a start after a crash would read it.
                if outcome.storage_trouble(exc) not in (outcome.FULL, outcome.BUSY):
                    outcome.uncertain()
                raise
            outcome.committed()
        finally:
            if relaxed:
                c.execute("PRAGMA synchronous=FULL")

    # -- helpers -----------------------------------------------------------
    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        if getattr(self._local, "depth", 0) > 0:
            return self.conn.execute(sql, params)
        with self.tx() as c:
            return c.execute(sql, params)

    def query(self, sql: str, params: Any = ()) -> list[sqlite3.Row]:
        conn = self.conn
        # The event loop does not wait for a long search of somebody else, and nobody waits for ever.
        turn = self._readers.acquire(timeout=0.01 if asyncio._get_running_loop() else 1.0)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            if turn:
                self._readers.release()

    def one(self, sql: str, params: Any = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql: str, params: Any = (), default: Any = None) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return default if row is None else row[0]

    def backup_to(self, dest: Path | str) -> None:
        """WAL-consistent online backup using the SQLite backup API."""
        dest_conn = sqlite3.connect(str(dest))
        try:
            src = self._connect()
            try:
                src.backup(dest_conn)
            finally:
                src.close()
            dest_conn.execute("PRAGMA journal_mode=DELETE")
        finally:
            dest_conn.close()

    def integrity_check(self) -> str:
        return str(self.scalar("PRAGMA integrity_check", default="unknown"))


def row_to_dict(row: sqlite3.Row | None, json_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for f in json_fields:
        if f in d:
            d[f] = loads(d[f], default=None)
    return d
