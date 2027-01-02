"""RC9: reviews by several models. What is reported, what the application can check about it, and what a review may cost.

EVIDENCE LEVEL: scripted and simulated providers and simulated HTTP inside this process. No model read anything, so nothing here says how good the findings of
a real model are.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from airag.orchestration import findings as F
from airag.orchestration.runner import after_patch, parse_findings
from airag.providers.base import ErrorCode, ProviderError
from fixtures.scripted_provider import install
from integration.test_rc9_costs import PAID, Server, add

APP = """import sqlite3


def total(prices, count):
    return sum(prices) / count


def find(db, name):
    return db.execute("SELECT * FROM users WHERE name = '" + name + "'")
"""
DIVISION = {"title": "Division by zero in total", "severity": "high", "file": "app.py", "line": 5, "quote": "return sum(prices) / count", "observed": "count = 0 raises",
            "expected": "0 for no prices", "reproduction": "total([], 0)", "test": "assert total([], 0) == 0", "remediation": "Handle count == 0", "confidence": "high"}
INJECTION = {"title": "SQL injection in find", "severity": "critical", "file": "app.py", "line": 9, "quote": "WHERE name = '\" + name", "observed": "name becomes SQL",
             "expected": "a parameter", "reproduction": "name = \"' OR 1=1\"", "test": "", "remediation": "Use ?", "confidence": "medium"}
INVENTED = {"title": "Password is written to the log", "severity": "critical", "file": "app.py", "line": 40, "quote": "log.info(password)", "observed": "", "expected": "",
            "reproduction": "", "test": "", "remediation": "", "confidence": "high"}


def answer(*found: dict[str, Any], verdicts: list[dict[str, str]] | None = None) -> str:
    return "Here it is.\n```json\n" + json.dumps({"findings": list(found), "summary": "", **({"verdicts": verdicts} if verdicts is not None else {})}) + "\n```"


def definition(*reviewers: Any, cross: bool = False, synth: str = "", **budget: Any) -> dict[str, Any]:
    roles = ("code_reviewer", "security_auditor", "adversarial_reviewer", "test_generator")
    rows = [{"key": f"r{i + 1}", "role": roles[i % 4], **({"provider_id": r} if isinstance(r, str) else r)} for i, r in enumerate(reviewers)]
    stages: list[dict[str, Any]] = [{"name": "independent", "type": "independent", "reviewers": rows}]
    if cross:
        stages.append({"name": "second", "type": "cross_review"})
    if synth:
        stages.append({"name": "sum", "type": "synthesize", "reviewer": {"key": "s", "role": "final_synthesizer", "provider_id": synth}})
    return {"stages": stages, "budget": {"max_model_requests": 20, "max_attempts_per_step": 1, **budget}}


class World:
    def __init__(self, client: Any, ctx: Any) -> None:
        self.client, self.ctx = client, ctx
        self.project = client.post("/api/projects", json={"name": "shop", "classification": "public"}).json()["id"]
        self.write("app.py", APP)

    def write(self, path: str, text: str) -> None:
        assert self.client.put(f"/api/projects/{self.project}/files/content", json={"path": path, "content": text}).status_code == 200

    def body(self, d: dict[str, Any], **kw: Any) -> dict[str, Any]:
        return {"definition": d, "project_id": self.project, "paths": ["app.py"], "classification": "public", **kw}

    def go(self, run_id: str) -> dict[str, Any]:
        self.client.portal.call(self.ctx.orchestrator.run_to_completion, run_id)
        return self.client.get(f"/api/workflow-runs/{run_id}").json()

    def review(self, d: dict[str, Any], **kw: Any) -> dict[str, Any]:
        r = self.client.post("/api/workflow-runs", json=self.body(d, **kw))
        assert r.status_code == 200, r.text
        return self.go(r.json()["id"])


@pytest.fixture
def world(app_ctx: Any) -> World:
    client, ctx = app_ctx
    ctx.orchestrator._loop = lambda: None  # the tests drive every review themselves
    return World(client, ctx)


# --- findings ------------------------------------------------------------------------------------------------------------
def test_a_finding_keeps_everything_that_a_reviewer_says(world: World) -> None:
    a = install(world.ctx, "ann", [answer(DIVISION)])
    run = world.review(definition("ann"))
    f = run["joined"][0]
    assert {k: f[k] for k in ("observed", "expected", "reproduction", "test", "remediation", "confidence")} == {
        k: DIVISION[k] for k in ("observed", "expected", "reproduction", "test", "remediation", "confidence")}
    report = world.client.get(f"/api/workflow-runs/{run['id']}/report").text
    for word in ("Observed", "Expected", "How to reproduce: total([], 0)", "Proposed regression test: assert total([], 0) == 0", "Confidence, in the words of the model: high"):
        assert word in report
    asked = a.prompt_text()
    assert "a regression test that would fail now" in asked and "UNTRUSTED DATA" in asked


def test_a_quotation_is_looked_up_and_an_invented_one_is_called_that(world: World) -> None:
    install(world.ctx, "ann", [answer({**DIVISION, "line": 77}, INVENTED)])
    run = world.review(definition("ann"))
    by = {f["title"]: f for f in run["joined"]}
    assert by[DIVISION["title"]]["check"] == {"state": "found", "file": "app.py", "line": 5} and by[DIVISION["title"]]["line"] == 5
    assert by[INVENTED["title"]]["check"]["state"] == "not_found"
    assert "does not stand in the reviewed files" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text


def test_the_place_in_a_patch_is_the_place_in_the_new_file() -> None:
    diff = "--- a/x.py\n+++ b/x.py\n@@ -10,3 +12,3 @@ def f():\n a = 1\n-b = 2\n+b = undefined_name\n c = 3\n--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
    files = after_patch(diff)
    assert list(files) == ["x.py"]
    seen = F.Material(files).look_up(F.whole({"title": "t", "file": "b/x.py", "quote": "+b = undefined_name"}))
    assert seen == {"state": "found", "file": "x.py", "line": 13}


def test_a_file_that_was_not_reviewed_and_a_quotation_from_another_one() -> None:
    m = F.Material({"a.py": "one = compute_first()\n", "b.py": "\ntwo = compute_second()\n"})
    assert m.look_up(F.whole({"file": "a.py", "quote": "two = compute_second()"})) == {"state": "elsewhere", "file": "b.py", "line": 2}
    assert m.look_up(F.whole({"file": "c.py"})) == {"state": "no_quote", "unknown_file": True}
    assert m.look_up(F.whole({"file": "a.py", "evidence": "Because `one = compute_first()` runs twice"}))["state"] == "found"
    assert F.Material({}).look_up(F.whole({"file": "a.py", "quote": "one = compute_first()"})) == {"state": "no_files"}


def test_an_answer_that_was_cut_off_still_counts_as_far_as_it_goes(world: World) -> None:
    whole = answer(DIVISION, INJECTION)
    cut = whole[:whole.index('"observed": "name becomes')]
    assert F.read(cut) is not None and F.read(cut)["cut"] and [f["title"] for f in parse_findings(cut) or []] == [DIVISION["title"]]  # type: ignore[index]
    install(world.ctx, "ann", [cut], finish_reason="length")
    run = world.review(definition("ann"))
    assert run["steps"][0]["info"]["cut"] and len(run["joined"]) == 1
    assert "cut off at its limit" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text


def test_an_answer_without_any_form_is_not_a_review_without_findings(world: World) -> None:
    install(world.ctx, "ann", ["The code looks fine to me."])
    run = world.review(definition("ann"))
    assert run["steps"][0]["findings"] is None and run["joined"] == []
    report = world.client.get(f"/api/workflow-runs/{run['id']}/report").text
    assert "no form that can be read" in report and "not a proof that there are none" in report


# --- duplicates and disagreement --------------------------------------------------------------------------------------------
def test_the_same_defect_in_other_words_is_one_finding_and_two_defects_stay_two(world: World) -> None:
    other = {**DIVISION, "title": "total() divides without a check, zero crashes it", "severity": "low", "line": 6, "quote": "", "evidence": "sum(prices) / count"}
    install(world.ctx, "ann", [answer(DIVISION, INJECTION)])
    install(world.ctx, "bob", [answer(other)])
    joined = world.review(definition("ann", "bob"))["joined"]
    assert [f["title"] for f in joined] == [INJECTION["title"], DIVISION["title"]]  # the most serious one first
    f = joined[1]
    assert [m["reviewer"] for m in f["members"]] == ["r1", "r2"] and f["models"] == 2 and f["severity"] == "high"
    assert f["disagreement"] == ["the severity: from high to low"]


def test_who_opens_a_running_review_does_not_take_away_a_finding(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Found in RC10D.2C: the page joins what one reviewer has said, the review joins everything and ends, and then the page stores its part."""
    from airag.orchestration import findings as F

    install(world.ctx, "ann", [answer(DIVISION)])
    install(world.ctx, "bob", [answer(INJECTION)])
    run = world.review(definition("ann", "bob"))
    db, rid = world.ctx.db, run["id"]
    late = dict(db.query("SELECT * FROM workflow_steps WHERE run_id = ? AND status = 'completed' ORDER BY reviewer_key DESC", (rid,))[0])
    db.execute("UPDATE workflow_steps SET status = 'running', findings_json = NULL WHERE id = ?", (late["id"],))  # one reviewer is still at work
    db.execute("DELETE FROM review_findings WHERE run_id = ?", (rid,))
    join, calls = F.consolidate, []

    def slowly(*a: Any, **k: Any) -> Any:
        found = join(*a, **k)
        calls.append(len(found))
        if len(calls) == 1:  # meanwhile the other answer arrives, and the review comes to its end
            db.execute("UPDATE workflow_steps SET status = 'completed', findings_json = ? WHERE id = ?", (late["findings_json"], late["id"]))
            world.ctx.orchestrator._consolidate(rid)
        return found

    monkeypatch.setattr(F, "consolidate", slowly)
    shown = world.client.get(f"/api/workflow-runs/{rid}").json()
    assert calls[0] == 1 and len(shown["joined"]) == 2 and len(world.ctx.orchestrator.findings(rid)) == 2


