"""Backup, verification and restore of an AIRAG data directory.

A backup is a gzip-compressed tar archive containing:

* ``manifest.json`` (written last, from the bytes actually archived) - format version, application version,
  schema migrations, database integrity result, and the SHA-256 and size of every other member;
* ``data/airag.db`` - a WAL-consistent copy made with the SQLite online backup
  API (safe while the application is running);
* ``data/uploads/``, ``data/patch-backups/`` and (optionally)
  ``data/workspaces/``.

Logs, temporary files and older backups are never included. Symlinks and
special files are skipped. Archives are created with mode 0600 because they
contain conversations and documents: protect and encrypt them according to the
data's classification (see docs/DEPLOYMENT.md).

``restore_backup`` verifies the archive completely before writing anything,
refuses unsafe member names, and restores into a directory that is not in use
by a running instance.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import tarfile
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from .. import __version__
from ..config import Settings
from ..db import Database

FORMAT_VERSION = 1
MANIFEST = "manifest.json"
DB_MEMBER = "data/airag.db"
MAX_MEMBER_BYTES = 50 * 1024**3
RESTORABLE_DIRS = frozenset({"uploads", "patch-backups", "workspaces"})


class BackupError(Exception):
    pass


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_tree(base: Path, arc_prefix: str) -> Iterator[tuple[Path, str]]:
    """Yield regular files under ``base`` without following symlinks."""
    if not base.is_dir() or base.is_symlink():
        return
    for root, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
        for f in sorted(files):
            p = Path(root) / f
            try:
                st = p.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rel = p.relative_to(base).as_posix()
            yield p, f"{arc_prefix}/{rel}"


def _schema_versions(db_file: Path) -> list[str]:
    conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        return [str(r[0]) for r in rows]
    except sqlite3.DatabaseError:
        return []
    finally:
        conn.close()


def _integrity(db_file: Path) -> str:
    conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        return str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    except sqlite3.DatabaseError as exc:
        return f"error: {exc}"
    finally:
        conn.close()


class _HashingReader:
    """File wrapper hashing exactly the bytes that are written into the archive (one pass)."""

    def __init__(self, fh: Any) -> None:
        self.fh = fh
        self.h = hashlib.sha256()

    def read(self, n: int = -1) -> bytes:
        data = self.fh.read(n)
        self.h.update(data)
        return data


def _add_file(tar: tarfile.TarFile, src: Path, arc: str) -> dict[str, Any] | None:
    """Archive one regular file; the manifest entry describes the bytes actually archived.

    The size comes from the already-open descriptor and the hash from the bytes read for the archive, so a file
    that is modified while the backup runs still yields a self-consistent archive (a shrinking file aborts the
    backup instead of producing a corrupt member).
    """
    try:
        fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None  # vanished or became a symlink since it was listed
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            return None
        ti = tarfile.TarInfo(arc)
        ti.size = st.st_size
        ti.mtime = int(st.st_mtime)
        ti.mode = 0o700 if st.st_mode & stat.S_IXUSR else 0o600  # owner-only; executable bit preserved
        reader = _HashingReader(fh)
        try:
            tar.addfile(ti, reader)
        except OSError as exc:
            raise BackupError(f"{arc} changed while it was being backed up; retry") from exc
        return {"path": arc, "size": ti.size, "sha256": reader.h.hexdigest()}


def create_backup(settings: Settings, out: Path | None = None, *, include_workspaces: bool = True,
                  verify: bool = True) -> Path:
    settings.ensure_dirs()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    if out is None:
        out = settings.backups_dir / f"airag-backup-{stamp}.tar.gz"
    out = Path(out)
    if out.exists():
        raise BackupError(f"{out} already exists")
    out.parent.mkdir(parents=True, exist_ok=True)

    for attempt in (1, 2, 3):
        try:
            _write_archive(settings, out, stamp, include_workspaces)
            break
        except BackupError as exc:
            if "changed while it was being backed up" not in str(exc) or attempt == 3:
                raise
    if verify:
        try:
            verify_backup(out)  # an archive that cannot be restored is worse than no archive
        except BackupError:
            with contextlib.suppress(OSError):
                out.unlink()
            raise
    return out


def _write_archive(settings: Settings, out: Path, stamp: str, include_workspaces: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="airag-backup-", dir=settings.tmp_dir) as tmp:
        db_copy = Path(tmp) / "airag.db"
        db = Database(settings.db_path)
        try:
            db.backup_to(db_copy)
            # Agent test copies are made anew before every use; the working copies belong to the runs and are kept.
            scratch = {r[0] for r in db.query("SELECT test_copy_id FROM agent_runs WHERE test_copy_id IS NOT NULL")} \
                if db.one("SELECT 1 FROM sqlite_master WHERE name='agent_runs'") else set()
        finally:
            db.close()
        integrity = _integrity(db_copy)
        if integrity != "ok":
            raise BackupError(f"database integrity check failed: {integrity}")

        members: list[tuple[Path, str]] = [(db_copy, DB_MEMBER)]
        members += list(_iter_tree(settings.uploads_dir, "data/uploads"))
        members += list(_iter_tree(settings.patch_backups_dir, "data/patch-backups"))
        if include_workspaces:
            members += [m for m in _iter_tree(settings.workspaces_dir, "data/workspaces") if m[1].split("/")[2] not in scratch]

        partial = out.with_name(out.name + ".partial")
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
                files = [m for src, arc in members if (m := _add_file(tar, src, arc)) is not None]
                manifest = {
                    "format": FORMAT_VERSION,
                    "app_version": __version__,
                    "created_at": time.time(),
                    "created_at_utc": stamp,
                    "includes_workspaces": include_workspaces,
                    "schema_versions": _schema_versions(db_copy),
                    "db_integrity": integrity,
                    "files": files,
                }
                manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
                info = tarfile.TarInfo(MANIFEST)  # written last: it describes what was really archived
                info.size = len(manifest_bytes)
                info.mtime = int(time.time())
                info.mode = 0o600
                tar.addfile(info, io.BytesIO(manifest_bytes))
                raw.flush()
                os.fsync(raw.fileno())
            os.replace(partial, out)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(partial)
            raise


def _safe_member_name(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts or "\x00" in name:
        raise BackupError(f"unsafe member name in archive: {name!r}")
    if name != MANIFEST and not name.startswith("data/"):
        raise BackupError(f"unexpected member in archive: {name!r}")
    if name != MANIFEST and name != DB_MEMBER and p.parts[1] not in RESTORABLE_DIRS:
        raise BackupError(f"unexpected member in archive: {name!r}")  # e.g. a crafted airag.db-wal
    return p.as_posix()


def _read_manifest(tar: tarfile.TarFile) -> dict[str, Any]:
    try:
        m = tar.getmember(MANIFEST)
    except KeyError as exc:
        raise BackupError("archive has no manifest.json") from exc
    if not m.isfile() or m.size > 64 * 1024 * 1024:
        raise BackupError("invalid manifest member")
    fh = tar.extractfile(m)
    assert fh is not None
    try:
        manifest = json.loads(fh.read())
    except json.JSONDecodeError as exc:
        raise BackupError("manifest.json is not valid JSON") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT_VERSION:
        raise BackupError("unsupported backup format")
    return manifest


def verify_backup(archive: Path, *, _extract_to: Path | None = None) -> dict[str, Any]:
    """Check structure, member safety and checksums, then test the database copy.

    Returns a summary. Raises ``BackupError`` on any problem.
    """
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"{archive} is not a file")
    try:
        tar = tarfile.open(archive, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise BackupError(f"cannot open archive: {exc}") from exc
    # The database copy is checked on disk next to the archive (or in the restore staging area),
    # not in the system temp dir, which is a small tmpfs in the container deployment.
    tmp_parent = _extract_to or (archive.parent if os.access(archive.parent, os.W_OK) else None)
    with tar, tempfile.TemporaryDirectory(prefix=".airag-verify-", dir=tmp_parent) as tmp:
        manifest = _read_manifest(tar)
        expected = {f["path"]: f for f in manifest.get("files", [])}
        if DB_MEMBER not in expected:
            raise BackupError("archive does not contain the database")
        seen: set[str] = set()
        total = 0
        for m in tar:
            name = _safe_member_name(m.name)
            if name == MANIFEST:
                continue
            if not m.isfile():
                raise BackupError(f"non-regular member in archive: {name!r}")
            if name in seen:
                raise BackupError(f"duplicate member in archive: {name!r}")
            meta = expected.get(name)
            if meta is None:
                raise BackupError(f"member not listed in manifest: {name!r}")
            if m.size != meta["size"] or m.size > MAX_MEMBER_BYTES:
                raise BackupError(f"size mismatch for {name!r}")
            seen.add(name)
            total += m.size
            fh = tar.extractfile(m)
            assert fh is not None
            h = hashlib.sha256()
            dest = None
            if _extract_to is not None:
                dest_path = _extract_to / name
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                dest = open(dest_path, "xb")
                os.chmod(dest_path, 0o700 if m.mode & stat.S_IXUSR else 0o600)
            elif name == DB_MEMBER:
                dest = open(Path(tmp) / "airag.db", "xb")
            try:
                for chunk in iter(lambda fh=fh: fh.read(1 << 20), b""):
                    h.update(chunk)
                    if dest is not None:
                        dest.write(chunk)
            finally:
                if dest is not None:
                    dest.close()
            if h.hexdigest() != meta["sha256"]:
                raise BackupError(f"checksum mismatch for {name!r}")
        missing = sorted(set(expected) - seen)
        if missing:
            raise BackupError(f"archive is missing {len(missing)} file(s), e.g. {missing[0]!r}")
        db_file = (_extract_to / DB_MEMBER) if _extract_to is not None else Path(tmp) / "airag.db"
        integrity = _integrity(db_file)
        if integrity != "ok":
            raise BackupError(f"database in archive failed integrity check: {integrity}")
        versions = _schema_versions(db_file)
        if not versions:
            raise BackupError("database in archive has no schema migrations table")
    return {
        "ok": True,
        "app_version": manifest.get("app_version"),
        "created_at_utc": manifest.get("created_at_utc"),
        "schema_versions": versions,
        "files": len(seen),
        "bytes": total,
        "includes_workspaces": manifest.get("includes_workspaces"),
    }


def restore_backup(archive: Path, target_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Restore into ``target_dir`` (a data directory for a *stopped* instance).

    The archive is fully verified while being extracted into a staging
    directory *inside* the target (so it is writable whenever the target is, e.g.
    a container volume under a read-only root, and on the same filesystem so the
    final moves are atomic renames); only then are the files moved into place.
    With ``force``, existing entries that would be replaced are first moved to
    ``target_dir/pre-restore-<timestamp>/`` rather than deleted.
    """
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    existing = [p for p in target_dir.iterdir() if not p.name.startswith(("pre-restore-", ".restore-"))]
    if existing and not force:
        raise BackupError(f"{target_dir} is not empty; stop the application and use --force to restore over it")
    if (target_dir / "airag.db-wal").exists() and (target_dir / "airag.db-wal").stat().st_size > 0:
        raise BackupError("the target database has an active WAL file; stop the application before restoring")
    staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=target_dir))
    try:
        info = verify_backup(archive, _extract_to=staging)
        data = staging / "data"
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        aside = target_dir / f"pre-restore-{stamp}"
        for name in ("airag.db", "airag.db-wal", "airag.db-shm", "uploads", "workspaces", "patch-backups"):
            cur = target_dir / name
            if cur.exists() or cur.is_symlink():
                aside.mkdir(exist_ok=True)
                os.replace(cur, aside / name)
        for child in sorted(data.iterdir()):
            os.replace(child, target_dir / child.name)
        info["restored_into"] = str(target_dir)
        info["previous_moved_to"] = str(aside) if aside.exists() else None
        return info
    finally:
        shutil.rmtree(staging, ignore_errors=True)
