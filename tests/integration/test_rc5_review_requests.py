"""Findings of the engineering review of RC5 about what a request contains and who receives it (docs/rc5/ENGINEERING_REVIEW.md)."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

from airag.agent.service import AgentError
from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ErrorCode, ProviderError
from fixtures.agent_harness import CALC, FIX, PLAN, TEST_COMMAND, Harness
from fixtures.scripted_provider import install
from integration.test_agent_notebook import notebook
from integration.test_agent_review import ROUNDING, findings

RUN = {"run_tests": True, "command": TEST_COMMAND}
DONE = '<<<CALL report_done {"summary": "It already works."}>>>'
MARK = "-" * 5
KEY = "\n".join([f"{MARK}BEGIN RSA PRIVATE KEY{MARK}", *(f"MIIE{chr(65 + i) * 60}" for i in range(12)), f"{MARK}END RSA PRIVATE KEY{MARK}"])  # synthetic
TOKEN = "ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"  # synthetic, has the shape of a real one


@pytest.fixture
async def h(settings):
    h = Harness(build_context(settings))
    h.agent.engine._loop_ref = asyncio.get_running_loop()
    yield h


def sent(model: Any) -> str:
    return "\n".join(m["content"] for r in model.requests for m in r.messages)


# ---- the specification -------------------------------------------------------------------------------------------------
LONG = "\n".join(f"Rule {i}: the importer keeps column {i} of the price list and rounds it to {i} digits." for i in range(330))


async def test_c1_a_specification_without_headings_is_never_missing(h: Harness) -> None:
    m = h.model(PLAN, FIX, config={"max_context": 8192})
    run = await h.settle(h.create(h.project(), "", spec=LONG))
    assert run["state"] == "AWAITING_PLAN_APPROVAL"
    assert "Rule 0:" in sent(m) and "are not shown" in sent(m)
    assert "not shown" in run["approval"]["data"]["spec_unseen"]  # the person who approves the plan is told
    assert [e for e in h.agent.events(h.user, run["id"]) if e["type"] == "spec_shortened"]
    run = await h.go(run)
    work = m.requests[-1].messages
    assert "Rule 0:" in work[1]["content"] and "<<<CALL read_spec" in work[0]["content"]


async def test_c1_a_large_file_does_not_push_the_specification_out(h: Harness) -> None:
    big = CALC["calc/prices.py"] + "\n" + "\n".join(f"def helper_{i}(value):\n    return value + {i}\n" for i in range(330))
    m = h.model(PLAN, FIX, config={"max_context": 8192})
    spec = "# Discount\n\n" + "\n".join(f"- discounted must handle case {i} as before" for i in range(60)) + "\n- discounted never returns a negative price\n"
    run = await h.go(await h.settle(h.create(h.project({**CALC, "calc/prices.py": big}), spec=spec)))
    assert run["state"] == "AWAITING_PATCH_APPROVAL"
    assert all("must handle case 7 " in r.messages[1]["content"] for r in m.requests)


async def test_c1_a_run_stops_if_not_even_a_short_version_fits(h: Harness) -> None:
    h.model(PLAN, config={"max_context": 1500})
    run = await h.settle(h.create(h.project(), "Do it. " * 120, spec=LONG, criteria=["x " * 200]))
    assert run["state"] == "BLOCKED" and run["reason_code"] == "context_too_small"


async def test_c1_the_model_can_read_the_rest_of_the_specification(h: Harness) -> None:
    ask = ['<<<CALL read_spec {"section": "introduction", "part": 2}>>>', '<<<CALL read_spec {"section": "nothing like that"}>>>']
    m = h.model(PLAN, *ask, FIX, config={"max_context": 8192})
    run = await h.go(await h.settle(h.create(h.project(), spec=LONG)))
    assert run["state"] == "AWAITING_PATCH_APPROVAL"
    assert "part 2 of" in m.requests[2].messages[-1]["content"] and "Rule 9" in m.requests[2].messages[-1]["content"]


# ---- secrets ------------------------------------------------------------------------------------------------------------
async def test_a6_a_part_of_a_file_does_not_show_a_part_of_a_key(h: Harness) -> None:
    code = "import os\n\nKEY = '''\n" + KEY + "\n'''\n\n\ndef connect(user, password='hunter2-Secret-99'):\n    return user\n"
    ask = ['<<<CALL read_file {"path": "calc/keys.py", "start_line": 5, "end_line": 14}>>>', '<<<CALL search_text {"query": "MIIE"}>>>',
           '<<<CALL find_symbol {"name": "connect"}>>>', '<<<CALL find_symbol {"name": "KEY"}>>>']
    m = h.model(PLAN, *ask, FIX)
    run = await h.go(await h.settle(h.create(h.project({**CALC, "calc/keys.py": code}), files=["calc/keys.py"])))
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert "MIIEA" not in sent(m) and "hunter2" not in sent(m) and "def connect(user" in sent(m)


async def test_a11_a_secret_in_the_task_is_hidden_from_models_events_and_reports(h: Harness) -> None:
    printing = CALC["tests/test_prices.py"].replace("assert discounted", f'print("token {TOKEN}")\n    assert discounted')
    m = h.model(PLAN, FIX.replace("price * percent / 100", "percent * 3"), FIX.replace("price - percent\n", "price - percent * 3\n"))
    run = await h.settle(h.create(h.project({**CALC, "tests/test_prices.py": printing}), f"Use the token {TOKEN} for the discount.", spec=f"# Rules\n\nThe token is {TOKEN}.\n",
                                  criteria=[f"works with {TOKEN}"], restrictions=[f"never print {TOKEN}"]))
    assert run["options"]["hidden_values"]
    run = await h.go(await h.go(run), **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 3
    assert TOKEN not in sent(m) and "for the discount" in sent(m)
    assert TOKEN not in json.dumps(h.agent.events(h.user, run["id"])) and TOKEN not in h.agent.report(h.user, run["id"])
    assert TOKEN not in json.dumps([i["evidence"] for i in run["items"]])


# ---- who receives it --------------------------------------------------------------------------------------------------------
async def test_a3_a_stricter_project_stops_a_retry(h: Harness) -> None:
    p = h.project()
    busy = ProviderError(ErrorCode.UNAVAILABLE, "busy", provider_id="coder", retry_after_s=0.3)
    m = h.model(busy, PLAN, locality="cloud")
    run = h.create(p)
    t = asyncio.create_task(h.agent.engine.drive(run["id"]))
    async with asyncio.timeout(10):
        while not m.requests:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    h.ctx.db.execute("UPDATE projects SET classification='local_only' WHERE id=?", (p["id"],))
    await t
    run = h.agent.get(h.user, run["id"])
    assert run["state"] == "BLOCKED" and run["reason_code"] == "provider" and len(m.requests) == 1


async def test_a4_a_stricter_project_stops_a_review_between_two_requests(ctx) -> None:
    ctx.orchestrator.start()
    h = Harness(ctx)
    h.agent.engine._loop_ref = asyncio.get_running_loop()
    p = h.project()
    h.model(PLAN, FIX)
    ann = h.model(findings(ROUNDING), findings(ROUNDING), name="ann", first_token_delay_s=0.3, locality="cloud")
    bob = h.model(findings(ROUNDING), findings(ROUNDING), name="bob", first_token_delay_s=0.3, locality="cloud")
    run = await h.settle(h.create(p, review={"enabled": True, "reviewers": [{"provider_id": "ann"}, {"provider_id": "bob"}]}))
    run = h.decide(await h.go(run), **RUN)
    t = asyncio.create_task(h.agent.engine.drive(run["id"]))
    async with asyncio.timeout(20):
        while not ann.requests and not bob.requests:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    before = len(ann.requests) + len(bob.requests)
    ctx.db.execute("UPDATE projects SET classification='local_only' WHERE id=?", (p["id"],))
    await asyncio.wait_for(t, 40)
    assert len(ann.requests) + len(bob.requests) == before
    await ctx.agent.aclose()
    await ctx.orchestrator.aclose()


async def test_a5_a_notebook_job_follows_the_present_class_of_the_project(h: Harness) -> None:
    from fastapi.testclient import TestClient

    notebook(h.ctx)
    p = h.project()
    run = await h.settle(h.create(p, provider="nb"))
    url = f"/api/batch/jobs/{run['notebook']['id']}/file"
    with TestClient(create_app(h.ctx, background=False), base_url="http://testserver") as client:
        client.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"})
        assert client.get(url).status_code == 200
        h.ctx.db.execute("UPDATE projects SET classification='local_only' WHERE id=?", (p["id"],))
        r = client.get(url)
        assert r.status_code == 409 and "local_only" in r.json()["detail"] and "price" not in r.text


def test_a10_a_hidden_working_copy_cannot_be_reviewed_through_the_older_route(ctx, client) -> None:
    h = Harness(ctx)
    ann = install(ctx, "ann", [findings(ROUNDING)] * 4)
    h.model(PLAN, FIX)
    p = h.project()
    run = asyncio.run(_to_plan(h, p))
    copy_id = ctx.db.scalar("SELECT copy_id FROM agent_runs WHERE id=?", (run["id"],))
    client.get("/api/workflows")
    body = {"workflow_id": ctx.db.scalar("SELECT id FROM workflows WHERE builtin=1 LIMIT 1"), "paths": ["calc/prices.py"]}
    r = client.post("/api/workflow-runs", json={"project_id": copy_id, **body})
    assert r.status_code in (403, 404, 409) and not ann.requests, r.text
    r = client.post("/api/workflow-runs", json={"project_id": p["id"], **body})
    assert r.status_code == 200, r.text  # the same request for the project itself


async def _to_plan(h: Harness, project: dict[str, Any]) -> dict[str, Any]:
    return await h.settle(h.create(project))


# ---- the conversation of a step -----------------------------------------------------------------------------------------------
async def test_c8_a_file_that_was_taken_out_to_save_space_is_shown_again(h: Harness) -> None:
    files = dict(CALC)
    for n in range(4):
        files[f"big/m{n}.py"] = "".join(f"value_{n}_{i} = {i}  # some comment text that makes the line longer\n" for i in range(110))
    ask = [f'<<<CALL read_file {{"path": "big/m{n}.py"}}>>>' for n in (0, 1, 2, 3, 0)]
    m = h.model(PLAN, *ask, FIX, config={"max_context": 12000})
    run = await h.go(await h.settle(h.create(h.project(files))))
    assert run["state"] == "AWAITING_PATCH_APPROVAL"
    last = m.requests[-1].messages
    assert "value_0_5 = 5" in last[-1]["content"], last[-1]["content"][:200]


async def test_c11_a_step_that_is_already_done_can_be_reported(h: Harness) -> None:
    plan = json.loads(PLAN)
    plan["steps"].append({"title": "second", "description": "The same once more", "kind": "code", "files": ["calc/prices.py"], "depends_on": [1]})
    same = "SUMMARY: s\n<<<FILE README.md\n" + CALC["README.md"] + "FILE>>>\n"
    m = h.model(json.dumps(plan), FIX, same, DONE)
    run = await h.go(await h.settle(h.create(h.project())), command=TEST_COMMAND)
    run = await h.go(run, **RUN)
    assert "<<<CALL report_done" in m.requests[1].messages[0]["content"]
    assert "report_done" in m.requests[3].messages[-1]["content"]  # the answer to a change that changes nothing
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and [i["status"] for i in run["items"]] == ["verified", "unverified"]


async def test_the_failing_tests_of_the_project_are_shown_to_the_step_that_starts_with_them(h: Harness) -> None:
    m = h.model(PLAN, FIX)
    run = await h.go(await h.settle(h.create(h.project())), run_baseline=True, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL"
    text = m.requests[1].messages[1]["content"]
    assert "Tests that fail at the moment" in text and "assert 190 == 180" in text


async def test_the_format_example_names_a_real_file(h: Harness) -> None:
    m = h.model(PLAN, FIX, FIX)
    await h.go(await h.settle(h.create(h.project())))
    await h.go(await h.settle(h.create(h.project(), edit_format="blocks")))
    for r in m.requests[1:]:
        if "plan" not in r.messages[0]["content"][:30]:
            assert "path/of" not in r.messages[0]["content"] and "calc/prices.py" in r.messages[0]["content"]


async def test_c27_small_deviations_in_a_plan_cost_no_further_request(h: Harness) -> None:
    plan = {"understanding": "u", "confidence": 0.9, "steps": [
        {"title": "Correct it", "description": "d", "kind": "bugfix", "files": "calc/prices.py", "depends_on": None, "risk": "low"},
        {"title": "Test it", "description": "d", "kind": "test", "depends_on": "1"}]}
    m = h.model(json.dumps(plan))
    run = await h.settle(h.create(h.project()))
    assert run["plan"]["source"] == "model" and len(m.requests) == 1
    assert [(s["kind"], s["files"], s["depends_on"]) for s in run["plan"]["steps"]] == [("code", ["calc/prices.py"], []), ("tests", [], [1])]


# ---- history, memory, answers -----------------------------------------------------------------------------------------------------
async def test_c14_the_history_begins_with_the_newest_entries(h: Harness) -> None:
    from airag.agent.states import event

    h.model(PLAN)
    run = await h.settle(h.create(h.project()))
    for i in range(320):
        event(h.ctx.db, run["id"], "test", f"entry {i}")
    page = h.agent.events(h.user, run["id"])
    assert len(page) == 300 and page[-1]["message"] == "entry 319" and page == sorted(page, key=lambda e: e["id"])
    older = h.agent.events(h.user, run["id"], before=page[0]["id"])
    assert older[0]["type"] == "created" and older[-1]["id"] < page[0]["id"]


async def test_c17_a_command_that_the_user_confirmed_does_not_become_outdated(h: Harness) -> None:
    p = h.project({**CALC, "pyproject.toml": "[tool.pytest.ini_options]\n"})
    memory = h.agent.memory
    for confirmed in (False, True):
        h.model(PLAN, FIX)
        run = await h.go(await h.go(await h.go(await h.settle(h.create(p))), **RUN))
        assert run["result"]["applied"]
        h.ctx.workspace.write(p["id"], "calc/prices.py", CALC["calc/prices.py"])
        entry = next(e for e in memory.list(p["id"]) if e["kind"] == "command")
        if not confirmed:
            memory.update(p["id"], entry["id"], confirm=True)
    h.agent.briefing.refresh_memory(p["id"])
    entry = memory.get(p["id"], entry["id"])
    assert (entry["provenance"], entry["status"], entry["source_sha256"]) == ("user", "active", "")


async def test_c10_answers_are_kept_when_a_different_plan_is_asked_for(h: Harness) -> None:
    asking = json.loads(PLAN) | {"questions": ["Round to cents?"]}
    m = h.model(json.dumps(asking), PLAN)
    run = await h.settle(h.create(h.project()))
    question = next(n for n in run["notes"] if n["kind"] == "question")
    run = await h.go(run, "reject", note="Smaller, please", answers={question["id"]: "No, keep the fractions."})
    assert run["state"] == "AWAITING_PLAN_APPROVAL" and "keep the fractions" in m.requests[1].messages[1]["content"]


async def test_a1_a_hostile_answer_does_not_stop_the_server(h: Harness) -> None:
    """Other requests are answered while a long, degenerate answer is read (it is read in another thread, and in linear time)."""
    h.model(PLAN, *["SUMMARY " * 40_000] * 3)
    run = h.decide(await h.settle(h.create(h.project())))
    gaps, last, done = [], time.monotonic(), asyncio.Event()

    async def tick() -> None:
        nonlocal last
        while not done.is_set():
            await asyncio.sleep(0.01)
            gaps.append(time.monotonic() - last)
            last = time.monotonic()

    t = asyncio.create_task(tick())
    run = await h.settle(run)
    done.set()
    await t
    assert run["state"] == "BLOCKED" and max(gaps) < 2.0


async def test_a12_an_edited_approval_can_be_decided_after_a_restart(h: Harness, monkeypatch) -> None:
    from integration.test_agent_recovery import _restart

    class Crash(BaseException):
        pass

    h.model(PLAN, FIX)
    run = await h.go(await h.settle(h.create(h.project())))

    def crash(*a: Any, **k: Any) -> None:
        raise Crash

    monkeypatch.setattr(h.ctx.patches, "apply", crash)
    text = CALC["calc/prices.py"].replace("price - percent", "price * (1 - percent / 100)")
    with pytest.raises(Crash):
        h.decide(run, edits={"calc/prices.py": text}, **RUN)
    h2 = await _restart(h, FIX)
    run = await h2.settle(run["id"])
    if run["state"] in ("PAUSED", "BLOCKED"):
        run = await h2.settle(h2.agent.resume(h2.user, run["id"]))
    if run["state"] == "AWAITING_PATCH_APPROVAL":
        run = await h2.go(run, **RUN)
    if run["state"] == "AWAITING_EXECUTION_APPROVAL":
        run = await h2.go(run)
    assert run["state"] == "AWAITING_FINAL_APPROVAL", run["reason"]


async def test_a8_patterns_protect_what_they_seem_to_protect(h: Harness) -> None:
    for pattern in ("calc", "calc/", "./calc/prices.py", "calc/*", "CALC/prices.py", "**/prices.py"):
        h.model(PLAN, *[FIX] * 3)
        run = await h.settle(h.create(h.project(), protected_paths=[pattern]))
        if run["state"] == "AWAITING_PLAN_APPROVAL":
            run = await h.go(run)
        assert run["state"] == "BLOCKED", pattern
    with pytest.raises(AgentError):
        h.create(h.project(), protected_paths=["/etc/x"])