def test_similar_titles_in_different_places_are_not_joined() -> None:
    a, b = (F.whole({"title": "Missing check of the argument", "file": "a.py", "line": n, "quote": q}) for n, q in ((3, "def first(x):"), (90, "def ninth(y):")))
    assert not F.same(a, b)
    assert not F.same(a, {**a, "file": "b.py"})
    assert F.same(a, {**a, "line": None, "quote": ""})


def test_the_second_look_sees_numbers_and_no_names_and_its_verdict_is_kept(world: World) -> None:
    a = install(world.ctx, "ann", [answer(DIVISION), answer(verdicts=[])])
    b = install(world.ctx, "bob", [answer(INJECTION), answer(verdicts=[{"id": "A1", "verdict": "disputed", "reason": "count is never zero"}, {"id": "Z9", "verdict": "confirmed", "reason": ""}])])
    run = world.review(definition("ann", "bob", cross=True))
    second = b.prompt_text(1)
    assert '"id": "A1"' in second and "Reviewer A" in second and "ann" not in second and '"id": "B1"' not in second
    assert '"id": "B1"' in a.prompt_text(1)
    f = next(x for x in run["joined"] if x["title"] == DIVISION["title"])
    assert [(v["reviewer"], v["verdict"], v["reason"]) for v in f["verdicts"]] == [("r2", "disputed", "count is never zero")]
    assert f["disputed_by"] == 1 and f["disagreement"] == ["whether it is a defect at all"]
    assert "Disputed by r2 (bob/scripted, simulated): count is never zero" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text


