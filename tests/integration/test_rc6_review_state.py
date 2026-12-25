"""RC6, corrections after the engineering review (B-1 to B-13): what stays true when wordings, tests and files change between two decisions,
and answers of a model that never end. Every test fails with the version that was reviewed, except where it says so."""

from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
from typing import Any

import pytest

from airag.agent import engine as engine_module
from airag.agent import service
from airag.agent.acceptance import complete_part
from airag.agent.protocol import parse_answer, repeats
from airag.agent.service import AgentError
from airag.core.context import build_context
from fixtures.agent_harness import CALC, Harness
from integration.test_rc6_flow import (
    ACC,
    BODY,
    COMMAND,
    HALF,
    MUST_FAIL,
    REST,
    RIGHT,
    RUN,
    TESTS,
    change,
    new,
    point,
    states,
)
from integration.test_rc6_recovery import restart

ABOVE_50 = "A percentage above 50 raises `ValueError`."
NO_CHECK = "SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n    if percent > 100:\n        raise ValueError(percent)\n=======\n>>>>>>> REPLACE\nEDIT>>>\n"
WORSE = change("    raise RuntimeError\n", "    return price - price * percent / 100\n")
UNDEFINED = TESTS.replace("discounted(10, 101)", "discounted(10, TOO_MUCH)")


@pytest.fixture
async def h(settings: Any) -> Any:
    yield Harness(build_context(settings))


def recorded(h: Harness, run: dict[str, Any]) -> list[dict[str, Any]]:
    return h.ctx.db.query("SELECT * FROM agent_tests WHERE run_id=? ORDER BY created_at", (run["id"],))


async def start(h: Harness, *replies: Any, **kw: Any) -> tuple[dict[str, Any], Any]:
    """The plan is approved; what comes first is the proposal of the tests."""
    m = h.model(*replies, *["none"] * 6)
    return await h.go(await h.settle(new(h, **kw)), command=COMMAND), m


# ---- tests that were approved -----------------------------------------------------------------------------------------------------
async def test_the_helper_of_an_approved_test_is_as_protected_as_the_test(h: Harness) -> None:  # B-1
    helped = TESTS.replace("def test_r2", "def refused(percent):\n    with pytest.raises(ValueError):\n        discounted(10, percent)\n\n\ndef test_r2").replace(
        "def test_r3_too_much():\n    with pytest.raises(ValueError):\n        discounted(10, 101)\n", "def test_r3_too_much():\n    refused(101)\n    assert 101 > 100\n"
    )
    weaker = HALF + f"<<<EDIT {ACC}\n<<<<<<< SEARCH\n    with pytest.raises(ValueError):\n        discounted(10, percent)\n=======\n    discounted(10, percent)\n>>>>>>> REPLACE\nEDIT>>>\n"
    run, m = await start(h, helped, weaker)
    run = await h.go(run, **RUN)
    assert ACC not in [f["path"] for f in ((run["approval"] or {}).get("patch") or {}).get("files", [])]
    assert "approved" in m.prompt_text(2), "the model is told why"
    assert not run["completion"] or run["completion"]["level"] != "verified"


async def test_tests_for_the_old_wording_cannot_be_approved_for_the_new_one(h: Harness) -> None:  # B-2
    run, _ = await start(h, TESTS, RIGHT)
    old = run["approval"]["digest"]
    changed = h.agent.change_requirement(h.user, run["id"], "R3", text=ABOVE_50)
    assert changed["approval"]["digest"] != old
    with pytest.raises(AgentError) as e:
        h.agent.decide(h.user, run["id"], changed["approval"]["id"], decision="approve", digest=old, **RUN)
    assert e.value.status == 409
    run = await h.go(changed, **RUN)  # the person has seen the new wording above the old test
    run = await h.go(run, **RUN)
    assert "verified" not in (states(run)["R3"], run["completion"]["level"])


