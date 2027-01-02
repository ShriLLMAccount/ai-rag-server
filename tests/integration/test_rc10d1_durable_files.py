"""RC10D.1: a stored file stays as long as somebody needs it.

CODEX-01: identical documents that arrive at the same moment (``once=true``) deleted each other. CODEX-02 / CLAUDE-037: the attachments of a
conversation that goes on in another project were deleted with the project in which it began, and could not be used again before that. RC10D1-R1: an
attachment was lost if another conversation used it for the first time while its own one was deleted.

EVIDENCE LEVEL: the application in this process with the simulated provider; invented texts in temporary directories. A restart is a new
context on the same data, a restore uses the archive that the application makes.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api import routes_chat
from airag.api.app import create_app
from airag.core import conversations
from airag.core.chat import ChatService
from airag.core.context import build_context
from airag.core.files import FileStore
from airag.ops import backup
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, login, login_after_restore, make_settings

TEXT = b"Maplequartz. The inspection interval is 23 days.\n"
WAIT = 1.0  # seconds for which a request waits for the other one before it goes on alone


# --- helpers ---------------------------------------------------------------------------------------------------------------------
def ok(r: Any) -> Any:
    assert r.status_code == 200, (r.status_code, r.text[:300])
    return r.json()


def project(client: Any, name: str = "Willow", **kw: Any) -> str:
    return str(ok(client.post("/api/projects", json={"name": name, **kw}))["id"])


def send(client: Any, pid: str, body: bytes = TEXT, name: str = "leaf.txt", **data: Any) -> Any:
    return client.post("/api/files", files={"file": (name, body, "text/plain")}, data={"project_id": pid, "kind": "document", **data})


def once(client: Any, pid: str, body: bytes = TEXT, name: str = "leaf.txt", **data: Any) -> dict[str, Any]:
    return dict(ok(send(client, pid, body, name, once="true", **data)))


def bytes_of(client: Any, fid: str) -> bytes | int:
    r = client.get(f"/api/files/{fid}/content")
    return r.content if r.status_code == 200 else r.status_code


def documents(client: Any, pid: str) -> list[dict[str, Any]]:
    return list(ok(client.get("/api/files", params={"project_id": pid})))


def on_disk(ctx: Any) -> list[str]:
    return sorted(p.name for p in ctx.settings.uploads_dir.iterdir())


def conversation(client: Any, pid: str | None, *names: str, body: bytes = TEXT, **kw: Any) -> tuple[str, list[str]]:
    """A question about attachments, sent as the page sends it, and its answer."""
    cid = ok(client.post("/api/conversations", json={"title": "t", "provider_id": "simulated", "project_id": pid, **kw}))["id"]
    where = {"conversation_id": cid, "kind": "attachment"} | ({"project_id": pid} if pid else {})
    ids = [ok(client.post("/api/files", files={"file": (n, body, "text/plain")}, data=where))["id"] for n in names]
    say(client, cid, attachment_ids=ids)
    return str(cid), ids


def say(client: Any, cid: str, text: str = "What is the interval?", **kw: Any) -> dict[str, Any]:
    out = ok(client.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **kw}))
    assert out["error"] is None, out
    return dict(out)


def messages(client: Any, cid: str) -> list[dict[str, Any]]:
    return list(ok(client.get(f"/api/conversations/{cid}"))["messages"])


def fork(client: Any, cid: str, to: str | None = "") -> str:
    """A conversation that goes on from the last message; ``to``: moved to this project."""
    new = ok(client.post(f"/api/messages/{messages(client, cid)[-1]['id']}/fork"))["id"]
    if to != "":
        ok(client.patch(f"/api/conversations/{new}", json={"project_id": to}))
    return str(new)


def again(client: Any, cid: str) -> Any:
    return client.post(f"/api/conversations/{cid}/regenerate", json={"stream": False})


def heard(ctx: Any, monkeypatch: Any) -> list[str]:
    """What the model is given from now on."""
    out: list[str] = []
    p = ctx.providers.get("simulated")
    real = p.stream_chat
    monkeypatch.setattr(p, "stream_chat", lambda req, cancel: (out.append(json.dumps(req.messages)), real(req, cancel))[1])
    return out


@contextmanager
def running(settings: Any, sign_in: Any = login) -> Iterator[tuple[Any, Any]]:
    """The application, started anew on data that is there."""
    ctx = build_context(settings)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
        sign_in(client)
        yield client, ctx


def bob(app: Any, ctx: Any) -> TestClient:
    ctx.auth.create_user("bob", TEST_PASSWORD)
    c = TestClient(app, base_url="http://testserver")  # not entered: its end would close the data
    login(c, "bob")
    return c


def together(*calls: Callable[[], Any]) -> list[Any]:
    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result(timeout=60) for f in [pool.submit(c) for c in calls]]


def meet(monkeypatch: Any, n: int = 2) -> list[int]:
    """Requests look for a stored copy at the same moment, and go on when all have looked. If one cannot come, because the other keeps it
    waiting, the wait ends after ``WAIT`` and does not come back: a barrier that is broken lets everybody through."""
    before, after, looked = threading.Barrier(n), threading.Barrier(n), []
    real = FileStore.same_as

    def wait(b: threading.Barrier) -> None:
        try:
            b.wait(WAIT)
        except threading.BrokenBarrierError:
            pass

    def same_as(*args: Any, **kw: Any) -> Any:
        looked.append(threading.get_ident())
        wait(before)
        found = real(*args, **kw)
        wait(after)
        return found

    monkeypatch.setattr(FileStore, "same_as", same_as)
    return looked


# --- the same document at the same moment (CODEX-01) -----------------------------------------------------------------------------
def test_defect_two_identical_documents_at_the_same_moment_leave_one(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    looked = meet(monkeypatch)
    a, b = together(lambda: once(client, p), lambda: once(client, p, name="other.txt"))
    assert len(looked) == 2, "both requests came to the point in question"
    assert [bytes_of(client, r["id"]) for r in (a, b)] == [TEXT, TEXT]
    [stored] = documents(client, p)
    assert a["id"] == b["id"] == stored["id"] and on_disk(ctx) == [f"{stored['id']}.bin"]
    assert sorted(bool(r.get("already_there")) for r in (a, b)) == [False, True]


def test_many_identical_documents_leave_one_each_time(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    for n in range(12):
        body, start = TEXT + str(n).encode(), threading.Barrier(6)

        def go(body: bytes = body, start: threading.Barrier = start) -> dict[str, Any]:
            start.wait(20)
            return once(client, p, body)

        got = together(*[go] * 6)
        assert len({r["id"] for r in got}) == 1, n
        assert [bytes_of(client, r["id"]) for r in got] == [body] * 6, n
        assert len(documents(client, p)) == len(on_disk(ctx)) == n + 1


def test_defect_the_answer_describes_the_document_that_is_there(app_ctx: Any) -> None:
    client, _ = app_ctx
    p = project(client)
    first = once(client, p, name="first.md", classification="sensitive")
    second = once(client, p, name="second.txt")
    [stored] = documents(client, p)
    assert first == stored and second == {**stored, "already_there": True}


def test_defect_the_stricter_class_wins_whoever_is_first(app_ctx: Any, monkeypatch: Any) -> None:
    client, _ = app_ctx
    p = project(client)
    meet(monkeypatch)
    got = together(lambda: once(client, p, classification="public"), lambda: once(client, p, classification="local_only"))
    [stored] = documents(client, p)
    assert stored["classification"] == "local_only" and {r["id"] for r in got} == {stored["id"]}
    assert [r["classification"] for r in got if r.get("already_there")] == ["local_only"]


def test_defect_a_document_sent_again_as_sensitive_is_sensitive_also_in_the_index(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    fid = once(client, p)["id"]
    asyncio.run(ctx.retrieval.index_project(p))

    def classes() -> list[str]:
        return [ctx.db.scalar("SELECT classification FROM files WHERE id = ?", (fid,)),
                ctx.db.scalar("SELECT classification FROM documents WHERE source_ref = ?", (fid,))]

    assert classes() == ["private", "private"]
    assert once(client, p, classification="sensitive")["classification"] == "sensitive"
    assert classes() == ["sensitive", "sensitive"]
    assert once(client, p, classification="public")["id"] == fid
    assert classes() == ["sensitive", "sensitive"], "and it never becomes less strict"


def test_defect_the_one_document_outlives_a_restart_and_is_found_again(tmp_path: Path, monkeypatch: Any) -> None:
    st = make_settings(tmp_path)
    build_context(st).auth.create_user("alice", TEST_PASSWORD)
    with running(st) as (client, ctx):
        p = project(client)
        meet(monkeypatch)
        a, b = together(lambda: once(client, p), lambda: once(client, p))
    monkeypatch.undo()
    with running(st) as (client, ctx):
        for f in ctx.settings.uploads_dir.iterdir():
            os.utime(f, (1, 1))  # old enough for the clean-up
        ctx.tidy()
        assert bytes_of(client, a["id"]) == bytes_of(client, b["id"]) == TEXT
        assert once(client, p)["id"] == a["id"] and len(documents(client, p)) == 1
        assert asyncio.run(ctx.retrieval.index_project(p))["indexed"] == 1


def test_without_once_every_document_is_stored(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    a, b = together(lambda: ok(send(client, p)), lambda: ok(send(client, p)))
    assert a["id"] != b["id"] and "already_there" not in {**a, **b}
    assert bytes_of(client, a["id"]) == bytes_of(client, b["id"]) == TEXT and len(on_disk(ctx)) == 2
    c = once(client, p)
    assert c["already_there"] and c["id"] in (a["id"], b["id"]) and len(documents(client, p)) == 2, "what is there stays"


def test_the_same_document_in_two_projects_is_two_documents(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    meet(monkeypatch)
    a, b = together(lambda: once(client, p), lambda: once(client, q))
    assert a["id"] != b["id"] and (a["project_id"], b["project_id"]) == (p, q) and not a.get("already_there") and not b.get("already_there")
    ok(client.delete(f"/api/projects/{p}"))
    assert bytes_of(client, a["id"]) == 404 and bytes_of(client, b["id"]) == TEXT and len(on_disk(ctx)) == 1


def test_nobody_is_told_of_the_document_of_someone_else(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    other = bob(client.app, ctx)
    p, q = project(client), project(other)
    meet(monkeypatch)
    a, b = together(lambda: once(client, p), lambda: once(other, q))
    assert a["id"] != b["id"] and not b.get("already_there")
    assert bytes_of(other, a["id"]) == 404 and bytes_of(client, b["id"]) == 404 and bytes_of(other, b["id"]) == TEXT
    assert send(other, p, once="true").status_code == 404, "nor can anybody ask whether another project has it"


def test_an_attachment_is_no_document_of_the_project(app_ctx: Any) -> None:
    client, _ = app_ctx
    p = project(client)
    _, [att] = conversation(client, p, "a.txt")
    doc = once(client, p)
    assert doc["id"] != att and not doc.get("already_there")
    assert not once(client, p, kind="attachment").get("already_there"), "only documents are stored once"


def test_a_document_that_could_not_be_recorded_leaves_nothing_and_can_be_sent_again(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    ctx.db.execute("CREATE TRIGGER refuse BEFORE INSERT ON files BEGIN SELECT RAISE(ABORT, 'refused'); END")
    assert send(client, p, once="true").status_code == 500
    assert on_disk(ctx) == [] and documents(client, p) == []
    ctx.db.execute("DROP TRIGGER refuse")
    a, b = once(client, p), once(client, p)
    assert a["id"] == b["id"] and bytes_of(client, a["id"]) == TEXT and len(on_disk(ctx)) == 1


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_defect_a_record_without_its_content_does_not_stand_for_the_document(app_ctx: Any, damage: str) -> None:
    client, ctx = app_ctx
    p = project(client)
    broken = once(client, p)["id"]
    file = ctx.settings.uploads_dir / f"{broken}.bin"
    file.unlink() if damage == "missing" else file.write_bytes(TEXT.replace(b"23", b"92"))
    good = once(client, p)
    assert not good.get("already_there") and bytes_of(client, good["id"]) == TEXT
    assert {d["id"] for d in documents(client, p)} == {broken, good["id"]}, "the damaged one is not removed behind anybody's back"
    assert once(client, p)["id"] == good["id"]


# --- a conversation goes on in another project (CODEX-02, CLAUDE-037) ------------------------------------------------------------
def test_defect_a_moved_fork_keeps_its_attachments_after_restart_and_restore(tmp_path: Path, monkeypatch: Any) -> None:
    st = make_settings(tmp_path)
    build_context(st).auth.create_user("alice", TEST_PASSWORD)
    one, two = b"The first interval is 23 days.\n", b"The second interval is 41 days.\n"

    def check(client: Any, ctx: Any, where: str) -> None:
        with monkeypatch.context() as m:
            got = heard(ctx, m)
            asked = messages(client, f)[0]
            assert [a["filename"] for a in asked["attachments"]] == ["one.txt", "two.txt"], where
            assert [bytes_of(client, a["id"]) for a in asked["attachments"]] == [one, two], where
            assert again(client, f).status_code == 200, where
            assert "23 days" in got[-1] and "41 days" in got[-1], where
            say(client, f, "And the second alone?", attachment_ids=[b])
            assert "41 days" in got[-1], where

    with running(st) as (client, ctx):
        p, q = project(client), project(client, "Aspen")
        cid = ok(client.post("/api/conversations", json={"provider_id": "simulated", "project_id": p}))["id"]
        where = {"conversation_id": cid, "project_id": p, "kind": "attachment"}
        a, b = (ok(client.post("/api/files", files={"file": (n, x, "text/plain")}, data=where))["id"] for n, x in (("one.txt", one), ("two.txt", two)))
        say(client, cid, attachment_ids=[a, b])
        f = fork(client, cid, q)
        ok(client.delete(f"/api/projects/{p}"))
        check(client, ctx, "at once")
    with running(st) as (client, ctx):
        for x in ctx.settings.uploads_dir.iterdir():
            os.utime(x, (1, 1))
        ctx.tidy()
        check(client, ctx, "after a restart")
    made = backup.run_backup(st)
    assert made["verified"] and not made["problem_count"]
    backup.restore_backup(Path(made["path"]), tmp_path / "new" / "data")
    with running(make_settings(tmp_path / "new"), login_after_restore) as (client, ctx):
        check(client, ctx, "after a restore")
        assert ctx.db.integrity_check() == "ok" and ctx.db.query("PRAGMA foreign_key_check") == []


def test_defect_a_moved_fork_can_ask_again_while_the_original_goes_on(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a, q)
    got = heard(ctx, monkeypatch)
    assert again(client, f).status_code == 200 and "23 days" in got[-1]
    assert again(client, a).status_code == 200 and "23 days" in got[-1]
    assert say(client, f, attachment_ids=[fid]) and say(client, a, attachment_ids=[fid])


def test_defect_when_the_original_moves_the_fork_that_stays_keeps_the_attachment(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a)
    ok(client.patch(f"/api/conversations/{a}", json={"project_id": q}))
    assert again(client, f).status_code == 200 and again(client, a).status_code == 200
    ok(client.delete(f"/api/projects/{q}"))
    assert bytes_of(client, fid) == TEXT and again(client, f).status_code == 200
    ok(client.delete(f"/api/projects/{p}"))
    assert bytes_of(client, fid) == 404 and on_disk(ctx) == []


@pytest.mark.parametrize("last", ["project", "conversation"])
def test_defect_the_attachment_stays_until_its_last_conversation_is_gone(app_ctx: Any, last: str) -> None:
    client, ctx = app_ctx
    p, q, r = project(client), project(client, "Aspen"), project(client, "Rowan")
    a, [fid] = conversation(client, p, "leaf.txt")
    f, g, free = fork(client, a, q), fork(client, a, r), fork(client, a, None)
    for gone in (p, q):
        ok(client.delete(f"/api/projects/{gone}"))
        assert bytes_of(client, fid) == TEXT, "somebody still needs it"
    assert client.get(f"/api/conversations/{f}").status_code == 404
    ok(client.delete(f"/api/conversations/{free}"))
    assert bytes_of(client, fid) == TEXT and again(client, g).status_code == 200
    ok(client.delete(f"/api/projects/{r}" if last == "project" else f"/api/conversations/{g}"))
    assert bytes_of(client, fid) == 404 and ctx.db.scalar("SELECT COUNT(*) FROM files") == 0 and on_disk(ctx) == []


@pytest.mark.parametrize("began_in_a_project", [True, False])
def test_defect_an_attachment_goes_with_the_project_of_its_last_conversation(app_ctx: Any, began_in_a_project: bool) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p if began_in_a_project else None, "leaf.txt")
    f = fork(client, a, q)
    assert ok(client.delete(f"/api/conversations/{a}"))["attachments"] == 0
    assert bytes_of(client, fid) == TEXT and again(client, f).status_code == 200
    ok(client.delete(f"/api/projects/{q}"))
    assert ctx.db.scalar("SELECT COUNT(*) FROM files") == 0 and on_disk(ctx) == [], "nobody could have reached it any more"


def test_an_earlier_version_of_a_question_still_needs_its_attachment(app_ctx: Any) -> None:
    client, _ = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a, None)
    ok(client.post(f"/api/messages/{messages(client, f)[0]['id']}/edit", json={"content": "Without it?", "stream": False, "attachment_ids": []}))
    ok(client.patch(f"/api/conversations/{f}", json={"project_id": q}))
    ok(client.delete(f"/api/conversations/{a}"))
    assert bytes_of(client, fid) == TEXT


def test_a_project_still_takes_its_own_files_along(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    conversation(client, p, "leaf.txt")
    once(client, p)
    keep, [kept] = conversation(client, q, "leaf.txt")
    ok(client.delete(f"/api/projects/{p}"))
    assert on_disk(ctx) == [f"{kept}.bin"] and again(client, keep).status_code == 200


def test_defect_a_document_that_was_attached_stays_with_the_fork_and_is_no_document_there(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    doc = once(client, p)["id"]
    a, _ = conversation(client, p)
    say(client, a, attachment_ids=[doc])
    f = fork(client, a, q)
    ok(client.delete(f"/api/projects/{p}"))
    assert bytes_of(client, doc) == TEXT and say(client, f, attachment_ids=[doc])
    asyncio.run(ctx.retrieval.index_project(q))
    assert ok(client.post(f"/api/projects/{q}/search", json={"query": "maplequartz", "mode": "keyword"}))["results"] == []
    assert ok(client.get(f"/api/projects/{q}/documents"))["items"] == []


# --- who may use what ------------------------------------------------------------------------------------------------------------
def asks_with(client: Any, pid: str, fid: str) -> int:
    """The answer to a question about this attachment in another conversation, which has one of its own whose name contains the same id."""
    c, _ = conversation(client, pid, f"{fid}.txt")
    return int(client.post(f"/api/conversations/{c}/messages", json={"content": "x", "stream": False, "attachment_ids": [fid]}).status_code)


def test_another_conversation_cannot_use_an_attachment_of_another_project(app_ctx: Any) -> None:
    client, _ = app_ctx
    p, q, r = project(client), project(client, "Aspen"), project(client, "Rowan")
    a, [fid] = conversation(client, p, "leaf.txt")
    fork(client, a, q)
    assert [asks_with(client, x, fid) for x in (p, q, r)] == [200, 403, 403]


def test_defect_an_attachment_belongs_to_the_project_of_the_conversation_that_is_left(app_ctx: Any) -> None:
    client, _ = app_ctx
    p, q, r = project(client), project(client, "Aspen"), project(client, "Rowan")
    a, [fid] = conversation(client, p, "leaf.txt")
    fork(client, a, q)
    ok(client.delete(f"/api/projects/{p}"))
    assert [asks_with(client, x, fid) for x in (q, r)] == [200, 403]


def test_someone_else_gets_nothing_of_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a, q)
    other = bob(client.app, ctx)
    mine, _ = conversation(other, project(other), "own.txt")
    for _ in range(2):
        assert bytes_of(other, fid) == 404 and other.get(f"/api/files/{fid}/text").status_code == 404 and other.delete(f"/api/files/{fid}").status_code == 404
        assert other.post(f"/api/conversations/{mine}/messages", json={"content": "x", "stream": False, "attachment_ids": [fid]}).status_code == 404
        assert again(other, f).status_code == 404 and other.delete(f"/api/projects/{q}").status_code == 404
        if ctx.db.scalar("SELECT COUNT(*) FROM projects WHERE id = ?", (p,)):
            ok(client.delete(f"/api/projects/{p}"))
    # A message of another account that names the file keeps nothing alive.
    ctx.db.execute("UPDATE messages SET attachments_json = ? WHERE conversation_id = ? AND role = 'user'", (json.dumps([{"id": fid}]), mine))
    ok(client.delete(f"/api/projects/{q}"))
    assert ctx.db.scalar("SELECT COUNT(*) FROM files WHERE id = ?", (fid,)) == 0


@pytest.mark.parametrize("how", ["project deleted", "conversation deleted", "moved"])
def test_defect_an_attachment_takes_the_protection_of_its_project_along(app_ctx: Any, how: str) -> None:
    client, _ = app_ctx
    p, q = project(client), project(client, "Aspen", classification="public")
    a, [fid] = conversation(client, p, "leaf.txt")
    ok(client.patch(f"/api/projects/{p}", json={"classification": "sensitive"}))  # after the file was stored as private
    if how == "moved":
        ok(client.patch(f"/api/conversations/{a}", json={"project_id": q}))
    else:
        f = fork(client, a, q)
        assert say(client, f, attachment_ids=[fid])["classification"] == "sensitive"
        ok(client.delete(f"/api/projects/{p}" if how.startswith("project") else f"/api/conversations/{a}"))
    new, _ = conversation(client, q, classification="public")
    assert say(client, new, attachment_ids=[fid])["classification"] == "sensitive"


def test_defect_a_fork_that_asks_again_is_bound_by_the_class_that_the_project_has_now(app_ctx: Any) -> None:
    client, _ = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a, q)
    ok(client.patch(f"/api/projects/{p}", json={"classification": "local_only"}))
    assert say(client, f, attachment_ids=[fid])["classification"] == "local_only"


def test_an_attachment_that_stays_in_its_project_keeps_its_own_class(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    a, [fid] = conversation(client, p, "leaf.txt")
    f = fork(client, a)
    ok(client.patch(f"/api/projects/{p}", json={"classification": "sensitive"}))
    ok(client.delete(f"/api/conversations/{a}"))
    row = ctx.db.one("SELECT conversation_id, project_id, classification FROM files WHERE id = ?", (fid,))
    assert tuple(row) == (f, p, "private") and again(client, f).json()["classification"] == "sensitive"


# --- operations that fail --------------------------------------------------------------------------------------------------------
def test_a_deletion_that_fails_changes_nothing_and_can_be_repeated(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [fid] = conversation(client, p, "leaf.txt")
    lone, [own] = conversation(client, p, "own.txt")
    doc = once(client, p)["id"]
    f = fork(client, a, q)

    def state() -> list[Any]:
        return [[tuple(r) for r in ctx.db.query(f"SELECT * FROM {t} ORDER BY id")] for t in ("files", "conversations", "messages", "projects")] + [on_disk(ctx)]  # noqa: S608

    before = state()
    for table, route in (("projects", f"projects/{p}"), ("conversations", f"conversations/{lone}"), ("conversations", f"conversations/{a}")):
        ctx.db.execute(f"CREATE TRIGGER refuse BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'refused'); END")
        assert client.delete(f"/api/{route}").status_code == 500
        ctx.db.execute("DROP TRIGGER refuse")
        assert state() == before, route
    ok(client.delete(f"/api/projects/{p}"))
    assert [bytes_of(client, x) for x in (own, doc)] == [404, 404]
    assert on_disk(ctx) == [f"{fid}.bin"] and again(client, f).status_code == 200


@pytest.mark.parametrize("what", ["project", "conversation"])
def test_defect_files_that_an_interrupted_deletion_left_are_cleaned_up_later(tmp_path: Path, monkeypatch: Any, what: str) -> None:
    st = make_settings(tmp_path)
    build_context(st).auth.create_user("alice", TEST_PASSWORD)
    with running(st) as (client, ctx):
        p, q = project(client), project(client, "Aspen")
        a, [shared] = conversation(client, p, "leaf.txt")
        f = fork(client, a, q)
        say(client, a, attachment_ids=[ok(send(client, p, name=f"{n}.txt", kind="attachment", conversation_id=a))["id"] for n in range(2)])
        real = Path.unlink

        def unlink(self: Path, *args: Any, **kw: Any) -> None:
            if self.parent == ctx.settings.uploads_dir:
                raise KeyboardInterrupt  # the process ends here
            real(self, *args, **kw)

        with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
            m.setattr(Path, "unlink", unlink)
            delete = routes_chat.delete_project if what == "project" else routes_chat.delete_conversation
            delete(p if what == "project" else a, SimpleNamespace(app=client.app), ctx.auth.authenticate("alice", TEST_PASSWORD))  # type: ignore[arg-type]
    with running(st) as (client, ctx):
        assert client.get(f"/api/{what}s/{p if what == 'project' else a}").status_code == 404
        for x in ctx.settings.uploads_dir.iterdir():
            os.utime(x, (1, 1))
        ctx.tidy()
        assert on_disk(ctx) == [f"{shared}.bin"] and ctx.db.scalar("SELECT COUNT(*) FROM files") == 1
        assert bytes_of(client, shared) == TEXT and again(client, f).status_code == 200


# --- data of earlier versions, and what is gone already --------------------------------------------------------------------------
def test_defect_records_as_rc9_left_them_are_understood(app_ctx: Any) -> None:
    """RC9 gave the attachment of a deleted conversation to the fork, but left it in the project of the deleted one, or in none."""
    client, ctx = app_ctx
    p, q, r = project(client), project(client, "Aspen"), project(client, "Rowan")
    a, [one, two] = conversation(client, p, "1.txt", "2.txt")
    f = fork(client, a, q)
    unsent = ok(send(client, q, name="4.txt", kind="attachment", conversation_id=f))["id"]
    ctx.db.execute("UPDATE files SET project_id = ? WHERE id = ?", (p, unsent))
    ok(client.delete(f"/api/conversations/{a}"))
    ctx.db.execute("UPDATE files SET conversation_id = ?, project_id = ? WHERE id = ?", (f, p, one))
    ctx.db.execute("UPDATE files SET conversation_id = ?, project_id = NULL WHERE id = ?", (f, two))
    stray, [lost] = conversation(client, r, "3.txt")
    ctx.db.execute("UPDATE files SET conversation_id = NULL, project_id = NULL WHERE id = ?", (lost,))
    ok(client.delete(f"/api/projects/{p}"))
    assert [bytes_of(client, x) for x in (one, two, unsent)] == [TEXT] * 3 and again(client, f).status_code == 200
    ok(client.delete(f"/api/projects/{q}"))
    assert [bytes_of(client, x) for x in (one, two, unsent, lost)] == [404, 404, 404, TEXT]
    ctx.db.execute("DELETE FROM conversations WHERE id = ?", (stray,))
    ok(client.delete(f"/api/projects/{r}"))
    assert bytes_of(client, lost) == TEXT, "a file that belongs to nothing is not removed unasked; its owner still sees it"
    assert [x["id"] for x in ok(client.get("/api/files"))] == [lost]


def test_defect_content_that_is_gone_is_reported_as_gone(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    a, [unlucky, deleted] = conversation(client, p, "unlucky.txt", "deleted.txt")
    f = fork(client, a, q)
    (ctx.settings.uploads_dir / f"{unlucky}.bin").unlink()
    ctx.db.execute("DELETE FROM files WHERE id = ?", (deleted,))
    ok(client.delete(f"/api/projects/{p}"))
    r = client.get(f"/api/files/{unlucky}/content")
    assert r.status_code == 404 and "no longer" in r.json()["detail"]
    assert ctx.db.scalar("SELECT conversation_id FROM files WHERE id = ?", (unlucky,)) == f, "its record stays: name, size and checksum are known"
    assert client.get(f"/api/files/{deleted}/content").status_code == 404
    assert [x["filename"] for x in messages(client, f)[0]["attachments"]] == ["unlucky.txt", "deleted.txt"]
    got = heard(ctx, monkeypatch)
    say(client, f, "and now?")
    assert "attachment unlucky.txt is no longer available" in got[-1] and "attachment deleted.txt is no longer available" in got[-1]
    assert again(client, f).status_code == 200
    assert client.post(f"/api/conversations/{f}/messages", json={"content": "x", "stream": False, "attachment_ids": [deleted]}).status_code == 404


# --- the first use in another conversation, while the first one is deleted (RC10D1-R1) ---------------------------------------------
def in_thread(what: Callable[[], Any], wait: float = 20) -> Any:
    """Somebody else's request, on a connection of its own. ``wait``: how long to stay for it; it goes on by itself."""
    pool = ThreadPoolExecutor(1)
    f = pool.submit(what)
    pool.shutdown(wait=False)
    with suppress(TimeoutError):
        f.result(timeout=wait)
    return f


