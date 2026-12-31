"""Shared helper of the API-level scripts: the unmodified application in a temporary directory with a scripted model (no inference, no network)."""
import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path[:0] = [str(SRC / "tests"), str(SRC / "backend")]
from conftest import TEST_PASSWORD, TestClient, build_context, create_app, login, make_settings  # noqa: E402
from airag.evaluation.scripted import install  # noqa: E402

ctx = build_context(make_settings(Path(tempfile.mkdtemp())))
ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
client = TestClient(create_app(ctx, background=False), base_url="http://testserver")
client.__enter__()
login(client)


def check(ok, text):
    print("PASS  " if ok else "DEFECT", text)
    return ok


def project(files):
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    for name, data in files.items():
        if isinstance(data, bytes):
            r = client.post("/api/files", files={"file": (name, data, "application/octet-stream")}, data={"project_id": pid, "kind": "document"})
        else:
            r = client.put(f"/api/projects/{pid}/files/content", json={"path": name, "content": data})
        assert r.status_code == 200, r.text
    index(pid)
    return pid


def index(pid):
    r = client.post(f"/api/projects/{pid}/index")
    assert r.status_code == 200, r.text
    return r.json()


def search(pid, query, mode="keyword"):
    r = client.post(f"/api/projects/{pid}/search", json={"query": query, "mode": mode})
    assert r.status_code == 200, r.text
    return r.json()["results"]


def ask(pid, question, draft, mode="strict", files=(), **config):
    """The stored answer to ``question`` if the model writes ``draft``; ``.requests`` of the second value is what the model was sent."""
    model = install(ctx, "llm", [draft], config=config)
    body = {"provider_id": "llm", "settings": {"grounding": mode, "max_tokens": 1024}}
    cid = client.post("/api/conversations", json=body | ({"project_id": pid} if pid else {})).json()["id"]
    ids = [client.post("/api/files", files={"file": ("doc.txt", x.encode(), "text/plain")}, data={"conversation_id": cid}).json()["id"] for x in files]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": question, "stream": False, "attachment_ids": ids})
    assert r.status_code == 200, r.text
    return client.get(f"/api/conversations/{cid}").json()["messages"][-1], model


def outcome(m):
    return (m.get("grounding") or {}).get("outcome")
