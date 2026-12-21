"""Sandbox broker HTTP API and the application's broker client, with a fake Docker backend.

These tests exercise the real FastAPI broker app and the real ``BrokerSandbox`` HTTP client; only
the Docker Engine is replaced. (A previous version of the broker rejected every request because
FastAPI could not resolve its ``Request`` annotation — these tests guard against that class of bug.)
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from airag.sandbox.backends import BrokerSandbox
from airag.sandbox.broker import create_broker_app
from conftest import make_settings

TOKEN = "t" * 48
EXEC_ID = "x_" + "a" * 32
PROJ_ID = "p_" + "b" * 32


class FakeEngine:
    async def ping(self) -> bool:
        return True

    async def image_exists(self, image: str) -> bool:
        return image == "airag-sandbox:latest"


class FakeDocker:
    def __init__(self) -> None:
        self.engine = FakeEngine()
        self.specs: list[Any] = []
        self.killed: list[str] = []

    async def run(self, spec: Any) -> AsyncIterator[dict[str, Any]]:
        self.specs.append(spec)
        yield {"type": "started", "container": "fake"}
        yield {"type": "output", "stream": "stdout", "data": "ran " + " ".join(spec.argv) + "\n"}
        yield {"type": "exit", "status": "completed", "exit_code": 0}

    async def kill(self, execution_id: str) -> None:
        self.killed.append(execution_id)

    async def cleanup_orphans(self) -> int:
        return 2


def _spec(**kw: Any) -> dict[str, Any]:
    d = {"execution_id": EXEC_ID, "project_id": PROJ_ID, "argv": ["python", "-V"], "timeout_s": 30,
         "cpus": 1.0, "memory_mb": 512, "pids_limit": 128, "tmpfs_mb": 64, "network": "none", "env": {},
         "image": "airag-sandbox:latest", "max_output_bytes": 10_000}
    d.update(kw)
    return d


@pytest.fixture
def broker(tmp_path) -> tuple[TestClient, FakeDocker, Any]:
    settings = make_settings(tmp_path)
    fake = FakeDocker()
    app = create_broker_app(settings, fake, TOKEN)  # type: ignore[arg-type]
    return TestClient(app), fake, settings


AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_short_token_refused(tmp_path) -> None:
    with pytest.raises(SystemExit):
        create_broker_app(make_settings(tmp_path), FakeDocker(), "short")  # type: ignore[arg-type]


def test_every_endpoint_requires_the_token(broker) -> None:
    client, fake, _ = broker
    for method, path in (("GET", "/v1/health"), ("POST", "/v1/run"), ("POST", f"/v1/kill/{EXEC_ID}"),
                         ("POST", "/v1/cleanup")):
        assert client.request(method, path).status_code == 401
        assert client.request(method, path, headers={"Authorization": "Bearer " + "x" * 48}).status_code == 401
    assert fake.specs == [] and fake.killed == []


def test_health_and_cleanup(broker) -> None:
    client, _, _ = broker
    h = client.get("/v1/health", headers=AUTH).json()
    assert h == {"docker": True, "image": True, "ready": True, "image_name": "airag-sandbox:latest"}
    assert client.post("/v1/cleanup", headers=AUTH).json() == {"removed": 2}


def test_run_streams_events_and_clamps_limits(broker) -> None:
    client, fake, settings = broker
    r = client.post("/v1/run", headers=AUTH, json=_spec(timeout_s=settings.sandbox.max_timeout_s,
                                                        memory_mb=settings.sandbox.max_memory_mb))
    assert r.status_code == 200, r.text
    lines = [ln for ln in r.text.splitlines() if ln]
    assert lines[-1].startswith('{"type": "exit"')
    spec = fake.specs[0]
    assert spec.network == "none"
    assert spec.memory_mb <= settings.sandbox.max_memory_mb
    assert spec.timeout_s <= settings.sandbox.max_timeout_s


@pytest.mark.parametrize("bad", [
    {"image": "alpine:latest"},                 # not allow-listed
    {"network": "bridge"},                      # network not allowed by the broker's settings
    {"network": "host"},                        # never allowed
    {"execution_id": "../../etc"},              # malformed id
    {"project_id": "p_../x"},
    {"argv": []},
    {"env": {"AIRAG_SECRET": "x"}},             # application env never forwarded
    {"env": {"LD_PRELOAD": "/tmp/x.so"}},
    {"pids_limit": 1},
])
def test_run_rejects_policy_violations(broker, bad: dict[str, Any]) -> None:
    client, fake, _ = broker
    r = client.post("/v1/run", headers=AUTH, json=_spec(**bad))
    assert r.status_code == 400, (bad, r.text)
    assert fake.specs == []


def test_kill_validates_id(broker) -> None:
    client, fake, _ = broker
    assert client.post("/v1/kill/not-an-id", headers=AUTH).status_code == 400
    assert client.post(f"/v1/kill/{EXEC_ID}", headers=AUTH).json() == {"ok": True}
    assert fake.killed == [EXEC_ID]


def test_application_runs_commands_through_the_broker(app_ctx, monkeypatch, tmp_path) -> None:
    """App -> BrokerSandbox (real HTTP client) -> broker app -> fake Docker."""
    client, ctx = app_ctx
    monkeypatch.setenv(ctx.settings.sandbox.broker_token_env, TOKEN)
    fake = FakeDocker()
    broker_app = create_broker_app(ctx.settings, fake, TOKEN)  # type: ignore[arg-type]
    ctx.executions.backend = BrokerSandbox(ctx.settings.sandbox, transport=httpx.ASGITransport(app=broker_app))
    assert client.portal.call(ctx.executions.backend.available) is True

    pid = client.post("/api/projects", json={"name": "b"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/executions", json={"command": "pytest -q"})
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    for _ in range(300):
        d = client.get(f"/api/projects/{pid}/executions/{eid}").json()
        if d["status"] not in ("queued", "running"):
            break
        client.portal.call(asyncio.sleep, 0.01)
    assert d["status"] == "completed", d
    assert d["exit_code"] == 0
    assert "ran /bin/sh -c pytest -q" in d["output"]
    assert fake.specs[0].project_id == pid and fake.specs[0].execution_id == eid


def test_broker_client_reports_missing_token(app_ctx, monkeypatch) -> None:
    client, ctx = app_ctx
    monkeypatch.delenv(ctx.settings.sandbox.broker_token_env, raising=False)
    b = BrokerSandbox(ctx.settings.sandbox, transport=httpx.MockTransport(lambda req: httpx.Response(500)))
    assert client.portal.call(b.available) is False