def deletion(client: Any, ctx: Any, what: str, key: str) -> Callable[[], Any]:
    """Deletes a project or a conversation without the event loop, which is busy with the question."""
    user = ctx.auth.authenticate("alice", TEST_PASSWORD)
    delete = routes_chat.delete_project if what == "project" else routes_chat.delete_conversation
    return lambda: delete(key, SimpleNamespace(app=client.app), user)  # type: ignore[arg-type]


def just_once(monkeypatch: Any, where: Any, name: str, event: Callable[[], Any], *, before: bool = False) -> list[str]:
    """``event`` happens when this part of the application is reached for the first time: before it, or when it is done."""
    real, seen = getattr(where, name), []

    def happen() -> None:
        if not seen:
            seen.append(name)
            event()

    if inspect.iscoroutinefunction(real):
        async def step(*args: Any, **kw: Any) -> Any:
            if before:
                happen()
            out = await real(*args, **kw)
            happen()
            return out
    else:
        def step(*args: Any, **kw: Any) -> Any:  # type: ignore[misc]
            if before:
                happen()
            out = real(*args, **kw)
            happen()
            return out
    monkeypatch.setattr(where, name, step)
    return seen


def everything_fits(client: Any, ctx: Any) -> None:
    """Every stored message names files that are there, and nothing is left that waits for an answer."""
    named = {r[0] for r in ctx.db.query("SELECT json_extract(a.value, '$.id') FROM messages m, json_each(m.attachments_json) a")}
    assert named <= {r[0] for r in ctx.db.query("SELECT id FROM files")}, "a message names a file that is gone"
    assert {f"{r[0]}.bin" for r in ctx.db.query("SELECT id FROM files")} == set(on_disk(ctx))
    assert ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE status = 'streaming'") == 0
    assert ctx.generations.active() == [] and ctx.generations._searching == []
    assert ctx.db.query("PRAGMA foreign_key_check") == []


