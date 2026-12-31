"""Where do credentials end up? Synthetic keys, a model server on this computer that repeats the key in its error texts, and then a search
for every key in: database, WAL, uploads, backup archive, log file, audit list, API answers, diagnostics report, exports.
Second part (demonstrates an existing defect): a document with JSON credentials is attached and indexed; the request that reaches the model
server is recorded. Run: AIRAG_SRC=<repo root> python secrets_flow.py
"""
import io, json, logging, os, sys, tarfile, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
KEYS = {"AIRAG_KEY_ALPHA": "opaque4Zk3Wq9Lm2Xv7Bn5Rt8Yc1Pd6Hs", "AIRAG_KEY_GROQLIKE": "gsk_" + "Qx7Lm2Xv9Bn5Rt8Yc1Pd6Hs4Jf0GuZk3W" * 1,
        "AIRAG_GITHUB_TOKEN": "tokn" + "Pd6Hs4Jf0GuZk3WQx7Lm2Xv9Bn5Rt8Yc1", "AIRAG_SANDBOX_BROKER_TOKEN": "brkr" + "Hs4Jf0GuZk3WQx7Lm2Xv9Bn5Rt8Yc1Pd6Hs4Jf0Gu"}
os.environ.update(KEYS)
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.core.logging import setup_logging              # noqa: E402
from airag.ops.backup import run_backup                   # noqa: E402
from airag.ops.checks import diagnostics                  # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW = "synthetic-pass-phrase-1"
seen = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, kind="application/json"):
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": "m", "context_length": 32000}]}).encode())
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode(); seen.append(body)
        key = self.headers.get("Authorization", "")[7:]
        if "echo-the-key" in body:
            return self._send(401, json.dumps({"error": {"message": f"Incorrect API key provided: {key}. Header was 'Authorization: Bearer {key}'"}}).encode())
        ev = [{"choices": [{"delta": {"content": "fine"}, "index": 0}]}, {"choices": [{"delta": {}, "index": 0, "finish_reason": "stop"}]}]
        self._send(200, ("".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n").encode(), "text/event-stream")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Model); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/v1"
found = {}
with tempfile.TemporaryDirectory() as tmp:
    log = Path(tmp) / "log.jsonl"
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "DEBUG", "AIRAG_LOG_FILE": str(log), **KEYS})
    err, sys.stderr = sys.stderr, io.StringIO()
    setup_logging("DEBUG", True, str(log))
    ctx = build_context(s); ctx.auth.create_user("root", PW, is_admin=True); ctx.auth.create_user("bob", PW)
    app = create_app(ctx, background=False)
    a = TestClient(app, base_url="http://testserver", raise_server_exceptions=False)
    r = a.post("/api/auth/login", json={"username": "root", "password": PW}); a.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    answers = []
    def call(m, p, **k):
        r = a.request(m, p, **k); answers.append((m + " " + p, r.text)); return r
    lit = call("PUT", "/api/providers/lit", json={"id": "lit", "kind": "openai_compatible", "display_name": "x", "locality": "local", "base_url": url, "config": {"api_key_ref": KEYS["AIRAG_KEY_GROQLIKE"]}})
    lit2 = call("PUT", "/api/providers/lit", json={"id": "lit", "kind": "openai_compatible", "display_name": "x", "locality": "local", "base_url": url, "config": {"api_key_ref": "env:" + KEYS["AIRAG_KEY_GROQLIKE"]}})
    box = call("PUT", "/api/providers/lit", json={"id": "lit", "kind": "openai_compatible", "display_name": "x", "locality": "local", "base_url": url, "config": {"api_key_ref": "env:AIRAG_SANDBOX_BROKER_TOKEN"}})
    for pid, var in (("alpha", "AIRAG_KEY_ALPHA"), ("groqlike", "AIRAG_KEY_GROQLIKE")):
        r = call("PUT", f"/api/providers/{pid}", json={"id": pid, "kind": "openai_compatible", "display_name": pid, "locality": "local", "base_url": url,
                 "approved_classifications": ["public", "private", "sensitive", "local_only"], "config": {"api_key_ref": "env:" + var, "default_model": "m"}})
        assert r.status_code == 200, r.text
        call("POST", f"/api/providers/{pid}/diagnose", json={"generate": True})
        c = call("POST", "/api/conversations", json={"title": "t", "provider_id": pid, "model": "m"}).json()["id"]
        call("POST", f"/api/conversations/{c}/messages", json={"content": "echo-the-key please", "stream": False})
        call("GET", f"/api/conversations/{c}"); call("GET", f"/api/conversations/{c}/export"); call("GET", f"/api/conversations/{c}/export?format=json")
    tok = call("POST", "/api/workers/enrollments", json={"pool_id": "none"})
    for p in ("/api/providers", "/api/usage", "/api/costs", "/api/admin/status", "/api/admin/audit", "/api/admin/operations", "/api/workers/enrollments", "/api/connections", "/api/evaluations/options"):
        call("GET", p)
    q = {"dataset": "basics-development", "provider_id": "groqlike", "model": "m"}
    ev = call("POST", "/api/evaluations", json={**q, "token": call("POST", "/api/evaluations/preview", json=q).json().get("token", "")}).json().get("id")
    if ev:
        import time
        for _ in range(100):
            if a.get(f"/api/evaluations/{ev}?items=false").json()["status"] not in ("queued", "running"): break
            time.sleep(0.2)
        call("GET", f"/api/evaluations/{ev}/export"); call("GET", f"/api/evaluations/{ev}/export?format=csv")
    # part 2
    P = "Zk3Wq9Lm2Xv7Bn5R"
    doc = json.dumps({"database": {"user": "app", "password": P}, "service": {"api_key": "3f9a1c7e5b2d8f604a1b3c5d7e9f0a2b"}}, indent=1)
    plain = "password: " + P + "\n"
    pid = call("POST", "/api/projects", json={"name": "p"}).json()["id"]
    a.put(f"/api/projects/{pid}/files/content", json={"path": "settings.json", "content": doc})
    a.put(f"/api/projects/{pid}/files/content", json={"path": "settings.yaml", "content": plain})
    ix = a.post(f"/api/projects/{pid}/index").json()
    c = a.post("/api/conversations", json={"title": "t", "provider_id": "alpha", "model": "m"}).json()["id"]
    f = a.post("/api/files", files={"file": ("settings.json", doc.encode())}, data={"conversation_id": c}).json()["id"]
    del seen[:]; a.post(f"/api/conversations/{c}/messages", json={"content": "what is this file for?", "attachment_ids": [f], "stream": False}); att = "".join(seen)
    f2 = a.post("/api/files", files={"file": ("settings.yaml", plain.encode())}, data={"conversation_id": c}).json()["id"]
    c2 = a.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "alpha", "model": "m"}).json()["id"]
    del seen[:]; a.post(f"/api/conversations/{c2}/messages", json={"content": "database user password settings", "stream": False}); ret = "".join(seen)
    chunks = [r["text"] for r in ctx.db.query("SELECT c.text FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.path LIKE '%settings%'")]
    archive = Path(run_backup(s)["path"])
    report = json.dumps(diagnostics(s, log.read_text().splitlines()))
    logging.shutdown(); sys.stderr, captured = err, sys.stderr.getvalue()
    places = {"database+WAL and other files of the data directory": b"".join(p.read_bytes() for p in s.data_dir.rglob("*") if p.is_file() and p != archive),
              "backup (unpacked)": b"".join(t.extractfile(m).read() for t in [tarfile.open(archive)] for m in t.getmembers() if m.isfile()),
              "log": log.read_bytes() + captured.encode(), "answers of the API": "\n".join(t for _, t in answers).encode(), "diagnostics": report.encode()}
    ctx.db.close()
