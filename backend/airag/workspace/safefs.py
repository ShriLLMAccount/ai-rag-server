"""Symlink-race-resistant filesystem helpers confined to a root directory.

Every path is traversed component by component using directory file
descriptors opened with ``O_NOFOLLOW | O_DIRECTORY``. A symlink anywhere in
the path (including one swapped in concurrently by sandboxed code) makes the
operation fail with ``ELOOP``/``ENOTDIR`` instead of escaping the root.
Only regular files and directories are ever read or written.
"""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import shutil
import stat
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path, PurePosixPath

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
    try:
        for comp in [c for c in rel_dir.split("/") if c]:
            try:
                nfd = os.open(comp, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                with contextlib.suppress(FileExistsError):
                    os.mkdir(comp, mode, dir_fd=fd)
                nfd = os.open(comp, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise PathError(f"refusing to traverse a symlink or non-directory: {comp}") from exc
                raise
            os.close(fd)
            fd = nfd
        yield fd
    finally:
        os.close(fd)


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
                    return
                os.unlink(tmp, dir_fd=dfd)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=dfd)
            raise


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


def delete(root: str, rel: str) -> None:
    d, n = split(rel)
    with open_dir(root, d) as dfd:
        st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(n, dir_fd=dfd)
        else:
            os.unlink(n, dir_fd=dfd)  # removes symlinks themselves, never their targets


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
