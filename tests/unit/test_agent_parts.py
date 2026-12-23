"""The parts of the coding agent that work on text alone: states, specifications, answers of models, changes, test output."""

from __future__ import annotations

import time

import pytest

from airag.agent import spec as specs
from airag.agent import testing
from airag.agent.budget import BudgetError, Meter, defaults, validate
from airag.agent.context import ContextTooSmall, Part, build, excerpt, room_for_input
from airag.agent.prompts import PLAN_SCHEMA
from airag.agent.proposal import Boundaries, check, matches
from airag.agent.protocol import check as check_value
from airag.agent.protocol import parse_answer, read_object, strip_thinking
from airag.agent.states import ACTIVE, STOPPED, TERMINAL, TRANSITIONS, WAITING, State
from airag.config import AgentSettings
from airag.workspace.patches import PatchError, apply_edits, change_blocks

# ---- states --------------------------------------------------------------------------------------------------------


def test_every_state_belongs_to_one_group_and_every_unfinished_run_can_be_stopped() -> None:
    groups = [ACTIVE, WAITING, STOPPED, TERMINAL]
    assert sorted(s for g in groups for s in g) == sorted(State)
    for s in ACTIVE | WAITING:
        assert {State.PAUSED, State.BLOCKED, State.CANCELLED} <= TRANSITIONS[s]
    assert all(not TRANSITIONS[s] for s in TERMINAL)


def test_nothing_is_tested_or_completed_without_passing_a_state_in_which_a_person_decides() -> None:
    before = {to: {s for s in State if to in TRANSITIONS[s] and s not in STOPPED} for to in State}
    assert before[State.TESTING] == {
        State.AWAITING_PLAN_APPROVAL,
        State.AWAITING_PATCH_APPROVAL,
        State.AWAITING_EXECUTION_APPROVAL,
    }
    assert before[State.COMPLETED] == {State.AWAITING_FINAL_APPROVAL}


# ---- specifications ------------------------------------------------------------------------------------------------
SPEC = """# Export

Intro text.

## Requirements
- CSV files must use `;`
  and a header line
- Write `src/export.py`

## Out of scope
- Excel

## Acceptance criteria
### Behaviour
1. The header is always there
2. Empty lists give
   only the header

```md
## Not a heading
- not an item
```

## Testing
    python -m pytest tests/test_export.py -q
- [ ] All tests pass
- Never change `tests/legacy/`
"""


def test_a_specification_is_read_without_a_model() -> None:
    s = specs.parse(SPEC)
    assert [x.title for x in s.sections] == ["Export", "Requirements", "Out of scope", "Acceptance criteria", "Behaviour", "Testing"]
    assert s.criteria == ["The header is always there", "Empty lists give only the header", "All tests pass"]
    assert s.requirements == ["CSV files must use `;` and a header line", "Write `src/export.py`"]
    assert s.restrictions == ["Excel", "Never change `tests/legacy/`"]
    assert s.paths == ["src/export.py", "tests/legacy/"]
    assert s.test_commands == ["python -m pytest tests/test_export.py -q"]
    assert s.sections[4].trail == "Export > Acceptance criteria"


def test_sections_that_do_not_fit_are_named_and_criteria_are_kept() -> None:
    text = SPEC + "\n## History\n" + "Long story about something else.\n" * 200
    body, dropped = specs.select(specs.parse(text), "write the header of the export", 400)
    assert dropped == ["History"]
    assert "The header is always there" in body and "Long story" not in body
    assert specs.select(specs.parse(SPEC), "", 10_000) == ("\n".join(SPEC.splitlines()), [])


# ---- answers of models ---------------------------------------------------------------------------------------------
def test_calls_and_changes_in_one_answer() -> None:
    a = parse_answer(
        'I need more.\n<<<CALL read_file {"path": "a.py", "start_line": 3}>>>\n<<<CALL find_symbol {"name": "x}>>>y"}>>>',
        known_paths=set(),
    )
    assert [(c.tool, c.args) for c in a.calls] == [
        ("read_file", {"path": "a.py", "start_line": 3}),
        ("find_symbol", {"name": "x}>>>y"}),
    ]
    assert not a.errors and a.usable


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ('<<<CALL run_shell {"cmd": "ls"}>>>', "there is no tool 'run_shell'"),
        ('<<<CALL read_file {"file": "a.py"}>>>', "path is missing"),
        ('<<<CALL read_file {"path": "a.py", "mode": "w"}>>>', "mode is not a known field"),
        ('<<<CALL read_file {"path": "a.py", "start_line": 0}>>>', "out of range"),
        ('<<<CALL read_file {"path": >>>', "not complete"),
        ("<<<CALL read_file {'path': 'a.py'}>>>", "not valid JSON"),
    ],
)
def test_unusable_calls_are_reported_and_never_guessed(answer: str, problem: str) -> None:
    a = parse_answer(answer, known_paths=set())
    assert not a.calls
    assert any(problem in e for e in a.errors), a.errors