def two_conversations(client: Any, what: str = "conversation") -> tuple[str, str, str]:
    """(what is deleted, the attachment in it, another conversation with one question that has never used the attachment)"""
    p, q = project(client), project(client, "Aspen")
    first = ok(client.post("/api/conversations", json={"provider_id": "simulated", "project_id": p}))["id"]
    # Without a project of its own: then a conversation of another project may use it, and can stay when this project is deleted.
    fid = ok(client.post("/api/files", files={"file": ("leaf.txt", TEXT, "text/plain")}, data={"conversation_id": first}))["id"]
    say(client, first, attachment_ids=[fid])
    other = ok(client.post("/api/conversations", json={"provider_id": "simulated", "project_id": q}))["id"]
    say(client, other, "Hello?")
    return (p if what == "project" else first), fid, other


def ask(client: Any, how: str, cid: str, fid: str, **kw: Any) -> Any:
    """Each way in which a question can bring an attachment into a conversation."""
    body = {"content": "What is the interval?", "stream": False, "attachment_ids": [fid], **kw}
    if how == "edit":
        return client.post(f"/api/messages/{messages(client, cid)[0]['id']}/edit", json=body)
    return client.post(f"/api/conversations/{cid}/{'regenerate' if how == 'ask again' else 'messages'}", json=body)


