"""Checks for marrow.compactor. They use real files in a temporary directory and a clock that can be moved."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from marrow.compactor import DAY, SPENT_SUFFIX, Compactor, drop_buried
from marrow.settings import CompactionSettings, StrandSettings
from marrow.splint import Splint
from marrow.strand import FLAG_TOMBSTONE, TOMBSTONE_BODY, Frame, StrandWriter


class Clock:
    def __init__(self, now: float = 1_760_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def compactor(tmp_path: Path, clock: Clock) -> Compactor:
    return Compactor(tmp_path, CompactionSettings(codec="none"), Splint(tmp_path, owner="checks", clock=clock), clock)


def write_strands(root: Path, clock: Clock, count: int, *, station: str = "low-saddle", age_min: float = 60) -> None:
    writer = StrandWriter(root, station, StrandSettings())
    for _ in range(count):
        writer.append(b"reading")
        path = writer.roll()
        assert path is not None
        stamp = clock.now - age_min * 60
        os.utime(path, (stamp, stamp))


def tombstone(seq: int, target: int, when: float) -> Frame:
    return Frame(seq, TOMBSTONE_BODY.pack(target, when), FLAG_TOMBSTONE)


def test_fresh_strands_have_to_wait(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 4, age_min=10)
    assert compactor.plan() == []


def test_file_in_progress_is_not_in_the_plan(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 3)
    writer = StrandWriter(tmp_path, "low-saddle", StrandSettings(), next_seq=900)
    writer.append(b"still being written")
    planned = [p.name for batch in compactor.plan() for p in batch.strands]
    assert len(planned) == 3
    assert not any("900" in name for name in planned)


def test_long_backlog_is_split(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 27)
    assert [len(b.strands) for b in compactor.plan()] == [12, 12, 3]


def test_lone_strand_is_left_alone(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 1)
    assert compactor.plan() == []


def test_stations_are_not_mixed(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 2, station="low-saddle")
    write_strands(tmp_path, clock, 2, station="tarn-edge")
    assert [b.station for b in compactor.plan()] == ["low-saddle", "tarn-edge"]


def test_sources_are_renamed_then_swept(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 2)
    report = compactor.run()
    assert report.strands_spent == 2
    assert len(list(tmp_path.glob(f"*{SPENT_SUFFIX}"))) == 2


def test_steps_aside_for_another_process(tmp_path: Path, clock: Clock, compactor: Compactor) -> None:
    write_strands(tmp_path, clock, 2)
    Splint(tmp_path, owner="somebody-else", clock=clock).acquire()
    report = compactor.run()
    assert report.skipped_reason == "splint-held"
    assert report.ossicles == []


@pytest.mark.parametrize(("age_days", "left"), [(1, 3), (18, 3), (20, 1)])
def test_grace_period_of_tombstones(clock: Clock, age_days: int, left: int) -> None:
    frames = [Frame(1, b"a"), Frame(2, b"b"), tombstone(3, 1, clock.now - age_days * DAY)]
    assert len(drop_buried(frames, clock.now)) == left
