"""A request that the storage stops is reported as what it is (CLAUDE-043, CODEX-07), at every step at which it can be stopped.

``test_defect_…``: fails on RC10D.2B (docs/rc10d2c/DRILLS.md says with what)."""

from __future__ import annotations

import errno
import io
import json
import os
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from airag.workspace import safefs
from rc10d2c_tools import Faults, audits, caught_up, difference, says, stored


def ok(r: Any) -> Any:
    assert r.status_code < 300, r.text
    return r.json()


def _project(c: Any) -> str:
    return str(ok(c.post("/api/projects", json={"name": "p"}))["id"])


def _with_files(c: Any) -> dict[str, str]:
    p = _project(c)
    for path, text in {"a.py": "a = 1\n", "b.py": "b = 1\n", "d/c.py": "c = 1\n"}.items():
        ok(c.put(f"/api/projects/{p}/files/content", json={"path": path, "content": text}))
    return {"p": p}


def _proposed(c: Any) -> dict[str, str]:
    s = _with_files(c)
    s["id"] = ok(c.post(f"/api/projects/{s['p']}/patches", json={"edits": {"a.py": "a = 2\n", "b.py": None, "n/e.py": "e = 1\n"}}))["id"]
    return s


def _applied(c: Any) -> dict[str, str]:
    s = _proposed(c)
    ok(c.post(f"/api/projects/{s['p']}/patches/{s['id']}/decision", json={"approve": True}))
    return s


def _upload(c: Any, p: str, name: str, text: str) -> Any:
    return c.post("/api/files", files={"file": (name, text.encode())}, data={"project_id": p, "kind": "document"})


def _documents(c: Any) -> dict[str, str]:
    p = _project(c)
    old, new = (ok(_upload(c, p, n, f"The {n} valve is opened at 23 bar.\n"))["id"] for n in ("one.md", "two.md"))
    ok(c.post(f"/api/projects/{p}/index"))
    return {"p": p, "old": old, "new": new}


def _talk(c: Any) -> dict[str, str]:
    p = _project(c)
    cid = ok(c.post("/api/conversations", json={"title": "t", "project_id": p, "provider_id": "simulated"}))["id"]
    m = ok(c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False, "use_retrieval": False, "grounding": "general"}))
    return {"p": p, "cid": cid, "m": m["message_id"], "q": m["user_message_id"]}


def _zip() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in ("a.py", "x/y.py", "z.py"):
            z.writestr(n, f"{n} from the archive\n")
    return out.getvalue()


def _base(s: dict[str, str]) -> str:
    return f"/api/projects/{s['p']}"


# name -> (what is there before, the request)
REQUESTS: dict[str, tuple[Callable[[Any], dict[str, str]], Callable[[Any, dict[str, str]], Any]]] = {
    "project": (lambda c: {}, lambda c, s: c.post("/api/projects", json={"name": "new"})),
    "sample project": (lambda c: {}, lambda c, s: c.post("/api/projects/sample")),
    "project settings": (_with_files, lambda c, s: c.patch(_base(s), json={"name": "other", "description": "d"})),
    "project deletion": (_documents, lambda c, s: c.delete(_base(s))),
    "file": (_with_files, lambda c, s: c.put(f"{_base(s)}/files/content", json={"path": "a.py", "content": "a = 3\n"})),
    "new file in a new folder": (_with_files, lambda c, s: c.put(f"{_base(s)}/files/content", json={"path": "q/r/s.py", "content": "s\n"})),
    "folder": (_with_files, lambda c, s: c.post(f"{_base(s)}/files/mkdir", json={"path": "k/l"})),
    "rename": (_with_files, lambda c, s: c.post(f"{_base(s)}/files/rename", json={"src": "a.py", "dst": "m/a2.py"})),
    "deletion of a folder": (_with_files, lambda c, s: c.post(f"{_base(s)}/files/delete", json={"path": "d"})),
    "file upload": (_with_files, lambda c, s: c.post(f"{_base(s)}/files/upload", files={"file": ("u.bin", b"\0\1\2")})),
    "archive": (_with_files, lambda c, s: c.post(f"{_base(s)}/archive/import", files={"file": ("x.zip", _zip())}, data={"overwrite": "true"})),
    "proposal": (_with_files, lambda c, s: c.post(f"{_base(s)}/patches", json={"edits": {"a.py": "a = 2\n"}})),
    "patch": (_proposed, lambda c, s: c.post(f"{_base(s)}/patches/{s['id']}/decision", json={"approve": True})),
    "refusal of a patch": (_proposed, lambda c, s: c.post(f"{_base(s)}/patches/{s['id']}/decision", json={"approve": False})),
    "undoing a patch": (_applied, lambda c, s: c.post(f"{_base(s)}/patches/{s['id']}/revert")),
    "document": (lambda c: {"p": _project(c)}, lambda c, s: _upload(c, s["p"], "n.md", "text\n")),
    "document deletion": (_documents, lambda c, s: c.delete(f"/api/files/{s['old']}")),
    "document replacement": (_documents, lambda c, s: c.post(f"{_base(s)}/documents/replace", json={"old": s["old"], "new": s["new"]})),
    "conversation": (lambda c: {"p": _project(c)}, lambda c, s: c.post("/api/conversations", json={"title": "x", "project_id": s["p"]})),
    "conversation settings": (_talk, lambda c, s: c.patch(f"/api/conversations/{s['cid']}", json={"title": "y", "pinned": True, "project_id": None})),
    "conversation deletion": (_talk, lambda c, s: c.delete(f"/api/conversations/{s['cid']}")),
    "message deletion": (_talk, lambda c, s: c.delete(f"/api/messages/{s['m']}")),
    "going on elsewhere": (_talk, lambda c, s: c.post(f"/api/messages/{s['m']}/fork")),
}
# Uploading the sample twice is refused with a word about the first one, and so on: a repetition after "nothing was changed" has to do exactly what one
# undisturbed request does.


