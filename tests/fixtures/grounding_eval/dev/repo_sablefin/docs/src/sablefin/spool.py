"""The spool: readings on disk until the shore station has them.

Layout of the directory::

    000000000000.sbf      sealed segment, named after the sequence number of its first record
    000000004096.open     the segment being written
    cursor                sequence number of the next record to send
    .spool.lock           held for as long as the process lives
    quarantine/           segments that could not be read
"""

from __future__ import annotations

import fcntl
import os
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path

from .errors import SegmentCorrupt, SpoolFull, SpoolLocked
from .settings import SpoolSettings

MAGIC = b"SBF2"
_HEADER = struct.Struct(">4sQ")  # magic, first sequence number
_RECORD = struct.Struct(">II")  # payload length, CRC-32 of the payload

LOCK_NAME = ".spool.lock"
QUARANTINE_DIR = "quarantine"


class Spool:
    def __init__(self, settings: SpoolSettings) -> None:
        self.settings = settings
        self.root = Path(settings.directory)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = self._take_lock()
        self._open_path, self._next_seq = self._recover()
        self._file = self._open_path.open("ab")
        self._unsynced = 0
        cursor = self.root / "cursor"
        self._cursor = int(cursor.read_text()) if cursor.exists() else 0

    def _take_lock(self) -> int:
        fd = os.open(self.root / LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o640)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise SpoolLocked(f"{self.root} is in use by another process") from exc
        return fd

    # -- writing -----------------------------------------------------------

    def append(self, reading: bytes) -> int:
        """Store one reading and return its sequence number. Never waits for the relay."""
        if not reading:
            raise ValueError("empty reading")
        record = _RECORD.pack(len(reading), zlib.crc32(reading)) + reading
        if self._file.tell() + len(record) > self.settings.segment_max_bytes:
            self.seal()
        self._file.write(record)
        self._unsynced += 1
        if self._unsynced >= self.settings.fsync_every:
            self._sync()
        seq, self._next_seq = self._next_seq, self._next_seq + 1
        return seq

    def seal(self) -> Path:
        """Close the open segment, give it its final name and start a new one."""
        self._sync()
        self._file.close()
        sealed = self._open_path.with_suffix(".sbf")
        self._open_path.rename(sealed)
        self._make_room()
        self._open_path = self._new_segment(self._next_seq)
        self._file = self._open_path.open("ab")
        return sealed

    def _make_room(self) -> None:
        sealed = self.sealed_segments()
        while len(sealed) >= self.settings.max_segments:
            if self.settings.on_full == "reject":
                raise SpoolFull(f"{len(sealed)} segments are waiting")
            sealed.pop(0).unlink()

    def _sync(self) -> None:
        self._file.flush()
        os.fsync(self._file.fileno())
        self._unsynced = 0

    def _new_segment(self, first_seq: int) -> Path:
        path = self.root / f"{first_seq:012d}.open"
        path.write_bytes(_HEADER.pack(MAGIC, first_seq))
        return path

    # -- reading -----------------------------------------------------------

    def sealed_segments(self) -> list[Path]:
        return sorted(self.root.glob("*.sbf"))

    def read_batch(self, limit: int) -> list[bytes]:
        """Return up to ``limit`` readings from the oldest sealed segment that still has some."""
        for path in self.sealed_segments():
            try:
                waiting = [body for seq, body in self._records(path) if seq >= self._cursor]
            except SegmentCorrupt:
                self._quarantine(path)
                continue
            if waiting:
                return waiting[:limit]
        return []

    def commit(self, count: int) -> None:
        """Mark ``count`` readings as acknowledged and delete the segments that are finished."""
        self._cursor += count
        (self.root / "cursor").write_text(str(self._cursor))
        sealed = self.sealed_segments()
        for path, following in zip(sealed, sealed[1:], strict=False):
            if int(following.stem) <= self._cursor:
                path.unlink()

    def _records(self, path: Path) -> Iterator[tuple[int, bytes]]:
        data = path.read_bytes()
        magic, seq = _HEADER.unpack_from(data)
        if magic != MAGIC:
            raise SegmentCorrupt(f"{path.name}: not a format 2 segment")
        pos = _HEADER.size
        while pos < len(data):
            length, crc = _RECORD.unpack_from(data, pos)
            payload = data[pos + _RECORD.size : pos + _RECORD.size + length]
            if zlib.crc32(payload) != crc:
                raise SegmentCorrupt(f"{path.name}: checksum mismatch at byte {pos}")
            yield seq, payload
            seq += 1
            pos += _RECORD.size + length

    def _quarantine(self, path: Path) -> None:
        target = self.root / QUARANTINE_DIR
        target.mkdir(exist_ok=True)
        path.rename(target / (path.name + ".bad"))

    def _recover(self) -> tuple[Path, int]:
        """Continue the open segment left by the previous run, or start the first one."""
        for path in self.root.glob("*.open"):
            first = int(path.stem)
            return path, first + sum(1 for _ in self._records(path))
        return self._new_segment(0), 0

    def close(self) -> None:
        self._sync()
        self._file.close()
        os.close(self._lock)
