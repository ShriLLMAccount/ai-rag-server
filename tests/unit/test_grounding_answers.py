"""Statements can be true and still be no answer, or be true of something else. Own documents, not from any evaluation set."""

from __future__ import annotations

import json
import time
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


# -- found by the fourth review ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(("document", "question", "answer"), [
    ("You can open the lid once the mains plug has been pulled.", "Can I open the lid?",
     "Yes, you can open the lid, as long as electricity is disconnected."),
    ("Children may use the drill if a parent is present.", "May children use the drill?",
     "Children may use the drill, so long as their mum or dad supervises."),
    ("Take 2 tablets a day after a meal.", "How many tablets do I take?",
     "Take 2 tablets a day, making sure your stomach is not empty."),
])
def test_a_condition_is_not_cut_off(document: str, question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(rules=document))
    assert report["outcome"] == "abstained", (text, report)


def test_cutting_an_addition_keeps_the_marks_around_the_sentence_and_reports_every_cut() -> None:
    text, _ = ask("How much does the tank hold?", "**The tank holds 3.5 litres, which suits most sculptors.**", cite(tank="The tank holds 3.5 litres."))
    assert text == "**The tank holds 3.5 litres [1].**", text
    colours = ("red", "blue", "green", "pink", "grey", "black", "white")
    document = " ".join(f"The {c} lamp is {40 + i} cm tall." for i, c in enumerate(colours))
    answer = " ".join(f"The {c} lamp is {40 + i} cm tall, which suits sculptors." for i, c in enumerate(colours))
    text, report = ask("How tall are the lamps?", answer, cite(lamps=document))
    assert "sculptors" not in text and len([w for w in report["withheld"] if w["text"].startswith("which suits")]) == 7, (text, report)


@pytest.mark.parametrize(("document", "question", "answer"), [
    ("The south pump runs at night. The north pump runs by day.", "Which pump runs at night, the north pump or the south pump?",
     "The south pump runs at night."),
    ("The default port is 7443.", "What is the default port: 7443 or 8443?", "The default port is 7443."),
    ("Dogs may enter the garden when they are on a lead.", "May dogs enter the garden when they are on a lead?",
     "Yes, dogs may enter the garden when they are on a lead."),
])
def test_an_answer_may_consist_of_the_words_of_the_question(document: str, question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(rules=document))
    assert report["outcome"] == "answered", (text, report)


@pytest.mark.parametrize(("one", "two", "question", "answer"), [
    ("The hall has 120 seats and 4 exits.", "The hall has 120 seats and 9 lamps.", "How many seats does the hall have?", "The hall has 120 seats."),
    ("Adults pay 9 euros, students 6 euros.", "Adults pay 9 euros, groups 7 euros.", "How much do adults pay?", "Adults pay 9 euros."),
])
def test_no_conflict_if_both_documents_give_the_same_answer(one: str, two: str, question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(one=one, two=two))
    assert report["outcome"] == "answered" and not report["conflicts"], (text, report)


@pytest.mark.parametrize(("document", "question", "answer"), [
    ("The Heron weighs 84 kg. The Plover weighs 58 kg.", "How heavy is the Heron?", "The Plover weighs 58 kg."),
    ("The Heron weighs 84 kg. The Plover weighs 58 kg. The Plover has two masts.", "I am buying the small Heron. How much does it weigh?",
     "The Plover weighs 58 kg."),
    ("The attic room costs 70 euros a night. The garden room costs 95 euros a night.",
     "We booked the garden room for two nights. How much is the room per night?", "The attic room costs 70 euros a night."),
    ("| Code | Meaning |\n|---|---|\n| 401 | The token has expired |\n| 403 | The token lacks the scope |\n", "What does 404 mean?",
     "403 means that the token lacks the scope."),
])
def test_the_value_of_another_thing_is_no_answer(document: str, question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(list=document))
    assert report["outcome"] == "abstained", (text, report)


@pytest.mark.parametrize(("document", "question", "answer"), [
    ("The client reads its token from the environment variable FERNLOG_TOKEN.", "Which environment variable holds the token?",
     "The client reads its token from the environment variable FERNLOG_TOKEN."),
    ("The environment variable MAX_JOBS defaults to 4.", "What is the default value of the environment variable MAX_JOBS?", "MAX_JOBS defaults to 4."),
    ("The minimum stay in summer is two nights.", "How long is the minimum stay in summer?", "The minimum stay in summer is two nights."),
    ("There are 37 names on the waiting list.", "How long is the waiting list?", "There are 37 names on the waiting list."),
    ("The mill was built in 1950 and has 3 floors.", "How old is the mill?", "The mill was built in 1950 and has 3 floors."),
    ("Minimum age: 18", "What is the minimum age?", "Minimum age: 18"),
    ("The late fee is 2 % of the invoice.", "What is the late fee?", "The late fee is 2 % of the invoice."),
    ("Store the glue at room temperature.", "At what temperature should the glue be stored?", "Store the glue at room temperature."),
    ("The rate limiter is written in Rust.", "What is the rate limiter written in?", "The rate limiter is written in Rust."),
    ("Replace the filter when the lamp turns red.", "When should I replace the filter?", "Replace the filter when the lamp turns red."),
])
def test_more_forms_of_an_answer_that_are_of_the_kind_asked_for(document: str, question: str, answer: str) -> None:
    text, report = ask(question, answer, cite(notes=document))
    assert report["outcome"] == "answered", (text, report)


