"""The backup to return to after an upgrade, and the version that data belongs to (RC10D.2B, CODEX-09 and CLAUDE-077).

Every test whose name begins with ``test_defect_`` fails on RC10D.2A."""

from __future__ import annotations

import errno
import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from airag.ops import backup, datadir, upgrade
from airag.ops.backup import BackupError, create_backup, restore_backup, undo_restore, verify_backup
from conftest import make_settings
from integration.test_rc7_data_safety import Server, airag, fill, one
from integration.test_rc7_upgrade import NEWEST, broken_migration, contents, old, schema  # noqa: F401 - fixtures
from rc10d2b_tools import damage_upload, db, newer, repack, snapshot

BROKEN = "CREATE TABLE next(a);\nINSERT INTO nowhere VALUES (1);\n"


def points(data: Path) -> list[str]:
    return sorted(p.name for p in (data / "backups").glob("airag-before-upgrade-*.tar.gz"))


def leads_back(data: Path, tmp_path: Path, name: str, was: str) -> None:
    """The only proof: what comes out of it is the data of before the upgrade."""
    target = tmp_path / f"proof-{name}"
    restore_backup(data / "backups" / name, target)
    assert schema(target) == 6
    con, ref = sqlite3.connect(target / "airag.db"), json.loads(was)
    try:
        for table, n in ref.items():
            assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n, table  # noqa: S608
    finally:
        con.close()


def counts(data: Path) -> str:
    return json.dumps({t: one(data, f"SELECT COUNT(*) FROM {t}") for t in ("users", "projects", "conversations", "messages", "files")})  # noqa: S608