def _rows(before: dict[str, Any], after: dict[str, Any]) -> dict[str, int]:
    """How many more there are of everything. (A setting is replaced, not added; the first deletion leaves a note there for the search index.)"""
    return {t: len(after[t]) - len(before[t]) for t in before if t not in ("files", "settings") and len(after[t]) != len(before[t])} | {
        d: len(after["files"][d]) - len(before["files"][d]) for d in before["files"] if len(after["files"][d]) != len(before["files"][d])}


@pytest.mark.parametrize("kind", ["full", "io"])
@pytest.mark.parametrize("name", REQUESTS)
def test_defect_every_step_that_fails_is_reported_as_what_it_is(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, name: str, kind: str) -> None:
    """One step after the other fails, and with it everything after it that needs room. Whatever the answer claims is compared with the data."""
    c, ctx = app_ctx
    data, (prepare, request) = ctx.settings.data_dir, REQUESTS[name]
    state = prepare(c)
    was = stored(data)
    ok(request(c, state))
    clean = _rows(was, stored(data))
    faults, wrong, seen = Faults(ctx, monkeypatch), [], []
    for step in range(1, 200):
        state = prepare(c)
        before = stored(data)
        with faults.armed(step, kind):
            r = request(c, state)
        if not faults.hit:
            break
        claim, where = says(r), f"{step} ({faults.steps[step - 1]})"
        seen.append(claim)
        caught_up(ctx)
        after = stored(data)
        changed = difference(before, after)
        if claim == "nothing" and changed:
            wrong.append(f"{where}: it says that nothing was changed, but: {changed}")
        elif claim == "done" and _rows(before, after) != clean:
            wrong.append(f"{where}: it says done, but {_rows(before, after)} is not {clean}")
        elif claim == "?":
            wrong.append(f"{where}: {r.status_code} {r.text[:150]} does not say what has happened")
        elif claim == "nothing":
            again = request(c, state)
            if again.status_code >= 300 or _rows(before, stored(data)) != clean:
                wrong.append(f"{where}: repeating it gives {again.status_code} {again.text[:100]} and {_rows(before, stored(data))} instead of {clean}")
    else:
        pytest.fail("no end")
    assert seen and not wrong, "\n".join(wrong)
    assert ctx.db.scalar("SELECT COUNT(*) FROM patches WHERE status = 'applying'") == 0