srv.shutdown()
bad = 0
for where, data in places.items():
    hits = [n for n, v in {**KEYS, "password of a user": PW}.items() if v.encode() in data]
    if where == "answers of the API":
        assert tok.status_code == 400 or "token" in tok.json()
    bad += bool(hits); print("DEFECT" if hits else "PASS  ", f"no credential in: {where} ({len(data)} bytes)", hits or "")
print("PASS  " if lit.status_code == lit2.status_code == 400 else "DEFECT", "a literal key is refused as api_key_ref, with and without env:", lit.status_code, lit2.status_code)
print("PASS  " if box.status_code == 400 else "DEFECT", "the token of the sandbox cannot be named as a key", box.status_code)
print("INFO   evaluation:", ev)
print("PASS  " if not any(P in t for t in chunks if t.startswith("password:")) else "DEFECT", "YAML password is blacked out in the index")
print("DEFECT" if any(P in t for t in chunks) else "PASS  ", "JSON password in the index (chunks table)")
print("DEFECT" if P in att else "PASS  ", "JSON password sent to the model server with an attachment")
print("DEFECT" if P in ret else "PASS  ", "JSON password sent to the model server as a retrieved passage")
print("INFO   redactions counted by the index:", ix.get("redactions"), "| the YAML form reached the server from the index:", ("password: " + P) in ret)