def stored(ctx: Any, cid: str) -> list[Any]:
    return [tuple(r) for r in ctx.db.query("SELECT * FROM messages WHERE conversation_id = ? ORDER BY rowid", (cid,))]


@pytest.mark.parametrize("what", ["conversation", "project"])
@pytest.mark.parametrize("how", ["send", "edit", "ask again"])
def test_defect_a_question_whose_attachment_is_deleted_first_is_refused_whole(app_ctx: Any, monkeypatch: Any, how: str, what: str) -> None:
    client, ctx = app_ctx
    gone, fid, other = two_conversations(client, what)
    before, got = stored(ctx, other), heard(ctx, monkeypatch)
    with monkeypatch.context() as m:
        seen = just_once(m, ChatService, "_prepare", lambda: in_thread(deletion(client, ctx, what, gone)).result())
        r = ask(client, how, other, fid, request_id="r1")
    assert seen and r.status_code == 409 and "leaf.txt" in r.text and "not stored" in r.text, r.text
    assert stored(ctx, other) == before and got == [], "no message, no earlier version, no request to a model"
    assert bytes_of(client, fid) == 404 and ok(client.get(f"/api/conversations/{other}"))["searching"] == []
    everything_fits(client, ctx)
    assert ask(client, how, other, fid, attachment_ids=[]).status_code == 200
    assert len(messages(client, other)) == (4 if how == "send" else 2), "asked again without it: one question and one answer"
    everything_fits(client, ctx)


