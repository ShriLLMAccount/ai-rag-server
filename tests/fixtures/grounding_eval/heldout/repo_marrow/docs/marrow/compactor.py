"""Turns closed strands into ossicles and clears away what is no longer needed.

One run does three things under the splint: it sweeps up strands that an earlier run set aside, plans batches, and
writes one ossicle per batch. A strand is never deleted in the run that compacted it. It is renamed first, so a mistake
in the merge code can still be undone by hand.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from marrow.codec import compress
from marrow.errors import SplintHeld
from marrow.settings import CompactionSettings
from marrow.splint import Splint
from marrow.strand import CLOSED_SUFFIX, Frame, StrandReader, encode

log = logging.getLogger("marrow.compactor")

OSSICLE_SUFFIX = ".oss"
SPENT_SUFFIX = ".spent"

MAX_BATCH = 12  # strands merged into one ossicle
MIN_BATCH = 2  # a lone strand gains little from being repacked
TOMBSTONE_GRACE_DAYS = 19
SPENT_KEEP_HOURS = 6

DAY = 86_400


@dataclass(frozen=True)
class Batch:
    station: str
    strands: tuple[Path, ...]

    @property
    def size(self) -> int:
        return sum(p.stat().st_size for p in self.strands)


@dataclass
class CompactionReport:
    ossicles: list[Path] = field(default_factory=list)
    strands_spent: int = 0
    strands_swept: int = 0
    bytes_before: int = 0
    bytes_after: int = 0
    skipped_reason: str | None = None

    @property
    def saved(self) -> int:
        return self.bytes_before - self.bytes_after


def station_of(path: Path) -> str:
    """Station names may contain dashes, so split at the last one."""
    return path.stem.rpartition("-")[0]


def drop_buried(frames: Iterable[Frame], now: float) -> list[Frame]:
    """Apply tombstones.

    A tombstone younger than the grace period is kept together with the frame it hides, because a hub may still have to
    learn about it. After that both of them go.
    """
    frames = list(frames)
    expired: set[int] = set()
    for frame in frames:
        if frame.is_tombstone:
            target, since = frame.buried()
            if now - since > TOMBSTONE_GRACE_DAYS * DAY:
                expired.update((target, frame.seq))
    return [f for f in frames if f.seq not in expired]


class Compactor:
    def __init__(
        self,
        root: Path,
        cfg: CompactionSettings,
        splint: Splint,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = root
        self.cfg = cfg
        self.splint = splint
        self._clock = clock

    # -- deciding --------------------------------------------------------------------------------------------------

    def closed_strands(self) -> list[Path]:
        return sorted(self.root.glob(f"*{CLOSED_SUFFIX}"))

    def due(self) -> bool:
        """Cheap check the daemon makes once a minute."""
        closed = self.closed_strands()
        if len(closed) > self.cfg.max_strands:
            return True
        loose = sum(p.stat().st_size for p in closed)
        packed = sum(p.stat().st_size for p in self.root.glob(f"*{OSSICLE_SUFFIX}"))
        return loose > self.cfg.trigger_ratio * packed

    def plan(self) -> list[Batch]:
        """Group closed strands that are old enough by station, oldest first."""
        cutoff = self._clock() - self.cfg.min_age_minutes * 60
        by_station: dict[str, list[Path]] = defaultdict(list)
        for path in self.closed_strands():
            if path.stat().st_mtime <= cutoff:
                by_station[station_of(path)].append(path)
        batches = []
        for station, paths in sorted(by_station.items()):
            for i in range(0, len(paths), MAX_BATCH):
                chunk = tuple(paths[i : i + MAX_BATCH])
                if len(chunk) >= MIN_BATCH:
                    batches.append(Batch(station, chunk))
        return batches

    # -- doing -----------------------------------------------------------------------------------------------------

    def run(self, *, dry_run: bool = False) -> CompactionReport:
        """Run once and say what happened.

        If another process is at work already, nothing is touched and the report comes back with
        skipped_reason = "splint-held". The daemon tries again a minute later.
        """
        report = CompactionReport()
        if dry_run:
            for batch in self.plan():
                log.info("would merge %d strands of %s", len(batch.strands), batch.station)
                report.bytes_before += batch.size
            report.skipped_reason = "dry-run"
            return report
        try:
            with self.splint:
                report.strands_swept = self.sweep()
                for batch in self.plan():
                    self._merge(batch, report)
        except SplintHeld as exc:
            log.info("not compacting: %s", exc)
            report.skipped_reason = "splint-held"
        return report

    def sweep(self) -> int:
        """Delete strands that were set aside more than SPENT_KEEP_HOURS ago."""
        limit = self._clock() - SPENT_KEEP_HOURS * 3600
        gone = 0
        for path in self.root.glob(f"*{SPENT_SUFFIX}"):
            if path.stat().st_ctime <= limit:
                path.unlink()
                gone += 1
        return gone

    def _merge(self, batch: Batch, report: CompactionReport) -> None:
        frames: list[Frame] = []
        for path in batch.strands:
            damaged = StrandReader(path).verify()
            if damaged:
                log.warning("%s: leaving out %d damaged frames", path.name, len(damaged))
            frames.extend(StrandReader(path))
        kept = drop_buried(frames, self._clock())
        size_before = batch.size
        target = self._write_ossicle(batch, kept)
        for path in batch.strands:
            path.rename(path.with_suffix(SPENT_SUFFIX))
        report.ossicles.append(target)
        report.strands_spent += len(batch.strands)
        report.bytes_before += size_before
        report.bytes_after += target.stat().st_size

    def _write_ossicle(self, batch: Batch, frames: list[Frame]) -> Path:
        """Compressed frames, then a one-line JSON manifest, then its length as four bytes."""
        body = compress(b"".join(encode(f) for f in frames), codec=self.cfg.codec)
        manifest = {
            "station": batch.station,
            "first": frames[0].seq if frames else None,
            "last": frames[-1].seq if frames else None,
            "frames": len(frames),
            "codec": self.cfg.codec,
            "digest": hashlib.blake2b(body, digest_size=20).hexdigest(),
        }
        line = json.dumps(manifest, separators=(",", ":")).encode()
        target = self.root / (batch.strands[0].stem + OSSICLE_SUFFIX)
        tmp = target.with_suffix(".tmp")
        with open(tmp, "wb") as fh:
            fh.write(body)
            fh.write(line)
            fh.write(len(line).to_bytes(4, "big"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        return target
