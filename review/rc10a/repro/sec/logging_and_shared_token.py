"""Three small checks. (1) With log_json = false a traceback is written without redaction, with JSON (the default) it is redacted.
(2) log_prompts = true announces that prompts are written to the log; nothing does. (3) Every normal user pushes with the one token of the
installation (AIRAG_GITHUB_TOKEN); there is no switch per user. The push itself is replaced by a recorder: nothing is contacted.
Demonstrates existing behaviour (findings). Run: AIRAG_SRC=<repo root> python logging_and_shared_token.py
"""
import io, logging, os, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
os.environ["AIRAG_GITHUB_TOKEN"] = "synthetic-token-of-the-owner"
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings, validate_settings # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.core.logging import setup_logging              # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW, KEY, TEXT = "synthetic-pass-phrase-1", "ghp_" + "Zk3Wq9Lm2Xv7Bn5Rt8Yc1Pd6Hs4Jf0GuAbCd", "the marigold is blue"
err = sys.stderr
for js in (True, False):
    sys.stderr = io.StringIO(); setup_logging("INFO", js)
    try:
        raise ValueError(f"bad header Authorization: {KEY}")
    except ValueError:
        logging.getLogger("airag.x").exception("failed with %s", KEY)
    got = sys.stderr.getvalue(); sys.stderr = err
    print("DEFECT" if KEY in got else "PASS  ", f"log_json={js}: key in the message or traceback:", KEY in got)
with tempfile.TemporaryDirectory() as tmp:
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_PROMPTS": "true"})
    print("INFO  ", [w for w in validate_settings(s) if "log_prompts" in w])
    sys.stderr = io.StringIO(); setup_logging("DEBUG", True)
    ctx = build_context(s); ctx.auth.create_user("owner", PW, is_admin=True); ctx.auth.create_user("bob", PW)
    app = create_app(ctx, background=False)
    b = TestClient(app, base_url="http://testserver"); b.headers["X-CSRF-Token"] = b.post("/api/auth/login", json={"username": "bob", "password": PW}).json()["csrf_token"]
    c = b.post("/api/conversations", json={"title": "t", "provider_id": "simulated"}).json()["id"]
    b.post(f"/api/conversations/{c}/messages", json={"content": TEXT, "stream": False})
    got = sys.stderr.getvalue(); sys.stderr = err; setup_logging("CRITICAL", True)
    print("DEFECT" if TEXT not in got else "PASS  ", "log_prompts=true: the prompt is in the log at level DEBUG:", TEXT in got, "(privacy is not harmed; the setting and its warning are wrong)")
    pid = b.post("/api/projects", json={"name": "p"}).json()["id"]
    b.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "x"}); b.post(f"/api/projects/{pid}/git/init"); b.post(f"/api/projects/{pid}/git/commit", json={"message": "x"})
    b.post(f"/api/projects/{pid}/git/branches", json={"name": "feature"})
    subprocess.run(["git", "-C", str(s.workspaces_dir / pid), "remote", "add", "origin", "https://github.com/owner-example/private-example.git"], check=True)
    real, pushes = ctx.git._git, []
    def recorder(root, args, **k):
        if args[0] == "push":
            pushes.append((args, (k.get("extra_env") or {}).get("AIRAG_PUSH_TOKEN"))); return ""
        return real(root, args, **k)
    ctx.git._git, ctx.git.remote_pin = recorder, lambda u: []
    r = b.post(f"/api/projects/{pid}/git/push", json={"branch": "feature", "confirm": True})
    print("DEFECT" if pushes and pushes[0][1] else "PASS  ", "a normal user pushes with the token of the owner:", r.status_code, pushes)
    ctx.db.close()
