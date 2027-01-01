"""Which version a database belongs to, and whether this one can use it. Asked before anything is exchanged, moved aside or migrated."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any

from ..db import migrate

Migrations = list[tuple[int, str, str]]


def state_of(db_file: Path, known: Migrations | None = None) -> dict[str, Any]:
    """``state``: new | current | pending | newer | damaged. Changes nothing. ``sqlite3.OperationalError``: it cannot be opened at all."""
    every = migrate.available_migrations() if known is None else known
    newest = max(v for v, _, _ in every)
    out: dict[str, Any] = {"state": "new", "schema": None, "newest": newest, "pending": []}
    if not db_file.is_file() or db_file.stat().st_size == 0:
        return out
    try:
        conn = sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=rw", uri=True, timeout=10)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            applied = {r[0]: r[1] for r in conn.execute("SELECT version, checksum FROM schema_migrations")} if "schema_migrations" in tables else {}
        finally:
            conn.close()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as exc:
        return out | {"state": "damaged", "error": str(exc)}
    if not applied:
        # Interrupted while it was being created; or not a database of this application.
        return out if tables <= {"schema_migrations"} else out | {"state": "damaged", "error": "it was not made by this application"}
    out["schema"] = max(applied)
    sums = {v: hashlib.sha256(sql.encode()).hexdigest() for v, _, sql in every}
    if unknown := sorted(set(applied) - set(sums)):
        return out | {"state": "newer", "unknown": unknown}
    if other := [v for v, c in applied.items() if sums[v] != c]:
        return out | {"state": "damaged", "error": f"migration {other[0]} is not the one that this version contains"}
    out["pending"] = [n for v, n, _ in every if v not in applied]
    return out | {"state": "pending" if out["pending"] else "current"}


def why_not(db_file: Path) -> tuple[str, dict[str, Any]]:
    """Why this version cannot go on with a database that is to take the place of another one, "" if it can; and its state."""
    try:
        st = state_of(db_file)
    except sqlite3.Error as exc:
        return f"its database cannot be read: {exc}", {"state": "damaged", "schema": None, "error": str(exc)}
    if st["state"] == "new":
        return "its database is empty", st
    if st["state"] == "newer":
        return f"it belongs to a newer version (database schema {st['schema']}, this version knows {st['newest']}). Use it with that version or a newer one", st
    if st["state"] == "damaged":
        error = st["error"]
        return (f"its database cannot be used: {error}" if "application" in error or "migration" in error else f"its database cannot be read: {error}"), st
    return "", st
