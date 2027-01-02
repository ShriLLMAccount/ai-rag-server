"""Who may use a data directory at the moment, and bringing it in order after an interruption.

Three lock files, taken with ``flock`` (the kernel releases them when a process ends, however it ends):

* ``.lock``: shared by every process that has the database open; exclusive for a restore or an upgrade.
* ``.server.lock``: exclusive for ``airag serve``. A second server would mark the work of the first as interrupted.
* ``.ops.lock``: exclusive for a backup, a clean-up, a restore or an upgrade, so that only one of them runs.

Versions before 0.1.0rc7 take no locks. They are noticed another way: SQLite refuses to leave WAL mode while another
process has the database open (:func:`database_in_use`).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

log = logging.getLogger("airag.ops")

USE, SERVER, OPS = ".lock", ".server.lock", ".ops.lock"
JOURNAL = ".restore-journal.json"
STAGING = ".restore-"
UPGRADE = ".upgrade-"
ASIDE = "pre-restore-"
DATABASE = ("airag.db", "airag.db-wal", "airag.db-shm")
TREES = ("uploads", "workspaces", "patch-backups")
REPLACED = (*DATABASE, *TREES)
# Entries that an installation may have beside its data; they do not make a directory "in use".
OWN = frozenset({"backups", "logs", "tmp", "ops", "evaluation", "lost+found", USE, SERVER, OPS, JOURNAL})


class DataDirError(Exception):
    """The data directory cannot be used as asked; the message says what to do."""


class InUse(DataDirError):
    pass


# -- locks -----------------------------------------------------------------------------------------------------------
class Lock:
    def __init__(self, path: Path, fd: int, exclusive: bool = False) -> None:
        self.path, self.fd, self.exclusive = path, fd, exclusive

    def release(self) -> None:
        if self.fd >= 0:
            with contextlib.suppress(OSError):
                if self.exclusive:
                    os.ftruncate(self.fd, 0)
                os.close(self.fd)
            self.fd = -1

    def __enter__(self) -> Lock:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def _acquire(path: Path, *, exclusive: bool, busy: str, what: str = "", wait_s: float = 0.0) -> Lock:
    end = time.monotonic() + wait_s
    while True:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError as exc:
            raise DataDirError(f"cannot write to {path.parent}: {exc.strerror}. Check that the disk is mounted and writable and"
                               " that the directory belongs to the user that runs the application") from exc
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            who = ""
            with contextlib.suppress(OSError):
                who = os.pread(fd, 200, 0).decode("utf-8", "replace").strip()
            os.close(fd)
            if time.monotonic() < end:
                time.sleep(0.1)
                continue
            raise InUse(busy + (f" ({who})" if who else "")) from None
        except OSError as exc:
            if exc.errno not in (errno.ENOLCK, errno.ENOTSUP, errno.ENOSYS, errno.EINVAL):
                os.close(fd)
                raise
            log.warning("%s does not support file locks (%s): two servers or a restore beside a server are not noticed",
                        path.parent, exc.strerror)
            return Lock(path, fd)
        try:
            same = os.path.samestat(os.fstat(fd), os.lstat(path))
        except FileNotFoundError:
            same = False
        if same:
            break
        os.close(fd)  # the file was removed between opening and locking it
    if exclusive:
        with contextlib.suppress(OSError):  # only for the message above
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"{what}, since {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC\n".encode(), 0)
    return Lock(path, fd, exclusive)


def use(data_dir: Path, *, wait_s: float = 5.0) -> Lock:
    """For every process that opens the database."""
    return _acquire(data_dir / USE, exclusive=False, wait_s=wait_s,
                    busy="a restore or an upgrade works on this data directory; try again when it is finished")


def exclusive(data_dir: Path, what: str, *, wait_s: float = 0.0) -> Lock:
    return _acquire(data_dir / USE, exclusive=True, what=what, wait_s=wait_s,
                    busy=f"the application or a command is using {data_dir}; stop it first")


def server(data_dir: Path, *, wait_s: float = 0.0) -> Lock:
    return _acquire(data_dir / SERVER, exclusive=True, what="airag serve", wait_s=wait_s,
                    busy=f"another airag server already uses {data_dir}")


def operation(data_dir: Path, what: str, *, wait_s: float = 0.0) -> Lock:
    return _acquire(data_dir / OPS, exclusive=True, what=what, wait_s=wait_s,
                    busy="another backup, restore, upgrade or clean-up is running")


def server_runs(data_dir: Path) -> bool:
    """Whether a server (0.1.0rc7 or newer) holds the data directory. Changes nothing."""
    try:
        fd = os.open(data_dir / SERVER, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def database_in_use(db_path: Path) -> bool:
    """True when another process (of any version) has the database open.

    Leaving WAL mode needs the database for oneself. When that works, everything in the write-ahead log has been moved into
    the database file, and the file can be copied, moved or replaced on its own. A damaged database cannot be asked.
    """
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    conn = sqlite3.connect(db_path, timeout=1.0, isolation_level=None)
    try:
        mode = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        return str(mode).lower() == "wal"
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            return True
        raise DataDirError(f"the database cannot be opened for writing: {exc}") from exc
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


# -- what is there ---------------------------------------------------------------------------------------------------
def fsync_dir(path: Path) -> None:
    with contextlib.suppress(OSError):  # not every file system can do it
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_json(path: Path, value: Any) -> None:
    """Replace a small file completely or not at all."""
    tmp = path.with_name(path.name + ".new")
    with open(tmp, "w", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
        json.dump(value, fh, indent=1, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    fsync_dir(path.parent)


def read_state(data_dir: Path) -> dict[str, Any]:
    """What the last backup, restore and upgrade did: shown by ``airag status`` and the administration page."""
    try:
        with open(data_dir / "ops" / "state.json", encoding="utf-8") as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def note_state(data_dir: Path, **values: Any) -> None:
    """Remember results. Only information: a full disk must not turn a finished operation into a failed one."""
    try:
        (data_dir / "ops").mkdir(mode=0o700, exist_ok=True)
        write_json(data_dir / "ops" / "state.json", {**read_state(data_dir), **values})
    except OSError as exc:
        log.warning("could not record the result: %s", exc.strerror)


def has_files(data_dir: Path) -> bool:
    return any((p := data_dir / t).is_symlink() or (p.is_dir() and any(p.iterdir())) for t in TREES)


def has_data(data_dir: Path) -> bool:
    db = data_dir / "airag.db"
    return db.is_symlink() or db.is_file() or has_files(data_dir)


def not_writable(data_dir: Path) -> str:
    """Why the application cannot write its data; "" if it can. Docker, for one, creates a missing directory as root."""
    for name in ("", "tmp", "ops", "backups", "logs", *TREES):
        p = data_dir / name
        try:
            st = p.stat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            return f"{p} cannot be read: {exc.strerror}"
        if os.access(p, os.R_OK | os.W_OK | os.X_OK):
            continue
        if os.statvfs(p).f_flag & os.ST_RDONLY:
            return f"{p} is on a read-only file system"
        return (f"{p} belongs to user {st.st_uid}, and the application runs as user {os.geteuid()}. On the machine that holds it:"
                f" sudo chown -R {os.geteuid()}:{os.getegid()} <data directory>")
    return ""


def strangers(data_dir: Path) -> list[str]:
    """Entries that no installation makes: probably the wrong directory."""
    return sorted(p.name for p in data_dir.iterdir()
                  if p.name not in OWN and p.name not in REPLACED and not p.name.startswith((STAGING, UPGRADE, ASIDE)))


# -- a restore that was interrupted ------------------------------------------------------------------------------------
def new_aside(target: Path) -> Path:
    aside = target / f"{ASIDE}{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    while aside.exists():
        aside = aside.with_name(aside.name + "-2")
    return aside


def write_journal(target: Path, *, source: str, aside: Path, incoming: list[str], replaced: tuple[str, ...], archive: str) -> None:
    """``source``: the directory with the new entries, below ``target``."""
    write_json(target / JOURNAL, {"source": source, "aside": aside.name, "incoming": incoming, "replaced": list(replaced), "archive": archive,
                                  "started_at": time.time()})


def put_in_place(target: Path) -> dict[str, Any] | None:
    """Carry out the journal of a restore: move the old data aside and the new data in. May be interrupted and repeated.

    Everything new was checked and flushed before the journal was written, so the only way is forward. The journal ends in the
    directory with the old data and says there what was exchanged, for ``undo_restore``.
    """
    try:
        with open(target / JOURNAL, encoding="utf-8") as fh:
            j = json.load(fh)
        source, aside = target / j["source"], target / j["aside"]
        incoming, replaced = [str(n) for n in j["incoming"]], [str(n) for n in j["replaced"]]
        ok = (re.fullmatch(r"\.restore-[A-Za-z0-9_]+/data|pre-restore-[A-Za-z0-9TZ-]+", str(j["source"]))
              and re.fullmatch(r"pre-restore-[A-Za-z0-9TZ-]+", str(j["aside"])) and source != aside
              and set(incoming) <= set(replaced) <= set(REPLACED))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DataDirError(f"{target / JOURNAL} cannot be read; see the section on interrupted restores in"
                           " docs/rc7/BACKUP_AND_RECOVERY.md") from exc
    if not ok or source.is_symlink() or source.parent.is_symlink() or aside.is_symlink():
        raise DataDirError(f"{target / JOURNAL} names unexpected files; nothing was changed")
    if gone := [n for n in incoming if not os.path.lexists(source / n) and not os.path.lexists(target / n)]:
        raise DataDirError(f"a restore was interrupted, and {', '.join(gone)} is neither in {source} nor in its place. What was there before is"
                           f" in {aside}; see the section on interrupted restores in docs/rc7/BACKUP_AND_RECOVERY.md")
    for name in (n for n in REPLACED if n in replaced):
        cur, new, old = target / name, source / name, aside / name
        if name in incoming and not os.path.lexists(new):
            continue  # already in its place
        if os.path.lexists(cur):
            aside.mkdir(mode=0o700, exist_ok=True)
            if os.path.lexists(old):  # made between the two halves of an interrupted restore by something that ignores locks
                old = aside / f"{name}.{int(time.time())}"
            os.replace(cur, old)
        if name in incoming:
            os.replace(new, cur)
    for d in (target, aside):
        if d.is_dir():
            fsync_dir(d)
    if aside.is_dir():
        os.replace(target / JOURNAL, aside / JOURNAL)
    else:
        os.unlink(target / JOURNAL)
    fsync_dir(target)
    if source.name == "data":
        shutil.rmtree(source.parent, ignore_errors=True)
    else:  # what a restore had moved aside, and is in its place again
        with contextlib.suppress(OSError):
            (source / JOURNAL).unlink(missing_ok=True)
            source.rmdir()
    return {"archive": j.get("archive", ""), "previous_moved_to": str(aside) if aside.is_dir() else None}


def finish_interrupted_restore(data_dir: Path) -> bool:
    """Called before anything opens the database."""
    if not (data_dir / JOURNAL).exists():
        return False
    with exclusive(data_dir, "finishing an interrupted restore"):
        done = put_in_place(data_dir)
    if done is None:  # another process was faster
        return False
    log.warning("finished a restore that had been interrupted (from %s)", Path(done["archive"]).name)
    note_state(data_dir, last_restore={"at": time.time(), **done, "resumed": True})
    return True


# -- leftovers -------------------------------------------------------------------------------------------------------
_LEFT_IN_BACKUPS = re.compile(r"(\.airag-verify-.+|.+\.partial)")
_LOCKED = ".airag-verify-locked-"  # a directory that is locked as long as somebody works in it; versions before RC10D.2B have others
_LEFT_IN_TMP = re.compile(r"(airag-backup-|import-|\.airag-verify-|\.airag-probe-).+")
_HALF_WRITTEN = re.compile(r"\.airag-tmp-[0-9a-f]{12}")  # see workspace/safefs.py
_UPLOAD = re.compile(r"f_[0-9a-f]{32}\.bin")
PATCH_ID = re.compile(r"pt_[0-9a-f]{32}")
PROJECT_ID = re.compile(r"p_[0-9a-f]{32}")


def _remove(p: Path) -> int | None:
    from ..core.resources import dir_size
    from ..workspace.safefs import remove_tree

    try:
        size = dir_size(p) if p.is_dir() and not p.is_symlink() else p.lstat().st_size
        if p.is_dir() and not p.is_symlink():
            if not remove_tree(p):
                raise OSError(errno.ENOTEMPTY, "something in it cannot be deleted")
        else:
            p.unlink()
        return size
    except OSError as exc:
        log.warning("could not remove %s: %s", p.name, exc.strerror)
        return None


@contextlib.contextmanager
def scratch(where: Path | None) -> Iterator[Path]:
    """A directory for an unpacked copy. It is locked while somebody works in it, so that one whose process was killed is known at once: the whole database
    may lie there, readable."""
    with tempfile.TemporaryDirectory(prefix=_LOCKED, dir=where) as tmp:
        fd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with contextlib.suppress(OSError):  # not every network file system can do it; then time decides
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield Path(tmp)
        finally:
            os.close(fd)


def _abandoned(p: Path, now: float) -> bool:
    """A verification takes no lock of the installation: it may still be at work."""
    if p.name.startswith(_LOCKED) and p.lstat().st_mtime < now - 60:  # (between making and locking it)
        try:
            fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        except OSError:
            pass
        finally:
            os.close(fd)
    return p.lstat().st_mtime < now - 86400


def leftovers(data_dir: Path, known_uploads: set[str] | None = None, known_patches: set[str] | None = None,
              deleted_projects: set[str] | None = None) -> list[Path]:
    """Temporary files of operations that were killed. Only with the operations lock held: otherwise they may be in use.

    ``known_uploads``: the names that the database knows. An upload that is not among them and older than an hour was stored,
    but its record never written (or already deleted). ``known_patches``: the same for the files as they were before a patch;
    before RC7 they stayed when their project was deleted. ``deleted_projects``: those of which the audit log says that their owner deleted them.
    A workspace without a project that nobody is known to have deleted is not touched, see ``unknown_workspaces``.
    """
    now = time.time()
    found = [] if (data_dir / JOURNAL).exists() else [p for p in data_dir.glob(STAGING + "*") if p.is_dir()]
    found += [p for p in data_dir.glob(UPGRADE + "*") if p.is_dir()]
    for sub, pattern in (("backups", _LEFT_IN_BACKUPS), ("tmp", _LEFT_IN_TMP)):
        d = data_dir / sub
        if d.is_dir() and not d.is_symlink():
            found += [p for p in d.iterdir() if pattern.fullmatch(p.name)
                      and (not p.name.startswith((".airag-verify-", "import-")) or _abandoned(p, now))]
    if known_uploads is not None and (data_dir / "uploads").is_dir():
        found += [p for p in (data_dir / "uploads").iterdir()
                  if _UPLOAD.fullmatch(p.name) and p.name not in known_uploads and p.lstat().st_mtime < now - 3600]
    if known_patches is not None and (data_dir / "patch-backups").is_dir():
        found += [p for p in (data_dir / "patch-backups").iterdir() if PATCH_ID.fullmatch(p.name) and p.name not in known_patches
                  and p.is_dir() and not p.is_symlink() and p.lstat().st_mtime < now - 3600]
    if known_patches is not None:  # the part of a patch that had to be on the file system of the workspaces, see workspace/patches.py
        found += [p for p in (data_dir / "workspaces").glob(".airag-patch-*") if PATCH_ID.fullmatch(name := p.name.removeprefix(".airag-patch-"))
                  and name not in known_patches and p.is_dir() and not p.is_symlink() and p.lstat().st_mtime < now - 3600]
    found += [p for p in _workspaces(data_dir) if p.name in (deleted_projects or ())]
    return sorted(found)


def _workspaces(data_dir: Path) -> list[Path]:
    d = data_dir / "workspaces"
    return sorted(p for p in d.iterdir() if PROJECT_ID.fullmatch(p.name) and p.is_dir() and not p.is_symlink()) if d.is_dir() else []


def unknown_workspaces(data_dir: Path, projects: set[str], deleted_projects: set[str]) -> list[Path]:
    """Workspaces that no project leads to, and of which nothing says that their project was deleted. Up to 0.1.0rc9 an interrupted deletion could
    leave one; so does a database that somebody has replaced with an older one, and then the files may be wanted. A person decides."""
    return [p for p in _workspaces(data_dir) if p.name not in projects and p.name not in deleted_projects]


def empty_workspaces(data_dir: Path, projects: set[str]) -> set[str]:
    """Folders that hold nothing and belong to no project, older than an hour: the server was killed while it created the project."""
    return {p.name for p in _workspaces(data_dir) if p.name not in projects and p.stat().st_mtime < time.time() - 3600 and not any(p.iterdir())}


def remove_half_written(data_dir: Path, before: float) -> int:
    """Files that a killed server had begun to write into a workspace. ``before``: when this server started."""
    n = 0
    for p in (data_dir / "workspaces").glob(".airag-import-*"):  # an archive that was being unpacked, see workspace/archives.py
        if p.is_dir() and not p.is_symlink() and p.lstat().st_mtime < before:
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    for root, dirs, files in os.walk(data_dir / "workspaces", followlinks=False):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            if _HALF_WRITTEN.fullmatch(name):
                p = os.path.join(root, name)
                with contextlib.suppress(OSError):
                    st = os.lstat(p)
                    if stat.S_ISREG(st.st_mode) and st.st_mtime < before:
                        os.unlink(p)
                        n += 1
    return n


def remove_leftovers(data_dir: Path, known_uploads: set[str] | None = None, known_patches: set[str] | None = None,
                     deleted_projects: set[str] | None = None) -> dict[str, int]:
    """``left``: what could not be removed. The next clean-up tries it again."""
    sizes = [_remove(p) for p in leftovers(data_dir, known_uploads, known_patches, deleted_projects)]
    done = [n for n in sizes if n is not None]
    return {"removed": len(done), "bytes": sum(done), "left": len(sizes) - len(done)}


def check_space(path: Path, need: int, what: str, *, reserve: int = 64 * 1024 * 1024) -> None:
    free = shutil.disk_usage(path).free
    if free < need + reserve:
        mb = 1024 * 1024
        raise DataDirError(f"not enough free space for {what}: up to {need // mb + 1} MB are needed and {reserve // mb} MB stay free,"
                           f" but {path} has {free // mb} MB. Nothing was changed")
