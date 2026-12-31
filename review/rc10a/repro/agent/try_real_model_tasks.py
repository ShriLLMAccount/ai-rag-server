"""Tries real_model_tasks.py with a small scripted server on a free local port. No model. Proves: both ways work, a finished pair is not repeated, an error is
repeated, the time limit ends a task."""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from authored import GOOD, arbiter, file_of
from lab import plan_of, role_of
from tasks import TASKS, answer

HERE = Path(__file__).parent
MODE = {"way": "right", "wait": 0.0, "asked": 0}


class Req:
    def __init__(self, messages):
        self.messages = messages


def reply(messages):
    text = "\n".join(m["content"] for m in messages)
    t = next(t for t in TASKS if any(k in text for k in t.project if not k.startswith("tests/") and not k.endswith("__init__.py")))
    role = role_of(Req(messages))
    if MODE["way"] == "prose" and len(messages) == 2:
        return "I would change the function."
    if role == "planner":
        return plan_of(t)
    if role == "acceptance_author":
        return file_of(GOOD.get(t.id, ""))(Req(messages))
    if role == "arbiter":
        return arbiter(True)(Req(messages))
    if role == "recheck":
        return '<<<CALL report_done {"summary": "The tests are right."}>>>'
    return answer(t, t.partial if MODE["way"] == "partial" else t.right)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._json({"object": "list", "data": [{"id": "scripted", "object": "model"}]} if self.path.endswith("/models") else {}, 200 if self.path.endswith("/models") else 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        MODE["asked"] += 1
        if MODE["way"] == "down":
            return self._json({"error": {"message": "not now"}}, 500)
        time.sleep(MODE["wait"])
        text = reply(body["messages"])
        use = {"prompt_tokens": sum(len(m["content"]) for m in body["messages"]) // 4, "completion_tokens": len(text) // 4}
        if not body.get("stream"):
            return self._json({"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": use})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for i in range(0, len(text), 200):
                self.wfile.write(f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': text[i:i + 200]}}]})}\n\n".encode())
            self.wfile.write(f"data: {json.dumps({'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': use})}\n\ndata: [DONE]\n\n".encode())
        except OSError:
            pass


def call(url, out, *args):
    env = {**os.environ, "AIRAG_REVIEW_BASE_URL": url, "AIRAG_REVIEW_MODEL": "scripted", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    before = MODE["asked"]
    r = subprocess.run([sys.executable, str(HERE / "real_model_tasks.py"), "--run-model-code", "--out", str(out), *args], env=env, capture_output=True, text=True, timeout=110)
    print(f"--- {MODE['way']} {' '.join(args)} (exit {r.returncode}, {MODE['asked'] - before} requests)\n{r.stdout}{r.stderr[-1500:]}", flush=True)
    return [json.loads(x) for x in out.read_text().splitlines()]


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    with tempfile.TemporaryDirectory(prefix="lab-") as tmp:
        out = Path(tmp) / "a.jsonl"
        rows = call(url, out)
        assert len(rows) == 16 and all(r["outcome"] == "solved" for r in rows), "right answers"
        n = MODE["asked"]
        assert len(call(url, out)) == 16 and MODE["asked"] == n, "nothing is asked twice"
        MODE["way"], out = "partial", Path(tmp) / "b.jsonl"
        assert all(r["outcome"] in ("wrong", "gave up") for r in call(url, out, "--tasks", "t1,t6")), "incomplete answers"
        MODE["way"], out = "prose", Path(tmp) / "c.jsonl"
        assert [r["outcome"] for r in call(url, out, "--tasks", "t1", "--ways", "single,single_retry")] == ["unusable", "solved"], "a second try"
        MODE["way"], out = "down", Path(tmp) / "d.jsonl"
        assert {r["outcome"] for r in call(url, out, "--tasks", "t1")} == {"error"}, "the server is down"
        MODE["way"] = "right"
        assert [r["outcome"] for r in call(url, out, "--tasks", "t1")] == ["error", "error", "solved", "solved"], "errors are repeated"
        MODE["wait"], out = 8.0, Path(tmp) / "e.jsonl"
        assert [r["outcome"] for r in call(url, out, "--tasks", "t1", "--minutes", "0.05")] == ["time", "time"], "the time limit"
    server.shutdown()
    print("ok")


main()
