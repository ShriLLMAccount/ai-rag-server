"""Hardened archive import/export.

Import (ZIP and TAR) validates every entry *before* writing anything:

* rejects absolute paths, drive letters, ``..`` traversal, NUL/control chars
* rejects symlinks, hard links, device files, FIFOs and sockets
* rejects duplicate and case-colliding names
* skips ``.git`` internals (a malicious ``.git/config`` could execute commands
  via hooks/fsmonitor/filters when Git runs on the host)
* enforces entry-count, total-size, per-file-size and compression-ratio limits,
  and counts actually decompressed bytes (headers can lie)
* strips setuid/setgid/sticky bits; only the owner-execute bit is preserved

Export streams regular files only (no symlinks or special files).
"""

from __future__ import annotations

import bz2
import gzip
import io
import logging
import lzma
import os
import stat
import tarfile
import tempfile
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import outcome
from . import safefs
from .safefs import PathError

log = logging.getLogger("airag.archives")


class ArchiveError(ValueError):
    status = 400
    more: dict[str, Any] | None = None  # goes into the answer beside the text


@dataclass
class ArchiveLimits:
    max_files: int = 20000
    max_total_bytes: int = 500 * 1024 * 1024
    max_file_bytes: int = 100 * 1024 * 1024
    max_ratio: int = 200


@dataclass
class ImportReport:
    files: list[str] = field(default_factory=list)
    dirs: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    total_bytes: int = 0

    def to_dict(self) -> dict[str, object]:
        return {"files": len(self.files), "dirs": len(self.dirs), "total_bytes": self.total_bytes,
                "skipped": [{"path": p, "reason": r} for p, r in self.skipped[:200]],
                "skipped_count": len(self.skipped)}


@dataclass
class _Entry:
    name: str
    is_dir: bool
    size: int
    compressed: int
    mode: int
    ref: object


def _clean_name(raw: str, prefix: str) -> str | None:
    """Return a normalized destination path or None for .git entries."""
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:  # a TAR from an old system: its names are no UTF-8
        raw = raw.encode("utf-8", "surrogateescape").decode("latin-1")
    name = raw.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ArchiveError(f"absolute path in archive: {raw!r}")
    if any(part == ".." for part in name.split("/")):
        raise ArchiveError(f"path traversal in archive: {raw!r}")
    try:
        rel = safefs.normalize_rel(name, allow_git=True)
    except PathError as exc:
        raise ArchiveError(f"invalid entry name {raw!r}: {exc}") from exc
    if rel.split("/")[0] == ".git" or "/.git/" in f"/{rel}/":
        return None
    return f"{prefix}/{rel}" if prefix else rel


class _BoundedStream:
    """Read-only file wrapper that refuses to decompress more than ``limit`` bytes.

    A few hundred kilobytes of xz can expand to gigabytes; ``tarfile`` scans every member (decompressing all of
    it) before our per-entry limits are checked. The bound turns that into a prompt rejection.
    """

    def __init__(self, raw: io.BufferedIOBase | gzip.GzipFile | bz2.BZ2File | lzma.LZMAFile, limit: int) -> None:
        self.raw = raw
        self.limit = limit

    def _refuse(self) -> ArchiveError:
        return ArchiveError("archive expands beyond the allowed size (possible compression bomb)")

    def _as_damage(self, exc: OSError) -> Exception:
        """``bz2`` says with a plain ``OSError`` that the data are damaged, as if the disk were."""
        return EOFError(str(exc)) if isinstance(self.raw, bz2.BZ2File) and exc.errno is None else exc

    def read(self, n: int = -1) -> bytes:
        room = self.limit - self.raw.tell() + 1
        if room <= 0:
            raise self._refuse()
        try:
            data = self.raw.read(room if n is None or n < 0 else min(n, room))
        except OSError as exc:
            raise self._as_damage(exc) from exc
        if self.raw.tell() > self.limit:
            raise self._refuse()
        return data

    def seek(self, offset: int, whence: int = 0) -> int:
        # tarfile skips member data with one large seek, and a compressed file's seek decompresses everything in
        # between: the bound must be checked before delegating, not afterwards.
        target = offset if whence == 0 else (self.raw.tell() + offset if whence == 1 else None)
        if target is not None and target > self.limit:
            raise self._refuse()
        try:
            pos = self.raw.seek(offset, whence)
        except OSError as exc:
            raise self._as_damage(exc) from exc
        if pos > self.limit:
            raise self._refuse()
        return pos

    def tell(self) -> int:
        return self.raw.tell()

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def close(self) -> None:
        self.raw.close()