def test_defect_a_project_is_not_there_when_its_creation_was_refused(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """CODEX-07: 507 after the project was stored, and a second one after the repetition."""
    c, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    with faults.armed(only="INTO audit_log"):
        r = c.post("/api/projects", json={"name": "once"})
    assert r.status_code == 507 and r.json()["outcome"] == "rejected" and "Nothing was changed" in r.json()["detail"]
    assert ok(c.get("/api/projects")) == [] and not list(ctx.settings.workspaces_dir.iterdir())
    ok(c.post("/api/projects", json={"name": "once"}))
    assert [p["name"] for p in ok(c.get("/api/projects"))] == ["once"] and audits(ctx, "project_created") == 1


def test_defect_what_is_done_is_not_reported_as_failed_because_its_audit_entry_is_missing(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLAUDE-043. A file cannot be taken back by a transaction: what was asked for is done, and the answer says so and what is missing."""
    c, ctx = app_ctx
    p = _with_files(c)["p"]
    faults = Faults(ctx, monkeypatch)
    had = audits(ctx, "file_written")
    with faults.armed(only="INTO audit_log"):
        r = c.put(f"/api/projects/{p}/files/content", json={"path": "a.py", "content": "a = 9\n"})
    assert r.status_code == 200 and r.headers["X-AIRAG-Incomplete"] == "audit"
    assert ok(c.get(f"/api/projects/{p}/files/content", params={"path": "a.py"}))["content"] == "a = 9\n"
    assert audits(ctx, "file_written") == had and len(ctx.db.unaudited) == 1, "the entry is not lost: it waits"
    at = ctx.db.unaudited[0][0]
    ctx.catch_up()
    assert audits(ctx, "file_written") == had + 1 and ctx.db.unaudited == []
    assert ctx.db.scalar("SELECT MAX(ts) FROM audit_log WHERE action='file_written'") == at, "with the time of the action"
    ctx.catch_up()
    assert audits(ctx, "file_written") == had + 1, "once"


def test_an_entry_that_waits_is_written_before_the_next_one_and_at_the_end(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.core.audit import audit, last_attempt

    _, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    with faults.armed():
        audit(ctx.db, "u", "first")
        audit(ctx.db, "u", "second")
    assert [e[2] for e in ctx.db.unaudited] == ["first", "second"]
    audit(ctx.db, "u", "third")
    assert [r["action"] for r in ctx.db.query("SELECT action FROM audit_log ORDER BY id DESC LIMIT 3")] == ["third", "second", "first"]
    with faults.armed():
        audit(ctx.db, "u", "last")
    last_attempt(ctx.db)
    assert audits(ctx, "last") == 1


def test_an_entry_that_is_wrong_is_still_an_error(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only trouble with the storage makes an entry wait. Anything else is a fault of the program, and nobody may hide it."""
    import sqlite3

    from airag.core.audit import audit

    _, ctx = app_ctx
    monkeypatch.setattr(ctx.db, "execute", lambda *a: (_ for _ in ()).throw(sqlite3.IntegrityError("constraint")))
    with pytest.raises(sqlite3.IntegrityError):
        audit(ctx.db, "u", "x")
    assert ctx.db.unaudited == []


def test_sign_ins_that_fail_cannot_push_out_what_users_did(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from airag.core import audit as a

    _, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    monkeypatch.setattr(a, "MOST_WAITING", 6)
    monkeypatch.setattr(a, "MOST_OF_STRANGERS", 3)
    with faults.armed():
        for i in range(10):
            a.audit(ctx.db, "ip:192.0.2.1", f"login_failed{i}")
        for i in range(5):
            a.audit(ctx.db, "u", f"deed{i}")
    assert [e[2] for e in ctx.db.unaudited] == ["login_failed0", "login_failed1", "login_failed2", "deed0", "deed1", "deed2"]
    assert "deed4" in caplog.text, "the log of the server has all of them"
    a.store_waiting(ctx.db)
    assert json.loads(ctx.db.scalar("SELECT details_json FROM audit_log WHERE action='audit_entries_lost'")) == {"entries": 9}


def test_defect_an_archive_that_cannot_be_taken_back_names_what_is_there(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Files alone, no transaction: what was done to them is noted, too, and nobody is told that nothing was changed."""
    c, ctx = app_ctx
    s = _with_files(c)
    real, calls = safefs.put, []

    def put(root: str, rel: str, src: Any, **kw: Any) -> None:
        calls.append(rel)
        if len(calls) > 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(root, rel, src, **kw)

    def delete(*_a: Any, **_k: Any) -> None:
        raise OSError(errno.EIO, "Input/output error")

    with monkeypatch.context() as mp:
        mp.setattr(safefs, "put", put)
        mp.setattr(safefs, "delete", delete)
        mp.setattr(safefs, "take", delete, raising=False)  # what the import takes back with
        r = c.post(f"{_base(s)}/archive/import", files={"file": ("x.zip", _zip())}, data={"overwrite": "true"})
    said, root = r.json(), ctx.workspace.root(s["p"])
    there = [n for n in ("a.py", "x/y.py", "z.py") if (Path(root) / n).is_file() and "archive" in (Path(root) / n).read_text()]
    assert there == ["a.py", "x/y.py"] and r.status_code == 507, r.text
    assert said["outcome"] == "partial" and all(n in str(said["files"]) and n in said["detail"] for n in there), r.text


def test_defect_a_deletion_that_stops_in_the_middle_is_not_called_undone(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleting for ever is no transaction either."""
    c, _ctx = app_ctx
    s = _with_files(c)
    ok(c.put(f"{_base(s)}/files/content", json={"path": "d/d.py", "content": "d = 1\n"}))
    real, gone = os.unlink, []

    def unlink(name: Any, *a: Any, **k: Any) -> None:
        if str(name) in ("c.py", "d.py"):
            if gone:
                raise OSError(errno.EIO, "Input/output error")
            gone.append(name)
        real(name, *a, **k)

    with monkeypatch.context() as mp:
        mp.setattr(os, "unlink", unlink)
        r = c.post(f"{_base(s)}/files/delete", json={"path": "d", "forever": True})
    assert gone and r.status_code == 503 and r.json()["outcome"] == "partial" and "d was deleted in part" in r.json()["files"], r.text
    assert "nothing" not in r.json()["detail"].lower()


def test_defect_a_commit_whose_end_is_not_known_is_not_called_undone(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The device fails while the end of the transaction is written. Here it was written; nobody can know that from the error."""
    c, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    with faults.armed(kind="io", only="COMMIT", lasts=False, after=True):
        r = c.post("/api/projects", json={"name": "perhaps"})
    assert r.status_code == 503 and r.json()["outcome"] == "unknown" and "Retry-After" not in r.headers
    assert "nothing" not in r.json()["detail"].lower() and "Look at what is there" in r.json()["detail"]
    [p] = ok(c.get("/api/projects"))
    assert (ctx.settings.workspaces_dir / p["id"]).is_dir(), "what may be stored keeps its folder"


def test_a_busy_database_is_to_be_tried_again_only_if_nothing_was_done(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, ctx = app_ctx
    p = _with_files(c)["p"]
    faults = Faults(ctx, monkeypatch)
    with faults.armed(kind="busy"):
        r = c.post("/api/conversations", json={"title": "x"})
    assert r.status_code == 503 and r.headers["Retry-After"] == "2" and r.json()["outcome"] == "rejected"
    with faults.armed(kind="busy", only="patches"):
        r = c.post(f"/api/projects/{p}/files/delete", json={"path": "d"})
    assert r.status_code == 503 and says(r) == "nothing" and ok(c.get(f"/api/projects/{p}/files/content", params={"path": "d/c.py"}))


def test_defect_reading_goes_on_when_nothing_can_be_stored(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A minute after the last request the time of use of the session is written. On a full disk every request failed from then on."""
    c, ctx = app_ctx
    p = _with_files(c)["p"]
    ctx.db.execute("UPDATE sessions SET last_seen_at = last_seen_at - 1000")
    faults = Faults(ctx, monkeypatch)
    with faults.armed():
        for path in ("/api/projects", f"/api/projects/{p}", f"/api/projects/{p}/files/content?path=a.py", "/api/conversations", "/api/auth/me"):
            assert c.get(path).status_code == 200, path
    assert faults.hit


def test_the_answer_keeps_its_old_form(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Programs that only know ``detail`` as a sentence go on working, and validation is not affected."""
    c, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    with faults.armed():
        r = c.post("/api/projects", json={"name": "x"})
    assert r.status_code == 507 and isinstance(r.json()["detail"], str) and "storage is full" in r.json()["detail"]
    assert set(c.post("/api/projects", json={"name": ""}).json()) == {"detail"} and c.get("/api/projects/p_none").json() == {"detail": "project not found"}
    assert "X-AIRAG-Incomplete" not in c.get("/api/projects").headers
