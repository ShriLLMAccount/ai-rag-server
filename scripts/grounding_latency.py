#!/usr/bin/env python3
"""How long does a reader wait for an answer? Compares application versions and answer modes with a real model server.

    python scripts/grounding_latency.py --llm-url http://127.0.0.1:18081/v1 --llm-model NAME [--embed-url URL] \\
        --system rc3=/path/to/rc3:rc3 --system strict=.:strict --system assisted=.:assisted --n 10 --json out.json

Every system is a separate process: the real application on a loopback port with the development documents indexed. Each
question goes to all systems one after the other, in changing order, so that a drift of the machine meets all of them.
Nothing is cached between them except what the model server itself keeps. Run it on an otherwise idle machine.

* first text: from sending the question to the first visible text (strict mode shows nothing before the check is done)
* complete: from sending the question to the end of the stream
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests/fixtures/grounding_eval/dev"
PASSWORD = "synthetic-evaluation-only"  # noqa: S105 - a throwaway account in a temporary database


def serve(tree: str, port: int, llm_url: str, llm_model: str, embed_url: str, tmp: Path) -> None:
    sys.path.insert(0, str(Path(tree).resolve() / "backend"))
    import uvicorn

    import airag
    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.providers.base import ProviderConfig

    if not Path(airag.__file__).is_relative_to(Path(tree).resolve()):
        raise SystemExit("the wrong application tree was imported")
    logging.disable(logging.WARNING)
    env = {"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR", "AIRAG_API_RATE_PER_MINUTE": "100000",
           "AIRAG_PROVIDERS_FILE": str(tmp / "providers.toml")}
    local = {"locality": "local", "approved_classifications": ["public", "private"]}
    (tmp / "providers.toml").write_text("" if not embed_url else f"""[[providers]]