async def test_taking_back_a_correction_does_not_renew_old_tests(h: Harness) -> None:  # B-2
    run, _ = await start(h, TESTS, HALF, MUST_FAIL, WORSE, REST)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert states(run)["R3"] == "failed"
    h.agent.change_requirement(h.user, run["id"], "R3", text=ABOVE_50)
    for _ in range(4):
        run = h.agent.get(h.user, run["id"])
        if run["approval"]["kind"] == "final":
            break
        run = await h.go(run, **RUN)
    assert [e for e in h.agent.events(h.user, run["id"]) if e["type"] == "taken_back"]
    assert "verified" not in (states(run)["R3"], run["completion"]["level"])


async def test_a_test_that_forgot_an_import_gets_corrected(h: Harness) -> None:  # B-3
    run, _ = await start(h, TESTS.replace("import pytest\n\n", ""), TESTS, RIGHT)
    run = await h.go(run, **RUN)
    if run["approval"]["needs_confirmation"] != ["changes_acceptance"]:  # the comparison can wait until the change is there
        run = await h.go(run, **RUN)
    assert run["approval"]["needs_confirmation"] == ["changes_acceptance"] and "+import pytest" in run["approval"]["patch"]["diff_text"]
    while run["approval"]["kind"] != "final":
        run = await h.go(run, **RUN, acknowledge=True)
    assert run["completion"]["level"] == "verified", states(run)


async def test_the_comparison_forgets_the_tests_of_an_earlier_version(h: Harness) -> None:  # B-4
    """One case passes before the change, another is broken by itself. The corrected version has other cases."""

    def cases(values: str, before: str = "") -> str:
        old = "def test_r2_ten_percent():\n    assert discounted(200, 10) == 180"
        head = f"@pytest.mark.parametrize(('price', 'percent', 'want'), [{values}])\ndef test_r2_ten_percent(price, percent, want):\n"
        return TESTS.replace(old, f"{head}{before}    assert discounted(price, percent) == want")

    broken = cases("(100, 10, 90), (200, 10, 180)", "    want = want if price == 100 else WANT\n")
    run, _ = await start(h, broken, cases("(200, 10, 180), (200, 50, 100)"), RIGHT)
    run = await h.go(run, **RUN)
    for _ in range(5):
        if not run["approval"] or run["approval"]["kind"] == "final":
            break
        run = await h.go(run, **RUN, acknowledge=True)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["completion"]["level"] == "verified", run["reason"]
    ids = [i for k in ("passed_ids", "failed_ids", "skipped_ids") for i in run["baseline"].get(k, [])]
    assert len(ids) == len(set(ids)) and not [i for i in ids if "100-10-90" in i]


async def test_going_on_without_tests_takes_the_approved_ones_out_as_well(h: Harness) -> None:  # B-6
    run, _ = await start(h, UNDEFINED, TESTS, RIGHT)
    run = await h.go(run, **RUN)
    if run["approval"]["needs_confirmation"] != ["changes_acceptance"]:
        run = await h.go(run, **RUN)
    assert run["approval"]["needs_confirmation"] == ["changes_acceptance"]
    run = await h.go(run, "reject", leave_out=True)
    copy = h.agent.engine.load(run["id"])["copy_id"]
    assert not h.text({"id": copy}, ACC), "the broken version that was approved before must not stay"
    assert not [t for t in recorded(h, run) if t["status"] == "active"] and ACC not in str(run["baseline"])
    while run["approval"] and run["approval"]["kind"] != "final":
        run = await h.go(run, **RUN, acknowledge=True)
    assert [f["path"] for f in h.agent.diff(h.user, run["id"])["files"]] == ["calc/prices.py"]


@pytest.mark.parametrize("waive", [False, True])
async def test_a_waived_neighbour_does_not_block_the_correction_of_a_test(h: Harness, waive: bool) -> None:  # B-7
    report = '<<<CALL report_wrong_test {"test": "test_r2_ten_percent", "reason": "the task says 180"}>>>'
    run, _ = await start(h, TESTS.replace("== 180", "== 181"), RIGHT, report, TESTS)
    run = await h.go(run, **RUN)
    if waive:
        run = h.agent.change_requirement(h.user, run["id"], "R3", decision="waived", decision_note="later")
    run = await h.go(run, **RUN)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and run["approval"]["needs_confirmation"] == ["changes_acceptance"], run["reason"]


