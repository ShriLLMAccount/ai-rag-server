"""RC10D.2B, section 9: a backup holds everything that the installation knows, readable. Who can read the copies, and what of them stays behind.

EVIDENCE LEVEL: real processes, files and signals on this machine; invented data; Docker is the stand-in of test_rc7_airagctl.py."""

from __future__ import annotations

import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from airag.ops import backup, datadir
from airag.ops.backup import create_backup, import_backup, verify_backup
from conftest import make_settings
from integration.test_rc7_airagctl import Machine, ctl  # noqa: F401 - a fixture
from integration.test_rc7_data_safety import airag, env_for
from rc10d2b_tools import damage_upload, world

ROOT = Path(__file__).resolve().parents[2]


def copies(data: Path) -> list[str]:
    """Unpacked or unfinished copies, wherever they may lie."""
    return sorted(str(p.relative_to(data)) for pattern in ("tmp/*", "backups/.*", "backups/*.partial", ".restore-*", ".upgrade-*", ".airag-*") for p in data.glob(pattern)
                  if not p.name.startswith(".restore-journal"))


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    world(tmp_path / "data")
    return tmp_path / "data"


def test_every_copy_is_only_for_the_user_of_the_application(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Looked at while it is there, with a umask that would allow more."""
    s, seen = make_settings(tmp_path, data_dir=data), {}
    integrity = backup._integrity

    def look(db_file: Path) -> str:
        for p in (db_file, *db_file.parents):
            if p == data:
                break
            seen[str(p.relative_to(data)) if p.is_relative_to(data) else p.name] = mode(p)
        return integrity(db_file)

    monkeypatch.setattr(backup, "_integrity", look)
    was = os.umask(0o002)
    try:
        for p in (data / "backups", data / "tmp"):
            if p.is_dir():
                for x in p.iterdir():
                    x.unlink()
                p.rmdir()
        made = create_backup(s)
        verify_backup(made, scratch=s.tmp_dir)
        backup.trial_restore(s, made)
        backup.restore_backup(made, data, force=True)
    finally:
        os.umask(was)
    private = {k: v for k, v in seen.items() if "verify" in k or "restore" in k or "airag-backup" in k}
    assert len(private) >= 4 and all(not v & 0o077 or any(not seen[up] & 0o077 for up in seen if k.startswith(f"{up}/")) for k, v in private.items()), private
    assert mode(made) == 0o600 and mode(made.parent) == 0o700
    aside = next(data.glob("pre-restore-*"))
    assert mode(aside) == 0o700 and copies(data) == []


@pytest.mark.parametrize("what", ["create", "verify", "trial"])
def test_nothing_stays_after_a_failure(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str) -> None:
    s = make_settings(tmp_path, data_dir=data)
    made = create_backup(s)
    there = sorted(p.name for p in (data / "backups").iterdir())
    monkeypatch.setattr(backup, "_integrity", lambda p: "row 1 missing from index")
    with pytest.raises(backup.BackupError):
        create_backup(s) if what == "create" else verify_backup(made, scratch=s.tmp_dir) if what == "verify" else backup.trial_restore(s, made)
    assert copies(data) == [] and sorted(p.name for p in (data / "backups").iterdir()) == there


SLOW = """
import sys, time
from pathlib import Path
from airag.ops import backup
flag = Path(sys.argv.pop())
was = backup._integrity
def slow(p):
    flag.write_text(str(p))   # the copy is there
    time.sleep(60)
    return was(p)
backup._integrity = slow
from airag.cli import main
sys.exit(main(sys.argv[1:]))
"""


def as_usual() -> None:
    for n in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(n, signal.SIG_DFL)


def stopped(data: Path, tmp_path: Path, number: int, *args: str) -> tuple[int, list[str]]:
    """The command is ended by a signal at the moment when an unpacked database lies on the disk."""
    flag = tmp_path / f"there-{number}-{args[1]}"
    p = subprocess.Popen([sys.executable, "-c", SLOW, *args, str(flag)], env=env_for(data), cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=as_usual)  # tests that run in the background have inherited that Ctrl-C is ignored
    until = time.monotonic() + 30
    while not (flag.exists() and flag.read_text()):
        assert p.poll() is None and time.monotonic() < until, "it did not come so far"
        time.sleep(0.02)
    there = copies(data)
    assert there, "there was something to remove"
    p.send_signal(number)
    return p.wait(timeout=30), there


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
@pytest.mark.parametrize("what", ["create", "verify"])
def test_defect_a_stopped_command_leaves_no_copy(data: Path, tmp_path: Path, number: int, what: str) -> None:
    """``docker stop`` and a closed terminal are not Ctrl-C: until RC10D.2B they left the unpacked database behind."""
    args = ["backup", "create"] if what == "create" else ["backup", "verify", create_backup(make_settings(tmp_path, data_dir=data)).name]
    code, _ = stopped(data, tmp_path, number, *args)
    assert code != 0 and copies(data) == []


def test_defect_what_a_killed_check_left_is_removed_at_the_next_start_and_not_a_day_later(data: Path, tmp_path: Path) -> None:
    name = create_backup(make_settings(tmp_path, data_dir=data)).name
    code, there = stopped(data, tmp_path, signal.SIGKILL, "backup", "verify", name)
    assert code == -signal.SIGKILL and copies(data) == there
    old = time.time() - 120
    os.utime(data / there[0], (old, old))
    assert datadir.remove_leftovers(data)["removed"] == 1 and copies(data) == []


def test_a_check_that_is_still_at_work_is_left_alone(data: Path) -> None:
    (data / "tmp").mkdir(exist_ok=True)
    with datadir.scratch(data / "tmp") as d:
        os.utime(d, (1, 1))
        assert datadir.leftovers(data) == []
    of_an_older_version = data / "tmp" / ".airag-verify-abc"
    of_an_older_version.mkdir()
    assert datadir.leftovers(data) == [], "nobody can say whether it is at work"
    os.utime(of_an_older_version, (1, 1))
    assert datadir.leftovers(data) == [of_an_older_version]


def test_an_import_that_breaks_off_leaves_nothing(data: Path, tmp_path: Path) -> None:
    s = make_settings(tmp_path, data_dir=data)
    raw = create_backup(s, tmp_path / "x.tar.gz").read_bytes()

    class Broken:
        def __init__(self) -> None:
            self.parts: list[Any] = [raw[:1000]]

        def read(self, n: int) -> bytes:
            if not self.parts:
                raise OSError(5, "Input/output error")
            return bytes(self.parts.pop())

    with pytest.raises(backup.BackupError):
        import_backup(s, Broken(), "theirs.tar.gz")
    assert copies(data) == [] and not (data / "backups" / "theirs.tar.gz").exists()
    (data / "backups" / "theirs.tar.gz.partial").write_bytes(raw[:1000])  # one that was killed
    datadir.remove_leftovers(data)
    assert copies(data) == []


# -- out of the machine, and into it --------------------------------------------------------------------------------------------------
NAME = "airag-backup-20260101T000000Z.tar.gz"


def test_defect_an_export_that_is_interrupted_leaves_no_part_in_the_clear(ctl: Machine, tmp_path: Path) -> None:  # noqa: F811
    ctl.ready(tmp_path)
    slow = (ctl.bin / "docker").read_text().replace('*"exec cat"*) printf archive ;;', '*"exec cat"*) printf archive; : >"$STATE/begun"; sleep 30 ;;')
    (ctl.bin / "docker").write_text(slow)
    out = tmp_path / "disk"
    out.mkdir()
    p = subprocess.Popen([str(ctl.dir / "airagctl"), "export-backup", NAME, str(out / "x.tar.gz")], env=ctl.env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until = time.monotonic() + 30
    while not (ctl.state / "begun").exists():
        assert p.poll() is None and time.monotonic() < until
        time.sleep(0.02)
    assert [x.name for x in out.iterdir()] == ["x.tar.gz.part"] and mode(out / "x.tar.gz.part") == 0o600
    os.killpg(p.pid, signal.SIGTERM)
    assert p.wait(timeout=30) != 0 and list(out.iterdir()) == []


def test_defect_a_backup_can_go_into_a_program_that_encrypts_and_come_back_without_touching_the_disk(ctl: Machine, tmp_path: Path) -> None:  # noqa: F811
    ctl.ready(tmp_path)
    r = ctl("export-backup", NAME, "-", cwd=tmp_path)
    assert (r.returncode, r.stdout) == (0, "archive") and "sha256" in r.stderr, r.stderr
    before = set(tmp_path.rglob("*"))
    r = ctl("import-backup", "-", stdin="archive", cwd=tmp_path)
    assert r.returncode == 0 and "imported-" in r.stdout and (ctl.state / "imported").read_text() == "archive", r.stderr
    assert {p.name for p in set(tmp_path.rglob("*")) - before} <= {"imported"}


@pytest.mark.parametrize("to", ["-", "x.tar.gz"])
def test_defect_a_damaged_backup_does_not_leave_the_machine(ctl: Machine, tmp_path: Path, to: str) -> None:  # noqa: F811
    """What was found at an earlier check is not asked: it is read before it is copied, and nothing of it is written if it is damaged."""
    ctl.ready(tmp_path)
    docker = ctl.bin / "docker"
    docker.write_text(docker.read_text().replace('*"exec cat"*) printf archive ;;', '*"exec cat"*) printf archive ;;\n    *"backup verify /data/backups/"*) echo "checksum mismatch" >&2; exit 1 ;;'))
    out = tmp_path / "disk"
    out.mkdir()
    r = ctl("export-backup", NAME, to, cwd=out)
    assert r.returncode != 0 and r.stdout == "" and "checksum mismatch" in r.stderr and list(out.iterdir()) == [], r.stdout + r.stderr


def test_what_damage_looks_like_names_no_content(data: Path, tmp_path: Path) -> None:
    damage_upload(data)
    r = airag(data, "backup", "create")
    assert "synthetic upload" not in r.stdout + r.stderr and "notes.txt" not in r.stdout + r.stderr, r.stderr
