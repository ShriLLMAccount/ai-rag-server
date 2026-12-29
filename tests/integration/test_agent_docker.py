"""The agent with the real container sandbox. Scripted model; the project's tests run in the container."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from test_sandbox_docker import _image_present, _own

from airag import sample
from conftest import docker_available, make_settings
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, WRONG, Harness

pytestmark = [pytest.mark.docker]
if not docker_available() or not _image_present():  # pragma: no cover - environment dependent
    pytest.skip("Docker or the sandbox image is not available", allow_module_level=True)


@pytest.fixture
def h(tmp_path: Path):
    from airag.core.context import build_context

    ctx = build_context(make_settings(tmp_path, SANDBOX__BACKEND="docker"))
    harness = Harness(ctx, sandbox=False)

    def own(project_id: str) -> None:
        root = Path(ctx.workspace.ensure(project_id))
        for p in [root, *root.rglob("*")]:
            _own(p)

    ctx.agent.engine._own_test_copy = own  # in a deployment the application has the sandbox's user id
    yield harness
    asyncio.run(ctx.sandbox.aclose())
    ctx.db.close()


async def test_a_wrong_change_is_found_and_corrected(h: Harness) -> None:
    h.model(PLAN, WRONG, FIX.replace("return price - percent", "return price * percent"))
    project = h.project()
    run = await h.settle(h.create(project))
    run = await h.go(run, command=TEST_COMMAND, run_baseline=True)
    assert run["baseline"]["failed_ids"] == ["tests/test_prices.py::test_discounted"]
    run = await h.go(run, run_tests=True, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["items"][0]["repairs"] == 1
    run = await h.go(run, run_tests=True, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"], run["result"]
    assert h.decide(run)["state"] == "COMPLETED"
    assert "percent / 100" in h.text(project, "calc/prices.py")


async def test_what_a_command_writes_stays_in_the_test_copy(h: Harness) -> None:
    h.model(PLAN, FIX)
    project = h.project()
    run = await h.settle(h.create(project))
    run = await h.go(run, command=TEST_COMMAND)
    command = "echo changed > README.md; echo new > planted.py; " + TEST_COMMAND
    run = await h.go(run, run_tests=True, command=command)
    assert run["state"] == "AWAITING_FINAL_APPROVAL", (run["state"], run["reason"])
    assert [f["path"] for f in run["approval"]["data"]["files"]] == ["calc/prices.py"]
    h.decide(run)
    assert h.text(project, "README.md") == CALC["README.md"] and h.text(project, "planted.py") is None


async def test_limits_of_the_container_end_a_run_away_test(h: Harness) -> None:
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project(), budget={"test_timeout_s": 5}))
    run = await h.go(run, command=TEST_COMMAND)
    run = await h.go(run, run_tests=True, command="python -c 'while True: pass'")
    evidence: Any = run["items"][0]["evidence"]["result"]
    assert evidence["status"] == "timeout" and not run["result"].get("verified")


async def test_the_task_of_the_sample_project_from_the_plan_to_the_change(h: Harness, tmp_path: Path) -> None:
    """Every step that the owner's checklist describes, with an application that is restarted while a person thinks."""
    task = sample.questions()["agent"]
    command = " ".join(task["test"])
    plan = {"understanding": "a group of exactly ten is left out", "acceptance": ["ten passengers get the discount"],
            "steps": [{"title": "Include ten", "description": "compare with >=", "kind": "code", "files": [task["file"]], "depends_on": []}]}
    fix = (f"SUMMARY: ten passengers get the discount.\n<<<EDIT {task['file']}\n<<<<<<< SEARCH\n    if {task['find']}[\"group_from\"]:\n"
           f"=======\n    if {task['replace']}[\"group_from\"]:\n>>>>>>> REPLACE\nEDIT>>>\n")
    h.model(json.dumps(plan), fix)
    project = h.project(dict(sample.files()), classification="public")
    before = h.text(project, task["file"])
    run = await h.settle(h.create(project, task["request"]))
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and h.text(project, task["file"]) == before

    from airag.core.context import build_context
    again = build_context(h.ctx.settings)  # the same data, as after a restart
    assert again.agent.get(h.user, run["id"])["state"] == "AWAITING_PLAN_APPROVAL"
    again.db.close()

    run = await h.go(run, command=command, run_baseline=True)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["baseline"]["failed"] == 1, dict(run["baseline"])
    assert h.text(project, task["file"]) == before, "nothing is changed before the approval"
    run = await h.go(run, run_tests=True, command=command)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"], run["result"]
    assert h.text(project, task["file"]) == before, "tests run on a copy"
    assert h.decide(run)["state"] == "COMPLETED"
    assert h.text(project, task["file"]) == before.replace(task["find"], task["replace"])
