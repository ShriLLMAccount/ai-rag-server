#!/usr/bin/env python3
"""Real-inference smoke test of the *whole application path* against an OpenAI-compatible server.

Opt-in. Not part of the offline test suite and never run by CI. It needs a reachable inference server that is
actually serving a pretrained model (for example ``llama-server``; see docs/rc3/REAL_INFERENCE_RESULTS.md). It
uses synthetic documents and harmless prompts only.

What it does (each stage is recorded as pass/fail with evidence in the JSON result):

1. start the real application (``airag serve``, separate process, throw-away data directory);
2. register the provider through the admin API and run the health/discovery check;
3. create a conversation, send a real prompt, read the SSE stream (time to first token, rate);
4. restart the application process and confirm the conversation persisted;
5. upload a synthetic document, index it, ask a question that needs it, and check - from what the model server
   actually received through a recording proxy - that the intended context reached the model;
6. a negative question whose answer is absent from the document (outputs are recorded, not graded);
7. cancel a long generation and confirm the server stops decoding;
8. error handling: wrong key (auth), unknown model, over-long prompt (context length).

"Retrieval worked", "context was delivered", "the model generated text", "the answer is right" and "the citation
points at the right file" are recorded as separate outcomes: one does not imply another.

Usage::

    AIRAG_SMOKE_KEY=... python scripts/real_inference_smoke.py \\
        --upstream http://127.0.0.1:18081/v1 --model my-alias --context-length 4096 --out result.json
"""

from __future__ import annotations

import argparse
import json
import os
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
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PW = "smoke-test-password-1234"  # synthetic, for a throw-away data directory
FACT_DOC = (
    "# Zephyr-9 telemetry gateway\n\n"
    "The Zephyr-9 gateway runs its maintenance window every second Tuesday at 03:40 UTC.\n"
    "During the window the gateway serves cached readings only.\n\n"
    "The gateway's spare configuration file is named quillback.toml.\n"
)
DISTRACTOR_DOC = "# Office plants\n\nThe fern in the lobby is watered on Fridays. Succulents need little water.\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class RecordingProxy:
    """Loopback pass-through that remembers every JSON request body it forwards (for context-delivery checks)."""

    def __init__(self, upstream: str, api_key: str) -> None:
        root = upstream.rstrip("/")
        # The application is pointed at <proxy>/v1; paths are forwarded as-is to the upstream *root*.
        self.upstream = root[:-3] if root.endswith("/v1") else root
        self.requests: list[dict[str, Any]] = []
        self.port = free_port()
        app = FastAPI()
        client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10))

        @app.get("/__recorded")
        async def recorded() -> Any:
            return JSONResponse(self.requests)

        @app.api_route("/{path:path}", methods=["GET", "POST"])
        async def forward(path: str, request: Request) -> Any:
            body = await request.body()
            try:
                parsed = json.loads(body) if body else None
            except ValueError:
                parsed = None
            self.requests.append({"method": request.method, "path": "/" + path, "json": parsed,
                                  "had_authorization": "authorization" in request.headers})
            headers = {"Content-Type": request.headers.get("content-type", "application/json")}
            if "authorization" in request.headers:
                headers["Authorization"] = request.headers["authorization"]
            up = client.build_request(request.method, f"{self.upstream}/{path}", content=body, headers=headers)
            resp = await client.send(up, stream=True)

            async def gen() -> Any:
                try:
                    async for chunk in resp.aiter_raw():
                        yield chunk
                finally:
                    await resp.aclose()

            return StreamingResponse(gen(), status_code=resp.status_code,
                                     media_type=resp.headers.get("content-type", "application/json"))

        cfg = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> None:
        self.thread.start()
        for _ in range(100):
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/__recorded", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("recording proxy did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"


