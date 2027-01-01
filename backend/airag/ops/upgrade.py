"""Bringing the data of an older version to the database schema of this one.

The database that is in use is never migrated in place. With the data directory to itself, an upgrade makes a verified
backup, migrates a copy, checks the copy, and exchanges the two by renaming. Whatever fails before that moment leaves the
old database as it was, so the previous version can be started again.

There is no way back through migrations: to return to an older version after the exchange, restore the backup that was made
before it (docs/rc7/UPGRADE_AND_ROLLBACK.md).
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sqlite3
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import Settings
from ..db import Database
from ..db.migrate import MigrationError, available_migrations, migrate
from . import datadir
from .backup import _integrity, fingerprint, run_backup
from .datadir import DataDirError, InUse

log = logging.getLogger("airag.ops")


class UpgradeError(DataDirError):
    pass


def inspect(settings: Settings) -> dict[str, Any]:
    """``state``: new | current | pending | newer | damaged. Changes nothing."""
    newest = max(v for v, _, _ in available_migrations())
    out: dict[str, Any] = {"state": "new", "schema": None, "newest": newest, "pending": []}
    db = settings.db_path
    if not db.is_file() or db.stat().st_size == 0:
        return out
    try:
        conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=rw", uri=True, timeout=10)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            applied = {r[0]: r[1] for r in conn.execute("SELECT version, checksum FROM schema_migrations")} \
                if "schema_migrations" in tables else {}
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        raise UpgradeError(f"the database cannot be opened: {exc}") from exc
    except sqlite3.DatabaseError as exc:
        return out | {"state": "damaged", "error": str(exc)}
    if not applied:
        # Interrupted while it was being created; or not a database of this application.
        return out if tables <= {"schema_migrations"} else out | {"state": "damaged", "error": "it was not made by this application"}
    out["schema"] = max(applied)
    known = {v: hashlib.sha256(sql.encode()).hexdigest() for v, _, sql in available_migrations()}
    if unknown := sorted(set(applied) - set(known)):
        return out | {"state": "newer", "unknown": unknown}
    if other := [v for v, c in applied.items() if known[v] != c]:
        return out | {"state": "damaged", "error": f"migration {other[0]} is not the one that this version contains"}
    out["pending"] = [n for v, n, _ in available_migrations() if v not in applied]
    return out | {"state": "pending" if out["pending"] else "current"}


def _refuse(settings: Settings, st: dict[str, Any]) -> None:
    if st["state"] == "new" and datadir.has_files(settings.data_dir):
        raise UpgradeError(f"{settings.data_dir} holds uploaded files or workspaces, but no database. An empty installation is not created over"
                           " them. Restore a backup, or move uploads, workspaces and patch-backups away to begin anew")
    if st["state"] == "newer":
        raise UpgradeError(f"the data was used by a newer version (database schema {st['schema']}, this version knows {st['newest']})."
                           " Start the newer version again, or restore the backup that was made before the upgrade")
    if st["state"] == "damaged":
        raise UpgradeError(f"{settings.db_path} cannot be used: {st['error']}. Restore the last good backup"
                           " (airag backup list, airag backup restore)")


def _migrated(db_file: Path) -> list[str]:
    """Migrate a database that nobody uses and make one file of it again."""
    db = Database(db_file)
    try:
        applied = migrate(db)
    finally:
        db.close()
    conn = sqlite3.connect(db_file, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    if (found := _integrity(db_file)) != "ok":
        raise UpgradeError(f"the migrated copy failed its check: {found}")
    return applied


def rehearse(settings: Settings) -> dict[str, Any]:
    """Migrate a snapshot and throw it away. The application may be running."""
    st = inspect(settings)
    _refuse(settings, st)
    size = settings.db_path.stat().st_size if settings.db_path.exists() else 0
    out = {**st, "app_version": __version__, "database_bytes": size, "free_bytes": shutil.disk_usage(settings.data_dir).free}
    if st["state"] == "pending":
        datadir.check_space(settings.data_dir, 2 * size, "the rehearsal")
        # The lock keeps the hourly clean-up of a running server away from the copy.
        with datadir.operation(settings.data_dir, "rehearsal of an upgrade", wait_s=30), \
                tempfile.TemporaryDirectory(prefix=datadir.UPGRADE, dir=settings.data_dir) as tmp:
            copy = Path(tmp) / "airag.db"
            conn = sqlite3.connect(settings.db_path, timeout=30, isolation_level=None)
            try:
                conn.execute("VACUUM INTO ?", (str(copy),))
            finally:
                conn.close()
            start = time.monotonic()
            out["would_apply"] = _migrated(copy)
            out["seconds"] = round(time.monotonic() - start, 2)
            from .checks import other_providers

            if other := other_providers(replace(settings, data_dir=Path(tmp))):
                out["providers"] = other
    return out


def _recovery_point(settings: Settings, schema: int) -> dict[str, Any]:
    """The backup to return to. Repeated attempts on the same, unchanged data share one: the same database and the same files."""
    same = [fingerprint(settings), schema]
    last = datadir.read_state(settings.data_dir).get("before_upgrade") or {}
    if last.get("of") == same and Path(str(last.get("path"))).is_file():
        return dict(last)
    info = run_backup(settings, name="airag-before-upgrade", locked=True)
    if not info.get("verified"):
        raise UpgradeError("the backup before the upgrade was not verified")
    kept = {"path": info["path"], "bytes": info["bytes"], "sha256": info["sha256"], "of": same, "schema": schema, "at": time.time()}
    datadir.note_state(settings.data_dir, before_upgrade=kept)
    return kept


def bring_up_to_date(settings: Settings, *, wait_s: float = 30.0) -> dict[str, Any]:
    """Create, upgrade or accept the database. Raises instead of starting with data that does not fit."""
    st = inspect(settings)
    if st["state"] == "current":
        return st | {"applied": []}
    _refuse(settings, st)
    data = settings.data_dir
    settings.ensure_dirs()
    with datadir.operation(data, "upgrade", wait_s=wait_s), datadir.exclusive(data, "upgrade", wait_s=wait_s):
        st = inspect(settings)  # another process may have done it meanwhile
        if st["state"] == "current":
            return st | {"applied": []}
        _refuse(settings, st)
        if st["state"] == "new":
            db = Database(settings.db_path)
            try:
                applied = migrate(db)
            finally:
                db.close()
            return inspect(settings) | {"applied": applied, "created": True}
        if datadir.database_in_use(settings.db_path):
            raise InUse("another process, perhaps the previous version, still uses the database; stop it before the upgrade")
        log.warning("the database has schema %s, this version needs %s: making a backup, then upgrading", st["schema"], st["newest"])
        size = settings.db_path.stat().st_size
        datadir.check_space(data, 2 * size, "the upgrade")
        point = _recovery_point(settings, st["schema"])
        start = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix=datadir.UPGRADE, dir=data) as tmp:
                copy = Path(tmp) / "airag.db"
                shutil.copyfile(settings.db_path, copy)
                os.chmod(copy, 0o600)
                applied = _migrated(copy)
                fd = os.open(copy, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
                for rest in ("airag.db-wal", "airag.db-shm"):  # database_in_use() has emptied them
                    (data / rest).unlink(missing_ok=True)
                os.replace(copy, settings.db_path)
                datadir.fsync_dir(data)
        except (MigrationError, sqlite3.Error, OSError, UpgradeError) as exc:
            raise UpgradeError(f"the upgrade failed: {exc}. The data is unchanged: the previous version can be started again. A backup"
                               f" is in {point['path']}") from exc
        done = {"from_schema": st["schema"], "to_schema": st["newest"], "applied": applied, "backup": point["path"],
                "seconds": round(time.monotonic() - start, 2), "at": time.time(), "app_version": __version__}
        datadir.note_state(data, last_upgrade=done)
        log.warning("upgraded the database to schema %s; to return to the previous version, restore %s", st["newest"], Path(point["path"]).name)
        return inspect(settings) | done
