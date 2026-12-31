"""RC9: the workspace. What is deleted can be brought back, a part of a proposal can be accepted, a project can be protected from every change,
and a model can be asked about exactly these lines.

EVIDENCE LEVEL: the application in this process with real files and a real git; models are simulated.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any
from zipfile import ZipFile

import pytest
from test_executions import FakeBackend
from test_rc9_conversations import conv, heard, new, say

from airag.agent.service import AgentError
from airag.core.context import build_context
from conftest import requires_git
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, Harness


def project(client: Any, files: dict[str, str] | None = None, **kw: Any) -> str:
    pid = str(client.post("/api/projects", json={"name": "p", "classification": "public", **kw}).json()["id"])
    for path, text in (files or {}).items():
        put(client, pid, path, text)
    return pid


def put(client: Any, pid: str, path: str, text: str) -> None:
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": text})
    assert r.status_code == 200, r.text


def text(client: Any, pid: str, path: str) -> str | None:
    r = client.get(f"/api/projects/{pid}/files/content", params={"path": path})
    return r.json()["content"] if r.status_code == 200 else None


# --- deleting ----------------------------------------------------------------------------------------------------------------------
def test_a_deleted_folder_can_be_brought_back_with_everything_in_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"src/a.py": "a = 1\n", "src/deep/b.py": "b = 2\n", "keep.txt": "k"})
    ctx.workspace.put_bytes(pid, "src/logo.bin", b"\x00\x01\x02", 100)
    r = client.post(f"/api/projects/{pid}/files/delete", json={"path": "src"}).json()
    assert r["files"] == 3
    assert [e["path"] for e in client.get(f"/api/projects/{pid}/files/tree").json()["entries"]] == ["keep.txt"]
    shown = client.get(f"/api/projects/{pid}/patches/{r['patch_id']}").json()
    assert shown["title"] == "Deleted src" and shown["status"] == "applied" and "-a = 1" in shown["diff_text"] and "binary" in shown["diff_text"]
    assert client.post(f"/api/projects/{pid}/patches/{r['patch_id']}/revert").status_code == 200
    assert text(client, pid, "src/deep/b.py") == "b = 2\n" and ctx.workspace.read_bytes(pid, "src/logo.bin") == b"\x00\x01\x02"


def test_what_cannot_be_kept_is_only_deleted_when_that_is_said(app_ctx: Any, monkeypatch: Any) -> None:
    client, _ = app_ctx
    from airag.workspace import patches

    monkeypatch.setattr(patches, "MAX_PATCH_FILES", 2)
    pid = project(client, {f"many/{i}.txt": "x" for i in range(3)})
    r = client.post(f"/api/projects/{pid}/files/delete", json={"path": "many"})
    assert r.status_code == 422 and "brought back" in r.json()["detail"]
    assert text(client, pid, "many/0.txt") == "x"
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "many", "forever": True}).status_code == 200
    assert text(client, pid, "many/0.txt") is None
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "many"}).status_code == 404


def test_an_empty_folder_and_a_link_are_deleted_without_following_the_link(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"real.txt": "stays"})
    client.post(f"/api/projects/{pid}/files/mkdir", json={"path": "empty"})
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "empty"}).json() == {"ok": True, "files": 0, "patch_id": ""}
    (ctx.settings.workspaces_dir / pid / "link").symlink_to("real.txt")
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "link"}).status_code == 422
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "link", "forever": True}).status_code == 200
    assert text(client, pid, "real.txt") == "stays"


# --- a part of a proposal ----------------------------------------------------------------------------------------------------------
def test_a_part_of_a_proposal_is_applied_and_the_rest_waits(client: Any) -> None:
    pid = project(client, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    p = client.post(f"/api/projects/{pid}/patches", json={"title": "Two", "edits": {"a.py": "a = 2\n", "b.py": "b = 2\n", "c.py": "c = 1\n"}}).json()
    url = f"/api/projects/{pid}/patches/{p['id']}"
    for paths in (["a.py", "b.py", "c.py"], ["zzz"]):
        assert client.post(f"{url}/split", json={"paths": paths}).status_code == 400
    first = client.post(f"{url}/split", json={"paths": ["a.py", "c.py"]}).json()
    assert [f["path"] for f in first["files"]] == ["a.py", "c.py"] and "b = 2" not in first["diff_text"] and "+c = 1" in first["diff_text"]
    assert client.post(f"{url}/decision", json={"approve": True}).json()["status"] == "applied"
    assert (text(client, pid, "a.py"), text(client, pid, "b.py"), text(client, pid, "c.py")) == ("a = 2\n", "b = 1\n", "c = 1\n")
    rest = client.get(f"/api/projects/{pid}/patches/{first['rest']}").json()
    assert rest["status"] == "proposed" and rest["title"] == "Rest of: Two" and not rest["stale_files"] and "+b = 2" in rest["diff_text"]
    assert client.post(f"{url}/split", json={"paths": ["a.py"]}).status_code == 409  # it was decided
    assert client.post(f"/api/projects/{pid}/patches/{first['rest']}/decision", json={"approve": True}).json()["status"] == "applied"


def test_an_outdated_proposal_cannot_be_divided(client: Any) -> None:
    pid = project(client, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "a = 2\n", "b.py": "b = 2\n"}}).json()
    put(client, pid, "b.py", "b = 7\n")
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/split", json={"paths": ["a.py"]}).status_code == 409
    assert len(client.get(f"/api/projects/{pid}/patches").json()) == 1


# --- read only ---------------------------------------------------------------------------------------------------------------------
def test_a_project_that_is_read_only_is_not_changed_in_any_way(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    monkeypatch.setattr(ctx.executions, "backend", FakeBackend())
    pid = project(client, {"a.py": "a = 1\n"})
    url = f"/api/projects/{pid}"
    client.post(f"{url}/git/init")
    client.post(f"{url}/git/commit", json={"message": "one"})
    p = client.post(f"{url}/patches", json={"edits": {"a.py": "a = 2\n"}}).json()
    done = client.post(f"{url}/patches", json={"edits": {"b.py": "b = 1\n"}}).json()
    client.post(f"{url}/patches/{done['id']}/decision", json={"approve": True})
    assert client.patch(url, json={"settings": {"read_only": True}}).json()["settings"]["read_only"] is True
    tries = [
        client.put(f"{url}/files/content", json={"path": "a.py", "content": "x"}), client.post(f"{url}/files/mkdir", json={"path": "d"}),
        client.post(f"{url}/files/delete", json={"path": "a.py"}), client.post(f"{url}/files/delete", json={"path": "a.py", "forever": True}),
        client.post(f"{url}/files/rename", json={"src": "a.py", "dst": "z.py"}), client.post(f"{url}/files/upload", files={"file": ("n.txt", b"n")}),
        client.post(f"{url}/patches/{p['id']}/decision", json={"approve": True}), client.post(f"{url}/patches/{done['id']}/revert"),
        client.post(f"{url}/git/commit", json={"message": "two"}), client.post(f"{url}/git/branches", json={"name": "x"}),
        client.post(f"{url}/git/checkout", json={"name": "main"}), client.post(f"{url}/git/sanitize"),
        client.post(f"{url}/executions", json={"command": "touch x"}),
    ]
    assert [r.status_code for r in tries] == [423] * len(tries), [r.text for r in tries]
    with ZipFile(z := BytesIO(), "w") as f:
        f.writestr("n.txt", "n")
    assert client.post(f"{url}/archive/import", files={"file": ("n.zip", z.getvalue())}).status_code == 423
    assert text(client, pid, "a.py") == "a = 1\n" and client.get(f"{url}/patches/{p['id']}").json()["status"] == "proposed"
    client.patch(url, json={"settings": {"read_only": False}})
    assert client.post(f"{url}/patches/{p['id']}/decision", json={"approve": True}).json()["status"] == "applied"


# --- git ---------------------------------------------------------------------------------------------------------------------------
@requires_git
def test_a_commit_shows_what_it_changed_and_a_file_shows_its_commits(client: Any) -> None:
    pid = project(client, {"a.py": "a = 1\n", "b.py": "b = 1\n"})
    url = f"/api/projects/{pid}/git"
    client.post(f"{url}/init")
    client.post(f"{url}/commit", json={"message": "first"})
    put(client, pid, "a.py", "a = 2\n")
    put(client, pid, "b.py", "b = 2\n")
    client.post(f"{url}/commit", json={"message": "only a\n\nwith a reason", "paths": ["a.py"]})
    log = client.get(f"{url}/log").json()
    d = client.get(f"{url}/commits/{log[0]['sha']}").json()
    assert d["message"] == "only a\n\nwith a reason" and "+a = 2" in d["diff"] and "b = 2" not in d["diff"]
    assert "+b = 1" in client.get(f"{url}/commits/{log[1]['sha'][:8]}").json()["diff"]  # the first one has nothing before it
    assert [c["subject"] for c in client.get(f"{url}/log", params={"path": "b.py"}).json()] == ["first"]
    for bad in ("HEAD", "--output=x", "abc", "0" * 40):
        assert client.get(f"{url}/commits/{bad}").status_code == 400


# --- asking about lines ------------------------------------------------------------------------------------------------------------
CODE = "".join(f"value_{i} = {i}\n" for i in range(1, 401))


def test_a_question_about_some_lines_gives_exactly_these_lines_to_the_model(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"calc/values.py": CODE})
    cid = new(client, project_id=pid, mode="code")
    got = heard(ctx, monkeypatch)
    say(client, cid, "What is this?", files=[{"path": "calc/values.py", "start": 10, "end": 12}], grounding="general")
    sent = got[-1][-1]["content"]
    assert "value_10 = 10\nvalue_11 = 11\nvalue_12 = 12" in sent and "value_13" not in sent and "value_9 " not in sent
    question, answer = conv(client, cid)["messages"]
    assert question["attachments"][0] | {"size": 0} == {"workspace": True, "id": "", "filename": "calc/values.py", "mime": "text/plain", "size": 0, "start": 10, "end": 12}
    assert answer["basis"]["shown"] == {"source_code": 1}
    c = answer["citations"][0]
    assert (c["path"], c["start_line"], c["end_line"]) == ("calc/values.py", 10, 12)
    say(client, cid, "And now?", grounding="general")
    assert "Asked about calc/values.py lines 10-12" in got[-1][-3]["content"] and "value_10" not in str(got[-1])
    client.post(f"/api/messages/{question['id']}/edit", json={"content": "What are these?", "stream": False, "grounding": "general"})
    assert "value_11 = 11" in got[-1][-1]["content"]  # the changed question is about the same lines


def test_a_file_that_does_not_fit_is_given_in_part_and_that_is_said(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"big.py": CODE * 20})
    cid = new(client, project_id=pid, mode="code")
    got = heard(ctx, monkeypatch)
    monkeypatch.setattr(ctx.providers.get("simulated"), "context_window", lambda model: 4000)
    say(client, cid, "What is this?", files=[{"path": "big.py"}], grounding="general")
    assert "value_1 = 1\n" in got[-1][-1]["content"] and "big.py did not fit completely: missing are lines" in got[-1][-1]["content"]
    assert any("did not fit" in n for n in conv(client, cid)["messages"][-1]["routing"]["prompt"]["notes"])


def test_files_go_along_only_from_the_project_of_the_conversation_and_never_with_secrets(client: Any) -> None:
    pid = project(client, {"a.py": "a = 1\n", ".env": "TOKEN=x\n"})
    inside, outside = new(client, project_id=pid, mode="code"), new(client)

    def ask(cid: str, path: str) -> Any:
        return client.post(f"/api/conversations/{cid}/messages", json={"content": "?", "stream": False, "files": [{"path": path}]})

    assert ask(outside, "a.py").status_code == 400
    assert ask(inside, ".env").status_code == 409 and ask(inside, "../../etc/passwd").status_code == 400 and ask(inside, "no.py").status_code == 404
    assert conv(client, inside)["messages"] == []


async def test_the_result_of_an_agent_does_not_change_a_read_only_project_but_can_be_kept(settings: Any) -> None:
    h = Harness(build_context(settings))
    h.agent.engine._loop_ref = asyncio.get_running_loop()
    p = h.project()
    h.model(PLAN, FIX)
    run = await h.go(await h.go(await h.settle(h.create(p))), run_tests=True, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_FINAL_APPROVAL"
    h.ctx.db.execute("UPDATE projects SET settings_json = ? WHERE id = ?", ('{"read_only": true}', run["project_id"]))
    with pytest.raises(AgentError, match="read only"):
        h.decide(run)
    run = h.agent.get(h.user, run["id"])
    assert run["state"] == "AWAITING_FINAL_APPROVAL"  # still waits: nothing was closed or lost
    assert h.ctx.workspace.read(run["project_id"], "calc/prices.py")["content"] == CALC["calc/prices.py"]
    run = await h.go(run, propose_only=True)
    assert run["state"] == "COMPLETED"
    assert h.ctx.workspace.read(run["project_id"], "calc/prices.py")["content"] == CALC["calc/prices.py"]
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM patches WHERE project_id = ? AND status = 'proposed'", (run["project_id"],)) == 1


async def test_a_run_can_be_looked_at_while_its_working_copy_is_taken_away(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The page asks for a run in the moment in which it ends: a file is gone between the list and the reading. That was an internal error."""
    from airag.workspace import safefs

    h = Harness(ctx)
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project()))
    ctx.agent.engine._content.clear()
    copy, real = ctx.db.scalar("SELECT copy_id FROM agent_runs WHERE id = ?", (run["id"],)), safefs.read_file

    def gone(root: str, rel: str, *a: Any, **kw: Any) -> bytes:
        if copy in str(root) and rel == "README.md":
            raise FileNotFoundError(rel)
        return real(root, rel, *a, **kw)

    monkeypatch.setattr(safefs, "read_file", gone)
    seen = ctx.agent.get(h.user, run["id"])
    assert seen["state"] == run["state"] and seen["content"] == ""


def test_a_command_with_a_setting_that_does_not_exist_is_refused(app_ctx: Any) -> None:
    """It was ignored before: whoever asked for another image got the configured one and was not told."""
    client, _ = app_ctx
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/executions", json={"command": "ls", "image": "somebody/else:latest"})
    assert r.status_code == 422 and "image" in r.text
