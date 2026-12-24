"""Drives agent runs in tests: scripted models, synthetic projects, and a stand-in for the sandbox.

``LocalRunner`` executes the command of a test directly on this machine. It exists only here, for files that the tests
themselves wrote into a temporary directory. The product has no such backend.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from airag.agent.states import ACTIVE, State
from airag.sandbox.backends import SandboxBackend
from fixtures.scripted_provider import ScriptedProvider, install

CALC = {
    "calc/__init__.py": "",
    "calc/prices.py": '''"""Prices with discount."""


def discounted(price, percent):
    """Price after a discount in percent."""
    return price - percent


def total(prices):
    return sum(prices)
''',
    "tests/test_prices.py": """from calc.prices import discounted, total


def test_total():
    assert total([1, 2]) == 3


def test_discounted():
    assert discounted(200, 10) == 180
""",
    "README.md": "# Calc\n\nSmall price library. `discounted` applies a discount.\n",
}

PLAN = (
    '{"understanding": "discounted subtracts the number instead of a percentage", "steps": [{"title": "Correct discounted",'
    ' "description": "Compute the percentage in calc/prices.py", "kind": "code", "files": ["calc/prices.py"], "depends_on": []}],'
    ' "acceptance": ["discounted(200, 10) is 180"]}'
)
FIX = """SUMMARY: discounted now applies a percentage.
<<<EDIT calc/prices.py
<<<<<<< SEARCH
    return price - percent
=======
    return price - price * percent / 100
>>>>>>> REPLACE
EDIT>>>
"""
WRONG = FIX.replace("price - price * percent / 100", "price * percent")
TEST_COMMAND = "python -m pytest -q"


async def until(condition: Any, timeout: float = 20) -> None:
    async with asyncio.timeout(timeout):
        while not condition():  # noqa: ASYNC110 - the condition is a fact in the database, nobody signals it
            await asyncio.sleep(0.01)


class LocalRunner(SandboxBackend):
    name = "local-test-runner"

    def __init__(self, workspaces: Path) -> None:
        self.workspaces = workspaces
        self.ran: list[str] = []
        self.gate: asyncio.Event | None = None  # set: a run waits here before it starts
        self.killed: list[str] = []

    async def available(self) -> bool:
        return True

    async def run(self, spec: Any) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        self.ran.append(spec.argv[-1])
        yield {"type": "started", "container": "local-" + spec.execution_id}
        if self.gate is not None:
            await self.gate.wait()
            if spec.execution_id in self.killed:
                yield {"type": "exit", "status": "cancelled", "exit_code": 137}
                return
        cmd = spec.argv[-1].replace("python ", f"{sys.executable} ", 1)
        r = await asyncio.to_thread(
            subprocess.run,
            ["/bin/sh", "-c", cmd],
            cwd=self.workspaces / spec.project_id,
            capture_output=True,
            text=True,
            timeout=60,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": ".", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        yield {"type": "output", "stream": "stdout", "data": r.stdout + r.stderr}
        yield {"type": "exit", "status": "completed" if r.returncode == 0 else "failed", "exit_code": r.returncode}

    async def kill(self, execution_id: str) -> None:
        self.killed.append(execution_id)
        if self.gate is not None:  # a killed container ends at once
            self.gate.set()


class Harness:
    def __init__(self, ctx: Any, *, sandbox: bool = True) -> None:
        self.ctx = ctx
        self.agent = ctx.agent
        self.user = (
            ctx.db.scalar("SELECT id FROM users LIMIT 1")
            or ctx.auth.create_user("alice", "correct-horse-battery-staple").id
        )
        self.runner = LocalRunner(ctx.settings.workspaces_dir)
        if sandbox:
            ctx.executions.backend = self.runner

    def project(self, files: dict[str, str | bytes] | None = None, classification: str = "private") -> dict[str, Any]:
        from airag.db import new_id, now

        pid, t = new_id("p_"), now()
        self.ctx.db.execute(
            "INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (pid, self.user, "calc", classification, t, t),
        )
        self.ctx.workspace.ensure(pid)
        for path, text in (CALC if files is None else files).items():
            self.ctx.workspace.write(pid, path, text)
        return dict(self.ctx.db.one("SELECT * FROM projects WHERE id=?", (pid,)))

    def model(self, *replies: Any, name: str = "coder", **kw: Any) -> ScriptedProvider:
        return install(self.ctx, name, list(replies), **kw)

    def create(
        self,
        project: dict[str, Any],
        request: str = "discounted(200, 10) must be 180.",
        *,
        provider: str = "coder",
        **kw: Any,
    ) -> dict[str, Any]:
        return self.agent.create(
            self.user,
            project,
            request=request,
            kind=kw.pop("kind", "bugfix"),
            roles=kw.pop("roles", {"default": {"provider_id": provider}}),
            add_tests=kw.pop("add_tests", False),  # most tests count the requests of a short plan
            strategy=kw.pop("strategy", "standard"),
            plan=kw.pop("plan", "always"),
            acceptance_tests=kw.pop("acceptance_tests", "never"),
            **kw,
        )

    async def settle(self, run: dict[str, Any] | str) -> dict[str, Any]:
        """Let the engine work until a person is needed (or the run is over)."""
        rid = run if isinstance(run, str) else run["id"]
        await asyncio.wait_for(self.agent.engine.drive(rid), 60)
        return self.agent.get(self.user, rid)

    def decide(self, run: dict[str, Any], decision: str = "approve", **kw: Any) -> dict[str, Any]:
        a = run["approval"]
        assert a is not None, (run["state"], run["reason"])
        return self.agent.decide(
            self.user, run["id"], a["id"], decision=decision, digest=kw.pop("digest", a["digest"]), **kw
        )

    async def go(self, run: dict[str, Any], decision: str = "approve", **kw: Any) -> dict[str, Any]:
        """Decide, then let the engine work."""
        run = self.decide(run, decision, **kw)
        return await self.settle(run) if State(run["state"]) in ACTIVE else run

    def text(self, project: dict[str, Any], path: str) -> str | None:
        return self.agent.briefing.text_of(project["id"], path)

    def states(self, run: dict[str, Any]) -> list[str]:
        return [
            r["to_state"]
            for r in self.ctx.db.query(
                "SELECT to_state FROM agent_events WHERE run_id=? AND to_state IS NOT NULL ORDER BY id", (run["id"],)
            )
        ]
