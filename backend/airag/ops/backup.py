"""Backup, verification and restore of a data directory.

A backup is a gzip-compressed tar archive:

* ``data/airag.db``: a snapshot of the database (``VACUUM INTO``: one point in time, safe while the application runs, and
  without the remains of deleted records). Sessions and worker tokens are taken out of it: they belong to one installation.
* ``data/uploads/``, ``data/patch-backups/`` and, unless left out, ``data/workspaces/``.
* The search index in the database is a copy of text from these files. The database is added after them, with the passages of exactly the bytes that are
  in the archive and of nothing else.
* ``manifest.json``, written last: format, versions, SHA-256, size and time of every file, empty directories and links,
  whether anything changed while the backup ran, what the database knows and the archive does not have or has with other content,
  and the names (never the values) of credentials that the installation uses.

The checksums prove that an archive is what was written. They say nothing about who wrote it, and nothing about whether the files were right when they were
read: an upload that the disk has damaged is archived as it is. So every upload is compared with the SHA-256 that the database has of it since it was
uploaded, when a backup is made and whenever one is verified. An archive can be undamaged (``ok``) and still be ``degraded``.

Logs, temporary files, older backups, the configuration file and the environment are not part of a backup.
Archives contain conversations, documents and password hashes. They are made with mode 0600; encrypt them before they
leave the machine (docs/rc7/BACKUP_AND_RECOVERY.md).

A restore checks and unpacks everything beside the present data, writes down what it is about to do, and only then renames.
It can be interrupted at any moment: before the note, nothing has changed; after it, the next start finishes the work.
"""

from __future__ import annotations

import calendar
import contextlib
import dataclasses
import errno
import gzip
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tarfile
import tempfile
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

from .. import __version__
from ..config import Settings
from ..core import forget
from ..core.redaction import is_secret_path
from ..workspace import safefs
from . import datadir, restored, schema
from .datadir import DataDirError, InUse

log = logging.getLogger("airag.ops")

FORMAT_VERSION = 1
FORMAT_MINOR = 2  # additions that an older version may ignore
MANIFEST = "manifest.json"
DB_MEMBER = "data/airag.db"
MAX_MEMBER_BYTES = 50 * 1024**3
MAX_MANIFEST_BYTES = 256 * 1024 * 1024
RESTORABLE_DIRS = frozenset({"uploads", "patch-backups", "workspaces"})
RESERVE_BYTES = 100 * 1024 * 1024  # stays free on the disk
RETRY_FOR_S = 120.0
NAME = "airag-backup"
WITHOUT = "airag-backup-without-workspaces"  # the name says it, because such a backup cannot bring back the files of projects
_ARCHIVE = re.compile(r"(airag-backup|airag-backup-without-workspaces|airag-before-upgrade)-(\d{8}T\d{6}Z)(?:-\d+)?\.tar\.gz")
_KIND = {NAME: "backup", WITHOUT: "without-workspaces", "airag-before-upgrade": "before-upgrade"}
_IMPORTABLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.tar\.gz")
MAX_HEADER_BYTES = 1024 * 1024  # of one member: a long name, not a way to fill the memory
_UPLOAD = re.compile(r"f_[0-9a-f]{32}\.bin")
# Addresses and paths of one machine: only their names go into a backup.
_LOCAL_SETTINGS = frozenset({"data_dir", "host", "worker_host", "public_base_url", "trusted_proxies", "allowed_origins",
                             "allowed_hosts", "providers_file", "log_file", "git_allowed_hosts", "sandbox.broker_url",
                             "sandbox.docker_socket", "sandbox.host_workspace_root"})


class BackupError(DataDirError):
    pass


class NotEnoughSpace(BackupError):
    """This machine is the problem, not the archive."""


class _Changed(BackupError):
    """Something was written while it was being read."""


# -- small helpers ---------------------------------------------------------------------------------------------------
def _readonly(db_file: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True)


def _schema_versions(db_file: Path) -> list[str]:
    conn = _readonly(db_file)
    try:
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        return [str(r[0]) for r in rows]
    except sqlite3.DatabaseError:
        return []
    finally:
        conn.close()


def _integrity(db_file: Path) -> str:
    """"ok", or what is wrong with the database."""
    conn = _readonly(db_file)
    try:
        found = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
        if found == "ok" and (bad := conn.execute("PRAGMA foreign_key_check").fetchone()) is not None:
            found = f"a record in {bad[0]} refers to a missing record in {bad[2]}"
        return found
    except sqlite3.DatabaseError as exc:
        return f"error: {exc}"
    finally:
        conn.close()


def _counts(db_file: Path) -> dict[str, int]:
    conn = _readonly(db_file)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'"
                                            " AND name NOT LIKE '%fts%' ORDER BY name")]
        return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}  # noqa: S608
    finally:
        conn.close()


def _uploads_in(db_file: Path) -> dict[str, tuple[str, int, str]]:
    """Stored name -> id, size and SHA-256 of every uploaded file that the database knows."""
    conn = _readonly(db_file)
    try:
        return {r[0]: (r[1], r[2], r[3]) for r in conn.execute("SELECT storage_name, id, size, sha256 FROM files")}
    except sqlite3.DatabaseError:
        return {}
    finally:
        conn.close()


def _undo_copies(db_file: Path) -> set[str]:
    """Patches that can be undone as long as the files of before are there."""
    return _ids(db_file, "SELECT id FROM patches WHERE status = 'applied' AND backup_ref IS NOT NULL AND backup_ref <> ''") or set()


def _lacking(db_file: Path, files: dict[str, tuple[int, str]], others: set[str], *, workspaces: bool) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """What the database promises and the archived files do not keep: (missing, damaged), each as a member or directory of the archive and a sentence. And remarks:
    a patch that cannot be undone any more has lost no work, so a backup without its copies is not called incomplete.

    ``files``: size and SHA-256 of every archived file. ``others``: archived directories and links."""
    missing, damaged = {}, {}
    for name, (i, size, digest) in _uploads_in(db_file).items():
        found = files.get(f"data/uploads/{name}")
        if found is None:
            missing[f"data/uploads/{name}"] = f"uploaded file is missing on the disk: {i}"
        elif found[0] != size or (re.fullmatch(r"[0-9a-f]{64}", str(digest)) and found[1] != digest):
            damaged[f"data/uploads/{name}"] = f"uploaded file differs from its record: {i} ({found[0]} bytes, {size} were uploaded)" if found[0] != size \
                else f"uploaded file differs from its record: {i} (the same length, other content)"
    there = {tuple(a.split("/")[1:3]) for a in (*files, *others)}
    remarks = [f"patch {p} cannot be undone any more: the files of before it are missing on the disk" for p in sorted(_undo_copies(db_file)) if ("patch-backups", p) not in there]
    if workspaces:
        missing |= {f"data/workspaces/{p}": f"the workspace of project {p} is missing on the disk" for p in sorted(_projects(db_file)) if ("workspaces", p) not in there}
    return missing, damaged, remarks


def _without_files(db_file: Path, files: dict[str, tuple[int, str]]) -> set[str]:
    there = {a.split("/")[2] for a in files if a.startswith("data/workspaces/")}
    return {f"data/workspaces/{p}" for p in _projects(db_file) - there}


def newest_schema() -> int:
    from ..db.migrate import available_migrations

    return max(v for v, _, _ in available_migrations())


def describe_settings(settings: Settings) -> dict[str, Any]:
    """What was changed from the defaults, for setting up another machine. Addresses and paths appear by name only."""
    changed: dict[str, Any] = {}
    local: list[str] = []

    def walk(obj: Any, default: Any, prefix: str) -> None:
        for f in dataclasses.fields(obj):
            value, name = getattr(obj, f.name), prefix + f.name
            if dataclasses.is_dataclass(value):
                walk(value, getattr(default, f.name), name + ".")
            elif value != getattr(default, f.name):
                if name in _LOCAL_SETTINGS:
                    local.append(name)
                else:
                    changed[name] = value

    walk(settings, Settings(), "")
    return {"changed": changed, "set_again": sorted(local)}


