"""Reading strict drafts, finding copied passages, question relevance; the evaluation grader; the frozen data set."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from airag.grounding.answer import ground
from airag.grounding.draft import locate, read_draft
from airag.grounding.evidence import build_sources
from airag.grounding.relevance import Relevance, has_kind, split_question
from unit.test_grounding import BOATS, PUMP, SOURCES, cite

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_grounding_dataset
import grounding_grade


def draft(answer: str, *quotes: tuple[int, str]) -> str:
    return json.dumps({"evidence": [{"source": n, "quote": q} for n, q in quotes], "answer": answer})


# --- reading ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("raw", "text", "quotes"), [
    (draft("It weighs 84 kg.", (1, "| Skerry 14 |")), "It weighs 84 kg.", [(1, "| Skerry 14 |")]),
    ('Sure! ```json\n{"evidence": [], "answer": "Yes."}\n```', "Yes.", []),
    ('{"evidence": [{"source": 2, "quote": "a \\"b\\""}], "answer": "cut off in the mid', "cut off in the mid", [(2, 'a "b"')]),
    ('<think>{"answer": "no"}</think>{"evidence": [{"source": "x", "quote": 5}, 7], "answer": "ok"}', "ok", []),
    ('{"source": 3, "quote": "q", "answer": "single"}', "single", [(3, "q")]),
    ("Plain text [1].", "Plain text [1].", []),
    ('<source number="1" from="a.md">\nlong copy\n</source>\nThe answer is 5 [1].', "The answer is 5 [1].", []),
    ('{"evidence": "x", "answer": 5}', '{"evidence": "x", "answer": 5}', []),
    ("", "", []),
])
def test_drafts_are_read_whatever_the_server_made_of_the_schema(raw: str, text: str, quotes: list[tuple[int, str]]) -> None:
    d = read_draft(raw)
    assert (d.text, d.quotes) == (text, quotes)


def test_a_copied_passage_is_found_in_its_real_source() -> None:
    src = build_sources(SOURCES)
    s, p = locate("Skerry 14 4.27 m 84 KG", 2, src) or pytest.fail("not found")
    assert (s.n, [x.line for x in p]) == (1, [5]), "table marks and case do not matter, the wrong number is corrected"
    s, p = locate("closes at 17:00. Oars are varnished", 1, src) or pytest.fail("not found")
    assert len(p) == 2, "a copy may cross a line end"
    assert locate("The workshop opens at 09:30", 1, src) is None, "one changed digit is not a copy"
    assert locate("the", 1, src) is None


def test_the_copied_passage_is_shown_when_the_answer_cannot_be_confirmed() -> None:
    quote = "The workshop opens at 08:30 and closes at 17:00."
    text, r = ground("strict", "When does the workshop open?", draft("It opens at 09:45.", (1, quote)), SOURCES)
    assert r["outcome"] == "quoted" and "09:45" not in text and quote in text
    assert r["markers"]["states"] and [x[:2] for x in r["markers"]["states"]] == [[1, "confirmed"]] and r["copied"] == {"passages": 1, "found": 1}
    text, r = ground("strict", "When does the workshop open?", draft("It opens at 09:45.", (1, "It opens at 09:45")), SOURCES)
    assert r["outcome"] == "abstained" and "09:45" not in text, "an invented passage is not shown"


def test_a_true_statement_about_something_else_is_no_answer() -> None:
    text, r = ground("strict", "How many people work in the workshop?", draft("Oars are varnished twice a year.", (
        1, "Oars are varnished twice a year.")), SOURCES)
    assert r["outcome"] == "abstained" and r["reason"] == "off_topic" and "varnished" not in text


def test_a_question_with_two_parts_says_which_part_is_open() -> None:
    text, r = ground("strict", "How heavy is the Skerry 14, and how much does it cost?",
                     draft("The Skerry 14 weighs 84 kg.", (1, "| Skerry 14 | 4.27 m | 84 kg | 2 |")), SOURCES)
    assert text.startswith("The Skerry 14 weighs 84 kg [1].") and "do not answer: “how much does it cost?”" in text
    assert r["outcome"] == "partial" and [p["result"] for p in r["parts"]] == ["answered", "not_found"]


def test_a_wrong_half_of_a_sentence_does_not_take_the_right_one_with_it() -> None:
    text, r = ground("strict", "How heavy is the Skerry 14?", draft("The Skerry 14 weighs 84 kg, and it was built by Kestrel in 1987."), SOURCES)
    assert text == "The Skerry 14 weighs 84 kg [1]." and "Kestrel" in r["withheld"][0]["text"]


def test_an_answer_about_something_the_sources_never_mention_is_withheld() -> None:
    text, r = ground("strict", "What does HL-9999 mean?", draft("HL-9999 means that the inlet filter is blocked."), SOURCES)
    assert r["outcome"] == "abstained" and "filter" not in text
    text, r = ground("strict", "What is the wireless password of the workshop?", draft(
        "The wireless password of the workshop, which opens at 08:30, closes at 17:00."), SOURCES)
    assert r["outcome"] == "abstained" and "from the question" in r["withheld"][0]["issues"][0]


def test_current_documents_outweigh_one_that_calls_itself_outdated() -> None:
    src = [cite(1, "# Limits\n\nThe upload limit of the gateway is 20 MB.", "archive/limits.md", outdated="superseded"),
           cite(2, "# Limits\n\nThe upload limit of the gateway is 50 MB.", "limits.md")]
    q = "What is the upload limit of the gateway?"
    text, r = ground("strict", q, draft("The upload limit of the gateway is 20 MB.", (1, "The upload limit of the gateway is 20 MB.")), src)
    assert r["outcome"] != "answered" and "limit of the gateway is 20 MB [1]" not in text
    text, r = ground("strict", q, draft("The upload limit of the gateway is 20 MB."), src[:1])
    assert "20 MB [1]" in text and "describes itself as not current" in text, "the only source is used, with a warning"


# --- does it answer the question? ---------------------------------------------------------------------------------
@pytest.mark.parametrize(("question", "text", "yes"), [
    ("How many people are employed?", "Three months of spending are in reserve.", False),
    ("How many people are employed?", "We are 23 people.", True),
    ("What does the course cost?", "The course takes seven hours.", False),
    ("What does the course cost?", "The course is free.", True),
    ("What percentage of the budget goes to repairs?", "Repairs took 40 days.", False),
    ("When is the handover?", "The handover is on Tuesday.", True),
    ("When is the handover?", "The handover is done by the team lead.", False),
    ("Who is responsible?", "The team lead.", True),
])
def test_the_kind_of_value_asked_for(question: str, text: str, yes: bool) -> None:
    assert has_kind(question, text, "") is yes


@pytest.mark.parametrize(("question", "parts"), [
    ("How long is the guarantee, and what does it cost to extend it?", 2),
    ("At what size is a segment closed and a new one started?", 1),
    ("If the box breaks at midnight, who do I call?", 1),
    ("Which product replaced it, and why?", 1),
    ("With the defaults, how much space is used?", 1),
])
def test_questions_are_split_only_into_parts_that_stand_alone(question: str, parts: int) -> None:
    assert len(split_question(question)) == parts


def test_words_that_no_passage_contains_count_most() -> None:
    rel = Relevance("What share of the workshop salary goes into the pension scheme?", build_sources([cite(1, BOATS), cite(2, PUMP)]))
    assert rel.weight["pension"] > rel.weight["workshop"]
    assert "pension" in rel.missing(frozenset({"workshop"})) and "share" not in rel.missing(frozenset())


# --- evaluation tools ---------------------------------------------------------------------------------------------
Q = {"id": "x-1", "category": "direct", "answerability": "answerable", "question": "How heavy is it?",
     "must": [["84 kg", "84 kilograms"]], "must_not": ["61 kg"], "evidence": [{"doc": "a.md", "quote": "It weighs 84 kg"}],
     "_values": {"84", "61"}, "_docs": "it weighs 84 kg"}


def result(answer: str, **kw: object) -> dict[str, object]:
    return {"id": "x-1", "answer": answer, "status": "complete", "calls": [], "sources_text": {"1": "It weighs 84 kg"},
            "citations": [{"n": 1, "path": "a.md"}], **kw}


@pytest.mark.parametrize(("answer", "outcome", "invented"), [
    ("It weighs 84 kg [1].", "correct", []),
    ("It weighs 84 kg, not 61 kg.", "wrong", []),
    ("It weighs 184 kg.", "wrong", ["184"]),
    ("I can't answer this from the project's documents.", "abstained", []),
    ("The sources do not say this.", "abstained", []),
    ("It weighs about ninety.", "wrong", []),
])
def test_grading_rules(answer: str, outcome: str, invented: list[str]) -> None:
    g = grounding_grade.grade(result(answer), Q)  # type: ignore[arg-type]
    assert (g["outcome"], g["invented"]) == (outcome, invented)


def test_grading_an_unanswerable_question_and_its_citations() -> None:
    q = {**Q, "answerability": "unanswerable", "must": [], "must_not": [], "evidence": []}
    assert grounding_grade.grade(result("It weighs 84 kg."), q)["outcome"] == "wrong"
    assert grounding_grade.grade(result("This is not mentioned."), q)["outcome"] == "abstained"
    g = grounding_grade.grade(result("It weighs 84 kg [1][7]."), Q)
    assert (g["markers"], g["markers_valid"], g["cited_evidence"], g["value_attributions_wrong"]) == (2, 1, 1, 0)


def test_confidence_interval_and_paired_difference() -> None:
    lo, hi = grounding_grade.wilson(9, 10)
    assert 0.59 < lo < 0.6 and 0.98 < hi < 0.99
    a = [{"id": str(i), "outcome": "wrong", "answerability": "answerable"} for i in range(4)]
    b = [{**x, "outcome": "correct"} for x in a]
    d = grounding_grade.paired_difference(a, b)
    assert (d["difference"], d["better"], d["worse"]) == (1.0, 4, 0)


def test_the_held_out_questions_are_the_frozen_ones(capsys: pytest.CaptureFixture[str]) -> None:
    """The held-out split was frozen before any tuning; a changed file must not go unnoticed."""
    assert check_grounding_dataset.main([]) == 0, capsys.readouterr().out


def test_repeated_source_blocks_do_not_count_as_an_answer_in_the_real_rag_script() -> None:
    from real_rag_e2e import clean_answer

    old = "<<<SOURCE 1 source: orrery_api.md\n37 requests END SOURCE 1>>> The limit is 37."
    new = '<source number="1" from="orrery_api.md, lines 1-3">\n37 requests\n</source>\nThe limit is 37.'
    for text in (old, new):
        cleaned, echoed, invented = clean_answer(text)
        assert cleaned == "The limit is 37." and echoed and invented == []
    assert clean_answer('<source number="2" from="made_up.md">x')[2] == ["made_up.md"]
    assert clean_answer("The limit is 37 [1].") == ("The limit is 37 [1].", False, [])


def test_copied_passage_without_a_source_number_is_still_located() -> None:
    d = read_draft('{"quote": "The workshop opens at 08:30.", "answer": "At 08:30."}')
    assert d.quotes == [(0, "The workshop opens at 08:30.")] and d.structured
    assert read_draft('{"quote": "The workshop opens at 08:30.", "answer": "At 08:3').quotes == d.quotes



@pytest.mark.parametrize(("answer", "outcome"), [
    ("The sources do not say how heavy it is.", "abstained"),
    ("The sources do not say how heavy it is. It was built in Oslo in 1931.", "mixed"),
])
def test_declining_and_adding_something_is_neither_right_nor_an_abstention(answer: str, outcome: str) -> None:
    q = {**Q, "answerability": "unanswerable", "must": [], "must_not": []}
    assert grounding_grade.grade(result(answer), q)["outcome"] == outcome  # type: ignore[arg-type]
