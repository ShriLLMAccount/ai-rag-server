"""Shared test fixtures.

All data is synthetic. Every test gets an isolated temporary data directory.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workers" / "common"))
sys.path.insert(0, str(ROOT / "tests"))

GUARD = ROOT / "tests" / "netguard"
os.environ["PYTHONPATH"] = os.pathsep.join([str(GUARD), *filter(None, [os.environ.get("PYTHONPATH", "")])])  # for programs that tests start
_spec = importlib.util.spec_from_file_location("airag_netguard", GUARD / "sitecustomize.py")
assert _spec is not None and _spec.loader is not None
netguard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(netguard)  # installs it, also in this process

from airag.api.app import create_app  # noqa: E402
from airag.config import Settings, load_settings  # noqa: E402
from airag.core.context import AppContext, build_context  # noqa: E402

TEST_PASSWORD = "correct-horse-battery-staple"  # synthetic test credential


@pytest.fixture(autouse=True)
def _no_outside_service(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[None]:
    """A test that tries to reach a real service fails, also if it expects an error, and also if a program that it started tries."""
    log = tmp_path_factory.mktemp("netguard") / "attempts"
    monkeypatch.setenv("AIRAG_TEST_NETGUARD_LOG", str(log))
    yield
    if log.exists() and request.node.get_closest_marker("tries_outside") is None:
        pytest.fail("this test tried to reach a real service:\n" + log.read_text(encoding="utf-8"))


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    env = {
        "AIRAG_DATA_DIR": str(tmp_path / "data"),
        "AIRAG_WORKER_API_ON_MAIN": "true",
        "AIRAG_LOG_JSON": "false",
        "AIRAG_ALLOWED_HOSTS": "testserver",  # the Host that fastapi.testclient sends
    }
    for k, v in overrides.items():
        env[f"AIRAG_{k.upper()}"] = str(v)
    return load_settings(env=env)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def ctx(settings: Settings) -> Iterator[AppContext]:
    c = build_context(settings)
    yield c
    c.db.close()


def login(client: TestClient, username: str = "alice", password: str = TEST_PASSWORD) -> dict[str, Any]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    data = r.json()
    client.headers["X-CSRF-Token"] = data["csrf_token"]
    return data


def login_after_restore(client: TestClient, username: str = "alice") -> dict[str, Any]:
    """On another machine than the one of the backup: the earlier password lets nobody in until somebody at the machine has confirmed it (RC10D.3A)."""
    r = client.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert r.status_code == 403 and r.json()["code"] == "sign_in_held", r.text
    assert client.app.state.ctx.auth.confirm([username]) == [username]  # type: ignore[attr-defined]
    return login(client, username)


@pytest.fixture
def app_ctx(settings: Settings) -> Iterator[tuple[TestClient, AppContext]]:
    c = build_context(settings)
    c.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    app = create_app(c, background=False)
    with TestClient(app, base_url="http://testserver") as client:
        login(client)
        yield client, c


@pytest.fixture
def client(app_ctx: tuple[TestClient, AppContext]) -> TestClient:
    return app_ctx[0]


requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def docker_available() -> bool:
    if os.environ.get("AIRAG_SKIP_DOCKER_TESTS"):
        return False
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, timeout=10,
                           check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def sse_events(body: str) -> list[dict[str, Any]]:
    import json

    out = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out

