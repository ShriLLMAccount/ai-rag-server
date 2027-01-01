"""Who may touch the data, complete backups, and restores that survive an interruption (docs/rc7/BASELINE_AUDIT.md).

The tests use the command line and the functions that 0.1.0rc6 has too, so that they can be run against it: every test whose
name begins with ``test_defect_`` fails there.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.core.context import build_context
from airag.db import new_id, now
from airag.ops import backup
from airag.ops.backup import BackupError, create_backup, restore_backup, verify_backup
from conftest import TEST_PASSWORD, make_settings, requires_git

ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, "-c", "from airag.cli import main; import sys; sys.exit(main())"]


def env_for(data: Path, **more: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy") and not k.startswith("AIRAG_")}
    return env | {"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_LOG_JSON": "false",
                  "AIRAG_STATIC_DIR": str(ROOT / "frontend" / "static"), "PYTHONPATH": f"{ROOT / 'backend'}{os.pathsep}{os.environ['PYTHONPATH']}", **more}


def airag(data: Path, *args: str, stdin: str = "", **more: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*CLI, *args], env=env_for(data, **more), input=stdin, capture_output=True, text=True, timeout=120, check=False)


class Server:
    def __init__(self, data: Path, **more: str) -> None:
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                ports.append(s.getsockname()[1])
        self.log = data.parent / f"serve-{ports[0]}.log"
        with open(self.log, "wb") as out:
            self.p = subprocess.Popen([*CLI, "serve"], env=env_for(data, AIRAG_PORT=str(ports[0]), AIRAG_WORKER_PORT=str(ports[1]), **more),
                                      stdout=out, stderr=out)
        self.url = f"http://127.0.0.1:{ports[0]}"

    def healthy(self, timeout: float = 20) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.p.poll() is None:
            try:
                if httpx.get(self.url + "/healthz", timeout=1, trust_env=False).status_code == 200:
                    return True
            except httpx.HTTPError:
                time.sleep(0.05)
        return False

    def stop(self, sig: int = signal.SIGTERM) -> int:
        if self.p.poll() is None:
            self.p.send_signal(sig)
        return self.p.wait(timeout=30)

    def __enter__(self) -> Server:
        assert self.healthy(), self.log.read_text()
        return self

    def __exit__(self, *exc: object) -> None:
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


def fill(data: Path, title: str = "first") -> dict[str, str]:
    """A small installation: a user, a project with a file, a conversation, an upload, a session."""
    s = make_settings(data.parent, data_dir=data)
    ctx = build_context(s)
    u = ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    pid, cid, fid, t = new_id("p_"), new_id("c_"), new_id("f_"), now()
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)", (pid, u.id, "demo", t, t))
    ctx.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                   (cid, u.id, pid, title, t, t))
    ctx.workspace.write(pid, "src/main.py", f"print({title!r})\n")
    (s.uploads_dir / f"{fid}.bin").write_bytes(b"synthetic upload")
    ctx.db.execute("INSERT INTO files(id, owner_id, project_id, filename, size, sha256, storage_name, created_at) VALUES (?,?,?,?,?,?,?,?)",
                   (fid, u.id, pid, "note.txt", 16, hashlib.sha256(b"synthetic upload").hexdigest(), f"{fid}.bin", t))
    ctx.db.close()
    return {"user": u.id, "project": pid, "conversation": cid, "file": fid}


def one(data: Path, sql: str) -> Any:
    conn = sqlite3.connect(data / "airag.db")
    try:
        row = conn.execute(sql).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


# -- one owner of the data ---------------------------------------------------------------------------------------------
def test_defect_a_second_server_does_not_touch_the_work_of_the_first(tmp_path: Path) -> None:
    data = tmp_path / "data"
    ids = fill(data)
    with Server(data) as first:
        conn = sqlite3.connect(data / "airag.db", timeout=10)
        conn.execute("INSERT INTO messages(id, conversation_id, role, status, created_at, updated_at) VALUES ('m1',?,'assistant','streaming',1,1)",
                     (ids["conversation"],))
        conn.commit()
        conn.close()
        second = Server(data)
        try:
            assert not second.healthy(15), "two servers use the same data"
            assert second.p.wait(timeout=20) != 0
        finally:
            second.__exit__()
        assert one(data, "SELECT status FROM messages WHERE id='m1'") == "streaming", "the second server marked an answer as interrupted"
        assert "already uses" in second.log.read_text() and first.healthy(2)


def test_defect_a_restore_over_a_running_server_is_refused(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    with Server(data) as srv:
        r = airag(data, "backup", "restore", str(archive), "--target-dir", str(data), "--force")
        assert r.returncode != 0 and "stop" in r.stderr and "Traceback" not in r.stderr
        assert not list(data.glob("pre-restore-*")) and srv.healthy(2)


def test_defect_a_restore_notices_an_older_version_that_takes_no_locks(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    code = ("import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=WAL');"
            " c.execute('SELECT COUNT(*) FROM users').fetchone(); print('open', flush=True); sys.stdin.read()")
    old = subprocess.Popen([sys.executable, "-c", code, str(data / "airag.db")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert old.stdout and old.stdout.readline().strip() == "open"
        r = airag(data, "backup", "restore", str(archive), "--target-dir", str(data), "--force")
        assert r.returncode != 0 and "stop the application" in r.stderr
        assert one(data, "SELECT COUNT(*) FROM users") == 1
    finally:
        old.kill()
        old.wait()


def test_defect_a_wrong_path_does_not_become_an_installation(tmp_path: Path) -> None:
    for args in (("status",), ("backup", "create"), ("user", "list"), ("worker-token", "list"), ("reindex",)):
        r = airag(tmp_path / "mistyped", *args)
        assert r.returncode == 1 and "no installation" in r.stderr, (args, r.stderr)
    assert not (tmp_path / "mistyped").exists()


def test_a_server_does_not_begin_anew_beside_files_without_a_database(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    (data / "airag.db").rename(tmp_path / "lost.db")
    r = airag(data, "serve")
    assert r.returncode == 1 and "no database" in r.stderr and not (data / "airag.db").exists()


# -- complete backups --------------------------------------------------------------------------------------------------
@requires_git
def test_a_git_repository_in_a_backup_of_an_older_version(tmp_path: Path) -> None:
    """0.1.0rc6 left empty directories out: after "git gc" the restored repository was none. Its archives still exist."""
    data = tmp_path / "data"
    pid = fill(data)["project"]

    def git(*args: str, cwd: Path = data / "workspaces" / pid) -> str:
        return subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout

    for args in (["init"], ["add", "-A"], ["commit", "-m", "first"], ["gc"]):
        git(*args)
    new = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "new.tar.gz")
    with tarfile.open(new) as src, tarfile.open(tmp_path / "old.tar.gz", "w:gz") as dst:
        for m in src:
            content = src.extractfile(m).read() if m.isfile() else b""  # type: ignore[union-attr]
            if m.name == "manifest.json":
                manifest = json.loads(content)
                del manifest["dirs"], manifest["links"]
                content = json.dumps(manifest).encode()
                m.size = len(content)
            if not m.isdir():
                dst.addfile(m, io.BytesIO(content))
    restore_backup(tmp_path / "old.tar.gz", tmp_path / "back")
    there = tmp_path / "back" / "workspaces" / pid
    assert git("status", "--porcelain", cwd=there) == "" and "first" in git("log", cwd=there)
    git("fsck", cwd=there)


@requires_git
def test_defect_a_packed_repository_survives_a_restore(tmp_path: Path) -> None:
    data = tmp_path / "data"
    root = data / "workspaces" / fill(data)["project"]
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]

    def run(where: Path, *args: str) -> str:
        return subprocess.run([*git, *args], cwd=where, capture_output=True, text=True, check=True).stdout

    (root / "alias.py").symlink_to("src/main.py")
    (root / "run.sh").write_text("#!/bin/sh\n")
    (root / "run.sh").chmod(0o755)
    run(root, "init", "-q")
    run(root, "add", "-A")
    run(root, "commit", "-qm", "synthetic")
    run(root, "gc", "-q")
    log = run(root, "log", "--format=%H %s")
    assert not any((root / ".git" / "refs" / "heads").iterdir())  # packed: the directory is empty, and Git needs it
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    restore_backup(archive, tmp_path / "restored")
    copy = tmp_path / "restored" / "workspaces" / root.name
    assert run(copy, "log", "--format=%H %s") == log
    assert run(copy, "status", "--porcelain") == "", "the restored working tree differs from the commit"
    run(copy, "fsck", "--full")


def test_defect_empty_directories_links_and_times_come_back(tmp_path: Path) -> None:
    data = tmp_path / "data"
    root = data / "workspaces" / fill(data)["project"]
    (root / "empty" / "inner").mkdir(parents=True)
    (root / "src" / "link.py").symlink_to("main.py")
    (root / "leaves").symlink_to("/etc/hostname")
    os.utime(root / "src" / "main.py", ns=(1_700_000_000_123_456_789, 1_700_000_000_123_456_789))
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    info = restore_backup(archive, tmp_path / "restored")
    copy = tmp_path / "restored" / "workspaces" / root.name
    assert (copy / "empty" / "inner").is_dir()
    assert os.readlink(copy / "src" / "link.py") == "main.py"
    assert not (copy / "leaves").is_symlink() and any("leaves" in p for p in info["problems"])  # said, not silently lost
    assert (copy / "src" / "main.py").stat().st_mtime_ns == 1_700_000_000_123_456_789  # the index need not read it again


def test_defect_sessions_and_worker_tokens_stay_here(tmp_path: Path) -> None:
    data = tmp_path / "data"
    s = make_settings(tmp_path, data_dir=data)
    fill(data)
    ctx = build_context(s)
    ctx.db.execute("INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at)"
                   " SELECT 'synthetic-session-hash', id, 'synthetic-csrf', 1, ?, ? FROM users", (now(), now() + 9999))
    ctx.db.execute("INSERT INTO worker_enrollments(id, pool_id, token_hash, created_at, expires_at)"
                   " SELECT 'we1', id, 'synthetic-enrolment-hash', 1, ? FROM providers LIMIT 1", (now() + 9999,))
    ctx.db.execute("INSERT INTO workers(id, pool_id, token_hash, registered_at, last_heartbeat_at, expires_at)"
                   " SELECT 'w1', id, 'synthetic-worker-hash', 1, 1, ? FROM providers LIMIT 1", (now() + 9999,))
    ctx.db.close()
    archive = create_backup(s, tmp_path / "b.tar.gz")
    with tarfile.open(archive) as tar:
        raw = tar.extractfile("data/airag.db").read()  # type: ignore[union-attr]
    for secret in (b"synthetic-session-hash", b"synthetic-csrf", b"synthetic-enrolment-hash", b"synthetic-worker-hash"):
        assert secret not in raw
    assert one(data, "SELECT COUNT(*) FROM sessions") == 1  # and the running installation keeps them


def test_defect_deleted_records_are_not_in_a_backup(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    conn = sqlite3.connect(data / "airag.db")
    conn.execute("INSERT INTO settings VALUES ('x', ?, 1)", ("deleted-by-the-user " * 300,))
    conn.commit()
    conn.execute("DELETE FROM settings WHERE key='x'")
    conn.commit()
    conn.close()
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    with tarfile.open(archive) as tar:
        assert b"deleted-by-the-user" not in tar.extractfile("data/airag.db").read()  # type: ignore[union-attr]


def test_defect_a_missing_upload_is_reported(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fid = fill(data)["file"]
    (data / "uploads" / f"{fid}.bin").unlink()
    r = airag(data, "backup", "create", "--output", str(tmp_path / "b.tar.gz"))
    assert r.returncode == 0 and fid in r.stderr
    assert any(fid in p for p in verify_backup(tmp_path / "b.tar.gz")["problems"])


def test_defect_an_unreadable_file_fails_the_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    fill(data)
    real = os.open

    def deny(path: Any, *a: Any, **k: Any) -> int:
        if str(path).endswith("main.py"):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *a, **k)

    monkeypatch.setattr(os, "open", deny)
    with pytest.raises(BackupError, match="cannot read"):
        create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    assert not list(tmp_path.glob("b.tar.gz*"))


def test_names_that_are_not_text_survive(tmp_path: Path) -> None:
    data = tmp_path / "data"
    root = data / "workspaces" / fill(data)["project"]
    name = os.fsdecode(b"caf\xe9 \n.txt")
    (root / name).write_text("latin-1 name")
    (root / "日本語 – 字.txt").write_text("unicode name")
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    restore_backup(archive, tmp_path / "restored")
    copy = tmp_path / "restored" / "workspaces" / root.name
    assert (copy / name).read_text() == "latin-1 name" and (copy / "日本語 – 字.txt").read_text() == "unicode name"


# -- archives that are not what they should be ---------------------------------------------------------------------------
def test_defect_damaged_archives_are_refused_with_a_message(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz").read_bytes()
    bad = tmp_path / "bad.tar.gz"
    cut = [good[:n] for n in (0, 1, 12, 100, len(good) // 3, len(good) // 2, len(good) - 200, len(good) - 9, len(good) - 8, len(good) - 1)]
    flipped = []
    for at in range(0, len(good), max(1, len(good) // 40)):
        b = bytearray(good)
        b[at] ^= 0x20
        if at not in (3, 4, 5, 6, 7, 8, 9):  # name, time and system in the gzip header mean nothing
            flipped.append(bytes(b))
    for n, content in enumerate([*cut, *flipped, b"not an archive", gzip.compress(b"not a tar"), gzip.compress(b"\0" * 10240)]):
        bad.write_bytes(content)
        try:
            verify_backup(bad)
        except BackupError:
            continue
        # gzip has a few bits that mean nothing, one in about a thousand. Nothing else may pass.
        assert content in flipped and gzip.decompress(content) == gzip.decompress(good), n
    bad.write_bytes(good[: len(good) // 2])
    for args in (("verify", str(bad)), ("verify", str(tmp_path / "none.tar.gz")),
                 ("restore", str(bad), "--target-dir", str(tmp_path / "t"))):
        r = airag(data, "backup", *args)
        assert r.returncode == 1 and "Traceback" not in r.stderr and r.stderr.startswith("error:"), r.stderr


def _repacked(archive: Path, out: Path, change: Any) -> Path:
    with tarfile.open(archive) as src, tarfile.open(out, "w:gz") as dst:
        for m in src.getmembers():
            raw = src.extractfile(m).read()  # type: ignore[union-attr]
            if m.name == "manifest.json":
                man = json.loads(raw)
                change(man)
                raw = json.dumps(man).encode()
            m.size = len(raw)
            dst.addfile(m, io.BytesIO(raw))
    return out


@pytest.mark.parametrize("what", ["format", "files", "entry", "dirs", "links", "twice"])
def test_malformed_manifests_are_refused(tmp_path: Path, what: str) -> None:
    data = tmp_path / "data"
    fill(data)
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz")

    def change(m: dict[str, Any]) -> None:
        if what == "format":
            m["format"] = 99
        elif what == "files":
            m["files"] = "none"
        elif what == "entry":
            m["files"][0] = {"path": 3}
        elif what == "twice":
            m["files"].append(dict(m["files"][0]))
        else:
            m[what] = [{"path": 1}]

    with pytest.raises(BackupError):
        verify_backup(_repacked(good, tmp_path / "bad.tar.gz", change))


def test_links_and_directories_of_a_forged_manifest_cannot_leave_the_target(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid = fill(data)["project"]
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz")
    w = f"data/workspaces/{pid}"
    outside = tmp_path / "outside"
    outside.mkdir()

    def links(m: dict[str, Any]) -> None:
        m["links"] = [{"path": f"{w}/a", "target": "../../../../outside"}, {"path": f"{w}/b", "target": str(outside)},
                      {"path": f"{w}/src", "target": "elsewhere"}, {"path": f"{w}/c", "target": "src"}, {"path": f"{w}/c/d", "target": "main.py"},
                      {"path": "data/uploads/e", "target": "x"}]

    restore_backup(_repacked(good, tmp_path / "links.tar.gz", links), tmp_path / "t1")
    root = tmp_path / "t1" / "workspaces" / pid
    assert [p.name for p in root.iterdir() if p.is_symlink()] == ["c"] and not (root / "src" / "d").is_symlink()
    assert (root / "src" / "main.py").is_file() and not (tmp_path / "t1" / "uploads" / "e").is_symlink()
    for bad in ("../x", "/abs", "data/logs/x", "data/workspaces/../../x"):
        with pytest.raises(BackupError):
            restore_backup(_repacked(good, tmp_path / "dirs.tar.gz", lambda m, bad=bad: m.update(dirs=[bad])), tmp_path / "t2")
    assert not list(outside.iterdir()) and not list((tmp_path / "t2").iterdir())


def test_a_backup_of_a_newer_version_is_refused(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    conn = sqlite3.connect(data / "airag.db")
    conn.execute("INSERT INTO schema_migrations VALUES (99, '0099_future.sql', 'x', 1)")
    conn.commit()
    conn.close()
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    with pytest.raises(BackupError, match="newer version"):
        restore_backup(archive, tmp_path / "t")
    assert not list((tmp_path / "t").iterdir())


# -- restores that are interrupted ---------------------------------------------------------------------------------------
class Killed(BaseException):
    """The process ends here."""


@pytest.mark.parametrize("extra", ["", "wal"])
def test_defect_a_restore_can_be_killed_at_every_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: str) -> None:
    """Afterwards the installation is either the old one or the new one, complete: never an empty or a mixed one."""
    origin = tmp_path / "origin"
    fill(origin, "new")
    archive = create_backup(make_settings(tmp_path, data_dir=origin), tmp_path / "b.tar.gz")
    first = tmp_path / "first"
    fill(first, "old")
    real = os.replace
    outcomes = []
    for n in range(1, 40):
        data = tmp_path / f"d{n}"
        shutil.copytree(first, data)
        if extra:  # the server was killed before: a log that belongs to the old database lies beside it
            conn = sqlite3.connect(data / "airag.db")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE conversations SET title='old'")
            conn.commit()
            shutil.copy(data / "airag.db-wal", tmp_path / "wal")
            conn.close()
            shutil.copy(tmp_path / "wal", data / "airag.db-wal")
        left = n

        def replace(a: Any, b: Any, **k: Any) -> None:
            nonlocal left
            left -= 1
            if left == 0:
                raise Killed
            real(a, b, **k)

        monkeypatch.setattr(os, "replace", replace)
        try:
            restore_backup(archive, data, force=True)
            finished = True
        except Killed:
            finished = False
        monkeypatch.setattr(os, "replace", real)
        r = airag(data, "backup", "list")  # any command that looks at the installation
        r = airag(data, "status")
        assert r.returncode == 0, (n, r.stderr)
        title = one(data, "SELECT title FROM conversations")
        pid = one(data, "SELECT id FROM projects")
        outcomes.append(title)
        assert title in ("old", "new"), (n, title)
        assert (data / "workspaces" / pid / "src" / "main.py").read_text() == f"print({title!r})\n", f"step {n}: files and database do not match"
        assert (data / "uploads" / one(data, "SELECT storage_name FROM files")).is_file()
        if finished:
            break
        shutil.rmtree(data)
    assert finished and outcomes[0] == "old" and outcomes[-1] == "new" and outcomes == sorted(outcomes, reverse=True)


def test_defect_a_restore_after_the_server_was_killed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    with Server(data) as srv:
        srv.stop(signal.SIGKILL)
    (data / "airag.db-wal").write_bytes(b"x" * 100)  # what a crash leaves behind may also be unusable
    r = airag(data, "backup", "restore", str(archive), "--target-dir", str(data), "--force")
    assert r.returncode == 0, r.stderr
    with Server(data) as srv:
        assert srv.healthy()


def test_a_full_disk_stops_a_backup_and_a_restore_early(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    archive = create_backup(s, tmp_path / "b.tar.gz")
    monkeypatch.setattr(backup, "RESERVE_BYTES", 1 << 60)
    with pytest.raises(BackupError, match="free space"):
        create_backup(s, tmp_path / "c.tar.gz")
    with pytest.raises(BackupError, match="free space"):
        restore_backup(archive, data, force=True)
    assert one(data, "SELECT title FROM conversations") == "first"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b.tar.gz", "data"] and not list(data.glob(".restore-*"))


def test_a_target_that_cannot_be_renamed_is_refused_before_anything_changes(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    (data / "workspaces").rename(tmp_path / "elsewhere")
    (data / "workspaces").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(BackupError, match="cannot be exchanged"):
        restore_backup(archive, data, force=True)
    assert one(data, "SELECT title FROM conversations") == "first" and not list(data.glob("pre-restore-*"))


def test_a_restore_into_a_directory_with_other_files_asks_first(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    home = tmp_path / "home"
    home.mkdir()
    (home / "letter.txt").write_text("mine")
    with pytest.raises(BackupError, match="not empty.*letter.txt"):
        restore_backup(archive, home)
    fresh = tmp_path / "fresh"
    (fresh / "backups").mkdir(parents=True)
    (fresh / "logs").mkdir()
    shutil.copy(archive, fresh / "backups")
    assert restore_backup(fresh / "backups" / "b.tar.gz", fresh)["previous_moved_to"] is None  # its own directories do not count
    dry = restore_backup(archive, tmp_path / "nowhere", dry_run=True)
    assert dry["dry_run"] and not (tmp_path / "nowhere").exists()


def test_backups_exclude_each_other_and_old_ones_are_pruned(tmp_path: Path) -> None:
    from airag.ops import datadir

    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    with datadir.operation(data, "test"), pytest.raises(datadir.InUse, match="another backup.*test"):
        create_backup(s)
    made = [create_backup(s) for _ in range(4)]
    assert len({m.name for m in made}) == 4
    keep = data / "backups" / "airag-before-upgrade-20200101T000000Z.tar.gz"
    shutil.copy(made[0], keep)
    (data / "backups" / "my-own.tar.gz").write_bytes(b"not named by the application")
    assert len(backup.prune_backups(s, 2, dry_run=True)["would_delete"]) == 2 and len(backup.list_backups(s.backups_dir)) == 5
    backup.prune_backups(s, 2)
    assert {p.name for p in (data / "backups").iterdir()} == {made[2].name, made[3].name, keep.name, "my-own.tar.gz"}
    made[3].write_bytes(made[3].read_bytes()[:-50])  # the newest is damaged: the older ones may be all there is
    with pytest.raises(BackupError):
        backup.prune_backups(s, 1)
    assert made[2].exists()


def test_leftovers_are_removed_and_nothing_else(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fid = fill(data)["file"]
    old = time.time() - 7200
    for rel in (".restore-abc/data/airag.db", "tmp/airag-backup-x/airag.db", "backups/airag-backup-1.tar.gz.partial", f"uploads/{new_id('f_')}.bin"):
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_bytes(b"left")
        os.utime(data / rel, (old, old))
    recent = data / "uploads" / f"{new_id('f_')}.bin"  # perhaps an upload that is being recorded at this moment
    recent.write_bytes(b"new")
    (data / "uploads" / "blob").write_bytes(b"unknown name: not ours to delete")
    with Server(data) as srv:
        srv.stop()
    assert not list(data.glob(".restore-*")) and not list((data / "tmp").iterdir()) and not list((data / "backups").iterdir())
    assert {p.name for p in (data / "uploads").iterdir()} == {f"{fid}.bin", recent.name, "blob"}