def _credentials_used(settings: Settings, db_file: Path) -> list[str]:
    """Names of the environment variables and files that hold credentials of this installation."""
    found = set()
    conn = _readonly(db_file)
    try:
        for (cfg,) in conn.execute("SELECT config_json FROM providers WHERE enabled=1"):
            with contextlib.suppress(ValueError):
                if ref := (json.loads(cfg) or {}).get("api_key_ref"):
                    found.add(str(ref))
        for (cfg,) in conn.execute("SELECT config_json FROM research_services WHERE enabled=1"):  # not there before 0.1.0rc9
            with contextlib.suppress(ValueError):
                if ref := (json.loads(cfg) or {}).get("api_key_ref"):
                    found.add(str(ref))
    except sqlite3.DatabaseError:
        pass
    finally:
        conn.close()
    if settings.sandbox.backend == "broker":
        found.add(f"env:{settings.sandbox.broker_token_env}")
    if os.environ.get(settings.git_push_token_env):
        found.add(f"env:{settings.git_push_token_env}")
    return sorted(found)


# -- making a backup -------------------------------------------------------------------------------------------------
class _HashingReader:
    """File wrapper hashing exactly the bytes that are written into the archive (one pass)."""

    def __init__(self, fh: Any) -> None:
        self.fh = fh
        self.h = hashlib.sha256()

    def read(self, n: int = -1) -> bytes:
        data: bytes = self.fh.read(n)
        self.h.update(data)
        return data


class _Sink:
    """The archive file: keeps its hash and stops before the disk is full."""

    def __init__(self, raw: Any, where: Path) -> None:
        self.raw, self.where, self.h, self.size, self._next = raw, where, hashlib.sha256(), 0, 0

    def write(self, data: bytes) -> int:
        if self.size >= self._next:
            datadir.check_space(self.where, 32 * 1024 * 1024, "the backup", reserve=RESERVE_BYTES)
            self._next = self.size + 32 * 1024 * 1024
        self.h.update(data)
        self.size += len(data)
        return int(self.raw.write(data))

    def flush(self) -> None:
        self.raw.flush()


class _Tree:
    """What a directory holds: files with a signature that every change alters, empty directories, links, and the rest."""

    def __init__(self, base: Path, arc: str) -> None:
        self.files: dict[str, tuple[Path, tuple[int, ...]]] = {}
        self.dirs: list[str] = []
        self.links: dict[str, str] = {}
        self.special: list[str] = []
        if base.is_symlink():  # the whole directory may lie on another disk; links below it are kept as links
            if not base.is_dir():
                raise BackupError(f"{base} is a link to {os.readlink(base)}, which is not there. Is a disk not mounted?")
            base = base.resolve()
        if not base.is_dir():
            return

        def failed(exc: OSError) -> None:
            if exc.errno != errno.ENOENT:
                raise BackupError(f"cannot read {exc.filename}: {exc.strerror}") from exc

        for root, dirs, files in os.walk(base, followlinks=False, onerror=failed):
            here = arc if root == str(base) else f"{arc}/{Path(root).relative_to(base).as_posix()}"
            real = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
            holds_files = False
            for name in sorted({*files, *dirs} - set(real)):
                p = Path(root) / name
                try:
                    st = p.lstat()
                    if stat.S_ISREG(st.st_mode):
                        holds_files = True
                        self.files[f"{here}/{name}"] = p, (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
                    elif stat.S_ISLNK(st.st_mode):
                        self.links[f"{here}/{name}"] = os.readlink(p)
                    else:
                        self.special.append(f"{here}/{name}")
                except FileNotFoundError:
                    continue
            if not real and not holds_files and here != arc:  # nothing else would make it again, also if it holds links
                self.dirs.append(here)
            dirs[:] = real

    def without(self, projects: set[str]) -> _Tree:
        def keep(name: str) -> bool:
            return name.split("/")[2] not in projects

        self.files = {k: v for k, v in self.files.items() if keep(k)}
        self.links = {k: v for k, v in self.links.items() if keep(k)}
        self.dirs = [d for d in self.dirs if keep(d)]
        self.special = [s for s in self.special if keep(s)]
        return self

    def changes(self, other: _Tree) -> list[str]:
        mine, theirs = {k: v[1] for k, v in self.files.items()} | self.links, {k: v[1] for k, v in other.files.items()} | other.links
        return sorted(k for k in {*mine, *theirs} if mine.get(k) != theirs.get(k))

    def tops(self) -> set[str]:
        return {k.split("/")[2] for k in (*self.files, *self.links, *self.dirs, *self.special)}


def fingerprint(settings: Settings) -> str:
    """Of the content of everything that a backup holds, while nobody uses it. Times are not asked: they can be the same after a change."""
    h = hashlib.sha256()
    trees = [_Tree(d, d.name) for d in (settings.uploads_dir, settings.patch_backups_dir, settings.workspaces_dir)]
    for name, p in [(DB_MEMBER, settings.db_path), *sorted((a, p) for t in trees for a, (p, _) in t.files.items())]:
        try:
            fh = open(p, "rb")
        except OSError as exc:
            raise BackupError(f"cannot read {name}: {exc.strerror}") from exc
        with fh:
            h.update(f"{name}\0{hashlib.file_digest(fh, 'sha256').hexdigest()}\n".encode("utf-8", "surrogateescape"))
    h.update(repr([(sorted(t.links.items()), sorted(t.dirs)) for t in trees]).encode("utf-8", "surrogateescape"))
    return h.hexdigest()


def what_is_lacking(settings: Settings) -> list[str]:
    """What a backup of the present data would lack or hold damaged, in words. Reads every upload; the application may be running."""
    files: dict[str, tuple[int, str]] = {}
    for name in _uploads_in(settings.db_path):
        p = settings.uploads_dir / name
        try:
            if p.is_file() and not p.is_symlink():
                files[f"data/uploads/{name}"] = p.stat().st_size, _sha256(p)
        except OSError as exc:
            raise BackupError(f"cannot read data/uploads/{name}: {exc.strerror or exc}") from exc
    dirs = {f"data/{d.name}/{p.name}" for d in (settings.workspaces_dir, settings.patch_backups_dir) if d.is_dir() for p in d.iterdir() if p.is_dir() and not p.is_symlink()}
    missing, damaged, _ = _lacking(settings.db_path, files, dirs, workspaces=True)
    missing = {k: v for k, v in missing.items() if k.split("/")[1] != "uploads" or k.split("/")[2] in _uploads_in(settings.db_path)}  # deleted meanwhile
    return [*missing.values(), *damaged.values()]


def _add_file(tar: tarfile.TarFile, src: Path, arc: str) -> dict[str, Any] | None:
    """Archive one regular file; the manifest entry describes the bytes actually archived.

    The size comes from the already-open descriptor and the hash from the bytes read for the archive, so a file that is
    modified while the backup runs still yields a self-consistent archive (a shrinking file aborts the attempt).
    """
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP, errno.ENXIO):
            return None  # vanished or became a link since it was listed
        raise BackupError(f"cannot read {arc}: {exc.strerror}") from exc
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            return None
        ti = tarfile.TarInfo(arc)
        ti.size = st.st_size
        ti.mtime = int(st.st_mtime)
        ti.mode = 0o700 if st.st_mode & stat.S_IXUSR else 0o600  # owner-only; executable bit preserved
        reader = _HashingReader(fh)

        def read(n: int = -1) -> bytes:
            try:
                return reader.read(n)
            except OSError as exc:  # a bad sector, for example. Whoever reads the message has to know which file it is
                raise BackupError(f"cannot read {arc}: {exc.strerror or exc}. The disk may be failing; nothing was written in its place") from exc

        try:
            tar.addfile(ti, SimpleNamespace(read=read))  # type: ignore[arg-type]
        except OSError as exc:
            if exc.errno is not None:
                raise
            raise _Changed(f"{arc} changed while it was being backed up; retry") from exc
        return {"path": arc, "size": ti.size, "sha256": reader.h.hexdigest(), "mtime_ns": st.st_mtime_ns}


def _link_stays_inside(arc: str, target: str) -> bool:
    """Only links from a workspace to something in the same workspace are kept."""
    parts = PurePosixPath(arc).parts
    if len(parts) < 4 or parts[1] != "workspaces" or not target or os.path.isabs(target) or "\x00" in target:
        return False
    end = os.path.normpath("/".join([*parts[:-1], target])).split("/")
    return tuple(end[:3]) == parts[:3]


