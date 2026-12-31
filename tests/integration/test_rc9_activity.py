"""RC9: one list of everything that works, waits, stopped or ended.

EVIDENCE LEVEL: the application over HTTP with its test client; models are scripted or simulated, commands are not run.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core import activity
from airag.db import dumps, new_id, now
from conftest import TEST_PASSWORD, login


@pytest.fixture
def client(ctx: Any) -> Any:
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.auth.create_user("bob", TEST_PASSWORD)
    with TestClient(create_app(ctx), base_url="http://testserver") as c:
        login(c, "admin")
        yield c


def project(c: TestClient, name: str = "Shop") -> str:
    return c.post("/api/projects", json={"name": name, "classification": "private"}).json()["id"]


def uid(ctx: Any, name: str = "admin") -> str:
    return ctx.db.scalar("SELECT id FROM users WHERE username=?", (name,))


def fill(ctx: Any, pid: str) -> None:
    """One of nearly every kind, in the state that a person has to know about."""
    t, me = now(), uid(ctx)
    ctx.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, classification, created_at, updated_at) VALUES ('c1',?,?,'Talk','private',?,?)", (me, pid, t, t))
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, status, error, created_at, updated_at) VALUES ('m1','c1','assistant','interrupted','the server was restarted',?,?)", (t, t))
    ctx.db.execute("INSERT INTO patches(id, project_id, title, status, files_json, diff_text, origin, created_at) VALUES ('t1',?,'Rename','proposed','[]','','assistant',?)", (pid, t))
    ctx.db.execute("INSERT INTO patches(id, project_id, title, status, files_json, diff_text, origin, created_at) VALUES ('t2',?,'Of a run','proposed','[]','','agent',?)", (pid, t))
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, kind, created_at, updated_at) VALUES ('p_copy',?,'copy','agent_copy',?,?)", (me, t, t))
    ctx.db.execute("INSERT INTO patches(id, project_id, title, status, files_json, diff_text, origin, created_at) VALUES ('t3','p_copy','Step of a run','proposed','[]','','agent',?)", (t,))
    for i, status, origin in (("x1", "pending_approval", "model"), ("x2", "running", "user"), ("x3", "failed", "user"), ("x4", "pending_approval", "agent")):
        ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, exit_code, created_at, started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (i, pid, dumps({"display": f"make {i}"}), status, origin, 2 if status == "failed" else None, t, t, t + 3 if status == "failed" else None))
    ctx.db.execute("INSERT INTO batch_jobs(id, owner_id, conversation_id, message_id, provider_id, model, classification, status, input_digest, job_json, created_at, expires_at)"
                   " VALUES ('b1',?,'c1','m1','nb','m','private','exported','d','{}',?,?)", (me, t, t + 900))
    ctx.db.execute("INSERT INTO index_state(project_id, status, progress_json) VALUES (?, 'indexing', ?)", (pid, dumps({"seen": 3, "total": 12, "seconds": 5, "current": "a.py"})))


def by_id(c: TestClient, **params: Any) -> dict[str, dict[str, Any]]:
    return {f"{e['kind']}:{e['id']}": e for e in c.get("/api/activity", params=params).json()["entries"]}


def test_every_part_of_the_application_is_in_one_list(client: TestClient, ctx: Any) -> None:
    pid = project(client)
    fill(ctx, pid)
    found = by_id(client)
    groups = {k: e["group"] for k, e in found.items()}
    assert groups == {"answer:m1": "finished", "patch:t1": "waiting", "patch:t2": "waiting", "command:x1": "waiting", "command:x2": "active", "command:x3": "finished", "notebook:b1": "waiting", f"index:{pid}": "active"}
    assert found["answer:m1"]["bad"] and found["answer:m1"]["detail"] == "the server was restarted" and found["command:x3"]["detail"] == "exit code 2"
    index = found[f"index:{pid}"]
    assert index["progress"] == {"done": 3, "total": 12, "unit": "files"} and index["detail"] == "a.py" and 5 <= index["elapsed_s"] < 60
    assert all(e["project"] == "Shop" for e in found.values())
    order = [e["group"] for e in client.get("/api/activity").json()["entries"]]
    assert order == sorted(order, key=activity.GROUPS.index)
    assert client.get("/api/activity/waiting").json() == {"agent": 0, "all": 4}


def test_an_approval_is_never_offered_in_the_list(client: TestClient, ctx: Any) -> None:
    fill(ctx, project(client))
    for e in by_id(client).values():
        assert all("decision" not in a["url"] and "approve" not in str(a).lower() for a in e["actions"])
        if e["group"] == "waiting":
            assert e["link"].startswith("#/"), "it leads to the place where the thing can be read"


def test_the_list_can_be_narrowed(client: TestClient, ctx: Any) -> None:
    one, two = project(client), project(client, "Other")
    fill(ctx, one)
    assert by_id(client, project_id=two) == {}
    assert {e["kind"] for e in by_id(client, kind="command").values()} == {"command"} and client.get("/api/activity?kind=nonsense").status_code == 422
    assert client.get("/api/activity", params={"project_id": "p_unknown"}).status_code == 404


def test_nobody_sees_the_tasks_of_others(client: TestClient, ctx: Any) -> None:
    pid = project(client)
    fill(ctx, pid)
    other = TestClient(client.app, base_url="http://testserver")  # not as a context manager: that would close the shared database
    login(other, "bob")
    assert other.get("/api/activity").json()["entries"] == [] and other.get("/api/activity/waiting").json() == {"agent": 0, "all": 0}
    assert other.get("/api/activity", params={"project_id": pid}).status_code == 404
    ctx.operations.last = {"what": "backup", "since": time.time(), "until": time.time(), "ok": True, "name": "x.tar"}
    assert other.get("/api/activity").json()["entries"] == [], "backups are shown to administrators"
    assert [e["title"] for e in client.get("/api/activity?kind=backup").json()["entries"]] == ["Backup"]


def test_the_actions_of_a_review_and_a_run_do_what_they_say(client: TestClient, ctx: Any) -> None:
    pid = project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "x = 1\n"})
    ctx.orchestrator.start = lambda *a, **k: None
    wf = next(w for w in client.get("/api/workflows").json() if w["builtin"])
    review = client.post("/api/workflow-runs", json={"workflow_id": wf["id"], "project_id": pid, "paths": ["a.py"], "title": "Look"}).json()
    ctx.db.execute("UPDATE workflow_runs SET status='paused', error='no answer' WHERE id=?", (review["id"],))
    run = client.post(f"/api/projects/{pid}/agent/runs", json={"request": "Rename x.", "roles": {"default": {"provider_id": "simulated"}}}).json()
    deadline = time.monotonic() + 20
    while by_id(client)[f"agent:{run['id']}"]["group"] == "active" and time.monotonic() < deadline:
        time.sleep(0.05)
    found = by_id(client)
    assert found[f"review:{review['id']}"]["group"] == "stopped" and found[f"review:{review['id']}"]["detail"] == "no answer"
    mine = found[f"agent:{run['id']}"]
    assert mine["group"] == "waiting" and mine["link"] == f"#/agent/run/{run['id']}"
    for e in (mine, found[f"review:{review['id']}"]):
        cancel = next(a for a in e["actions"] if a["label"].startswith("Stop this "))
        assert cancel["ask"] and cancel["danger"]
        assert client.request(cancel["method"], cancel["url"], json=cancel["body"]).status_code == 200
    found = by_id(client)
    assert {found[f"agent:{run['id']}"]["group"], found[f"review:{review['id']}"]["group"]} == {"finished"}


def test_an_index_that_was_interrupted_can_go_on(client: TestClient, ctx: Any) -> None:
    pid = project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "# Tide\n\nHigh tide is at noon.\n"})
    ctx.db.execute("INSERT INTO index_state(project_id, status, progress_json) VALUES (?, 'indexing', ?)", (pid, dumps({"seen": 0, "total": 1})))
    ctx.retrieval.mark_interrupted()  # as at the start of the server
    e = by_id(client)[f"index:{pid}"]
    assert e["group"] == "stopped" and [a["label"] for a in e["actions"]] == ["Go on"]
    assert client.post(e["actions"][0]["url"]).status_code == 200
    e = by_id(client)[f"index:{pid}"]
    assert e["group"] == "finished" and not e["bad"] and e["actions"] == [] and e["detail"].startswith("1 read")


def test_the_list_stays_quick_with_a_long_history(client: TestClient, ctx: Any) -> None:
    pid, t, me = project(client), now(), uid(ctx)
    client.get("/api/workflows")  # the built-in one is made when it is first asked for
    with ctx.db.tx() as c:
        for i in range(400):
            c.execute("INSERT INTO workflow_runs(id, workflow_id, owner_id, project_id, title, status, input_json, created_at, updated_at) SELECT ?, id, ?, ?, 'r', 'completed', '{}', ?, ? FROM workflows LIMIT 1",
                      (new_id("wr_"), me, pid, t + i, t + i))
            c.execute("INSERT INTO executions(id, project_id, command_json, status, origin, created_at) VALUES (?,?,'{}','completed','user',?)", (new_id("x_"), pid, t + i))
    assert len(client.get("/api/activity").json()["entries"]) == 80, "the newest of each kind"
    assert len(client.get("/api/activity?limit=200&kind=review").json()["entries"]) == 200
