#!/usr/bin/env python3
"""Ask the grounding evaluation questions through the real application and record raw results (one JSON line each).

    python scripts/grounding_run.py --split dev --mode strict --llm-url http://127.0.0.1:18081/v1 --llm-model smollm2 \\
        --embed-url http://127.0.0.1:18082/v1 --embed-model nomic --out raw.jsonl
    python scripts/grounding_run.py --tree /path/to/rc3 --mode rc3 ...          # the same questions through RC3

The application of ``--tree`` runs in this process with a temporary data directory; documents are indexed by it, and
every request goes through its HTTP API. A recording proxy sits between it and the model server. It stores model
responses by request hash (``--cache``): repeating a run with unchanged prompts replays them, so changes to the code
*after* the model call can be compared on identical model output. Replays keep the timings of the original call and are
marked ``cached``. Nothing is graded here; see ``scripts/grounding_grade.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "fixtures" / "grounding_eval"
PASSWORD = "correct-horse-battery-staple"  # noqa: S105 - synthetic account in a temporary database


class Proxy:
    """Forwards to an OpenAI-compatible server; records and caches ``/chat/completions``."""

    def __init__(self, upstream: str, cache: Path | None, model_tag: str) -> None:
        self.upstream, self.cache, self.tag = upstream.rstrip("/"), cache, model_tag
        self.calls: list[dict[str, Any]] = []
        self.vectors: sqlite3.Connection | None = None
        self.lock = threading.Lock()
        self.client = httpx.Client(timeout=900, trust_env=False)
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a: Any) -> None: ...

            def _reply(self, status: int, body: bytes, ctype: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                r = outer.client.get(outer.upstream + self.path.removeprefix("/v1"))
                self._reply(r.status_code, r.content, r.headers.get("content-type", "application/json"))

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path.endswith("/embeddings"):
                    self._reply(200, outer.embed(json.loads(raw)), "application/json")
                    return
                rec = outer.complete(self.path.removeprefix("/v1"), raw)
                self._reply(rec["status"], rec["body"].encode(), rec["ctype"])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def embed(self, req: dict[str, Any]) -> bytes:
        """Embeddings are cached per text: re-indexing with other settings only computes what is new."""
        texts = [req["input"]] if isinstance(req["input"], str) else list(req["input"])
        keys = [hashlib.sha256(f"{self.tag}\0{req['model']}\0{t}".encode()).hexdigest() for t in texts]
        with self.lock:
            if self.vectors is None:
                assert self.cache is not None
                self.cache.mkdir(parents=True, exist_ok=True)
                self.vectors = sqlite3.connect(self.cache / "embeddings.sqlite", check_same_thread=False, timeout=60)
                self.vectors.execute("CREATE TABLE IF NOT EXISTS v(k TEXT PRIMARY KEY, e TEXT)")
            db = self.vectors
            new = [i for i, k in enumerate(keys) if not db.execute("SELECT 1 FROM v WHERE k = ?", (k,)).fetchone()]
            for i in range(0, len(new), 16):
                part = new[i:i + 16]
                r = self.client.post(f"{self.upstream}/embeddings", json={**req, "input": [texts[j] for j in part]})
                r.raise_for_status()
                for d in r.json()["data"]:
                    db.execute("INSERT OR REPLACE INTO v VALUES (?, ?)", (keys[part[d["index"]]], json.dumps(d["embedding"])))
                db.commit()
            vecs = [json.loads(db.execute("SELECT e FROM v WHERE k = ?", (k,)).fetchone()[0]) for k in keys]
        return json.dumps({"object": "list", "model": req["model"],
                           "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)],
                           "usage": {"prompt_tokens": 0, "total_tokens": 0}}).encode()

    def complete(self, path: str, raw: bytes) -> dict[str, Any]:
        req = json.loads(raw)
        key = hashlib.sha256((self.tag + path).encode() + json.dumps(req, sort_keys=True).encode()).hexdigest()
        f = self.cache / f"{key}.json" if self.cache else None
        if f and f.exists():
            rec = {**json.loads(f.read_text()), "cached": True}
        else:
            t0, first, parts = time.monotonic(), None, []
            with self.client.stream("POST", self.upstream + path, content=raw,
                                    headers={"Content-Type": "application/json"}) as r:
                for line in r.iter_lines():
                    if first is None and '"content":"' in line.replace(" ", "") and '"content":""' not in line:
                        first = time.monotonic() - t0
                    parts.append(line)
                rec = {"status": r.status_code, "ctype": r.headers.get("content-type", ""), "cached": False,
                       "body": "\n".join(parts), "ttft_s": first, "total_s": time.monotonic() - t0}
            if f and rec["status"] == 200:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(rec))
        text, usage, timings = [], {}, {}
        for line in rec["body"].splitlines():
            if line.startswith("data: {"):
                ev = json.loads(line[6:])
                usage = ev.get("usage") or usage
                timings = ev.get("timings") or timings
                for c in ev.get("choices", []):
                    text.append((c.get("delta") or {}).get("content") or "")
        self.calls.append({"messages": req["messages"], "structured": "response_format" in req, "text": "".join(text),
                           "status": rec["status"], "cached": rec["cached"], "ttft_s": rec["ttft_s"],
                           "total_s": rec["total_s"], "usage": usage,
                           "timings": {k: timings.get(k) for k in ("prompt_n", "predicted_n") if k in timings}})
        return rec


def sources_in_prompt(messages: list[dict[str, Any]]) -> dict[str, str]:
    """``n`` -> source text exactly as the model saw it."""
    text = "\n".join(m["content"] if isinstance(m["content"], str) else
                     "\n".join(p.get("text", "") for p in m["content"]) for m in messages)
    found = {n: body for n, body in re.findall(r'^<source number="(\d+)"[^\n]*>\n(.*?)\n</source>', text, re.DOTALL | re.MULTILINE)}
    return found or {n: body for n, body in re.findall(r"<<<SOURCE (\d+)\n(.*?)\nEND SOURCE \1>>>", text, re.DOTALL)}


def questions(split: str) -> list[dict[str, Any]]:
    out = []
    for f in sorted((DATA / split).glob("*/questions.json")):
        out += [{**q, "kb": f.parent.name} for q in json.loads(f.read_text(encoding="utf-8"))["questions"]]
    return out


def subset(qs: list[dict[str, Any]], n: int, seed: int = 20261221) -> list[dict[str, Any]]:
    """A fixed random subset, stratified by knowledge base and answerability (documented in the methodology)."""
    if n <= 0 or n >= len(qs):
        return qs
    rng = random.Random(seed)  # noqa: S311 - sampling, not security
    strata: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for q in qs:
        strata.setdefault((q["kb"], q["answerability"]), []).append(q)
    exact = {k: len(v) * n / len(qs) for k, v in strata.items()}
    take = {k: int(x) for k, x in exact.items()}
    for k in sorted(exact, key=lambda k: (take[k] - exact[k], k))[: n - sum(take.values())]:
        take[k] += 1
    chosen = {q["id"] for k, v in sorted(strata.items()) for q in rng.sample(v, take[k])}
    return [q for q in qs if q["id"] in chosen]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=str(ROOT))
    ap.add_argument("--split", choices=["dev", "dev2", "heldout"], default="dev")
    ap.add_argument("--mode", choices=["rc3", "general", "assisted", "strict"], required=True)
    ap.add_argument("--llm-url", required=True)
    ap.add_argument("--llm-model", required=True)
    ap.add_argument("--llm-tag", default="", help="names the exact model file in the cache key (e.g. its sha256)")
    ap.add_argument("--llm-context", type=int, default=4096)
    ap.add_argument("--generation", default="{}", help="JSON merged into the model's request settings")
    ap.add_argument("--embed-url", default="", help="empty: the built-in lexical hash embedder")
    ap.add_argument("--embed-model", default="nomic")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--subset", type=int, default=0)
    ap.add_argument("--only", default="", help="comma-separated question ids")
    ap.add_argument("--env", action="append", default=[], help="extra AIRAG_* setting, NAME=value")
    ap.add_argument("--cache", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    sys.path.insert(0, str(Path(a.tree) / "backend"))
    from fastapi.testclient import TestClient

    import airag
    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.providers.base import ProviderConfig

    assert Path(airag.__file__).is_relative_to(Path(a.tree).resolve()), "the wrong application tree was imported"
    logging.disable(logging.WARNING)
    proxy = Proxy(a.llm_url, Path(a.cache) if a.cache else None, a.llm_tag or a.llm_model)
    tmp = Path(tempfile.mkdtemp(prefix="airag-ground-"))
    providers = tmp / "providers.toml"
    embed_url = Proxy(a.embed_url, Path(a.cache), "embed").url if a.embed_url and a.cache else a.embed_url
    embed = "" if not a.embed_url else f"""
