"""Findings of the engineering review of RC5 in the parts that work without a database (docs/rc5/ENGINEERING_REVIEW.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from airag.agent import prompts, proposal, spec, testing
from airag.agent.protocol import load_json, names_to_change, parse_answer, read_object
from airag.agent.repomap import analyze, role_of
from airag.workspace import safefs
from airag.workspace.patches import PatchError, apply_edits, apply_hunks, parse_unified_diff, unified_diff


def judged(output: str, command: str, code: int = 0, before: testing.Result | None = None, **kw: Any) -> tuple[testing.Result, testing.Verdict]:
    r = testing.read(output, command=command, status="completed", exit_code=code)
    return r, testing.judge(r, before, **kw)


def checked(answer: str, files: dict[str, str], **kw: Any) -> proposal.Checked:
    a = parse_answer(answer, known_paths=set(files))
    c = proposal.check(a.changes, files.get, proposal.Boundaries(), **kw)
    c.errors += a.errors
    return c


# ---- test output (B-7, B-8, C-7, C-23) -----------------------------------------------------------------------------------
@pytest.mark.parametrize(("output", "command", "code", "numbers", "proven"), [
    ("?   \texample.com/x\t[no test files]\n", "go test ./...", 0, None, False),
    ("ok  \texample.com/x\t0.002s [no tests to run]\n", "go test ./...", 0, None, False),
    ("=== RUN   TestA\n--- PASS: TestA (0.00s)\nPASS\nok  \texample.com/x\t0.002s\n", "go test -v ./...", 0, (1, 0, 0), True),
    ("--- PASS: TestA (0.00s)\n--- FAIL: TestB (0.00s)\nFAIL\nFAIL\texample.com/x\t0.002s\n", "go test -v ./...", 1, (1, 1, 0), False),
    ("running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n", "cargo test", 0, (0, 0, 0), False),
    ("running 2 tests\n\ntest result: ok. 2 passed; 0 failed; 1 ignored; 0 measured\n\n   Doc-tests x\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured\n", "cargo test", 0, (2, 0, 1), None),
    ("Test Suites: 1 failed, 1 passed, 2 total\nTests:       1 failed, 2 skipped, 5 passed, 8 total\n", "npm test", 1, (5, 1, 2), False),
    (" Test Files  1 passed (1)\n      Tests  5 passed (5)\n", "npm test", 0, (5, 0, 0), True),
    ("\n  7 passing (12ms)\n  1 failing\n\n", "npm test", 1, (7, 1, 0), False),
    ("# tests 3\n# suites 0\n# pass 3\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n", "npm test", 0, (3, 0, 0), True),
    ("100% tests passed, 0 tests failed out of 12\n", "ctest", 0, (12, 0, 0), True),
    ("[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 1\n", "mvn test", 0, (2, 0, 1), None),
    ("everything is fine\n", "./check.sh", 0, None, False),
])
def test_the_numbers_of_other_test_programs(output: str, command: str, code: int, numbers: tuple[int, int, int] | None, proven: bool | None) -> None:
    r, v = judged(output, command, code, last=True)
    assert (r.counts_known and (r.passed, r.failed, r.skipped)) == (numbers if numbers else False) or numbers is None
    if proven is not None:
        assert v.proven is proven, (v.reasons, v.unsure)
    if code or numbers is None or not numbers[0]:
        assert not v.proven


SESSION = "============================= test session starts ==============================\n"


def test_b7_all_runs_of_one_command_are_counted() -> None:
    bad = SESSION + "tests/test_a.py::test_one FAILED [100%]\n=========================== short test summary info ============================\n" \
        "FAILED tests/test_a.py::test_one - assert 0\n============================== 1 failed in 0.02s ===============================\n"
    good = SESSION + "tests/test_b.py::test_two PASSED [100%]\n============================== 1 passed in 0.02s ===============================\n"
    r, v = judged(bad + good, "pytest -v tests/test_a.py; pytest -v tests/test_b.py", 0, last=True)
    assert (r.passed, r.failed) == (1, 1) and not v.passed and "tests/test_a.py::test_one" in r.failed_ids


def test_c7_tests_with_the_same_name_keep_their_own_failure() -> None:
    out = SESSION + """
=================================== FAILURES ===================================
__________________________________ test_empty __________________________________

    def test_empty():
>       assert first([]) is None
E       IndexError: first

tests/test_a.py:7: IndexError
__________________________________ test_empty __________________________________

    def test_empty():
>       assert second([]) is None
E       KeyError: second

