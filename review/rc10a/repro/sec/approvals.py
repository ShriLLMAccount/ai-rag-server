"""Which sensitive operations need a separate yes from a person, checked at the API: patches, commands of a model, push, delete, class of data.
Reusable check. Nothing is executed: the sandbox is configured but its broker does not exist.
Run: AIRAG_SRC=<repo root> python approvals.py
"""
import os, sys, tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW = "synthetic-pass-phrase-1"; bad = 0


def ok(c, t, more=""):
    global bad
    bad += not c; print("PASS  " if c else "DEFECT", t, more)


with tempfile.TemporaryDirectory() as tmp:
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "CRITICAL", "AIRAG_SANDBOX__BACKEND": "broker",
                           "AIRAG_SANDBOX__BROKER_URL": "http://127.0.0.1:9", "AIRAG_SANDBOX_TOKEN": "x" * 48})
    ctx = build_context(s); ctx.auth.create_user("u", PW)
    c = TestClient(create_app(ctx, background=False), base_url="http://testserver", raise_server_exceptions=False)
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "u", "password": PW}).json()["csrf_token"]
    pid = c.post("/api/projects", json={"name": "p"}).json()["id"]; P = f"/api/projects/{pid}"; root = s.workspaces_dir / pid
    c.put(f"{P}/files/content", json={"path": "a.py", "content": "x = 1\n"})
    r = c.post(f"{P}/patches", json={"edits": {"a.py": "x = 2\n"}, "title": "t"}); pa = r.json()
    ok(r.status_code < 300 and (root / "a.py").read_text() == "x = 1\n", "a patch that was proposed changes nothing", (r.status_code, pa.get("status") or r.text[:200]))
    if "id" in pa:
        (root / "a.py").write_text("x = 3\n"); r = c.post(f"{P}/patches/{pa['id']}/decision", json={"approve": True})
        ok(r.status_code == 409 and (root / "a.py").read_text() == "x = 3\n", "applying after the file changed is refused", (r.status_code, r.text[:100]))
    e = c.post(f"{P}/executions", json={"command": "python -V", "origin": "model"}).json()
    ok(e.get("status") == "pending_approval", "a command of a model waits", e.get("status") or e)
    r = c.post(f"{P}/executions/{e.get('id')}/decision", json={"approve": False}); ok(r.status_code < 300 and c.post(f"{P}/executions/{e.get('id')}/decision", json={"approve": True}).status_code == 409, "a refused command cannot be approved afterwards", r.status_code)
    e = c.post(f"{P}/executions", json={"command": "python -V"}).json(); print("INFO   a command sent as origin=user (the default) runs without a second question:", e.get("status"), "(documented, KNOWN_ISSUES 5)")
    c.post(f"{P}/git/init"); r = c.post(f"{P}/git/push", json={"branch": "main"}); ok(r.status_code in (400, 403, 409), "push without confirm is refused", (r.status_code, r.text[:120]))
    ctx.db.execute("UPDATE projects SET classification='local_only' WHERE id=?", (pid,))
    r = c.patch(P, json={"classification": "public"}); print("INFO   the class of a project is lowered with one request, the question is asked by the browser only:", r.status_code)
    r = c.delete(P); print("INFO   a project is deleted with one request, the question is asked by the browser only:", r.status_code)
    ctx.db.close()
print(bad, "deviation(s)")