def test_the_same_call_twice_is_one_call() -> None:
    one = '<<<CALL search_text {"query": "abc"}>>>\n'
    assert len(parse_answer(one * 5, known_paths=set()).calls) == 1


def test_an_answer_that_was_cut_off_is_not_used() -> None:
    a = parse_answer("SUMMARY: x\n<<<FILE a.py\nprint(1)\n", known_paths={"a.py"}, finish_reason="length")
    assert a.truncated and not a.usable


def test_changes_as_json_and_as_a_named_code_block() -> None:
    a = parse_answer(
        '{"tool": "propose_changes", "arguments": {"summary": "s", "changes": [{"path": "a.py", "action": "edit",'
        ' "edits": [{"find": "1", "replace": "2"}]}, {"path": "old.py", "action": "delete"}]}}',
        known_paths=set(),
    )
    assert [c["action"] for c in a.changes] == ["edit", "delete"] and not a.errors
    b = parse_answer("Here is the file `pkg/a.py`:\n\n```python\nx = 1\n```\n", known_paths={"pkg/a.py"})
    assert b.changes[0]["path"] == "pkg/a.py" and b.changes[0]["content"] == "x = 1\n"
    assert b.recovered


def test_reasoning_is_not_part_of_the_answer() -> None:
    assert strip_thinking("<think>\n<<<DELETE a.py>>>\n</think>\nok") == "ok"
    assert strip_thinking("<think>never finished <<<DELETE a.py>>>") == ""
    assert not parse_answer("<think><<<DELETE a.py>>></think>Nothing to do.", known_paths={"a.py"}).changes


def test_a_plan_is_found_between_other_text_and_checked() -> None:
    good = '{"understanding": "u", "steps": [{"title": "t", "description": "d", "kind": "code", "files": ["a.py"]}],}'
    value, problems = read_object(f"Sure! {{ here:\n```json\n{good}\n```\nDone.", PLAN_SCHEMA)
    assert value and not problems
    value, problems = read_object('{"understanding": "u", "steps": []}', PLAN_SCHEMA)
    assert value is None and "steps has 0 entries" in problems[0]
    assert read_object("no json", PLAN_SCHEMA)[1] == ["the answer contains no complete JSON object"]


def test_schema_check_knows_that_true_is_not_a_number() -> None:
    assert check_value(True, {"type": "integer"}) and not check_value(1, {"type": "integer"})


# ---- changes -------------------------------------------------------------------------------------------------------
def test_blocks_of_an_answer() -> None:
    text = (
        "SUMMARY: two files\n<<<FILE new.py\n```python\nx = 1\n```\nFILE>>>\n<<<EDIT a.py\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE\n"
        "EDIT>>>\n<<<EDIT a.py\n<<<<<<< SEARCH\nc\n=======\n>>>>>>> REPLACE\nEDIT>>>\n<<<DELETE old.py>>>\n"
    )
    blocks, rest, unfinished = change_blocks(text)
    assert [(b.path, b.kind) for b in blocks] == [("new.py", "write"), ("a.py", "edit"), ("old.py", "delete")]
    assert blocks[0].content == "x = 1\n"
    assert blocks[1].edits == [("a", "b"), ("c", "")]
    assert rest.strip() == "SUMMARY: two files" and unfinished == ""


FILE = "def a():\n    x = 1\n    return x\n\n\ndef b():\n    x = 1\n    return x + 1\n"


def test_an_edit_names_exactly_one_place() -> None:
    assert apply_edits(FILE, [("    return x + 1", "    return 2")])[0].endswith("return 2\n")
    with pytest.raises(PatchError, match=r"occur 2 times \(lines 2, 7\)"):
        apply_edits(FILE, [("    x = 1", "    x = 2")])
    with pytest.raises(PatchError, match="not in the file"):
        apply_edits(FILE, [("    y = 1", "    y = 2")])


