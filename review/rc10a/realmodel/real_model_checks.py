#!/usr/bin/env python3
"""Behaviour of the application with a REAL small language model that this script starts, kills and starts again (llama-server).

    AIRAG_SRC=/path/to/rc9 python real_model_checks.py --server /path/to/llama-server --gguf model.gguf --out result.json [--threads 3]

Checked: discovery and diagnosis; an answer in pieces; two facts from earlier turns (history); the same after a restart of the application; the model server
is killed in the middle of an answer; a question while it is away; a question after it is back, without a restart of AIRAG; Stop in the middle; a question
longer than the context window; two questions at once to a server that takes one. What the model says is recorded; only the history questions
look for a word in it. Lines "ok: false" have to be read. Nothing leaves the computer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
PW = "synthetic-review-password"


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(url: str, seconds: float = 90) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if httpx.get(url, trust_env=False, timeout=2).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    return False


class Bench:
    def __init__(self, a: argparse.Namespace, tmp: Path) -> None:
        self.a, self.tmp, self.lport, self.port, self.wport = a, tmp, port(), port(), port()
        self.llm: subprocess.Popen[bytes] | None = None
        self.app: subprocess.Popen[bytes] | None = None
        self.out: dict[str, Any] = {"model": a.gguf.name, "context": a.context, "threads": a.threads, "checks": {}}
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and "proxy" not in k.lower()} | {
            "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_PORT": str(self.port), "AIRAG_WORKER_PORT": str(self.wport),
            "AIRAG_STATIC_DIR": str(SRC / "frontend/static"), "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_API_RATE_PER_MINUTE": "100000"}

    def start_llm(self) -> float:
        t = time.monotonic()
        self.llm = subprocess.Popen([str(self.a.server), "-m", str(self.a.gguf), "--alias", "small", "--host", "127.0.0.1", "--port", str(self.lport), "-c", str(self.a.context),
                                     "-np", "1", "--cache-ram", "0", "-t", str(self.a.threads)], stdout=(self.tmp / "llm.log").open("ab"), stderr=subprocess.STDOUT)
        assert wait(f"http://127.0.0.1:{self.lport}/health")
        return round(time.monotonic() - t, 1)

    def start_app(self) -> None:
        self.app = subprocess.Popen([sys.executable, "-m", "airag.cli", "serve"], env=self.env, stdout=(self.tmp / "app.log").open("ab"), stderr=subprocess.STDOUT)
        assert wait(f"http://127.0.0.1:{self.port}/healthz")
        self.c = httpx.Client(base_url=f"http://127.0.0.1:{self.port}/api", timeout=600, trust_env=False)
        self.c.headers["X-CSRF-Token"] = self.c.post("/auth/login", json={"username": "admin", "password": PW}).json()["csrf_token"]

    def note(self, name: str, ok: bool, **what: Any) -> None:
        self.out["checks"][name] = {"ok": ok, **what}
        print(json.dumps({name: self.out["checks"][name]}, ensure_ascii=False)[:600], flush=True)

    def conversation(self) -> str:
        return self.c.post("/conversations", json={"title": "check", "provider_id": "local", "model": "small"}).json()["id"]

    def last(self, cid: str) -> dict[str, Any]:
        return [m for m in self.c.get(f"/conversations/{cid}").json()["messages"] if m["role"] == "assistant"][-1]

    def ask(self, cid: str, text: str, at_piece: Any = None, max_tokens: int = 60) -> dict[str, Any]:
        """Streams an answer; ``at_piece(number, message id)`` is called for every piece."""
        t, first, n, mid = time.monotonic(), None, 0, None
        with self.c.stream("POST", f"/conversations/{cid}/messages", json={"content": text, "stream": True, "params": {"temperature": 0, "max_tokens": max_tokens}}) as r:
            if r.status_code >= 400:
                return {"http": r.status_code, "detail": r.read().decode()[:300], "seconds": round(time.monotonic() - t, 1)}
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:])
                mid = mid or ev.get("message_id") or (ev.get("message") or {}).get("id")
                if ev.get("type") in ("delta", "token", "text"):
                    n += 1
                    first = first or round(time.monotonic() - t, 2)
                    if at_piece:
                        at_piece(n, mid)
        m = self.last(cid)
        return {"status": m["status"], "error": m["error"], "text": m["content"][:300], "pieces": n, "first_piece_s": first, "seconds": round(time.monotonic() - t, 1)}

    def run(self) -> None:
        self.out["model_start_s"] = self.start_llm()
        subprocess.run([sys.executable, "-m", "airag.cli", "user", "create", "--admin", "--password-stdin", "admin"], input=PW, text=True, env=self.env, check=True, capture_output=True)
        self.start_app()
        r = self.c.put("/providers/local", json={"id": "local", "kind": "openai_compatible", "display_name": "Local", "locality": "local", "base_url": f"http://127.0.0.1:{self.lport}/v1",
                                                 "approved_classifications": ["public", "private"], "enabled": True, "priority": 10, "config": {"timeout_s": 300}})
        d = self.c.post("/providers/local/diagnose", json={}).json()
        self.note("discovery", r.status_code == 200 and "small" in json.dumps(d), http=r.status_code, diagnosis=json.dumps(d)[:500])
        cid = self.conversation()
        a = self.ask(cid, "Remember these two facts: my boat is called Heron Nine and it is painted orange. Answer only with OK.", max_tokens=20)
        self.note("answer_in_pieces", a.get("status") == "complete" and a["pieces"] >= 1, **a)
        long = self.ask(self.conversation(), "Count from one to twenty in words, separated by commas.", max_tokens=100)
        self.note("many_pieces", long.get("status") == "complete" and long["pieces"] > 5, **long)
        a = self.ask(cid, "What is my boat called? Answer in one short sentence.")
        self.note("history", bool(re.search("heron", a.get("text", ""), re.I)), **a)
        self.app.send_signal(signal.SIGTERM)
        self.app.wait(30)
        self.start_app()
        a = self.ask(cid, "Which colour is my boat? Answer in one short sentence.")
        self.note("history_after_restart", bool(re.search("orange", a.get("text", ""), re.I)), **a)

        cid2 = self.conversation()
        a = self.ask(cid2, "Write a long story about a lighthouse.", at_piece=lambda n, _mid: self.llm.kill() if n == 15 else None, max_tokens=300)
        self.note("model_server_killed_in_the_middle", a.get("status") not in ("complete", "streaming", None) and bool(a["error"]) and bool(a["text"]), **a)
        self.llm.wait(10)
        a = self.ask(cid2, "Say hello.")
        self.note("model_server_away", a.get("status") != "complete" and bool(a.get("error") or a.get("detail")), **a)
        self.out["model_start_again_s"] = self.start_llm()
        a = self.ask(cid2, "Say hello in one word.")
        self.note("model_server_back_without_restart", a.get("status") == "complete" and bool(a["text"]), **a)

        def stop(n: int, mid: str | None) -> None:
            if n == 10:
                cl = httpx.Client(base_url=self.c.base_url, cookies=self.c.cookies, headers={"X-CSRF-Token": self.c.headers["X-CSRF-Token"]}, trust_env=False)
                stopped["id"], stopped["t"] = mid, time.monotonic()
                stopped["http"] = cl.post(f"/messages/{mid or self.last(cid3)['id']}/cancel").status_code

        stopped: dict[str, Any] = {}
        cid3 = self.conversation()
        a = self.ask(cid3, "Write a long story about a harbour.", at_piece=stop, max_tokens=400)
        ended = time.monotonic() - stopped.get("t", 0)
        time.sleep(1.5)
        slots = httpx.get(f"http://127.0.0.1:{self.lport}/slots", trust_env=False).json()
        self.note("stop", a.get("status") == "cancelled" and not slots[0]["is_processing"], ended_after_s=round(ended, 2), model_still_working=slots[0]["is_processing"], http=stopped.get("http"), **a)

        a = self.ask(self.conversation(), "Summarise: " + " ".join(f"Item {i} of the list weighs {i} kilograms." for i in range(self.a.context // 4)))
        self.note("longer_than_the_window", a.get("status") != "complete" or bool(a.get("text")), **a)
        got: list[Any] = []
        c1, c2 = self.conversation(), self.conversation()
        ts = [threading.Thread(target=lambda c=c: got.append(self.ask(c, "Name one colour.", max_tokens=10))) for c in (c1, c2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.note("two_at_once", all(g.get("status") == "complete" for g in got), answers=got)

    def stop(self) -> None:
        for p in (self.app, self.llm):
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(15)
                except subprocess.TimeoutExpired:
                    p.kill()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", type=Path, required=True)
    ap.add_argument("--gguf", type=Path, required=True)
    ap.add_argument("--context", type=int, default=4096)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="rc10a-real-") as d:
        b = Bench(args, Path(d))
        try:
            b.run()
        finally:
            b.stop()
            args.out.write_text(json.dumps(b.out, indent=1, ensure_ascii=False))