tests/test_b.py:9: KeyError
=========================== short test summary info ============================
FAILED tests/test_a.py::test_empty - IndexError: first
FAILED tests/test_b.py::test_empty - KeyError: second
============================== 2 failed in 0.02s ===============================
"""
    r, _ = judged(out, "pytest", 1)
    assert [(f.test, f.where, "second" in f.excerpt) for f in r.failures] == [
        ("tests/test_a.py::test_empty", "tests/test_a.py:7", False), ("tests/test_b.py::test_empty", "tests/test_b.py:9", True)]


def test_c23_parameters_reruns_and_subtests() -> None:
    out = SESSION + "tests/test_a.py::test_x[a - b] PASSED [100%]\n============================== 1 passed, 1 rerun in 0.02s ===============================\n"
    r, v = judged(out, "pytest -v", 0, last=True)
    assert r.failures == [] and r.passed == 1 and v.proven
    out = SESSION + "tests/test_a.py::test_x PASSED [100%]\n=========================== short test summary info ============================\n" \
        "SUBFAILED[i=1] tests/test_a.py::test_x - assert 0\n============================== 1 failed, 1 passed in 0.02s ===============================\n"
    r, v = judged(out, "pytest -v", 1, last=True)
    assert "tests/test_a.py::test_x" in r.failed_ids and not v.passed


def test_b9_names_are_needed_when_tests_were_changed() -> None:
    before = testing.read("3 passed in 0.1s\n", command="pytest -q", status="completed", exit_code=0)
    _, v = judged("5 passed in 0.1s\n", "pytest -q", 0, before, last=True, changed_tests={"tests/test_a.py"})
    assert v.passed and v.unsure and not v.proven
    _, v = judged("2 passed in 0.1s\n", "pytest -q", 0, before, last=True)
    assert not v.proven


# ---- suggested commands (C-24) ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("files", "want"), [
    ({"manage.py": "import django", "shop/tests.py": "from django.test import TestCase"}, "python manage.py test -v 2"),
    ({"package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'}, ""),
    ({"web/package.json": '{"scripts": {"test": "node --test"}}'}, "npm --prefix web test"),
    ({"go.mod": "module x", "main.go": "package main"}, ""),
    ({"Cargo.toml": "[package]", "src/main.rs": "fn main() {}"}, ""),
])
def test_c24_only_useful_commands_are_suggested(files: dict[str, str], want: str) -> None:
    assert testing.suggest_command(list(files), lambda p: files.get(p, "")) == want


def test_c24_unittest_discovery_starts_where_the_tests_are() -> None:
    files = {"calc/a.py": "", "tests/unit/test_mod.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"}
    assert "tests/unit" in testing.suggest_command(list(files), lambda p: files.get(p, ""))


# ---- weakened tests (C-2) -------------------------------------------------------------------------------------------------------
TEST = "import pytest\n\n\ndef test_a():\n    assert f(1) == 2\n\n\ndef test_b():\n    assert f(2) == 3\n"


@pytest.mark.parametrize("new", [
    TEST.replace("import pytest\n", "import pytest\n\npytestmark = pytest.mark.skip(reason='x')\n"),
    TEST.replace("import pytest\n", "import pytest\n\npytest.skip('x', allow_module_level=True)\n"),
    TEST.replace("def test_a", "@pytest.mark.skipif(True, reason='x')\ndef test_a"),
    TEST.replace("def test_b", "test_a.__test__ = False\n\n\ndef test_b"),
    TEST.replace("assert f(1) == 2", "f(1)"),
    TEST.replace("def test_b", "def check_b"),
])
def test_c2_switched_off_tests_are_noticed(new: str) -> None:
    assert testing.weakened("tests/test_x.py", TEST, new)


def test_c2_also_in_other_languages_and_django() -> None:
    js = "test('a', () => { expect(f(1)).toBe(2); });\ntest('b', () => { expect(f(2)).toBe(3); });\n"
    assert testing.weakened("web/a.test.js", js, js.replace("test('b'", "test.skip('b'")) and testing.weakened("web/a.test.js", js, js.split("\n")[0])
    assert role_of("shop/tests.py", "python") == "test"


@pytest.mark.parametrize(("path", "old", "new"), [
    ("conftest.py", "", "collect_ignore = ['tests/test_x.py']\n"),
    ("pytest.ini", "[pytest]\n", "[pytest]\naddopts = --deselect tests/test_x.py::test_a\n"),
    ("pyproject.toml", "[tool.pytest.ini_options]\n", '[tool.pytest.ini_options]\ntestpaths = ["none"]\n'),
    ("package.json", '{"scripts": {"test": "jest"}}', '{"scripts": {"test": "true"}}'),
])
def test_c2_configuration_that_can_hide_tests_is_noticed(path: str, old: str, new: str) -> None:
    assert testing.may_hide_tests(path, old, new) and not testing.may_hide_tests(path, old, old)


# ---- answers of models (C-4, C-5, C-6, C-18, C-19, C-21, C-22) ----------------------------------------------------------------------
RST = "Tool\n====\n\nOptions\n=======\n\n* a\n\nMore text\n"


def test_names_after_a_word_for_changing() -> None:
    f = names_to_change
    assert f("Update `csvio.dumps` to write it and `csvio.loads()` later. Modified the functions `a`, `b` and `C.d()`.") == ["csvio.dumps", "a", "b", "C.d"]
    assert f("Uses `x`. Added `y`. The updated value, `z`, stays. Fix: `w`. changes `.`") == []
    assert f("Adjusted the test and corrected the discount calculation in Line.total() to apply it. Updated the order in `Stock.low`.") == ["Line.total", "Stock.low"]
    assert f("Changed the way it works. In Line.total() nothing is new. Updated the text, as in Line.total().") == []


def test_c4_a_heading_made_of_equal_signs_is_no_separator() -> None:
    c = checked("SUMMARY: x\n<<<EDIT docs/index.rst\n<<<<<<< SEARCH\nOptions\n=======\n\n* a\n=======\nOptions\n=======\n\n* a\n* b\n>>>>>>> REPLACE\nEDIT>>>\n", {"docs/index.rst": RST})
    assert c.errors or c.edits["docs/index.rst"] == RST.replace("* a\n", "* a\n* b\n")


@pytest.mark.parametrize("end", [">>>", "</FILE>", "FILE>>", "FILE>>>.", "<<<END>>>", "END FILE>>>", "DATA>>>", "FILE >>>", "DATA>>}>", "FILE>})", "DATA>>"])
def test_c5_variants_of_the_end_mark_do_not_get_into_the_file(end: str) -> None:
    a = parse_answer(f"<<<FILE a.js\nconst a = 1;\n{end}\n\nThis adds the constant.\n", known_paths=set())
    assert not a.changes or a.changes[0]["content"] == "const a = 1;\n"
    assert a.changes or a.errors


@pytest.mark.parametrize("start", ["<<<FILE a.py>>", "<<<FILE a.py>>>", "<<<FILE `a.py` >", "FILE: a.py", "FILE a.py"])
@pytest.mark.parametrize("end", ["FILE>>>\n", "DATA>>>\n\nFILE\n", "DATA>>}>", ""])
def test_the_start_of_a_file_is_recognised_although_it_is_written_differently(start: str, end: str) -> None:
    a = parse_answer(f"SUMMARY: s\n\n{start}\nimport x\n\ny = 1\n{end}", known_paths={"a.py", "b.py"})
    assert [(c["path"], c["content"]) for c in a.changes] == [("a.py", "import x\n\ny = 1\n")] and not a.errors
    two = parse_answer(f"<<<FILE b.py\nz = 1\nDATA>>>\n\n{start}\ny = 1\n{end}", known_paths={"a.py", "b.py"})
    assert [(c["path"], c["content"]) for c in two.changes] == [("b.py", "z = 1\n"), ("a.py", "y = 1\n")], "no file is lost without a word"


def test_a_line_that_only_looks_like_a_start_is_none() -> None:
    f = lambda t: parse_answer(t, known_paths={"a.py", "b.py"}).changes  # noqa: E731
    assert f("FILE: c.py\nx = 1\n") == [] and f("The FILE a.py\nx = 1\n") == [] and f("FILE a.py and b.py\nx = 1\n") == []
    assert f("FILE a.py\n") == [] and f("FILE a.py")  == []
    assert [c["content"] for c in f("FILE: a.py\n```python\nx = 1\n```\n")] == ["x = 1\n"], "a code block is read as one"
    assert [c["path"] for c in f("<<<FILE a.py\nFILE: b.py\nFILE>>>\n")] == ["a.py"], "inside a file it is text"


def test_c5_a_missing_end_mark_does_not_put_prose_into_the_first_file() -> None:
    a = parse_answer("<<<FILE a.md\nHello\n\n<<<FILE b.md\nWorld\nFILE>>>\n", known_paths=set())
    assert [(c["path"], c["content"].strip()) for c in a.changes] == [("a.md", "Hello"), ("b.md", "World")]


def test_c6_a_snippet_does_not_replace_a_whole_file() -> None:
    old = "".join(f"export function f{i}() {{\n  return {i};\n}}\n" for i in range(20))
    c = checked("Here is the change for `web/app.js`:\n\n```js\nexport function f3() {\n  return 33;\n}\n```\n", {"web/app.js": old})
    assert c.errors and not c.edits.get("web/app.js")
    c = checked("SUMMARY: x\n<<<FILE web/app.js\nexport function f3() {\n  return 33;\n}\nFILE>>>\n", {"web/app.js": old})
    assert c.errors or c.warnings


def test_c18_a_draft_before_the_end_of_the_thinking_does_not_count() -> None:
    text = "Maybe\n<<<FILE a.py\nx = 1\nFILE>>>\nNo, wrong.\n</think>\nSUMMARY: x\n<<<FILE a.py\nx = 2\nFILE>>>\n"
    assert [c["content"] for c in parse_answer(text, known_paths=set()).changes] == ["x = 2\n"]


def test_c19_repairing_json_leaves_strings_alone() -> None:
    assert load_json('{"a": "f\\"{x:,}\\" [1,]", "b": [1, 2,],}') == {"a": 'f"{x:,}" [1,]', "b": [1, 2]}


def test_c21_edits_are_exact_or_say_what_was_tolerated() -> None:
    assert apply_edits("| a |\n| b |\n| c |\n", [("| b |", "")])[0] == "| a |\n| c |\n"
    with pytest.raises(PatchError):
        apply_edits("max_size = 10\n", [("size = 10", "size = 20")])
    text, notes = apply_edits("a = 1   \nb = 2\n", [("a = 1\nb = 2", "a = 3\nb = 2")])
    assert "a = 3" in text and notes


@pytest.mark.parametrize("line", ["# ... rest of the function", "# The rest of the file is unchanged.", "/* ... */", "// ... existing imports ...",
                                  "<!-- ... rest of the page ... -->", "# … unchanged code …"])
def test_c22_a_remark_in_place_of_code_is_refused(line: str) -> None:
    assert proposal.stands_for_code(line)


@pytest.mark.parametrize("line", ["# Existing tests", "// other imports", "# Other methods", "    ...", "# keep the rest of the numbers", "return ..."])
def test_c22_ordinary_comments_are_allowed(line: str) -> None:
    assert not proposal.stands_for_code(line)


def test_c22_a_tsconfig_may_have_comments() -> None:
    assert not checked('SUMMARY: x\n<<<FILE tsconfig.json\n{\n  // strict\n  "compilerOptions": {"strict": true}\n}\nFILE>>>\n', {}).errors


# ---- characters and line ends (A-9, B-22, C-20) ------------------------------------------------------------------------------------------
def test_a9_c20_only_a_line_feed_ends_a_line() -> None:
    old, new = "a\x0cb\nc\u2028d\ne\n", "a\x0cb\nc\u2028d\nf\n"
    diff = unified_diff("x.txt", old, new)
    assert diff.count("\n+") == 2 and "\n+f\n" in diff  # "+++ b/x.txt" and the changed line
    assert apply_hunks(old, parse_unified_diff(diff)[0]["hunks"]) == new
    added = unified_diff("x.py", "a\n", "a\n\x0cimport os\x0c\n")
    assert [ln for ln in added.split("\n") if "import os" in ln][0].startswith("+")


def test_b22_the_end_of_a_file_stays_as_it_was() -> None:
    old = "a\nb\nc\nd\ne\nf\ng\nh\ni"  # no line end at the end
    diff = unified_diff("x.txt", old, old.replace("a\n", "A\n"))
    assert apply_hunks(old.replace("i", "I"), parse_unified_diff(diff)[0]["hunks"]) == "A\nb\nc\nd\ne\nf\ng\nh\nI"
    crlf = old.replace("\n", "\r\n")
    assert apply_hunks(crlf, parse_unified_diff(diff)[0]["hunks"]) == crlf.replace("a\r\n", "A\r\n")


def test_c15_line_ends_of_a_text_that_came_back_from_a_browser() -> None:
    before = "one\r\ntwo\nthree\r\nfour\r\n"
    assert proposal.line_ends(before, "one\ntwo\nTHREE\nfour\nfive\n") == "one\r\ntwo\nTHREE\r\nfour\r\nfive\r\n"


# ---- paths (A-8, A-13, B-14) ----------------------------------------------------------------------------------------------------------------
def test_a8_what_a_pattern_covers() -> None:
    def refused(pattern: str, path: str) -> bool:
        return bool(proposal.Boundaries(protected=[proposal.tidy_pattern(pattern)]).problem(path))

    assert all(refused(p, "src/api/v1.py") for p in ("src", "src/", "./src/api", "src/**", "**/v1.py", "SRC/api/v1.py", "src/api/v1.py"))
    assert refused("**/migrations/**", "migrations/0001.py") and not refused("src/api", "src/apiary.py")


def test_a13_git_directories_are_out_of_reach_at_any_depth(tmp_path: Path) -> None:
    for path in ("sub/.git/config", ".GIT/config", "a/.Git/hooks/pre-commit"):
        with pytest.raises(safefs.PathError):
            safefs.normalize_rel(path)
    safefs.write_file(str(tmp_path), "run.sh", b"#!/bin/sh\n", mode=0o755)
    safefs.write_file(str(tmp_path), "run.sh", b"#!/bin/sh\necho\n")
    assert (tmp_path / "run.sh").stat().st_mode & 0o777 == 0o755


# ---- plans (C-27) ------------------------------------------------------------------------------------------------------------------------------------
def test_c27_what_is_corrected_in_a_plan_and_what_is_not() -> None:
    def plan(text: str) -> Any:
        return read_object(text, prompts.PLAN_SCHEMA, prompts.tidy_plan)

    v, _ = plan('{"steps": {"description": "Do it\\nnow", "files": [{"path": "a.py"}], "kind": "Implementation"}, "questions": null, "assumptions": "one"}')
    assert v["steps"] == [{"title": "Do it", "description": "Do it\nnow", "files": ["a.py"], "kind": "code", "depends_on": []}] and v["assumptions"] == ["one"]
    for bad in ('{"understanding": "x"}', '{"steps": []}', '{"steps": [{"files": ["a.py"]}]}', '{"steps": [{"title": "t", "kind": "deploy"}]}', '{"steps": [5]}'):
        assert plan(bad)[0] is None, bad


# ---- specifications (C-1, C-26) -------------------------------------------------------------------------------------------------------------------------
def test_c1_a_long_section_is_cut_with_a_remark() -> None:
    text = "# Import\n\n" + "\n\n".join(f"Paragraph {i} about {'rounding of prices' if i == 40 else 'something else'}." for i in range(300))
    body, missing = spec.select(spec.parse(text), "rounding prices", 300)
    assert missing == ["Import (partly shown)"] and body.startswith("# Import") and "Paragraph 40 " in body and "are not shown]" in body
    body, missing = spec.select(spec.parse("x" * 50_000), "", 300)
    assert 80 <= len(body) <= 1500 and "not shown" in body and missing


@pytest.mark.parametrize("text", [
    "Acceptance criteria\n-------------------\n\n- the header is there\n\nRestrictions\n============\n\n- no new packages\n",
    "**Acceptance criteria**\n\n- the header is there\n\n**Restrictions:**\n\n- no new packages\n",
    "Acceptance criteria:\n- the header is there\n\nRestrictions:\n- no new packages\n",
])
def test_c26_other_kinds_of_headings(text: str) -> None:
    s = spec.parse(text)
    assert (s.criteria, s.restrictions) == (["the header is there"], ["no new packages"])


def test_c26_german_headings_and_rate_limits() -> None:
    s = spec.parse("# Export\n\n## Anforderungen\n\n- CSV mit Kopfzeile\n\n## Akzeptanzkriterien\n\n- Leere Liste gibt nur den Kopf\n\n## Einschränkungen\n\n- keine neuen Pakete\n")
    assert (s.requirements, s.criteria, s.restrictions) == (["CSV mit Kopfzeile"], ["Leere Liste gibt nur den Kopf"], ["keine neuen Pakete"])
    assert spec.parse("## Rate limits\n\n- 10 requests per second\n").restrictions == []
    table = spec.parse("a | b\n---|---\n1 | 2\n\n- item\n---\n\ntext\n")
    assert len(table.sections) == 1


# ---- repository map (A-7, C-25) ------------------------------------------------------------------------------------------------------------------------------
def test_a7_signatures_hide_secret_defaults() -> None:
    f = analyze("a.py", "def connect(user, password='hunter2-Secret-99', *, n=3):\n    '''Uses password=hunter2-Secret-99 at first.'''\n")
    assert "hunter2" not in f.symbols[0].signature + f.symbols[0].doc and "def connect(user" in f.symbols[0].signature


def test_c25_kinds_of_files() -> None:
    assert [role_of(p, analyze(p, "").language) for p in ("spec/reader.py", "app/page.mts", "app/Page.vue")] == ["source"] * 3
