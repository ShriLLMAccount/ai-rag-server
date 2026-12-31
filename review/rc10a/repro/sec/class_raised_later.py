"""Data class raised AFTER work began: a conversation long enough for a summary, a run of the coding agent and the proposal of a web search, each
with a control that really sends. Also: does a run of the agent go on after its user was disabled? A recording server on loopback is the provider.
Reusable check. Run: AIRAG_SRC=<repo root> python class_raised_later.py
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.providers.base import ProviderConfig           # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW, MARK, seen, delay = "synthetic-pass-phrase-1", "marigold", [], [0.0]


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        seen.append(self.rfile.read(int(self.headers["Content-Length"])).decode()); time.sleep(delay[0])
        ev = [{"choices": [{"delta": {"content": "fine"}, "index": 0}]}, {"choices": [{"delta": {}, "index": 0, "finish_reason": "stop"}]}]
        b = ("".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n").encode()
        try:
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        except OSError: pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Model); threading.Thread(target=srv.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as tmp:
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "CRITICAL"})
    ctx = build_context(s); ctx.auth.create_user("root", PW, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="far", locality="private_remote", base_url=f"http://127.0.0.1:{srv.server_port}/v1",
                                        approved_classifications=["public", "private", "sensitive"], config={"default_model": "m"}))
    with TestClient(create_app(ctx, background=True), base_url="http://testserver", raise_server_exceptions=False) as a:
        a.headers["X-CSRF-Token"] = a.post("/api/auth/login", json={"username": "root", "password": PW}).json()["csrf_token"]
        def talk(cls, n):
            pid = a.post("/api/projects", json={"name": cls, "classification": cls}).json()["id"]
            a.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": f"{MARK} = 1\n"})
            c = a.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "far", "model": "m", "classification": cls}).json()["id"]
            for i in range(n): a.post(f"/api/conversations/{c}/messages", json={"content": f"{MARK} {i}", "stream": False})
            return pid, c
        def report(name, control, strict): print("UNPROVEN" if not control[1] else "DEFECT" if strict[1] else "PASS  ", name, "| control (status, requests):", control, "| raised to local_only:", strict)
        def do(fn, wait=0.0):
            del seen[:]; r = fn(); end = time.time() + wait
            while time.time() < end and not seen: time.sleep(0.05)
            return r.status_code, len(seen)
        # summary
        _, c0 = talk("private", 6); p1, c1 = talk("private", 6); a.patch(f"/api/projects/{p1}", json={"classification": "local_only"})
        report("summary", do(lambda: a.post(f"/api/conversations/{c0}/summary")), do(lambda: a.post(f"/api/conversations/{c1}/summary")))
        # web search proposal: open for public only
        def suggest(c): a.patch(f"/api/conversations/{c}", json={"settings": {"web_research": True}}); return a.post(f"/api/conversations/{c}/research/suggest", json={"question": MARK})
        _, c2 = talk("public", 1); p3, c3 = talk("public", 1); a.patch(f"/api/projects/{p3}", json={"classification": "local_only"})
        x, y = do(lambda: suggest(c2)), do(lambda: suggest(c3)); report("proposal for a web search", x, y); print("INFO  ", suggest(c2).text[:150])
        # agent
        body = {"request": f"change a.py about {MARK}", "criteria": [f"{MARK} is 2"], "files": ["a.py"], "roles": {"default": {"provider_id": "far", "model": "m"}}}
        def state(i): return a.get(f"/api/agent/runs/{i}").json()
        def start(pid):
            r = a.post(f"/api/projects/{pid}/agent/runs", json=body); assert r.status_code == 200, r.text; accept(a, r.json()["id"]); return r.json()["id"]
        def accept(cl, i):  # a run asks no model before its plan is approved
            for _ in range(60):
                g = cl.get(f"/api/agent/runs/{i}").json(); w = g.get("approval") or g.get("pending")
                if w: break
                time.sleep(0.05)
            if not w: raise SystemExit(str({k: str(v)[:80] for k, v in g.items()}))
            r = cl.post(f"/api/agent/runs/{i}/decision", json={"approval_id": w["id"], "digest": w["digest"], "decision": "approve"}); assert r.status_code == 200, r.text
        p4, _ = talk("private", 0); del seen[:]; i4 = start(p4)
        for _ in range(80):
            time.sleep(0.05)
            if seen: break
        time.sleep(3); x = (200, len(seen)); st = state(i4); print("INFO   agent control:", st.get("state"), str(st.get("stop") or st.get("reason") or st.get("error"))[:160])
        delay[0] = 1.5; p5, _ = talk("private", 0); del seen[:]; i5 = start(p5)
        for _ in range(100):
            time.sleep(0.03)
            if seen: break
        n = len(seen); a.patch(f"/api/projects/{p5}", json={"classification": "local_only"}); time.sleep(5); st = state(i5)
        report("coding agent, further requests after the class was raised during the first one", x, (st.get("state"), len(seen) - n)); print("INFO  ", str({k: v for k, v in st.items() if k in ("state", "stop", "error", "reason", "last_error")})[:300])
        # user disabled during a run
        ctx.auth.create_user("bob", PW); b = TestClient(a.app, base_url="http://testserver", raise_server_exceptions=False); b.headers["X-CSRF-Token"] = b.post("/api/auth/login", json={"username": "bob", "password": PW}).json()["csrf_token"]
        pid = b.post("/api/projects", json={"name": "b"}).json()["id"]; b.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": f"{MARK} = 1\n"}); del seen[:]
        i = b.post(f"/api/projects/{pid}/agent/runs", json=body).json()["id"]
        accept(b, i)
        for _ in range(100):
            time.sleep(0.03)
            if seen: break
        n = len(seen); ctx.auth.set_disabled("bob", True); time.sleep(6)
        print("INFO   run of a user who was disabled during its first request: further requests", len(seen) - n, "| state", ctx.db.scalar("SELECT state FROM agent_runs WHERE id=?", (i,)), "| signed-in access", b.get("/api/projects").status_code)
srv.shutdown()