def test_an_edit_with_other_indentation_is_adjusted_and_noted() -> None:
    text, notes = apply_edits(FILE, [("x = 1\nreturn x + 1", "x = 5\nif x:\n    return x")])
    assert text.endswith("def b():\n    x = 5\n    if x:\n        return x\n")
    assert notes == ["the edit: indentation adjusted"]


# ---- checks before a person sees a change --------------------------------------------------------------------------
def _check(changes, files, bounds=None, **kw):
    return check(changes, files.get, bounds or Boundaries(), **kw)


def _write(path, content):
    return {"path": path, "action": "write", "content": content, "must_be_new": False}


@pytest.mark.parametrize(
    ("path", "bounds", "problem"),
    [
        ("../x.py", None, "not a valid path"),
        (".git/config", None, "not a valid path"),
        (".env", None, "credential file"),
        ("src/a.py", Boundaries(protected=["src/"]), "protected"),
        ("other/a.py", Boundaries(allowed=["src/", "tests/*.py"]), "outside the files"),
        ("src/keep.py", Boundaries(allowed=["src/"], protected=["src/keep.py"]), "protected"),
    ],
)
def test_paths_that_a_run_must_not_change(path: str, bounds: Boundaries | None, problem: str) -> None:
    r = _check([_write(path, "x = 1\n")], {}, bounds)
    assert not r.edits and problem in r.errors[0]


def test_patterns() -> None:
    assert matches("src/a/b.py", "src/") and matches("src/a/b.py", "src/*.py") and matches("a.py", "./a.py")
    assert not matches("srcs/a.py", "src") and not matches("a.py", "")


@pytest.mark.parametrize(
    "line",
    [
        "# ... rest of the code unchanged ...",
        "    # existing code here",
        "// ... (rest of file remains the same)",
        "# ... existing methods ...",
        "[rest of the file unchanged]",
    ],
)
def test_a_remark_instead_of_code_is_refused(line: str) -> None:
    r = _check([_write("a.txt", f"first\n{line}\n")], {"a.txt": "first\nsecond\n"})
    assert "stands for code that is missing" in r.errors[0]


@pytest.mark.parametrize("line", ["# The rest of the list is sorted by name.", "    existing = code", "# TODO: remove unused imports"])
def test_ordinary_comments_are_not_mistaken_for_one(line: str) -> None:
    assert not _check([_write("a.txt", f"{line}\n")], {}).errors


def test_a_file_that_no_longer_parses_is_refused() -> None:
    r = _check([_write("a.py", "def a(:\n")], {"a.py": "a = 1\n"})
    assert "syntax error in line 1" in r.errors[0]
    assert "not valid JSON" in _check([_write("a.json", "{")], {}).errors[0]
    broken_before = _check([_write("a.py", "def a(:\n")], {"a.py": "def b(:\n"})
    assert not broken_before.errors and broken_before.warnings[0]["code"] == "syntax"


def test_functions_that_disappear_are_refused_once_and_then_shown_as_a_warning() -> None:
    old, new = "def a(): pass\ndef b(): pass\n", "def a(): return 1\n"
    r = _check([_write("m.py", new)], {"m.py": old})
    assert "no longer contains b" in r.errors[0]
    r = _check([_write("m.py", new)], {"m.py": old}, insist=True)
    assert not r.errors and r.warnings == [{"code": "removed", "text": "m.py: no longer defines b"}]


def test_line_ends_are_kept_and_unchanged_files_are_dropped() -> None:
    r = _check([_write("a.txt", "one\nTWO\n"), _write("b.txt", "same\n")], {"a.txt": "one\r\ntwo\r\n", "b.txt": "same\n"})
    assert r.edits == {"a.txt": "one\r\nTWO\r\n"}
    assert "identical" in _check([_write("b.txt", "same")], {"b.txt": "same\n"}).errors[0]


def test_limits_count_all_changes_of_a_run() -> None:
    b = Boundaries(max_files=2, max_changed_lines=5)
    r = _check([_write("c.txt", "1\n2\n")], {}, b, already={"a.txt": (1, 1), "b.txt": (2, 0)})
    assert len(r.errors) == 2 and "3 files" in r.errors[0] and "6 lines" in r.errors[1]


