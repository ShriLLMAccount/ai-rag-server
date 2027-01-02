"""Upgrading the data of an older version (written by 0.1.0rc5 itself, tests/fixtures/rc5_data), and what happens when it fails."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tarfile
from pathlib import Path
from typing import Any

import pytest

from airag.db import migrate
from airag.ops import backup, datadir, upgrade
from airag.ops.backup import restore_backup, verify_backup
from conftest import make_settings
from integration.test_rc7_data_safety import Server, _repacked, airag, one

STATE = json.loads((Path(__file__).parents[1] / "fixtures" / "rc5_data" / "state.json").read_text())
NEWEST = migrate.available_migrations()[-1][0]


@pytest.fixture
def old(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    for name, text in STATE["files"].items():
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text(text)
    con = sqlite3.connect(data / "airag.db", isolation_level=None)
    con.executescript("\n".join(STATE["sql"]))
    con.close()
    assert schema(data) == 6 < NEWEST
    return data


def schema(data: Path) -> int:
    return int(one(data, "SELECT MAX(version) FROM schema_migrations"))


def contents(data: Path) -> str:
    con = sqlite3.connect(data / "airag.db")
    try:
        return hashlib.sha256("\n".join(con.iterdump()).encode()).hexdigest()
    finally:
        con.close()


def test_only_the_server_and_upgrade_change_old_data(old: Path) -> None:
    before = contents(old)
    for args in (("status",), ("user", "list"), ("reindex",)):
        r = airag(old, *args)
        assert r.returncode == 1 and "airag upgrade" in r.stderr
    r = airag(old, "upgrade", "--dry-run")
    assert r.returncode == 0 and json.loads(r.stdout)["would_apply"]
    assert contents(old) == before and not list(old.glob(".upgrade-*"))
    assert airag(old, "backup", "create").returncode == 0  # a backup of old data needs no upgrade
    assert contents(old) == before


def test_the_server_upgrades_after_a_verified_backup_that_leads_back(old: Path, tmp_path: Path) -> None:
    with Server(old) as srv:
        srv.stop()
    assert schema(old) == NEWEST
    done = datadir.read_state(old)["last_upgrade"]
    assert (done["from_schema"], done["to_schema"]) == (6, NEWEST)
    assert verify_backup(Path(done["backup"]))["schema_versions"][-1] == "6"
    # Back to the state before: the data that rc5 wrote, except what belongs to one installation.
    restore_backup(Path(done["backup"]), old, force=True)
    assert schema(old) == 6
    con = sqlite3.connect(old / "airag.db")
    (base,), = con.execute("SELECT value_json FROM settings WHERE key='recovery_base'").fetchall()
    assert [set(b) for b in json.loads(base).values()] == [{"sign_in"}], "nothing differs; it is only noted by what the passwords are recognised that were put in place (RC10D.3A)"
    con.execute("DELETE FROM settings WHERE key IN ('restored_from', 'recovery_base')")
    con.commit()
    con.close()
    con = sqlite3.connect(":memory:")
    con.executescript("\n".join(STATE["sql"]))
    con.executescript("DELETE FROM sessions; DELETE FROM workers; DELETE FROM worker_enrollments;")
    for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%fts%' AND name NOT LIKE 'sqlite%'").fetchall():
        mine = sqlite3.connect(old / "airag.db")
        assert sorted(map(repr, mine.execute(f"SELECT * FROM {table}"))) == sorted(map(repr, con.execute(f"SELECT * FROM {table}"))), table  # noqa: S608
        mine.close()


@pytest.fixture
def broken_migration(monkeypatch: pytest.MonkeyPatch) -> Any:
    real = migrate.available_migrations()

    def install(sql: str | None) -> None:
        now = [*real, (NEWEST + 1, f"{NEWEST + 1:04d}_next.sql", sql)] if sql else real
        for module in (migrate, upgrade):
            monkeypatch.setattr(module, "available_migrations", lambda: now)

    return install


@pytest.mark.parametrize("sql", ["CREATE TABLE next(a);\nINSERT INTO nowhere VALUES (1);\n",
                                 "PRAGMA defer_foreign_keys=ON;\nINSERT INTO sessions VALUES ('t','nobody','c',1,1,1,'','');\n"])
def test_a_failed_migration_changes_nothing_and_can_be_repeated(old: Path, tmp_path: Path, broken_migration: Any, sql: str) -> None:
    s = make_settings(tmp_path, data_dir=old)
    before = contents(old)
    broken_migration(sql)
    for _ in range(3):  # a container that is restarted again and again
        with pytest.raises(upgrade.UpgradeError, match="data is unchanged.*before-upgrade"):
            upgrade.bring_up_to_date(s)
        assert contents(old) == before and schema(old) == 6
    assert len(backup.list_backups(s.backups_dir)) == 1, "every attempt made another backup"
    assert not list(old.glob(".upgrade-*")) and not list((old / "tmp").iterdir())
    broken_migration("CREATE TABLE next(a);\n")
    assert upgrade.bring_up_to_date(s)["state"] == "current" and schema(old) == NEWEST + 1
    assert len(backup.list_backups(s.backups_dir)) == 1


class Killed(BaseException):
    pass


def test_an_upgrade_can_be_killed_at_every_step(old: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = make_settings(tmp_path, data_dir=old)
    before = contents(old)
    seen = []
    for n in range(1, 60):
        left = n

        def step(real: Any) -> Any:
            def f(*a: Any, **k: Any) -> Any:
                nonlocal left
                left -= 1
                if left == 0:
                    raise Killed
                return real(*a, **k)
            return f

        with monkeypatch.context() as m:
            for name in ("replace", "fsync", "unlink"):
                m.setattr(os, name, step(getattr(os, name)))
            m.setattr(migrate, "migrate", step(migrate.migrate))
            try:
                upgrade.bring_up_to_date(s)
                break
            except Killed:
                pass
        seen.append(schema(old))
        assert seen[-1] in (6, NEWEST) and (seen[-1] != 6 or contents(old) == before)
    assert seen[0] == 6 and seen == sorted(seen) and len(seen) > 5
    assert schema(old) == NEWEST and one(old, "PRAGMA integrity_check") == "ok"


def test_too_little_space_is_found_before(old: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = contents(old)
    monkeypatch.setattr(datadir.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000, "total": 1, "used": 1})())
    with pytest.raises(datadir.DataDirError, match="free space"):
        upgrade.bring_up_to_date(make_settings(tmp_path, data_dir=old))
    monkeypatch.undo()
    assert contents(old) == before and not list((old / "backups").iterdir())


def test_the_previous_version_must_have_ended(old: Path, tmp_path: Path) -> None:
    con = sqlite3.connect(old / "airag.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("SELECT COUNT(*) FROM users").fetchone()
    try:
        r = airag(old, "serve")
        assert r.returncode == 3 and "previous version" in r.stderr
        assert schema(old) == 6
    finally:
        con.close()


def test_data_of_a_newer_version_and_damaged_data_are_left_alone(old: Path) -> None:
    con = sqlite3.connect(old / "airag.db")
    con.execute("INSERT INTO schema_migrations VALUES (99, '0099_future.sql', 'x', 1)")
    con.commit()
    con.close()
    before = contents(old)
    for command in ("serve", "upgrade", "status"):
        r = airag(old, command)
        assert r.returncode == 1 and "newer version" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert contents(old) == before
    (old / "airag.db").write_bytes(b"SQLite format 3\0" + b"\xff" * 5000)
    raw = (old / "airag.db").read_bytes()
    for command in ("serve", "upgrade", "status"):
        r = airag(old, command)
        assert r.returncode == 1 and "Traceback" not in r.stderr and "backup" in r.stderr, r.stderr
    assert (old / "airag.db").read_bytes() == raw


def test_an_archive_of_an_older_version_is_restored_and_upgraded(old: Path, tmp_path: Path) -> None:
    s = make_settings(tmp_path, data_dir=old)
    new = backup.create_backup(s, tmp_path / "new.tar.gz")

    def as_before_rc7(m: dict[str, Any]) -> None:
        for k in set(m) - {"format", "app_version", "created_at", "created_at_utc", "includes_workspaces", "schema_versions", "db_integrity", "files"}:
            del m[k]
        for f in m["files"]:
            del f["mtime_ns"]

    archive = _repacked(new, tmp_path / "old.tar.gz", as_before_rc7)
    with tarfile.open(archive) as tar:
        assert "minor" not in json.loads(tar.extractfile("manifest.json").read())  # type: ignore[union-attr]
    target = tmp_path / "restored"
    assert restore_backup(archive, target)["schema_versions"][-1] == "6"
    with Server(target) as srv:
        srv.stop()
    assert schema(target) == NEWEST and one(target, "SELECT COUNT(*) FROM users") == one(old, "SELECT COUNT(*) FROM users")


def test_a_database_that_was_never_finished_is_begun_again(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "airag.db").touch()
    with Server(data) as srv:
        srv.stop()
    assert schema(data) == NEWEST and "backup" not in str(datadir.read_state(data).get("last_upgrade"))