def _ids(db_file: Path, query: str) -> set[str] | None:
    conn = _readonly(db_file)
    try:
        return {str(r[0]) for r in conn.execute(query)}
    except sqlite3.DatabaseError:  # a schema without such a table
        return None
    finally:
        conn.close()


def _without_owner(db_copy: Path, trees: dict[str, _Tree]) -> tuple[dict[str, set[str]], list[str]]:
    """Directories of projects and patches that the database does not know. They are not archived: what a user has deleted must not come back with
    a backup. (What nobody is known to have deleted stays on the disk and is named, because it may be wanted.)"""
    out: dict[str, set[str]] = {}
    for name, table, pattern in (("workspaces", "projects", datadir.PROJECT_ID), ("patch-backups", "patches", datadir.PATCH_ID)):
        if name in trees and (known := _ids(db_copy, f"SELECT id FROM {table}")) is not None:  # noqa: S608 - two fixed names
            out[name] = {d for d in trees[name].tops() if pattern.fullmatch(d) and d not in known}
    deleted = _ids(db_copy, "SELECT target_id FROM audit_log WHERE action = 'project_deleted'") or set()
    return out, [f"not kept, because no project leads to it: data/workspaces/{p}. airag cleanup --dry-run says more"
                 for p in sorted(out.get("workspaces", set()) - deleted)]


def _projects(db_file: Path) -> set[str]:
    """Projects of users. Each has a directory from the moment it is made."""
    conn = _readonly(db_file)
    try:
        kind = "kind" in {r[1] for r in conn.execute("PRAGMA table_info(projects)")}
        return {r[0] for r in conn.execute("SELECT id FROM projects WHERE kind='user'" if kind else "SELECT id FROM projects")}
    except sqlite3.DatabaseError:
        return set()
    finally:
        conn.close()


def _snapshot(settings: Settings, copy: Path) -> None:
    conn = sqlite3.connect(f"{settings.db_path.resolve().as_uri()}?mode=rw", uri=True, timeout=30, isolation_level=None)
    try:
        conn.execute("VACUUM INTO ?", (str(copy),))
    finally:
        conn.close()
    os.chmod(copy, 0o600)
    restored.remove_credentials(copy)


def _content(workspaces: Path, files: list[dict[str, Any]] | None, max_bytes: int = 0) -> Callable[[str, str, bool], str | None]:
    """Hash of a file of a workspace, for ``forget.clean_copy``: of what the archive holds, or if it holds no workspaces of what is on the disk."""
    archived = {f["path"]: f["sha256"] for f in files} if files is not None else None

    def sha_of(project: str, ref: str, compare: bool) -> str | None:
        root = workspaces / project
        if archived is not None and (sha := archived.get(f"data/workspaces/{project}/{ref}")) is not None:
            return str(sha)
        if root.is_symlink() or not root.is_dir():
            return None
        if archived is not None:
            return ""
        try:
            if not compare:
                safefs.lstat(str(root), ref)
                return "-"
            return hashlib.sha256(safefs.read_file(str(root), ref, max_bytes)).hexdigest()
        except (FileNotFoundError, NotADirectoryError):
            return ""
        except (OSError, safefs.PathError):
            return None

    return sha_of


def _write_archive(settings: Settings, partial: Path, stamp: str, *, include_workspaces: bool, last_try: bool) -> dict[str, Any]:
    trees = {"patch-backups": settings.patch_backups_dir}
    if include_workspaces:
        trees["workspaces"] = settings.workspaces_dir
    settings.tmp_dir.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="airag-backup-", dir=settings.tmp_dir) as tmp:
        before = {n: _Tree(d, f"data/{n}") for n, d in trees.items()}  # before the snapshot, to compare afterwards
        db_copy = Path(tmp) / "airag.db"
        datadir.check_space(settings.tmp_dir, settings.db_path.stat().st_size, "a copy of the database", reserve=RESERVE_BYTES)
        _snapshot(settings, db_copy)
        left_out, unclear = _without_owner(db_copy, before)
        left_out.setdefault("workspaces", set()).update(_test_copies(db_copy))  # made anew before every use; the working copies belong to the runs and are kept
        for n, t in before.items():
            t.without(left_out.get(n, set()))
        known = _uploads_in(db_copy)
        uploads = _Tree(settings.uploads_dir, "data/uploads")
        # An upload that the snapshot does not know came later, or is the rest of an upload that failed.
        members = [(p, a) for a, (p, _) in uploads.files.items() if p.name in known or not _UPLOAD.fullmatch(p.name)]
        problems: list[str] = unclear
        dirs: list[str] = []
        links: list[dict[str, str]] = []
        for t in before.values():
            members += [(p, a) for a, (p, _) in t.files.items()]
            dirs += t.dirs
            for a, target in t.links.items():
                if _link_stays_inside(a, target):
                    links.append({"path": a, "target": target})
                else:
                    problems.append(f"link not kept, because it leads out of the workspace: {a}")
            problems += [f"not a regular file, not kept: {a}" for a in t.special]

        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as raw:
                sink = _Sink(raw, partial.parent)
                with tarfile.open(fileobj=sink, mode="w:gz", compresslevel=6) as tar:  # type: ignore[arg-type]
                    files = [m for src, arc in members if (m := _add_file(tar, src, arc)) is not None]
                    forget.clean_copy(db_copy, _content(settings.workspaces_dir, files if include_workspaces else None, settings.retrieval.max_file_bytes))
                    integrity = _integrity(db_copy)
                    if integrity != "ok":
                        raise BackupError(f"database integrity check failed: {integrity}")
                    if (database := _add_file(tar, db_copy, DB_MEMBER)) is None:
                        raise BackupError("the copy of the database has disappeared from the temporary directory")
                    files.insert(0, database)
                    have = {f["path"] for f in files}
                    changed = [c for n, t in before.items()
                               for c in t.changes(_Tree(trees[n], f"data/{n}").without(left_out.get(n, set())))]
                    lost, damaged, remarks = _lacking(db_copy, {f["path"]: (f["size"], f["sha256"]) for f in files}, {*dirs, *(x["path"] for x in links)}, workspaces=include_workspaces)
                    if {a.split("/")[2] for a in lost if a.startswith("data/uploads/")} - set(_uploads_in(settings.db_path)):
                        changed.append("data/uploads")  # deleted by a user while the backup ran
                    if changed and not last_try:
                        raise _Changed(f"{changed[0]} changed while it was being backed up")
                    problems = [*lost.values(), *damaged.values(), *remarks, *problems]
                    manifest = {
                        "format": FORMAT_VERSION,
                        "minor": FORMAT_MINOR,
                        "app_version": __version__,
                        "created_at": time.time(),
                        "created_at_utc": stamp,
                        "includes_workspaces": include_workspaces,
                        "schema_versions": _schema_versions(db_copy),
                        "db_integrity": integrity,
                        "counts": _counts(db_copy),
                        "consistency": {"point_in_time": not changed, "changed": changed[:50], "changed_count": len(changed)},
                        "problems": problems[:200],
                        "problem_count": len(problems),
                        "missing": len(lost),
                        "damaged": len(damaged),
                        "lacking": sorted({*lost, *damaged}),
                        "credentials_removed": list(restored.CREDENTIAL_TABLES),
                        "credentials_used": _credentials_used(settings, db_copy),
                        "credential_like_files": sum(is_secret_path(a.split("/", 3)[-1]) for a in have if a.startswith("data/workspaces/")),
                        "settings": describe_settings(settings),
                        "files": files,
                        "dirs": dirs,
                        "links": links,
                    }
                    manifest_bytes = json.dumps(manifest, indent=1, sort_keys=True, default=str).encode()
                    info = tarfile.TarInfo(MANIFEST)  # written last: it describes what was really archived
                    info.size, info.mtime, info.mode = len(manifest_bytes), int(time.time()), 0o600
                    tar.addfile(info, io.BytesIO(manifest_bytes))
                raw.flush()
                os.fsync(raw.fileno())
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(partial)
            raise
    return {"bytes": sink.size, "sha256": sink.h.hexdigest(), "files": len(files),
            "data_bytes": sum(f["size"] for f in files), "point_in_time": not changed, "changed_count": len(changed),
            "problems": manifest["problems"], "problem_count": len(problems), "missing": len(lost), "damaged": len(damaged), "includes_workspaces": include_workspaces,
            "credential_like_files": manifest["credential_like_files"]}


