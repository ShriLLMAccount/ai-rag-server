"""Symlink-race-resistant filesystem helpers confined to a root directory.

Every path is traversed component by component using directory file
descriptors opened with ``O_NOFOLLOW | O_DIRECTORY``. A symlink anywhere in
the path (including one swapped in concurrently by sandboxed code) makes the
operation fail with ``ELOOP``/``ENOTDIR`` instead of escaping the root.
Only regular files and directories are ever read or written.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import secrets
import shutil
import stat
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path, PurePosixPath

from .. import outcome

O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
DIR_FLAGS = os.O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC

MAX_PATH_LEN = 1024
MAX_COMPONENT_LEN = 255


class PathError(ValueError):
    """Invalid or unsafe path."""


def normalize_rel(path: str, *, allow_git: bool = False, allow_empty: bool = False, exact: bool = False) -> str:
    """Validate a workspace-relative path and return its normalized POSIX form.

    ``exact``: the name of a file that exists, as the file system gave it. The same checks, but blanks at its ends, backslashes and
    decomposed letters stay: otherwise a file with such a name could be seen, and neither opened nor deleted.
    """
    if not isinstance(path, str):
        raise PathError("path must be a string")
    if "\x00" in path:
        raise PathError("path contains NUL byte")
    p = path if exact else unicodedata.normalize("NFC", path.replace("\\", "/")).strip()
    if len(p) > MAX_PATH_LEN:
        raise PathError("path is too long")
    if p.startswith("/") or (len(p) >= 2 and p[1] == ":" and p[0].isalpha()):
        raise PathError("absolute paths are not allowed")
    parts = [c for c in p.split("/") if c not in ("", ".")]
    if not parts:
        if allow_empty:
            return ""
        raise PathError("empty path")
    for c in parts:
        if c == "..":
            raise PathError("parent-directory references are not allowed")
        if len(c) > MAX_COMPONENT_LEN:
            raise PathError("path component too long")
        if any(ord(ch) < 32 for ch in c):
            raise PathError("control characters are not allowed in paths")
    if not allow_git and any(c.lower() == ".git" for c in parts):
        raise PathError(".git internals cannot be accessed through this interface")
    return str(PurePosixPath(*parts))


@contextlib.contextmanager
def open_dir(root: str, rel_dir: str, *, create: bool = False, mode: int = 0o755) -> Iterator[int]:
    """Yield a file descriptor for ``root/rel_dir`` without following symlinks."""
    fd = os.open(root, DIR_FLAGS)
    new: list[str] = []
    try:
        parts = [c for c in rel_dir.split("/") if c]
        for i, comp in enumerate(parts):
            try:
                nfd = os.open(comp, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                with contextlib.suppress(FileExistsError):
                    os.mkdir(comp, mode, dir_fd=fd)
                    new.append("/".join(parts[:i + 1]))
                nfd = os.open(comp, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise PathError(f"refusing to traverse a symlink or non-directory: {comp}") from exc
                raise
            os.close(fd)
            fd = nfd
        yield fd
    except BaseException:
        if new:  # nothing came into them: they would be all that is left of something that did not happen
            remove_empty(root, new)
        raise
    finally:
        os.close(fd)


def remove_empty(root: str, dirs: Iterable[str]) -> None:
    for d in sorted(dirs, key=len, reverse=True):
        up, n = split(d)
        with contextlib.suppress(OSError, PathError), open_dir(root, up) as dfd:
            os.rmdir(n, dir_fd=dfd)


def existing(root: str, path: str) -> str:
    """The path of a file that is there. The name as it was given comes first: "x.txt" and "x.txt " can be two files, and only one of them was meant."""
    rel = normalize_rel(path)
    path = path.strip("\t\r\n")  # copied with the name; no name here ends with them
    return same if path != rel and exists(root, same := normalize_rel(path, exact=True)) else rel


def split(rel: str) -> tuple[str, str]:
    if "/" in rel:
        d, n = rel.rsplit("/", 1)
        return d, n
    return "", rel


def lstat(root: str, rel: str) -> os.stat_result:
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        return os.stat(n, dir_fd=dfd, follow_symlinks=False)


def exists(root: str, rel: str) -> bool:
    try:
        lstat(root, rel)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def is_dir(root: str, rel: str) -> bool:
    try:
        return stat.S_ISDIR(lstat(root, rel).st_mode)
    except (OSError, PathError):
        return False


def read_file(root: str, rel: str, max_bytes: int) -> bytes:
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        try:
            fd = os.open(n, os.O_RDONLY | O_NOFOLLOW | O_CLOEXEC | os.O_NONBLOCK, dir_fd=dfd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise PathError("refusing to read a symlink") from exc
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise PathError("not a regular file")
            if st.st_size > max_bytes:
                raise PathError(f"file too large ({st.st_size} bytes)")
            out = bytearray()
            while len(out) <= max_bytes:
                b = os.read(fd, 1 << 16)
                if not b:
                    break
                out += b
            if len(out) > max_bytes:
                raise PathError("file too large")
            return bytes(out)
        finally:
            os.close(fd)


def mode_of(root: str, rel: str) -> int:
    """0755 for a file that its owner may execute, otherwise 0644."""
    return 0o755 if lstat(root, rel).st_mode & stat.S_IXUSR else 0o644


def mode_of_or(root: str, rel: str, otherwise: int = 0o644) -> int:
    try:
        return mode_of(root, rel)
    except FileNotFoundError:
        return otherwise


def write_file(root: str, rel: str, data: bytes, *, mode: int | None = None, create_dirs: bool = True,
               overwrite: bool = True) -> None:
    """Atomically write a regular file (temp file + rename within the same directory).

    Without ``mode`` a file that is replaced stays executable if it was.
    """
    d, n = split(rel)
    with open_dir(root, d, create=create_dirs) as dfd:
        try:
            st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
            if not overwrite:
                raise FileExistsError(errno.EEXIST, "file exists", rel)
            if not stat.S_ISREG(st.st_mode):
                raise PathError("target exists and is not a regular file")
            if mode is None and st.st_mode & stat.S_IXUSR:
                mode = 0o755
        except FileNotFoundError:
            pass
        mode = 0o644 if mode is None else mode & 0o777  # never set setuid/setgid/sticky
        tmp = f".airag-tmp-{secrets.token_hex(6)}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode, dir_fd=dfd)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fchmod(fh.fileno(), mode)
                os.fsync(fh.fileno())
            if overwrite:
                os.replace(tmp, n, src_dir_fd=dfd, dst_dir_fd=dfd)
            else:
                try:
                    # Atomic "create only": link fails with EEXIST if anything appeared since the check above,
                    # whereas rename would silently replace it.
                    os.link(tmp, n, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
                except (PermissionError, NotImplementedError, OSError) as exc:
                    if isinstance(exc, FileExistsError) or getattr(exc, "errno", None) not in (errno.EPERM, errno.ENOTSUP,
                                                                                               errno.EOPNOTSUPP):
                        raise
                    os.replace(tmp, n, src_dir_fd=dfd, dst_dir_fd=dfd)  # filesystem without hard links: best effort
                else:
                    with contextlib.suppress(OSError):  # the file is there; its second name goes at the next start
                        os.unlink(tmp, dir_fd=dfd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=dfd)
            raise
    outcome.file_changed(f"{rel} was written")


def room(path: str | Path) -> tuple[int, int]:
    """Bytes and files that can still be stored there. A file system that does not count files says 0 of 0; that is no limit."""
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize, st.f_favail if st.f_files else 1 << 40


def sync_dir(path: str | Path) -> None:
    """A new name in a directory survives a power cut only after this."""
    fd = os.open(path, os.O_RDONLY | O_DIRECTORY | O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_dirs(root: str, rels: Iterable[str]) -> None:
    """The directories of these files, and those above them. One that is gone has nothing to keep."""
    dirs = {"/".join(parts[:i]) for rel in rels for parts in [rel.split("/")] for i in range(len(parts))}
    for d in sorted(dirs):
        with contextlib.suppress(FileNotFoundError, NotADirectoryError, PathError), open_dir(root, d) as dfd:
            os.fsync(dfd)


def save_beside(dst: Path, data: bytes, mode: int = 0o600, *, sync: bool = True) -> None:
    """A file outside of a workspace that is completely on the disk when this returns (without ``sync``: after ``flush``)."""
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fchmod(fh.fileno(), mode)
        if sync:
            os.fsync(fh.fileno())


def keep(root: str, rel: str, dst: Path, max_bytes: int) -> os.stat_result:
    """An independent copy of a file of the workspace, with its rights and its time, outside of it. No second name for the same file: whoever has that
    open, or knows it under another name, could change the original afterwards. It is not flushed yet (``flush``). Returns what the file was like."""
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        try:
            fd = os.open(n, os.O_RDONLY | O_NOFOLLOW | O_CLOEXEC | os.O_NONBLOCK, dir_fd=dfd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise PathError("refusing to read a symlink") from exc
            raise
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PathError("not a regular file")
        if st.st_size > max_bytes:
            raise PathError(f"file too large ({st.st_size} bytes)")
        out = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        with os.fdopen(out, "wb") as copy:
            shutil.copyfileobj(fh, copy, 1 << 20)
            copy.flush()
            os.fchmod(out, st.st_mode & 0o777)
            os.utime(out, ns=(st.st_atime_ns, st.st_mtime_ns))
    return st


def flush(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# -- files that change places ------------------------------------------------------------------------------------------
# Whoever compares a file and then replaces it can lose what somebody else has saved in between. So nothing of a workspace is replaced or removed
# here: it changes places with the new file, in one step of the kernel, and lies outside of the workspace then, where it can be looked at.
IMPORTING = ".airag-import-"  # beside the workspaces, if the folder for temporary files is on another file system
_NOREPLACE, _EXCHANGE, _AT_FDCWD = 1, 2, -100
_CANNOT = (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP)  # this kernel or file system has no such step
_NO_LINKS = (errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK, errno.ENOSYS)
try:
    _libc = ctypes.CDLL(None, use_errno=True)
except (OSError, TypeError):
    _libc = None  # type: ignore[assignment]


def _renameat2(src_fd: int, src: str | Path, dst_fd: int, dst: str | Path, flags: int) -> None:
    call = getattr(_libc, "renameat2", None)
    if call is None:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    if call(src_fd, os.fsencode(src), dst_fd, os.fsencode(dst), ctypes.c_uint(flags)) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(dst))


def _regular(n: str, dfd: int) -> None:
    if not stat.S_ISREG(os.stat(n, dir_fd=dfd, follow_symlinks=False).st_mode):
        raise PathError("target exists and is not a regular file")


def _into(src: Path, n: str, dfd: int) -> None:
    """``src`` moves to its place, if that is free; ``FileExistsError`` if not."""
    try:
        _renameat2(_AT_FDCWD, src, dfd, n, _NOREPLACE)
        return
    except OSError as exc:
        if exc.errno not in _CANNOT:
            raise
    if second_name(src, n, dfd):
        os.unlink(src)
        return
    with contextlib.suppress(FileNotFoundError):  # a file system with neither: as good as it can be
        os.stat(n, dir_fd=dfd, follow_symlinks=False)
        raise FileExistsError(errno.EEXIST, "file exists", n)
    os.rename(src, n, dst_dir_fd=dfd)


def second_name(src: Path, name: str | Path, dfd: int | None = None) -> bool:
    """Another name for the same file. False: this file system has no such names."""
    try:
        os.link(src, name, dst_dir_fd=dfd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in _NO_LINKS:
            raise
        return False
    return True


def second_name_of(root: str, rel: str, name: Path) -> bool:
    """The same for a file of the workspace. As long as ``name`` is there, its number is not given to another file."""
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        try:
            os.link(n, name, src_dir_fd=dfd, follow_symlinks=False)
        except OSError as exc:
            if exc.errno not in (*_NO_LINKS, errno.EXDEV):
                raise
            return False
    return True


def put(root: str, rel: str, src: Path, *, swap: bool = False) -> None:
    """Move a file that lies ready outside of the workspace, on the same file system, to its place in it. This takes no room for its content, and there
    is no moment at which a part of it can be seen.

    The place has to be free (``FileExistsError``). With ``swap``, a file has to be there (``FileNotFoundError``), and has the name ``src`` afterwards;
    nobody has looked at it yet. Use ``moving``, which does."""
    d, n = split(rel)
    with open_dir(root, d, create=not swap) as dfd:
        if not swap:
            _into(src, n, dfd)
        else:
            _regular(n, dfd)
            try:
                _renameat2(_AT_FDCWD, src, dfd, n, _EXCHANGE)
            except OSError as exc:
                if exc.errno not in _CANNOT:
                    raise
                _in_two_steps(src, n, dfd)
    outcome.file_changed(f"{rel} was written")


def gap(slot: Path) -> Path:
    return slot.with_name(slot.name + ".gap")


def _in_two_steps(slot: Path, n: str, dfd: int) -> None:
    """Where two files cannot change places in one step: there is a short time without a file. ``moving.close_gap`` ends it if we are ended in it."""
    ready = gap(slot)
    os.rename(slot, ready)
    try:
        os.rename(n, slot, src_dir_fd=dfd)
    except OSError:
        os.rename(ready, slot)
        raise
    try:
        _into(ready, n, dfd)
    except OSError:  # somebody has made one meanwhile, for example. That stays
        try:
            _into(slot, n, dfd)
        except FileExistsError:
            os.rename(slot, slot.with_name(f"{slot.name.split('.')[0]}.kept-{secrets.token_hex(4)}"))
        os.rename(ready, slot)
        raise


def take(root: str, rel: str, into: Path) -> None:
    """Move a file out of the workspace, on the same file system. Nobody has looked at it yet; ``put`` can give it back."""
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        _regular(n, dfd)
        os.rename(n, into, src_dir_fd=dfd)
    outcome.file_changed(f"{rel} was deleted")


def can_move(folder: Path, root: str) -> bool:
    """Can files go from this folder to the workspace without being copied? Two mounts of one file system look the same and cannot."""
    name, probe = f".airag-tmp-{secrets.token_hex(6)}", folder / f".probe-{secrets.token_hex(6)}"
    os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_CLOEXEC, 0o600))
    with open_dir(root, "") as dfd:
        try:
            os.rename(probe, name, dst_dir_fd=dfd)
        except OSError as exc:
            os.unlink(probe)
            if exc.errno != errno.EXDEV:
                raise
            return False
        os.unlink(name, dir_fd=dfd)
    return True


def touch(root: str, rel: str) -> None:
    d, n = split(rel)
    with contextlib.suppress(OSError), open_dir(root, d) as dfd:
        os.utime(n, dir_fd=dfd, follow_symlinks=False)


def missing_dirs(root: str, rel: str) -> list[str]:
    """The directories above this file that do not exist yet."""
    parts = rel.split("/")[:-1]
    return [d for d in ("/".join(parts[:i + 1]) for i in range(len(parts))) if not exists(root, d)]


def copy_files(src: str, dst: str, files: Iterable[str], max_bytes: int) -> Iterator[tuple[str, bytes | None, str]]:
    """Copy regular files from one root to another, creating directories: ``(path, content, problem)`` for each.

    For copies that can be made again (no fsync, no temporary files). Existing files are never replaced; symlinks are
    refused on both sides like everywhere in this module. Only the owner's executable bit is kept.
    """
    for rel in files:
        d, n = split(rel)
        try:
            data = read_file(src, rel, max_bytes)
            mode = mode_of(src, rel)
            with open_dir(dst, d, create=True) as dfd:
                fd = os.open(n, os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode, dir_fd=dfd)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                    os.fchmod(fh.fileno(), mode)
        except (FileNotFoundError, PathError) as exc:
            yield rel, None, str(exc) or type(exc).__name__
            continue
        yield rel, data, ""


def mkdir(root: str, rel: str) -> None:
    with open_dir(root, rel, create=True):
        pass
    outcome.file_changed(f"the folder {rel} was made")


def delete(root: str, rel: str) -> None:
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            try:
                shutil.rmtree(n, dir_fd=dfd)
            except OSError:
                outcome.file_changed(f"{rel} was deleted in part")
                raise
        else:
            os.unlink(n, dir_fd=dfd)  # removes symlinks themselves, never their targets
    outcome.file_changed(f"{rel} was deleted")


def rename(root: str, src: str, dst: str, *, overwrite: bool = False) -> None:
    sd, sn = split(src)
    dd, dn = split(dst)
    with open_dir(root, sd) as sfd, open_dir(root, dd, create=True) as dfd:
        os.stat(sn, dir_fd=sfd, follow_symlinks=False)
        if not overwrite:
            try:
                os.stat(dn, dir_fd=dfd, follow_symlinks=False)
                raise FileExistsError(errno.EEXIST, "destination exists", dst)
            except FileNotFoundError:
                pass
        os.rename(sn, dn, src_dir_fd=sfd, dst_dir_fd=dfd)
    outcome.file_changed(f"{src} was renamed to {dst}")


def walk(root: str, rel: str = "", *, max_entries: int = 20000, skip_dirs: set[str] | None = None,
         prune: Callable[[str, bool], bool] | None = None) -> Iterator[tuple[str, str, os.stat_result]]:
    """Yield (relpath, type, stat) with type in file|dir|symlink|other; never follows symlinks.

    ``prune(relpath, is_dir)`` returning True hides a file or directory (and everything below it).
    """
    skip_dirs = skip_dirs or set()
    count = 0
    stack = [rel]
    while stack:
        cur = stack.pop()
        try:
            with open_dir(root, cur) as dfd:
                names = sorted(os.listdir(dfd))
                entries = []
                for name in names:
                    try:
                        entries.append((name, os.stat(name, dir_fd=dfd, follow_symlinks=False)))
                    except OSError:
                        continue
        except (OSError, PathError):
            continue
        for name, st in entries:
            child = f"{cur}/{name}" if cur else name
            if not name.isascii() and name != name.encode("utf-8", "replace").decode():
                # Not UTF-8: such a name can neither be stored nor sent. It is mentioned, and nobody opens it.
                count += 1
                if count > max_entries:
                    return
                yield child.encode("utf-8", "replace").decode(), "other", st
                continue
            if prune is not None and (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)) \
                    and prune(child, stat.S_ISDIR(st.st_mode)):
                continue
            count += 1
            if count > max_entries:
                return
            if stat.S_ISLNK(st.st_mode):
                yield child, "symlink", st
            elif stat.S_ISDIR(st.st_mode):
                yield child, "dir", st
                if name not in skip_dirs:
                    stack.append(child)
            elif stat.S_ISREG(st.st_mode):
                yield child, "file", st
            else:
                yield child, "other", st


def remove_tree(root: Path) -> bool:
    """Delete a directory in which a command may have left directories without write permission. Never follows links. Says whether it is gone."""
    try:
        shutil.rmtree(root)
    except FileNotFoundError:
        pass
    except OSError:
        for base, dirs, _ in os.walk(root):  # does not enter linked directories
            for p in (base, *(os.path.join(base, d) for d in dirs)):
                if not os.path.islink(p):
                    with contextlib.suppress(OSError):
                        os.chmod(p, 0o700)
        shutil.rmtree(root, ignore_errors=True)
    return not root.exists()


def tree_size(root: str, max_entries: int = 200_000) -> int:
    total = 0
    for _, typ, st in walk(root, max_entries=max_entries):
        if typ == "file":
            total += st.st_size
    return total
