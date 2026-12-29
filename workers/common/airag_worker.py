#!/usr/bin/env python3
"""AIRAG inference worker client (standard library only).

Runs next to an OpenAI-compatible inference server (vLLM, llama.cpp
``llama-server``, Ollama, ...) on a machine you control or a notebook session
you started manually, and serves jobs from your AIRAG server's worker API.

Design rules (see docs/PROVIDER_COMPATIBILITY.md):

* The worker only makes **outbound** HTTPS requests to your AIRAG server. It
  opens no inbound ports, tunnels or proxies.
* It does **not** generate artificial activity to keep a notebook alive. When
  no job arrives for ``idle_exit_minutes`` it deregisters and exits, and it
  stops before ``max_session_hours`` so the platform's own session limit is
  respected, never extended.
* Tokens live only in memory and are never printed or logged.
* Job content is never logged; only job ids, sizes and timings.

Usage (environment variables or CLI flags)::

    AIRAG_SERVER_URL=https://airag.example.invalid:8081 \
    AIRAG_ENROLLMENT_TOKEN=... \
    python airag_worker.py --inference-url http://127.0.0.1:8000/v1 --model qwen2.5-coder-32b

The enrollment token is single-use and short-lived; create it in the AIRAG
admin UI (Providers -> Worker enrollment) or with ``airag worker-token create``.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import ipaddress
import json
import logging
import os
import signal
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

__version__ = "0.1.0rc8"
log = logging.getLogger("airag.worker")

MAX_CHUNK_BATCH_CHARS = 16_000


class WorkerError(Exception):
    pass


class LeaseLost(WorkerError):
    pass


@dataclass
class WorkerConfig:
    server_url: str
    enrollment_token: str
    inference_url: str = "http://127.0.0.1:8000/v1"
    models: list[str] = field(default_factory=list)
    name: str = "worker"
    inference_api_key: str = ""
    idle_exit_minutes: float = 20.0
    max_session_hours: float = 0.0  # 0 = no limit; set below the platform's session limit
    max_jobs: int = 0               # 0 = no limit; otherwise the worker exits after this many completed claims
    batch_interval_s: float = 0.3
    claim_wait_s: float = 25.0  # server-side long-poll; a stop request takes effect after at most this long
    request_timeout_s: float = 600.0
    ca_file: str | None = None
    allow_insecure_localhost: bool = False
    capabilities: dict[str, Any] = field(default_factory=dict)


def _is_local_host(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_server_url(url: str, allow_insecure_localhost: bool) -> str:
    p = urlparse(url)
    if p.username or p.password:
        raise WorkerError("credentials must not be embedded in the server URL")
    if p.scheme == "https" and p.hostname:
        return url.rstrip("/")
    if p.scheme == "http" and p.hostname and allow_insecure_localhost and _is_local_host(p.hostname):
        return url.rstrip("/")
    raise WorkerError("server URL must use https:// (plain http is only allowed for localhost testing)")


class _Http:
    def __init__(self, ca_file: str | None) -> None:
        self.ctx = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self.ctx),
            _NoRedirect(),
        )

    def request(self, method: str, url: str, *, body: Any = None, token: str | None = None,
                timeout: float = 60.0, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("User-Agent", f"airag-worker/{__version__}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            detail: Any
            try:
                detail = json.loads(exc.read() or b"null")
            except (ValueError, OSError):
                detail = None
            return exc.code, detail

    def stream(self, url: str, body: dict[str, Any], *, api_key: str, timeout: float) -> Iterator[bytes]:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "text/event-stream")
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")
        resp = self.opener.open(req, timeout=timeout)
        try:
            yield from resp
        finally:
            resp.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        raise WorkerError("redirects are not followed")


def parse_sse_line(line: bytes) -> dict[str, Any] | None | str:
    """Return a parsed chunk, the string "DONE", or None for non-data lines. Raises for data that cannot be read: a gap in
    an answer would not be visible to anybody."""
    s = line.decode("utf-8", "replace").strip()
    if not s.startswith("data:"):
        return None
    payload = s[5:].strip()
    if payload == "[DONE]":
        return "DONE"
    try:
        chunk = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise WorkerError("the inference server sent something that cannot be read") from exc
    if not isinstance(chunk, dict):
        raise WorkerError("the inference server sent something that cannot be read")
    if chunk.get("error"):
        err = chunk["error"]
        raise WorkerError(f"the inference server reported: {str(err.get('message') if isinstance(err, dict) else err)[:200]}")
    return chunk


class AiragWorker:
    def __init__(self, cfg: WorkerConfig, http: _Http | None = None) -> None:
        self.cfg = cfg
        self.server = validate_server_url(cfg.server_url, cfg.allow_insecure_localhost)
        self.http = http or _Http(cfg.ca_file)
        self.token: str | None = None
        self.worker_id: str | None = None
        self.heartbeat_interval = 30.0
        self.stop = threading.Event()
        self.started = time.monotonic()
        self.last_job = time.monotonic()
        self.jobs_done = 0
        self.jobs_claimed = 0  # claims handled (success or not): what ``max_jobs`` bounds
        self._hb_thread: threading.Thread | None = None

    # -- registration ---------------------------------------------------------------
    def _api(self, path: str) -> str:
        return f"{self.server}/worker-api/v1{path}"

    def discover_models(self) -> list[str]:
        try:
            status, data = self.http.request("GET", self.cfg.inference_url.rstrip("/") + "/models", timeout=15,
                                             headers={"Authorization": f"Bearer {self.cfg.inference_api_key}"}
                                             if self.cfg.inference_api_key else None)
        except (OSError, WorkerError) as exc:
            raise WorkerError(f"inference server not reachable: {exc}") from exc
        if status != 200 or not isinstance(data, dict):
            raise WorkerError(f"inference server /models returned HTTP {status}")
        return [str(m.get("id")) for m in data.get("data", []) if m.get("id")]

    def register(self) -> None:
        models = self.cfg.models or self.discover_models()
        if not models:
            raise WorkerError("no models configured or discovered")
        self.cfg.models = models
        status, data = self.http.request(
            "POST", self._api("/register"), token=self.cfg.enrollment_token,
            body={"name": self.cfg.name, "models": [{"id": m} for m in models],
                  "capabilities": {"client": f"airag-worker/{__version__}", **self.cfg.capabilities}})
        # The enrollment token is single-use: forget it whatever the outcome.
        self.cfg.enrollment_token = ""
        if status != 200 or not isinstance(data, dict):
            raise WorkerError(f"registration failed (HTTP {status}): {(data or {}).get('detail', '')}")
        self.token = data["token"]
        self.worker_id = data["worker_id"]
        self.heartbeat_interval = float(data.get("heartbeat_interval_s", 30))
        log.info("registered as %s serving %s", self.worker_id, ", ".join(models))

    def deregister(self) -> None:
        if not self.token:
            return
        with contextlib.suppress(Exception):
            self.http.request("POST", self._api("/deregister"), token=self.token, timeout=10)
        self.token = None

    # -- loop -------------------------------------------------------------------------
    def _heartbeat_loop(self) -> None:
        while not self.stop.wait(self.heartbeat_interval):
            try:
                status, _ = self.http.request("POST", self._api("/heartbeat"), token=self.token, timeout=15)
                if status == 401:
                    log.error("worker token rejected (revoked or expired); stopping")
                    self.stop.set()
            except (OSError, WorkerError) as exc:
                log.warning("heartbeat failed: %s", type(exc).__name__)

    def _should_exit(self) -> str | None:
        now = time.monotonic()
        if self.cfg.idle_exit_minutes and now - self.last_job > self.cfg.idle_exit_minutes * 60:
            return f"idle for {self.cfg.idle_exit_minutes:g} minutes"
        if self.cfg.max_session_hours and now - self.started > self.cfg.max_session_hours * 3600:
            return f"session time limit of {self.cfg.max_session_hours:g} h reached"
        if self.cfg.max_jobs and self.jobs_claimed >= self.cfg.max_jobs:
            return f"job limit of {self.cfg.max_jobs} reached"
        return None

    def run(self) -> int:
        self.register()
        self._hb_thread = threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True)
        self._hb_thread.start()
        backoff = 1.0
        try:
            while not self.stop.is_set():
                reason = self._should_exit()
                if reason:
                    log.info("stopping: %s", reason)
                    break
                try:
                    status, data = self.http.request("POST", self._api("/jobs/claim"), token=self.token,
                                                     body={"wait_s": self.cfg.claim_wait_s},
                                                     timeout=self.cfg.claim_wait_s + 15)
                except (OSError, WorkerError) as exc:
                    log.warning("claim failed: %s; retrying in %.0fs", type(exc).__name__, backoff)
                    self.stop.wait(backoff)
                    backoff = min(backoff * 2, 60)
                    continue
                backoff = 1.0
                if status == 204:
                    continue
                if status == 401:
                    log.error("worker token rejected; stopping")
                    break
                if status == 429:
                    self.stop.wait(5)
                    continue
                if status != 200 or not isinstance(data, dict) or "job" not in data:
                    log.warning("unexpected claim response HTTP %s", status)
                    self.stop.wait(5)
                    continue
                self.last_job = time.monotonic()
                self.jobs_claimed += 1
                self.process(data["job"])
                self.last_job = time.monotonic()
        finally:
            self.stop.set()
            self.deregister()
        return 0

    # -- job processing ------------------------------------------------------------------
    def _send(self, job: dict[str, Any], path: str, body: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(4):
            try:
                status, data = self.http.request("POST", self._api(f"/jobs/{job['id']}/{path}"), token=self.token,
                                                 body={"lease_id": job["lease_id"], **body}, timeout=30)
            except (OSError, WorkerError):
                time.sleep(0.5 * 2**attempt)
                continue
            if status == 409:
                raise LeaseLost(str((data or {}).get("detail", "lease lost")))
            if status == 429:
                time.sleep(1.0 * (attempt + 1))
                continue
            if status == 200 and isinstance(data, dict):
                return data
            raise WorkerError(f"server rejected {path} (HTTP {status})")
        raise WorkerError(f"could not deliver {path} after retries")

    def _inference_body(self, job: dict[str, Any]) -> dict[str, Any]:
        params = job.get("params") or {}
        body: dict[str, Any] = {"model": job.get("model") or self.cfg.models[0], "messages": job["messages"],
                                "stream": True, "stream_options": {"include_usage": True}}
        for k in ("max_tokens", "temperature", "top_p", "stop", "seed"):
            if params.get(k) is not None:
                body[k] = params[k]
        return body

    def process(self, job: dict[str, Any]) -> str:
        """Run one job. Returns the final status string."""
        t0 = time.monotonic()
        seq = 0
        pending: list[str] = []
        pending_chars = 0
        last_flush = time.monotonic()
        usage: dict[str, Any] | None = None
        finish = "stop"
        ended = started_output = False
        url = self.cfg.inference_url.rstrip("/") + "/chat/completions"

        def flush() -> bool:
            nonlocal seq, pending, pending_chars, last_flush, started_output
            if not pending:
                return False
            res = self._send(job, "events", {"seq": seq, "chunks": pending})
            seq += len(pending)
            started_output = True
            pending, pending_chars = [], 0
            last_flush = time.monotonic()
            return bool(res.get("cancel"))

        try:
            for line in self.http.stream(url, self._inference_body(job), api_key=self.cfg.inference_api_key,
                                         timeout=self.cfg.request_timeout_s):
                ev = parse_sse_line(line)
                if ev is None:
                    continue
                if ev == "DONE":
                    ended = True
                    break
                assert isinstance(ev, dict)
                if ev.get("usage"):
                    usage = {k: ev["usage"].get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
                for ch in ev.get("choices") or []:
                    text = (ch.get("delta") or {}).get("content") or ""
                    if text:
                        pending.append(text)
                        pending_chars += len(text)
                    if ch.get("finish_reason"):
                        finish, ended = str(ch["finish_reason"]), True
                if pending and (time.monotonic() - last_flush >= self.cfg.batch_interval_s
                                or pending_chars >= MAX_CHUNK_BATCH_CHARS):
                    if flush():
                        self._send(job, "fail", {"error": "cancelled", "retryable": False})
                        log.info("job %s cancelled by server", job["id"])
                        return "cancelled"
                if self.stop.is_set():
                    raise WorkerError("worker stopping")
            if not ended:
                raise WorkerError("the inference server broke off in the middle of its answer")
            res = self._send(job, "complete", {"seq": seq, "chunks": pending, "usage": usage,
                                               "finish_reason": finish[:32]})
            self.jobs_done += 1
            log.info("job %s finished in %.1fs (%s)", job["id"], time.monotonic() - t0, res.get("status"))
            return str(res.get("status", "completed"))
        except LeaseLost as exc:
            log.warning("job %s: lease lost (%s); abandoning", job["id"], exc)
            return "lease_lost"
        except Exception as exc:
            msg = f"{type(exc).__name__}: {str(exc)[:300]}"
            log.warning("job %s failed: %s", job["id"], type(exc).__name__)
            with contextlib.suppress(Exception):
                # Retry elsewhere only if nothing was streamed yet (never splice two models' output).
                self._send(job, "fail", {"error": msg, "retryable": not started_output})
            return "failed"


def _env_or_prompt(name: str, prompt: str) -> str:
    v = os.environ.get(name, "")
    if v:
        return v
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    raise SystemExit(f"{name} is not set")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AIRAG inference worker")
    ap.add_argument("--server-url", default=os.environ.get("AIRAG_SERVER_URL", ""))
    ap.add_argument("--inference-url", default=os.environ.get("AIRAG_INFERENCE_URL", "http://127.0.0.1:8000/v1"))
    ap.add_argument("--model", action="append", default=[], help="model id(s) to serve (default: discover)")
    ap.add_argument("--name", default=os.environ.get("AIRAG_WORKER_NAME", "worker"))
    ap.add_argument("--idle-exit-minutes", type=float, default=float(os.environ.get("AIRAG_IDLE_EXIT_MINUTES", 20)))
    ap.add_argument("--max-session-hours", type=float, default=float(os.environ.get("AIRAG_MAX_SESSION_HOURS", 0)))
    ap.add_argument("--max-jobs", type=int, default=int(os.environ.get("AIRAG_MAX_JOBS", 0)),
                    help="stop after this many jobs (0 = no limit): a bounded run")
    ap.add_argument("--ca-file", default=os.environ.get("AIRAG_CA_FILE") or None)
    ap.add_argument("--allow-insecure-localhost", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if not args.server_url:
        raise SystemExit("--server-url or AIRAG_SERVER_URL is required")
    cfg = WorkerConfig(
        server_url=args.server_url,
        enrollment_token=_env_or_prompt("AIRAG_ENROLLMENT_TOKEN", "Enrollment token: "),
        inference_url=args.inference_url,
        models=args.model,
        name=args.name,
        inference_api_key=os.environ.get("AIRAG_INFERENCE_API_KEY", ""),
        idle_exit_minutes=args.idle_exit_minutes,
        max_session_hours=args.max_session_hours,
        max_jobs=args.max_jobs,
        ca_file=args.ca_file,
        allow_insecure_localhost=args.allow_insecure_localhost,
    )
    os.environ.pop("AIRAG_ENROLLMENT_TOKEN", None)
    worker = AiragWorker(cfg)

    def _sig(*_: Any) -> None:
        log.info("signal received; finishing current job then stopping")
        worker.stop.set()

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    return worker.run()


if __name__ == "__main__":
    sys.exit(main())