def test_weaker_tests_are_pointed_out() -> None:
    old = "def test_a():\n    assert f() == 1\n    assert g()\n\ndef test_b():\n    assert h()\n"
    new = "def test_a():\n    assert f() == 2\n\n@skip\ndef test_b():\n    assert h()\n"
    r = _check([_write("tests/test_x.py", new)], {"tests/test_x.py": old})
    texts = [w["text"] for w in r.warnings]
    assert any("test_a checks less" in t for t in texts) and any("test_b is skipped" in t for t in texts)


def test_a_new_secret_is_a_warning_and_a_hidden_value_is_never_written() -> None:
    r = _check([_write("a.py", 'API_KEY = "' + "sk-" + "a1b2" * 9 + '"\n')], {})
    assert [w["code"] for w in r.warnings] == ["secret"]
    r = _check([_write("a.txt", "key = [REDACTED-SECRET]\n")], {"a.txt": "key = value\n"})
    assert "hides a value" in r.errors[0]


# ---- test output ---------------------------------------------------------------------------------------------------
VERBOSE = """============================= test session starts ==============================
tests/test_a.py::test_one PASSED                                         [ 33%]
tests/test_a.py::test_two FAILED                                         [ 66%]
tests/test_a.py::test_three SKIPPED (later)                              [100%]

=================================== FAILURES ===================================
___________________________________ test_two ___________________________________
tests/test_a.py:8: in test_two
    assert f(1) == 2
E   assert 1 == 2
E    +  where 1 = f(1)
=========================== short test summary info ============================
FAILED tests/test_a.py::test_two - assert 1 == 2
=================== 1 failed, 1 passed, 1 skipped in 0.02s ====================
"""


def _read(text=VERBOSE, status="failed", code=1, **kw):
    return testing.read(text, command="python -m pytest -v", status=status, exit_code=code, **kw)


def test_pytest_output_is_read() -> None:
    r = _read()
    assert (r.passed, r.failed, r.skipped, r.counts_known, r.ok) == (1, 1, 1, True, False)
    assert r.failures[0].test == "tests/test_a.py::test_two" and r.failures[0].message.startswith("assert 1 == 2")
    assert testing.Result.from_dict(r.to_dict()) == r


def _passing(*names: str, skipped: int = 0) -> testing.Result:
    lines = "".join(f"t.py::{n} PASSED [ 1%]\n" for n in names)
    tail = f", {skipped} skipped" if skipped else ""
    return _read(f"{lines}===== {len(names)} passed{tail} in 0.01s =====\n", "completed", 0)


def test_what_counts_as_passed() -> None:
    before = _passing("a", "b")
    assert testing.judge(_passing("a", "b", "c"), before).passed
    lost = testing.judge(_passing("a"), before)
    assert not lost.passed and lost.lost == ["t.py::b"]
    assert testing.judge(_passing("a"), before, removed_tests={"t.py::b"}).passed
    assert not testing.judge(_read("===== no tests ran in 0.01s =====", "completed", 0), None).passed
    assert not testing.judge(_read("===== 3 skipped in 0.01s =====", "completed", 0), None).passed
    assert not testing.judge(_read("===== 1 passed in 0.01s =====", "completed", 0, truncated=True), None).passed
    assert not testing.judge(_read("", "timeout", None), None).passed


def test_failures_from_before_only_count_at_the_end() -> None:
    before, now = _read(), _read()
    assert testing.judge(now, before, last=False).passed
    v = testing.judge(now, before, last=True)
    assert not v.passed and v.still_failing == ["tests/test_a.py::test_two"]


def test_an_unknown_runner_gives_an_exit_code_and_nothing_more() -> None:
    r = testing.read("all good", command="make check", status="completed", exit_code=0)
    verdict = testing.judge(r, None)
    assert not r.counts_known and verdict.passed and not verdict.proven
    assert verdict.unsure == ["the output of this command is not understood as a test run; only the exit code is known"]


def test_dropped_tests_have_the_names_of_both_runners() -> None:
    names = testing.dropped_tests("tests/test_a.py", "class T:\n    def test_x(self): assert 1\n", None)
    assert {"tests/test_a.py::T::test_x", "tests.test_a.T.test_x", "test_a.T.test_x"} <= names


