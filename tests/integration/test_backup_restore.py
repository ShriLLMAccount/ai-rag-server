"""Automated backup / verify / restore tests (WAL-consistent SQLite copy + files)."""

from __future__ import annotations

import io
import json
import tarfile
import threading
from pathlib import Path

import pytest

from airag.core.context import build_context
from airag.ops.backup import BackupError, create_backup, restore_backup, verify_backup
from conftest import TEST_PASSWORD, make_settings


def _populate(ctx) -> str:
    from airag.db import new_id, now

    u = ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    pid = new_id("p_")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (pid, u.id, "demo", now(), now()))
    cid = new_id("c_")
    ctx.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, created_at, updated_at)"
                   " VALUES (?,?,?,?,?,?)", (cid, u.id, pid, "synthetic conversation", now(), now()))
    ctx.workspace.write(pid, "src/main.py", "print('hi')\n")
    (ctx.settings.uploads_dir / "blob").write_bytes(b"synthetic upload")
    return pid


def test_backup_roundtrip(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    pid = _populate(ctx)
    archive = create_backup(s)
    assert archive.stat().st_mode & 0o777 == 0o600
    info = verify_backup(archive)
    assert info["ok"] and info["files"] >= 3
    ctx.db.close()

    target = tmp_path / "restored"
    res = restore_backup(archive, target)
    assert res["restored_into"] == str(target)
    s2 = make_settings(tmp_path / "x")
    s2.data_dir = target
    ctx2 = build_context(s2)
    assert ctx2.auth.authenticate("alice", TEST_PASSWORD) is None, "on another machine an earlier password lets nobody in by itself (RC10D.3A)"
    assert ctx2.auth.confirm(["alice"]) == ["alice"] and ctx2.auth.authenticate("alice", TEST_PASSWORD) is not None
    assert ctx2.db.scalar("SELECT title FROM conversations") == "synthetic conversation"
    assert ctx2.workspace.read(pid, "src/main.py")["content"] == "print('hi')\n"
    assert (target / "uploads" / "blob").read_bytes() == b"synthetic upload"
    assert ctx2.db.integrity_check() == "ok"
    ctx2.db.close()


def test_backup_while_writing_is_consistent(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    stop = threading.Event()

    def writer() -> None:
        from airag.core.audit import audit

        i = 0
        while not stop.is_set():
            audit(ctx.db, "test", f"event-{i}")
            i += 1

    t = threading.Thread(target=writer)
    t.start()
    try:
        archives = [create_backup(s, tmp_path / f"b{i}.tar.gz") for i in range(3)]
    finally:
        stop.set()
        t.join()
    for a in archives:
        assert verify_backup(a)["ok"]
    ctx.db.close()


def test_without_workspaces(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    archive = create_backup(s, include_workspaces=False)
    with tarfile.open(archive) as t:
        assert not any(n.startswith("data/workspaces/") for n in t.getnames())
    ctx.db.close()


def test_logs_and_symlinks_excluded(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    (s.logs_dir / "app.log").write_text("log line")
    secret = tmp_path / "outside-secret"
    secret.write_text("do not include")
    (s.uploads_dir / "link").symlink_to(secret)
    archive = create_backup(s)
    with tarfile.open(archive) as t:
        names = t.getnames()
        assert not any("logs" in n for n in names)
        assert "data/uploads/link" not in names
        for m in t.getmembers():
            if m.isfile() and m.name != "manifest.json":
                assert b"do not include" not in t.extractfile(m).read()
    ctx.db.close()


def _rewrite(archive: Path, out: Path, mutate) -> None:
    with tarfile.open(archive) as src, tarfile.open(out, "w:gz") as dst:
        for m in src.getmembers():
            data = src.extractfile(m).read() if m.isfile() else b""
            m2, data2 = mutate(m, data)
            if m2 is None:
                continue
            m2.size = len(data2)
            dst.addfile(m2, io.BytesIO(data2))


def test_tampered_archive_rejected(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    archive = create_backup(s)
    ctx.db.close()

    def flip(m, data):
        if m.name.endswith("main.py"):
            return m, data.replace(b"hi", b"ho")
        return m, data

    bad = tmp_path / "tampered.tar.gz"
    _rewrite(archive, bad, flip)
    with pytest.raises(BackupError, match="checksum"):
        verify_backup(bad)

    def drop(m, data):
        return (None, b"") if m.name.endswith("main.py") else (m, data)

    missing = tmp_path / "missing.tar.gz"
    _rewrite(archive, missing, drop)
    with pytest.raises(BackupError, match="missing"):
        verify_backup(missing)


def test_malicious_member_names_rejected(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    archive = create_backup(s)
    ctx.db.close()
    for evil in ("../../escape.txt", "/etc/cron.d/x", "data/../../escape"):
        def add(m, data, evil=evil):
            if m.name == "manifest.json":
                man = json.loads(data)
                man["files"].append({"path": evil, "size": 3, "sha256": "0" * 64})
                return m, json.dumps(man).encode()
            return m, data

        bad = tmp_path / "evil.tar.gz"
        _rewrite(archive, bad, add)
        # Re-pack with the evil member appended.
        with tarfile.open(bad) as src:
            members = [(m, src.extractfile(m).read() if m.isfile() else b"") for m in src.getmembers()]
        with tarfile.open(bad, "w:gz") as dst:
            for m, d in members:
                dst.addfile(m, io.BytesIO(d))
            ti = tarfile.TarInfo(evil)
            ti.size = 3
            dst.addfile(ti, io.BytesIO(b"bad"))
        target = tmp_path / "t"
        with pytest.raises(BackupError):
            restore_backup(bad, target)
        assert not (tmp_path / "escape.txt").exists()
        assert not list(target.iterdir())
        bad.unlink()


def test_restore_refuses_non_empty_target_without_force(tmp_path: Path) -> None:
    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    _populate(ctx)
    archive = create_backup(s)
    ctx.db.close()
    target = tmp_path / "t"
    target.mkdir()
    (target / "airag.db").write_bytes(b"old")
    with pytest.raises(BackupError, match="not empty"):
        restore_backup(archive, target)
    res = restore_backup(archive, target, force=True)
    assert res["previous_moved_to"]
    assert (Path(res["previous_moved_to"]) / "airag.db").read_bytes() == b"old"


def test_cli_backup_commands(tmp_path: Path, monkeypatch, capsys) -> None:
    from airag import cli

    monkeypatch.setenv("AIRAG_DATA_DIR", str(tmp_path / "data"))
    ctx = build_context(make_settings(tmp_path))
    _populate(ctx)
    ctx.db.close()
    out = tmp_path / "cli.tar.gz"
    assert cli.main(["backup", "create", "--output", str(out)]) == 0
    assert cli.main(["backup", "verify", str(out)]) == 0
    assert '"ok": true' in capsys.readouterr().out
    assert cli.main(["backup", "restore", str(out), "--target-dir", str(tmp_path / "r")]) == 0


def test_restore_in_place_stages_inside_target(tmp_path: Path, monkeypatch) -> None:
    """Restoring a live data dir over itself (the documented container procedure) must not write
    outside the target: in the container the target's parent is a read-only root filesystem."""
    import tempfile

    s = make_settings(tmp_path / "a")
    ctx = build_context(s)
    pid = _populate(ctx)
    archive = create_backup(s)  # lives in <data>/backups, i.e. inside the restore target
    ctx.workspace.write(pid, "src/main.py", "changed after backup\n")
    ctx.db.close()

    target = s.data_dir
    dirs: list[str] = []
    real = tempfile.mkdtemp

    def spy(suffix=None, prefix=None, dir=None):  # TemporaryDirectory passes dir positionally
        dirs.append(str(dir))
        return real(suffix, prefix, dir)

    monkeypatch.setattr(tempfile, "mkdtemp", spy)
    before_parent = set(target.parent.iterdir())
    res = restore_backup(archive, target, force=True)
    monkeypatch.setattr(tempfile, "mkdtemp", real)
    # Staging and the verification scratch space both live inside the target.
    assert dirs and all(d.startswith(str(target)) for d in dirs), dirs
    assert set(target.parent.iterdir()) == before_parent  # nothing created next to the target
    assert not [p for p in target.iterdir() if p.name.startswith(".restore-")]  # staging removed
    assert archive.exists()  # backups directory is left in place
    s2 = make_settings(tmp_path / "x")
    s2.data_dir = target
    ctx2 = build_context(s2)
    assert ctx2.workspace.read(pid, "src/main.py")["content"] == "print('hi')\n"
    assert Path(res["previous_moved_to"]).is_dir()
    ctx2.db.close()
