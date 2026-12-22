"""Statements can be true and still be no answer, or be true of something else. Own documents, not from any evaluation set."""

from __future__ import annotations

import json
from typing import Any

import pytest

from airag.grounding.answer import ground
from airag.grounding.evidence import outdated_reason
from airag.grounding.relevance import has_kind

ERRORS = """## Error codes

| Code | Meaning | What to do |
|---|---|---|
| E-12 | The drum is unbalanced | Spread the laundry and start again |
| E-31 | No water | Open the tap |
| E-47 | The door is open | Close the door |
"""
PLANS = """# Plans

| Plan | Projects | Storage |
|---|---|---|
| Alder | 5 | 20 GB |
| Birch | 40 | 200 GB |
"""
OLD_PLANS = "> Replaced by plans.md in January 2025.\n\n" + PLANS.replace("| 40 |", "| 25 |")
BIKE = """# Tern cargo bike

The Tern weighs 31 kg. It is 1.9 m long and carries two children. The course for new riders takes one evening.
Three helmets are included instead of two.
"""


def cite(**docs: str) -> list[dict[str, Any]]:
    return [{"n": i, "path": name.replace("_", "-") + ".md", "text": text, "start_line": 1, "end_line": text.count("\n") + 1,
             "heading": "", "outdated": outdated_reason(name, text)} for i, (name, text) in enumerate(docs.items(), 1)]


def ask(question: str, answer: str, citations: list[dict[str, Any]], quote: str = "") -> tuple[str, dict[str, Any]]:
    return ground("strict", question, json.dumps({"quote": quote, "answer": answer}), citations)


@pytest.mark.parametrize(("answer", "shown"), [
    ("Open the tap.", True),
    ("E-31 means that there is no water.", True),
    ("For E-31, open the tap.", True),
    ("Spread the laundry and start again.", False),       # E-12
    ("For E-31, close the door.", False),                 # E-47
    ("For E-31, spread the laundry and start again.", False),
])
def test_what_a_table_says_about_another_code_is_no_answer(answer: str, shown: bool) -> None:
    text, report = ask("The washing machine shows E-31. What should I do?", answer, cite(errors=ERRORS))
    assert (report["outcome"] == "answered") is shown, (text, report)
    assert shown or answer.rstrip(".") not in text


def test_a_sentence_that_repeats_the_question_is_no_answer() -> None:
    text, report = ask("The washing machine shows E-31. What should I do?", "The washing machine shows E-31.", cite(errors=ERRORS))
    assert report["outcome"] == "abstained", text


def test_the_value_of_an_outdated_document_is_replaced_by_the_current_one() -> None:
    question, answer = "How many projects can I have on the Birch plan?", "You can have 25 projects on the Birch plan."
    docs = cite(plans_2023=OLD_PLANS, plans=PLANS)
    text, report = ask(question, answer, docs)
    assert report["outcome"] == "quoted" and report["withheld"], report
    assert "25" not in text and "The current one says:" in text and "Plan: Birch; Projects: 40; Storage: 200 GB [2]" in text  # a row needs the names of its columns
    # Without a current document the old value is all there is, and the answer says so.
    text, _ = ask(question, answer, docs[:1])
    assert "25 projects" in text and "describes itself as not current" in text
    # Somebody who asks about the past wants the old one.
    text, report = ask("How many projects did the Birch plan have before 2025?", "The Birch plan had 25 projects.", docs)
    assert report["outcome"] == "answered" and "25" in text


@pytest.mark.parametrize(("question", "answer", "shown"), [
    ("How heavy is the Tern?", "The Tern weighs 31 kg.", True),
    ("How heavy is the Tern?", "The Tern is 1.9 m long.", False),
    ("How long is the Tern?", "The Tern is 1.9 m long.", True),
    ("What does the course for new riders cost?", "The course for new riders takes one evening.", False),
    ("What does the Tern cost?", "The Tern costs three helmets instead of two.", False),
])
def test_an_answer_needs_the_measure_that_was_asked_for(question: str, answer: str, shown: bool) -> None:
    text, report = ask(question, answer, cite(bike=BIKE))
    assert (report["outcome"] == "answered") is shown, (text, report)


