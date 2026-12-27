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
    """At the start, after the strategy was applied, and at the end. (How many corrections are made is the only limit that a strategy lowers.)"""

    def limits(run: dict) -> tuple:
        return run["budget"], run["classification"], run["options"]["roles"]

    seen = []
    for name in ("quick", "standard", "thorough"):
        h.model(TESTS, RIGHT, name=name)
        run = new(h, strategy=name, plan="never", roles={"default": {"provider_id": name}})
        first = limits(run)
        run = await h.settle(run)
        assert run["strategy"]["name"] == name
        planned = limits(run)
        for _ in range(8):
            if run["state"] in ("COMPLETED", "FAILED", "BLOCKED"):
                break
            run = await h.go(run, **({"command": COMMAND} if run["approval"]["kind"] == "plan" else {} if run["approval"]["kind"] == "final" else RUN))
        assert run["usage"]["requests"] >= 1
        assert first[:2] == planned[:2] == limits(run)[:2]
        seen.append(first[:2])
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


async def test_what_was_shown_and_decided_is_remembered_with_its_source(h: Harness) -> None:
    m = h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    pid = run["project_id"]
    h.agent.add_requirement(h.user, run["id"], text="The currency is never rounded silently.")
    run = await h.settle(h.agent.get(h.user, run["id"]))
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    assert run["approval"]["kind"] == "final"
    assert not [e for e in h.agent.memory.list(pid) if e["kind"] == "requirement"], "nothing is a fact before a person accepted the change"
    run = await h.go(run, acknowledge=True)
    facts = {e["text"]: e for e in h.agent.memory.list(pid)}
    met = [e for e in facts.values() if e["kind"] == "requirement"]
    assert met and {(e["provenance"], e["source_path"], e["status"]) for e in met} == {("verified", "calc/prices.py", "active")}
    decided = facts["The currency is never rounded silently."]
    assert (decided["kind"], decided["provenance"]) == ("decision", "user")
    # Only what is about the next task is given to a model, and nothing about a file that has changed since.
    about = "`discounted` should also accept a percentage of 0"
    assert {e["id"] for e in h.agent.memory.select(pid, about, 2000)} & {e["id"] for e in met}
    assert not {e["id"] for e in h.agent.memory.select(pid, "Write a page about animals", 2000)} & {e["id"] for e in met}
    h.agent.ws.write(pid, "calc/prices.py", "def discounted(price, percent):\n    return 0\n")
    h.agent.briefing.refresh_memory(pid)
    assert not {e["id"] for e in h.agent.memory.select(pid, about, 2000)} & {e["id"] for e in met}
    assert m.requests


async def test_a_change_that_is_only_proposed_leaves_no_facts(h: Harness) -> None:
    h.model(TESTS, RIGHT)
    run = await h.settle(new(h))
    run = await h.go(await h.go(await h.go(run, command=COMMAND), **RUN), **RUN)
    run = await h.go(run, propose_only=True, acknowledge=True)
    assert run["state"] == "COMPLETED" and not [e for e in h.agent.memory.list(run["project_id"]) if e["kind"] == "requirement"]


@pytest.mark.parametrize(("author", "coder", "words"), [("coder-7b", "coder-7b", "the same model"), ("qwen2.5-7b", "Qwen3-Coder-30B", "related models"), ("granite-4.1", "qwen3-coder", "different models")])
async def test_it_is_said_whether_tests_and_change_come_from_one_model(h: Harness, author: str, coder: str, words: str) -> None:
    first, second = h.model(TESTS, name="author"), h.model(RIGHT, name="coder")
    roles = {"default": {"provider_id": "coder", "model": coder}, "acceptance_author": {"provider_id": "author", "model": author}}
    run = await h.settle(new(h, roles=roles))
    run = await h.go(run, command=COMMAND)
    assert run["approval"]["data"]["role"] == "acceptance_author" and (len(first.requests), len(second.requests)) == (1, 0)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert words in run["completion"]["authors"] and run["completion"]["authors"] in h.agent.report(h.user, run["id"])
