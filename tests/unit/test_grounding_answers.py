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


PUMP = """# Tidewell pump

Every pump request needs a token.

## Priming

Sets the pressure of the pump to zero. The valve must be open. A pump accepts at most 6 priming requests per hour.

## New software

`tidectl push` sends the software by cable. It takes about six minutes, and the lamp stays off while it runs.

## Changes in 2.4

- Fixed: the daily means were wrong after the change to summer time.
- Fixed: the pump lost its settings when the battery was changed at night. Reported by Nerys Quill.
"""
MANUAL = "# Handbook for the pumps T-10 and T-20, Tidewell Receiver\n\nPlease keep this handbook.\n"
VERSIONS = "# Problems\n\nInstall the newest software first. The current software versions are 2.3 for the T-10 and 2.5 for the T-20.\n"


@pytest.mark.parametrize(("question", "answer"), [
    ("How long does priming take?", "Priming takes about six minutes to set the pressure of the pump to zero."),
    ("Who reported the wrong daily means after the change to summer time?",
     "Nerys Quill reported the wrong daily means after the change to summer time."),
    ("Which software version does the Tidewell Receiver need?",
     "The Tidewell Receiver needs the software version 2.3 for the T-10 and 2.5 for the T-20."),
])
def test_passages_about_different_things_do_not_confirm_a_sentence_together(question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(pump=PUMP, manual=MANUAL, problems=VERSIONS))
    assert report["outcome"] != "answered" and answer.rstrip(".") not in text, (text, report)


def test_what_belongs_together_is_still_confirmed_from_several_places() -> None:
    for question, answer in (
            ("How long does it take to send new software to the pump?", "Sending the software by cable takes about six minutes."),
            ("Who reported that the pump lost its settings?", "Nerys Quill reported that the pump lost its settings when the battery was changed."),
            ("Which software versions are current?", "The current software versions are 2.3 for the T-10 and 2.5 for the T-20.")):
        text, report = ask(question, answer, cite(pump=PUMP, manual=MANUAL, problems=VERSIONS))
        assert report["outcome"] == "answered", (text, report)


COMMANDS = """| Command | What it does |
|---|---|
| `tidectl pumps` | list all paired pumps with their last report |
| `tidectl save` | write a copy of the database now |
"""


def test_a_table_answer_says_which_row_it_comes_from() -> None:
    text, report = ask("Is there a command to see all paired pumps?", "List all paired pumps with their last report.", cite(commands=COMMANDS))
    assert report["outcome"] == "answered" and "> Command: `tidectl pumps`" in text, (text, report)
    text, report = ask("What does `tidectl save` do?", "It writes a copy of the database now.", cite(commands=COMMANDS))
    assert report["outcome"] == "answered" and ">" not in text, (text, report)


def test_an_added_reason_does_not_take_a_confirmed_statement_with_it() -> None:
    text, report = ask("How heavy is the Tern?", "The Tern weighs 31 kg, as it is made of steel from Sheffield.", cite(bike=BIKE))
    assert "The Tern weighs 31 kg [1]." in text and "Sheffield" not in text and report["outcome"] == "partial", (text, report)
    text, report = ask("How heavy is the Tern?", "The Tern weighs 31 kg, if you leave the motor out.", cite(bike=BIKE))
    assert "31 kg [1]" not in text, (text, report)          # a condition cannot be left out


@pytest.mark.parametrize(("question", "text", "yes"), [
    ("What happens when the door is open?", "The machine shows E-47.", True),     # "when" asks nothing here
    ("What is the timeout for sending a report?", "QUIET_TO", False),
    ("What is the timeout for sending a report?", "It is 20 seconds.", True),
    ("Which HTTP status does it return?", "It returns a JSON object.", False),
    ("Which HTTP status does it return?", "It returns 503.", True),
])
def test_more_kinds_of_values(question: str, text: str, yes: bool) -> None:
    assert has_kind(question, text, "") is yes


def test_a_setting_called_retention_can_contradict_a_text_that_says_kept() -> None:
    _, report = ask("For how many days are raw records kept?", "Raw records are kept for 60 days.", cite(
        about="Raw records are kept for 60 days.", settings="storage:\n  raw_records_retention_days: 90\n"))
    assert report["conflicts"], report