@pytest.mark.parametrize(("question", "text", "around", "yes"), [
    ("How heavy is the crate?", "| Crate | 12.5 |", "Item | Weight in kg", True),        # the unit is in the header
    ("How heavy is the crate?", "The crate holds 12 bottles.", "", False),
    ("How long must a password be?", "A password has at least 12 characters.", "", True),
    ("How long is the pass valid?", "The pass is valid until further notice.", "", True),
    ("How long does delivery take?", "Delivery costs 4 euros.", "", False),
    ("How old must I be?", "Riders must be 16 or older.", "", True),
    ("How old is the mill?", "The mill was built in 1788.", "", True),
    ("How warm is the pool?", "The pool is 27 °C.", "", True),
    ("How warm is the pool?", "The pool is 25 m long.", "", False),
    ("How wide is the gate?", "The gate is 90 cm wide.", "", True),
    ("How far in advance must I book?", "Book two weeks before the visit.", "", True),
    ("What does parking cost?", "Parking is free.", "", True),
    ("What does parking cost?", "Parking is 2.50 per hour.", "Prices in euros", True),
    ("What does parking cost?", "The car park has 40 spaces.", "Prices", False),
    ("Which environment variable sets the log level?", "Set APP_LOG_LEVEL to debug.", "", True),
    ("Which environment variable sets the log level?", "log: level: info, file: app/main.log", "", False),
    ("Which option is cheaper?", "The small van is cheaper.", "", True),
    ("At what size is a new file started?", "Close the file and start a new one.", "", False),
])
def test_the_kind_of_value_a_question_asks_for(question: str, text: str, around: str, yes: bool) -> None:
    assert has_kind(question, text, around) is yes


CARE = """# Two plans

| Service | Alder | Alder Plus |
|---|---|---|
| Window cleaning | every three months | every month |
| Price | 20 euros | 35 euros |
"""


@pytest.mark.parametrize(("answer", "shown"), [
    ("Window cleaning is every month in Alder Plus.", True),
    ("Window cleaning is every three months in Alder.", True),
    ("Window cleaning is every three months in Alder Plus.", False),
    ("Window cleaning is every month in Alder.", False),
])
def test_how_often_is_read_from_the_named_column(answer: str, shown: bool) -> None:
    plan = "Alder Plus" if "Plus" in answer else "Alder"
    _, report = ask(f"How often is window cleaning included in {plan}?", answer, cite(care=CARE))
    assert (report["outcome"] == "answered") is shown, report


def test_a_longer_column_name_does_not_name_the_shorter_one() -> None:
    for answer, shown in (("Alder Plus costs 35 euros.", True), ("Alder Plus costs 20 euros.", False), ("Alder costs 35 euros.", False)):
        _, report = ask("What does it cost?", answer, cite(care=CARE))
        assert (report["outcome"] == "answered") is shown, (answer, report)


STOCK = """| Item | Bottles | Reorder level | Storage |
|---|---|---|---|
| Nesta ear drops | 37 | 15 | room temperature |
| Orwin cream | 12 | 9 | fridge |
"""


@pytest.mark.parametrize(("question", "text", "answer", "shown"), [
    ("When do the Nesta ear drops expire?", STOCK, "The Nesta ear drops expire after 15 days.", False),
    ("What is the reorder level of the Nesta ear drops?", STOCK, "The reorder level of the Nesta ear drops is 15.", True),
    ("Do children pay on the ferry?", "Children under 6 travel free on the ferry.", "Children under 6 years travel free on the ferry.", True),
    ("What does the Eastside pool cost?", "Prices are in dollars.\n\n| Pool | Adult |\n|---|---|\n| Eastside | 5.50 |\n| Mill | 6.20 |\n",
     "The Eastside pool costs $5.50.", True),
])
def test_a_unit_must_come_from_the_document(question: str, text: str, answer: str, shown: bool) -> None:
    _, report = ask(question, answer, cite(doc=text))
    assert (report["outcome"] == "answered") is shown, report


def test_a_condition_that_both_documents_give_does_not_hide_a_conflict() -> None:
    text, report = ask("How big is the deposit for a wedding?", "The deposit for a wedding is 150 euros.", cite(
        prices="Deposit: for a wedding above 500 euros we take 150 euros when the date is booked.",
        terms="For a wedding above 500 euros, a deposit of 100 euros is due when the date is booked."))
    assert report["conflicts"] and "150" in text and "100" in text, (text, report)
