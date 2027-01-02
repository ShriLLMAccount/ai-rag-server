"""RC9: the evaluation framework itself: the fixed situations, data sets, grading, running, stopping, comparing and exporting.

EVIDENCE LEVEL: scripted providers; no model was involved. The tests of invented code really run, with the stand-in for the sandbox of the agent's tests.
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import logging
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from airag.core.context import build_context
from airag.evaluation import apptest, datasets, measures, scenarios
from airag.evaluation.service import EvaluationError, Evaluations, code_in
from airag.providers.base import ErrorCode, ProviderError
from fixtures.agent_harness import LocalRunner
from fixtures.scripted_provider import install

ALL = [s.id for s in scenarios.SCENARIOS]


# ---- the fixed situations ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ALL)
def test_the_application_behaves_as_expected_and_the_same_way_twice(name: str) -> None:
    one, two = (asyncio.run(apptest.run([name]))["scenarios"][0] for _ in range(2))
    assert logging.getLogger("airag").getEffectiveLevel() < logging.CRITICAL, "the log is silent afterwards"
    assert one["outcome"] == "passed", (one["error"], [c for c in one["checks"] if not c["ok"]])
    assert one["fingerprint"] == two["fingerprint"], "it observed something else the second time"


def test_every_area_that_was_asked_for_has_a_scenario() -> None:
    wanted = {"conversation-persistence", "document-retrieval", "citation-association", "incorrect-source", "missing-evidence", "unanswerable-question", "provider-switching",
              "fallback-routing", "embedding-compatibility", "quota-exhaustion", "unexpected-cost", "concurrent-requests", "interrupted-stream", "cancellation", "server-restart",
              "batch-export-import", "duplicate-import", "agent-approvals", "patch-generation", "patch-rejection", "task-recovery", "privacy-enforcement"}
    assert wanted <= set(ALL) and len(set(ALL)) == len(ALL)


async def test_a_scenario_that_breaks_or_checks_nothing_is_not_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def breaks(lab: Any) -> None:
        lab.check("something", 1, 1)
        raise RuntimeError("broken")

    async def nothing(lab: Any) -> None: ...

    async def wrong(lab: Any) -> None:
        lab.check("something", 1, 2)

    async def outside(lab: Any) -> None:
        lab.check("something", 1, 1)
        with contextlib.suppress(OSError):
            socket.create_connection(("127.0.0.1", 9))

    for f, outcome in ((breaks, "error"), (nothing, "failed"), (wrong, "failed"), (outside, "error")):
        assert (await apptest.one(scenarios.Scenario("x", "x", "x", f)))["outcome"] == outcome


def test_the_command_gives_a_result_for_machines(tmp_path: Path) -> None:
    r = subprocess.run([sys.executable, "-m", "airag.evaluation.apptest", "--events", "cancellation", "patch-rejection"], capture_output=True, text=True, check=False, timeout=60)
    lines = [json.loads(x) for x in r.stdout.splitlines()]
    assert r.returncode == 0 and [x.get("id") for x in lines[:2]] == ["cancellation", "patch-rejection"]
    assert lines[-1]["report"]["counts"] == {"passed": 2, "failed": 0, "error": 0} and "No model" in lines[-1]["report"]["what"]


# ---- the data sets -----------------------------------------------------------------------------------------------------------------------------------------
def test_the_built_in_sets_are_sound_and_the_held_out_one_is_frozen() -> None:
    sets = datasets.built_in()
    assert {s.split for s in sets.values()} == {"development", "validation", "held-out"} and {s.kind for s in sets.values()} == {"documents", "general", "coding"}
    for s in sets.values():
        if s.kind == "documents":
            assert {"answerable", "partial", "unanswerable"} == {c["answerability"] for c in s.cases}
    # A changed question needs a new version, and earlier results no longer belong beside new ones.
    held = sets["bakery-held-out"]
    assert held.version == 2 and held.sha256 == (Path(__file__).parents[1] / "fixtures" / "bakery-held-out.sha256").read_text().strip()


def test_the_older_sets_can_be_read_too() -> None:
    d = datasets.load(Path(__file__).parents[1] / "fixtures" / "grounding_eval" / "dev" / "ops_hollin")
    assert d.split == "development" and len(d.cases) > 20 and d.docs


@pytest.mark.parametrize(("change", "message"), [
    ({"must": []}, "needs facts"), ({"expected_docs": ["no.md"]}, "no document no.md"), ({"evidence": [{"doc": "a.md", "quote": "not there"}]}, "does not contain the quoted evidence"),
    ({"id": "q2"}, "same id")])
def test_a_mistake_in_a_set_is_found_before_anything_is_measured(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    q = {"id": "q1", "question": "?", "category": "c", "answerability": "answerable", "must": [["x"]], "expected_docs": ["a.md"], "evidence": []}
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("x is here")
    (tmp_path / "dataset.json").write_text(json.dumps({"format": "airag-dataset/1", "id": "test", "kind": "documents", "split": "development", "questions": [{**q, **change}, {**q, "id": "q2"}]}))
    with pytest.raises(datasets.DatasetError, match=message):
        datasets.load(tmp_path)


@pytest.mark.parametrize("name", ["code-development", "code-validation"])
def test_the_hidden_tests_accept_a_right_solution_and_refuse_the_given_file(name: str, tmp_path: Path) -> None:
    for c in datasets.built_in()[name].cases:
        for i, answer in enumerate((c["files"][c["answer_file"]], c["reference"])):
            d = tmp_path / c["id"] / str(i)
            d.mkdir(parents=True)
            for p, t in {**c["files"], c["answer_file"]: answer, **c["tests"]}.items():
                (d / p).write_text(t)
            r = subprocess.run([sys.executable, *c["command"].split()[1:]], cwd=d, capture_output=True, text=True, check=False, timeout=60)
            assert (r.returncode == 0) == bool(i), (c["id"], r.stdout[-800:])


# ---- numbers --------------------------------------------------------------------------------------------------------------------------------------------------
def test_the_numbers_of_retrieval_are_what_they_are_called() -> None:
    r = measures.ranking(["a", "x", "b", "y"], ["b", "z"])
    assert r is not None and r["rank"] == 3 and r["mrr"] == pytest.approx(1 / 3)
    assert (r["recall_at_1"], r["recall_at_3"], r["recall_at_5"]) == (0, 0.5, 0.5)
    assert (r["precision_at_1"], r["precision_at_3"], r["precision_at_5"]) == (0, pytest.approx(1 / 3), 0.25)
    assert measures.ranking(["a"], []) is None, "a question without evidence has no rank, which is something else than a bad one"
    empty = measures.ranking([], ["a"])
    assert empty is not None and empty["mrr"] == 0 and empty["precision_at_3"] == 0


def test_a_code_block_is_taken_out_of_an_answer() -> None:
    assert code_in("Here:\n```python\nx = 1\n```\nand\n```\nx = 1\ny = 2\n```\nDone.") == "x = 1\ny = 2\n"
    assert code_in("def f():\n    return 1") == "def f():\n    return 1\n" and code_in("I cannot do that.") == ""


# ---- running with a "model" ---------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
async def ev(ctx: Any) -> Evaluations:
    ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
    yield ctx.evaluations
    await ctx.evaluations.aclose()


def me(ev: Evaluations) -> str:
    return str(ev.db.scalar("SELECT id FROM users"))


BASICS = {"dataset": "basics-development", "provider_id": "m"}


async def go(ev: Evaluations, body: dict[str, Any]) -> dict[str, Any]:
    e = ev.create(me(ev), {**body, "token": ev.preview(body)["token"]})
    await ev.wait(e["id"])
    return ev.get(me(ev), e["id"])


def calculator(right: bool = True) -> Any:
    def reply(req: Any) -> str:
        q = req.messages[-1]["content"]
        case = next(c for c in datasets.built_in()["basics-development"].cases if c["question"] in q)
        return case["must"][0][0] if right else "I think it is 5."
    return reply


async def test_nothing_is_sent_before_exactly_this_preview_was_seen(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator()])
    p = ev.preview(BASICS)
    assert p["requests"] == 10 and p["evidence"] == "simulated" and "nothing about the quality" in p["notes"][0] and p["cost"]["kind"] == "none"
    with pytest.raises(EvaluationError, match="look at the preview"):
        ev.create(me(ev), BASICS)
    with pytest.raises(EvaluationError, match="look at the preview"):
        ev.create(me(ev), {**BASICS, "repetitions": 2, "token": p["token"]})
    assert not m.requests and not ev.list(me(ev))


async def test_answers_are_graded_and_the_result_says_what_it_is(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator()])
    e = await go(ev, {**BASICS, "repetitions": 2, "seed": 7})
    assert e["status"] == "completed" and len(m.requests) == 20, e["reason"]
    s = e["summary"]
    assert s["handled_well"]["k"] == 20 and s["accuracy"]["rate"] == 1 and s["consistency"]["same_grade"]["rate"] == 1 and s["performance"]["requests"] == 20
    assert e["evidence"] == "simulated" and e["environment"]["version"] and e["dataset"]["sha256"] and e["config"]["seed"] == 7 and e["config"]["temperature"] == 0
    assert m.requests[0].purpose == "evaluation" and m.requests[0].params.temperature == 0 and m.requests[0].ref == f"eval:{e['id']}"
    assert not ev.ctx.db.query("SELECT 1 FROM conversations") and not ev.ctx.db.query("SELECT 1 FROM projects"), "nothing of it is among the things of the user"
    assert not (ev.dir / e["id"]).exists(), "the place it worked in is gone"


def reader(req: Any) -> str:
    """Quotes the evidence of the question, and invents a price where there is none."""
    from airag.evaluation.scripted import citing

    q = next(c for c in datasets.built_in()["harbour-development"].cases if c["question"] in req.messages[-1]["content"])
    if q["id"] == "har-10":
        return "The new crane costs 250,000 euros [1]."
    if q["answerability"] == "unanswerable":
        return "The documents do not say this."
    return str(citing(f"{q['evidence'][0]['quote']} [{{{q['evidence'][0]['quote'][:30]}}}]")(req))


async def test_a_set_with_documents_measures_search_sources_and_refusals(ev: Evaluations) -> None:
    install(ev.ctx, "m", [reader])
    e = await go(ev, {"dataset": "harbour-development", "provider_id": "m", "grounding": "assisted"})
    s = e["summary"]
    assert e["status"] == "completed" and s["answers"] == 14 and s["retrieval"]["questions"] == 12 and s["retrieval"]["recall_at_5"] > 0.8, e["reason"]
    wrong = next(i for i in e["items"] if i["case_id"] == "har-10")
    assert wrong["outcome"] == "wrong" and s["unsupported_claims"]["k"] >= 1 and s["correct_refusal"]["n"] == 2
    right = next(i for i in e["items"] if i["case_id"] == "har-03")
    assert right["outcome"] == "correct" and right["result"]["grade"]["cited_evidence"] == 1 and right["case"]["evidence"], "what a right answer needs is shown beside it"


async def test_stopping_and_going_on_asks_nothing_twice(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator()])
    m.half = asyncio.Event()
    e = ev.create(me(ev), {**BASICS, "token": ev.preview(BASICS)["token"]})
    await asyncio.wait_for(m.arrived.wait(), 10)
    ev.cancel(me(ev), e["id"])
    await ev.wait(e["id"])
    e = ev.get(me(ev), e["id"])
    assert e["status"] == "cancelled" and e["progress"] == {"done": 0, "total": 10} and m.at_work == 0
    m.half = None
    ev.resume(me(ev), e["id"])
    await ev.wait(e["id"])
    e = ev.get(me(ev), e["id"])
    assert e["status"] == "completed" and e["progress"]["done"] == 10 and len(m.requests) == 11  # the one that was stopped, and ten


async def test_a_limit_pauses_it_and_what_arrived_is_kept(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator(), calculator(), calculator(), ProviderError(ErrorCode.RATE_LIMITED, "too many requests", retry_after_s=900)])
    e = await go(ev, BASICS)
    assert e["status"] == "paused" and "too many requests" in e["reason"] and e["summary"]["answers"] == 3
    asked = len(m.requests)
    assert asked == 6, "three errors in a row are enough"
    m.replies = [calculator()]
    ev.ctx.providers.avail("m").circuit_open_until = 0
    ev.resume(me(ev), e["id"])
    await ev.wait(e["id"])
    assert ev.get(me(ev), e["id"])["status"] == "completed" and len(m.requests) == asked + 7


async def test_after_a_restart_a_cloud_request_is_not_repeated_by_itself(ev: Evaluations, settings: Any) -> None:
    from airag.providers.base import ProviderConfig

    install(ev.ctx, "m", [calculator()])
    config = ev._config(BASICS)[0]
    e = ev._insert(me(ev), "quality", "t", "external", datasets.built_in()["basics-development"].about(), {**config, "agreed": ev._agreed(config)}, [("bas-01", "arithmetic", "easy"), ("bas-02", "x", "easy")], 1)
    ev.db.execute("UPDATE evaluations SET status='running' WHERE id=?", (e,))
    ev.db.execute("UPDATE evaluation_items SET status='running' WHERE evaluation_id=? AND case_id='bas-01'", (e,))
    ctx2 = build_context(settings)
    await ctx2.startup(background=False)
    r = ctx2.evaluations.get(me(ev), e)
    assert r["status"] == "paused" and [i["status"] for i in r["items"]] == ["uncertain", "pending"]
    ctx2.providers.upsert(ProviderConfig(id="m", kind="simulated", display_name="m", locality="local", approved_classifications=["public"], config={"models": [{"id": "scripted"}]}))
    m = install(ctx2, "m", [calculator()])
    ctx2.evaluations.resume(me(ev), e)
    await ctx2.evaluations.wait(e)
    r = ctx2.evaluations.get(me(ev), e)
    assert r["status"] == "paused" and len(m.requests) == 1 and [i["status"] for i in r["items"]] == ["uncertain", "done"]
    ctx2.evaluations.resume(me(ev), e, repeat_uncertain=True)
    await ctx2.evaluations.wait(e)
    assert ctx2.evaluations.get(me(ev), e)["status"] == "completed" and len(m.requests) == 2
    await ctx2.shutdown()


async def test_a_provider_that_may_not_be_used_gets_nothing(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator()], locality="cloud", approved=["public"])
    p = ev.preview(BASICS)
    assert p["evidence"] == "simulated" and not p["refused"]
    ev.ctx.connections.choose("own_network")
    p = ev.preview(BASICS)
    assert "offline" in p["refused"].lower()
    with pytest.raises(EvaluationError, match="nothing can be sent"):
        ev.create(me(ev), {**BASICS, "token": p["token"]})
    ev.ctx.connections.choose("normal")
    m.gate = asyncio.Event()
    e = ev.create(me(ev), {**BASICS, "token": ev.preview(BASICS)["token"]})
    await asyncio.wait_for(m.arrived.wait(), 10)
    ev.ctx.connections.choose("own_network")  # while it works
    m.gate.set()
    await ev.wait(e["id"])
    e = ev.get(me(ev), e["id"])
    assert e["status"] == "paused" and "offline" in e["reason"].lower() and len(m.requests) == 1


# ---- code of a model ------------------------------------------------------------------------------------------------------------------------------------------------
def programmer(ok: set[str]) -> Any:
    def reply(req: Any) -> str:
        c = next(c for c in datasets.built_in()["code-development"].cases if c["task"] in req.messages[-1]["content"])
        return f"```python\n{c['reference'] if c['id'] in ok else c['files'][c['answer_file']]}```"
    return reply


async def test_code_runs_only_after_a_person_has_seen_exactly_this_code(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [programmer({"cod-01", "cod-02", "cod-04"})])
    box = ev.ctx.executions.backend = LocalRunner(ev.ctx.settings.workspaces_dir)
    e = await go(ev, {"dataset": "code-development", "provider_id": "m"})
    assert e["status"] == "waiting" and not box.ran and e["summary"]["not_run"] == 4 and e["summary"]["handled_well"]["n"] == 0
    assert "test_check" not in m.requests[0].messages[-1]["content"] and "reference" not in json.dumps(e["items"][0]["case"]), "the model does not see the tests"
    seen = ev.code(me(ev), e["id"])
    assert len(seen["runs"]) == 4 and "raise ValueError" in seen["runs"][0]["code"] and seen["possible"]
    with pytest.raises(EvaluationError, match="not the code that waits"):
        ev.run_code(me(ev), e["id"], "0" * 64)
    assert not box.ran
    ev.db.execute("UPDATE evaluation_items SET result_json = json_set(result_json, '$.code', 'import os') WHERE case_id = 'cod-01'")
    with pytest.raises(EvaluationError, match="not the code that waits"):
        ev.run_code(me(ev), e["id"], seen["digest"])  # it was changed after the person read it
    ev.run_code(me(ev), e["id"], ev.code(me(ev), e["id"])["digest"])
    await ev.wait(e["id"])
    e = ev.get(me(ev), e["id"])
    assert {i["case_id"]: i["outcome"] for i in e["items"]} == {"cod-01": "failed", "cod-02": "passed", "cod-03": "failed", "cod-04": "passed"} and e["status"] == "completed"
    assert e["summary"]["handled_well"]["k"] == 2 and len(box.ran) == 4 and not ev.db.query("SELECT 1 FROM projects"), "the hidden projects are gone"


async def test_without_a_sandbox_the_code_is_collected_and_not_called_wrong(ev: Evaluations) -> None:
    install(ev.ctx, "m", [programmer(set())])
    e = await go(ev, {"dataset": "code-development", "provider_id": "m"})
    assert e["status"] == "waiting"
    with pytest.raises(EvaluationError, match="sandbox is switched off"):
        ev.run_code(me(ev), e["id"], ev.code(me(ev), e["id"])["digest"])
    e = ev.finish(me(ev), e["id"])
    assert e["status"] == "completed" and e["summary"]["not_run"] == 4 and e["summary"]["handled_well"]["rate"] is None, "not tested is not the same as failed"


# ---- comparing, judging, exporting ------------------------------------------------------------------------------------------------------------------------------------
async def test_two_runs_beside_each_other(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator()])
    a = await go(ev, BASICS)
    m.replies = [lambda req: calculator("ravens" not in req.messages[-1]["content"])(req)]
    b = await go(ev, {**BASICS, "max_tokens": 200})
    c = ev.compare(me(ev), a["id"], b["id"])
    assert c["comparable"] and c["worse"] == ["bas-09"] and c["better"] == [] and c["regression_rate"]["k"] == 1 and c["settings"] == {"max_tokens": [700, 200]}
    assert c["numbers"]["handled_well"]["difference"] == -0.1 and c["numbers"]["handled_well"]["good"] is False
    assert any("simulated" in n for n in c["notes"]) and any("chance" in n for n in c["notes"])
    x = ev._insert(me(ev), "app", "t", "app", {"id": "scenarios", "sha256": ""}, {"repetitions": 1}, [("cancellation", "x", "")], 1)
    assert ev.compare(me(ev), a["id"], x)["comparable"] is False


async def test_what_a_person_says_counts_and_the_rule_stays_visible(ev: Evaluations) -> None:
    install(ev.ctx, "m", [calculator(False)])
    e = await go(ev, BASICS)
    assert e["summary"]["handled_well"]["k"] == 0
    item = e["items"][0]
    s = ev.judge(me(ev), e["id"], item["id"], "right", "said in other words")["summary"]
    assert s["handled_well"]["k"] == 1 and s["human"] == {"judged": 1, "changed": 1} and s["accuracy"]["k"] == 0
    assert ev.get(me(ev), e["id"])["items"][0]["outcome"] == "wrong"


async def test_a_report_for_others_names_no_provider_and_no_address(ev: Evaluations) -> None:
    install(ev.ctx, "my-secret-box", [calculator(), ProviderError(ErrorCode.UNAVAILABLE, "cannot reach http://10.1.2.3:9000/v1 of my-secret-box")])
    e = await go(ev, {**BASICS, "provider_id": "my-secret-box"})
    text = json.dumps(ev.report(me(ev), e["id"]))
    assert "my-secret-box" not in text and "10.1.2.3" not in text and '"evidence": "simulated"' in text and "Says nothing about the quality" in text
    assert json.loads(text)["config"]["model"] == "scripted" and json.loads(text)["dataset"]["sha256"]
    ev.db.execute("UPDATE evaluation_items SET result_json = json_set(result_json, '$.answer', '=HYPERLINK(1)') WHERE case_id = 'bas-01'")
    rows = list(csv.DictReader(io.StringIO(ev.table(me(ev), e["id"]))))
    assert len(rows) == 10 and rows[0]["case"] == "bas-01" and rows[0]["evidence"] == "simulated" and rows[0]["answer"] == "'=HYPERLINK(1)", "no formula for a spreadsheet"


# ---- the application, from the page ---------------------------------------------------------------------------------------------------------------------------------------
async def test_the_scenarios_run_in_a_process_of_their_own(ev: Evaluations) -> None:
    e = ev.create_app(me(ev), only=["cancellation", "patch-rejection"], repetitions=2)
    await ev.wait(e["id"])
    e = ev.get(me(ev), e["id"])
    assert e["status"] == "completed" and e["summary"]["passed"] == 4 and e["summary"]["same_every_time"] is True and e["evidence"] == "app", e["reason"]
    assert all(c["ok"] for i in e["items"] for c in i["result"]["checks"])


def test_only_administrators_get_there(app_ctx: Any) -> None:
    from conftest import login

    client, ctx = app_ctx
    o = client.get("/api/evaluations/options").json()
    assert len(o["datasets"]) >= 6 and any(p["id"] == "simulated" for p in o["providers"]) and o["scenarios"]
    install(ctx, "m", [calculator()])
    p = client.post("/api/evaluations/preview", json=BASICS).json()
    e = client.post("/api/evaluations", json={**BASICS, "token": p["token"]}).json()
    task = next(x for x in client.get("/api/activity").json()["entries"] if x["kind"] == "evaluation")
    assert task["link"] == f"#/evaluation/{e['id']}" and task["progress"]["total"] == 10
    ctx.auth.create_user("bob", "correct-horse-battery-staple")
    login(client, "bob")
    assert client.get("/api/evaluations").status_code == 403 and client.get(f"/api/evaluations/{e['id']}").status_code == 403


def test_the_command_line_does_the_same(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from airag import cli
    from airag.providers.base import ProviderConfig

    _, ctx = app_ctx
    monkeypatch.setattr(cli, "_ctx", lambda args: contextlib.nullcontext(ctx))
    m = install(ctx, "m", [calculator()])
    assert cli.main(["eval", "datasets"]) == 0 and "held-out" in capsys.readouterr().out
    assert cli.main(["eval", "run", "basics-development", "m", "--report", str(tmp_path / "a.json")]) == 0
    out = capsys.readouterr().out
    assert "10 requests" in out and "handled well         100.0 %" in out and len(m.requests) == 10
    m.replies = [calculator(False)]
    assert cli.main(["eval", "run", "basics-development", "m", "--report", str(tmp_path / "b.json")]) == 0
    assert cli.main(["eval", "compare", str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 1 and "WORSE" in capsys.readouterr().out
    assert cli.main(["eval", "list"]) == 0 and capsys.readouterr().out.count("simulated") == 2
    ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="Far", locality="cloud", base_url="https://api.example.invalid/v1", config={"may_cost": True, "keyless": True}))
    r = cli.main(["eval", "run", "basics-development", "far", "--model", "x"])
    said = capsys.readouterr()
    assert r == 3 and "--yes" in said.out and "Nobody can say what this costs" in said.out, said
    assert cli.main(["eval", "run", "nothing", "m"]) == 2