id = "embed"
kind = "openai_compatible"
display_name = "embedding server"
locality = "local"
base_url = "{embed_url}"
approved_classifications = ["public", "private"]
[providers.config]
models = ["nomic"]
""")
    if embed_url:
        env |= {"AIRAG_RETRIEVAL__EMBEDDER": "openai_compatible", "AIRAG_RETRIEVAL__EMBEDDING_PROVIDER": "embed",
                "AIRAG_RETRIEVAL__EMBEDDING_MODEL": "nomic", "AIRAG_RETRIEVAL__EMBEDDING_DOC_PREFIX": "search_document: ",
                "AIRAG_RETRIEVAL__EMBEDDING_QUERY_PREFIX": "search_query: "}
    ctx = build_context(load_settings(env=env))
    ctx.auth.create_user("eval", PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="llm", kind="openai_compatible", display_name="llm", base_url=llm_url, **local,
                                        config={"models": [{"id": llm_model, "context_length": 4096}], "timeout_s": 900,
                                                "max_retries": 0}))
    uvicorn.run(create_app(ctx, background=False), host="127.0.0.1", port=port, log_level="error")


class System:
    def __init__(self, name: str, tree: str, mode: str, a: argparse.Namespace) -> None:
        self.name, self.mode, self.tmp = name, mode, Path(tempfile.mkdtemp(prefix="airag-latency-"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.proc = subprocess.Popen([sys.executable, "-W", "ignore", __file__, "--llm-url", a.llm_url, "--llm-model", a.llm_model,
                                      "--embed-url", a.embed_url, "--serve", f"{port}={tree}", "--tmp", str(self.tmp)])
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=900, trust_env=False)
        for _ in range(200):
            try:
                self.http.get("/healthz").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        token = self.http.post("/api/auth/login", json={"username": "eval", "password": PASSWORD}).json()["csrf_token"]
        self.http.headers["X-CSRF-Token"] = token
        self.projects = {}
        for kb in sorted(p.name for p in DATA.iterdir() if p.is_dir()):
            pid = self.http.post("/api/projects", json={"name": kb}).json()["id"]
            shutil.copytree(DATA / kb / "docs", self.tmp / "data" / "workspaces" / pid, dirs_exist_ok=True)
            r = self.http.post(f"/api/projects/{pid}/index").json()
            if r["errors"] or not r.get("indexed", 1):
                raise SystemExit(f"{name}: indexing failed")
            self.projects[kb] = pid

    def ask(self, q: dict[str, Any], max_tokens: int) -> dict[str, Any]:
        settings = {} if self.mode == "rc3" else {"grounding": self.mode}
        cid = self.http.post("/api/conversations", json={"project_id": self.projects[q["kb"]], "provider_id": "llm",
                                                         "settings": settings}).json()["id"]
        t0, first, status = time.monotonic(), None, ""
        with self.http.stream("POST", f"/api/conversations/{cid}/messages", json={
                "content": q["question"], "stream": True, "params": {"temperature": 0, "max_tokens": max_tokens, "seed": 7}}) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:])
                if ev.get("type") in ("delta", "snapshot") and ev.get("text") and first is None:
                    first = time.monotonic() - t0
                if ev.get("type") in ("end", "done", "error"):
                    status = ev.get("status") or ev["type"]
        total = time.monotonic() - t0
        m = self.http.get(f"/api/conversations/{cid}").json()["messages"][-1]
        return {"id": q["id"], "first_text_s": round(first if first is not None else total, 2), "complete_s": round(total, 2),
                "status": m["status"] or status, "prompt_tokens": m.get("tokens_in") or (m.get("usage") or {}).get("prompt_tokens"),
                "completion_tokens": m.get("tokens_out") or (m.get("usage") or {}).get("completion_tokens"),
                "chars": len(m["content"])}

    def close(self) -> None:
        self.http.close()
        self.proc.terminate()
        self.proc.wait(timeout=20)
        shutil.rmtree(self.tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm-url", required=True)
    ap.add_argument("--llm-model", required=True)
    ap.add_argument("--embed-url", default="", help="empty: the built-in hash vectors")
    ap.add_argument("--system", action="append", default=[], help="NAME=TREE:MODE, mode rc3, general, assisted or strict")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--json", default="")
    ap.add_argument("--serve", default="", help=argparse.SUPPRESS)
    ap.add_argument("--tmp", default="", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.serve:
        port, tree = a.serve.split("=", 1)
        serve(tree, int(port), a.llm_url, a.llm_model, a.embed_url, Path(a.tmp))
        return 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so that the servers below are stopped too
    rng = random.Random(20261222)  # noqa: S311 - sampling, not security
    qs = [q | {"kb": p.parent.name} for p in sorted(DATA.glob("*/questions.json")) for q in json.loads(p.read_text())["questions"]]
    qs = rng.sample(qs, min(a.n, len(qs)))
    systems: list[System] = []
    try:
        for spec in a.system:
            name, rest = spec.split("=", 1)
            tree, mode = rest.rsplit(":", 1)
            systems.append(System(name, tree, mode, a))
        rows: dict[str, list[dict[str, Any]]] = {s.name: [] for s in systems}
        for i, q in enumerate(qs):
            for s in systems[i % len(systems):] + systems[:i % len(systems)]:
                rows[s.name].append(s.ask(q, a.max_tokens))
                print(i + 1, s.name, rows[s.name][-1], flush=True)
    finally:
        for s in systems:
            s.close()
    out = {name: {k: {"median": round(statistics.median(r[k] for r in v), 2), "max": max(r[k] for r in v)}
                  for k in ("first_text_s", "complete_s")} | {"runs": v} for name, v in rows.items()}
    for name, v in out.items():
        print(name, {k: x for k, x in v.items() if k != "runs"})
    if a.json:
        Path(a.json).write_text(json.dumps({"questions": len(qs), "model": a.llm_model, "systems": out}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("NO_PROXY", "127.0.0.1")
    sys.exit(main())
