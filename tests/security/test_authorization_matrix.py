"""Cross-user authorization matrix (self-audit regression test).

User A (an admin) creates one resource of every kind. User B (an ordinary user) then calls EVERY route that
takes an identifier in its path, using A's identifiers and a valid request body, and must get 403 or 404.
Afterwards A's resources must be unchanged.

The route list is taken from the application's OpenAPI schema, so a new identifier-bearing route that is not
classified below fails this test until someone decides how it must be protected.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import TEST_PASSWORD, login

# Request bodies that pass validation, so that a 422 cannot hide a missing ownership check.
BODIES: dict[tuple[str, str], dict] = {
    ("PATCH", "/api/projects/{project_id}"): {"name": "pwned"},
    ("PATCH", "/api/conversations/{conversation_id}"): {"title": "pwned"},
    ("POST", "/api/conversations/{conversation_id}/messages"): {"content": "hi", "stream": False},
    ("POST", "/api/conversations/{conversation_id}/regenerate"): {"stream": False},
    ("PUT", "/api/conversations/{conversation_id}/summary"): {"text": "x"},
    ("POST", "/api/projects/{project_id}/search"): {"query": "falcon"},
    ("PUT", "/api/projects/{project_id}/files/content"): {"path": "a.txt", "content": "pwned"},
    ("POST", "/api/projects/{project_id}/files/mkdir"): {"path": "pwned"},
    ("POST", "/api/projects/{project_id}/files/delete"): {"path": "a.txt"},
    ("POST", "/api/projects/{project_id}/files/rename"): {"src": "a.txt", "dst": "b.txt"},
    ("POST", "/api/projects/{project_id}/patches"): {"edits": {"a.txt": "pwned"}},
    ("POST", "/api/projects/{project_id}/patches/{patch_id}/decision"): {"approve": True},
    ("POST", "/api/projects/{project_id}/patches/{patch_id}/split"): {"paths": ["a.py"]},
    ("POST", "/api/projects/{project_id}/documents/replace"): {"old": "a", "new": "b"},
    ("POST", "/api/projects/{project_id}/executions"): {"argv": ["true"]},
    ("POST", "/api/projects/{project_id}/executions/{exec_id}/decision"): {"approve": True},
    ("POST", "/api/projects/{project_id}/git/branches"): {"name": "pwned"},
    ("POST", "/api/projects/{project_id}/git/clone"): {"url": "https://example.invalid/r.git"},
    ("POST", "/api/projects/{project_id}/git/checkout"): {"name": "main"},
    ("POST", "/api/conversations/{conversation_id}/withdraw"): {"request_id": "x"},
    ("POST", "/api/projects/{project_id}/git/commit"): {"message": "pwned"},
    ("POST", "/api/projects/{project_id}/git/push"): {"branch": "main", "confirm": True},
    ("POST", "/api/workflow-runs/{run_id}/resume"): {},
    ("PUT", "/api/workflow-runs/{run_id}/findings/{finding_id}"): {"status": "rejected"},
    ("PUT", "/api/workflows/{workflow_id}"): {"name": "pwned", "definition": {"stages": [{"type": "independent", "reviewers": [
        {"key": "a", "role": "code_reviewer", "provider_id": "simulated"}]}]}},
    ("PUT", "/api/tasks/{task_id}"): {"objective": "pwned"},
    ("POST", "/api/projects/{project_id}/specifications"): {"text": "# A\n\n## Phase 1\n\n## Phase 2\n"},
    ("POST", "/api/projects/{project_id}/specifications/preview"): {"text": "# A"},
    ("PATCH", "/api/specifications/{spec_id}/milestones/{part_id}"): {"status": "done", "title": "pwned"},
    ("POST", "/api/projects/{project_id}/agent/runs"): {"request": "pwned", "roles": {"default": {"provider_id": "simulated"}}},
    ("POST", "/api/agent/runs/{run_id}/decision"): {"approval_id": "aa_x", "digest": "x", "decision": "approve"},
    ("POST", "/api/agent/runs/{run_id}/requirements"): {"text": "pwned"},
    ("PATCH", "/api/agent/runs/{run_id}/requirements/{key}"): {"decision": "confirmed"},
    ("POST", "/api/agent/runs/{run_id}/requirements/{key}/test"): {"path": "a.txt", "name": "pwned"},
    ("POST", "/api/projects/{project_id}/memory"): {"kind": "decision", "text": "pwned"},
    ("PATCH", "/api/projects/{project_id}/memory/{entry_id}"): {"text": "pwned"},
    ("POST", "/api/evaluations/{evaluation_id}/code"): {"digest": "x"},
    ("POST", "/api/evaluations/{evaluation_id}/answers"): None,
    ("PATCH", "/api/evaluations/{evaluation_id}/items/{item_id}"): {"outcome": "right"},
    ("PUT", "/api/providers/{provider_id}"): {"kind": "simulated", "enabled": True},
    ("PUT", "/api/research/services/{service_id}"): {"kind": "mediawiki", "display_name": "pwned", "base_url": "https://wiki.example.invalid/w/api.php"},
    ("POST", "/api/conversations/{conversation_id}/research/preview"): {"service_id": "wiki", "query": "falcon"},
    ("POST", "/api/conversations/{conversation_id}/research/search"): {"service_id": "wiki", "query": "falcon", "token": "0" * 64},
    ("POST", "/api/conversations/{conversation_id}/research/suggest"): {"question": "what is a falcon?"},
    ("POST", "/api/conversations/{conversation_id}/research/excerpts"): {"title": "pwned", "url": "https://example.invalid/", "text": "pwned"},
    ("POST", "/worker-api/v1/jobs/{job_id}/events"): {"lease_id": "l_12345678", "seq": 0, "chunks": ["x"]},
    ("POST", "/worker-api/v1/jobs/{job_id}/complete"): {"lease_id": "l_12345678", "seq": 0},
    ("POST", "/worker-api/v1/jobs/{job_id}/fail"): {"lease_id": "l_12345678"},
}
QUERY: dict[tuple[str, str], dict] = {
    ("GET", "/api/projects/{project_id}/files/content"): {"path": "a.txt"},
    ("GET", "/api/projects/{project_id}/git/pr-draft"): {"base": "main", "head": "feature"},
    ("GET", "/api/projects/{project_id}/map/file"): {"path": "a.txt"},
    ("GET", "/api/projects/{project_id}/map/symbol"): {"name": "a"},
    ("GET", "/api/projects/{project_id}/find"): {"q": "original"},
    ("GET", "/api/agent/runs/{run_id}/proposed-file"): {"path": "a.txt"},
}
ADMIN_ONLY = re.compile(r"^/api/(providers|workers|admin|evaluations|research)/")
WORKER_API = re.compile(r"^/worker-api/")
# Multipart endpoints: send a small valid file.
MULTIPART = {
    ("POST", "/api/projects/{project_id}/files/upload"),
    ("POST", "/api/projects/{project_id}/archive/import"),
}


@pytest.fixture
def world(app_ctx):
    client_a, ctx = app_ctx
    pid = client_a.post("/api/projects", json={"name": "alpha", "classification": "private"}).json()["id"]
    assert client_a.put(f"/api/projects/{pid}/files/content",
                        json={"path": "a.txt", "content": "original\n"}).status_code == 200
    f = client_a.post("/api/files", files={"file": ("doc.md", b"# Doc\n\nfalcon notes\n", "text/markdown")},
                      data={"project_id": pid, "kind": "document"}).json()
    client_a.post(f"/api/projects/{pid}/index")
    conv = client_a.post("/api/conversations",
                         json={"title": "secret plans", "project_id": pid, "provider_id": "simulated"}).json()
    msg = client_a.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False}).json()
    patch = client_a.post(f"/api/projects/{pid}/patches", json={"edits": {"a.txt": "changed\n"}}).json()
    builtin = next(w for w in client_a.get("/api/workflows").json() if w.get("builtin"))
    run = client_a.post("/api/workflow-runs", json={"workflow_id": builtin["id"], "project_id": pid,
                                                     "text": "def f(): pass"}).json()
    task = client_a.post("/api/tasks", json={"objective": "ship it", "project_id": pid}).json()
    ids = {
        "project_id": pid, "conversation_id": conv["id"], "message_id": msg["message_id"], "file_id": f["id"],
        "document_id": ctx.db.scalar("SELECT id FROM documents WHERE project_id = ? LIMIT 1", (pid,)),
        "patch_id": patch["id"], "exec_id": "x_does_not_matter", "run_id": run["id"], "task_id": task["id"],
        "provider_id": "simulated", "enrollment_id": "we_x", "worker_id": "w_x", "job_id": "j_x", "sha": "0" * 40,
    }
    agent = client_a.post(f"/api/projects/{pid}/agent/runs",
                          json={"request": "change a.txt", "roles": {"default": {"provider_id": "simulated"}}}).json()
    ids["agent_run_id"], ids["step_id"], ids["key"] = agent["id"], "as_x", "R1"
    ids["entry_id"] = client_a.post(f"/api/projects/{pid}/memory",
                                    json={"kind": "decision", "text": "use sqlite"}).json()["id"]
    from airag.ops.backup import run_backup

    ids["name"] = Path(run_backup(ctx.settings)["path"]).name  # a backup that exists: the answer must not depend on that
    own = client_a.post("/api/workflows", json={"name": "mine", "definition": builtin["definition"]}).json()
    ids["workflow_id"], ids["finding_id"] = own["id"], "rf_x"
    spec = client_a.post(f"/api/projects/{pid}/specifications", json={"text": "# Plan\n\n## Phase 1\n\n- `a()` returns `1`.\n\n## Phase 2\n\n- `b()` returns `2`.\n"}).json()
    ids["spec_id"], ids["part_id"] = spec["id"], spec["parts"][0]["id"]
    body = {"dataset": "basics-development", "provider_id": "simulated"}
    token = client_a.post("/api/evaluations/preview", json=body).json()["token"]
    ids["evaluation_id"], ids["item_id"] = client_a.post("/api/evaluations", json={**body, "token": token}).json()["id"], "1"
    ids["service_id"] = "wiki"
    assert client_a.put("/api/research/services/wiki", json={"kind": "mediawiki", "display_name": "Wiki", "base_url": "https://wiki.example.invalid/w/api.php"}).status_code == 200
    ids["excerpt_id"] = client_a.post(f"/api/conversations/{conv['id']}/research/excerpts", json={"title": "Falcons", "url": "https://example.invalid/f", "text": "own notes"}).json()[0]["id"]
    ctx.auth.create_user("bob", TEST_PASSWORD, is_admin=False)
    return client_a, ctx, ids


def _second_client(app) -> TestClient:
    # Not entered as a context manager: that would run the app's shutdown and close the shared database.
    c = TestClient(app, base_url="http://testserver")
    login(c, "bob")
    return c


def _routes(app) -> list[tuple[str, str]]:
    out = []
    for path, ops in app.openapi()["paths"].items():
        if "{" in path:
            out += [(m.upper(), path) for m in ops]
    return sorted(out)


def test_other_users_cannot_reach_any_identified_resource(world) -> None:
    client_a, ctx, ids = world
    app = client_a.app
    status_before = {
        "patch": ctx.db.one("SELECT status FROM patches WHERE id=?", (ids["patch_id"],))["status"],
        "run": ctx.db.one("SELECT status FROM workflow_runs WHERE id=?", (ids["run_id"],))["status"],
    }
    unknown = []
    client_b = _second_client(app)
    for method, template in _routes(app):
        url = template
        for name in re.findall(r"{(\w+)}", template):
            if name not in ids:
                unknown.append(f"{method} {template}: no fixture for {{{name}}}")
                break
            value = ids["agent_run_id"] if name == "run_id" and "/agent/" in template else ids[name]
            url = url.replace("{" + name + "}", value)
        else:
            kwargs: dict = {}
            if (method, template) in BODIES:
                kwargs["json"] = BODIES[(method, template)]
            elif (method, template) in MULTIPART:
                kwargs["files"] = {"file": ("x.txt", b"x", "text/plain")}
            elif method in ("POST", "PUT", "PATCH"):
                kwargs["json"] = {}
            if (method, template) in QUERY:
                kwargs["params"] = QUERY[(method, template)]
            r = client_b.request(method, url, **kwargs)
            if WORKER_API.match(template):
                expected = {401}
            elif ADMIN_ONLY.match(template):
                expected = {403}
            else:
                expected = {403, 404}
            assert r.status_code in expected, f"{method} {template} -> {r.status_code}: {r.text[:200]}"
    assert not unknown, unknown

    # Nothing of A's changed.
    assert client_a.get(f"/api/projects/{ids['project_id']}").json()["name"] == "alpha"
    assert client_a.get(f"/api/conversations/{ids['conversation_id']}").json()["title"] == "secret plans"
    content = client_a.get(f"/api/projects/{ids['project_id']}/files/content", params={"path": "a.txt"}).json()
    assert content["content"] == "original\n"
    assert client_a.get(f"/api/files/{ids['file_id']}/content").status_code == 200
    assert ctx.db.one("SELECT status FROM patches WHERE id=?", (ids["patch_id"],))["status"] == status_before["patch"]
    assert ctx.db.one("SELECT status FROM workflow_runs WHERE id=?", (ids["run_id"],))["status"] == status_before["run"]
    assert ctx.db.one("SELECT objective FROM task_records WHERE id=?", (ids["task_id"],))["objective"] == "ship it"
    assert ctx.providers.get_config("simulated") is not None
    assert "mine" in [w["name"] for w in client_a.get("/api/workflows").json()]
    agent = ctx.db.one("SELECT state, rev FROM agent_runs WHERE id=?", (ids["agent_run_id"],))
    assert (agent["state"], agent["rev"]) == ("CREATED", 0)
    assert ctx.db.scalar("SELECT COUNT(*) FROM agent_runs") == 1
    assert [r["text"] for r in ctx.db.query("SELECT text FROM project_memory")] == ["use sqlite"]
    assert [(p["status"], p["title"]) for p in client_a.get(f"/api/specifications/{ids['spec_id']}").json()["parts"]] == [("open", "Phase 1"), ("open", "Phase 2")]
    assert [(x["id"], x["text"]) for x in client_a.get(f"/api/conversations/{ids['conversation_id']}/research").json()["excerpts"]] == [(ids["excerpt_id"], "own notes")]
    assert ctx.research.service("wiki")["display_name"] == "Wiki" and ctx.db.scalar("SELECT COUNT(*) FROM research_queries") == 0
    ev = client_a.get(f"/api/evaluations/{ids['evaluation_id']}").json()
    assert ev["status"] in ("queued", "running", "completed") and not any(i["human_outcome"] for i in ev["items"])


def test_body_references_to_other_users_objects_are_refused(world) -> None:
    client_a, ctx, ids = world
    client_b = _second_client(client_a.app)
    own = client_b.post("/api/conversations", json={"title": "mine", "provider_id": "simulated"}).json()
    bob_pid = client_b.post("/api/projects", json={"name": "bob"}).json()["id"]
    checks = [
        client_b.post("/api/conversations", json={"project_id": ids["project_id"]}),
        client_b.post("/api/files", files={"file": ("x.md", b"x", "text/markdown")},
                      data={"project_id": ids["project_id"], "kind": "document"}),
        client_b.post(f"/api/conversations/{own['id']}/messages",
                      json={"content": "x", "stream": False, "attachment_ids": [ids["file_id"]]}),
        client_b.post(f"/api/conversations/{own['id']}/messages", json={"content": "x", "stream": False, "web": [ids["excerpt_id"]]}),
        client_b.post("/api/workflow-runs", json={"workflow_id": "wf_any", "project_id": ids["project_id"]}),
        client_b.post("/api/tasks", json={"objective": "x", "project_id": ids["project_id"]}),
        client_b.post(f"/api/projects/{bob_pid}/agent/runs", json={"request": "x", "part_id": ids["part_id"], "roles": {"default": {"provider_id": "simulated"}}}),
        client_b.get("/api/activity", params={"project_id": ids["project_id"]}),
        client_b.get("/api/specifications", params={"project_id": ids["project_id"]}),
        client_b.post(f"/api/projects/{bob_pid}/patches/from-message/{ids['message_id']}"),
    ]
    for r in checks:
        assert r.status_code in (403, 404), f"{r.request.method} {r.request.url} -> {r.status_code}: {r.text[:200]}"
    # Listing endpoints filtered by A's project return nothing of A's.
    assert client_b.get("/api/conversations", params={"project_id": ids["project_id"]}).json() in ([], {"items": []})
    runs = client_b.get("/api/workflow-runs", params={"project_id": ids["project_id"]})
    assert runs.status_code in (403, 404) or runs.json() == []
