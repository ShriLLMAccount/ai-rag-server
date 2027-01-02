"""Defects that the reviews of the release candidate found (docs/rc7/WORK_LOG.md), and what was made because of them. The tests fail on
the version that was reviewed, except the one of many readers; those that begin with ``test_defect_`` also fail on 0.1.0rc6."""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from test_rc7_admin import wait
from test_rc7_data_safety import Killed, airag, env_for, fill, one

from airag.auth import passwords
from airag.config import SandboxSettings
from airag.core.context import build_context
from airag.core.files import FileStore
from airag.core.logging import JsonFormatter, RedactingFilter
from airag.db import Database, new_id, now
from airag.ops import backup, checks, datadir
from airag.ops.backup import BackupError, create_backup, restore_backup, verify_backup
from airag.sandbox.backends import DockerSandbox
from airag.sandbox.spec import build_spec
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.agent_harness import Harness, until


# -- backups -----------------------------------------------------------------------------------------------------------
def test_defect_a_workspace_that_is_missing_is_reported_and_its_last_copy_kept(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid = fill(data)["project"]
    s = make_settings(tmp_path, data_dir=data)
    good = create_backup(s)
    assert verify_backup(good)["missing"] == 0
    shutil.rmtree(data / "workspaces" / pid)
    for _ in range(3):
        r = airag(data, "backup", "create")
        assert r.returncode == 0 and pid in r.stderr and "missing" in r.stderr
    newest = backup.list_backups(s.backups_dir)[0]["name"]
    assert verify_backup(s.backups_dir / newest)["missing"] == 1
    assert any(c["name"] == "backup" and c["status"] == "warn" and "lacks 1" in c["message"] for c in checks.preflight(s))
    done = backup.prune_backups(s, 2)
    assert done["kept_because_newer_ones_lack_files"] == good.name and good.exists() and len(done["deleted"]) == 1
    assert one(data, "SELECT COUNT(*) FROM projects") == 1


@pytest.mark.parametrize("name", ["workspaces", "uploads"])
def test_defect_a_directory_on_another_disk_is_in_the_backup(tmp_path: Path, name: str) -> None:
    data = tmp_path / "data"
    ids = fill(data)
    (data / name).rename(tmp_path / "other-disk")
    (data / name).symlink_to(tmp_path / "other-disk")
    s = make_settings(tmp_path, data_dir=data)
    archive = create_backup(s, tmp_path / "b.tar.gz")
    restore_backup(archive, tmp_path / "new")
    assert (tmp_path / "new" / "workspaces" / ids["project"] / "src" / "main.py").is_file()
    assert (tmp_path / "new" / "uploads" / f"{ids['file']}.bin").read_bytes() == b"synthetic upload"
    (tmp_path / "other-disk").rename(tmp_path / "unplugged")
    with pytest.raises(BackupError, match="not there"):
        create_backup(s, tmp_path / "c.tar.gz")


def test_defect_a_directory_that_holds_only_links_comes_back(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid = fill(data)["project"]
    bin_ = data / "workspaces" / pid / "node_modules" / ".bin"
    bin_.mkdir(parents=True)
    (bin_ / "tool").symlink_to("../../src/main.py")
    info = restore_backup(create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz"), tmp_path / "new")
    assert info["problems"] == [] and (tmp_path / "new" / "workspaces" / pid / "node_modules" / ".bin" / "tool").read_text() == "print('first')\n"


def test_links_that_lead_out_together_are_not_made(tmp_path: Path) -> None:
    """Each of them seems to stay inside; only the place where they end shows it."""
    data = tmp_path / "data"
    pid = fill(data)["project"]
    ws = data / "workspaces" / pid
    (ws / "here").symlink_to(".")
    (ws / "out").symlink_to("here/here/../../airag.db")  # read as text: airag.db in the workspace
    assert (ws / "out").resolve() == (data / "airag.db").resolve()
    info = restore_backup(create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz"), tmp_path / "new")
    new = tmp_path / "new" / "workspaces" / pid
    assert (new / "here").is_symlink() and not os.path.lexists(new / "out"), info["problems"]


def test_a_backup_without_workspaces_leaves_the_present_ones(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid = fill(data)["project"]
    s = make_settings(tmp_path, data_dir=data)
    archive = create_backup(s, include_workspaces=False)
    assert "without-workspaces" in archive.name and backup.list_backups(s.backups_dir)[0]["kind"] == "without-workspaces"
    assert any(c["name"] == "backup" and "no backup" in c["message"] or "not here" in c["message"] for c in checks.preflight(s)), "it is no full backup"
    (data / "workspaces" / pid / "src" / "main.py").write_text("later\n")
    r = airag(data, "backup", "restore", archive.name, "--force")
    assert r.returncode == 0 and "left as they are" in r.stdout, r.stderr
    assert (data / "workspaces" / pid / "src" / "main.py").read_text() == "later\n"
    aside = next(data.glob("pre-restore-*"))
    assert not (aside / "workspaces").exists() and (aside / "airag.db").is_file()
    r = airag(data, "backup", "undo-restore")
    assert r.returncode == 0 and (data / "workspaces" / pid / "src" / "main.py").read_text() == "later\n", r.stderr


@pytest.mark.parametrize("killed", [False, True])
def test_a_restore_can_be_undone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, killed: bool) -> None:
    """Exactly, also when it is killed at any step: database and files belong together at every moment."""
    fill(tmp_path / "origin", "new")
    archive = create_backup(make_settings(tmp_path, data_dir=tmp_path / "origin"), tmp_path / "b.tar.gz")
    first = tmp_path / "first"
    fill(first, "old")
    restore_backup(archive, first, force=True)

    def title(data: Path) -> str:
        t = str(one(data, "SELECT title FROM conversations"))
        pid = one(data, "SELECT id FROM projects")
        assert (data / "workspaces" / pid / "src" / "main.py").read_text() == f"print({t!r})\n"
        assert (data / "uploads" / one(data, "SELECT storage_name FROM files")).is_file()
        return t

    assert title(first) == "new"
    if not killed:
        assert backup.undo_restore(first, dry_run=True)["dry_run"] and title(first) == "new"
        out = backup.undo_restore(first)
        assert title(first) == "old" and len(list(first.glob("pre-restore-*"))) == 1, "exchanged, not copied"
        assert Path(out["previous_moved_to"]).is_dir()
        backup.undo_restore(first)  # and back again
        assert title(first) == "new"
        with pytest.raises(BackupError, match="no data from before"):
            backup.undo_restore(first, "pre-restore-20200101T000000Z")
        with datadir.exclusive(first, "test"), pytest.raises(datadir.InUse):
            backup.undo_restore(first)
        return
    real, outcomes = os.replace, []
    for n in range(1, 40):
        data, left = tmp_path / f"d{n}", n
        shutil.copytree(first, data)

        def replace(a: Any, b: Any, **k: Any) -> None:
            nonlocal left
            left -= 1
            if left == 0:
                raise Killed
            real(a, b, **k)

        monkeypatch.setattr(os, "replace", replace)
        try:
            backup.undo_restore(data)
            finished = True
        except Killed:
            finished = False
        monkeypatch.setattr(os, "replace", real)
        assert airag(data, "status").returncode == 0
        outcomes.append(title(data))
        if finished:
            break
    assert finished and outcomes[0] == "new" and outcomes[-1] == "old" and outcomes == sorted(outcomes)


def test_a_restore_that_is_interrupted_while_its_journal_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fill(tmp_path / "origin", "new")
    archive = create_backup(make_settings(tmp_path, data_dir=tmp_path / "origin"), tmp_path / "b.tar.gz")
    data = tmp_path / "data"
    fill(data, "old")
    real = datadir.write_journal

    def interrupted(*a: Any, **k: Any) -> None:
        real(*a, **k)
        raise KeyboardInterrupt

    monkeypatch.setattr(datadir, "write_journal", interrupted)
    with pytest.raises(KeyboardInterrupt):
        restore_backup(archive, data, force=True)
    monkeypatch.setattr(datadir, "write_journal", real)
    assert list(data.glob(".restore-*/data")), "the journal needs it"
    assert airag(data, "status").returncode == 0 and one(data, "SELECT title FROM conversations") == "new"


def test_a_journal_without_its_files_is_refused(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    (data / "airag.db").rename(tmp_path / "gone")
    datadir.write_journal(data, source=".restore-abc/data", aside=data / "pre-restore-20260101T000000Z", incoming=["airag.db"],
                          replaced=datadir.REPLACED, archive="x")
    before = {p.name for p in data.iterdir()}
    r = airag(data, "status")
    assert r.returncode == 1 and "airag.db is neither in" in r.stderr and {p.name for p in data.iterdir()} - {".lock"} == before


def test_an_import_gets_its_name_when_it_is_checked_and_never_that_of_another(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data, "one")
    s = make_settings(tmp_path, data_dir=data)
    first = create_backup(s, tmp_path / "backup.tar.gz").read_bytes()
    second = create_backup(s, tmp_path / "other.tar.gz").read_bytes()
    where = s.backups_dir
    with pytest.raises(BackupError, match="damaged"):
        backup.import_backup(s, io.BytesIO(first[:-100]), "backup.tar.gz")
    assert not list(where.iterdir()), "nothing of a damaged copy is left in the way of a good one"
    assert backup.import_backup(s, io.BytesIO(first), "backup.tar.gz")["name"] == "backup.tar.gz"
    again = backup.import_backup(s, io.BytesIO(first), "backup.tar.gz")
    assert again["was_there"] and again["name"] == "backup.tar.gz"
    other = backup.import_backup(s, io.BytesIO(second), "backup.tar.gz")
    assert other["name"] == "backup-2.tar.gz" and (where / "backup-2.tar.gz").read_bytes() == second and (where / "backup.tar.gz").read_bytes() == first
    assert backup.import_backup(s, io.BytesIO(second), "backup.tar.gz")["name"] == "backup-2.tar.gz"
    for bad in ("../x.tar.gz", "x$(touch PWNED).tar.gz", "a b.tar.gz", "x.zip", ".tar.gz", "-x.tar.gz", "x\n.tar.gz"):
        with pytest.raises(BackupError, match="name of an archive"):
            backup.import_backup(s, io.BytesIO(first), bad)


def test_an_archive_has_the_name_of_a_backup_only_after_its_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    real, seen = backup.verify_backup, []

    def look(archive: Path, **k: Any) -> dict[str, Any]:
        seen.extend(backup.list_backups(s.backups_dir))
        return real(archive, **k)

    monkeypatch.setattr(backup, "verify_backup", look)
    create_backup(s)
    assert seen == [] and len(backup.list_backups(s.backups_dir)) == 1


def test_defect_a_small_archive_cannot_fill_the_memory(tmp_path: Path) -> None:
    evil = tmp_path / "evil.tar.gz"
    with gzip.open(evil, "wb", compresslevel=9) as gz:
        for kind in (tarfile.XHDTYPE,):
            ti = tarfile.TarInfo("x")
            ti.type, ti.size = kind, 300 * 1024 * 1024
            gz.write(ti.tobuf())
            for _ in range(300):
                gz.write(bytes(1024 * 1024))
    code = ("import sys, re; from pathlib import Path; from airag.ops.backup import verify_backup, BackupError\n"
            "try:\n    verify_backup(Path(sys.argv[1]))\nexcept BackupError as e:\n    print(e)\n"
            "print(re.search(r'VmHWM:\\s+(\\d+)', open('/proc/self/status').read())[1])")
    out = subprocess.run([sys.executable, "-c", code, str(evil)], env=env_for(tmp_path), capture_output=True, text=True, check=True).stdout.splitlines()
    assert evil.stat().st_size < 1024 * 1024 and int(out[-1]) < 120 * 1024, out


def test_a_check_before_a_restore_says_that_the_version_is_too_old(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    conn = sqlite3.connect(data / "airag.db")
    conn.execute("INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (999, 'later', 'x', 1)")
    conn.commit()
    conn.close()
    archive = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    with pytest.raises(BackupError, match="newer version"):
        restore_backup(archive, tmp_path / "x", dry_run=True)


def test_a_restore_keeps_what_was_withdrawn_since_and_says_so(tmp_path: Path) -> None:
    """Until RC10D.2B these were only named, and in force again. An account keeps its
    present password too since the owner decided so. Only 'other', which no password can match, does not take the place of one that could work:
    that one waits until somebody at the machine has confirmed it (RC10D.3A; before, it applied at once)."""
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    ctx = build_context(s)
    for name in ("bob", "carol", "dora"):
        ctx.auth.create_user(name, TEST_PASSWORD)
    t = now()
    for pid in ("cloud-a", "cloud-b"):
        ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json, config_json, created_at, updated_at)"
                       " VALUES (?,'openai_compatible','x','cloud','https://example.invalid','[\"public\",\"private\"]','{}',?,?)", (pid, t, t))
    ctx.db.close()
    archive = create_backup(s)
    conn = sqlite3.connect(data / "airag.db")
    conn.executescript("UPDATE users SET disabled=1 WHERE username='bob'; UPDATE users SET password_hash='other' WHERE username='carol';"
                       "UPDATE users SET is_admin=0 WHERE username='alice';"
                       "UPDATE providers SET enabled=0 WHERE id='cloud-a'; UPDATE providers SET approved_classifications_json='[\"public\"]' WHERE id='cloud-b'")
    conn.close()
    r = airag(data, "backup", "restore", archive.name, "--force")
    assert r.returncode == 0, r.stderr
    assert [x.strip() for x in r.stdout.splitlines() if "attention" in x or "SIGN-IN" in x] == [
        "SIGN-IN WAITS: 1 account(s) came back with the password of the backup, and nobody can tell whether it is still good. Until you have said so, it lets nobody in: carol"]
    for x in ("alice stays without the rights of an administrator", "bob stays disabled: the account was disabled since", "no administrator can sign in",
              "provider cloud-a stays disabled: it was disabled since", "provider cloud-b: nothing that is private goes there"):
        assert x in r.stdout, r.stdout
    conn = sqlite3.connect(data / "airag.db")
    assert dict(conn.execute("SELECT username, disabled FROM users")) == {"alice": 0, "bob": 1, "carol": 0, "dora": 0}
    assert conn.execute("SELECT is_admin FROM users WHERE username='alice'").fetchone() == (0,)
    assert conn.execute("SELECT id, enabled, approved_classifications_json FROM providers WHERE id LIKE 'cloud-%' ORDER BY id").fetchall() == [
        ("cloud-a", 0, '["public", "private"]'), ("cloud-b", 1, '["public"]')]
    conn.close()


def test_old_backups_from_before_upgrades_can_be_deleted(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    made = [Path(backup.run_backup(s, name=n)["path"]) for n in ("airag-before-upgrade", "airag-before-upgrade", "airag-backup", "airag-backup")]
    assert backup.prune_backups(s, 1, before_upgrade=True)["deleted"] == [made[0].name]
    assert [m.exists() for m in made] == [False, True, True, True]


# -- what is shown and told ----------------------------------------------------------------------------------------------
def test_a_damaged_or_missing_backup_is_not_in_order(app_ctx: Any) -> None:
    c, ctx = app_ctx
    c.post("/api/admin/backups")
    b = wait(c)
    name = b["files"][0]["name"]
    archive = ctx.settings.backups_dir / name

    def notices() -> list[str]:
        return [x["message"] for x in c.get("/api/admin/operations").json()["checks"] if x["name"] == "backup" and x["status"] != "ok"]

    assert notices() == [] and b["last"]["there"]
    whole = archive.read_bytes()
    archive.write_bytes(whole[:-200])
    c.post(f"/api/admin/backups/{name}/verify")
    b = wait(c)
    assert b["files"][0]["check"]["ok"] is False and b["last_result"]["name"] == name
    assert any(name in n for n in notices()) and any("no usable backup" in n for n in notices())
    archive.write_bytes(whole)
    c.post(f"/api/admin/backups/{name}/verify")
    assert wait(c)["files"][0]["check"]["ok"] is True and notices() == []
    archive.rename(ctx.settings.data_dir / "elsewhere")
    assert "not here any more" in notices()[0] and c.get("/api/admin/operations").json()["backups"]["last"]["there"] is False
    old = ctx.settings.backups_dir / "airag-backup-20260101T000000Z.tar.gz"
    shutil.copy(ctx.settings.data_dir / "elsewhere", old)  # copied today, made long ago
    assert "days old" in notices()[0]


def test_a_problem_report_has_no_names_in_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    out, log, foreign = io.StringIO(), logging.getLogger("airag.test"), logging.getLogger("somelibrary")
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    for x in (log, foreign):
        caplog.set_level(logging.INFO, x.name)  # whatever level an earlier test left behind
        x.addHandler(handler)
    try:
        log.warning("%s failed: %s", "backup", "cannot read data/workspaces/p_1/Kuendigung Mueller.docx: Permission denied")
        log.warning("embedding provider %s not found", "acme-bank-gpu")
        log.error("%d of %d requests failed: %s", 3, 7, OSError(28, "No space left on device", "/srv/Mueller Daten/x"))
        log.error("key %s was refused", "sk-" + "a" * 48)
        foreign.warning("Name or service not known: nas-mueller")
        try:
            raise FileNotFoundError(2, "No such file", "/home/mueller/x")
        except FileNotFoundError:
            log.exception("it went wrong")
    finally:
        for x in (log, foreign):
            x.removeHandler(handler)
    lines = out.getvalue().splitlines()
    assert "Mueller.docx" in lines[0], "the log itself, which stays here, says everything"
    text = json.dumps(checks.summarize_log(lines))
    assert not re.search(r"(?i)mueller|acme|aaaa", text), text
    for kept in ("embedding provider <text> not found", "3 of 7 requests failed: OSError [Errno 28]", "it went wrong | FileNotFoundError [Errno 2]"):
        assert kept in text
    assert "acme" not in json.dumps(checks.summarize_log(['{"ts": 1, "level": "ERROR", "logger": "airag.x", "msg": "provider acme failed"}'])), "an older version"

    data = tmp_path / "Mueller Daten" / "data"
    data.parent.mkdir()
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    ctx = build_context(s)
    ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, config_json, created_at, updated_at) VALUES ('acme-bank','openai_compatible',"
                   "'Acme','cloud','{\"api_key_ref\": \"env:AIRAG_KEY_ACME_BANK\"}',1,1)")
    ctx.db.close()
    report = json.dumps(checks.diagnostics(s))
    assert not re.search(r"(?i)mueller|acme", report) and "1 credential(s)" in report


# -- a server that runs for months -----------------------------------------------------------------------------------------
def test_defect_ended_threads_leave_no_open_files(tmp_path: Path) -> None:
    """The web framework ends idle threads and starts new ones; each has a connection of its own."""
    db = Database(tmp_path / "x.db")
    db.execute("CREATE TABLE t(a)")

    def files() -> int:
        return sum(os.readlink(f"/proc/self/fd/{fd}").startswith(db.path) for fd in os.listdir("/proc/self/fd") if os.path.lexists(f"/proc/self/fd/{fd}"))

    counts = []
    for _ in range(12):
        threads = [threading.Thread(target=lambda: db.query("SELECT * FROM t")) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        counts.append(files())
    assert max(counts) <= 40, counts  # three files for each thread of the last two rounds; it was more with every round
    db.execute("INSERT INTO t VALUES (1)")
    db.close()
    assert files() == 0


def test_defect_a_thread_that_ends_while_it_is_looked_at_keeps_no_connection(tmp_path: Path) -> None:
    """Whether a thread is alive was asked twice: once to close its connection, once to keep it. Between the two it can end."""
    class Ending(threading.Thread):
        asked = 0

        def is_alive(self) -> bool:
            self.asked += 1
            return self.asked == 1

    db = Database(tmp_path / "x.db")
    old = db._connect()
    db._all.append((Ending(), old))
    assert db.scalar("SELECT 1") == 1
    db.close()
    with pytest.raises(sqlite3.ProgrammingError):
        old.execute("SELECT 1")


def test_defect_what_was_confirmed_is_on_the_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = build_context(make_settings(tmp_path))
    assert ctx.db.scalar("PRAGMA synchronous") == 2
    with ctx.db.tx(relaxed=True):  # an index can be made again
        assert ctx.db.scalar("PRAGMA synchronous") == 1
    assert ctx.db.scalar("PRAGMA synchronous") == 2
    u = ctx.auth.create_user("alice", TEST_PASSWORD)
    flushed: list[str] = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (flushed.append(os.readlink(f"/proc/self/fd/{fd}")), real(fd))[1])
    f = FileStore(ctx.db, ctx.settings.uploads_dir, 1000).save(u.id, io.BytesIO(b"text"), "a.txt", project_id=None, conversation_id=None, classification="private", kind="document")
    assert flushed == [str(ctx.settings.uploads_dir / f"{f['id']}.bin"), str(ctx.settings.uploads_dir)]
    ctx.db.close()


def test_a_locked_database_does_not_stop_the_event_loop(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    db.execute("CREATE TABLE t(a)")
    other = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError), db.impatient():
        db.execute("INSERT INTO t VALUES (1)")
    assert time.monotonic() - t0 < 2 and db.scalar("PRAGMA busy_timeout") == 10_000
    other.close()
    db.close()


def test_many_readers_and_writers_do_not_block_each_other(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    db.execute("CREATE TABLE t(a)")
    failed: list[Exception] = []

    def work(n: int) -> None:
        try:
            for _ in range(20):
                with db.tx():
                    db.query("SELECT * FROM t")  # while others wait for this transaction and for their turn to read
                    db.execute("INSERT INTO t VALUES (?)", (n,))
                db.query("SELECT * FROM t")
        except Exception as exc:
            failed.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(12)]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not failed and db.scalar("SELECT COUNT(*) FROM t") == 240 and time.monotonic() - t0 < 30
    db.close()


async def test_leftovers_are_removed_while_the_server_runs(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    data = ctx.settings.data_dir
    old = time.time() - 90000
    for rel in (".airag-verify-x/airag.db", "backups/.airag-verify-y/airag.db", f"uploads/{new_id('f_')}.bin", "tmp/airag-backup-z/airag.db"):
        (data / rel).parent.mkdir(parents=True, exist_ok=True)
        (data / rel).write_bytes(b"left")
        os.utime(data / rel, (old, old))
        os.utime((data / rel).parent, (old, old))
    task = asyncio.get_running_loop().create_task(ctx._housekeeping(every_s=0.05))
    await until(lambda: not any(list((data / d).iterdir()) for d in ("uploads", "backups", "tmp")), 10)
    task.cancel()
    ctx.db.close()


# -- results that cannot be written down -----------------------------------------------------------------------------------
FULL = "CREATE TRIGGER full BEFORE UPDATE OF {column} ON {table} BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END"


async def test_defect_a_command_that_filled_the_disk_ends(settings: Any) -> None:
    """Its result is written as soon as there is room again, and it never stays 'running'."""
    h = Harness(build_context(settings))
    h.runner.gate = asyncio.Event()
    p = h.project()
    ex = h.ctx.executions.request(p["id"], command="python -c pass", user_id=h.user)
    await until(lambda: h.runner.ran)
    h.ctx.db.execute(FULL.format(table="executions", column="finished_at"))
    h.runner.gate.set()
    await asyncio.sleep(0.5)
    assert h.ctx.executions.get(p["id"], ex["id"])["status"] == "running"
    h.ctx.db.execute("DROP TRIGGER full")
    await until(lambda: h.ctx.executions.get(p["id"], ex["id"])["status"] == "completed", 20)
    await h.ctx.shutdown()


async def test_defect_an_answer_is_stored_at_the_last_moment(settings: Any) -> None:
    from airag.core.later import Later

    settings.data_dir.mkdir(exist_ok=True)
    db = Database(settings.data_dir / "x.db")
    db.execute("CREATE TABLE messages(id, content)")
    db.execute("INSERT INTO messages VALUES (1, '')")
    db.execute(FULL.format(table="messages", column="content"))
    later = Later()
    assert not later.write("answer 1", lambda: db.execute("UPDATE messages SET content='whole' WHERE id=1"))
    db.execute("DROP TRIGGER full")
    await later.aclose()
    assert db.scalar("SELECT content FROM messages") == "whole"
    db.close()


def test_defect_a_patch_whose_end_cannot_be_written_is_undone_at_once(app_ctx: Any) -> None:
    c, ctx = app_ctx
    pid = c.post("/api/projects", json={"name": "demo"}).json()["id"]
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "old\n"})
    p = c.post(f"/api/projects/{pid}/patches", json={"title": "t", "edits": {"a.txt": "new\n"}}).json()
    ctx.db.execute(FULL.format(table="patches", column="applied_at"))
    apply = lambda: c.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True})  # noqa: E731
    r = apply()
    read = lambda: c.get(f"/api/projects/{pid}/files/content", params={"path": "a.txt"}).json()["content"]  # noqa: E731
    assert r.status_code >= 500 and read() == "old\n", "both or nothing"
    ctx.db.execute("DROP TRIGGER full")
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "edited later\n"})
    ctx.patches.recover_on_startup()
    assert read() == "edited later\n"
    ctx.db.execute("UPDATE patches SET status='applying' WHERE id=?", (p["id"],))  # not even the failure could be written
    r = apply()
    assert r.status_code == 409 and "failed" in r.json()["detail"] and read() == "edited later\n"