def _test_copies(db_file: Path) -> set[str]:
    conn = _readonly(db_file)
    try:
        return {r[0] for r in conn.execute("SELECT test_copy_id FROM agent_runs WHERE test_copy_id IS NOT NULL")}
    except sqlite3.DatabaseError:  # a schema without agent runs
        return set()
    finally:
        conn.close()


def _free_name(directory: Path, name: str, stamp: str) -> Path:
    out, n = directory / f"{name}-{stamp}.tar.gz", 1
    while out.exists() or out.with_name(out.name + ".partial").exists():
        n += 1
        out = directory / f"{name}-{stamp}-{n}.tar.gz"
    return out


def run_backup(settings: Settings, out: Path | None = None, *, include_workspaces: bool = True, verify: bool = True,
               name: str = NAME, locked: bool = False) -> dict[str, Any]:
    """Make a backup and say what is in it. ``locked``: the caller holds the data directory for itself."""
    data = settings.data_dir
    if not settings.db_path.is_file():
        raise BackupError(f"there is no installation in {data}; check AIRAG_DATA_DIR and --config")
    with contextlib.ExitStack() as held:
        if not locked:
            held.enter_context(datadir.use(data))
            held.enter_context(datadir.operation(data, "backup"))
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        if name == NAME and not include_workspaces:
            name = WITHOUT
        out = Path(out).absolute() if out is not None else _free_name(settings.backups_dir, name, stamp)
        partial = out.with_name(out.name + ".partial")
        if out.exists():
            raise BackupError(f"{out} already exists")
        if any(out.resolve().is_relative_to(d.resolve()) for d in (settings.uploads_dir, settings.workspaces_dir, settings.patch_backups_dir)):
            raise BackupError("a backup cannot be written into the directories that it copies")
        out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        start = time.monotonic()
        try:
            for attempt in (1, 2, 3):
                last_try = attempt == 3 or time.monotonic() - start > RETRY_FOR_S
                try:
                    info = _write_archive(settings, partial, stamp, include_workspaces=include_workspaces, last_try=last_try)
                    break
                except _Changed:
                    if last_try:
                        raise
            info["seconds"] = round(time.monotonic() - start, 2)
            try:
                checked = verify_backup(partial, scratch=settings.tmp_dir) if verify else None  # an archive that cannot be restored is worse than none
                if checked is not None:
                    info["verified"], info["verify_seconds"] = True, round(time.monotonic() - start - info["seconds"], 2)
                os.replace(partial, out)  # only what was checked has the name of a backup
                datadir.fsync_dir(out.parent)
            except BaseException:
                with contextlib.suppress(OSError):
                    partial.unlink()
                raise
            info["path"] = str(out)
        except sqlite3.Error as exc:
            hint = " (is the disk full?)" if "disk" in str(exc) or "full" in str(exc) else ""
            raise BackupError(f"the database could not be copied: {exc}{hint}") from exc
        except OSError as exc:
            raise BackupError(f"the backup could not be written: {exc.strerror or exc}") from exc
        except BackupError:
            raise
        except DataDirError as exc:
            raise BackupError(str(exc)) from exc
        info["created_at"] = time.time()
        datadir.note_state(data, last_backup={k: v for k, v in info.items() if k != "problems"} | {"file": identity(out.stat())})
        if checked is not None and out.parent == settings.backups_dir.absolute():
            note_check(settings, out.name, True, info=checked, renamed=True)
    return info


def identity(st: os.stat_result) -> list[int]:
    """Which file it is, and as it is. Whoever changes a file can set its size and time of modification back, but not the time of the change of its inode; and another file
    has another number. That nothing of this has changed is no proof that the disk still gives back what was written."""
    return [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]


_NOTED = ("state", "missing", "damaged", "created_at_utc", "includes_workspaces", "app_version", "restorable_here")


def note_check(settings: Settings, name: str, ok: bool, error: str = "", info: dict[str, Any] | None = None, *, renamed: bool = False) -> None:
    """The result of the last check of every backup that is still there, and of which file it was: a result does not hold for another one, nor after a change.

    ``info``: what ``verify_backup`` has found, with the file as it was when that began. ``renamed``: by the caller since, which also counts as a change."""
    known = datadir.read_state(settings.data_dir).get("checks")
    kept = {k: v for k, v in known.items() if (settings.backups_dir / k).is_file()} if isinstance(known, dict) else {}
    was = kept.get(name) if isinstance(kept.get(name), dict) else {}
    new: dict[str, Any] = {"at": time.time(), "ok": ok} | ({"error": error[:300]} if error else {}) | {k: info[k] for k in _NOTED if info and k in info}
    with contextlib.suppress(OSError):
        new["file"] = identity((settings.backups_dir / name).stat())
        if info and (seen := info.get("file")) and not (renamed and [*seen[:2], seen[3]] == [*new["file"][:2], new["file"][3]]):
            new["file"] = seen
        if was.get("tried") and was.get("file") == new["file"]:
            new["tried"] = was["tried"]
    if info and info.get("trial_restore"):
        new["tried"] = time.time()
    datadir.note_state(settings.data_dir, checks=kept | {name: new})


def note_failed_check(settings: Settings, name: str, exc: BackupError) -> None:
    """A check that had no space to work in says nothing about the backup."""
    if not isinstance(exc, NotEnoughSpace):
        note_check(settings, name, False, str(exc))


def import_backup(settings: Settings, source: Any, name: str) -> dict[str, Any]:
    """Copy an archive from a stream into the directory of backups. It gets its name only when it has passed the check, and
    never the name of another one."""
    if not _IMPORTABLE.fullmatch(name):
        raise BackupError("the name of an archive has to end in .tar.gz and may hold only letters, digits, dots, - and _; rename the file")
    where = settings.backups_dir
    where.mkdir(parents=True, exist_ok=True, mode=0o700)
    settings.tmp_dir.mkdir(exist_ok=True, mode=0o700)
    with datadir.operation(settings.data_dir, "import of a backup"):
        partial = where / f"{name}.partial"
        partial.unlink(missing_ok=True)  # of an import that was killed: the lock is ours
        try:
            with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as raw:
                sink = _Sink(raw, where)
                while chunk := source.read(1 << 20):
                    sink.write(chunk)
                raw.flush()
                os.fsync(raw.fileno())
            info, digest = verify_backup(partial, scratch=settings.tmp_dir), sink.h.hexdigest()
            stem, n, final = name.removesuffix(".tar.gz"), 1, name
            while os.path.lexists(where / final):
                p = where / final
                if p.is_file() and not p.is_symlink() and p.stat().st_size == sink.size and _sha256(p) == digest:
                    partial.unlink()
                    note_check(settings, final, True, info={k: v for k, v in info.items() if k != "file"})  # it was read just now, and is the same
                    return info | {"name": final, "sha256": digest, "was_there": True}
                n += 1
                final = f"{stem}-{n}.tar.gz"
            os.replace(partial, where / final)
            datadir.fsync_dir(where)
        except OSError as exc:
            raise BackupError(f"the backup could not be copied: {exc.strerror or exc}") from exc
        finally:
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
        note_check(settings, final, True, info=info, renamed=True)
    return info | {"name": final, "sha256": digest, "was_there": False}