STAFF = """# Who does what

| Role | Name | Branch |
|---|---|---|
| Head of branch | Dr Nerys Quill | Aldermouth |
| Head of branch | Dr Tomas Brandreth | Birchport |

Open from Monday to Friday. Aldermouth closes at 16:30 on Wednesday.
"""
MINUTES = "# Minutes of 4 June\n\n## New kiln for Aldermouth\n\nDr Quill showed two offers for the new kiln.\n"


def test_an_inserted_clause_does_not_separate_what_belongs_together() -> None:
    question = "Who is the head of the branch that gets the new kiln?"
    text, report = ask(question, "The head of Aldermouth, the branch that receives the new kiln, is Dr Nerys Quill.", cite(
        minutes=MINUTES, staff=STAFF))
    assert report["outcome"] == "answered" and "Dr Nerys Quill [2]." in text, (text, report)
    text, report = ask(question, "The head of Aldermouth, which has a swimming pool, is Dr Nerys Quill.", cite(
        minutes=MINUTES, staff=STAFF))
    assert "The head of Aldermouth is Dr Nerys Quill [2]." in text and report["outcome"] == "partial", (text, report)
    assert any("swimming pool" in w["text"] for w in report["withheld"]), report
    text, report = ask(question, "The head of Aldermouth, the branch that receives the new kiln, is Dr Tomas Brandreth.", cite(
        minutes=MINUTES, staff=STAFF))
    assert "Brandreth" not in text, (text, report)


def test_days_in_the_plural_are_days_and_not_names() -> None:
    text, report = ask("When does Aldermouth close on Wednesdays?", "Aldermouth closes at 16:30 on Wednesdays.", cite(staff=STAFF))
    assert report["outcome"] == "answered", (text, report)


def test_the_details_show_the_passage_the_model_had_copied_first() -> None:
    text, report = ask("May my rabbit skip breakfast before it is put under?", "No, a rabbit should have breakfast.", cite(
        staff=STAFF, surgery="# Before an operation\n\nRabbits are never fasted. Dogs get no food after 20:00.\n"),
        quote="Rabbits are never fasted.")
    assert report["outcome"] == "abstained" and report["closest"][0]["quote"] == "Rabbits are never fasted.", (text, report)


def test_a_label_is_not_what_a_line_is_about() -> None:
    text, report = ask("Which port does the service listen on by default?", "The service listens on port 8471 by default.", cite(
        changelog="# 3.0\n\n* Breaking: the default port is 8471 instead of 8080, which was taken on most computers.\n",
        api="# API of the service\n\nThe service only listens on the local network. It answers 429 if you ask too often.\n"))
    assert report["outcome"] == "answered" and "8471" in text, (text, report)


def test_numbers_written_as_in_code_are_the_same_numbers() -> None:
    code = [{**cite(limits="drop_g: int = 10_000\nwindow_s: int = 60\n")[0], "path": "limits.py"}]
    text, report = ask("What is the value of drop_g?", "The value of drop_g is 10,000.", code)
    assert report["outcome"] == "answered", (text, report)


def test_a_row_about_a_similar_name_is_no_evidence() -> None:
    table = "| Code | Item | Remark |\n|---|---|---|\n| B-1 | Orwin ear drops | below reorder level |\n| B-2 | Orwin eye gel | expires in August 2025 |\n"
    text, report = ask("When do the Orwin ear drops expire?", "The Orwin ear drops expire in August 2025.", cite(stock=table))
    assert report["outcome"] != "answered" and "drops expire" not in text, (text, report)
    text, report = ask("When does the Orwin eye gel expire?", "The Orwin eye gel expires in August 2025.", cite(stock=table))
    assert report["outcome"] == "answered", (text, report)


def test_a_remark_that_something_is_missing_is_not_a_confirmed_statement() -> None:
    text, report = ask("How heavy is the Tern and what does it cost?", "The Tern weighs 31 kg, but the passage does not say what it costs.",
                       cite(bike=BIKE))
    assert "The Tern weighs 31 kg [1]." in text and "costs [" not in text and report["outcome"] == "partial", (text, report)


def test_a_conflict_shows_table_rows_with_their_columns() -> None:
    text, report = ask("How long do the batteries of the Alder pump last?", "The batteries of the Alder pump last up to 18 months.", cite(
        readme="The Alder pump runs for up to 18 months on one set of batteries.",
        data="# Data sheet Alder pump\n\n| Feature | Alder pump | Birch pump |\n|---|---|---|\n| Battery life | 14 months | 22 months |\n"))
    assert report["conflicts"] and "Alder pump: 14 months" in text, (text, report)