def _open_tar(data: io.BufferedReader, limits: ArchiveLimits) -> tarfile.TarFile:
    """Open a (possibly gzip/bzip2/xz compressed) tar with a bound on the decompressed size."""
    head = data.read(6)
    data.seek(0)
    raw: Any
    if head[:2] == b"\x1f\x8b":
        raw = gzip.GzipFile(fileobj=data, mode="rb")
    elif head[:3] == b"BZh":
        raw = bz2.BZ2File(data, "rb")
    elif head[:6] == b"\xfd7zXZ\x00":
        raw = lzma.LZMAFile(data, "rb")
    else:
        raw = data
    bound = limits.max_total_bytes + limits.max_files * 1536 + 16 * 1024 * 1024  # headers, padding, pax records
    return tarfile.open(fileobj=_BoundedStream(raw, bound), mode="r:")  # type: ignore[arg-type]


def _zip_entries(zf: zipfile.ZipFile) -> list[_Entry]:
    out = []
    for info in zf.infolist():
        if info.flag_bits & 0x1:
            raise ArchiveError(f"encrypted entries are not supported: {info.filename!r}")
        mode = (info.external_attr >> 16) & 0xFFFF
        ftype = stat.S_IFMT(mode)
        if ftype and ftype not in (stat.S_IFREG, stat.S_IFDIR):
            kind = "symlink" if ftype == stat.S_IFLNK else "special file"
            raise ArchiveError(f"archive contains a {kind}: {info.filename!r}")
        out.append(_Entry(info.filename, info.is_dir(), info.file_size, info.compress_size, mode, info))
    return out


def _tar_entries(tf: tarfile.TarFile) -> list[_Entry]:
    out = []
    for m in tf.getmembers():
        if m.issym() or m.islnk():
            raise ArchiveError(f"archive contains a link: {m.name!r}")
        if not (m.isfile() or m.isdir()):
            raise ArchiveError(f"archive contains a special file: {m.name!r}")
        out.append(_Entry(m.name, m.isdir(), m.size, m.size, m.mode, m))
    # ``tarfile`` takes a damaged header for the end of the archive, and what comes after it would be missing without a word. The end is a block of zeros.
    assert tf.fileobj is not None
    tf.fileobj.seek(tf.offset)
    if tf.fileobj.read(tarfile.BLOCKSIZE).strip(b"\0"):
        raise tarfile.ReadError("a damaged header")
    return out


def _printable(name: str) -> str:
    """A name for the report. One that is no UTF-8 could not be sent to the page."""
    return name.encode("utf-8", "replace").decode("utf-8")


