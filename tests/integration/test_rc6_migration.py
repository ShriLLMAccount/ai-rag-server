"""A data directory that 0.1.0rc5 itself wrote (tests/fixtures/rc5_data) is opened by this version. Its runs wait for a person, are paused,
blocked or finished; each has to be shown and to be brought to its end. They have no list of requirements, and nothing may be claimed
about one."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from airag.core.context import build_context
from airag.db import migrate
from conftest import make_settings
from fixtures.agent_harness import FIX, TEST_COMMAND, Harness

STATE = json.loads((Path(__file__).parents[1] / "fixtures" / "rc5_data" / "state.json").read_text())
RUNS = STATE["runs"]
TESTS = {"run_tests": True, "command": TEST_COMMAND}


@pytest.fixture
def h(tmp_path: Path) -> Any:
    s = make_settings(tmp_path)
    for name, text in STATE["files"].items():
        (s.data_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (s.data_dir / name).write_text(text)
    con = sqlite3.connect(s.data_dir / STATE["database"], isolation_level=None)
    con.executescript("\n".join(STATE["sql"]))
    assert con.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 6
    con.close()
    ctx = build_context(s)
    assert ctx.db.scalar("SELECT MAX(version) FROM schema_migrations") == migrate.available_migrations()[-1][0] > 6
    assert ctx.db.query("PRAGMA foreign_key_check") == [] and ctx.db.scalar("PRAGMA integrity_check") == "ok"
    yield Harness(ctx)
    ctx.db.close()


def test_every_run_of_rc5_can_be_shown(h: Harness) -> None:
    listed = {r["id"]: r for r in h.agent.list_runs(h.user)}
    for name, r in RUNS.items():
        run = h.agent.get(h.user, r["run"])
        assert run["state"] == r["state"] == listed[r["run"]]["state"], name
        assert run["requirements"] == [] and run["completion"] is None and listed[r["run"]]["completion"] is None
        assert h.agent.report(h.user, r["run"])
        assert h.agent.steps(h.user, r["run"])


@pytest.mark.parametrize(("name", "decisions"), [("plan", 4), ("patch", 3), ("tests", 2), ("final", 1)])
async def test_a_run_that_waited_goes_on_to_its_end(h: Harness, name: str, decisions: int) -> None:
    h.model(FIX)
    await h.ctx.startup(background=False)
    run = h.agent.get(h.user, RUNS[name]["run"])
    kinds = []
    for _ in range(decisions):
        kinds.append(run["approval"]["kind"])
        run = await h.go(run, **(TESTS if run["approval"]["kind"] == "execution" else {}))
    assert run["state"] == "COMPLETED" and kinds == ["plan", "patch", "execution", "final"][-decisions:]
    assert "/ 100" in h.text({"id": RUNS[name]["project"]}, "calc/prices.py")
    assert run["result"]["verified"] and run["completion"] is None, "tests passed; about requirements nothing is known"


async def test_a_paused_and_a_blocked_run_go_on(h: Harness) -> None:
    h.model(FIX, FIX)
    await h.ctx.startup(background=False)
    h.agent.resume(h.user, RUNS["paused"]["run"])
    run = await h.settle(RUNS["paused"]["run"])
    while run["state"] != "COMPLETED":
        run = await h.go(run, **(TESTS if run["approval"]["kind"] == "execution" else {}))
    run = h.agent.get(h.user, RUNS["repair"]["run"])
    assert run["state"] == "BLOCKED" and run["reason"]
    assert h.agent.cancel(h.user, run["id"])["state"] == "CANCELLED"


async def test_the_old_project_gets_requirements_with_its_next_run(h: Harness) -> None:
    m = h.model("no plan", "no plan")
    project = dict(h.ctx.db.one("SELECT * FROM projects WHERE id=?", (RUNS["completed"]["project"],)))
    run = await h.settle(h.create(project, "`discounted` must raise ValueError for more than 100 percent."))
    assert [r["type"] for r in run["requirements"]] == ["functional"] and run["completion"]["level"] != "verified"
    assert any("tests run with" in e["text"] for e in h.agent.memory.list(project["id"])) and m.requests