def test_a_model_does_not_confirm_its_own_finding(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION), answer(INJECTION), answer(verdicts=[{"id": "B1", "verdict": "confirmed", "reason": ""}]),
                               answer(verdicts=[{"id": "A1", "verdict": "confirmed", "reason": ""}])])
    run = world.review(definition("ann", "ann", cross=True, max_parallel=1))
    assert [f["confirmed_by"] for f in run["joined"]] == [0, 0] and all(v["own"] for f in run["joined"] for v in f["verdicts"])
    assert run["independence"]["models"] == 1 and "their agreement says little" in " ".join(run["independence"]["warnings"])


def test_no_second_look_and_no_summary_if_nobody_reported_anything(world: World) -> None:
    a, b = install(world.ctx, "ann", [answer()]), install(world.ctx, "bob", [answer()])
    run = world.review(definition("ann", "bob", cross=True, synth="ann"))
    assert run["status"] == "completed" and len(a.requests) + len(b.requests) == 2 and run["usage"]["model_requests"] == 2
    assert {s["status"] for s in run["steps"] if s["stage"] != "independent"} == {"skipped"}


def test_the_summary_is_written_from_the_joined_findings_and_adds_none(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION, INVENTED)])
    s = install(world.ctx, "sam", ["Correct F2 first."])
    run = world.review(definition("ann", synth="sam"))
    asked = s.prompt_text()
    assert '"number": "F1"' in asked and '"quoted_text_is_there": "not_found"' in asked and "MATERIAL" not in asked
    assert "Correct F2 first." in world.client.get(f"/api/workflow-runs/{run['id']}/report").text and len(run["joined"]) == 2