def import_archive(root: str, archive_path: Path, *, prefix: str = "", overwrite: bool = False,
                   limits: ArchiveLimits | None = None) -> ImportReport:
    limits = limits or ArchiveLimits()
    prefix = safefs.normalize_rel(prefix, allow_empty=True) if prefix else ""
    report = ImportReport()
    data = archive_path.open("rb")
    try:
        head = data.read(4)
        data.seek(0)
        if head.startswith(b"PK"):
            container: zipfile.ZipFile | tarfile.TarFile = zipfile.ZipFile(data)
            entries = _zip_entries(container)
        else:
            try:
                container = _open_tar(data, limits)
                entries = _tar_entries(container)
            except (tarfile.TarError, EOFError, OSError, lzma.LZMAError, zlib.error) as exc:
                if isinstance(exc, ArchiveError):
                    raise
                if isinstance(exc, OSError) and not isinstance(exc, gzip.BadGzipFile):
                    raise  # a real I/O error (disk, permissions) is not a "corrupt archive"
                raise ArchiveError("unsupported or corrupt archive (expected ZIP or TAR)") from exc
        if len(entries) > limits.max_files:
            raise ArchiveError(f"archive has {len(entries)} entries (limit {limits.max_files})")
        plan: list[tuple[_Entry, str]] = []
        seen: set[str] = set()
        seen_ci: set[str] = set()
        declared = 0
        for e in entries:
            dest = _clean_name(e.name, prefix)
            if dest is None:
                report.skipped.append((_printable(e.name), ".git internals are not imported"))
                continue
            if dest in seen:
                raise ArchiveError(f"duplicate entry: {e.name!r}")
            if dest.lower() in seen_ci:
                raise ArchiveError(f"case-insensitive name collision: {e.name!r}")
            seen.add(dest)
            seen_ci.add(dest.lower())
            if not e.is_dir:
                if e.size > limits.max_file_bytes:
                    raise ArchiveError(f"entry too large: {e.name!r}")
                if e.compressed > 0 and e.size > 1_000_000 and e.size / e.compressed > limits.max_ratio:
                    raise ArchiveError(f"suspicious compression ratio (possible zip bomb): {e.name!r}")
                declared += e.size
                if declared > limits.max_total_bytes:
                    raise ArchiveError("archive exceeds the total uncompressed size limit")
                if not overwrite and safefs.exists(root, dest):
                    report.skipped.append((_printable(e.name), "a file with this name is there already and was kept"))
                    continue
            plan.append((e, dest))
        # Directory/file conflicts within the plan (e.g. "a" file and "a/b").
        files = {d for e, d in plan if not e.is_dir}
        for _, d in plan:
            parts = d.split("/")
            for i in range(1, len(parts)):
                if "/".join(parts[:i]) in files:
                    raise ArchiveError(f"entry {d!r} conflicts with a file of the same name")
        # Everything is unpacked beside the archive first: what is damaged is found before the first file of the project is touched.
        with tempfile.TemporaryDirectory(prefix="unpacked-", dir=archive_path.parent) as beside:
            total = 0
            for i, (e, _) in enumerate(plan):
                if e.is_dir:
                    continue
                size = 0
                with _open_member(container, e) as fh, open(f"{beside}/{i}", "wb") as out:
                    while chunk := fh.read(1 << 16):
                        size, total = size + len(chunk), total + len(chunk)
                        if size > limits.max_file_bytes or total > limits.max_total_bytes:
                            raise ArchiveError("decompressed data exceeds limits (possible zip bomb)")
                        out.write(chunk)
            if isinstance(container, tarfile.TarFile) and container.fileobj is not None:
                while container.fileobj.read(1 << 20):  # the checksum of a compressed archive stands behind its last byte
                    pass
            _put_all(root, plan, Path(beside), overwrite, report)
        report.total_bytes = total
        return report
    except zipfile.BadZipFile as exc:
        raise ArchiveError("corrupt ZIP archive. Nothing was imported") from exc
    except (zlib.error, lzma.LZMAError, EOFError, tarfile.TarError, gzip.BadGzipFile) as exc:
        raise ArchiveError("the archive is damaged. Nothing was imported") from exc
    finally:
        data.close()


