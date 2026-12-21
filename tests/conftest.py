"""Shared test fixtures.

All data is synthetic. Every test gets an isolated temporary data directory.
"""

from __future__ import annotations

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

from airag.api.app import create_app  # noqa: E402
from airag.config import Settings, load_settings  # noqa: E402
from airag.core.context import AppContext, build_context  # noqa: E402

TEST_PASSWORD = "correct-horse-battery-staple"  # synthetic test credential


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


def _audit_pending() -> dict[str, str]:
    """RC2 audit: tests listed in tests/audit_pending.txt reproduce a finding that is not fixed yet."""
    path = Path(__file__).with_name("audit_pending.txt")
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                name, _, finding = line.rpartition(" ")
                out[name.strip()] = finding
    return out


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    pending = _audit_pending()
    for item in items:
        key = item.name if item.name in pending else getattr(item, "originalname", item.name)
        if key in pending:
            item.add_marker(pytest.mark.xfail(strict=True, reason=f"{pending[key]}: finding not fixed yet"))
