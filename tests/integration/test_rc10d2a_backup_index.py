"""RC10D.2A, finding of the independent review after b51b365: the search index in a backup fits the files in the same backup.

``test_defect_...`` fail on b51b365. The others are safeguards that passed there too: what is right must not be lost with what is obsolete.

EVIDENCE LEVEL: the application in this process, with the real backup, check and restore; invented texts in temporary directories. What is looked at is
the archive itself, the restored installation before its first start, and the search after it. Nothing depends on timing: times are set.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tarfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.cli import main as cli
from airag.core.context import build_context
from airag.db import migrate
from airag.ops import backup, upgrade
from conftest import login_after_restore, make_settings
from rc10d2a_tools import (
    ask,
    conversation,
    in_archive,
    in_database,
    in_files,
    index,
    ok,
    project,
    texts,
    upload,
    write,
)

GONE, KEPT, NEW = "Zqvorlax7731", "Xjumbrel2204", "Wyldemar5518"  # the first and the last have the same length
WAS = f"The {GONE} valve is opened at 23 bar.\n"
NOW = WAS.replace(GONE, NEW)
STAYS = f"The {KEPT} pump is checked every 14 days.\n"
WITH_AND_WITHOUT = pytest.mark.parametrize("workspaces", [True, False], ids=["whole", "without workspaces"])


def two_files(client: Any, name: str = "valve.md", text: str = WAS) -> str:
    p = project(client)
    write(client, p, name, text)
    write(client, p, "pump.md", STAYS)
    index(client, p)
    assert GONE in texts(client, p, f"{GONE} valve") and KEPT in texts(client, p, f"{KEPT} pump")
    return p


def path(ctx: Any, p: str, name: str = "valve.md") -> Path:
    return Path(ctx.settings.workspaces_dir) / p / name


def edit(f: Path, text: str, *, keep_times: bool) -> None:
    """By another program. ``keep_times``: size and modification time stay, as with ``cp -p``, ``rsync -t`` or ``touch -r``."""
    st = f.stat()
    f.write_text(text)
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns) if keep_times else (st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    if keep_times:
        assert (f.stat().st_size, f.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)


def made(ctx: Any, **kw: Any) -> Path:
    archive = Path(backup.run_backup(ctx.settings, **kw)["path"])
    assert backup.verify_backup(archive, scratch=ctx.settings.tmp_dir)["ok"]
    return archive


class Held:
    """The database of an archive: the passages, what its full-text search finds, and the documents."""

    def __init__(self, archive: Path, scratch: Path) -> None:
        f = scratch / f"{archive.name}.db"
        with tarfile.open(archive) as tar:
            f.write_bytes(tar.extractfile("data/airag.db").read())  # type: ignore[union-attr]
        conn = sqlite3.connect(f)
        conn.row_factory = sqlite3.Row
        self.passages = " ".join(r[0] for r in conn.execute("SELECT text FROM chunks"))
        self.found = {w for w in (GONE, KEPT, NEW) if conn.execute("SELECT 1 FROM chunks_fts WHERE chunks_fts MATCH ?", (w,)).fetchone()}
        self.documents = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM documents")}
        self.vectors = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
        assert conn.execute("SELECT COUNT(*) FROM embeddings e LEFT JOIN chunks c ON c.id = e.chunk_id WHERE c.id IS NULL").fetchone()[0] == 0
        conn.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
        conn.close()
        self.tables = set(in_database(f, GONE))  # every table and every word of the search index, also of deleted rows
        self.bytes = GONE.lower().encode() in f.read_bytes().lower()


def only_what_is_current(held: Held) -> None:
    assert held.found == {KEPT} and GONE not in held.passages and KEPT in held.passages
    assert held.tables == set() and not held.bytes


# --- the finding, and the cases beside it ---------------------------------------------------------------------------------------------
@WITH_AND_WITHOUT
def test_defect_a_change_that_keeps_size_and_time_does_not_leave_the_old_text_in_a_backup(app_ctx: Any, tmp_path: Path, workspaces: bool) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), NOW, keep_times=True)
    archive = made(ctx, include_workspaces=workspaces)
    only_what_is_current(Held(archive, tmp_path))
    assert in_archive(archive, GONE) == []
    assert bool([n for n in in_archive(archive, NEW) if n.endswith("valve.md")]) is workspaces


def test_defect_what_is_restored_does_not_have_it_either_and_reads_the_new_text(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), NOW, keep_times=True)
    archive = made(ctx)
    s = make_settings(tmp_path / "other")
    backup.restore_backup(archive, s.data_dir, force=True)
    assert in_files(s.data_dir, GONE) == [] and in_database(s.db_path, GONE) == [], "before its first start"
    with TestClient(create_app(build_context(s), background=False), base_url="http://testserver") as c:
        login_after_restore(c)
        assert GONE not in texts(c, p, f"{GONE} valve") and KEPT in texts(c, p, f"{KEPT} pump")
        index(c, p)
        assert NEW in texts(c, p, f"{NEW} valve")


def test_defect_the_command_makes_a_right_backup_too(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), NOW, keep_times=True)
    monkeypatch.setenv("AIRAG_DATA_DIR", str(ctx.settings.data_dir))
    out = tmp_path / "by-hand.tar.gz"
    assert cli(["backup", "create", "--out", str(out)]) == 0, capsys.readouterr()
    only_what_is_current(Held(out, tmp_path))


@WITH_AND_WITHOUT
@pytest.mark.parametrize("new", [NOW, NOW + "And more.\n"], ids=["same size", "another size"])
def test_an_ordinary_change_does_not_leave_it_there(app_ctx: Any, tmp_path: Path, workspaces: bool, new: str) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), new, keep_times=False)
    held = Held(made(ctx, include_workspaces=workspaces), tmp_path)
    only_what_is_current(held)
    assert held.documents["valve.md"]["status"] == "pending", "the document stays, for the text that the next run of the index reads"


@WITH_AND_WITHOUT
@pytest.mark.parametrize("touched", [False, True], ids=["untouched", "only another time"])
def test_an_unchanged_file_keeps_its_passages_and_vectors(app_ctx: Any, tmp_path: Path, workspaces: bool, touched: bool) -> None:
    """Making them again can cost money."""
    client, ctx = app_ctx
    p = two_files(client)
    if touched:
        edit(path(ctx, p), WAS, keep_times=False)
    rows = [dict(r) for r in ctx.db.query("SELECT * FROM documents ORDER BY path")]
    vectors = ctx.db.scalar("SELECT COUNT(*) FROM embeddings")
    held = Held(made(ctx, include_workspaces=workspaces), tmp_path)
    assert held.found == {GONE, KEPT} and vectors == held.vectors >= 2
    assert [held.documents[r["path"]] for r in rows] == rows


@WITH_AND_WITHOUT
def test_a_file_that_is_missing_leaves_nothing_there(app_ctx: Any, tmp_path: Path, workspaces: bool) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    path(ctx, p).unlink()
    held = Held(made(ctx, include_workspaces=workspaces), tmp_path)
    only_what_is_current(held)
    assert set(held.documents) == {"pump.md"}


@WITH_AND_WITHOUT
def test_defect_a_missing_workspace_leaves_no_passages_there_and_the_running_index_alone(app_ctx: Any, tmp_path: Path, workspaces: bool) -> None:
    """A directory can be missing because a disk is. So the installation itself deletes nothing because of that, and the documents stay known. The
    backup does not have these files, and says so; it must not have their text in another place."""
    client, ctx = app_ctx
    p = two_files(client)
    q = project(client, "Other")
    write(client, q, "pump.md", STAYS)
    index(client, q)
    aside = tmp_path / "aside"
    shutil.move(ctx.settings.workspaces_dir / p, aside)
    made_now = backup.run_backup(ctx.settings, include_workspaces=workspaces)
    held = Held(Path(made_now["path"]), tmp_path)
    only_what_is_current(held)  # that of the other project
    assert held.documents["valve.md"]["status"] == "pending"
    if workspaces:
        assert f"the workspace of project {p} is missing on the disk" in made_now["problems"]
    shutil.move(aside, ctx.settings.workspaces_dir / p)
    assert GONE in texts(client, p, f"{GONE} valve"), "the directory is there again, and nothing was lost"


def test_defect_the_title_of_the_old_content_goes_with_it(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    page = f"<html><head><title>The {GONE} manual</title></head><body><p>{{}}</p></body></html>"
    p = two_files(client, "valve.html", page.format(WAS))
    assert GONE in ctx.db.scalar("SELECT title FROM documents WHERE path = 'valve.html'")
    edit(path(ctx, p, "valve.html"), page.format(WAS).replace(GONE, NEW), keep_times=False)
    only_what_is_current(Held(made(ctx), tmp_path))


def test_defect_a_file_that_changes_while_the_last_attempt_runs(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """After three attempts a backup is made all the same, and says that it is not of one point in time. Its index fits its files even then."""
    client, ctx = app_ctx
    p = two_files(client)
    real, n = backup._add_file, 0

    def add(tar: Any, src: Path, arc: str) -> Any:
        nonlocal n
        if arc.endswith("/valve.md"):  # right before it is read, later than everything that is done with the database at the beginning
            n += 1
            edit(path(ctx, p), WAS if n < 3 else NOW, keep_times=False)  # written anew with the same content twice, then with another one
        return real(tar, src, arc)

    monkeypatch.setattr(backup, "_add_file", add)
    info = backup.run_backup(ctx.settings)
    assert n == 3 and info["point_in_time"] is False
    only_what_is_current(Held(Path(info["path"]), tmp_path))


def test_a_file_that_changes_after_it_was_archived_keeps_the_passages_of_what_was_archived(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    real = backup._add_file

    def add(tar: Any, src: Path, arc: str) -> Any:
        done = real(tar, src, arc)
        if arc.endswith("/valve.md"):
            f = path(ctx, p)
            edit(f, WAS, keep_times=False)  # another time, and the same content
        return done

    monkeypatch.setattr(backup, "_add_file", add)
    info = backup.run_backup(ctx.settings)
    archive = Path(info["path"])
    assert info["point_in_time"] is False and [n for n in in_archive(archive, GONE) if n.endswith("valve.md")]
    assert Held(archive, tmp_path).found == {GONE, KEPT}


def test_defect_a_passage_of_other_content_than_the_uploaded_file_has(app_ctx: Any, tmp_path: Path) -> None:
    """Search leaves such passages out; a backup took them along. (It happens if the file on the disk was damaged when it was read.)"""
    client, ctx = app_ctx
    p = project(client)
    fid = upload(client, p, "valve.md", WAS)
    upload(client, p, "pump.md", STAYS)
    index(client, p)
    ctx.db.execute("UPDATE files SET sha256 = ? WHERE id = ?", ("0" * 64, fid))
    held = Held(made(ctx), tmp_path)
    assert held.found == {KEPT} and GONE not in held.passages and held.documents["valve.md"]["status"] == "pending"


# --- what is kept on purpose -----------------------------------------------------------------------------------------------------------
def test_an_answer_keeps_what_it_cites_and_undo_keeps_its_copy(app_ctx: Any, tmp_path: Path) -> None:
    """History is not an index: an answer shows what it was based on, also after the file has changed, and says that it has."""
    client, ctx = app_ctx
    p = two_files(client)
    cid = conversation(client, p)
    answer = ok(ask(client, cid, f"What about the {GONE} valve?", use_rag=True))
    edit(path(ctx, p), NOW, keep_times=True)
    kept = ctx.settings.patch_backups_dir / p / "before"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(WAS)
    archive = made(ctx)
    s = make_settings(tmp_path / "other")
    backup.restore_backup(archive, s.data_dir, force=True)
    with TestClient(create_app(build_context(s), background=False), base_url="http://testserver") as c:
        login_after_restore(c)
        m = next(m for m in ok(c.get(f"/api/conversations/{cid}"))["messages"] if m["id"] == answer["message_id"])
        cited = [x for x in m["citations"] if x["path"] == "valve.md"]
        assert cited and cited[0]["state"] == "changed" and GONE in json.dumps(cited[0])
    assert set(in_database(s.db_path, GONE)) <= {"messages", "conversations", "message_context", "requests"}, "nothing that the search uses"


def older_backup(ctx: Any, monkeypatch: pytest.MonkeyPatch, **kw: Any) -> Path:
    """As versions before this one make it. Such backups exist, and nothing changes them."""
    with monkeypatch.context() as m:
        m.setattr(backup.forget, "clean_copy", lambda *_: None)
        return made(ctx, **kw)


def test_defect_an_older_backup_with_obsolete_passages_is_put_right_when_it_is_restored(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), NOW, keep_times=True)
    archive = older_backup(ctx, monkeypatch)
    content = archive.read_bytes()
    assert GONE in Held(archive, tmp_path).found
    s = make_settings(tmp_path / "other")
    backup.restore_backup(archive, s.data_dir, force=True)
    assert in_files(s.data_dir, GONE) == [] and in_database(s.db_path, GONE) == [], "before its first start, whichever version that will be"
    assert archive.read_bytes() == content
    with TestClient(create_app(build_context(s), background=False), base_url="http://testserver") as c:
        login_after_restore(c)
        assert KEPT in texts(c, p, f"{KEPT} pump")


def test_a_backup_without_workspaces_is_compared_with_the_files_that_are_there_at_the_first_start(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It has no files that its passages could be compared with, and the restore leaves the present workspaces alone. To throw passages away only because the
    workspaces are brought later could cost money."""
    client, ctx = app_ctx
    p = two_files(client)
    archive = made(ctx, include_workspaces=False)
    s = make_settings(tmp_path / "other")
    backup.restore_backup(archive, s.data_dir, force=True)
    assert GONE in in_text(s.db_path) and KEPT in in_text(s.db_path), "nothing is thrown away"
    shutil.copytree(ctx.settings.workspaces_dir / p, s.workspaces_dir / p, dirs_exist_ok=True)  # with its times, as an owner would bring them
    edit(s.workspaces_dir / p / "valve.md", NOW, keep_times=True)
    fresh = build_context(s)
    with TestClient(create_app(fresh, background=False), base_url="http://testserver") as c:
        login_after_restore(c)
        assert GONE not in texts(c, p, f"{GONE} valve") and KEPT in texts(c, p, f"{KEPT} pump")
        fresh.retrieval.look_at_all()
    assert GONE not in in_text(s.db_path) and KEPT in in_text(s.db_path)


