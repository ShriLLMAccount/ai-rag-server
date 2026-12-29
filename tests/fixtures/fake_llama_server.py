#!/usr/bin/env python3
"""Stands in for ``llama-server`` in notebook tests: takes the same options, serves one model with scripted answers.

``AIRAG_FAKE_ANSWER`` chooses what goes wrong: ok (default), broken (the stream ends early), garbage (a line that is not JSON),
exit (the program ends at once).
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HOW = os.environ.get("AIRAG_FAKE_ANSWER", "ok")


def option(name: str) -> str:
    return sys.argv[sys.argv.index(name) + 1]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def reply(self, kind: str, data: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.reply("application/json", json.dumps({"data": [{"id": option("--alias")}]}).encode())

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        smoke = "Count from" in json.dumps(body["messages"])
        lines = [json.dumps({"choices": [{"delta": {"content": w}, "finish_reason": None}]}) for w in ("one ", "two ", "three")]
        if HOW == "garbage" and not smoke:
            lines[1] = lines[1][:20]
        if HOW != "broken" or smoke:
            lines += [json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}],
                                  "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}}), "[DONE]"]
        self.reply("text/event-stream", "".join(f"data: {x}\n\n" for x in lines).encode())


if __name__ == "__main__":
    if "--version" in sys.argv:
        print("fake")
    elif HOW == "exit":
        sys.exit("error: this model cannot be loaded")
    else:
        assert os.path.isfile(option("-m"))
        ThreadingHTTPServer((option("--host"), int(option("--port"))), Handler).serve_forever()
