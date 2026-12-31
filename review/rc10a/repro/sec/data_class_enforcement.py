"""Does text of a local_only project leave? Every way out is tried through the HTTP interface against a recording server that is declared as
"another computer" (private_remote) and approved for public, private and sensitive data. Then the same with a private project as control.

Demonstrates an existing gap: `git push` does not look at the classification, although the page "First steps" says that local_only data
"never leaves this computer, whatever was approved". The push goes to a local bare repository (setting for tests), nothing leaves here.
Run: AIRAG_SRC=<repo root> python data_class_enforcement.py
"""
import json, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.providers.base import ProviderConfig           # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW, MARK = "synthetic-pass-phrase-1", "marigold-secret-fact"
seen = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, kind="application/json"):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self._send(json.dumps({"data": [{"id": "m", "context_length": 32000}]}).encode())
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode(); seen.append((self.path, body))
        if "embeddings" in self.path:
            texts = json.loads(body)["input"]; texts = [texts] if isinstance(texts, str) else texts
            return self._send(json.dumps({"data": [{"index": i, "embedding": [0.1 * (i + 1), 0.2, 0.3, 0.4]} for i, _ in enumerate(texts)], "model": "e"}).encode())
        ev = [{"choices": [{"delta": {"content": "fine"}, "index": 0}]}, {"choices": [{"delta": {}, "index": 0, "finish_reason": "stop"}]}]
        self._send(("".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n").encode(), "text/event-stream")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Model); threading.Thread(target=srv.serve_forever, daemon=True).start()
bad = 0


def verdict(ok, text, more=""):
    global bad
    bad += not ok; print("PASS  " if ok else "DEFECT", text, more)


with tempfile.TemporaryDirectory() as tmp:
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_GIT_ALLOW_LOCAL_REMOTES": "true", "AIRAG_LOG_LEVEL": "CRITICAL", "AIRAG_API_RATE_PER_MINUTE": "100000"})
    ctx = build_context(s); ctx.auth.create_user("root", PW, is_admin=True)
    url = f"http://127.0.0.1:{srv.server_port}/v1"
    ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="far", locality="private_remote", base_url=url, approved_classifications=["public", "private", "sensitive"], config={"default_model": "m"}))
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="nb", locality="worker_pool", approved_classifications=["public", "private", "sensitive"], config={"default_model": "m"}))
    try:
        ctx.providers.upsert(ProviderConfig(id="x", kind="openai_compatible", display_name="x", locality="private_remote", base_url=url, approved_classifications=["local_only"])); verdict(False, "local_only approval for a remote provider")
    except ValueError:
        verdict(True, "a provider elsewhere cannot be approved for local_only")
    app = create_app(ctx, background=True)
    with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as a:
        r = a.post("/api/auth/login", json={"username": "root", "password": PW}); a.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        r = a.put("/api/admin/embedding", json={"kind": "provider", "provider": "far", "model": "e"}); assert r.status_code == 200, r.text
        def walk(cls):
            pid = a.post("/api/projects", json={"name": cls, "classification": cls}).json()["id"]
            a.put(f"/api/projects/{pid}/files/content", json={"path": "notes.md", "content": f"# Notes\n\nThe {MARK} is blue.\n"})
            st = a.get(f"/api/projects/{pid}/index").json(); consent = (st.get("embedding") or {}).get("consent") or ""
            out = {}
            def go(name, fn):
                del seen[:]; r = fn(); time.sleep(0.05)
                out[name] = (getattr(r, "status_code", r), sum(MARK in b for _, b in seen), len(seen))
            go("index and embed", lambda: a.post(f"/api/projects/{pid}/index", params={"agree": consent} if consent else {}))
            go("search (query is embedded)", lambda: a.post(f"/api/projects/{pid}/search", json={"query": MARK}))
            c = a.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "far", "model": "m", "classification": "public"}).json()["id"]
            go("message", lambda: a.post(f"/api/conversations/{c}/messages", json={"content": f"what about {MARK}", "stream": False}))
            go("message, provider and fallbacks named in the request", lambda: a.post(f"/api/conversations/{c}/messages", json={"content": f"and {MARK}", "stream": False, "provider_id": "simulated", "fallbacks": ["far"], "model": "none"}))
            go("regenerate", lambda: a.post(f"/api/conversations/{c}/regenerate", json={"stream": False, "provider_id": "far"}))
            go("summary", lambda: a.post(f"/api/conversations/{c}/summary"))
            go("proposal for a web search", lambda: (a.patch(f"/api/conversations/{c}", json={"settings": {"web_research": True}}), a.post(f"/api/conversations/{c}/research/suggest", json={"question": MARK}))[1])
            go("job file for a notebook", lambda: a.post(f"/api/conversations/{c}/messages", json={"content": f"batch {MARK}", "stream": False, "provider_id": "nb"}))
            go("review", lambda: _run(a, "/api/workflow-runs", {"definition": {"stages": [{"type": "independent", "reviewers": [{"key": "a", "role": "code_reviewer", "provider_id": "far", "model": "m"}]}]}, "project_id": pid, "paths": ["notes.md"], "classification": "public"}))
            go("coding agent", lambda: _run(a, f"/api/projects/{pid}/agent/runs", {"request": f"change notes.md about {MARK}", "roles": {"default": {"provider_id": "far", "model": "m"}}}))
            # history keeps its class when labels are loosened, and in a fork
            a.patch(f"/api/conversations/{c}", json={"project_id": None, "classification": "public"})
            go("message after the conversation left the project and was relabelled public", lambda: a.post(f"/api/conversations/{c}/messages", json={"content": "go on", "stream": False, "provider_id": "far"}))
            return pid, out
        def _run(a, path, body):
            r = a.post(path, json=body)
            for _ in range(30):
                time.sleep(0.1)
                if seen: break
            return r
        pid, strict = walk("local_only"); _, control = walk("private")
        for name in strict:
            verdict(strict[name][2] == 0, f"local_only: nothing sent by: {name}", f"status {strict[name][0]}, control (private): status {control[name][0]}, {control[name][2]} request(s), {control[name][1]} with the text")
        jobs = ctx.db.scalar("SELECT COUNT(*) FROM batch_jobs WHERE classification='local_only'"); verdict(jobs == 0, "no job file with local_only data")
        # git push
        bare = Path(tmp) / "bare.git"; subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        a.post(f"/api/projects/{pid}/git/init"); a.post(f"/api/projects/{pid}/git/commit", json={"message": "x"}); a.post(f"/api/projects/{pid}/git/branches", json={"name": "feature"})
        subprocess.run(["git", "-C", str(s.workspaces_dir / pid), "remote", "add", "origin", str(bare)], check=True)
        r = a.post(f"/api/projects/{pid}/git/push", json={"branch": "feature", "confirm": True})
        there = MARK in subprocess.run(["git", "-C", str(bare), "show", "feature:notes.md"], capture_output=True, text=True).stdout
        verdict(not there, "git push of a local_only project is refused or at least asks", f"status {r.status_code}: {r.text[:160]}; file is at the remote: {there}")
        row = ctx.db.one("SELECT details_json FROM audit_log WHERE action='git_push'"); print("INFO   audit of the push:", row and row["details_json"])
        a.put("/api/connections", json={"mode": "own_network"}); s.git_allow_local_remotes = False
        asked = []; ctx.git._validated_addresses = lambda u: asked.append(u) or []
        try: ctx.git.remote_pin("https://github.com/x/y.git"); why = ""
        except Exception as e: why = str(e)
        verdict("offline" in why.lower() or "nothing was sent" in why.lower(), "offline mode refuses a push/clone to a https:// remote before its name is looked up", f"{why[:140]} {asked}")
        a.patch(f"/api/projects/{pid}", json={"classification": "public"})
        print("INFO   audit when a project goes from local_only to public:", ctx.db.scalar("SELECT details_json FROM audit_log WHERE action='project_updated' ORDER BY id DESC LIMIT 1"))
srv.shutdown(); print(f"{bad} deviation(s)")