HIRE = "All prices in pounds.\n\n| Tool | Price per day | Price per week | Deposit |\n|---|---|---|---|\n| Tile cutter | 22 | 70 | 60 |\n"


@pytest.mark.parametrize(("document", "question", "answer", "right"), [
    (HIRE, "What is the deposit for the tile cutter?", "The deposit for the tile cutter is 60 pounds.", True),
    (HIRE, "What is the deposit for the tile cutter?", "The deposit for the tile cutter is 60 euros.", False),
    (HIRE, "How much is the tile cutter per day?", "The tile cutter costs 22 pounds per day.", True),
    (HIRE, "How much is the tile cutter per day?", "The tile cutter costs 70 pounds per day.", False),
    ("| Boat | Weight |\n|---|---|\n| Skerry 14 | 84 |\n", "How heavy is the Skerry 14?", "The Skerry 14 weighs 84 kg.", False),
    ("| Setting | Value |\n|---|---|\n| Idle timeout (min) | 30 |\n", "What is the idle timeout?", "The idle timeout is 30 seconds.", False),
    ("| Setting | Value |\n|---|---|\n| Idle timeout (min) | 30 |\n", "What is the idle timeout?", "The idle timeout is 30 minutes.", True),
    ("Members over 65 pay half.", "Which members pay half?", "Members over 65 years pay half.", True),
    ("The pressure is checked every two weeks.", "How often is the pressure checked?", "The pressure is checked weekly.", False),
    ("The pressure is checked every two weeks.", "How often is the pressure checked?", "The pressure is checked every 14 days.", True),
    ("| | D20 | D20 Plus |\n|---|---|---|\n| Warranty | 2 years | 5 years |\n", "What is the warranty on the D20?", "The D20 has a warranty of 5 years.", False),
    ("| Part | Visual check | Lubrication |\n|---|---|---|\n| Battery | every two months | not needed |\n", "How often is the battery lubricated?",
     "The battery is lubricated every two months.", False),
    ("Parents can take 16 weeks of paid leave.", "How long is parental leave?", "Parents can take 16 weeks of unpaid leave.", False),
])
def test_units_and_rhythms_are_those_of_the_document(document: str, question: str, answer: str, right: bool) -> None:
    text, report = ask(question, answer, cite(list=document))
    assert (report["outcome"] == "answered") is right, (text, report)


def test_an_addition_made_of_words_from_other_sentences_is_not_confirmed() -> None:
    document = "Holiday requests are made in the Rota app. The office hours are 9:00 to 17:00. Paid work on Sundays is not planned."
    text, report = ask("Which app do I use for holiday requests?", "Holiday requests are made in the Rota app, which also plans paid working hours.",
                       cite(leave=document))
    assert "plans" not in text and "Rota app [1]" in text, (text, report)


def test_a_setting_of_one_program_is_not_that_of_another() -> None:
    files = [{**c, "path": n} for c, n in zip(cite(a="retention_days: 45\n", b="threads = 4\n"), ("gateway.yaml", "worker.toml"), strict=True)]
    text, report = ask("How long are the logs of the worker kept?", "The worker keeps its logs for 45 days.", files)
    assert report["outcome"] == "abstained", (text, report)


def test_two_points_of_a_list_can_be_summed_up_in_one_sentence() -> None:
    minutes = ("1. Water. The new pump was installed on 2 June and cost 1,480 pounds. The committee will look at it every two weeks.\n"
               "2. Rents. The yearly rent for a full plot rises in January. Half plots stay at 32 pounds.\n")
    text, report = ask("What did the pump cost and what is the rent of half plots?", "The new pump cost 1,480 pounds and half plots stay at 32 pounds.",
                       cite(minutes=minutes))
    assert report["outcome"] == "answered", (text, report)


def test_the_money_check_stays_fast_in_long_documents() -> None:
    start = time.perf_counter()
    ask("What is the fee?", "The fee is 5 euros.", cite(prices="# Prices\n\n" + "5\n\n" * 13_000))
    assert time.perf_counter() - start < 10


def test_a_very_wide_table_does_not_hold_up_the_answer() -> None:
    columns = [f"{a}{b}{c}" for a in "bcdfghklmnprst" for b in "aeiou" for c in ("bak", "dol", "gim", "kur", "len", "mos", "nit", "pag", "ruf", "sev", "tob", "wik")]
    table = f"| Row | {' | '.join(columns)} |\n|{'---|' * (len(columns) + 1)}\n| alpha | {' | '.join(['5'] * len(columns))} |\n"
    start = time.perf_counter()
    ask("What is babak of alpha?", f"The {' '.join(columns)} of alpha is 5.", cite(wide=table))
    assert time.perf_counter() - start < 10


def test_a_long_text_pasted_into_the_question_does_not_hold_up_the_answer() -> None:
    start = time.perf_counter()
    text, _ = ask("Here is my log:" + " \n" * 20_000 + " ".join(f"line{i}x" for i in range(5_000)) + ". How much does the tank hold?",
                  "The tank holds 3.5 litres.", cite(tank="The tank holds 3.5 litres."))
    assert time.perf_counter() - start < 10
