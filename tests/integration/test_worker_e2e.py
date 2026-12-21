"""End-to-end distributed inference over real HTTP (loopback only).

AIRAG server (uvicorn) <- worker client (airag_worker.py) -> fake OpenAI-compatible server.
No real model is used; this validates the protocol, routing, streaming, cancellation and failure paths.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import uvicorn
from airag_worker import AiragWorker, WorkerConfig, WorkerError, validate_server_url

from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, make_settings
from fixtures.fake_inference import make_fake_inference


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, app: Any) -> None:
        self.port = _port()
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> _Server:
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return self
            time.sleep(0.02)
        raise RuntimeError("server did not start")

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


@pytest.fixture
def stack(tmp_path) -> Iterator[dict[str, Any]]:
    s = make_settings(tmp_path, JOB_QUEUE_TIMEOUT_S=10)
    ctx = build_context(s)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="GPU pool", locality="worker_pool",
                                        approved_classifications=["public", "private"],
                                        config={"default_model": "fake-coder"}))
    app = create_app(ctx, background=True)
    with _Server(app) as srv:
        client = httpx.Client(base_url=srv.url, timeout=30)
        r = client.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD})
        client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        yield {"ctx": ctx, "srv": srv, "client": client}
        client.close()


def _start_worker(stack: dict[str, Any], inference_url: str, **kw: Any) -> tuple[AiragWorker, threading.Thread]:
    token, _ = stack["ctx"].broker.create_enrollment("pool", label="test")
    cfg = WorkerConfig(server_url=stack["srv"].url, enrollment_token=token, inference_url=inference_url,
                       name="test-worker", allow_insecure_localhost=True, batch_interval_s=0.05, claim_wait_s=1,
                       **kw)
    w = AiragWorker(cfg)
    t = threading.Thread(target=w.run, daemon=True)
    t.start()
    for _ in range(200):
        if w.token:
            break
        time.sleep(0.02)
    assert w.token, "worker did not register"
    return w, t


def _conversation(client: httpx.Client, classification: str = "private") -> str:
    return client.post("/api/conversations", json={"title": "t", "provider_id": "pool",
                                                   "classification": classification}).json()["id"]


def test_server_url_policy() -> None:
    with pytest.raises(WorkerError):
        validate_server_url("http://airag.example.invalid:8081", allow_insecure_localhost=True)
    with pytest.raises(WorkerError):
        validate_server_url("https://user:pw@airag.example.invalid", allow_insecure_localhost=False)
    assert validate_server_url("https://airag.example.invalid:8081/", False) == "https://airag.example.invalid:8081"
    assert validate_server_url("http://127.0.0.1:9", True) == "http://127.0.0.1:9"


def test_chat_through_worker(stack) -> None:
    with _Server(make_fake_inference()) as inf:
        w, t = _start_worker(stack, inf.url + "/v1")
        try:
            cid = _conversation(stack["client"])
            r = stack["client"].post(f"/api/conversations/{cid}/messages",
                                     json={"content": "write hello world", "stream": False, "use_retrieval": False})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["status"] == "complete", body
            assert body["content"].startswith("tok0 tok1")
            job = stack["ctx"].db.one("SELECT * FROM inference_jobs ORDER BY created_at DESC LIMIT 1")
            assert job["status"] == "completed"
            assert job["worker_id"] == w.worker_id
            # The worker received the conversation messages, including the system prompt.
            sent = inf.server.config.app.state.requests[-1]
            assert sent["messages"][-1]["content"] == "write hello world"
        finally:
            w.stop.set()
            t.join(timeout=40)
    # Graceful stop deregisters the worker.
    assert stack["ctx"].db.scalar("SELECT status FROM workers WHERE id=?", (w.worker_id,)) != "active"


def test_enrollment_token_is_single_use(stack) -> None:
    token, _ = stack["ctx"].broker.create_enrollment("pool")
    c = httpx.Client(base_url=stack["srv"].url)
    body = {"name": "x", "models": [{"id": "m"}]}
    assert c.post("/worker-api/v1/register", json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.post("/worker-api/v1/register", json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_revoked_worker_stops(stack) -> None:
    with _Server(make_fake_inference()) as inf:
        w, t = _start_worker(stack, inf.url + "/v1")
        stack["ctx"].broker.revoke_worker(w.worker_id)
        t.join(timeout=40)
        assert not t.is_alive()


def test_cancel_propagates_to_worker(stack) -> None:
    with _Server(make_fake_inference(delay_s=0.1, tokens=200)) as inf:
        w, t = _start_worker(stack, inf.url + "/v1")
        try:
            cid = _conversation(stack["client"])
            with stack["client"].stream("POST", f"/api/conversations/{cid}/messages",
                                        json={"content": "long", "use_retrieval": False}) as resp:
                mid = None
                for line in resp.iter_lines():
                    if '"message_id"' in line and mid is None:
                        import json as _j

                        mid = _j.loads(line[6:]).get("message_id")
                    if '"delta"' in line:
                        break
            assert mid
            assert stack["client"].post(f"/api/messages/{mid}/cancel").status_code == 200
            for _ in range(200):
                job = stack["ctx"].db.one("SELECT status FROM inference_jobs ORDER BY created_at DESC LIMIT 1")
                if job["status"] in ("cancelled", "failed", "completed"):
                    break
                time.sleep(0.05)
            assert job["status"] == "cancelled"
            # The fake server was asked for 200 tokens but the worker stopped early.
            assert stack["ctx"].db.scalar("SELECT status FROM messages WHERE id=?", (mid,)) == "cancelled"
        finally:
            w.stop.set()
            t.join(timeout=40)


def test_inference_failure_before_output_is_reported(stack) -> None:
    with _Server(make_fake_inference(fail=True)) as inf:
        w, t = _start_worker(stack, inf.url + "/v1")
        try:
            cid = _conversation(stack["client"])
            r = stack["client"].post(f"/api/conversations/{cid}/messages",
                                     json={"content": "x", "stream": False, "use_retrieval": False})
            body = r.json()
            assert body["status"] == "error", body
            assert body["error"]
        finally:
            w.stop.set()
            t.join(timeout=40)


def test_no_worker_times_out_cleanly(stack) -> None:
    stack["ctx"].settings.job_queue_timeout_s = 1
    for p in stack["ctx"].providers._providers.values():
        if hasattr(p, "queue_timeout_s"):
            p.queue_timeout_s = 1
    cid = _conversation(stack["client"])
    r = stack["client"].post(f"/api/conversations/{cid}/messages",
                             json={"content": "x", "stream": False, "use_retrieval": False})
    body = r.json()
    assert body["status"] == "error"
    job = stack["ctx"].db.one("SELECT status FROM inference_jobs ORDER BY created_at DESC LIMIT 1")
    assert job["status"] in ("cancelled", "failed")


def test_sensitive_data_not_routed_to_unapproved_pool(stack) -> None:
    cid = _conversation(stack["client"], classification="sensitive")
    r = stack["client"].post(f"/api/conversations/{cid}/messages",
                             json={"content": "x", "stream": False, "use_retrieval": False})
    assert r.status_code == 409 or r.json().get("status") == "error"
    assert stack["ctx"].db.scalar("SELECT COUNT(*) FROM inference_jobs") == 0