def in_text(db_file: Path) -> str:
    conn = sqlite3.connect(db_file)
    try:
        return " ".join(r[0] for r in conn.execute("SELECT text FROM chunks"))
    finally:
        conn.close()


# --- backups that are interrupted, and the one before an upgrade -------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["database", "files", "check"])
def test_a_backup_that_breaks_off_leaves_nothing_and_the_next_one_is_right(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str) -> None:
    client, ctx = app_ctx
    p = two_files(client)
    edit(path(ctx, p), NOW, keep_times=False)
    before = ctx.db.query("SELECT * FROM documents ORDER BY id"), ctx.db.query("SELECT * FROM chunks ORDER BY id")

    def breaks(*_: Any, **__: Any) -> Any:
        raise OSError(5, "Input/output error")

    with monkeypatch.context() as m:
        m.setattr(*{"database": (backup.forget, "clean_copy"), "files": (backup, "_add_file"), "check": (backup, "verify_backup")}[where], breaks)
        with pytest.raises(backup.BackupError):
            backup.run_backup(ctx.settings)
    assert list(ctx.settings.backups_dir.iterdir()) == [] and [f for f in ctx.settings.tmp_dir.iterdir() if "backup" in f.name] == []
    assert before == (ctx.db.query("SELECT * FROM documents ORDER BY id"), ctx.db.query("SELECT * FROM chunks ORDER BY id")), "a backup changes only its copy"
    only_what_is_current(Held(made(ctx), tmp_path))


