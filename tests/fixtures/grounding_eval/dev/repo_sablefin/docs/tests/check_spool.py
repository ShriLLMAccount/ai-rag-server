"""Behaviour of the spool on a temporary directory. No network, no clock."""

from __future__ import annotations

import pytest
from sablefin.errors import SpoolFull, SpoolLocked
from sablefin.settings import SpoolSettings
from sablefin.spool import QUARANTINE_DIR, Spool


def make(tmp_path, **changes):
    values = {"directory": str(tmp_path), "segment_max_bytes": 256, "max_segments": 4, **changes}
    return Spool(SpoolSettings(**values))


def fill(spool, segments):
    for n in range(segments):
        spool.append(b"reading %03d" % n)
        spool.seal()


def test_sequence_numbers_are_consecutive(tmp_path):
    spool = make(tmp_path)
    assert [spool.append(b"a"), spool.append(b"b"), spool.append(b"c")] == [0, 1, 2]


def test_segment_is_named_after_its_first_record(tmp_path):
    spool = make(tmp_path)
    spool.append(b"a")
    assert spool.seal().name == "000000000000.sbf"


def test_oldest_goes_first_when_space_runs_out(tmp_path):
    spool = make(tmp_path)
    fill(spool, 6)
    names = [p.name for p in spool.sealed_segments()]
    assert "000000000000.sbf" not in names
    assert names[-1] == "000000000005.sbf"


def test_reject_mode_raises_and_keeps_everything(tmp_path):
    spool = make(tmp_path, on_full="reject")
    with pytest.raises(SpoolFull):
        fill(spool, 6)
    assert spool.sealed_segments()[0].name == "000000000000.sbf"


def test_flipped_bit_moves_segment_aside(tmp_path):
    spool = make(tmp_path)
    fill(spool, 2)
    victim = spool.sealed_segments()[0]
    raw = bytearray(victim.read_bytes())
    raw[-1] ^= 0x01
    victim.write_bytes(bytes(raw))
    assert spool.read_batch(10) == [b"reading 001"]
    assert (tmp_path / QUARANTINE_DIR / "000000000000.sbf.bad").exists()


def test_second_process_is_turned_away(tmp_path):
    first = make(tmp_path)
    with pytest.raises(SpoolLocked):
        make(tmp_path)
    first.close()


def test_restart_continues_numbering(tmp_path):
    spool = make(tmp_path)
    spool.append(b"a")
    spool.append(b"b")
    spool.close()
    assert make(tmp_path).append(b"c") == 2
