"""Demonstrates an EXISTING defect: the summary of an index run always says that nothing was redacted.

Run: AIRAG_SRC=/path/to/ai-rag-server python index_redactions_zero.py     (synthetic key, temporary installation, no network)
"""
import os
import pathlib
import sys
import tempfile

SRC = pathlib.Path(os.environ.get("AIRAG_SRC") or pathlib.Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(SRC / "backend"))
from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": tmp, "AIRAG_LOG_JSON": "false", "AIRAG_ALLOWED_HOSTS": "testserver"}))
    ctx.auth.create_user("owner", "synthetic-password-for-a-test", is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "owner", "password": "synthetic-password-for-a-test"}).json()["csrf_token"]
        pid = c.post("/api/projects", json={"name": "p"}).json()["id"]
        c.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "The key is " + "AKIA" + "Q" * 16 + " here.\n"})
        said = c.post(f"/api/projects/{pid}/index").json()
        row = dict(ctx.db.one("SELECT redactions FROM documents WHERE project_id = ?", (pid,)))
        text = ctx.db.scalar("SELECT text FROM chunks WHERE project_id = ?", (pid,))
print("stored text:", text.strip(), "| row of the document:", row, "| answer of the run: redactions =", said["redactions"])
print("PASS" if said["redactions"] == row["redactions"] else "DEFECT: the summary does not count what was redacted")
