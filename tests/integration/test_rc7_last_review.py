"""Defects that the seventh review of 0.1.0rc7 found (docs/rc7/WORK_LOG.md). What concerns airagctl is in test_rc7_airagctl.py.
The tests fail on the version that was reviewed."""

from __future__ import annotations

import gzip
import io
import re
import shutil
import tarfile
from collections import namedtuple
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from test_rc7_data_safety import airag, fill

from airag.config import unknown_variables
from airag.ops import backup, checks, datadir, upgrade
from airag.ops.backup import BackupError, create_backup
from conftest import make_settings

ROOT = Path(__file__).resolve().parents[2]


def several(tmp_path: Path, n: int) -> Any:
    fill(tmp_path / "data")
    s = make_settings(tmp_path, data_dir=tmp_path / "data")
    first = create_backup(s)
    for i in range(1, n):
        shutil.copy(first, s.backups_dir / f"airag-backup-2099010{i}T000000Z.tar.gz")
    return s


def full_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage(10**9, 10**9, 0))


def test_old_backups_can_be_deleted_when_the_disk_is_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = several(tmp_path, 4)
    full_disk(monkeypatch)
    assert len(backup.prune_backups(s, 2)["deleted"]) == 2 and len(backup.list_backups(s.backups_dir)) == 2


def _without_the_count_of_missing_files(archive: Path) -> None:
    """As an older version made it."""
    old = archive.read_bytes()
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(old))) as src, tarfile.open(fileobj=out, mode="w") as dst:
        for m in src:
            data = src.extractfile(m).read()  # type: ignore[union-attr]
            if m.name == "manifest.json":
                data = re.sub(rb',\s*"missing": \d+|"missing": \d+,\s*', b"", data)
                assert b'"missing"' not in data
                m.size = len(data)
            dst.addfile(m, io.BytesIO(data))
    archive.write_bytes(gzip.compress(out.getvalue()))


def test_no_space_for_a_check_does_not_mean_that_a_backup_is_damaged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = several(tmp_path, 3)
    newest = s.backups_dir / backup.list_backups(s.backups_dir)[0]["name"]
    _without_the_count_of_missing_files(newest)
    with monkeypatch.context() as m:
        full_disk(m)
        with pytest.raises(BackupError, match=f"(?s){newest.name}.*free space"):
            backup.prune_backups(s, 1)
    assert len(backup.list_backups(s.backups_dir)) == 3
    assert not any("did not pass" in c["message"] for c in checks.preflight(s))
    assert len(backup.prune_backups(s, 1)["deleted"]) == 2


def test_prune_names_a_damaged_backup_and_remembers_it(tmp_path: Path) -> None:
    s = several(tmp_path, 3)
    newest = s.backups_dir / backup.list_backups(s.backups_dir)[0]["name"]
    raw = bytearray(newest.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    newest.write_bytes(raw)
    r = airag(s.data_dir, "backup", "prune", "--keep", "1")
    assert r.returncode == 1 and newest.name in r.stderr and "damaged" in r.stderr and "new backup" in r.stderr, r.stderr
    assert len(backup.list_backups(s.backups_dir)) == 3, "an older one may be the only good one"
    assert any(c["name"] == "backup" and c["status"] == "warn" and newest.name in c["message"] for c in checks.preflight(s))


def test_a_failed_prune_does_not_stop_the_daily_backup() -> None:
    lines = [x for x in (ROOT / "deploy/systemd/airag-backup.service").read_text().splitlines() if "ExecStart=" in x]
    assert len(lines) == 4
    for x in lines:  # "-": systemd goes on with the next line when this one fails
        assert ("ExecStart=-" in x) == ("prune" in x), x


def test_the_clean_up_leaves_the_copy_of_a_rehearsal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fill(tmp_path / "data")
    s = make_settings(tmp_path, data_dir=tmp_path / "data")
    monkeypatch.setattr(upgrade, "inspect", lambda _: {"state": "pending", "schema": 6, "newest": 7})
    seen = []

    def migrated(copy: Path) -> list[int]:
        with suppress(datadir.InUse), datadir.operation(s.data_dir, "clean-up"):  # as the server does it every hour
            datadir.remove_leftovers(s.data_dir, set())
        seen.append(copy.exists())
        return [7]

    monkeypatch.setattr(upgrade, "_migrated", migrated)
    assert upgrade.rehearse(s)["would_apply"] == [7] and seen == [True]


def test_every_setting_of_the_example_is_known() -> None:
    names = re.findall(r"^#? ?(AIRAG_[A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), re.M)
    assert "AIRAG_BUILD_CA" in names and unknown_variables(dict.fromkeys(names, "x")) == []
