"""Append-only strand files: what a station writes to and what everything else reads.

A strand is a run of frames and nothing else, there is no file header. Each frame is a fixed-size header followed by
the payload:

    magic (4) | flags (1) | payload length (4) | sequence (8) | checksum (4) | payload

All integers are big-endian. The checksum is a CRC-32 of the payload only; a damaged header shows up as a wrong magic
or an impossible length instead.

Durability: every append is followed by an fsync, so after a power cut at most the frame that was being written is
missing.
"""

from __future__ import annotations

import io
import os
import struct
import time
import zlib
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from marrow.errors import FrameTooLarge, StrandCorrupt
from marrow.settings import StrandSettings

MAGIC = b"MRW3"
HEADER = struct.Struct(">4sBIQI")
MAX_PAYLOAD = 768 * 1024

FLAG_TOMBSTONE = 0x02  # payload names the frame to hide, see TOMBSTONE_BODY
FLAG_DRIFT = 0x08  # recorded while the station clock was off by more than strand.drift_limit_s

# Sequence number of the buried frame, and when it was buried (seconds since the epoch).
TOMBSTONE_BODY = struct.Struct(">Qd")

OPEN_SUFFIX = ".open"
CLOSED_SUFFIX = ".mrw"


@dataclass(frozen=True, slots=True)
class Frame:
    seq: int
    payload: bytes
    flags: int = 0

    @property
    def is_tombstone(self) -> bool:
        return bool(self.flags & FLAG_TOMBSTONE)

    @property
    def size_on_disk(self) -> int:
        return HEADER.size + len(self.payload)

    def buried(self) -> tuple[int, float]:
        """For a tombstone: which frame it hides, and since when."""
        if not self.is_tombstone:
            raise ValueError(f"frame {self.seq} is not a tombstone")
        seq, when = TOMBSTONE_BODY.unpack(self.payload)
        return seq, when


def strand_name(station: str, first_seq: int, *, closed: bool = True) -> str:
    """File name of a strand. The sequence number is padded so that names sort in the order of writing."""
    return f"{station}-{first_seq:012d}{CLOSED_SUFFIX if closed else OPEN_SUFFIX}"


def encode(frame: Frame) -> bytes:
    head = HEADER.pack(MAGIC, frame.flags, len(frame.payload), frame.seq, zlib.crc32(frame.payload))
    return head + frame.payload


class StrandWriter:
    """Appends frames for one station and rolls over to a new strand when the current one is full.

    Not safe to share between threads. The daemon funnels all appends through one worker instead of locking here.
    """

    def __init__(self, root: Path, station: str, cfg: StrandSettings, next_seq: int = 1) -> None:
        self.root = root
        self.station = station
        self.next_seq = next_seq
        self._roll_bytes = cfg.roll_mib * 1024 * 1024
        self._sync_every = max(1, cfg.sync_every)
        self._unsynced = 0
        self._size = 0
        self._path: Path | None = None
        self._file: io.BufferedWriter | None = None

    def append(self, payload: bytes, *, flags: int = 0) -> int:
        """Write one frame and return its sequence number."""
        if len(payload) > MAX_PAYLOAD:
            raise FrameTooLarge(len(payload), MAX_PAYLOAD)
        frame = Frame(self.next_seq, payload, flags)
        if self._file is not None and self._size + frame.size_on_disk > self._roll_bytes:
            self.roll()
        if self._file is None:
            self._open()
        assert self._file is not None
        self._file.write(encode(frame))
        self._size += frame.size_on_disk
        self._unsynced += 1
        if self._unsynced >= self._sync_every:
            self.sync()
        self.next_seq += 1
        return frame.seq

    def bury(self, seq: int) -> int:
        """Append a tombstone for an earlier frame."""
        if seq >= self.next_seq:
            raise ValueError(f"frame {seq} has not been written yet")
        return self.append(TOMBSTONE_BODY.pack(seq, time.time()), flags=FLAG_TOMBSTONE)

    def sync(self) -> None:
        """Push buffered frames through to the disk."""
        if self._file is None:
            return
        self._file.flush()
        os.fsync(self._file.fileno())
        self._unsynced = 0

    def roll(self) -> Path | None:
        """Close the current strand, give it its final name and return the path. The next append opens a new one."""
        if self._file is None or self._path is None:
            return None
        self.sync()
        self._file.close()
        final = self._path.with_suffix(CLOSED_SUFFIX)
        self._path.rename(final)
        self._file, self._path, self._size = None, None, 0
        return final

    close = roll

    def _open(self) -> None:
        self._path = self.root / strand_name(self.station, self.next_seq, closed=False)
        self._file = open(self._path, "xb")  # closed in roll()
        self._size = 0


class StrandReader:
    """Reads a strand, open or closed. Iterating yields every intact frame, tombstones included."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __iter__(self) -> Iterator[Frame]:
        for frame, intact in self._scan():
            if intact:
                yield frame

    def verify(self) -> list[int]:
        """Check every payload against its checksum and return the sequence numbers that do not match.

        An empty list means the strand is sound. Only a broken structure raises (StrandCorrupt); a damaged payload is
        an everyday event on worn-out cards and no reason to stop.
        """
        return [frame.seq for frame, intact in self._scan() if not intact]

    def tail(self, count: int = 25) -> list[Frame]:
        """The last `count` frames that are neither buried nor tombstones."""
        frames = list(self)
        hidden = {f.buried()[0] for f in frames if f.is_tombstone}
        last: deque[Frame] = deque(maxlen=count)
        last.extend(f for f in frames if not f.is_tombstone and f.seq not in hidden)
        return list(last)

    def _scan(self) -> Iterator[tuple[Frame, bool]]:
        with open(self.path, "rb") as fh:
            offset = 0
            while head := fh.read(HEADER.size):
                if len(head) < HEADER.size:
                    if self.path.suffix == OPEN_SUFFIX:
                        return  # a write in progress
                    raise StrandCorrupt(str(self.path), offset, "header cut short")
                magic, flags, length, seq, crc = HEADER.unpack(head)
                if magic != MAGIC:
                    raise StrandCorrupt(str(self.path), offset, f"unexpected magic {magic!r}")
                payload = fh.read(length)
                if len(payload) < length:
                    if self.path.suffix == OPEN_SUFFIX:
                        return
                    raise StrandCorrupt(str(self.path), offset, "payload runs past the end of the file")
                yield Frame(seq, payload, flags), zlib.crc32(payload) == crc
                offset += HEADER.size + length
