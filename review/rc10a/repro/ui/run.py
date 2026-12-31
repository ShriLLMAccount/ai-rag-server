"""Purpose: run one browser script of this folder against a fresh temporary server.
How:  AIRAG_SRC=<repo copy> python run.py dup_effects.cjs   (needs Node with playwright+Chromium; axe checks need AXE=<path to axe.min.js>)
Environment for the server can be given as AIRAG_* variables. Everything is removed afterwards."""
import os, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = os.environ.get("AIRAG_SRC") or str(next(p for p in HERE.parents if (p / "backend/airag").is_dir()))
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
with tempfile.TemporaryDirectory() as d:
    env = {**os.environ, "AIRAG_SRC": SRC}
    cmd = [sys.executable, str(HERE / "server.py"), d + "/data", str(port)]
    srv = subprocess.Popen(cmd, env=env)
    for _ in range(200):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/auth/status", timeout=1); break
        except OSError:
            time.sleep(0.1)
    try:
        r = subprocess.run(["node", str(HERE / sys.argv[1]), *sys.argv[2:]], env={**env, "BASE": f"http://127.0.0.1:{port}", "DATA": d + "/data", "SERVER": "\n".join(cmd), "SRV_PID": str(srv.pid), "OUT": os.environ.get("OUT", d)}, timeout=int(os.environ.get("LIMIT", "280")))
    finally:
        srv.kill(); srv.wait()
sys.exit(r.returncode)