# -- the sandbox stops ---------------------------------------------------------------------------------------------------
class SlowEngine:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.creating = asyncio.Event()

    async def cpus(self) -> int:
        return 2

    async def create(self, body: dict[str, Any], name: str = "") -> str:
        self.creating.set()
        await asyncio.sleep(0.2)
        return "c" * 64

    async def start(self, cid: str) -> None:
        self.calls.append("start")

    async def kill(self, cid: str) -> None:
        self.calls.append("kill")

    async def remove(self, cid: str) -> None:
        self.calls.append("remove")


async def test_a_command_does_not_begin_while_the_sandbox_stops(tmp_path: Path) -> None:
    s = SandboxSettings()
    sandbox = DockerSandbox(s, str(tmp_path))
    engine = sandbox.engine = SlowEngine()  # type: ignore[assignment]
    project = "p_" + "a" * 32
    (tmp_path / project).mkdir()
    spec = build_spec(s, execution_id="x_" + "0" * 32, project_id=project, argv=["true"])

    async def run() -> list[dict[str, Any]]:
        return [ev async for ev in sandbox.run(spec)]

    task = asyncio.get_running_loop().create_task(run())
    await engine.creating.wait()
    await sandbox.stop_all()  # it does not know the container yet
    assert [e["status"] for e in await task] == ["interrupted"]
    assert "start" not in engine.calls and engine.calls[-1] == "remove"


