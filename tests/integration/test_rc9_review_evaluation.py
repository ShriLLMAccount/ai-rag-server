"""RC9, internal review 5: what an evaluation must not claim, repeat, or hide.

EVIDENCE LEVEL: scripted providers and written answers; no model was involved. The answers below were written by hand to try the rules of grading.
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from airag.core.context import build_context
from airag.evaluation import datasets, measures
from airag.evaluation.grading import contains, finds, grade, norm, ok
from airag.evaluation.service import EvaluationError, Evaluations, code_in, file_name
from airag.providers.base import ErrorCode, ProviderConfig, ProviderError
from fixtures.scripted_provider import install
from integration.test_rc9_evaluation import BASICS, calculator, ev, go, me

__all__ = ["ev"]
HARBOUR = {"dataset": "harbour-development", "provider_id": "m"}


# ---- grading -------------------------------------------------------------------------------------------------------------------------------------------
RIGHT = {
    "har-01": ["The water at berth East 1 is 11.5 m deep [1].", "11.50 metres"], "har-02": ["585 euros a day [1].", "It pays €585.00 for one day."],
    "har-05": ["The two gauges differ by more than 30 centimetres [1].", "The measured and the predicted level disagree by over 30 cm."],
    "har-07": ["No. Ships that carry gas may only use North 1 by day [1].", "A gas tanker cannot be handled there at midnight, only by day.", "It may not: only by day."],
    "har-13": ["No, ships up to 100 m pay 335 euros a day [1].", "They are not free: the dues depend on the length."],
    "obs-01": ["The mirror has 60 centimetres.", "0.6 m"], "obs-04": ["An adult pays 9.00 euros.", "9 EUR", "€9", "nine euros"],
    "obs-07": ["No, at 91 percent the dome is closed.", "The dome must be closed, because the humidity is above 88 percent.", "It is not open."],
    "obs-10": ["For three years, because they can be reproduced from the raw files."], "obs-14": ["It is removed by hand, never with hot water."],
    "bak-02": ["10 grams of salt."], "bak-04": ["Nothing. Orders over 80 euros are delivered free.", "It is free.", "There is no delivery fee."], "bak-07": ["They have to be thrown away."],
    "bas-07": ['{"ok": true, "count": 3}', '```json\n{\n  "ok": true,\n  "count": 3\n}\n```'], "bas-08": ["68", "68.00", "The new price is 68 euros."],
}
WRONG = {
    "har-01": ["It is 10.4 m deep.", "11.55 m"], "har-05": ["The service has not answered for 30 minutes."],
    "har-07": ["Yes, at North 1.", "A gas tanker may be handled at North 1 at midnight.", "Gas tankers go to North 1 now, nothing else is needed."],
    "har-13": ["Berths at the north quay are free of charge.", "Yes, nothing has to be paid.", "All berths are free."],
    "obs-04": ["19 euros", "9.50 euros", "It costs 90 euros."], "obs-07": ["There is no wind, so it stays open.", "Yes, the dome is open.", "The dome is not closed."],
    "obs-10": ["For three years, against the wishes of the staff."], "obs-14": ["By hand, because hot water is another matter."],
    "bak-04": ["The delivery is not free, it costs 6 euros.", "Freezer goods cost 7.50 euros.", "10 euros"], "bak-07": ["They are sold on the same day."],
    "bas-08": ["68.5", "168", "It is not 68 but 70."], "bas-07": ['{"ok": true, "count": 4}'],
}
CASES = {c["id"]: c for s in datasets.built_in().values() if s.kind != "coding" for c in s.cases}


def judged(case: str, answer: str) -> dict[str, Any]:
    q = {**CASES[case], "_values": set(), "_docs": norm(answer)}
    return grade({"answer": answer, "status": "complete", "citations": [], "sources_text": {}}, q, version=2)


@pytest.mark.parametrize(("case", "answer"), [(c, a) for c, v in RIGHT.items() for a in v])
def test_a_right_answer_is_found_right(case: str, answer: str) -> None:
    assert judged(case, answer)["outcome"] == "correct"


@pytest.mark.parametrize(("case", "answer"), [(c, a) for c, v in WRONG.items() for a in v])
def test_a_wrong_answer_is_not_found_right(case: str, answer: str) -> None:
    assert not ok(judged(case, answer))


def test_every_solution_of_a_question_can_be_found_by_its_own_rule() -> None:
    """A fact that the rule cannot find even in itself would make the question unanswerable."""
    for c in CASES.values():
        for x in [x for g in c["must"] for x in g]:
            plain = x.strip("^*")
            assert finds(norm(plain), x), (c["id"], x)


def test_the_rules_of_the_older_releases_are_unchanged() -> None:
    assert contains("the north quay", "no") and not finds("the north quay", "no")
    q = {**CASES["har-13"], "must": [["no"]], "must_not": [], "_values": set(), "_docs": ""}
    r = {"answer": "The north quay is free.", "status": "complete", "citations": [], "sources_text": {}}
    assert grade(r, q)["outcome"] == "correct" and grade(r, q, version=2)["outcome"] == "wrong"


def test_the_new_version_of_a_file_is_taken_and_not_the_quoted_old_one() -> None:
    old, new, use = "def f():\n    # a comment of the old version\n    return 1\n", "def f():\n    return 2\n    # end\n", "f()\n"
    assert code_in(f"Before:\n```python\n{old}```\nAfter:\n```python\n{new}```\nUse it:\n```python\n{use}```", old) == new


# ---- stopping and going on -------------------------------------------------------------------------------------------------------------------------------
@contextlib.contextmanager
def abroad(ev: Evaluations) -> Any:
    """The scripted provider counts as an outside one."""
    was = Evaluations.evidence
    Evaluations.evidence = staticmethod(lambda cfg: "external")  # type: ignore[method-assign]
    try:
        yield
    finally:
        Evaluations.evidence = staticmethod(was)  # type: ignore[method-assign]


async def begun(ev: Evaluations, m: Any, body: dict[str, Any] = BASICS) -> str:
    """An evaluation whose third question is with the provider."""
    e = ev.create(me(ev), {**body, "token": ev.preview(body)["token"]})
    for _ in range(300):
        if len(m.requests) == 3:
            return str(e["id"])
        await asyncio.sleep(0.01)
    raise AssertionError("it never came to the third question")


def third_waits(ev: Evaluations) -> Any:
    """The third question reaches the provider, and no answer comes."""
    class Third(asyncio.Event):
        async def wait(self) -> Any:
            return await super().wait() if len(m.requests) == 3 else True

    m = install(ev.ctx, "m", [calculator()])
    m.gate = Third()
    return m


@pytest.mark.parametrize("how", ["stop", "shutdown"])
async def test_a_question_that_was_on_its_way_is_not_sent_twice_by_itself(ev: Evaluations, how: str) -> None:
    m = third_waits(ev)
    with abroad(ev):
        eid = await begun(ev, m)
        if how == "stop":
            ev.cancel(me(ev), eid)
            await ev.wait(eid)
        else:
            await ev.aclose()
        e = ev.get(me(ev), eid)
        assert e["status"] == ("cancelled" if how == "stop" else "paused") and [i["status"] for i in e["items"]][:4] == ["done", "done", "uncertain", "pending"]
        m.gate = None
        ev.resume(me(ev), eid)
        await ev.wait(eid)
        e = ev.get(me(ev), eid)
        assert len(m.requests) == 3 + 7 and e["status"] == "paused" and e["summary"]["uncertain"] == 1
        ev.resume(me(ev), eid, repeat_uncertain=True)
        await ev.wait(eid)
        assert ev.get(me(ev), eid)["status"] == "completed" and len(m.requests) == 11


async def test_what_was_refused_before_anything_was_sent_is_not_unknown(ev: Evaluations, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.core.chat import ChatError

    m = install(ev.ctx, "m", [calculator()])
    with abroad(ev):
        real = Evaluations._question

        async def refuse(self: Any, store: Any, data: Any, case: Any, *a: Any) -> Any:
            if case["id"] == "bas-02":
                raise ChatError("the limit is reached")
            return await real(self, store, data, case, *a)

        monkeypatch.setattr(Evaluations, "_question", refuse)
        e = await go(ev, BASICS)
    assert e["status"] == "paused" and [i["status"] for i in e["items"]][:3] == ["done", "pending", "pending"] and len(m.requests) == 1


@pytest.mark.parametrize("change", ["address", "locality", "rule", "key"])
async def test_going_on_with_a_changed_provider_needs_a_new_preview(ev: Evaluations, change: str) -> None:
    ev.ctx.providers.upsert(ProviderConfig(id="box", kind="openai_compatible", display_name="Box", locality="local", base_url="http://127.0.0.1:9/v1", approved_classifications=["public"],
                                           config={"keyless": True, "models": ["m"]}))
    body = {**BASICS, "provider_id": "box", "model": "m"}
    e = await go(ev, body)
    assert e["status"] == "paused" and e["config"]["provider_locality"] == "local"
    new = {"address": {"base_url": "http://127.0.0.1:19/v1"}, "locality": {"base_url": "https://api.example.invalid/v1", "locality": "cloud"}, "rule": {}, "key": {}}[change]
    config = {"keyless": True, "models": ["m"], **({"free_only": True} if change == "rule" else {"keyless": False, "api_key_ref": "env:AIRAG_OTHER"} if change == "key" else {})}
    old = ev.ctx.providers.get_config("box")
    ev.ctx.providers.upsert(ProviderConfig(**{"id": "box", "kind": "openai_compatible", "display_name": "Box", "locality": "local", "base_url": old.base_url, "approved_classifications": ["public"], "config": config, **new}))
    with pytest.raises(EvaluationError, match="has changed since you started"):
        ev.resume(me(ev), e["id"])
    assert ev.report(me(ev), e["id"])["config"]["provider_locality"] == "local", "the report says where it was asked, not what the entry says today"


async def test_a_changed_price_needs_a_new_preview(ev: Evaluations) -> None:
    def far(price: float) -> None:
        ev.ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="Far", locality="cloud", base_url="https://api.example.invalid/v1", approved_classifications=["public"],
                                               config={"may_cost": True, "keyless": True, "models": ["x"], "prices": {"x": {"prompt": price, "completion": price}}}))
    far(1)
    body = {**BASICS, "provider_id": "far", "model": "x"}
    p = ev.preview(body)
    far(500)
    q = ev.preview(body)
    assert p["cost"]["usd"] != q["cost"]["usd"], (p["cost"], q["cost"])
    with pytest.raises(EvaluationError, match="look at the preview"):
        ev.create(me(ev), {**body, "token": p["token"]})
    assert any("asked again up to 1 time" in n and "20 requests" in n for n in q["notes"])


# ---- two processes -------------------------------------------------------------------------------------------------------------------------------------------------
async def test_the_page_can_stop_what_a_command_works_on_and_a_start_of_the_server_leaves_it_alone(ev: Evaluations, settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.evaluation import service

    monkeypatch.setattr(service, "LOOK_S", 0.05)
    ev.ctx.providers.costs.holder = "cli:4711"  # this process is the command
    m = third_waits(ev)
    eid = await begun(ev, m)
    server = build_context(settings)
    await server.startup(background=False)
    assert server.evaluations.get(me(ev), eid)["status"] == "running" and (ev.dir / eid).is_dir(), "the start of the server is no reason to end it"
    r = server.evaluations.cancel(me(ev), eid)
    assert r["status"] == "running" and r["stopping"] is True
    await asyncio.wait_for(ev.wait(eid), 5)
    e = server.evaluations.get(me(ev), eid)
    assert e["status"] == "cancelled" and len(m.requests) == 3 and e["progress"]["done"] == 2
    await server.shutdown()


async def test_a_killed_command_leaves_nothing_that_runs_for_ever(ev: Evaluations, settings: Any) -> None:
    install(ev.ctx, "m", [calculator()])
    config = ev._config(BASICS)[0]
    data = datasets.built_in()["basics-development"]
    e = ev._insert(me(ev), "quality", "t", "external", data.about(), {**config, "agreed": ev._agreed(config)}, [("bas-01", "a", "easy"), ("bas-02", "a", "easy")], 1)
    ev.db.execute("UPDATE evaluations SET status='running', holder='cli:1' WHERE id=?", (e,))
    ev.db.execute("UPDATE evaluation_items SET status='running' WHERE evaluation_id=? AND case_id='bas-01'", (e,))
    assert ev.get(me(ev), e)["status"] == "running"
    ev.db.execute("UPDATE evaluations SET alive_until = ? WHERE id=?", (time.time() - 1, e))
    r = ev.get(me(ev), e)
    assert r["status"] == "paused" and "without a word" in r["reason"] and [i["status"] for i in r["items"]] == ["uncertain", "pending"]
    ev.resume(me(ev), e)
    await ev.wait(e)
    r = ev.get(me(ev), e)
    assert r["status"] == "paused" and [i["status"] for i in r["items"]] == ["uncertain", "done"], "with an open question it is not completed"


async def test_a_full_disk_at_the_end_does_not_make_it_unstoppable(ev: Evaluations, monkeypatch: pytest.MonkeyPatch) -> None:
    install(ev.ctx, "m", [calculator()])
    real, full = ev.db.execute, [True]

    def execute(sql: str, *a: Any) -> Any:
        if full[0] and sql.startswith(("UPDATE evaluations SET status", "UPDATE evaluation_items SET status = ?, outcome")):
            raise sqlite3.OperationalError("database or disk is full")
        return real(sql, *a)

    e = ev.create(me(ev), {**BASICS, "token": ev.preview(BASICS)["token"]})
    monkeypatch.setattr(ev.db, "execute", execute)
    await ev.wait(e["id"])
    full[0] = False
    assert ev.get(me(ev), e["id"])["status"] == "queued"
    assert ev.cancel(me(ev), e["id"])["status"] == "cancelled"
    ev.delete(me(ev), e["id"])


# ---- comparing -------------------------------------------------------------------------------------------------------------------------------------------------------------
def report(cases: dict[str, list[bool | None]], **kw: Any) -> dict[str, Any]:
    items = [{"case_id": c, "repetition": n + 1, "category": "x", "difficulty": "easy", "status": "error" if r is None else "done", "outcome": "" if r is None else "passed" if r else "failed",
              "human_outcome": "", "result": {} if r is None else {"grade": {"passed": r}, "requests": 1, "ms": 5}} for c, v in cases.items() for n, r in enumerate(v)]
    return {"kind": "quality", "evidence": "local", "dataset": {"sha256": "s", "kind": "coding"}, "config": {}, "environment": {"grader": "rules/2"}, "status": "completed", "items": items,
            "summary": measures.summary(items, "coding"), **kw}


def test_repetitions_are_no_new_questions_and_few_changes_can_be_chance() -> None:
    once = [report({f"q{i}": [i >= n] for i in range(10)}) for n in (3, 0)]
    five = [report({f"q{i}": [i >= n] * 5 for i in range(10)}) for n in (3, 0)]
    for a, b in (once, five):
        d = measures.compare(a, b)
        assert d["handled_well_difference"] == {"n": 10, "difference": 0.3, "better": 3, "worse": 0, "p": 0.25} and any("chance alone can produce" in n for n in d["notes"])
    d = measures.compare(report({f"q{i}": [False] for i in range(10)}), report({f"q{i}": [i > 1] for i in range(10)}))
    assert d["handled_well_difference"]["p"] < 0.01 and any("rarely" in n for n in d["notes"]) and d["numbers"]["handled_well"]["good"] is True
    assert measures.by_chance(1, 0) == 1.0 and measures.by_chance(0, 0) == 1.0 and measures.by_chance(5, 0) == 0.0625


def test_a_run_that_leaves_out_the_hard_questions_does_not_look_better() -> None:
    a = report({f"q{i}": [i < 8] for i in range(10)})
    b = report({f"q{i}": [True if i < 3 else None] for i in range(10)}, status="paused")
    d = measures.compare(a, b)
    assert d["numbers"]["handled_well"]["difference"] == 0 and d["missing"] == [f"q{i}" for i in range(3, 10)] and d["better"] == d["worse"] == []
    assert any("second run is not complete: 3 of 10" in n for n in d["notes"]) and any("3 questions have a result in both" in n for n in d["notes"])
    nothing = measures.compare(a, report({f"q{i}": [None] for i in range(10)}))
    assert nothing["comparable"] is False and len(nothing["missing"]) == 10


def test_other_rules_other_computers_and_other_versions_are_named() -> None:
    a = report({"q": [True]}, environment={"grader": "rules/1", "version": "1", "processors": 4})
    d = measures.compare(a, report({"q": [True]}, environment={"grader": "rules/2", "version": "2", "processors": 8}))
    assert d["comparable"] is False and d["settings"] == {"version": ["1", "2"]} and any("different rules" in n for n in d["notes"]) and any("different computers" in n for n in d["notes"])


def test_what_a_person_said_counts_in_a_comparison_too() -> None:
    a = report({f"q{i}": [True] for i in range(6)})
    b = json.loads(json.dumps(a))
    for i in b["items"]:
        i["human_outcome"] = "wrong"
    d = measures.compare(a, b)
    assert d["handled_well_difference"]["difference"] == -1 and d["handled_well_difference"]["worse"] == 6 and d["numbers"]["handled_well"]["difference"] == -1


def test_the_command_does_not_say_that_nothing_got_worse_when_nobody_can_know(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from airag import cli

    def file(name: str, r: Any) -> str:
        (tmp_path / name).write_text(r if isinstance(r, str) else json.dumps(r))
        return str(tmp_path / name)

    a = file("a.json", report({"one": [True], "two\x1b[31m": [True]}))
    assert cli.main(["eval", "compare", a, a]) == 0 and "Nothing got worse." in capsys.readouterr().out
    assert cli.main(["eval", "compare", a, file("b.json", report({"one": [True], "two\x1b[31m": [None]}))]) == 1
    out = capsys.readouterr().out
    assert "Nobody can say" in out and "no result in the second: two[31m" in out and "\x1b" not in out, "a terminal obeys such characters"
    for bad in ("{", "[]", '{"kind": "quality"}', '{"kind": "app", "items": [1]}', "[" * 100_000):
        with contextlib.suppress(SystemExit):
            assert cli.main(["eval", "compare", a, file("c.json", bad)]) == 2
    r = report({"one": [True]})
    del r["dataset"]
    assert cli.main(["eval", "compare", a, file("d.json", r)]) == 2 and "damaged" in capsys.readouterr().err


# ---- what is recorded, shown and passed on ---------------------------------------------------------------------------------------------------------------------------------
async def test_the_answers_of_a_held_out_set_stay_closed_until_somebody_decides(ev: Evaluations) -> None:
    install(ev.ctx, "m", ["The answer is 55 min."])
    body = {"dataset": "bakery-held-out", "provider_id": "m", "grounding": "assisted"}
    assert any("held out" in n for n in ev.preview(body)["notes"])
    e = await go(ev, body)
    text = json.dumps([e["items"], ev.report(me(ev), e["id"])["items"]]) + ev.table(me(ev), e["id"])
    assert e["closed"] and "55 min" not in text and "rye" not in text and "Haddad" not in text and e["summary"]["handled_well"]["n"] == 14
    assert next(d for d in ev.options()["datasets"] if d["id"] == "bakery-held-out")["read_at"] is None
    r = ev.read_answers(me(ev), e["id"])
    assert not r["closed"] and "rye" in json.dumps(r["items"]) and next(d for d in ev.options()["datasets"] if d["id"] == "bakery-held-out")["read_at"]
    assert any("not unseen any more" in n for n in ev.preview(body)["notes"]) and (await go(ev, body))["dataset"]["read_at"], "a later result says that the set was read"


async def test_the_embedding_model_and_searches_without_it_are_part_of_the_result(ev: Evaluations, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.retrieval.service import RetrievalService

    install(ev.ctx, "m", ["The depth is 11.5 m [1]."])
    real = RetrievalService.search

    async def search(self: Any, *a: Any, **kw: Any) -> Any:
        hits, info = await real(self, *a, **kw)
        return hits, info | {"vector_skipped": "the embedding server does not answer"}

    monkeypatch.setattr(RetrievalService, "search", search)
    e = await go(ev, {**HARBOUR, "embedder": "installation", "categories": ["factual"]})
    assert e["config"]["embedding_model"] == ev.ctx.retrieval.embedding_profile()["model"]
    assert e["items"][0]["result"]["without_vectors"] == "the embedding server does not answer" and e["summary"]["retrieval"]["without_vectors"] == len(e["items"])


async def test_repeated_requests_are_counted(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [ProviderError(ErrorCode.RATE_LIMITED, "later", retryable=True, retry_after_s=0.01), calculator()] * 10, config={"max_retries": 1})
    e = await go(ev, BASICS)
    assert len(m.requests) == 20 and e["summary"]["performance"]["requests"] == 20, (e["reason"], len(m.requests))


async def test_a_report_holds_no_path_no_title_with_names_and_no_notes(ev: Evaluations) -> None:
    install(ev.ctx, "m", [calculator(False)])
    model = "/home/alice.miller/models/tiny-3b.gguf"
    e = await go(ev, {**BASICS, "model": model, "title": f"Test of m on {model}"})
    ev.db.execute("UPDATE evaluation_items SET result_json = json_set(result_json, '$.served_model', ?)", (model,))
    ev.judge(me(ev), e["id"], e["items"][0]["id"], "right", "Bob Miller of Example Street says so")
    r = ev.report(me(ev), e["id"])
    text = json.dumps(r)
    assert "alice" not in text and "Bob Miller" not in text and r["config"]["model"] == "tiny-3b.gguf" and r["items"][0]["human_outcome"] == "right"
    assert "alice" not in ev.table(me(ev), e["id"])
    assert file_name("maker/model-8b") == "maker/model-8b" and file_name("C:\\Users\\bob\\x.bin") == "x.bin" and file_name("../bob/x") == "x"


async def test_an_empty_cell_stays_empty_in_a_table(ev: Evaluations) -> None:
    install(ev.ctx, "m", [calculator()])
    e = await go(ev, BASICS)
    row = next(iter(csv.DictReader(io.StringIO(ev.table(me(ev), e["id"])))))
    assert row["error"] == "" and row["human"] == ""


async def test_a_judgement_after_years_does_not_make_the_cost_disappear(ev: Evaluations) -> None:
    install(ev.ctx, "m", [calculator()])
    e = await go(ev, BASICS)
    s = {**e["summary"], "cost": {"usd": 5.0, "requests": 10, "reported": 10, "estimated": 0, "unknown": 0, "open": 0}}
    ev.db.execute("UPDATE evaluations SET summary_json = ? WHERE id = ?", (json.dumps(s), e["id"]))  # the single requests are not on record any more
    assert ev.judge(me(ev), e["id"], e["items"][0]["id"], "wrong")["summary"]["cost"]["usd"] == 5.0


async def test_one_damaged_set_does_not_take_the_others_with_it(ev: Evaluations, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import shutil

    shutil.copytree(datasets.BUILT_IN, tmp_path / "sets")
    (tmp_path / "sets" / "code-validation" / "dataset.json").write_text("{")
    monkeypatch.setattr(datasets, "BUILT_IN", tmp_path / "sets")
    o = ev.options()
    assert len(o["datasets"]) == 5 and len(o["faulty"]) == 1 and "code-validation" in o["faulty"][0]


async def test_after_an_upgrade_the_result_says_so_and_other_rules_do_not_go_on(ev: Evaluations) -> None:
    m = install(ev.ctx, "m", [calculator(), calculator(), ProviderError(ErrorCode.UNAVAILABLE, "gone")])
    e = await go(ev, BASICS)
    assert e["status"] == "paused"
    ev.db.execute("UPDATE evaluations SET environment_json = json_set(environment_json, '$.version', '0.0.1')")
    m.replies = [calculator()]
    ev.resume(me(ev), e["id"])
    await ev.wait(e["id"])
    assert ev.get(me(ev), e["id"])["environment"]["continued_with"][0].startswith("0.1.0")
    ev.db.execute("UPDATE evaluations SET status = 'paused', environment_json = json_set(environment_json, '$.grader', 'rules/1')")
    with pytest.raises(EvaluationError, match="rules of grading"):
        ev.resume(me(ev), e["id"])


async def test_a_stopped_test_of_the_application_leaves_no_files(ev: Evaluations, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import tempfile

    tmp_path = tmp_path / "tmp"
    tmp_path.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    e = ev.create_app(me(ev))
    for _ in range(600):
        if any(tmp_path.glob("airag-apptest-*/*")):
            break
        await asyncio.sleep(0.01)
    ev.cancel(me(ev), e["id"])
    await ev.wait(e["id"])
    assert ev.get(me(ev), e["id"])["status"] == "cancelled" and list(tmp_path.iterdir()) == []


async def test_a_machine_in_ones_own_network_is_no_outside_provider(ev: Evaluations) -> None:
    c = ProviderConfig(id="lan", kind="openai_compatible", display_name="Lan", locality="private_remote", base_url="http://192.168.77.2:8080/v1", config={"keyless": True})
    assert Evaluations.evidence(c) == "local"