async def test_a_test_is_not_compared_again_and_again(h: Harness) -> None:  # B-10
    versions = [TESTS.replace("discounted(10, 101)", f"discounted(10, LIMIT{i})") for i in range(12)]
    run, _ = await start(h, *versions, budget={"max_repairs": 0})
    proposed = 0
    for _ in range(9):
        run = await h.go(run, **RUN, acknowledge=True)
        if not run["approval"] or run["approval"].get("needs_confirmation") != ["changes_acceptance"]:
            break
        proposed += 1
    assert proposed <= 2


async def test_refusing_a_corrected_test_needs_a_correction_that_is_left(h: Harness) -> None:  # B-10
    later = TESTS.replace("    assert discounted(200, 10) == 180\n", "    assert discounted(200, 10) == 180\n    assert LATER\n")
    run, m = await start(h, later, HALF, "no answer that can be read", TESTS, REST, budget={"max_repairs": 0})
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert run["approval"]["needs_confirmation"] == ["changes_acceptance"]
    run = await h.go(run, "reject", note="Leave the test.")
    assert len(m.requests) == 4 and [i["repairs"] for i in run["items"]] == [0, 0], "no correction of the program was allowed"


# ---- what a run says about files that it did not test --------------------------------------------------------------------------------
async def test_a_cancelled_run_claims_nothing_new(h: Harness) -> None:  # B-5
    run, _ = await start(h, TESTS, RIGHT, NO_CHECK)
    run = await h.go(await h.go(run, **RUN), **RUN)
    assert run["completion"]["level"] == "verified"
    run = await h.go(await h.go(run, "reject", note="Drop the check."))
    before = states(run), run["completion"]["level"]
    run = h.agent.cancel(h.user, run["id"])
    assert (states(run), run["completion"]["level"]) == before and before[1] != "verified"
    assert "[ ] Every requirement is verified" in h.agent.report(h.user, run["id"])


