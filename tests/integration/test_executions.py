"""Execution approval flow with an in-process fake sandbox backend (no Docker)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from airag.sandbox.backends import SandboxBackend


class FakeBackend(SandboxBackend):
    name = "fake"

    def __init__(self) -> None:
        self.ran: list[list[str]] = []
        self.killed: list[str] = []

    async def available(self) -> bool:
        return True

    async def run(self, spec: Any) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        self.ran.append(spec.argv)
        yield {"type": "started", "container": "fake-" + spec.execution_id}
        if "sleep" in " ".join(spec.argv):
            await asyncio.sleep(30)
        yield {"type": "output", "stream": "stdout", "data": "hello\n" * 10}
        yield {"type": "exit", "status": "completed", "exit_code": 0}

    async def kill(self, execution_id: str) -> None:
        self.killed.append(execution_id)


@pytest.fixture
def fake(app_ctx) -> FakeBackend:
    _, ctx = app_ctx
    fb = FakeBackend()
    ctx.executions.backend = fb
    ctx.executions.settings.max_output_bytes = 20
    return fb


def _pid(client) -> str:
    return client.post("/api/projects", json={"name": "x"}).json()["id"]


def _wait(client, pid: str, eid: str) -> dict:
    for _ in range(200):
        d = client.get(f"/api/projects/{pid}/executions/{eid}").json()
        if d["status"] not in ("queued", "running"):
            return d
        client.portal.call(asyncio.sleep, 0.01)
    raise AssertionError("execution did not finish")


def test_disabled_by_default(client) -> None:
    pid = _pid(client)
    assert client.get(f"/api/projects/{pid}/executions").json()["enabled"] is False
    assert client.post(f"/api/projects/{pid}/executions", json={"command": "ls"}).status_code == 503


def test_user_command_runs_and_output_is_capped(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    r = client.post(f"/api/projects/{pid}/executions", json={"command": "echo hello"})
    assert r.status_code == 200, r.text
    d = _wait(client, pid, r.json()["id"])
    assert d["status"] == "completed"
    assert d["exit_code"] == 0
    assert len(d["output"]) <= 20
    assert d["output_truncated"] == 1
    assert fake.ran == [["/bin/sh", "-c", "echo hello"]]


def test_model_command_requires_approval(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    r = client.post(f"/api/projects/{pid}/executions", json={"command": "rm -rf /", "origin": "model"})
    eid = r.json()["id"]
    assert r.json()["status"] == "pending_approval"
    client.portal.call(asyncio.sleep, 0.05)
    assert fake.ran == []  # nothing executed without approval
    r = client.post(f"/api/projects/{pid}/executions/{eid}/decision", json={"approve": False})
    assert r.json()["status"] == "rejected"
    assert client.post(f"/api/projects/{pid}/executions/{eid}/decision", json={"approve": True}).status_code == 409
    assert fake.ran == []


def test_model_command_runs_after_approval(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    eid = client.post(f"/api/projects/{pid}/executions", json={"command": "pytest -q", "origin": "model"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/executions/{eid}/decision", json={"approve": True})
    assert r.status_code == 200
    assert _wait(client, pid, eid)["status"] == "completed"
    assert fake.ran == [["/bin/sh", "-c", "pytest -q"]]


def test_cancel_running_execution(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    eid = client.post(f"/api/projects/{pid}/executions", json={"command": "sleep 100"}).json()["id"]
    client.portal.call(asyncio.sleep, 0.05)
    client.post(f"/api/projects/{pid}/executions/{eid}/cancel")
    d = _wait(client, pid, eid)
    assert d["status"] == "cancelled"
    assert eid in fake.killed


def test_limits_are_clamped(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    ctx = client.app.state.ctx
    r = client.post(f"/api/projects/{pid}/executions",
                    json={"command": "true", "memory_mb": 10**6, "cpus": 64, "timeout_s": 86400})
    lim = r.json()["limits"]
    assert lim["memory_mb"] <= ctx.settings.sandbox.max_memory_mb
    assert lim["cpus"] <= ctx.settings.sandbox.max_cpus
    assert lim["timeout_s"] <= ctx.settings.sandbox.max_timeout_s


def test_network_requires_admin_opt_in(client, fake: FakeBackend) -> None:
    pid = _pid(client)
    r = client.post(f"/api/projects/{pid}/executions", json={"command": "true", "network": True})
    assert r.status_code == 400


def test_restart_marks_running_as_interrupted(app_ctx) -> None:
    client, ctx = app_ctx
    pid = _pid(client)
    from airag.db import dumps, new_id, now

    eid = new_id("x_")
    ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, requested_by, limits_json,"
                   " created_at) VALUES (?,?,?,?,?,?,?,?)", (eid, pid, dumps({"argv": ["true"]}), "running", "user",
                                                              "u", "{}", now()))
    client.portal.call(ctx.executions.recover_on_startup)
    assert ctx.db.scalar("SELECT status FROM executions WHERE id=?", (eid,)) == "interrupted"


def test_cancel_is_reported_as_cancelled_when_the_end_is_seen_first(client, fake: FakeBackend) -> None:
    """Killing the container ends the command. If that end arrived before kill() returned, the execution was stored as
    completed with exit code 137 (seen with real Docker on a busy machine)."""
    ended = asyncio.Event()

    async def run(spec: Any) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "started", "container": "fake"}
        await ended.wait()
        yield {"type": "exit", "status": "completed", "exit_code": 137}

    async def kill(execution_id: str) -> None:
        ended.set()
        await asyncio.sleep(0.05)

    fake.run, fake.kill = run, kill  # type: ignore[method-assign,assignment]
    pid = _pid(client)
    eid = client.post(f"/api/projects/{pid}/executions", json={"command": "sleep 60"}).json()["id"]
    client.post(f"/api/projects/{pid}/executions/{eid}/cancel")
    d = _wait(client, pid, eid)
    assert (d["status"], d["exit_code"]) == ("cancelled", 137)
