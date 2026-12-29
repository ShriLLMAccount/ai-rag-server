"""Sandboxed commands on other machines, beside another installation, and when the application stops."""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

import pytest

from airag.config import ConfigError, SandboxSettings
from airag.core.context import build_context
from airag.sandbox.backends import DockerSandbox
from conftest import make_settings
from fixtures.agent_harness import Harness, until

ME, OTHER = "/srv/one/workspaces", "/srv/two/workspaces"


class Engine:
    def __init__(self, *containers: dict[str, Any]) -> None:
        self.containers, self.removed, self.bodies = list(containers), [], []

    async def list_labeled(self, label: str) -> list[dict[str, Any]]:
        return self.containers

    async def remove(self, cid: str) -> None:
        self.removed.append(cid)

    async def cpus(self) -> int:
        return 2

    async def create(self, body: dict[str, Any], name: str = "") -> str:
        self.bodies.append(body)
        raise RuntimeError("far enough")


def box(cid: str, source: str) -> dict[str, Any]:
    return {"Id": cid, "Labels": {"airag.execution": "x_" + cid}, "Mounts": [{"Type": "bind", "Source": source}]}


async def test_orphans_of_another_installation_are_left_alone(tmp_path) -> None:
    sandbox = DockerSandbox(SandboxSettings(host_workspace_root=ME), str(tmp_path))
    sandbox.engine = Engine(box("mine", f"{ME}/p_1"), box("theirs", f"{OTHER}/p_1"), box("similar", ME + "2/p_1"))  # type: ignore[assignment]
    assert await sandbox.cleanup_orphans() == 1 and sandbox.engine.removed == ["mine"]  # type: ignore[attr-defined]


async def test_a_machine_with_fewer_processors_than_the_limit(tmp_path) -> None:
    from airag.sandbox.spec import build_spec

    s = SandboxSettings(cpus=3.0, uid=1234)
    sandbox = DockerSandbox(s, str(tmp_path))
    engine = sandbox.engine = Engine()  # type: ignore[assignment]
    (tmp_path / ("p_" + "a" * 32)).mkdir()
    spec = build_spec(s, execution_id="x_" + "0" * 32, project_id="p_" + "a" * 32, argv=["true"])
    with pytest.raises(RuntimeError, match="far enough"):
        async for _ in sandbox.run(spec):
            pass
    assert engine.bodies[0]["HostConfig"]["NanoCpus"] == 2_000_000_000 and engine.bodies[0]["User"] == "1234:1234"


def test_sandboxed_code_never_runs_as_root(tmp_path) -> None:
    with pytest.raises(ConfigError, match="never runs as root"):
        make_settings(tmp_path, sandbox__uid=0)


async def test_a_command_ends_with_the_application_and_its_end_is_known(settings) -> None:
    h = Harness(build_context(settings))
    h.runner.gate = asyncio.Event()
    p = h.project()
    ex = h.ctx.executions.request(p["id"], command="python -c pass", user_id=h.user)
    await until(lambda: h.runner.ran)
    await h.ctx.shutdown()
    assert h.runner.killed == [ex["id"]], "the command outlived the application"
    again = build_context(dataclasses.replace(settings))
    row = again.executions.get(p["id"], ex["id"])
    again.db.close()
    assert (row["status"], row["error"]) == ("interrupted", "application stopped")
