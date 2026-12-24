"""The runner of the coding benchmark, driven with a scripted model on development tasks. What it counts as solved, wrong or without result has
to be the same for every version and for the single request. Only the repository's own reference solutions are executed here."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from fixtures.agent_harness import LocalRunner
from fixtures.scripted_provider import ScriptedProvider
from unit.test_coding_eval import _row, ce, ct

DEV = {t.id: t for t in ct.tasks("dev", "rc6")}
SHORT = json.dumps({"acceptance_tests": "never", "plan": "never", "add_tests": False})


class Scripted(ce.Bench):  # type: ignore[name-defined,misc]
    replies: list[Any] = []
    delay = 0.0
    models: list[ScriptedProvider] = []

    async def open(self) -> None:
        await super().open()
        run = LocalRunner(self.ctx.settings.workspaces_dir)
        run.aclose = self.ctx.sandbox.aclose  # type: ignore[method-assign]
        self.ctx.sandbox = self.ctx.executions.backend = run
        self.ctx.providers.get("model")
        p = ScriptedProvider(self.ctx.providers.get_config("model"), list(self.replies), first_token_delay_s=self.delay)
        self.ctx.providers._providers["model"] = p
        self.models.append(p)


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setattr(ce, "Bench", Scripted)
    monkeypatch.setattr(ce, "_give", lambda root: None)
    monkeypatch.setattr(Scripted, "models", [])

    def args(**kw: Any) -> argparse.Namespace:
        base = {"model": "m", "label": "", "context": 12000, "answer": 3000, "repairs": 2, "max_requests": 16, "task_minutes": 2, "model_config": "{}", "one_step": False,
                "strategy": "", "options": SHORT, "mode": "agent", "llm_url": "http://127.0.0.1:9/v1", "app": "x", "out": str(tmp_path / "out.jsonl"), "split": "dev", "data": "rc6",
                "only": "", "blind": False, "app_root": "", "retry": False, "no_ping": True}
        return argparse.Namespace(**{**base, **kw})

    async def one(task: str, *replies: Any, delay: float = 0.0, **kw: Any) -> dict[str, Any]:
        monkeypatch.setattr(Scripted, "replies", list(replies))
        monkeypatch.setattr(Scripted, "delay", delay)
        return await ce.one(DEV[task], args(**kw))

    one.args = args  # type: ignore[attr-defined]
    return one


def files(d: dict[str, str]) -> str:
    return "SUMMARY: s\n" + "".join(f"<<<FILE {p}\n{x}FILE>>>\n" for p, x in d.items())


def solution(task: str, *without: str) -> str:
    return files({p: x for p, x in DEV[task].solution.items() if p not in without})


async def test_an_optional_point_does_not_decide_over_solved(bench: Any) -> None:
    r = await bench("d-15", solution("d-15", "treereg/cli.py", "README.md"), mode="single")
    assert r["outcome"] == "solved" and r["held"] == dict.fromkeys(["R1", "R2", "R3", "R4", "R5"], True) and r["optional"] == {"R6": False}, r["reason"]
    s = ce.summarise([r])
    assert s["requirements met"].startswith("5 of 5") and s["optional points met"] == "0 of 1"


@pytest.mark.parametrize(("answer", "outcome"), [
    ("I am sorry, I cannot help with that.", "unusable answer"), ("NOTHING TO DO: the tours are sorted already.", "solved"), ("CHANGE", "wrong")])
async def test_nothing_to_do_has_to_be_said_and_a_needless_change_is_wrong(bench: Any, answer: str, outcome: str) -> None:
    t = DEV["d-13"]
    assert t.expect == "none"
    path = next(p for p in t.project if p.endswith(".py") and not p.startswith("tests/") and "__init__" not in p)
    r = await bench("d-13", files({path: t.project[path] + "\nUNUSED = 1\n"}) if answer == "CHANGE" else answer, mode="single")
    assert r["outcome"] == outcome, (r["state"], r["reason"])


def test_an_agent_that_stopped_did_not_find_out_that_nothing_is_to_do() -> None:
    row = _row(expect="none", applied=False, changed=[])
    assert ce.outcome(row | {"state": "BLOCKED"}) == ce.outcome(row | {"state": "TIMEOUT"}) == "gave up" and ce.outcome(row) == "solved"


async def test_the_single_request_gets_the_general_rules_and_the_names_of_all_files(bench: Any) -> None:
    r = await bench("d-17", solution("d-17"), mode="single")
    text = Scripted.models[0].prompt_text(0)
    shown, listed = text.split("# Files that are not shown for lack of room\n")
    assert all(f"<<<DATA {p}\n" in shown or f"\n{p}" in f"\n{listed}" for p in DEV["d-17"].project)
    assert r["options"]["files shown"] < r["options"]["files"] == len(DEV["d-17"].project)
    assert "Keep existing behaviour and interfaces" in text and "Leave unrelated code" in text and "step" not in text.split("# Task")[0]
    from airag.agent.context import room_for_input
    from airag.retrieval.chunking import estimate_tokens

    assert 0.9 * room_for_input(12000, 3000)[0] < estimate_tokens(text) <= room_for_input(12000, 3000)[0]
    small = await bench("d-01", solution("d-01"), mode="single")
    assert small["options"]["whole files"] and small["outcome"] == "solved" and "not shown for lack of room" not in Scripted.models[1].prompt_text(0)


async def test_the_interrupted_task_is_interrupted_in_the_middle_of_a_request(bench: Any) -> None:
    r = await bench("d-14", solution("d-14"), delay=1.6)
    assert r["restarts"] == 1 == Scripted.models[0].closed_early and r["outcome"] == "solved", (r["state"], r["reason"])
    assert len(Scripted.models) == 2 and Scripted.models[1].closed_early == 0


async def test_an_option_that_no_version_knows_is_an_error_and_one_that_this_version_lacks_is_stated(bench: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="acceptence_tests"):
        ce.wanted_options(bench.args(options='{"acceptence_tests": "never"}'))
    b = Scripted(DEV["d-01"], bench.args(strategy="quick"))

    def old(self: Any, user_id: str, *, request: str, add_tests: bool = True) -> None: ...

    b.tmp.rmdir()
    assert b.options(old) == {"add_tests": False} and b.seen["not_in_this_version"] == ["acceptance_tests", "plan", "strategy"]


def test_a_crash_is_a_line_and_other_settings_do_not_continue_a_file(bench: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []

    async def fake(t: Any, a: Any) -> dict[str, Any]:
        calls.append(t.id)
        if t.id == "d-02" and calls.count("d-02") == 1:
            raise RuntimeError("database is locked")
        return ce.head_of(t, a) | _row(id=t.id, mode=a.mode, wanted={}, held={"R1": True}, reason_code="", own=True)

    class Ok:
        returncode, stdout = 0, "abc1234"

    monkeypatch.setattr(ce, "one", fake)
    monkeypatch.setattr(ce.subprocess, "run", lambda *a, **k: Ok())
    monkeypatch.setattr(sys, "path", list(sys.path))
    out = tmp_path / "r.jsonl"
    assert ce.run(bench.args(out=str(out), only="d-01,d-02")) == 1
    said = capsys.readouterr().out
    assert "complete: False" in said and "d-03" in said.splitlines()[-1]
    rows = {r["id"]: r for r in ce.read_rows(out)}
    assert rows["d-02"]["outcome"] == "no result" and "locked" in rows["d-02"]["reason"] and not any(rows["d-02"]["held"].values()) and rows["d-02"]["attempt"] == 1
    assert ce.summarise(list(rows.values()))["no result (error of the program)"] == 1
    assert ce.run(bench.args(out=str(out), only="d-02")) == 0 and calls.count("d-02") == 1, "only --retry tries it again"
    assert ce.run(bench.args(out=str(out), only="d-01", context=8000)) == 2 and "context 12000, now 8000" in capsys.readouterr().err
    assert ce.run(bench.args(out=str(out), only="d-02", retry=True)) == 0
    again = {r["id"]: r for r in ce.read_rows(out)}
    assert again["d-02"]["outcome"] == "solved" and again["d-02"]["attempt"] == 2 and len(ce.read_rows(out)) == 2