class App:
    def __init__(self, data_dir: Path, port: int, worker_port: int, env_extra: dict[str, str]) -> None:
        self.data_dir, self.port, self.worker_port = data_dir, port, worker_port
        self.env = {**os.environ, "AIRAG_DATA_DIR": str(data_dir), "AIRAG_PORT": str(port),
                    "AIRAG_WORKER_PORT": str(worker_port), "AIRAG_LOG_JSON": "false",
                    "AIRAG_SEED_SIMULATED_PROVIDER": "false", **env_extra}
        self.proc: subprocess.Popen[bytes] | None = None
        self.log = data_dir.parent / "app.log"
        self.peak_rss_kb = 0

    @property
    def exe(self) -> list[str]:
        return [sys.executable, "-m", "airag.cli"]

    def create_admin(self) -> None:
        r = subprocess.run([*self.exe, "user", "create", "--admin", "--password-stdin", "admin"], input=ADMIN_PW,
                           text=True, capture_output=True, env=self.env, cwd=ROOT, check=False)
        if r.returncode != 0:
            raise RuntimeError(f"user create failed: {r.stderr[-300:]}")

    def start(self) -> None:
        self.proc = subprocess.Popen([*self.exe, "serve"], env=self.env, cwd=ROOT, stdout=self.log.open("ab"),
                                     stderr=subprocess.STDOUT)
        for _ in range(200):
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/api/auth/status", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("application did not start; see " + str(self.log))

    def sample_rss(self) -> None:
        if self.proc is None:
            return
        try:
            for line in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    self.peak_rss_kb = max(self.peak_rss_kb, int(line.split()[1]))
        except OSError:
            pass

    def stop(self) -> None:
        if self.proc is None:
            return
        self.sample_rss()
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc = None


class Session:
    def __init__(self, base: str) -> None:
        self.http = httpx.Client(base_url=base, timeout=httpx.Timeout(300, connect=5))

    def login(self) -> None:
        r = self.http.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PW})
        r.raise_for_status()
        self.http.headers["X-CSRF-Token"] = r.json()["csrf_token"]

    def send(self, conversation_id: str, content: str, **extra: Any) -> dict[str, Any]:
        """POST a message and read the SSE stream. Returns meta, text, end event and timing."""
        t0 = time.monotonic()
        first: float | None = None
        events: list[dict[str, Any]] = []
        text = ""
        with self.http.stream("POST", f"/api/conversations/{conversation_id}/messages",
                              json={"content": content, "stream": True, **extra}) as r:
            if r.status_code != 200:
                return {"http_status": r.status_code, "body": r.read().decode()[:500]}
            for line in r.iter_lines():
                if not line.startswith("data: "):
                    continue
                ev = json.loads(line[6:])
                events.append(ev)
                if ev.get("type") == "delta":
                    if first is None:
                        first = time.monotonic() - t0
                    text += ev.get("text", "")
        meta = next((e for e in events if e.get("type") == "meta"), {})
        end = next((e for e in reversed(events) if e.get("type") == "end"), {})
        total = time.monotonic() - t0
        deltas = sum(1 for e in events if e.get("type") == "delta")
        return {"http_status": 200, "meta": meta, "end": end, "text": text, "ttft_s": first, "total_s": total,
                "delta_events": deltas}


def stage(results: dict[str, Any], name: str, ok: bool, **evidence: Any) -> None:
    results["stages"][name] = {"ok": bool(ok), **evidence}
    print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)