def truncated(p: Path) -> None:
    p.write_bytes(p.read_bytes()[: p.stat().st_size // 2])


def empty(p: Path) -> None:
    p.write_bytes(b"")


def same_size(p: Path) -> None:
    """With the time of before as well: nothing but the content tells."""
    st, raw = p.stat(), bytearray(p.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    p.write_bytes(raw)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


def no_manifest(p: Path) -> None:
    import gzip
    import tarfile

    with tarfile.open(p) as tar:
        members = [(m, tar.extractfile(m).read()) for m in tar if m.name != "manifest.json"]  # type: ignore[union-attr]
    import io

    with gzip.open(p, "wb") as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for m, raw in members:
            tar.addfile(m, io.BytesIO(raw))


def inconsistent_manifest(p: Path) -> None:
    import io
    import tarfile

    with tarfile.open(p) as tar:
        members = [(m, tar.extractfile(m).read()) for m in tar]  # type: ignore[union-attr]
    with tarfile.open(p, "w:gz") as tar:
        for m, raw in members:
            if m.name == "manifest.json":
                man = json.loads(raw)
                man["files"][0]["sha256"] = "0" * 64
                raw = json.dumps(man).encode()
                m.size = len(raw)
            tar.addfile(m, io.BytesIO(raw))


def other_archive(p: Path) -> None:
    """A good backup, of another installation."""
    other = p.parents[2] / "someone-else"
    fill(other)
    shutil.copy(create_backup(make_settings(other.parent, data_dir=other), other.parent / "theirs.tar.gz"), p)


def directory(p: Path) -> None:
    p.unlink()
    p.mkdir()


def link(p: Path) -> None:
    """To a good file that lies elsewhere and is not this installation's to keep."""
    shutil.move(p, p.parents[2] / "elsewhere.tar.gz")
    p.symlink_to(p.parents[2] / "elsewhere.tar.gz")


DAMAGE: list[Callable[[Path], None]] = [truncated, empty, same_size, no_manifest, inconsistent_manifest, other_archive, directory, link]


# -- a recovery point that is used again (CODEX-09) ------------------------------------------------------------------------------------
@pytest.mark.parametrize("damage", DAMAGE, ids=lambda f: f.__name__)
def test_defect_a_damaged_recovery_point_is_replaced_before_the_data_is_touched(old: Path, tmp_path: Path, broken_migration: Any, damage: Callable[[Path], None]) -> None:  # noqa: F811
    s, was = make_settings(tmp_path, data_dir=old), counts(old)
    broken_migration(BROKEN)
    with pytest.raises(upgrade.UpgradeError):
        upgrade.bring_up_to_date(s)
    first = s.backups_dir / points(old)[0]
    broken_migration(None)
    damage(first)
    done = upgrade.bring_up_to_date(s)
    assert schema(old) == NEWEST and Path(done["backup"]) != first, "the upgrade went ahead with a backup that leads nowhere"
    leads_back(old, tmp_path, Path(done["backup"]).name, was)
    assert os.path.lexists(first), "what is damaged is left for the person to look at, not deleted"


def test_defect_a_missing_recovery_point_and_repeated_attempts(old: Path, tmp_path: Path, broken_migration: Any) -> None:  # noqa: F811
    s, was = make_settings(tmp_path, data_dir=old), counts(old)
    broken_migration(BROKEN)
    for n in range(4):
        with pytest.raises(upgrade.UpgradeError):
            upgrade.bring_up_to_date(s)
        if n == 0:
            (s.backups_dir / points(old)[0]).unlink()
        if n == 1:
            truncated(s.backups_dir / points(old)[0])
    assert len(points(old)) == 2, "the damaged one and one good one, which the later attempts share"
    good = Path(datadir.read_state(old)["before_upgrade"]["path"]).name
    assert verify_backup(s.backups_dir / good)["state"] == "healthy"
    leads_back(old, tmp_path, good, was)


def test_defect_no_new_recovery_point_no_upgrade(old: Path, tmp_path: Path, broken_migration: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The old one is damaged and a new one cannot be made: then the data stays as it is."""
    s, before = make_settings(tmp_path, data_dir=old), contents(old)
    broken_migration(BROKEN)
    with pytest.raises(upgrade.UpgradeError):
        upgrade.bring_up_to_date(s)
    same_size(s.backups_dir / points(old)[0])
    broken_migration(None)

    def full(*a: Any, **k: Any) -> Any:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(backup, "_write_archive", full)
    with pytest.raises(BackupError, match="No space"):
        upgrade.bring_up_to_date(s)
    assert contents(old) == before and schema(old) == 6


def test_an_undamaged_recovery_point_is_used_again(old: Path, tmp_path: Path, broken_migration: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The negative control: checking it does not mean to make another one every time."""
    s = make_settings(tmp_path, data_dir=old)
    broken_migration(BROKEN)
    with pytest.raises(upgrade.UpgradeError):
        upgrade.bring_up_to_date(s)
    broken_migration(None)
    monkeypatch.setattr(upgrade, "run_backup", lambda *a, **k: pytest.fail("another backup of the same data"))
    assert Path(upgrade.bring_up_to_date(s)["backup"]).name == points(old)[0]


@pytest.mark.parametrize("what", ["database", "upload", "workspace"])
def test_the_data_was_changed_after_the_recovery_point(old: Path, tmp_path: Path, broken_migration: Any, what: str) -> None:  # noqa: F811
    s = make_settings(tmp_path, data_dir=old)
    broken_migration(BROKEN)
    with pytest.raises(upgrade.UpgradeError):
        upgrade.bring_up_to_date(s)
    if what == "database":
        db(old, "UPDATE projects SET name='worked on since'")
    elif what == "workspace":
        known = {str(r[0]) for r in db(old, "SELECT id FROM projects WHERE parent_id IS NULL")}  # a backup leaves out the test copies of runs: they are made anew before every use
        min(p for p in (old / "workspaces").rglob("*") if p.is_file() and p.relative_to(old).parts[1] in known).write_text("worked on since\n")
    else:
        u, raw = db(old, "SELECT id FROM users")[0][0], b"uploaded since"
        import hashlib

        name = "f_" + "9" * 32
        (old / "uploads").mkdir(exist_ok=True)
        (old / "uploads" / f"{name}.bin").write_bytes(raw)
        db(old, ("INSERT INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) VALUES (?,?,'n',?,?,?,1)", (name, u, len(raw), hashlib.sha256(raw).hexdigest(), f"{name}.bin")))
    broken_migration(None)
    done = upgrade.bring_up_to_date(s)
    assert len(points(old)) == 2
    target = tmp_path / "proof"
    restore_backup(Path(done["backup"]), target)
    assert (what != "database" or one(target, "SELECT name FROM projects LIMIT 1") == "worked on since") and (
        what != "upload" or (target / "uploads" / f"{'f_' + '9' * 32}.bin").read_bytes() == b"uploaded since") and (
        what != "workspace" or any(p.read_text() == "worked on since\n" for p in (target / "workspaces").rglob("*") if p.is_file()))


# -- a recovery point that lacks something --------------------------------------------------------------------------------------------
def spoiled(data: Path) -> None:
    """RC5's own data has an upload; its content is another one now."""
    if not db(data, "SELECT COUNT(*) FROM files")[0][0]:
        u = db(data, "SELECT id FROM users")[0][0]
        db(data, ("INSERT INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) VALUES (?,?,'n',4,?,?,1)", ("f_" + "8" * 32, u, "ab" * 32, f"{'f_' + '8' * 32}.bin")))
        (data / "uploads").mkdir(exist_ok=True)
        (data / "uploads" / f"{'f_' + '8' * 32}.bin").write_bytes(b"four")
    else:
        damage_upload(data)


def test_defect_an_incomplete_recovery_point_needs_the_word_of_the_operator(old: Path) -> None:  # noqa: F811
    spoiled(old)
    before = contents(old)
    for args in (("upgrade", "--dry-run"), ("upgrade",)):
        r = airag(old, *args)
        assert r.returncode == 1 and "--accept-incomplete-backup" in r.stderr and contents(old) == before, (args, r.stdout, r.stderr)
    state = datadir.read_state(old)  # a version before this one has made the backup and has not written down what it lacks
    datadir.note_state(old, before_upgrade={k: v for k, v in state["before_upgrade"].items() if k not in ("missing", "damaged", "lacking")})
    n = len(points(old))
    r = airag(old, "upgrade")
    assert r.returncode == 1 and "--accept-incomplete-backup" in r.stderr and len(points(old)) == n, "the backup is used again, and its content is asked"
    srv = Server(old)
    try:
        assert not srv.healthy(20) and "--accept-incomplete-backup" in srv.log.read_text(), "a server that starts by itself decides nothing either"
    finally:
        srv.__exit__()
    assert contents(old) == before
    r = airag(old, "upgrade", "--accept-incomplete-backup")
    assert r.returncode == 0 and schema(old) == NEWEST, r.stderr
    assert datadir.read_state(old)["before_upgrade"]["damaged"] == 1, "and it is written down"


# -- data of another version (CLAUDE-077) ---------------------------------------------------------------------------------------------
@pytest.fixture
def undoable(tmp_path: Path) -> Path:
    """Restored once, so that there is something to go back to."""
    data = tmp_path / "data"
    fill(data, "older")
    a = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    db(data, "UPDATE conversations SET title='newer'")
    restore_backup(a, data, force=True)
    return data


def aside(data: Path) -> Path:
    return max(data.glob("pre-restore-*"), key=lambda p: p.stat().st_mtime)


def changed_migration(p: Path) -> None:
    db(p, "UPDATE schema_migrations SET checksum='something else' WHERE version=(SELECT MAX(version) FROM schema_migrations)")


def no_database(p: Path) -> None:
    p.write_bytes(b"this is no database" * 100)


def foreign(p: Path) -> None:
    p.unlink()
    db(p, "CREATE TABLE something(a)")


@pytest.mark.parametrize(("spoil", "said"), [(newer, "newer version"), (changed_migration, "not the one"), (no_database, "cannot be read"), (foreign, "not made by this application"), (empty, "empty")],
                         ids=["newer", "changed", "garbage", "foreign", "empty"])
def test_defect_undoing_a_restore_refuses_data_that_this_version_cannot_use(undoable: Path, spoil: Callable[[Path], None], said: str) -> None:
    spoil(aside(undoable) / "airag.db")
    before = snapshot(undoable)
    for args in (("--dry-run",), (), ("--force",)):
        r = airag(undoable, "backup", "undo-restore", *args)
        assert r.returncode == 1 and said in r.stderr and "Traceback" not in r.stderr, (args, r.stdout, r.stderr)
        assert snapshot(undoable) == before and not (undoable / datadir.JOURNAL).exists()
    with Server(undoable) as srv:
        assert srv.healthy(2), "the healthy installation goes on"


def test_defect_a_dry_run_says_what_would_come_back(undoable: Path) -> None:
    info = json.loads(airag(undoable, "backup", "undo-restore", "--dry-run").stdout)
    assert info["schema"] == NEWEST and info["state"] == "current" and info["database"] == "ok"


def test_defect_damaged_but_readable_data_comes_back_only_when_it_is_demanded(undoable: Path) -> None:
    f = aside(undoable) / "airag.db"
    conn = sqlite3.connect(f)
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("UPDATE conversations SET project_id='p_nowhere'")
    conn.commit()
    conn.close()
    r = airag(undoable, "backup", "undo-restore")
    assert r.returncode == 1 and "--force" in r.stderr and one(undoable, "SELECT title FROM conversations") == "older", r.stderr
    r = airag(undoable, "backup", "undo-restore", "--force")
    assert r.returncode == 0 and one(undoable, "SELECT title FROM conversations") == "newer", r.stderr


def test_older_data_can_come_back_and_is_upgraded(old: Path, tmp_path: Path) -> None:  # noqa: F811
    """After an upgrade and a return to before it, undoing that goes to the newer schema, and the other way round to the older: both are known here."""
    s = make_settings(tmp_path, data_dir=old)
    done = upgrade.bring_up_to_date(s)
    restore_backup(Path(done["backup"]), old, force=True)
    assert schema(old) == 6
    undo_restore(old)
    assert schema(old) == NEWEST
    undo_restore(old)
    assert schema(old) == 6
    assert upgrade.bring_up_to_date(s)["state"] == "current"


def test_defect_a_restore_does_not_recommend_what_would_be_refused(undoable: Path) -> None:
    """After going back to an older version, the data of the newer one lies aside. The old message told everybody to exchange them again."""
    a = create_backup(make_settings(undoable.parent, data_dir=undoable))
    newer(undoable / "airag.db")
    r = airag(undoable, "backup", "restore", a.name, "--force")
    assert r.returncode == 0 and "exchanges them again" not in r.stdout and "newer version" in r.stdout, r.stdout


def test_defect_an_archive_with_a_migration_that_this_version_does_not_contain(undoable: Path, tmp_path: Path) -> None:
    """The number is known, the migration is another one: the application would not start with it."""
    good = create_backup(make_settings(tmp_path, data_dir=undoable), tmp_path / "good.tar.gz")

    def other(m: dict[str, Any], members: dict[str, bytes]) -> None:
        f = tmp_path / "x.db"
        f.write_bytes(members["data/airag.db"])
        changed_migration(f)
        members["data/airag.db"] = f.read_bytes()

    bad = repack(good, tmp_path / "bad.tar.gz", other)
    assert verify_backup(bad)["restorable_here"] is False
    before = snapshot(undoable)
    r = airag(undoable, "backup", "restore", str(bad), "--force")
    assert r.returncode == 1 and "not the one" in r.stderr and snapshot(undoable) == before, r.stderr


# -- what a rollback goes back to --------------------------------------------------------------------------------------------------
def test_defect_the_recovery_point_of_a_rollback_is_looked_for_and_checked(old: Path, tmp_path: Path) -> None:  # noqa: F811
    """airagctl asks this before it stops anything."""
    s = make_settings(tmp_path, data_dir=old)
    good = Path(upgrade.bring_up_to_date(s)["backup"]).name
    later = s.backups_dir / "airag-before-upgrade-29990101T000000Z.tar.gz"
    shutil.copy(s.backups_dir / good, later)
    truncated(later)
    wrong = s.backups_dir / "airag-before-upgrade-29980101T000000Z.tar.gz"
    shutil.copy(create_backup(s, tmp_path / "now.tar.gz"), wrong)
    r = airag(old, "backup", "recovery-point", "--schema", "6")
    assert r.returncode == 0 and r.stdout.strip() == good and later.name in r.stderr, (r.stdout, r.stderr)
    r = airag(old, "backup", "recovery-point", "--schema", "6", "--prefer", good)
    assert r.stdout.strip() == good
    r = airag(old, "backup", "recovery-point", "--schema", "7")
    assert r.returncode == 1 and not r.stdout.strip() and "no usable backup" in r.stderr