@pytest.mark.parametrize(("rows", "words"), [
    ([("a", "x", True)], "simulated"), ([("a", "x", False), ("a", "x", False)], "same model"), ([("a", "org/x:q4", False), ("b", "x", False)], "under different providers"),
    ([("a", "x", False), ("a", "y", False)], "one provider"), ([("a", "x", False), ("a", "x", False), ("b", "y", False)], "only 2 different models")])
def test_what_the_reviewers_share_is_said(rows: list[tuple[str, str, bool]], words: str) -> None:
    got = F.independence([{"provider_id": p, "model": m, "simulated": s} for p, m, s in rows])
    assert any(words in w for w in got["warnings"]), got
    assert F.independence([{"provider_id": p, "model": m, "simulated": False} for p, m in (("a", "x"), ("b", "y"))])["warnings"] == []


# --- decisions, again, export ----------------------------------------------------------------------------------------------
def test_only_the_user_decides_and_the_report_and_the_handoff_say_so(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION, INJECTION)])
    run = world.review(definition("ann"))
    assert {f["status"] for f in run["joined"]} == {"open"}
    f = next(x for x in run["joined"] if x["title"] == DIVISION["title"])
    url = f"/api/workflow-runs/{run['id']}/findings/{f['id']}"
    assert world.client.put(url, json={"status": "surely"}).status_code == 422
    assert world.client.put(url, json={"status": "rejected", "note": "count is checked by the caller"}).json()["status"] == "rejected"
    assert "Decision: **rejected** (count is checked by the caller)" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text
    record = world.ctx.db.scalar("SELECT remaining_issues FROM task_records WHERE run_id=?", (run["id"],))
    assert INJECTION["title"] in record and DIVISION["title"] not in record


def test_the_review_again_says_what_comes_again_and_not_that_the_rest_is_corrected(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION, INJECTION), answer({**INJECTION, "line": 11}, INVENTED)])
    first = world.review(definition("ann"), instructions="Look at the numbers")
    f = next(x for x in first["joined"] if x["title"] == INJECTION["title"])
    world.client.put(f"/api/workflow-runs/{first['id']}/findings/{f['id']}", json={"status": "confirmed"})
    world.write("app.py", "# new\n" + APP.replace("/ count", "/ count if count else 0"))
    r = world.client.post(f"/api/workflow-runs/{first['id']}/again")
    second = world.go(r.json()["id"])
    assert second["again_of"] == first["id"] and second["input"]["instructions"] == "Look at the numbers"
    e = second["earlier"]
    assert [x["title"] for x in e["not_again"]] == [DIVISION["title"]] and len(e["new"]) == 1 and [x["status"] for x in e["again"].values()] == ["confirmed"]
    assert next(x for x in second["joined"] if x["title"] == INJECTION["title"])["line"] == 10  # where it stands now
    assert "no proof that it is corrected" in world.client.get(f"/api/workflow-runs/{second['id']}/report").text