@pytest.mark.parametrize("what", ["conversation", "project"])
@pytest.mark.parametrize("how", ["send", "edit", "ask again"])
def test_a_question_that_is_stored_first_keeps_its_attachment(app_ctx: Any, monkeypatch: Any, how: str, what: str) -> None:
    client, ctx = app_ctx
    gone, fid, other = two_conversations(client, what)
    got = heard(ctx, monkeypatch)
    with monkeypatch.context() as m:  # stored, and no model asked yet
        seen = just_once(m, ChatService, "_run", lambda: in_thread(deletion(client, ctx, what, gone)).result(), before=True)
        r = ask(client, how, other, fid)
    assert seen and r.status_code == 200 and "23 days" in got[-1]
    assert client.get(f"/api/{what}s/{gone}").status_code == 404
    assert ctx.db.scalar("SELECT conversation_id FROM files WHERE id = ?", (fid,)) == other and bytes_of(client, fid) == TEXT
    assert again(client, other).status_code == 200 and "23 days" in got[-1]
    everything_fits(client, ctx)
    ok(client.delete(f"/api/conversations/{other}"))
    assert on_disk(ctx) == []


def test_a_deletion_waits_for_a_question_that_is_being_stored(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    gone, fid, other = two_conversations(client)
    waiting: list[Any] = []
    with monkeypatch.context() as m:
        # The attachment was looked at, and the message is not stored yet: the deletion must not come between the two.
        just_once(m, ChatService, "_insert_user_message", lambda: waiting.append(in_thread(deletion(client, ctx, "conversation", gone), 0.5)), before=True)
        r = ask(client, "send", other, fid)
        waiting[0].result(timeout=20)
    assert r.status_code == 200 and bytes_of(client, fid) == TEXT and again(client, other).status_code == 200
    everything_fits(client, ctx)


def test_defect_a_question_waits_for_a_deletion_that_has_begun(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    gone, fid, other = two_conversations(client)
    before, inside, go_on, waiting = stored(ctx, other), threading.Event(), threading.Event(), []

    def halfway() -> None:  # the record is deleted, but not for good
        inside.set()
        go_on.wait(20)

    def begin() -> None:
        waiting.append(in_thread(deletion(client, ctx, "conversation", gone), 0))
        assert inside.wait(20)
        threading.Timer(0.5, go_on.set).start()

    with monkeypatch.context() as m:
        just_once(m, FileStore, "release", halfway)
        just_once(m, ChatService, "_prepare", begin)
        r = ask(client, "send", other, fid)
        waiting[0].result(timeout=20)
    assert r.status_code == 409 and stored(ctx, other) == before and bytes_of(client, fid) == 404
    everything_fits(client, ctx)


def test_whoever_is_first_no_message_names_a_file_that_is_gone(app_ctx: Any) -> None:
    client, ctx = app_ctx
    seen = set()
    for n in range(12):
        gone, fid, other = two_conversations(client)
        start = threading.Barrier(2)

        def question(start: threading.Barrier = start, other: str = other, fid: str = fid) -> Any:
            start.wait(20)
            return ask(client, "send", other, fid)

        def delete(start: threading.Barrier = start, gone: str = gone, late: float = n % 4 * 0.004) -> Any:
            start.wait(20)
            time.sleep(late)
            return client.delete(f"/api/conversations/{gone}")

        r, d = together(question, delete)
        assert d.status_code == 200 and r.status_code in (200, 404, 409), r.text
        assert (bytes_of(client, fid) == TEXT) == (r.status_code == 200) and len(messages(client, other)) == (4 if r.status_code == 200 else 2)
        everything_fits(client, ctx)
        seen.add(r.status_code)
    assert seen


# --- a question that nobody may answer is stored, too ---------------------------------------------------------------------------------
def nobody_may(ctx: Any, client: Any, when: str) -> tuple[str, str, str]:
    """A question that is refused at once, or only when the passages have been found: they are stricter than the question."""
    ctx.providers.upsert(ProviderConfig(id="open", kind="simulated", display_name="open", locality="local", approved_classifications=["public", "private"]))
    gone, fid, _ = two_conversations(client)
    q = project(client, "Rowan")
    if when == "after the search":
        once(client, q, b"The maplequartz drill turns at 40 rpm.\n", classification="sensitive")
        asyncio.run(ctx.retrieval.index_project(q))
    other = ok(client.post("/api/conversations", json={"provider_id": "open", "project_id": q,
                                                      "classification": "sensitive" if when == "at once" else "private"}))["id"]
    return gone, fid, other


@pytest.mark.parametrize("when", ["at once", "after the search"])
def test_defect_a_refused_question_does_not_name_a_deleted_attachment(app_ctx: Any, monkeypatch: Any, when: str) -> None:
    client, ctx = app_ctx
    gone, fid, other = nobody_may(ctx, client, when)
    with monkeypatch.context() as m:
        event = lambda: in_thread(deletion(client, ctx, "conversation", gone)).result()  # noqa: E731
        seen = just_once(m, ctx.providers, "route", event, before=True) if when == "at once" else just_once(m, ctx.retrieval, "search", event)
        r = ask(client, "send", other, fid, content="How fast does the maplequartz drill turn?")
    assert seen and r.status_code == 409 and "leaf.txt" in r.text and "not stored" in r.text, r.text
    assert stored(ctx, other) == []
    everything_fits(client, ctx)


@pytest.mark.parametrize("when", ["at once", "after the search"])
def test_a_refused_question_is_stored_once_and_keeps_its_attachment(app_ctx: Any, when: str) -> None:
    client, ctx = app_ctx
    gone, fid, other = nobody_may(ctx, client, when)
    r = ask(client, "send", other, fid, content="How fast does the maplequartz drill turn?")
    assert r.status_code == 409 and r.json()["detail"]["reasons"]
    [m] = messages(client, other)
    assert m["role"] == "user" and [a["id"] for a in m["attachments"]] == [fid]
    ok(client.delete(f"/api/conversations/{gone}"))
    assert bytes_of(client, fid) == TEXT
    everything_fits(client, ctx)
    before = stored(ctx, other)
    assert ask(client, "edit", other, fid).status_code == 409 and stored(ctx, other) == before, "a refused change leaves the question as it was"


# --- what holds at the moment in which the question is stored -------------------------------------------------------------------------
@pytest.mark.parametrize("change", ["file moved", "conversation moved", "project stricter", "file stricter", "conversation stricter", "file of someone else"])
def test_defect_what_was_allowed_before_is_checked_again(app_ctx: Any, monkeypatch: Any, change: str) -> None:
    client, ctx = app_ctx
    p, q = project(client), project(client, "Aspen")
    first, [fid] = conversation(client, p, "leaf.txt")
    other, _ = conversation(client, p)
    bob_id = ctx.auth.create_user("bob", TEST_PASSWORD).id

    def happen() -> None:
        chat = ctx.chat.conversations
        if change.endswith("moved"):
            chat.move(ctx.chat.get_conversation(ctx.auth.authenticate("alice", TEST_PASSWORD).id, first if change.startswith("file") else other), {"id": q})
        elif change == "file of someone else":
            ctx.db.execute("UPDATE files SET owner_id = ? WHERE id = ?", (bob_id, fid))
        else:
            table, key = {"project": ("projects", p), "file": ("files", fid), "conversation": ("conversations", other)}[change.split()[0]]
            ctx.db.execute(f"UPDATE {table} SET classification = 'local_only' WHERE id = ?", (key,))  # noqa: S608

    before, got = stored(ctx, other), heard(ctx, monkeypatch)
    with monkeypatch.context() as m:
        just_once(m, ChatService, "_prepare", lambda: in_thread(happen).result())
        r = ask(client, "send", other, fid)
    assert r.status_code == 409 and "not stored" in r.text, r.text
    assert stored(ctx, other) == before and got == []
    everything_fits(client, ctx)
    r = ask(client, "send", other, fid)
    assert (r.status_code, r.json().get("classification")) == ((200, "local_only") if change.endswith("stricter") else (404 if "else" in change else 403, None))


def test_an_attachment_that_only_changes_its_conversation_can_be_used(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    first, [fid] = conversation(client, p, "leaf.txt")
    heir, (other, _) = fork(client, first), conversation(client, p)
    with monkeypatch.context() as m:
        just_once(m, ChatService, "_prepare", lambda: in_thread(deletion(client, ctx, "conversation", first)).result())
        assert ask(client, "send", other, fid).status_code == 200
    ok(client.delete(f"/api/conversations/{heir}"))
    assert bytes_of(client, fid) == TEXT and again(client, other).status_code == 200
    everything_fits(client, ctx)


# --- storing a question fails, or the original of a fork disappears ----------------------------------------------------------------------
@pytest.mark.parametrize("how", ["send", "edit", "ask again"])
@pytest.mark.parametrize("table", ["INSERT ON messages", "UPDATE ON conversations", "UPDATE ON project_memory"])
def test_defect_a_question_is_stored_with_all_that_belongs_to_it_or_not_at_all(app_ctx: Any, monkeypatch: Any, table: str, how: str) -> None:
    client, ctx = app_ctx
    _, fid, other = two_conversations(client)
    q = ok(client.get(f"/api/conversations/{other}"))["project_id"]
    ok(client.post(f"/api/projects/{q}/memory", json={"kind": "convention", "text": "The interval is given in days."}))
    before, got = stored(ctx, other), heard(ctx, monkeypatch)
    only = " WHEN NEW.role = 'assistant'" if "messages" in table else ""
    ctx.db.execute(f"CREATE TRIGGER refuse BEFORE {table}{only} BEGIN SELECT RAISE(ABORT, 'refused'); END")
    assert ask(client, how, other, fid).status_code == 500
    ctx.db.execute("DROP TRIGGER refuse")
    assert stored(ctx, other) == before and got == []
    everything_fits(client, ctx)
    assert ask(client, how, other, fid).status_code == 200 and len(messages(client, other)) == (4 if how == "send" else 2)
    everything_fits(client, ctx)


def test_defect_a_fork_is_whole_or_refused_when_the_original_is_deleted(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p = project(client)
    first, [fid] = conversation(client, p, "leaf.txt")
    last = messages(client, first)[-1]["id"]
    waiting: list[Any] = []
    with monkeypatch.context() as m:  # the messages have been read; the copy gets its name
        just_once(m, conversations, "new_id", lambda: waiting.append(in_thread(deletion(client, ctx, "conversation", first), 0.5)))
        r = client.post(f"/api/messages/{last}/fork")
        waiting[0].result(timeout=20)
    assert r.status_code in (200, 404), r.text
    assert (bytes_of(client, fid) == TEXT) == (r.status_code == 200)
    everything_fits(client, ctx)
    assert client.post(f"/api/messages/{last}/fork").status_code == 404
