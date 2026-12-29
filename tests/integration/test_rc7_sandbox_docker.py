"""The real broker process and real containers: no command outlives the ones who watch it. Skipped without Docker or the sandbox image."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import docker_available
from fixtures.servers import free_port
from integration.test_sandbox_docker import _image_present, _own

pytestmark = [pytest.mark.docker]
if not docker_available() or not _image_present():  # pragma: no cover - environment dependent
    pytest.skip("Docker or the sandbox image is not available", allow_module_level=True)

TOKEN = "synthetic-broker-token-0123456789abcdef"
EXEC, PROJECT = "x_" + os.urandom(16).hex(), "p_" + "c" * 32


def containers() -> list[str]:
    return subprocess.run(["docker", "ps", "-aq", "--filter", f"label=airag.execution={EXEC}"], capture_output=True, text=True, check=True).stdout.split()


def soon(condition: Callable[[], Any], seconds: float = 15) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def broker(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[bytes], str]]:
    ws = tmp_path / "workspaces" / PROJECT
    ws.mkdir(parents=True)
    _own(ws)
    port = free_port()
    env = {**os.environ, "AIRAG_DATA_DIR": str(tmp_path), "AIRAG_SANDBOX_BROKER_TOKEN": TOKEN}
    p = subprocess.Popen([sys.executable, "-m", "airag.cli", "sandbox-broker", "--host", "127.0.0.1", "--port", str(port)], env=env)
    url = f"http://127.0.0.1:{port}"
    try:
        assert soon(lambda: _ready(url))
        yield p, url
    finally:
        p.kill()
        p.wait()
        for c in containers():
            subprocess.run(["docker", "rm", "-f", c], capture_output=True, check=False)


def _ready(url: str) -> bool:
    try:
        return bool(httpx.get(url + "/v1/health", headers={"Authorization": f"Bearer {TOKEN}"}, trust_env=False).json()["ready"])
    except httpx.HTTPError:
        return False


def _command(url: str) -> Any:
    spec = {"execution_id": EXEC, "project_id": PROJECT, "argv": ["sleep", "300"], "timeout_s": 300, "cpus": 0.5, "memory_mb": 128,
            "pids_limit": 32, "tmpfs_mb": 16, "network": "none", "env": {}, "image": "airag-sandbox:latest", "max_output_bytes": 1000}
    return httpx.stream("POST", url + "/v1/run", json=spec, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60, trust_env=False)


def test_defect_a_command_ends_when_the_application_goes_away(broker: tuple[subprocess.Popen[bytes], str]) -> None:
    with _command(broker[1]) as r:
        assert json.loads(next(r.iter_lines()))["type"] == "started" and len(containers()) == 1
    assert soon(lambda: not containers()), "the container went on after the application had gone"


def test_defect_a_command_ends_with_the_broker(broker: tuple[subprocess.Popen[bytes], str]) -> None:
    p, url = broker
    with _command(url) as r:
        lines = r.iter_lines()
        assert json.loads(next(lines))["type"] == "started"
        p.send_signal(signal.SIGTERM)
        last = [json.loads(x) for x in lines][-1]
    assert (last["type"], last["status"], last["exit_code"]) == ("exit", "interrupted", None)
    assert p.wait(timeout=15) == 0 or p.returncode == -signal.SIGTERM
    assert soon(lambda: not containers(), 3)