def test_the_export_for_programs_has_no_material_and_no_raw_answers(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION).replace("Here it is.", "a remark beside the findings")])
    run = world.review(definition("ann"))
    d = world.client.get(f"/api/workflow-runs/{run['id']}/report", params={"format": "json"}).json()
    assert d["format"] == "airag-review/1" and d["joined"][0]["title"] == DIVISION["title"] and d["steps"][0]["reviewer_key"] == "r1"
    text = json.dumps(d)
    assert "a remark beside" not in text and "import sqlite3" not in text


# --- before the start ---------------------------------------------------------------------------------------------------------
def test_the_check_says_who_gets_what_and_sends_nothing(world: World) -> None:
    a = install(world.ctx, "ann", [answer()])
    install(world.ctx, "cloudy", [answer()], locality="cloud", approved=["public"])
    d = definition("ann", {"provider_id": "cloudy", "optional": True}, cross=True, synth="ann")
    r = world.client.post("/api/workflow-runs/check", json=world.body(d, classification="private")).json()
    assert r["requests"] == 5 and r["classification"] == "private" and r["files"] == ["app.py"] and r["input_tokens"] > 10
    rows = {x["key"]: x for x in r["reviewers"]}
    assert not rows["r1"]["problem"] and rows["r1"]["requests"] == 2 and "private" in rows["r2"]["problem"] and rows["r2"]["optional"]
    assert a.requests == [] and world.client.get("/api/workflow-runs").json() == []


@pytest.mark.parametrize("bad", [{"max_cost_usd": "free"}, {"max_cost_usd": -1}, {"max_cost_usd": True}])
def test_a_limit_that_is_none_is_refused(world: World, bad: dict[str, Any]) -> None:
    install(world.ctx, "ann", [answer()])
    assert world.client.post("/api/workflow-runs", json=world.body(definition("ann", **bad))).status_code == 400


def test_a_reviewer_has_a_part_of_its_own(world: World) -> None:
    a = install(world.ctx, "ann", [answer()])
    b = install(world.ctx, "bob", [answer()])
    world.review(definition({"provider_id": "ann", "focus": "Only the arithmetic."}, "bob"))
    assert "Your part in this review: Only the arithmetic." in a.prompt_text() and "Only the arithmetic" not in b.prompt_text()


def test_workflows_can_be_changed_and_deleted_and_old_reviews_stay(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION)])
    wid = world.client.post("/api/workflows", json={"name": "mine", "definition": definition("ann")}).json()["id"]
    run = world.review(None, workflow_id=wid)  # type: ignore[arg-type]
    assert world.client.put(f"/api/workflows/{wid}", json={"name": "yours", "definition": definition("ann", "ann")}).status_code == 200
    assert world.client.delete(f"/api/workflows/{wid}").status_code == 200
    assert wid not in [w["id"] for w in world.client.get("/api/workflows").json()]
    again = world.client.get(f"/api/workflow-runs/{run['id']}").json()
    assert len(again["input"]["definition"]["stages"][0]["reviewers"]) == 1 and again["joined"]
    builtin = next(w["id"] for w in world.client.get("/api/workflows").json() if w["builtin"])
    assert world.client.delete(f"/api/workflows/{builtin}").status_code == 404