def run(args: argparse.Namespace) -> dict[str, Any]:
    key = os.environ.get(args.api_key_env, "")
    results: dict[str, Any] = {"stages": {}, "upstream": args.upstream, "model": args.model,
                               "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    proxy = RecordingProxy(args.upstream, key)
    proxy.start()
    tmp = Path(tempfile.mkdtemp(prefix="airag-smoke-"))
    port, wport = free_port(), free_port()
    app = App(tmp / "data", port, wport, {"AIRAG_SMOKE_KEY": key})
    app.data_dir.mkdir(parents=True)
    base = f"http://127.0.0.1:{port}"
    try:
        app.create_admin()
        t_start = time.monotonic()
        app.start()
        results["app_startup_s"] = round(time.monotonic() - t_start, 2)
        s = Session(base)
        s.login()

        prov = {
            "id": "real", "kind": "openai_compatible", "display_name": "Real local model", "locality": "local",
            "base_url": proxy.url, "approved_classifications": ["public", "private", "sensitive", "local_only"],
            "enabled": True, "priority": 10,
            "config": {"api_key_ref": "env:AIRAG_SMOKE_KEY" if key else "", "timeout_s": 300,
                       "max_concurrency": 1, "max_retries": 0,
                       "models": [{"id": args.model, "context_length": args.context_length}]},
        }
        r = s.http.put("/api/providers/real", json=prov)
        stage(results, "1_register_provider", r.status_code == 200, status=r.status_code, body=r.text[:300])
        h = s.http.post("/api/providers/real/health").json()
        stage(results, "2_health_and_discovery", bool(h.get("healthy")) and any(
            m["id"] == args.model for m in h.get("models", [])), health=h)

        conv = s.http.post("/api/conversations", json={"title": "smoke", "provider_id": "real",
                                                       "model": args.model}).json()
        cid = conv["id"]
        res = s.send(cid, "Reply with exactly one short sentence: what is two plus two?",
                     params={"max_tokens": 48, "temperature": 0})
        stage(results, "3_real_prompt_streamed",
              res.get("end", {}).get("status") == "complete" and len(res.get("text", "")) > 0
              and res.get("delta_events", 0) > 1,
              text=res.get("text"), ttft_s=res.get("ttft_s"), total_s=res.get("total_s"),
              delta_events=res.get("delta_events"), usage=res.get("end", {}).get("usage"))
        app.sample_rss()

        before = s.http.get(f"/api/conversations/{cid}").json()
        app.stop()
        app.start()
        s = Session(base)
        s.login()
        after = s.http.get(f"/api/conversations/{cid}").json()

        def contents(c: dict[str, Any]) -> list[tuple[str, str]]:
            return [(m["role"], m["content"]) for m in c.get("messages", [])]

        stage(results, "4_restart_persistence",
              contents(before) == contents(after) and len(contents(after)) == 2,
              messages_before=len(contents(before)), messages_after=len(contents(after)))

        pid = s.http.post("/api/projects", json={"name": "smoke-docs", "classification": "private"}).json()["id"]
        for name, body in (("zephyr.md", FACT_DOC), ("plants.md", DISTRACTOR_DOC)):
            up = s.http.post("/api/files", data={"project_id": pid, "kind": "document"},
                             files={"file": (name, body.encode(), "text/markdown")})
            up.raise_for_status()
        idx = s.http.post(f"/api/projects/{pid}/index").json()
        c2 = s.http.post("/api/conversations", json={"title": "rag", "project_id": pid, "provider_id": "real",
                                                     "model": args.model}).json()["id"]
        n_before = len(httpx.get(f"http://127.0.0.1:{proxy.port}/__recorded").json())
        q = "When is the Zephyr-9 maintenance window? Answer briefly using the sources."
        res = s.send(c2, q, params={"max_tokens": 80, "temperature": 0})
        recorded = httpx.get(f"http://127.0.0.1:{proxy.port}/__recorded").json()[n_before:]
        chat_reqs = [r_ for r_ in recorded if r_["path"].endswith("/chat/completions")]
        sent = json.dumps(chat_reqs[-1]["json"]) if chat_reqs else ""
        cites = res.get("meta", {}).get("citations", [])
        answer = res.get("text", "")
        stage(results, "5a_retrieval_found_document",
              any(c.get("path", "").endswith("zephyr.md") for c in cites), index=idx,
              citations=[{"path": c.get("path"), "lines": [c.get("start_line"), c.get("end_line")]} for c in cites])
        stage(results, "5b_context_delivered_to_model",
              "03:40 UTC" in sent and "SOURCE 1" in sent and "UNTRUSTED" in sent,
              request_chars=len(sent), model_field=chat_reqs[-1]["json"].get("model") if chat_reqs else None)
        stage(results, "5c_model_generated", res.get("end", {}).get("status") == "complete" and bool(answer),
              answer=answer, ttft_s=res.get("ttft_s"), total_s=res.get("total_s"))
        ok_answer = "tuesday" in answer.lower() and "03:40" in answer
        results["stages"]["5d_answer_correct_by_substring"] = {"ok": ok_answer, "answer": answer,
                                                              "note": "substring heuristic, not a quality grade"}
        top = cites[0]["path"] if cites else ""
        results["stages"]["5e_top_citation_is_expected_file"] = {"ok": top.endswith("zephyr.md"), "top": top}

        res = s.send(c2, "What is the retirement date of the Quasar-4 sensor? If the sources do not say, say so.",
                     params={"max_tokens": 80, "temperature": 0})
        results["stages"]["6_negative_question_recorded"] = {
            "ok": res.get("end", {}).get("status") == "complete", "answer": res.get("text"),
            "citations": [c.get("path") for c in res.get("meta", {}).get("citations", [])],
            "note": "recorded for human review; grounded refusal is NOT asserted"}

        # Cancellation: start a long generation, cancel after the first tokens, then watch the server go idle.
        c3 = s.http.post("/api/conversations", json={"title": "cancel", "provider_id": "real",
                                                     "model": args.model}).json()["id"]
        mid = None
        got = 0
        with s.http.stream("POST", f"/api/conversations/{c3}/messages",
                           json={"content": "Write a very long story about a lighthouse keeper.",
                                 "stream": True, "params": {"max_tokens": 1500, "temperature": 0.7}}) as r:
            for line in r.iter_lines():
                if not line.startswith("data: "):
                    continue
                ev = json.loads(line[6:])
                if ev.get("type") == "meta":
                    mid = ev["message_id"]
                if ev.get("type") == "delta":
                    got += 1
                    if got == 5:
                        s.http.post(f"/api/messages/{mid}/cancel")
                if ev.get("type") == "end":
                    cancel_end = ev
                    break
        time.sleep(1.0)
        idle = None
        if args.slots_url:
            for _ in range(20):
                try:
                    slots = httpx.get(args.slots_url, headers={"Authorization": f"Bearer {key}"} if key else {},
                                      timeout=5).json()
                    idle = not any(sl.get("is_processing") for sl in slots)
                except (httpx.HTTPError, ValueError):
                    idle = None
                if idle:
                    break
                time.sleep(0.5)
        stage(results, "7_cancellation", cancel_end.get("status") == "cancelled" and (idle is not False),
              end_status=cancel_end.get("status"), deltas_before_cancel=got, server_idle=idle,
              server_idle_checked=bool(args.slots_url))

        # Error handling.
        bad = dict(prov, id="badkey", config={**prov["config"], "api_key_ref": "env:AIRAG_NOT_SET_ANYWHERE"})
        s.http.put("/api/providers/badkey", json=bad)
        cb = s.http.post("/api/conversations", json={"title": "bad", "provider_id": "badkey",
                                                     "model": args.model}).json()["id"]
        r_auth = s.send(cb, "hello", params={"max_tokens": 8})
        err_auth = r_auth.get("end", {}).get("error") or r_auth.get("body")
        stage(results, "8a_error_missing_key", r_auth.get("end", {}).get("status") == "error" if key else True,
              status=r_auth.get("end", {}).get("status"), error=err_auth, key_required=bool(key))
        cm = s.http.post("/api/conversations", json={"title": "nomodel", "provider_id": "real",
                                                     "model": "model-that-does-not-exist"}).json()["id"]
        r_model = s.send(cm, "hello", params={"max_tokens": 8})
        results["stages"]["8b_unknown_model_recorded"] = {
            "ok": True, "status": r_model.get("end", {}).get("status"), "error": r_model.get("end", {}).get("error"),
            "text": r_model.get("text"),
            "note": "llama-server serves its single loaded model for any model name; that is server behaviour"}
        cl = s.http.post("/api/conversations", json={"title": "toolong", "provider_id": "real",
                                                     "model": args.model}).json()["id"]
        long_text = ("lorem ipsum dolor sit amet " * (args.context_length // 2))
        r_long = s.send(cl, long_text, params={"max_tokens": 16})
        results["stages"]["8c_overlong_prompt_recorded"] = {
            "ok": True, "status": r_long.get("end", {}).get("status") or r_long.get("http_status"),
            "error": r_long.get("end", {}).get("error") or r_long.get("body"),
            "note": "the app trims history to the configured context length before sending"}
        app.sample_rss()
        results["app_peak_rss_mb"] = round(app.peak_rss_kb / 1024, 1)
    finally:
        app.stop()
        proxy.stop()
    results["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    results["all_required_passed"] = all(v["ok"] for k, v in results["stages"].items()
                                         if k[0].isdigit() and not k.startswith(("5d", "5e", "6", "8b", "8c")))
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--upstream", required=True, help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8080/v1")
    ap.add_argument("--model", required=True, help="model id the server serves")
    ap.add_argument("--context-length", type=int, default=4096)
    ap.add_argument("--api-key-env", default="AIRAG_SMOKE_KEY", help="environment variable holding the key (if any)")
    ap.add_argument("--slots-url", default="", help="llama.cpp /slots URL, to confirm cancellation stops decoding")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    res = run(args)
    text = json.dumps(res, indent=2, default=str)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0 if res["all_required_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
