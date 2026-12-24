"""RC6: what the page shows and what a person can choose there: strategy, tests next to the task, memory that was really used."""

from __future__ import annotations

from typing import Any

import pytest

from airag.agent.service import AgentError
from fixtures.agent_harness import Harness
from integration.test_rc6_flow import ACC, COMMAND, RIGHT, RUN, TESTS, new, states


@pytest.fixture
def h(ctx: Any) -> Harness:
    return Harness(ctx)


async def test_the_tests_of_an_approval_stand_next_to_their_requirement(h: Harness) -> None:
    h.model(TESTS.replace("== 180", "== 180\n    assert discounted(300, 10) == 270"))
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    tests = {t["name"]: t for t in run["approval"]["tests"]}
    assert tests["test_r2_ten_percent"]["keys"] == ["R2"] and tests["test_r2_ten_percent"]["own_values"] == ["270"]
    assert tests["test_r3_too_much"]["path"] == ACC and "ValueError" in tests["test_r3_too_much"]["source"]
    assert run["items"][1]["covers"] == ["R1", "R2", "R3", "R4"]


async def test_another_strategy_can_be_chosen_when_the_plan_is_shown(h: Harness) -> None:
    m = h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    assert run["strategy"]["name"] == "standard"
    old = run["approval"]
    run = await h.go(run, "reject", strategy="quick")
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and run["approval"]["id"] != old["id"] and not m.requests
    assert (run["strategy"]["name"], run["strategy"]["asked"], run["strategy"]["recommended"]) == ("quick", "quick", "standard")
    with pytest.raises(AgentError):
        h.decide(run, "reject", strategy="careless")
    with pytest.raises(AgentError, match="say what should be different"):
        h.decide(run, "reject")


async def test_the_limits_and_the_privacy_of_a_run_do_not_depend_on_its_strategy(h: Harness) -> None:
    h.model(TESTS)
    seen = []
    for name in ("quick", "standard", "thorough"):
        run = new(h, strategy=name)
        seen.append((run["budget"], run["classification"], run["options"]["roles"]))
    assert seen[0] == seen[1] == seen[2]


async def test_memory_counts_what_a_model_was_given(h: Harness) -> None:
    m = h.model(TESTS, RIGHT)
    p = h.project()
    used = h.agent.memory.add(p["id"], "convention", "discounted never rounds its result", "user")
    other = h.agent.memory.add(p["id"], "term", "zebra: an animal", "user")
    guess = h.agent.memory.add(p["id"], "convention", "discounted may round", "suggested")
    run = await h.settle(h.create(p, "Correct `discounted`: it takes a percentage.", strategy="quick", plan="never"))
    run = await h.go(run, command=COMMAND)
    text = m.prompt_text(0)
    assert "never rounds" in text and "may round" not in text and "the task is right" in text and used["id"] not in text
    rows = {e["id"]: e for e in h.agent.memory.list(p["id"])}
    assert rows[used["id"]]["used"] == 1 and rows[used["id"]]["used_at"] and rows[guess["id"]]["used"] == 0 == rows[other["id"]]["used"]


async def test_files_that_no_step_names_are_only_reported_if_the_steps_name_files(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    assert states(run)["R2"] == "verified" and run["completion"]["unexpected"] == []
    steps = [{"title": "x", "description": "", "kind": "code", "files": ["calc/other.py"], "covers": [], "depends_on": []}]
    h.model(RIGHT, name="second")
    run = await h.settle(new(h, roles={"default": {"provider_id": "second"}}, acceptance_tests="never", add_tests=False))
    run = await h.go(await h.go(run, command=COMMAND, steps=steps), **RUN)
    assert run["completion"]["unexpected"] == ["calc/prices.py"]