def _put_all(root: str, plan: list[tuple[_Entry, str]], beside: Path, overwrite: bool, report: ImportReport) -> None:
    """All or nothing: if one file cannot be put in its place, those that were there before come back, and the new ones go. Both are moved, not
    written again, so that a disk that is full by now does not stand in the way."""
    done: list[tuple[str, int | None]] = []  # path, number of what was there
    made: list[str] = []
    before = outcome.files_so_far()
    try:
        for i, (e, dest) in enumerate(plan):
            made += [d for d in [*safefs.missing_dirs(root, dest), *([dest] if e.is_dir and not safefs.exists(root, dest) else [])] if d not in made]
            if e.is_dir:
                safefs.mkdir(root, dest)
                report.dirs.append(dest)
                continue
            old, new = None, beside / str(i)
            os.chmod(new, 0o755 if e.mode & stat.S_IXUSR else 0o644)
            with new.open("rb") as fh:
                os.fsync(fh.fileno())
            if overwrite and safefs.exists(root, dest):
                safefs.keep(root, dest, beside / f"{i}.old", 1 << 40)
                old = i
            safefs.put(root, dest, new, overwrite=overwrite)
            done.append((dest, old))
            report.files.append(dest)
        safefs.sync_dirs(root, [*report.files, *(f"{d}/x" for d in report.dirs)])
    except BaseException as exc:
        left = []
        for dest, old in reversed(done):
            try:
                if old is None:
                    safefs.delete(root, dest)
                else:
                    safefs.put(root, dest, beside / f"{old}.old")
            except (OSError, PathError):
                left.append(dest)
        safefs.remove_empty(root, made)
        if left:
            log.error("an import could not be taken back completely: %s", ", ".join(left))
            failed = ArchiveError(f"the import failed ({type(exc).__name__}) and could not be taken back completely. These files are as in the archive:"
                                  f" {', '.join(left)[:400]}")
            failed.status = {"": 500, outcome.FULL: 507}.get(outcome.storage_trouble(exc), 503)
            failed.more = {"outcome": outcome.PARTIAL, "files": left}
            raise failed from exc
        outcome.undone(before)
        raise


class _open_member:
    def __init__(self, container: zipfile.ZipFile | tarfile.TarFile, e: _Entry) -> None:
        self.container = container
        self.e = e
        self.fh: io.BufferedIOBase | None = None

    def __enter__(self) -> io.BufferedIOBase:
        if isinstance(self.container, zipfile.ZipFile):
            self.fh = self.container.open(self.e.ref)  # type: ignore[arg-type]
        else:
            f = self.container.extractfile(self.e.ref)  # type: ignore[arg-type]
            if f is None:
                raise ArchiveError(f"cannot read entry {self.e.name!r}")
            self.fh = f  # type: ignore[assignment]
        assert self.fh is not None
        return self.fh

    def __exit__(self, *exc: object) -> None:
        if self.fh is not None:
            self.fh.close()


def export_zip(root: str, sub: str = "", *, include_git: bool = False, max_total_bytes: int = 1 << 31
               ) -> Iterator[bytes]:
    """Yield a ZIP archive of regular files under ``sub`` (symlinks/specials skipped)."""
    sub = safefs.normalize_rel(sub, allow_empty=True) if sub else ""

    class _Sink(io.RawIOBase):
        def __init__(self) -> None:
            self.buf = bytearray()
            self.pos = 0

        def writable(self) -> bool:
            return True

        def write(self, b: bytes) -> int:  # type: ignore[override]
            self.buf += b
            self.pos += len(b)
            return len(b)

        def tell(self) -> int:
            return self.pos

        def flush(self) -> None:
            pass

    sink = _Sink()
    total = 0
    skip = set() if include_git else {".git"}
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, typ, st in safefs.walk(root, sub, max_entries=200_000, skip_dirs=skip):
            if not include_git and (rel == ".git" or rel.startswith(".git/")):
                continue
            if typ != "file":
                continue
            total += st.st_size
            if total > max_total_bytes:
                raise ArchiveError("workspace too large to export")
            data = safefs.read_file(root, rel, max_bytes=max(st.st_size, 1) + 1)
            arc = rel[len(sub) + 1:] if sub else rel
            zi = zipfile.ZipInfo(arc)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = ((0o755 if st.st_mode & stat.S_IXUSR else 0o644) | stat.S_IFREG) << 16
            zf.writestr(zi, data)
            if sink.buf:
                yield bytes(sink.buf)
                sink.buf.clear()
    if sink.buf:
        yield bytes(sink.buf)
