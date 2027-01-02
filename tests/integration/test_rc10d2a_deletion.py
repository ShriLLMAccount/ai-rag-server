"""RC10D.2A: what is deleted is gone from the search, the database, the disk and new backups, and what is still needed stays.

CLAUDE-035, -036, -039, -040, -041, -045, -047 and CODEX-03, -06. The rules are in docs/rc10d2a/OWNERSHIP_AND_DELETION.md.

EVIDENCE LEVEL: the application in this process with the simulated provider; invented texts in temporary directories. A mark is a word that stands
nowhere else; it is looked for in every byte of the data directory, of the archive, and of an installation restored from it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.cli import main as cli
from airag.core.context import build_context
from airag.ops import backup
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, login, login_after_restore, make_settings
from rc10d2a_tools import (
    ask,
    attach,
    conversation,
    in_archive,
    in_database,
    in_files,
    index,
    new_backup,
    ok,
    project,
    remove,
    search,
    settle,
    texts,
    upload,
    write,
)

GONE, KEPT = "Zqvorlax7731", "Xjumbrel2204"
SENTENCE = f"The {GONE} valve is opened at 23 bar.\n"
OTHER = f"The {KEPT} pump is checked every 14 days.\n"


def two_documents(client: Any) -> tuple[str, str]:
    """One is to be deleted, and one is to stay."""
    p = project(client)
    fid = upload(client, p, "valve.md", SENTENCE)
    upload(client, p, "pump.md", OTHER)
    write(client, p, "notes/valve.md", SENTENCE)
    write(client, p, "notes/pump.md", OTHER)
    index(client, p)
    assert GONE in texts(client, p, f"{GONE} valve") and KEPT in texts(client, p, f"{KEPT} pump")
    return p, fid


def delete_both(client: Any, p: str, fid: str) -> None:
    ok(client.delete(f"/api/files/{fid}"))
    remove(client, p, "notes/valve.md")


# --- the text itself (CLAUDE-035, CLAUDE-047) --------------------------------------------------------------------------------------
def test_defect_the_text_of_a_deleted_document_is_nowhere(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, fid = two_documents(client)
    data = ctx.settings.data_dir
    assert "airag.db" in " ".join(in_files(data, GONE)) and in_database(ctx.settings.db_path, GONE), "the mark is found where it is"
    delete_both(client, p, fid)
    settle(ctx)
    assert GONE not in texts(client, p, f"{GONE} valve")
    assert in_database(ctx.settings.db_path, GONE) == []
    assert in_files(data, GONE) == []
    assert KEPT in texts(client, p, f"{KEPT} pump") and in_files(data, KEPT) != []
    assert ctx.db.scalar("PRAGMA integrity_check") == "ok"
    ctx.db.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")  # against the passages


def test_defect_a_backup_made_right_after_a_deletion_and_what_is_restored_from_it_do_not_have_the_text(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    p, fid = two_documents(client)
    before = new_backup(ctx)
    assert in_archive(before, GONE), "an earlier backup has it, and stays as it is"
    delete_both(client, p, fid)
    archive = new_backup(ctx)
    assert in_archive(archive, GONE) == [] and in_archive(archive, KEPT)
    assert before.exists() and in_archive(before, GONE)
    s = make_settings(tmp_path / "other")
    backup.restore_backup(archive, s.data_dir, force=True)
    assert in_files(s.data_dir, GONE) == [] and in_database(s.db_path, GONE) == []
    fresh = build_context(s)
    with TestClient(create_app(fresh, background=False), base_url="http://testserver") as c:
        login_after_restore(c)
        assert GONE not in texts(c, p, f"{GONE} valve") and KEPT in texts(c, p, f"{KEPT} pump")


def test_defect_the_text_of_a_deleted_project_is_nowhere(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, _ = two_documents(client)
    q = project(client, "Stays")
    upload(client, q, "pump.md", OTHER)
    index(client, q)
    ok(client.delete(f"/api/projects/{p}"))
    archive = new_backup(ctx)
    settle(ctx)
    assert in_files(ctx.settings.data_dir, GONE) == [] and in_database(ctx.settings.db_path, GONE) == [] and in_archive(archive, GONE) == []
    assert KEPT in texts(client, q, f"{KEPT} pump")


def test_defect_the_earlier_text_of_an_edited_file_is_nowhere_after_the_index_has_read_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    write(client, p, "a.md", SENTENCE)
    index(client, p)
    write(client, p, "a.md", OTHER)
    index(client, p)
    settle(ctx)
    assert in_files(ctx.settings.data_dir, GONE) == [] and KEPT in texts(client, p, f"{KEPT} pump")


def test_defect_deleted_text_is_overwritten_whatever_sqlite_was_built_with(ctx: Any) -> None:
    assert ctx.db.scalar("PRAGMA secure_delete") == 1
    assert ctx.db.one("SELECT 1 FROM users") is None  # another statement on the same connection does not change that
    assert ctx.db.scalar("PRAGMA secure_delete") == 1


def test_defect_the_text_of_a_deleted_conversation_is_nowhere(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid, other = conversation(client, None), conversation(client, None)
    ok(ask(client, cid, f"What about {GONE}?"))
    ok(ask(client, other, f"What about {KEPT}?"))
    ok(client.delete(f"/api/conversations/{cid}"))
    ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    assert in_files(ctx.settings.data_dir, GONE) == [] and in_files(ctx.settings.data_dir, KEPT) != []


def test_cleaning_the_index_is_owed_until_it_is_done(app_ctx: Any) -> None:
    from airag.core import forget

    client, ctx = app_ctx
    assert forget.scrub_owed(ctx.db), "data of an earlier version may hold remains: they are cleaned once"
    settle(ctx)
    assert not forget.scrub_owed(ctx.db) and not forget.scrub_due(ctx.db)
    p, fid = two_documents(client)
    assert not forget.scrub_owed(ctx.db), "nothing was deleted yet"
    ok(client.delete(f"/api/files/{fid}"))
    assert forget.scrub_owed(ctx.db) and not forget.scrub_due(ctx.db), "several deletions are cleaned up together"
    assert forget.scrub(ctx.db, stop=lambda: True)["done"] is False and forget.scrub_owed(ctx.db)
    state = json.loads(ctx.db.scalar("SELECT value_json FROM settings WHERE key = ?", (forget.OWED,)))
    ctx.db.execute("UPDATE settings SET value_json = ? WHERE key = ?", (json.dumps({**state, "at": time.time() - 60}), forget.OWED))
    assert forget.scrub_due(ctx.db)
    settle(ctx)
    assert not forget.scrub_owed(ctx.db)


def test_defect_after_an_orderly_stop_the_text_is_not_in_the_data_directory(tmp_path: Path) -> None:
    """The second attack of the review: delete, stop the application at once, read the file."""
    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with TestClient(create_app(ctx)) as client:
        login(client)
        p = project(client)
        for i in range(12):
            upload(client, p, f"n{i}.md", OTHER * 20 + f"Entry {i}.\n")
        fid = upload(client, p, "valve.md", SENTENCE)
        index(client, p)
        ok(client.delete(f"/api/files/{fid}"))
    marks = (GONE, GONE[2:])  # the index leaves out what neighbouring words share
    assert [in_files(settings.data_dir, m) for m in marks] == [[], []] and in_files(settings.data_dir, KEPT) != []


def test_a_deletion_while_the_index_is_cleaned_is_cleaned_up_after_it(app_ctx: Any, monkeypatch: Any) -> None:
    from airag.core import forget

    client, ctx = app_ctx
    p, fid = two_documents(client)
    settle(ctx)
    remove(client, p, "notes/valve.md")
    done: list[int] = []

    def between(_: float) -> None:
        if not done:
            done.append(1)
            ok(client.delete(f"/api/files/{fid}"))

    monkeypatch.setattr(forget.time, "sleep", between)
    forget.scrub(ctx.db)
    if done:  # (a small index can be done in one step)
        assert forget.scrub_owed(ctx.db), "the later one is still owed"
    else:
        ok(client.delete(f"/api/files/{fid}"))
    settle(ctx)
    assert not forget.scrub_owed(ctx.db) and f"{GONE} valve" not in texts(client, p, GONE)


# --- one step (CLAUDE-045, CODEX-06) -----------------------------------------------------------------------------------------------
def test_defect_a_file_is_deleted_together_with_what_the_search_knows_of_it(app_ctx: Any, monkeypatch: Any) -> None:
    """The store alone, as after an interruption right behind its transaction."""
    from airag.core.files import FileStore

    client, ctx = app_ctx
    p, fid = two_documents(client)
    owner = ctx.db.scalar("SELECT owner_id FROM projects WHERE id = ?", (p,))
    FileStore(ctx.db, ctx.settings.uploads_dir, 0).delete(owner, fid)
    assert ctx.db.one("SELECT 1 FROM documents WHERE source_ref = ?", (fid,)) is None
    assert ctx.db.scalar("SELECT COUNT(*) FROM chunks WHERE path = 'valve.md'") == 0


def test_defect_a_document_whose_file_was_deleted_earlier_is_removed_at_the_start(app_ctx: Any) -> None:
    """An installation that comes from a version which could be interrupted in between."""
    client, ctx = app_ctx
    p, fid = two_documents(client)
    ctx.db.execute("DELETE FROM files WHERE id = ?", (fid,))
    fresh = build_context(ctx.settings)
    with TestClient(create_app(fresh, background=False), base_url="http://testserver") as c:
        login(c)
        assert fresh.db.one("SELECT 1 FROM documents WHERE source_ref = ?", (fid,)) is None
        assert "valve.md" not in [h["path"] for h in search(c, p, f"{GONE} valve")["results"]]
        assert KEPT in texts(c, p, f"{KEPT} pump")


def test_defect_a_replaced_document_is_not_found_any_more_and_stays_the_same_document(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    old = upload(client, p, "a.md", SENTENCE)
    index(client, p)
    [doc] = [r["id"] for r in ctx.db.query("SELECT id FROM documents")]
    new = upload(client, p, "a.md", OTHER)
    ok(client.post(f"/api/projects/{p}/documents/replace", json={"old": old, "new": new}))
    for mode in ("keyword", "vector", "hybrid"):
        assert GONE not in texts(client, p, f"{GONE} valve", mode)
    assert search(client, p, f"{KEPT} pump")["info"]["pending_documents"] == 1, "the new content is not found yet, and that is said"
    index(client, p)
    assert [r["id"] for r in ctx.db.query("SELECT id FROM documents")] == [doc]
    assert KEPT in texts(client, p, f"{KEPT} pump") and "pending_documents" not in search(client, p, f"{KEPT} pump")["info"]
    assert client.get(f"/api/files/{old}/content").status_code == 404 and ok(client.get(f"/api/projects/{p}/index"))["pending_documents"] == 0


def test_replacing_with_a_document_that_was_indexed_already_leaves_one(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    old, new = upload(client, p, "a.md", SENTENCE), upload(client, p, "b.md", OTHER)
    index(client, p)
    ok(client.post(f"/api/projects/{p}/documents/replace", json={"old": old, "new": new}))
    index(client, p)
    assert ctx.db.scalar("SELECT COUNT(*) FROM documents") == 1 and KEPT in texts(client, p, f"{KEPT} pump")
    assert client.post(f"/api/projects/{p}/documents/replace", json={"old": old, "new": new}).status_code == 404, "a second time there is nothing to replace"


def test_deleting_twice_and_deleting_what_somebody_else_deletes(app_ctx: Any) -> None:
    client, _ = app_ctx
    p, fid = two_documents(client)
    assert client.delete(f"/api/files/{fid}").status_code == 200 and client.delete(f"/api/files/{fid}").status_code == 404
    assert client.delete(f"/api/projects/{p}").status_code == 200 and client.delete(f"/api/projects/{p}").status_code == 404


# --- what the disk does not give up (CLAUDE-036, CODEX-03) -------------------------------------------------------------------------
def stubborn(monkeypatch: Any, root: Path) -> list[int]:
    """Nothing below ``root`` can be deleted as long as the list is empty."""
    freed: list[int] = []
    real_rmtree, real_unlink = shutil.rmtree, Path.unlink

    def rmtree(path: Any, ignore_errors: bool = False, *a: Any, **kw: Any) -> None:
        if not freed and str(path).startswith(str(root)):
            if ignore_errors:
                return
            raise PermissionError(13, "Permission denied", str(path))
        real_rmtree(path, ignore_errors, *a, **kw)

    def unlink(self: Path, *a: Any, **kw: Any) -> None:
        if not freed and str(self).startswith(str(root)):
            raise PermissionError(13, "Permission denied", str(self))
        real_unlink(self, *a, **kw)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    monkeypatch.setattr(Path, "unlink", unlink)
    return freed


def test_defect_a_project_whose_files_cannot_be_deleted_says_so_and_is_finished_later(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p, _ = two_documents(client)
    freed = stubborn(monkeypatch, ctx.settings.workspaces_dir)
    r = ok(client.delete(f"/api/projects/{p}"))
    assert r.get("left") == 1 and "clean-up" in r["note"], "the files are still there, and nobody is told that all is well"
    assert (ctx.settings.workspaces_dir / p).is_dir()
    archive = new_backup(ctx)
    assert in_archive(archive, GONE) == [], "they do not come back with a backup"
    freed.append(1)
    ctx.tidy()
    assert not (ctx.settings.workspaces_dir / p).exists()


def test_defect_a_file_whose_content_cannot_be_deleted_says_so_and_is_finished_later(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p, fid = two_documents(client)
    freed = stubborn(monkeypatch, ctx.settings.uploads_dir)
    r = ok(client.delete(f"/api/files/{fid}"))
    assert r["left"] == 1 and "disk" in r["note"]
    assert "valve.md" not in [h["path"] for h in search(client, p, f"{GONE} valve")["results"]]
    assert not [n for n in in_archive(new_backup(ctx), GONE) if "uploads" in n]
    freed.append(1)
    old = time.time() - 7200  # the clean-up leaves alone what is an hour young: it could be an upload under way
    for f in ctx.settings.uploads_dir.iterdir():
        os.utime(f, (old, old))
    ctx.tidy()
    assert not (ctx.settings.uploads_dir / f"{fid}.bin").exists()


def test_a_deletion_without_trouble_says_that_nothing_is_left(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, fid = two_documents(client)
    assert ok(client.delete(f"/api/files/{fid}")) == {"ok": True, "left": 0}
    assert ok(client.delete(f"/api/projects/{p}")) == {"ok": True, "left": 0}
    assert not (ctx.settings.workspaces_dir / p).exists()


def cleanup(ctx: Any, monkeypatch: Any, capsys: Any, *flags: str) -> dict[str, Any]:
    monkeypatch.setenv("AIRAG_DATA_DIR", str(ctx.settings.data_dir))
    capsys.readouterr()
    assert cli(["cleanup", *flags]) in (0, None)
    return dict(json.loads(capsys.readouterr().out))


def test_defect_a_workspace_without_project_is_removed_only_if_its_project_was_deleted(app_ctx: Any, monkeypatch: Any, capsys: Any) -> None:
    client, ctx = app_ctx
    deleted, unknown = project(client), "p_" + "ab" * 16
    ok(client.delete(f"/api/projects/{deleted}"))
    for p in (deleted, unknown):  # as an interrupted deletion of an earlier version leaves them
        (ctx.settings.workspaces_dir / p).mkdir()
        (ctx.settings.workspaces_dir / p / "a.md").write_text(SENTENCE)
    archive = new_backup(ctx)
    assert in_archive(archive, GONE) == []
    problems = backup.verify_backup(archive, scratch=ctx.settings.tmp_dir)["problems"]
    assert [x for x in problems if unknown in x] and not [x for x in problems if deleted in x], "what may be wanted is named"
    ctx.tidy()
    assert not (ctx.settings.workspaces_dir / deleted).exists() and (ctx.settings.workspaces_dir / unknown / "a.md").exists()
    assert list(cleanup(ctx, monkeypatch, capsys, "--dry-run")["workspaces_without_project"]) == [unknown]
    cleanup(ctx, monkeypatch, capsys)
    assert (ctx.settings.workspaces_dir / unknown / "a.md").exists(), "only with the switch"
    assert f"workspaces/{unknown}" in cleanup(ctx, monkeypatch, capsys, "--unknown-workspaces")["removed"]
    assert not (ctx.settings.workspaces_dir / unknown).exists()


# --- attachments (CLAUDE-039, CLAUDE-040) ------------------------------------------------------------------------------------------
def test_defect_an_attachment_goes_with_the_question_that_used_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid = conversation(client, None)
    a, b = attach(client, cid, None, "a.txt", SENTENCE), attach(client, cid, None, "b.txt", OTHER)
    first = ok(ask(client, cid, "What does it say?", attachment_ids=[a, b]))
    ok(ask(client, cid, "And the other one?", attachment_ids=[b]))
    r = ok(client.delete(f"/api/messages/{first['user_message_id']}"))
    assert r["attachments"] == 1 and r["left"] == 0
    assert client.get(f"/api/files/{a}/content").status_code == 404 and not (ctx.settings.uploads_dir / f"{a}.bin").exists()
    assert client.get(f"/api/files/{b}/content").content == OTHER.encode(), "another question still uses it"


def test_an_attachment_stays_if_only_another_conversation_or_an_earlier_version_uses_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid = conversation(client, None)
    a = attach(client, cid, None, "a.txt", SENTENCE)
    first = ok(ask(client, cid, "What does it say?", attachment_ids=[a]))
    other = ok(client.post(f"/api/messages/{first['message_id']}/fork"))["id"]
    ok(client.delete(f"/api/messages/{first['user_message_id']}"))
    assert client.get(f"/api/files/{a}/content").content == SENTENCE.encode()
    assert ctx.db.scalar("SELECT conversation_id FROM files WHERE id = ?", (a,)) == other, "it belongs to the one that is left"
    question = next(m for m in ok(client.get(f"/api/conversations/{other}"))["messages"] if m["role"] == "user")
    changed = ok(client.post(f"/api/messages/{question['id']}/edit", json={"content": "Once more?", "attachment_ids": [], "stream": False}))
    assert client.get(f"/api/files/{a}/content").status_code == 200, "the earlier version can still be looked at"
    ok(client.delete(f"/api/messages/{changed['user_message_id']}"))
    assert client.get(f"/api/files/{a}/content").status_code == 404, "deleted with its earlier versions"


def test_defect_a_summary_goes_with_a_message_that_it_covers(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid = conversation(client, None)
    turns = [ok(ask(client, cid, f"{GONE} question {i}")) for i in range(4)]
    ok(client.post(f"/api/conversations/{cid}/summary", json={}))
    ctx.db.execute("UPDATE conversation_summaries SET text = ?", (f"They spoke about {GONE}.",))
    ok(client.delete(f"/api/messages/{turns[-1]['user_message_id']}"))
    assert ctx.db.scalar("SELECT COUNT(*) FROM conversation_summaries") == 1, "it does not cover the last question"
    ok(client.delete(f"/api/messages/{turns[0]['user_message_id']}"))
    assert ctx.db.scalar("SELECT COUNT(*) FROM conversation_summaries") == 0


def notebook(ctx: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="cloud", approved_classifications=["public"],
                                        config={"default_model": "m", "export_ttl_hours": 1}))


def test_defect_the_text_of_a_notebook_job_goes_with_its_question(app_ctx: Any) -> None:
    client, ctx = app_ctx
    notebook(ctx)
    cid = conversation(client, None, "nb")
    first = ok(ask(client, cid, f"What about {GONE}?"))
    ok(ask(client, cid, f"What about {KEPT}?"))
    later, job = (j["id"] for j in ok(client.get("/api/batch/jobs")))
    nonce = json.loads(ctx.db.scalar("SELECT job_json FROM batch_jobs WHERE id = ?", (later,)))["result_nonce"]
    ok(client.delete(f"/api/messages/{first['user_message_id']}"))
    assert client.get(f"/api/batch/jobs/{job}/content").status_code == 410 and client.get(f"/api/batch/jobs/{job}/file").status_code == 410
    assert client.get(f"/api/batch/jobs/{later}/file").status_code == 409, "the earlier question stands in it as well"
    assert "batch_jobs" not in in_database(ctx.settings.db_path, GONE)
    kept = json.loads(ctx.db.scalar("SELECT job_json FROM batch_jobs WHERE id = ?", (later,)))
    assert kept["result_nonce"] == nonce and ctx.db.scalar("SELECT status FROM batch_jobs WHERE id = ?", (later,)) == "exported", "its result can still arrive"


# --- jobs of workers (CLAUDE-041) --------------------------------------------------------------------------------------------------
def pool(ctx: Any) -> Any:
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="Pool", locality="worker_pool", approved_classifications=["public"],
                                        config={"default_model": "m"}))
    token, _ = ctx.broker.create_enrollment("pool")
    _, worker, _ = ctx.broker.register(token, name="w", models=[{"id": "m"}], capabilities={})
    return ctx.broker.authenticate(worker)


@pytest.mark.parametrize("state", ["queued", "leased", "completed"])
@pytest.mark.parametrize("what", ["conversation", "project", "message"])
def test_defect_the_prompt_for_a_worker_goes_with_its_question(app_ctx: Any, what: str, state: str) -> None:
    client, ctx = app_ctx
    w = pool(ctx)
    p = project(client)
    cid = conversation(client, p)
    turn = ok(ask(client, cid, "Hello"))
    jid = asyncio.run(ctx.broker.submit(pool_id="pool", model="m", classification="public", request={"messages": [{"role": "user", "content": GONE}]},
                            message_id=turn["message_id"], deadline_s=600))
    if state != "queued":
        job = asyncio.run(ctx.broker.claim(w, 0))
        assert GONE in json.dumps(job)
        if state == "completed":
            ctx.broker.complete(w, jid, job["lease_id"], 0, [], {"input_tokens": 1})
            assert GONE not in ctx.db.scalar("SELECT request_json FROM inference_jobs"), "it was needed until then"
    ok(client.delete({"conversation": f"/api/conversations/{cid}", "project": f"/api/projects/{p}", "message": f"/api/messages/{turn['user_message_id']}"}[what]))
    assert "inference_jobs" not in in_database(ctx.settings.db_path, GONE)
    if state == "leased":
        assert ctx.db.scalar("SELECT cancel_requested FROM inference_jobs WHERE id = ?", (jid,)) == 1, "the worker is told to stop"
    else:
        assert ctx.db.one("SELECT 1 FROM inference_jobs WHERE id = ?", (jid,)) is None
    assert asyncio.run(ctx.broker.claim(w, 0)) is None


def test_the_job_of_another_conversation_stays(app_ctx: Any) -> None:
    client, ctx = app_ctx
    w = pool(ctx)
    a, b = conversation(client, None), conversation(client, None)
    ok(ask(client, a, "Hello"))
    turn = ok(ask(client, b, "Hello"))
    asyncio.run(ctx.broker.submit(pool_id="pool", model="m", classification="public", request={"messages": [{"role": "user", "content": KEPT}]}, message_id=turn["message_id"], deadline_s=600))
    ok(client.delete(f"/api/conversations/{a}"))
    assert KEPT in json.dumps(asyncio.run(ctx.broker.claim(w, 0)))


# --- an attachment that others use, and one that nobody uses (CLAUDE-039, RC10D1-R1) -----------------------------------------------
def test_defect_deleting_an_attachment_that_another_conversation_uses_asks_first(app_ctx: Any) -> None:
    client, _ = app_ctx
    cid = conversation(client, None)
    a = attach(client, cid, None, "a.txt", SENTENCE)
    turn = ok(ask(client, cid, "What does it say?", attachment_ids=[a]))
    other = ok(client.post(f"/api/messages/{turn['message_id']}/fork"))["id"]
    r = client.delete(f"/api/files/{a}")
    assert r.status_code == 409 and [u["id"] for u in r.json()["detail"]["used_by"]] == [other]
    assert client.get(f"/api/files/{a}/content").content == SENTENCE.encode(), "nothing was deleted"
    assert client.delete(f"/api/files/{a}", params={"anyway": "true"}).status_code == 200
    assert client.get(f"/api/files/{a}/content").status_code == 404


def test_defect_attachments_that_nothing_leads_to_are_shown_and_deleted_only_on_request(app_ctx: Any, monkeypatch: Any, capsys: Any) -> None:
    client, ctx = app_ctx
    cid = conversation(client, None)
    lost, used = attach(client, cid, None, "a.txt", SENTENCE), attach(client, cid, None, "b.txt", OTHER)
    ok(ask(client, cid, "What does it say?", attachment_ids=[used]))
    ctx.db.execute("UPDATE files SET conversation_id = NULL, created_at = created_at - 100000")  # as versions before RC9 left them
    ctx.tidy()
    assert client.get(f"/api/files/{lost}/content").status_code == 200, "nothing is removed that nobody is known to have deleted"
    assert list(cleanup(ctx, monkeypatch, capsys, "--dry-run")["attachments_without_message"]) == [lost]
    assert cleanup(ctx, monkeypatch, capsys, "--unused-attachments")["removed"] == [f"uploads/{lost}.bin"]
    assert client.get(f"/api/files/{lost}/content").status_code == 404 and client.get(f"/api/files/{used}/content").status_code == 200


def test_the_list_of_jobs_of_an_earlier_version_loses_its_texts_at_the_start(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pool(ctx)
    jid = asyncio.run(ctx.broker.submit(pool_id="pool", model="m", classification="public", request={"messages": [GONE]}, message_id=None, deadline_s=600))
    ctx.db.execute("UPDATE inference_jobs SET status = 'completed', finished_at = ? WHERE id = ?", (time.time(), jid))
    ctx.broker.recover_on_startup()
    assert ctx.db.scalar("SELECT request_json FROM inference_jobs") == "{}"


def test_two_deletions_at_once_leave_a_whole_database(app_ctx: Any) -> None:
    from concurrent.futures import ThreadPoolExecutor

    client, ctx = app_ctx
    p = project(client)
    ids = [upload(client, p, f"d{i}.md", f"{SENTENCE} {i}") for i in range(12)]
    index(client, p)
    with ThreadPoolExecutor(4) as many:
        codes = [r.status_code for r in many.map(lambda f: client.delete(f"/api/files/{f}"), ids[:8] * 2)]
    assert sorted(codes) == [200] * 8 + [404] * 8
    assert ctx.db.scalar("SELECT COUNT(*) FROM documents") == 4 and len(search(client, p, GONE, k=20)["results"]) == 4
    conn = sqlite3.connect(ctx.settings.db_path)
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",) and conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


assert TEST_PASSWORD  # the restored installation is entered with it, see ``login``