async def test_an_interruption_while_a_correction_is_taken_back(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:  # B-9
    """Not a kill: the exception rolls the transaction back, as a crash would, after the files were written."""
    run, _ = await start(h, TESTS, HALF, MUST_FAIL, WORSE, REST)
    run = await h.go(await h.go(run, **RUN), **RUN)
    real, engine = engine_module.transition, h.agent.engine

    def dies(db: Any, r: Any, to: Any, **kw: Any) -> Any:
        if str(to) == "REPAIRING" and db.scalar("SELECT COUNT(*) FROM agent_events WHERE type='taken_back'"):
            raise asyncio.CancelledError("the process dies here")
        return real(db, r, to, **kw)

    monkeypatch.setattr(engine_module, "transition", dies)
    with pytest.raises(asyncio.CancelledError):
        await h.go(run, **RUN)
    monkeypatch.setattr(engine_module, "transition", real)
    copy = engine.load(run["id"])["copy_id"]
    again = await restart(h, *["none"] * 9)
    run = await again.settle(run["id"])
    worse = "RuntimeError" in again.text({"id": copy}, "calc/prices.py")
    applied = again.ctx.db.query("SELECT * FROM patches WHERE project_id=? AND status='applied'", (copy,))
    assert not worse and len(applied) == 2, "the tests and the first change; the files and their record agree"
    asked = again.ctx.providers.get("coder").prompt_text(0)
    assert "raise RuntimeError" not in asked and "taken back" in asked, "the files are shown as they are, and what was tried is said"
    if run["state"] == "BLOCKED":
        run = again.agent.resume(again.user, run["id"], action="skip")
        assert "percent / 100" not in (again.text({"id": copy}, "calc/prices.py") or "")


async def test_a_named_test_says_what_it_showed_and_loses_its_word_when_it_changes(h: Harness) -> None:  # B-11
    weaker = "SUMMARY: s\n<<<EDIT tests/test_prices.py\n<<<<<<< SEARCH\n    assert discounted(200, 10) == 180\n=======\n    assert discounted(200, 10) is not None\n>>>>>>> REPLACE\nEDIT>>>\n"
    h.model(HALF, weaker, *["none"] * 5)
    run = await h.go(await h.settle(new(h, acceptance_tests="never", add_tests=False)), command=COMMAND, run_baseline=True)
    h.agent.name_test(h.user, run["id"], "R3", path="tests/test_prices.py", name="test_total")
    run = h.agent.name_test(h.user, run["id"], "R2", path="tests/test_prices.py", name="test_discounted")
    run = await h.go(run, **RUN)
    assert states(run)["R2"] == "verified" and "without the change" not in point(run, "R3")["why"], "test_total passed before"
    run = await h.go(run, "reject", note="Simplify the test.")
    run = await h.go(run, **RUN, acknowledge=True)
    assert states(run)["R2"] != "verified", "the person named a test with another content"


# ---- decisions of a person are about what the person saw ------------------------------------------------------------------------------
async def test_a_confirmation_from_an_old_view_is_refused(h: Harness) -> None:  # B-12
    run, _ = await start(h, TESTS.split("def test_r3")[0].rstrip() + "\nFILE>>>\n", RIGHT, NO_CHECK)
    tab = await h.go(await h.go(run, **RUN), **RUN)
    run = await h.go(await h.go(tab, "reject", note="Drop the check."), **RUN)
    with pytest.raises(AgentError) as e:
        h.agent.change_requirement(h.user, run["id"], "R3", decision="confirmed", decision_note="Seen.", rev=point(tab, "R3")["rev"], content=tab["content"])
    assert e.value.status == 409 and states(h.agent.get(h.user, run["id"]))["R3"] != "confirmed"


async def test_a_result_is_not_accepted_with_points_that_were_not_seen(h: Harness) -> None:  # B-12
    run, _ = await start(h, TESTS, RIGHT)
    run = await h.go(await h.go(run, **RUN), **RUN)
    seen = run["approval"]
    h.agent.add_requirement(h.user, run["id"], text="A negative percentage raises `ValueError`.")
    with pytest.raises(AgentError) as e:
        h.agent.decide(h.user, run["id"], seen["id"], decision="approve", digest=seen["digest"])
    assert e.value.status == 409 and h.agent.get(h.user, run["id"])["state"] == "AWAITING_FINAL_APPROVAL"


async def test_the_tests_can_run_again_before_the_final_decision(h: Harness) -> None:  # E-10
    run, m = await start(h, TESTS, RIGHT)
    run = await h.go(await h.go(run, **RUN), **RUN)
    asked = len(m.requests)
    h.agent.add_requirement(h.user, run["id"], text="`total` still adds up.")
    run = h.agent.get(h.user, run["id"])
    assert point(run, "R5")["state"] == "open" and point(run, "R5")["todo"], "a point without a step says what can be done"
    run = await h.go(run, "reject", run_tests=True, command=COMMAND)
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL" and run["approval"]["data"]["purpose"] == "final"
    run = await h.go(run)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and len(m.requests) == asked, "no model is asked"
    assert run["completion"]["level"] == "partial" and ".**." not in h.agent.report(h.user, run["id"])


async def test_naming_a_test_at_the_end_uses_the_last_run(h: Harness) -> None:  # B-13
    h.model(RIGHT, *["none"] * 3)
    run = await h.go(await h.settle(new(h, acceptance_tests="never", add_tests=False)), command=COMMAND)
    run = await h.go(run, **RUN)
    run = h.agent.name_test(h.user, run["id"], "R2", path="tests/test_prices.py", name="test_discounted")
    assert point(run, "R2")["state"] == "verified", point(run, "R2")["why"]


async def test_what_the_person_repaired_is_not_credited_to_the_change(h: Harness) -> None:  # B-13
    run, _ = await start(h, TESTS, "SUMMARY: s\n<<<FILE calc/extra.py\nX = 1\nFILE>>>\n")
    run = await h.go(await h.go(run, **RUN))
    h.ctx.workspace.write(h.agent.engine.load(run["id"])["project_id"], "calc/prices.py", CALC["calc/prices.py"].replace("    return price - percent\n", BODY))
    h.agent.take_over(h.user, run["id"])
    run = await h.settle(run["id"])
    if run["approval"]["kind"] != "final":
        run = await h.go(run)
    assert "failed without the change" not in point(run, "R3")["why"]


async def test_a_run_takes_a_limited_number_of_points(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:  # B-13
    monkeypatch.setattr(service, "MAX_POINTS", 6, raising=False)
    h.model("none")
    run = await h.settle(new(h))
    for i in range(2):
        h.agent.add_requirement(h.user, run["id"], text=f"Point {i}.")
    with pytest.raises(AgentError):
        h.agent.add_requirement(h.user, run["id"], text="One too many.")


async def test_another_write_succeeds_while_a_hostile_text_is_read(h: Harness) -> None:  # B-8
    h.model("none")
    p, errors = h.project(), []
    t = threading.Thread(target=lambda: h.create(p, "Do it.", spec="See e.g. A and i.e. B now " * 2700))
    t.start()
    try:
        for _ in range(5):
            h.ctx.db.execute("UPDATE projects SET name='x' WHERE id=?", (p["id"],))
    except sqlite3.OperationalError as e:
        errors.append(e)
    t.join()
    assert not errors


# ---- answers that never end ------------------------------------------------------------------------------------------------------
LOOP = "\n\ndef test_r3_more():\n    # the same again and again\n    assert discounted(200, 10) == 180\n"


SIX = "".join(f"    assert result[{i}][0] == '{m}'\n    assert result[{i}][1] == '{n}'\n" for i, (m, n) in enumerate([("gold", "Anna"), ("silver", "Bea"), ("bronze", "Cleo")]))  # seen with a real model


@pytest.mark.parametrize("text", ["ab" * 3000, "x = 1\n" * 900, LOOP * 60, "a line that is a little longer than most\n" * 100, SIX * 8])
def test_a_loop_is_recognised(text: str) -> None:
    assert repeats("Something useful before.\n" + text)


@pytest.mark.parametrize("text", ["", "x = 1\n" * 50, SIX * 3, "".join(f"case({i}, {i * 7})\n" for i in range(900)), " " * 5000, "-" * 200 + "\n" + "words and more words, " * 60])
def test_long_lists_and_lines_are_no_loop(text: str) -> None:
    assert not repeats(text)


def test_what_is_complete_of_a_file_that_was_cut_off() -> None:
    body = re.search(r"<<<FILE [^\n]*\n(.*)FILE>>>", TESTS, re.S).group(1)  # type: ignore[union-attr]
    for end in range(len(body)):
        part = complete_part(body[:end])
        assert part in ("", body[: body.index("\n\n\ndef test_r3") + 1]), "whole tests or nothing"
    assert complete_part(body[: body.index("discounted(10, 101)")]) and not complete_part("import pytest\n\n\ndef test_r1():\n    assert")


async def test_the_complete_tests_of_an_endless_answer_are_used(h: Harness) -> None:
    endless = TESTS.split("FILE>>>")[0] + LOOP.lstrip("\n") * 400
    run, m = await start(h, endless, RIGHT)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 1, "no second request for the same thing"
    text = run["approval"]["patch"]["diff_text"]
    assert "test_r2_ten_percent" in text and "test_r3_too_much" in text
    assert text.count("def test_r3_more") <= 1 and m.closed_early == 0


async def test_an_endless_answer_is_ended_early(h: Harness) -> None:
    asked: list[int] = []

    def endless(_: Any) -> str:
        asked.append(1)
        return "Let me think about it once more.\n" * 40_000

    m = h.model(endless, TESTS, RIGHT)
    run = await h.go(await h.settle(new(h)), command=COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and "test_r3_too_much" in run["approval"]["patch"]["diff_text"]
    assert m.requests[1].params.temperature > m.requests[0].params.temperature, "the same words at the same temperature end the same way"


def test_a_complete_change_before_an_endless_explanation_is_used() -> None:
    talk = "\nI will now explain it.\n" * 200
    ans = parse_answer(RIGHT + talk, known_paths={"calc/prices.py"}, finish_reason="length")
    assert ans.changes and not ans.truncated and any("cut off" in r for r in ans.recovered), "and the person is told so"
    half = parse_answer(RIGHT + "<<<FILE calc/other.py\nx = 1\n", known_paths={"calc/prices.py"}, finish_reason="length")
    assert half.truncated or not half.changes or half.unfinished, "a file that breaks off is never used"