def test_suggested_commands() -> None:
    files = {"tests/test_a.py": "def test_a(): pass", "package.json": '{"scripts": {"test": "node --test"}}'}
    assert testing.suggest_command(["tests/test_a.py"], files.get).startswith("python -m pytest")
    assert testing.suggest_command(["package.json"], files.get) == "npm test"
    assert testing.suggest_command(["a.c"], files.get) == ""


# ---- context and budget --------------------------------------------------------------------------------------------
def test_required_parts_are_never_left_out() -> None:
    task = Part("request", "Task", "x" * 400, required=True)
    with pytest.raises(ContextTooSmall):
        build([task], 50)
    big = Part("file", "Files", "y" * 4000, "big.py", "1", rank=1, smaller=Part("file", "Files", "outline", "big.py", "1", "outline"))
    small = Part("file", "Files", "z" * 80, "small.py", "2", rank=2)
    built = build([big, small, task], 200)
    assert [p.mode for p in built.included] == ["outline", "complete", "complete"]
    assert built.text.endswith("x" * 400) and built.text.count("## Files") == 1
    assert built.manifest()["left_out"][0]["why"] == "no room; shown as outline"


def test_the_same_content_is_included_once() -> None:
    a = Part("file", "Files", "text", "a.py", "1")
    assert len(build([a, Part("file", "Other", "text", "a.py", "1")], 1000).included) == 1


def test_a_small_window_is_shared_between_question_and_answer() -> None:
    room, answer = room_for_input(4096, 4096)
    assert answer == 1638 and room + answer < 4096
    assert room_for_input(100_000, 4096)[1] == 4096


def test_excerpts_say_which_lines_they_show() -> None:
    text = "\n".join(f"l{i}" for i in range(1, 101))
    out, shown = excerpt(text, [(10, 12), (15, 15), (50, 50)], pad=1)
    assert out.splitlines()[0] == "[lines 9 to 16 of 100]" and shown == 11


def test_limits_are_checked() -> None:
    base = defaults(AgentSettings())
    assert validate({"max_requests": 5, "max_files": None}, base)["max_requests"] == 5
    for bad in ({"max_requests": 0}, {"nope": 1}, {"max_files": True}, {"max_minutes": float("nan")}, {"max_minutes": "1"}):
        with pytest.raises(BudgetError):
            validate(bad, base)
    assert "limit of 40" in Meter.exhausted(Meter.__new__(Meter), base, {"requests": 40, "input_tokens": 0, "output_tokens": 0, "active_s": 0})


# ---- hostile input -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("piece", ["{", '{"a":', "<<<CALL x {", "```\n", "<<<FILE a\n", "<<<<<<< SEARCH\n", "- a\n  ", "# a\n", "`a/" * 3, "::"])
def test_long_strange_answers_are_read_in_bounded_time(piece: str) -> None:
    text = piece * (200_000 // len(piece))
    t = time.process_time()
    parse_answer(text, known_paths={"a"})
    read_object(text, PLAN_SCHEMA)
    specs.parse(text)
    testing.read(text, command="pytest", status="failed", exit_code=1)
    assert time.process_time() - t < 6


def test_marks_and_line_numbers_that_small_models_copy() -> None:
    """Both seen with a real 3B model: the end mark with which files are shown, and numbers in front of every line."""
    ans = parse_answer("SUMMARY: s\n<<<FILE a.py\nX = 1\nDATA>>>\n\nFILE\n", known_paths={"a.py"})
    assert [c["content"] for c in ans.changes] == ["X = 1\n"] and not ans.errors and not ans.truncated

    def new(path: str, text: str):
        return check([{"path": path, "action": "create", "content": text}], lambda p: None, Boundaries())

    done = new("a.py", " 1: def f(x):\n 2:     return x\n 3:\n 4: Y = 1\n")
    assert done.edits == {"a.py": "def f(x):\n    return x\n\nY = 1\n"} and [w["code"] for w in done.warnings] == ["adjusted"]
    numbers = "1: one\n2: two\n"
    assert new("a.yaml", numbers).edits == {"a.yaml": numbers}, "that is what this file says"
    assert new("a.py", "{\n1: 'one'}\n").edits == {"a.py": "{\n1: 'one'}\n"}
    assert new("a.py", "1: def f(x)\n2:     return x\n").errors
