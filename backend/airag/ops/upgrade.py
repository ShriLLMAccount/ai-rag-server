"""Bringing the data of an older version to the database schema of this one.

The database that is in use is never migrated in place. With the data directory to itself, an upgrade makes a verified
backup, migrates a copy, checks the copy, and exchanges the two by renaming. Whatever fails before that moment leaves the
old database as it was, so the previous version can be started again.

The backup is the only way back, so it has to be good at the moment when it is needed. One of an earlier attempt is used again only after it has been
read from beginning to end. One that lacks files, or holds damaged ones, does not permit an upgrade by itself: the operator has to say so.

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
from . import datadir, schema, storage
from .backup import (
    BackupError,
    NotEnoughSpace,
    _integrity,
    fingerprint,
    note_check,
    note_failed_check,
    run_backup,
    verify_backup,
    what_is_lacking,
)
from .datadir import DataDirError, InUse

log = logging.getLogger("airag.ops")


class UpgradeError(DataDirError):
    pass


def inspect(settings: Settings) -> dict[str, Any]:
    """``state``: new | current | pending | newer | damaged. Changes nothing."""
    try:
        return schema.state_of(settings.db_path, available_migrations())
    except sqlite3.OperationalError as exc:
        if why := storage.exhausted(settings.data_dir, exc):
            raise UpgradeError(f"the database cannot be opened at present, because it {why}. That is no sign of damage. Make room, then try again: with"
                               " airag cleanup, airag backup prune, or outside of AIRAG") from exc
        raise UpgradeError(f"the database cannot be opened: {exc}") from exc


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


def _incomplete(lacking: list[str], what: str) -> str:
    return (f"{what}: {'; '.join(lacking[:5])}{f' and {len(lacking) - 5} more' if len(lacking) > 5 else ''}. After an upgrade it would be the only way back. Nothing"
            " was changed. Put the files back first, from an older backup for example. To upgrade all the same: airag upgrade --accept-incomplete-backup"
            " (./airagctl upgrade --accept-incomplete-backup)")


def rehearse(settings: Settings, *, accept_incomplete: bool = False) -> dict[str, Any]:
    """Migrate a snapshot and throw it away. The application may be running."""
    st = inspect(settings)
    _refuse(settings, st)
    size = settings.db_path.stat().st_size if settings.db_path.exists() else 0
    out = {**st, "app_version": __version__, "database_bytes": size, "free_bytes": shutil.disk_usage(settings.data_dir).free}
    if st["state"] == "pending":
        lacking = what_is_lacking(settings)
        if lacking and not accept_incomplete:  # found here, before anybody stops the version that runs
            raise UpgradeError(_incomplete(lacking, "a backup of this data would be incomplete"))
        out["lacking"] = lacking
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


def _still_good(settings: Settings, last: dict[str, Any], version: int) -> dict[str, Any] | None:
    """Whether the backup of an earlier attempt can be read from beginning to end and is the one that was made then, and what it says. What is not stays where it is, and is noted."""
    path = Path(str(last.get("path")))
    if path.parent != settings.backups_dir.absolute() or path.is_symlink() or not path.is_file():
        log.warning("the backup of the last attempt is not there any more: %s", path.name)
        return None
    try:
        with open(path, "rb") as fh:
            same = hashlib.file_digest(fh, "sha256").hexdigest() == last.get("sha256")
        info = verify_backup(path, scratch=settings.tmp_dir)
        if not same:
            raise BackupError("it is not the file that was written at the last attempt")
        if info["schema"] != version or info["includes_workspaces"] is False:
            raise BackupError(f"it has schema {info['schema']}, and the data has {version}")
    except NotEnoughSpace:
        raise
    except (BackupError, OSError) as exc:
        note_failed_check(settings, path.name, exc if isinstance(exc, BackupError) else BackupError(f"cannot read it: {exc.strerror or exc}"))
        log.warning("the backup of the last attempt is not used: %s: %s. A new one is made; the old file stays for you to look at", path.name, exc)
        return None
    note_check(settings, path.name, True, info=info)
    return info


def _lacks(info: dict[str, Any]) -> dict[str, Any]:
    return {"missing": info["missing"], "damaged": info["damaged"], "lacking": info["problems"][:info["missing"] + info["damaged"]]}


def _recovery_point(settings: Settings, version: int, accept_incomplete: bool) -> dict[str, Any]:
    """The backup to return to. Repeated attempts on the same, unchanged data share one: the same database and the same files. It is checked every time."""
    same = [fingerprint(settings), version]
    last = datadir.read_state(settings.data_dir).get("before_upgrade")
    if isinstance(last, dict) and last.get("of") == same and (found := _still_good(settings, last, version)):
        kept = last | _lacks(found)  # a version before RC10D.2B has not written down what it lacks
    else:
        info = run_backup(settings, name="airag-before-upgrade", locked=True)
        if not info.get("verified"):
            raise UpgradeError("the backup before the upgrade was not verified")
        kept = {"path": info["path"], "bytes": info["bytes"], "sha256": info["sha256"], "of": same, "schema": version, "at": time.time()} | _lacks(info)
    if kept != last:
        datadir.note_state(settings.data_dir, before_upgrade=kept)
    if (kept["missing"] or kept["damaged"]) and not accept_incomplete:
        raise UpgradeError(_incomplete(kept["lacking"], f"the backup before the upgrade, {Path(kept['path']).name}, is incomplete"))
    return kept


def bring_up_to_date(settings: Settings, *, wait_s: float = 30.0, accept_incomplete: bool = False) -> dict[str, Any]:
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
        point = _recovery_point(settings, st["schema"], accept_incomplete)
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
                "seconds": round(time.monotonic() - start, 2), "at": time.time(), "app_version": __version__, "cannot_be_brought_back": point["lacking"]}
        datadir.note_state(data, last_upgrade=done)
        log.warning("upgraded the database to schema %s; to return to the previous version, restore %s", st["newest"], Path(point["path"]).name)
        if point["missing"] or point["damaged"]:
            log.warning("this was accepted although that backup is incomplete. What cannot be brought back from it: %s", "; ".join(point["lacking"]))
        return inspect(settings) | done