def test_defect_the_backup_before_an_upgrade_has_the_files_as_they_are(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated attempts share one backup if nothing has changed. Whether something has was only asked of the database, not of the files."""
    client, ctx = app_ctx
    p = two_files(client)
    client.__exit__(None, None, None)
    s, real, newest = ctx.settings, migrate.available_migrations(), migrate.available_migrations()[-1][0]
    sql = "CREATE TABLE next(a);\nINSERT INTO nowhere VALUES (1);\n"
    for module in (migrate, upgrade):
        monkeypatch.setattr(module, "available_migrations", lambda: [*real, (newest + 1, f"{newest + 1:04d}_next.sql", sql)])

    def attempt() -> list[Path]:
        with pytest.raises(upgrade.UpgradeError, match="data is unchanged"):
            upgrade.bring_up_to_date(s)
        return sorted(s.backups_dir.glob("airag-before-upgrade-*"), key=lambda f: f.stat().st_mtime_ns)

    first = attempt()
    assert len(first) == 1 and attempt() == first, "nothing has changed"
    edit(path(ctx, p), NOW, keep_times=True)
    second = attempt()
    assert len(second) == 2 and attempt() == second
    with tarfile.open(second[-1]) as tar:
        assert io.BufferedReader(tar.extractfile(f"data/workspaces/{p}/valve.md")).read().decode() == NOW  # type: ignore[arg-type]
    only_what_is_current(Held(second[-1], tmp_path))