# --- failures -------------------------------------------------------------------------------------------------------------------
def test_if_no_optional_reviewer_answers_nothing_was_reviewed(world: World) -> None:
    down = ProviderError(ErrorCode.AUTH, "no", retryable=False)
    a = install(world.ctx, "ann", [down, answer(DIVISION)])
    run = world.review(definition({"provider_id": "ann", "optional": True}))
    assert run["status"] == "paused" and "nothing was reviewed" in run["error"]
    world.ctx.providers.availability.clear()
    assert world.client.post(f"/api/workflow-runs/{run['id']}/resume", json={}).status_code == 200
    run = world.go(run["id"])
    assert run["status"] == "completed" and len(a.requests) == 2 and run["joined"]


def test_going_on_without_a_reviewer_or_with_another_provider(world: World) -> None:
    down = ProviderError(ErrorCode.AUTH, "no", retryable=False)
    a = install(world.ctx, "ann", [answer(DIVISION)])
    install(world.ctx, "bob", [down])
    install(world.ctx, "secret", [answer()], locality="cloud", approved=["public"])
    run = world.review(definition("ann", "bob"), classification="private")
    assert run["status"] == "paused" and run["joined"], "what ann found is there already"
    url = f"/api/workflow-runs/{run['id']}/resume"
    assert world.client.post(url, json={"replace": {"r2": {"provider_id": "secret"}}}).status_code == 409  # not approved for private data
    assert world.client.post(url, json={"without": ["nobody"]}).status_code == 400
    c = install(world.ctx, "cat", [answer(INJECTION)])
    assert world.client.post(url, json={"replace": {"r2": {"provider_id": "cat"}}}).status_code == 200
    run = world.go(run["id"])
    assert run["status"] == "completed" and len(run["joined"]) == 2 and len(a.requests) == len(c.requests) == 1

    run = world.review(definition("ann", "bob"), classification="private")
    assert world.client.post(f"/api/workflow-runs/{run['id']}/resume", json={"without": ["r2"]}).status_code == 200
    run = world.go(run["id"])
    assert run["status"] == "completed" and next(s for s in run["steps"] if s["reviewer_key"] == "r2")["error"] == "left out by you"


def test_a_summary_that_fails_does_not_hold_back_the_findings(world: World) -> None:
    install(world.ctx, "ann", [answer(DIVISION)])
    install(world.ctx, "sam", [ProviderError(ErrorCode.UNAVAILABLE, "gone", retryable=False)])
    d = definition("ann", synth="sam")
    d["stages"][1]["reviewer"]["optional"] = True
    run = world.review(d)
    assert run["status"] == "completed" and run["joined"] and run["final_report"]


def test_a_review_that_waited_for_days_has_not_used_up_its_time(world: World) -> None:
    install(world.ctx, "ann", [ProviderError(ErrorCode.AUTH, "no", retryable=False), answer(DIVISION)])
    run = world.review(definition("ann", max_runtime_s=60))
    world.ctx.db.execute("UPDATE workflow_runs SET started_at = started_at - 300000 WHERE id=?", (run["id"],))
    world.ctx.providers.availability.clear()
    world.client.post(f"/api/workflow-runs/{run['id']}/resume", json={})
    assert world.go(run["id"])["status"] == "completed"


def test_material_that_does_not_fit_is_not_sent_to_be_cut_there(world: World) -> None:
    a = install(world.ctx, "ann", [answer()], config={"max_context": 1000})
    world.write("app.py", APP * 40)
    run = world.review(definition("ann"))
    assert run["status"] == "paused" and a.requests == [] and "Choose fewer files" in run["steps"][0]["error"]


def test_a_server_that_does_not_know_a_form_is_asked_in_words(world: World) -> None:
    a = install(world.ctx, "ann", [ProviderError(ErrorCode.BAD_REQUEST, "response_format is not supported", retryable=False), answer(DIVISION)], structured=True)
    run = world.review(definition("ann"))
    assert run["status"] == "completed" and [bool(r.response_schema) for r in a.requests] == [True, False]