def _sha256(path: Path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def create_backup(settings: Settings, out: Path | None = None, *, include_workspaces: bool = True,
                  verify: bool = True) -> Path:
    return Path(run_backup(settings, out, include_workspaces=include_workspaces, verify=verify)["path"])


# -- checking --------------------------------------------------------------------------------------------------------
def _safe_member_name(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts or "\x00" in name:
        raise BackupError(f"unsafe member name in archive: {name!r}")
    if name != MANIFEST and not name.startswith("data/"):
        raise BackupError(f"unexpected member in archive: {name!r}")
    if name != MANIFEST and name != DB_MEMBER and (len(p.parts) < 2 or p.parts[1] not in RESTORABLE_DIRS):
        raise BackupError(f"unexpected member in archive: {name!r}")  # e.g. a crafted airag.db-wal
    return p.as_posix()


def _parse_manifest(raw: bytes) -> dict[str, Any]:
    try:
        m = json.loads(raw)
    except ValueError as exc:
        raise BackupError("manifest.json is not valid JSON") from exc
    if not isinstance(m, dict) or m.get("format") != FORMAT_VERSION:
        made_by = f" (made by version {m['app_version']})" if isinstance(m, dict) and isinstance(m.get("app_version"), str) else ""
        raise BackupError(f"unsupported backup format{made_by}; this version reads format {FORMAT_VERSION}")
    ok = isinstance(m.get("files"), list) and all(
        isinstance(f, dict) and isinstance(f.get("path"), str) and isinstance(f.get("size"), int) and isinstance(f.get("sha256"), str)
        for f in m["files"])
    ok = ok and isinstance(m.get("dirs", []), list) and all(isinstance(d, str) for d in m.get("dirs", []))
    ok = ok and isinstance(m.get("links", []), list) and all(
        isinstance(x, dict) and isinstance(x.get("path"), str) and isinstance(x.get("target"), str) for x in m.get("links", []))
    if not ok or len({f["path"] for f in m["files"]}) != len(m["files"]):
        raise BackupError("manifest.json is damaged")
    return m


class _Member(tarfile.TarInfo):
    """Refuses headers that would be read into the memory as a whole, before they are read."""

    def _proc_member(self, tar: tarfile.TarFile) -> Any:
        if self.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.CONTTYPE) and self.size > MAX_HEADER_BYTES:
            raise BackupError("the archive holds a header of an unreasonable size")
        return super()._proc_member(tar)  # type: ignore[misc]


class _Unpacker:
    """Writes checked members below ``base``, never through a link, never over something, and never onto a full disk."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.left = shutil.disk_usage(base).free - RESERVE_BYTES
        self._made = {""}

    def directory(self, rel: str) -> Path:
        done = ""
        for part in PurePosixPath(rel).parts:
            done = f"{done}/{part}" if done else part
            if done not in self._made:
                os.mkdir(self.base / done, 0o700)
                self._made.add(done)
        return self.base / rel

    def file(self, name: str, size: int, executable: bool) -> Any:
        if size > self.left:
            raise NotEnoughSpace("not enough free space to unpack this backup; nothing was changed")
        self.left -= size
        self.directory(str(PurePosixPath(name).parent))
        fd = os.open(self.base / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o700 if executable else 0o600)
        return os.fdopen(fd, "wb")


class _Nowhere:
    """For a check that needs no space."""

    def file(self, name: str, size: int, executable: bool) -> Any:
        return open(os.devnull, "wb")


@contextlib.contextmanager
def _said_plainly() -> Iterator[None]:
    """What can go wrong while an archive is read, as a ``BackupError``."""
    try:
        yield
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error) as exc:
        raise BackupError(f"cannot open archive: it is damaged, incomplete or not a backup ({exc})") from exc
    except sqlite3.Error as exc:
        raise BackupError(f"the database in the archive cannot be read: {exc}") from exc
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise NotEnoughSpace("cannot read the archive: not enough free space to unpack it") from exc
        raise BackupError(f"cannot read the archive: {exc.strerror or exc}") from exc


def _read_archive(archive: Path, unpack: _Unpacker | _Nowhere, everything: bool) -> tuple[dict[str, Any], int]:
    """One pass through the archive. Returns the manifest, after comparing every member with it, and the total size."""
    seen: dict[str, tuple[int, str]] = {}
    manifest: dict[str, Any] | None = None
    # Read as a stream to its end: only then has gzip compared its own checksum too.
    with gzip.open(archive, "rb") as gz, tarfile.open(fileobj=gz, mode="r|", tarinfo=_Member) as tar:
        for m in tar:
            name = _safe_member_name(m.name)
            if not m.isfile() or m.issparse():
                raise BackupError(f"non-regular member in archive: {name!r}")
            fh = tar.extractfile(m)
            assert fh is not None
            if name == MANIFEST:
                if manifest is not None or m.size > MAX_MANIFEST_BYTES:
                    raise BackupError("invalid manifest member")
                manifest = _parse_manifest(fh.read())
                continue
            if name in seen:
                raise BackupError(f"duplicate member in archive: {name!r}")
            if m.size > MAX_MEMBER_BYTES:
                raise BackupError(f"size mismatch for {name!r}")
            h, n = hashlib.sha256(), 0
            keep = everything or name == DB_MEMBER
            with unpack.file(name, m.size, bool(m.mode & stat.S_IXUSR)) if keep else open(os.devnull, "wb") as dest:
                while chunk := fh.read(1 << 16):
                    h.update(chunk)
                    n += len(chunk)
                    dest.write(chunk)
            seen[name] = n, h.hexdigest()
        while gz.read(1 << 16):
            pass
    if manifest is None:
        raise BackupError("archive has no manifest.json: it is incomplete or not a backup of this application")
    expected = {f["path"]: f for f in manifest["files"]}
    if DB_MEMBER not in expected:
        raise BackupError("archive does not contain the database")
    for name, (size, digest) in seen.items():
        meta = expected.get(name)
        if meta is None:
            raise BackupError(f"member not listed in manifest: {name!r}")
        if size != meta["size"]:
            raise BackupError(f"size mismatch for {name!r}")
        if digest != meta["sha256"]:
            raise BackupError(f"checksum mismatch for {name!r}")
    if missing := sorted(set(expected) - set(seen)):
        raise BackupError(f"archive is missing {len(missing)} file(s), e.g. {missing[0]!r}")
    return manifest, sum(n for n, _ in seen.values())


def verify_backup(archive: Path, *, scratch: Path | None = None, _extract_to: Path | None = None, _with_manifest: bool = False) -> dict[str, Any]:
    """Check structure, member safety and checksums, then test the database copy.

    ``scratch``: where the database copy may be unpacked for testing; otherwise beside the archive. (Not in the system's
    temporary directory if it can be avoided: in a container that is a small RAM disk.) Raises ``BackupError`` if the archive is damaged.

    What is ``ok`` can still be ``degraded``: the archive is what was written, and the database in it knows files that it lacks or that are not
    what was uploaded. ``properties`` says one by one what was found. That it can be restored is only proved by ``trial_restore``.
    """
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"{archive} is not a file")
    file = identity(archive.stat())
    places = [p for p in (_extract_to, scratch, archive.parent) if p is not None and p.is_dir() and os.access(p, os.W_OK)]
    with _said_plainly(), datadir.scratch(places[0] if places else None) as tmp:
        base = _extract_to or tmp
        manifest, total = _read_archive(archive, _Unpacker(base), everything=_extract_to is not None)
        db_file = base / DB_MEMBER
        integrity = _integrity(db_file)
        if integrity != "ok":
            raise BackupError(f"database in archive failed integrity check: {integrity}")
        versions = _schema_versions(db_file)
        if not versions:
            raise BackupError("database in archive has no schema migrations table")
        have = {f["path"]: (f["size"], f["sha256"]) for f in manifest["files"]}
        whole = manifest.get("includes_workspaces") is not False and "dirs" in manifest  # older ones do not say which workspaces were empty
        lost, damaged, remarks = _lacking(db_file, have, {*manifest.get("dirs", []), *(x["path"] for x in manifest.get("links", []))}, workspaces=whole)
        unclear = sorted(a for a in _without_files(db_file, have) if "dirs" not in manifest and manifest.get("includes_workspaces") is not False)
        why_not, version = schema.why_not(db_file)
    known = manifest.get("missing")
    missing = max(len(lost), known if isinstance(known, int) else 0)  # the manifest may know more than can be seen, and is not believed if it knows less
    said = [str(p) for p in manifest.get("problems") or []]
    own = [p for a, p in (lost | damaged).items() if not any(a.split("/")[2].removesuffix(".bin") in x for x in said)] + [r for r in remarks if r not in said]
    consistency = manifest.get("consistency") if isinstance(manifest.get("consistency"), dict) else {}
    return {
        "ok": True,
        "app_version": manifest.get("app_version"),
        "created_at_utc": manifest.get("created_at_utc"),
        "schema_versions": versions,
        "restorable_here": not why_not,
        "why_not": why_not,
        "schema": version["schema"],
        "state": "degraded" if missing or damaged else "healthy",
        "properties": {"readable": True, "matches_manifest": True, "database": True, "records_match_files": not damaged, "complete": not missing, "restorable_here": not why_not},
        "files": len(have),
        "bytes": total,
        "includes_workspaces": manifest.get("includes_workspaces"),
        "missing": missing,
        "damaged": len(damaged),
        "lacking": sorted({*lost, *damaged}),
        "unclear": unclear,  # workspaces without files, in an archive that does not say whether they were empty
        "file": file,
        "point_in_time": consistency.get("point_in_time"),  # None: made by a version that did not record it
        "problems": [*own, *said],
        "credentials_used": manifest.get("credentials_used", []),
        "settings": manifest.get("settings", {}),
        "counts": manifest.get("counts", {}),
    } | ({"_manifest": manifest} if _extract_to is not None or _with_manifest else {})


def trial_restore(settings: Settings, archive: Path) -> dict[str, Any]:
    """Restore into a directory of its own, bring that to this version, look at it, and throw it away: the only proof that an installation comes out."""
    from .upgrade import _migrated

    settings.tmp_dir.mkdir(mode=0o700, exist_ok=True)
    start = time.monotonic()
    with _said_plainly(), datadir.scratch(settings.tmp_dir) as tmp:
        target = tmp / "data"
        info = restore_backup(archive, target)
        db_file = target / "airag.db"
        before = int(info["schema"])
        if schema.state_of(db_file)["state"] == "pending":
            _migrated(db_file)
        if (found := _integrity(db_file)) != "ok":
            raise BackupError(f"the restored database failed its check: {found}")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('integrity-check')")
        finally:
            conn.close()
        wrong = []
        for name, (i, size, digest) in _uploads_in(db_file).items():
            p = target / "uploads" / name
            if not p.is_file() or p.stat().st_size != size or _sha256(p) != digest:
                wrong.append(i)
        out = {"usable": True, "schema": schema.state_of(db_file)["schema"], "schema_in_backup": before, "projects": len(_projects(db_file)),
               "uploads": len(_uploads_in(db_file)), "uploads_not_as_recorded": len(wrong)}
    return out | {"seconds": round(time.monotonic() - start, 2)}


# -- restoring -------------------------------------------------------------------------------------------------------
def _finish_tree(staging: Path, manifest: dict[str, Any]) -> list[str]:
    """Empty directories, links and times: what tar members do not carry."""
    skipped: list[str] = []
    made: list[tuple[str, Path]] = []
    if "dirs" not in manifest:  # Before 0.1.0rc7 empty directories were left out, and without these two Git does not recognise a repository.
        names = {f["path"] for f in manifest["files"]}
        for git in (n.removesuffix("/HEAD") for n in names if n.endswith("/HEAD") and "/.git/" in n):
            if f"{git}/config" in names:
                for d in ("objects", "refs"):
                    (staging / git / d).mkdir(parents=True, exist_ok=True)
    for d in manifest.get("dirs", []):
        rel = _safe_member_name(d)
        with contextlib.suppress(FileExistsError):
            p = staging
            for part in PurePosixPath(rel).parts:
                p = p / part
                if p.is_symlink() or not p.is_dir():
                    os.mkdir(p, 0o700)
    for f in manifest["files"]:
        if isinstance(t := f.get("mtime_ns"), int) and 0 <= t < 2**63 and f["path"] != DB_MEMBER:
            os.utime(staging / f["path"], ns=(t, t), follow_symlinks=False)
    for link in manifest.get("links", []):  # last, so that nothing was written through one
        rel, target = _safe_member_name(link["path"]), link["target"]
        p = staging / rel
        if not _link_stays_inside(rel, target) or os.path.lexists(p) or not p.parent.is_dir() \
                or p.parent.resolve() != (staging.resolve() / rel).parent:
            skipped.append(f"link not restored: {rel}")
            continue
        os.symlink(target, p)
        made.append((rel, p))
    # A link can lead out by way of another one: only where each of them ends says it.
    root = os.path.realpath(staging)
    while out := [(rel, p) for rel, p in made if not os.path.realpath(p).startswith("/".join([root, *PurePosixPath(rel).parts[:3]]) + "/")
                  and os.path.realpath(p) != "/".join([root, *PurePosixPath(rel).parts[:3]])]:
        for rel, p in out:
            p.unlink()
            skipped.append(f"link not restored, because it leads out of the workspace: {rel}")
        made = [x for x in made if x not in out]
    return skipped


def _check_target(target: Path, names: tuple[str, ...] = datadir.REPLACED) -> None:
    """Everything that could make the renaming fail half way is found out before."""
    dev = target.stat().st_dev
    for name in names:
        p = target / name
        if not os.path.lexists(p):
            continue
        if p.is_symlink() or os.path.ismount(p) or p.lstat().st_dev != dev:
            raise BackupError(f"{p} is a link or a file system of its own and cannot be exchanged by renaming. Restore into an empty"
                              " directory, or mount one file system as the whole data directory")
        if p.is_dir() and not os.access(p, os.W_OK | os.X_OK):
            raise BackupError(f"{p} belongs to another user and cannot be moved; correct its owner first")


def restore_backup(archive: Path, target_dir: Path, *, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """Restore into ``target_dir``, the data directory of a *stopped* installation.

    With ``force``, data that is there is moved to ``target_dir/pre-restore-<time>/``, never deleted. What was decided and used since the backup holds on, and
    where that is not known nothing leaves the own network until it is reconciled: see ``restored.carry_over``.
    """
    archive, target = Path(archive), Path(target_dir)
    if not archive.is_file():
        raise BackupError(f"{archive} is not a file")
    if target.is_dir() and not dry_run:
        datadir.finish_interrupted_restore(target)
    there = target.is_dir()
    occupied, others = (datadir.has_data(target), datadir.strangers(target)) if there else (False, [])
    if occupied and not force:
        raise BackupError(f"{target} is not empty: it holds an installation. Stop the application and use --force; the present data is"
                          " then moved to a pre-restore directory, not deleted")
    if others and not force:
        raise BackupError(f"{target} is not empty and holds files that are not from this application ({', '.join(others[:3])}). If it is"
                          " the right directory, use --force; those files stay as they are")
    if dry_run:
        info = verify_backup(archive, scratch=target / "tmp" if (target / "tmp").is_dir() else None)
        _check_version(info)
        if there:
            _check_target(target, _replaced(info))
        return info | {"dry_run": True, "would_restore_into": str(target), "would_move_aside": occupied,
                       "would_keep": [] if info["includes_workspaces"] is not False else ["workspaces"],
                       "in_use": there and datadir.server_runs(target)}
    was_empty = not there or not any(target.iterdir())
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    start = time.monotonic()
    with contextlib.ExitStack() as held:
        ops = held.enter_context(datadir.operation(target, "restore"))
        use = held.enter_context(datadir.exclusive(target, "restore"))
        if datadir.database_in_use(target / "airag.db"):
            raise InUse(f"another process has {target / 'airag.db'} open; stop the application before restoring")
        staging = Path(tempfile.mkdtemp(prefix=datadir.STAGING, dir=target))
        journal = target / datadir.JOURNAL  # from the moment it is there, the staging directory is needed
        try:
            info = verify_backup(archive, _extract_to=staging)
            manifest = info.pop("_manifest")
            _check_version(info)
            replaced = _replaced(info)
            _check_target(target, replaced)
            info["problems"] += _finish_tree(staging, manifest)
            restored.prepare(staging / DB_MEMBER, archive=archive.name, created=str(info["created_at_utc"] or ""))
            if info["includes_workspaces"] is not False:  # an older version may have left passages in it that its files do not have
                forget.clean_copy(staging / DB_MEMBER, _content(staging / "data" / "workspaces", manifest["files"]))
            info["seconds_to_unpack"] = round(time.monotonic() - start, 2)
            present, aside = target / "airag.db", datadir.new_aside(target)
            info["carried_over"] = restored.carry_over(present if occupied else None, staging / DB_MEMBER, aside=aside.name if occupied else "")
            info["revived"], info["earlier_passwords"] = restored.revived(present if occupied else None, staging / DB_MEMBER)
            info["held"], info["sign_in_waits"] = restored.held(staging / DB_MEMBER), restored.waiting(staging / DB_MEMBER)
            info["no_way_back"] = schema.why_not(present)[0] if occupied else ""
            incoming = [n for n in replaced if (staging / "data" / n).exists()]
            os.sync()  # the new files must be on the disk before the old ones are moved away
            datadir.write_journal(target, source=f"{staging.name}/data", aside=aside, incoming=incoming, replaced=replaced,
                                  archive=archive.name)
            done = datadir.put_in_place(target)
            assert done is not None
        except (OSError, sqlite3.Error) as exc:
            if journal.exists():
                raise BackupError(f"the restore was interrupted while files were being moved ({exc}). Nothing is lost: correct the cause, then"
                                  " start the application or repeat the command; it continues where it stopped") from exc
            why = "not enough free space" if getattr(exc, "errno", None) == errno.ENOSPC else str(exc)
            raise BackupError(f"the backup could not be restored ({why}); the present data was not changed") from exc
        finally:
            if not journal.exists():
                shutil.rmtree(staging, ignore_errors=True)
                if was_empty:  # leave nothing behind, not even the lock files
                    for lock in (use, ops):
                        with contextlib.suppress(OSError):
                            lock.path.unlink()
        info |= {"restored_into": str(target), "previous_moved_to": done["previous_moved_to"], "seconds": round(time.monotonic() - start, 2),
                 "kept": [n for n in datadir.TREES if n not in replaced and (target / n).is_dir()]}
        datadir.note_state(target, last_restore={"at": time.time(), "archive": archive.name, "previous_moved_to": done["previous_moved_to"],
                                                 "app_version": info["app_version"], "created_at_utc": info["created_at_utc"]})
    return info


def _check_version(info: dict[str, Any]) -> None:
    if info["restorable_here"]:
        return
    newest = max(int(v) for v in info["schema_versions"])
    if newest > newest_schema():
        raise BackupError(f"this backup was made by a newer version ({info['app_version']}, database schema"
                          f" {newest}); install that version or a newer one to restore it")
    raise BackupError(f"this backup cannot be used by this version: {info['why_not']}. Nothing was changed")


def _replaced(info: dict[str, Any]) -> tuple[str, ...]:
    """A backup without workspaces has nothing to put in the place of the present ones, so they stay."""
    return tuple(n for n in datadir.REPLACED if n != "workspaces" or info["includes_workspaces"] is not False)


def undo_restore(data: Path, name: str = "", *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    """Exchange the data of a stopped installation with what a restore has moved aside. What is there now is moved aside in turn.

    Refused, before anything is touched, if this version cannot use what would come back. ``force``: also if its database is damaged but can be read.
    Like a backup, the earlier data learns what was decided and used since, and nobody stays signed in."""
    if not dry_run:
        datadir.finish_interrupted_restore(data)
    there = sorted((p for p in data.glob(datadir.ASIDE + "*") if p.is_dir() and not p.is_symlink()), key=lambda p: p.stat().st_mtime)
    before = next((p for p in there if p.name == name), None) if name else (there[-1] if there else None)
    if before is None or not (before / "airag.db").is_file():
        raise BackupError(f"there is no data from before a restore in {data}" + (f" with the name {name}" if name else "")
                          + (f"; there are: {', '.join(p.name for p in there)}" if there and name else ""))
    coming = before / "airag.db"
    why, version = schema.why_not(coming)
    if why:
        raise BackupError(f"{before.name} cannot be brought back: {why}. Nothing was changed; the files stay in {before}")
    found = _integrity(coming)
    if found != "ok" and not force:
        raise BackupError(f"the database in {before.name} is damaged ({found[:200]}). Nothing was changed. To bring it back all the same: --force")
    try:
        journal = json.loads((before / datadir.JOURNAL).read_text(encoding="utf-8"))
        moved = set(map(str, journal["replaced"]))
    except (OSError, ValueError, KeyError, TypeError):
        journal, moved = {}, set(datadir.REPLACED) - ({"workspaces"} if not (before / "workspaces").exists() else set())
    replaced = tuple(n for n in datadir.REPLACED if n in moved)
    out = {"bring_back": before.name, "was_replaced_by": journal.get("archive", ""), "at": journal.get("started_at"),
           "schema": version["schema"], "state": version["state"], "database": found}
    if dry_run:
        return out | {"dry_run": True, "in_use": datadir.server_runs(data)}
    with datadir.operation(data, "undoing a restore"), datadir.exclusive(data, "undoing a restore"):
        if datadir.database_in_use(data / "airag.db"):
            raise InUse(f"another process has {data / 'airag.db'} open; stop the application first")
        _check_target(data, replaced)
        present, aside = data / "airag.db", datadir.new_aside(data)
        try:
            if datadir.database_in_use(coming):  # this also brings a write-ahead log home that came along
                raise InUse(f"another process has {coming} open")
            restored.prepare(coming, archive=before.name, created="", undone=True)
            out["carried_over"] = restored.carry_over(present, coming, aside=aside.name, back_from=before.name)
            out["revived"], out["earlier_passwords"] = restored.revived(present, coming)
            out["held"], out["sign_in_waits"] = restored.held(coming), restored.waiting(coming)
        except (OSError, sqlite3.Error) as exc:
            raise BackupError(f"{before.name} could not be prepared ({exc}), and without that it would forget what was decided and spent since. The present"
                              " data was not changed") from exc
        datadir.write_journal(data, source=before.name, aside=aside, replaced=replaced, archive="",
                              incoming=[n for n in replaced if os.path.lexists(before / n)])
        try:
            done = datadir.put_in_place(data)
        except OSError as exc:
            raise BackupError(f"it was interrupted while files were being moved ({exc}). Nothing is lost: correct the cause, then start the"
                              " application or repeat the command; it continues where it stopped") from exc
        assert done is not None
        datadir.note_state(data, last_restore={"at": time.time(), "undone": before.name, "previous_moved_to": done["previous_moved_to"]})
    return out | {"previous_moved_to": done["previous_moved_to"]}


# -- keeping order ---------------------------------------------------------------------------------------------------
def _begins_like_one(p: Path) -> bool:
    """Whether a file with another name holds what this application archives. Only its beginning is read."""
    try:
        with gzip.open(p, "rb") as gz, tarfile.open(fileobj=gz, mode="r|", tarinfo=_Member) as tar:
            first = tar.next()
            return first is not None and bool(_safe_member_name(first.name))
    except (OSError, EOFError, zlib.error, tarfile.TarError, BackupError):
        return False


def _condition(check: dict[str, Any]) -> str:
    """What a check has found: good | incomplete | damaged. ``incomplete``: the archive is undamaged, and lacks something or holds a damaged upload."""
    return "damaged" if not check.get("ok") else "incomplete" if check.get("state") == "degraded" else "good"


def list_backups(directory: Path) -> list[dict[str, Any]]:
    """Newest first. Also those that came from elsewhere or were renamed: ``kind`` is then ``imported``, and ``created_known`` says whether a check has read when
    they were made; before that only the time of the file is known.

    ``condition`` is what the last check of this file found when it was made, or ``not checked``. It is history, not a guarantee: no archive is opened here, and whatever relies
    on a backup reads it again. If the file is not the one that was checked, or an older version has not written down which one that was, the result is
    only in ``earlier_check``; ``changed_since_check`` says that it is known to be another one, or to have been changed."""
    found = []
    checks = datadir.read_state(directory.parent).get("checks")
    checks = checks if isinstance(checks, dict) else {}
    if directory.is_dir():
        for p in directory.iterdir():
            m = _ARCHIVE.fullmatch(p.name)
            if p.is_symlink() or not p.is_file() or not (m or (_IMPORTABLE.fullmatch(p.name) and _begins_like_one(p))):
                continue
            st, check = p.stat(), checks.get(p.name)
            check = check if isinstance(check, dict) else None
            file = check.get("file") if check else None
            holds = check is not None and file == identity(st)
            changed = isinstance(file, list) and file != identity(st)[:len(file)]  # an older version has noted size and time only
            noted = str(check.get("created_at_utc")) if check and holds else ""
            stamp = m[2] if m else noted if re.fullmatch(r"\d{8}T\d{6}Z", noted) else ""  # a copy has a new file time
            created = calendar.timegm(time.strptime(stamp, "%Y%m%dT%H%M%SZ")) if stamp else st.st_mtime
            found.append({"name": p.name, "created_at_utc": stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(st.st_mtime)), "created_known": bool(stamp),
                          "bytes": st.st_size, "mtime": st.st_mtime, "kind": _KIND[m[1]] if m else "imported", "created_at": created,
                          "condition": _condition(check) if check and holds else "not checked", "check": check if holds else None, "changed_since_check": changed,
                          "earlier_check": {"at": check.get("at"), "condition": _condition(check)} if check and not holds else None})
    return sorted(found, key=lambda b: (b["created_at_utc"], b["mtime"], b["name"]), reverse=True)


def not_recognised(directory: Path) -> list[str]:
    """Archives beside the backups that are none, or cannot be read from their first byte on. They are never counted and never deleted."""
    known = {b["name"] for b in list_backups(directory)}
    return sorted(p.name for p in directory.iterdir() if p.name.endswith((".tar.gz", ".tgz")) and p.name not in known) if directory.is_dir() else []


_UNNAMED = "a file that the archive does not name"
_PROJECTS = "data/workspaces"  # the files of all projects


@dataclasses.dataclass
class _Seen:
    """What one archive that is undamaged would bring back: members of ``uploads``, and directories."""

    usable: bool            # with this version
    lacks: set[str] | None  # missing or damaged. ``None``: it cannot be found out
    holds: set[str]         # as it should be


def _look(settings: Settings, name: str, *, projects: bool) -> _Seen:
    """Read a backup from beginning to end; what an earlier check has found is not asked. ``projects``: without the files of projects it lacks something."""
    archive = settings.backups_dir / name
    try:
        try:
            info = verify_backup(archive, scratch=settings.tmp_dir, _with_manifest=True)
            manifest, usable = info.pop("_manifest"), bool(info["restorable_here"])
            lacks: set[str] | None = {*info["lacking"], *info["unclear"]} | ({_UNNAMED} if info["missing"] + info["damaged"] > len(info["lacking"]) else set())
            note_check(settings, name, True, info=info)
        except NotEnoughSpace:  # a full disk is the reason to come here. What was found when the archive was made is in it, and its checksums say that it still is that archive
            with _said_plainly():
                manifest, _ = _read_archive(archive, _Nowhere(), everything=False)
            versions, lacking, number = manifest.get("schema_versions"), manifest.get("lacking"), manifest.get("missing")
            usable = isinstance(versions, list) and all(str(v).isdigit() and int(v) <= newest_schema() for v in versions)
            # Made before RC10D.2B: only the database in it can tell.
            lacks = {str(x) for x in lacking} | ({_UNNAMED} if number > len(lacking) else set()) if isinstance(lacking, list) and isinstance(number, int) else None
    except BackupError as exc:
        note_failed_check(settings, name, exc)
        raise
    there = {"/".join(a.split("/")[:3]) for a in (*(f["path"] for f in manifest["files"]), *manifest.get("dirs", []))}
    if manifest.get("includes_workspaces") is not False:
        there.add(_PROJECTS)
    elif projects and lacks is not None:
        lacks.add(_PROJECTS)
    return _Seen(usable, lacks, set() if lacks is None else there - lacks if lacks else there | {_UNNAMED})


@dataclasses.dataclass
class _Kept:
    names: set[str]
    damaged: list[str] = dataclasses.field(default_factory=list)
    for_files: list[str] = dataclasses.field(default_factory=list)  # older than asked for, and the newest to hold what the newest one lacks
    complete: str = ""  # older than asked for, and the newest that brings back everything


def _to_keep(settings: Settings, group: list[dict[str, Any]], keep: int) -> _Kept:
    """The newest ``keep`` undamaged ones. Then the newest that is complete and can be used by this version: two that lack different files do not replace it, because
    neither brings back an installation. And for every file that the newest one lacks, the newest that has it. What cannot be found out is not guessed."""
    if len(group) <= keep:
        return _Kept({b["name"] for b in group})
    out = _Kept(set())
    wanted: set[str] = set()
    complete = usable = ""
    number, unclear = 0, False
    for b in group:
        if number >= keep and complete and not wanted:
            break
        name = b["name"]
        try:
            seen = _look(settings, name, projects=b["kind"] != "without-workspaces")
        except NotEnoughSpace:
            raise
        except BackupError as exc:
            if not number:
                raise BackupError(f"the newest backup, {name}, is damaged ({exc}). Nothing was deleted, because an older one may be"
                                  " the only good one. Make a new backup, or delete the damaged file, then try again") from exc
            out.damaged.append(name)
            continue
        if seen.lacks is None and (number == 0 or number >= keep):
            raise _cannot_tell(name)
        if number == 0:
            wanted = set(seen.lacks or ())
        unclear = unclear or seen.lacks is None
        usable = usable or (name if seen.usable else "")
        found, whole = wanted & seen.holds, not complete and seen.usable and seen.lacks == set()
        if whole:
            complete = name
        if number < keep:
            out.names.add(name)
            number += 1
        elif found or whole:
            out.names.add(name)
            if found:
                out.for_files.append(name)
            if whole:
                out.complete = name
        wanted -= found
        if _PROJECTS in found:  # from here on that one stands for the files of projects, so what it lacks is looked for as well
            wanted |= {x for x in seen.lacks or () if x.startswith(_PROJECTS + "/")}
    if not complete:
        if unclear:
            raise _cannot_tell("one of them")
        out.names |= {usable} - {""}  # none is complete: then at least one that can be used
    return out


def _cannot_tell(name: str) -> NotEnoughSpace:
    return NotEnoughSpace(f"{name} was made by an older version and has to be unpacked to find out whether it is complete, but there is not enough free space."
                          " Nothing was deleted, because it may be the only complete one. Move an old backup to another disk yourself, then try again")


def prune_backups(settings: Settings, keep: int, *, before_upgrade: bool = False, imported: bool = False, dry_run: bool = False) -> dict[str, Any]:
    """Delete all but the newest ``keep`` undamaged backups, and as many of those without workspaces.

    Backups made before an upgrade, and those that came from elsewhere or have another name, are only deleted when they are asked for, and then nothing else.
    Of each kind, the newest one that is complete stays in any case, and the newest ones that have what the newest lacks: see ``_to_keep``. A damaged archive does
    not count as one that is kept, and is named instead of deleted: a person decides. Every archive that is relied on is read now. On a full disk, which is
    the reason to come here, that needs no space for archives of this version; where an older one cannot tell whether it is complete, nothing is deleted.
    """
    if keep < 1:
        raise BackupError("at least one backup has to be kept")
    with datadir.operation(settings.data_dir, "prune backups"):
        every = list_backups(settings.backups_dir)
        old: list[dict[str, Any]] = []
        kept: list[_Kept] = []
        for kind in ("imported",) if imported else ("before-upgrade",) if before_upgrade else ("backup", "without-workspaces"):
            group = [b for b in every if b["kind"] == kind]
            kept.append(k := _to_keep(settings, group, keep))
            old += [b for b in group if b["name"] not in k.names and b["name"] not in k.damaged]
        if not dry_run:
            for b in old:
                (settings.backups_dir / b["name"]).unlink()
    files, complete, damaged = [n for k in kept for n in k.for_files], [k.complete for k in kept if k.complete], [n for k in kept for n in k.damaged]
    return {"deleted" if not dry_run else "would_delete": [b["name"] for b in old], "bytes": sum(b["bytes"] for b in old), "kept": keep} | (
        {"kept_because_newer_ones_lack_files": ", ".join(files)} if files else {}) | ({"kept_as_last_complete": complete} if complete else {}) | ({"damaged": damaged} if damaged else {})


def recovery_point(settings: Settings, version: int, prefer: str = "") -> tuple[str, list[str]]:
    """The newest backup from before an upgrade that is undamaged and has this schema, or ``prefer`` if that one is. And why others were passed over."""
    passed: list[str] = []
    found = [b["name"] for b in list_backups(settings.backups_dir) if b["kind"] == "before-upgrade"]
    for name in sorted(found, key=lambda n: n != prefer):
        try:
            info = verify_backup(settings.backups_dir / name, scratch=settings.tmp_dir)
        except NotEnoughSpace:
            raise
        except BackupError as exc:
            note_failed_check(settings, name, exc)
            passed.append(f"{name} is damaged: {exc}")
            continue
        note_check(settings, name, True, info=info)
        if info["schema"] == version:
            return name, passed + ([f"{name} is incomplete: {info['missing']} file(s) missing, {info['damaged']} damaged"] if info["state"] != "healthy" else [])
        passed.append(f"{name} has schema {info['schema']}")
    raise BackupError(f"there is no usable backup from before an upgrade with database schema {version}" + (f" ({'; '.join(passed)})" if passed else ""))
