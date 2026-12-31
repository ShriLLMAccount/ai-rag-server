"""Ways past the central switches: the stand-alone check script, and the environment proxy of a provider that is declared as local.

DEMONSTRATES EXISTING DEFECTS / LIMITS of RC9 (lines that begin with DEFECT). Everything listens on 127.0.0.1 inside this process; no name is resolved.
1. scripts/validate_provider.py, run with AIRAG_CONNECTIONS=this_computer against a provider declared 'private_remote': does a request with text leave?
   The control is the command 'airag provider-check' with the same provider.
2. A 'local' provider, approved for local_only data, with trust_env_proxy = true: who receives the prompt?
Run:  python ways_around.py      (AIRAG_SRC=<source root> if needed)
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from _common import ROOT, ask, new_ctx, req, say

from airag.providers.base import ProviderConfig, ProviderError

seen: list[tuple[str, str, bool]] = []


class Recorder(BaseHTTPRequestHandler):
    """An HTTP proxy that answers everything itself as an OpenAI-compatible server."""

    def log_message(self, *a):
        pass

    def _send(self, body, ct):
        self.send_response(200)
        self.send_header("content-type", ct)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        seen.append(("GET", self.path, False))
        self._send(json.dumps({"data": [{"id": "m"}]}).encode(), "application/json")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        seen.append(("POST", self.path, b"SYNTHETIC-SECRET" in body or b"messages" in body))
        parts = [{"choices": [{"delta": {"content": "4"}}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                 {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 1, "total_tokens": 10}}]
        self._send(b"".join(f"data: {json.dumps(p)}\n\n".encode() for p in parts) + b"data: [DONE]\n\n", "text/event-stream")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PROXY = f"http://127.0.0.1:{srv.server_port}"


def script(locality, base, **env):
    seen.clear()
    r = subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "scripts" / "validate_provider.py"), "--kind", "openai_compatible", "--locality", locality,
                        "--base-url", base, "--model", "m", "--generate"], capture_output=True, text=True, timeout=60,
                       env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), **env})
    return r.returncode, [x for x in seen if x[0] == "POST"], (r.stdout + r.stderr).strip().splitlines()[-1:]


code, posts, last = script("private_remote", PROXY + "/v1", AIRAG_CONNECTIONS="this_computer")
say(bool(posts), f"validate_provider.py, private_remote, AIRAG_CONNECTIONS=this_computer: exit {code}, {len(posts)} POST with a prompt left")


def check():
    """The control: the command of the application itself, with the same provider stored."""
    data = tempfile.mkdtemp(prefix="airag-repro-") + "/data"
    ctx = new_ctx(data_dir=data)
    ctx.providers.upsert(ProviderConfig(id="lan", kind="openai_compatible", display_name="lan", locality="private_remote", base_url=PROXY + "/v1", approved_classifications=["public"],
                                        config={"models": ["m"], "default_model": "m"}))
    ctx.db.close()
    out = []
    for mode in ("normal", "this_computer"):
        seen.clear()
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", "airag.cli", "provider-check", "lan", "--generate"], capture_output=True, text=True, timeout=60,
                           env={"PATH": os.environ["PATH"], "HOME": "/tmp", "PYTHONPATH": str(ROOT / "backend"), "AIRAG_DATA_DIR": data, "AIRAG_CONNECTIONS": mode})
        out.append((mode, r.returncode, len([x for x in seen if x[0] == "POST"])))
    say(out[0][2] == 0 or out[1][2] != 0, f"control, 'airag provider-check' (mode, exit status, POST requests): {out}")


check()

async def local_with_proxy():
    os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = PROXY
    ctx = new_ctx(connections="this_computer")
    host = "http://model-server.localhost:9/v1"
    for url in ("http://127.0.0.1:9/v1", host):
        seen.clear()
        try:
            ctx.providers.upsert(ProviderConfig(id="home", kind="openai_compatible", display_name="home", locality="local", base_url=url, approved_classifications=["public", "local_only"],
                                                config={"models": ["m"], "max_retries": 0, "trust_env_proxy": True}))
            text = await ask(ctx.providers.get("home"), req(text="SYNTHETIC-SECRET", classification="local_only"))
        except (ValueError, ProviderError) as e:
            text = f"refused: {str(e)[:160]}"
        say(any(x[2] for x in seen), f"local provider {url}, trust_env_proxy=true, mode this_computer: answer {text!r}; the proxy received {[x[:2] for x in seen]}")

asyncio.run(local_with_proxy())
srv.shutdown()