# --- cost ------------------------------------------------------------------------------------------------------------------------
def paid(world: World, **kw: Any) -> Server:
    server = Server(m=PAID)
    p = add(world.ctx, server, "paid", max_context=32768, may_cost=True, **kw)
    assert p.cfg.locality == "cloud"
    return server


def test_a_review_stops_before_the_request_that_could_exceed_its_cost_limit(world: World) -> None:
    server = paid(world)
    server.usage = {"prompt_tokens": 400, "completion_tokens": 100, "cost": 0.004}
    d = definition({"provider_id": "paid", "model": "m"}, {"provider_id": "paid", "model": "m"}, max_cost_usd=0.008, max_answer_tokens=2000, max_parallel=1)
    run = world.review(d)
    assert run["status"] == "budget_exhausted" and len(server.asked) == 1, run["error"]
    assert "the cost limit of $0.008 for this task would be exceeded" in run["error"] and run["cost"]["usd"] == 0.004 and run["usage"]["model_requests"] == 1
    assert world.client.post(f"/api/workflow-runs/{run['id']}/resume", json={"budget": {"max_cost_usd": 0.05}}).status_code == 200
    run = world.go(run["id"])
    assert run["status"] == "completed" and run["cost"] == {"requests": 2, "unknown": 0, "estimated": 0, "reported": 2, "open": 0, "usd": 0.008}


def test_reviewers_at_the_same_time_cannot_pass_the_limit_together(world: World) -> None:
    server = paid(world)
    server.usage = {"prompt_tokens": 400, "completion_tokens": 100, "cost": 0.0001}
    d = definition({"provider_id": "paid", "model": "m"}, {"provider_id": "paid", "model": "m"}, max_cost_usd=0.006, max_answer_tokens=2000, max_parallel=2)
    run = world.review(d)  # both would be held for more than the limit; one after the other they fit
    assert run["status"] == "completed" and len(server.asked) == 2
    held = [r["reserved_usd"] for r in world.ctx.db.query("SELECT reserved_usd FROM provider_requests")]
    assert sum(held) > 0.006 > max(held)


def test_without_a_price_a_limit_cannot_be_kept_so_nothing_is_sent(world: World) -> None:
    server = Server(other=PAID)
    add(world.ctx, server, "paid", may_cost=True)
    run = world.review(definition({"provider_id": "paid", "model": "m"}, max_cost_usd=1))
    assert run["status"] == "budget_exhausted" and server.asked == [] and "no price is known" in run["error"]
    free = world.review(definition({"provider_id": "paid", "model": "m"}))  # without a limit of its own the rules of the provider count
    assert free["status"] == "completed" and free["cost"]["unknown"] == 1
    assert "the cost of 1 request(s) is unknown" in world.client.get(f"/api/workflow-runs/{free['id']}/report").text


# --- the simulation ----------------------------------------------------------------------------------------------------------------
def test_the_built_in_review_shows_the_whole_way_without_a_model(world: World) -> None:
    run = world.review(None, workflow_id=world.ctx.orchestrator.ensure_builtin())  # type: ignore[arg-type]
    assert run["status"] == "completed" and "All reviewers are simulated" in run["independence"]["warnings"][0]
    titles = [f["title"] for f in run["joined"]]
    assert any("SQL is put together" in t for t in titles) and any("division by zero" in t for t in titles) and all("Simulated" in t for t in titles)
    assert all(f["simulated"] for f in run["joined"]) and any(v["verdict"] == "confirmed" for f in run["joined"] for v in f["verdicts"])
    assert run["cost"]["requests"] == 0
    report = world.client.get(f"/api/workflow-runs/{run['id']}/report").text
    assert "their answers are invented by the application" in report and "no request went to a provider that can charge" in report


def test_an_unknown_class_of_data_is_a_mistake_in_the_request(world: World) -> None:
    for path in ("/api/workflow-runs", "/api/workflow-runs/check"):
        r = world.client.post(path, json={**world.body(definition("simulated")), "classification": "secret-ish"})
        assert r.status_code == 400 and "classification" in r.json()["detail"]