def test_the_broker_ends_its_work_before_it_ends(tmp_path: Path) -> None:
    code = """
import os, signal, threading, time, sys
from airag.config import load_settings
from airag.sandbox import broker, backends
class Quiet(backends.DockerSandbox):
    async def cleanup_orphans(self): return 0
    async def stop_all(self): print("stop", flush=True)
    async def aclose(self): print("closed", flush=True)
broker.DockerSandbox = Quiet
threading.Thread(target=lambda: (time.sleep(1.5), os.kill(os.getpid(), signal.SIGTERM)), daemon=True).start()
sys.exit(broker.run_broker(load_settings(), "127.0.0.1", 0))
"""
    r = subprocess.run([sys.executable, "-c", code], env=env_for(tmp_path, AIRAG_SANDBOX_BROKER_TOKEN="t" * 40), capture_output=True, text=True, timeout=30, check=False)
    assert r.returncode == 0 and r.stdout.split() == ["stop", "closed"], (r.returncode, r.stdout, r.stderr[-800:])


def test_defect_many_who_sign_in_at_once_neither_fill_the_memory_nor_guess_more_often(
        app_ctx: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Each check of a password takes 32 MB. 40 at once killed a server with 1.25 GB, and 44 of 60 guesses were checked where 5 are allowed."""
    client, ctx = app_ctx
    lock, running, most, checks_made = threading.Lock(), [0], [0], [0]
    real = passwords.hashlib.scrypt

    def scrypt(*a: Any, **k: Any) -> bytes:
        with lock:
            running[0] += 1
            checks_made[0] += 1
            most[0] = max(most[0], running[0])
        try:
            time.sleep(0.02)
            return real(*a, **k)
        finally:
            with lock:
                running[0] -= 1

    monkeypatch.setattr(passwords.hashlib, "scrypt", scrypt)
    passwords.dummy_verify("x")  # it makes something once

    def together(path: str, bodies: list[dict[str, str]]) -> list[int]:
        checks_made[0] = most[0] = 0
        gate, codes = threading.Barrier(len(bodies)), []

        def ask(body: dict[str, str]) -> None:
            gate.wait()
            codes.append(client.post(path, json=body).status_code)

        threads = [threading.Thread(target=ask, args=(b,)) for b in bodies]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return codes

    limit = ctx.settings.login_max_failures
    assert together("/api/auth/login", [{"username": "alice", "password": TEST_PASSWORD}] * 30) == [200] * 30 and most[0] == 2
    for path, wrong, code in (
            ("/api/auth/password", [{"current_password": f"wrong-password-{i}", "new_password": "another-password-1"} for i in range(30)], 403),
            ("/api/auth/login", [{"username": f"nobody{i}", "password": "wrong-password"} for i in range(30)], 401)):
        if code == 403:
            login(client)
        codes = together(path, wrong)
        assert most[0] == 2 and set(codes) == {code, 429}, codes
        assert limit <= codes.count(code) == checks_made[0] <= limit + 1, codes  # two are checked at a time