[[providers]]
id = "embed"
kind = "openai_compatible"
display_name = "embedding server"
locality = "local"
base_url = "{embed_url}"
approved_classifications = ["public", "private"]
[providers.config]
models = ["{a.embed_model}"]
"""
    providers.write_text(embed)
    env = {"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "ERROR",
           "AIRAG_API_RATE_PER_MINUTE": "100000", "AIRAG_PROVIDERS_FILE": str(providers)}
    if embed:
        env |= {"AIRAG_RETRIEVAL__EMBEDDER": "openai_compatible", "AIRAG_RETRIEVAL__EMBEDDING_PROVIDER": "embed",
                "AIRAG_RETRIEVAL__EMBEDDING_MODEL": a.embed_model,
                "AIRAG_RETRIEVAL__EMBEDDING_DOC_PREFIX": "search_document: ",
                "AIRAG_RETRIEVAL__EMBEDDING_QUERY_PREFIX": "search_query: "}
    env |= dict(e.split("=", 1) for e in a.env)
    ctx = build_context(load_settings(env=env))
    ctx.auth.create_user("eval", PASSWORD, is_admin=True)
    model = {"id": a.llm_model, "context_length": a.llm_context}
    if json.loads(a.generation):
        model["generation"] = json.loads(a.generation)
    ctx.providers.upsert(ProviderConfig(id="llm", kind="openai_compatible", display_name="llm", locality="local",
                                        base_url=proxy.url, approved_classifications=["public", "private"],
                                        config={"models": [model], "timeout_s": 900, "max_retries": 0}))
    qs = subset(questions(a.split), a.subset)
    if a.only:
        qs = [q for q in qs if q["id"] in a.only.split(",")]
    out = Path(a.out)
    t_run = time.monotonic()
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c, out.open("w") as fh:
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login",
                                           json={"username": "eval", "password": PASSWORD}).json()["csrf_token"]
        projects: dict[str, str] = {}
        # Always all of them: keyword ranking weighs words by how rare they are in the whole database.
        for kb in dict.fromkeys(q["kb"] for q in questions(a.split)):
            pid = c.post("/api/projects", json={"name": kb}).json()["id"]
            shutil.copytree(DATA / a.split / kb / "docs", ctx.settings.workspaces_dir / pid, dirs_exist_ok=True)
            r = c.post(f"/api/projects/{pid}/index")
            assert r.status_code == 200 and not r.json()["errors"], r.text
            projects[kb] = pid
        for i, q in enumerate(qs, 1):
            settings = {} if a.mode == "rc3" else {"grounding": a.mode}
            cid = c.post("/api/conversations", json={"project_id": projects[q["kb"]], "provider_id": "llm",
                                                     "settings": settings}).json()["id"]
            n0, t0 = len(proxy.calls), time.monotonic()
            body: dict[str, Any] = {"content": q["question"], "stream": False,
                                    "params": {"temperature": 0, "max_tokens": a.max_tokens, "seed": 7}}
            if a.mode == "general":
                body["use_retrieval"] = False
            r = c.post(f"/api/conversations/{cid}/messages", json=body)
            wall = time.monotonic() - t0
            assert r.status_code == 200, r.text
            m = c.get(f"/api/conversations/{cid}").json()["messages"][-1]
            calls = proxy.calls[n0:]
            src: dict[str, str] = {}
            for call in calls:
                src = src or sources_in_prompt(call["messages"])
            fh.write(json.dumps({
                "id": q["id"], "label": a.label or a.mode, "mode": a.mode, "model": a.llm_model, "answer": m["content"],
                "status": m["status"], "error": m["error"], "citations": m["citations"],
                "grounding": m.get("grounding"), "sources_text": src,
                "finish_reason": (m.get("routing") or {}).get("finish_reason"),
                "retrieval": (m.get("routing") or {}).get("retrieval"),
                "calls": [{k: v for k, v in call.items() if k != "messages"} for call in calls],
                "app_s": round(wall - sum(x["total_s"] for x in calls if not x["cached"]), 4),
            }) + "\n")
            fh.flush()
            if i % 20 == 0 or i == len(qs):
                print(f"{i}/{len(qs)} {time.monotonic() - t_run:.0f}s", flush=True)
    proxy.server.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("NO_PROXY", "127.0.0.1")
    sys.exit(main())
