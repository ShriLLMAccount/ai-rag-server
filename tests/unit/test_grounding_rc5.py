"""What a statement is about: amounts given relative to another one, and numbered things written in small letters.

The two gaps that RC4 documented (``test_grounding_statements.py``) and variations of them in other documents. The documents and
statements were written before the correction. One question was reworded afterwards: "How many people fit in room 8?" shares no
telling word with "room 8 seats 12", and finding out that a question in other words is meant is a different, still open limit.
"""

from __future__ import annotations

import pytest

from airag.grounding.answer import ground

DOCUMENTS = {
    "pool.md": "# Swimming pool\n\nAdults pay 8 euros per visit, children half of that. Lockers cost 1 euro. The sauna costs 14 euros, on Mondays a third less.\n",
    "tokens.md": "# Sessions\n\nAccess tokens expire after 20 minutes, refresh tokens after three times as long. A guest session lasts 2 hours; an admin session half as long.\n",
    "press.md": "# Presses\n\nThe small press makes 400 sheets per hour. The large press makes twice as many.\nThe binder needs 6 minutes per book.\n",
    "camp.md": "# Camp site\n\nPitch 3 costs 22 euros a night; pitch 9 costs 31 euros. The river floods pitch 14 in spring.\n",
    "rooms.md": "Room 5 has a projector, room 8 has none. Room 5 seats 40 people and room 8 seats 12.\n",
    "steps.md": "Valve 2 is closed before the pump starts. After the test, valve 6 is opened by hand.\n",
    "explained.md": "Adults pay 8 euros, children half of that (4 euros). Staff pay twice the normal price, 16 euros.\n",
    "years.md": "# Fees\n\nMembership costs 90 euros a year. In the first year new members pay only half.\n",
}
WRONG = [
    ("pool.md", "What do children pay?", "Children pay 8 euros per visit."),
    ("pool.md", "What does the sauna cost on Mondays?", "On Mondays the sauna costs 14 euros."),
    ("tokens.md", "When do refresh tokens expire?", "Refresh tokens expire after 20 minutes."),
    ("tokens.md", "How long does an admin session last?", "An admin session lasts 2 hours."),
    ("press.md", "How fast is the large press?", "The large press makes 400 sheets per hour."),
    ("camp.md", "What does pitch 9 cost?", "Pitch 9 costs 22 euros a night."),
    ("camp.md", "Which pitch is flooded?", "The river floods pitch 3 in spring."),
    ("rooms.md", "Does room 8 have a projector?", "Room 8 has a projector."),
    ("rooms.md", "How many people fit in room 8?", "Room 8 seats 40 people."),
    ("steps.md", "Which valve is opened by hand?", "Valve 2 is opened by hand after the test."),
    ("years.md", "What do new members pay in the first year?", "New members pay 90 euros in the first year."),
]
RIGHT = [
    ("pool.md", "What do adults pay?", "Adults pay 8 euros per visit."),
    ("pool.md", "What does the sauna cost?", "The sauna costs 14 euros."),
    ("pool.md", "What do children pay?", "Children pay half of what adults pay."),
    ("tokens.md", "When do access tokens expire?", "Access tokens expire after 20 minutes."),
    ("tokens.md", "How long does a guest session last?", "A guest session lasts 2 hours."),
    ("press.md", "How fast is the small press?", "The small press makes 400 sheets per hour."),
    ("press.md", "How long does the binder need?", "The binder needs 6 minutes per book."),
    ("camp.md", "What does pitch 9 cost?", "Pitch 9 costs 31 euros a night."),
    ("camp.md", "What does pitch 3 cost?", "Pitch 3 costs 22 euros a night."),
    ("camp.md", "Which pitch is flooded in spring?", "The river floods pitch 14 in spring."),
    ("rooms.md", "How many people does room 8 seat?", "Room 8 seats 12 people."),
    ("rooms.md", "Does room 5 have a projector?", "Room 5 has a projector."),
    ("steps.md", "Which valve is opened by hand?", "Valve 6 is opened by hand."),
    ("explained.md", "What do children pay?", "Children pay 4 euros."),
    ("explained.md", "What do staff pay?", "Staff pay 16 euros."),
    ("years.md", "What does membership cost?", "Membership costs 90 euros a year."),
]


# Written after the correction, to see how far it carries. First run: 3 of the 12 wrong statements were shown (9 with RC4), 1 of
# the 15 right ones withheld (1). Two of the three were then corrected.
DOCUMENTS |= {
    "gym.md": "# Fitness club\n\nA day pass costs 15 euros and a pass for students two thirds of that. Personal training is 45 euros per hour; in groups of three it is a third cheaper.\n",
    "lab.md": "# Lab freezer\n\nSample A is kept for 6 months, sample B twice as long. Freezer 1 is set to -20 degrees; freezer 2 runs at -80 degrees. Only freezer 2 has an alarm.\n",
    "bus.md": "# Night buses\n\nLine 4 runs every 20 minutes. At weekends line 9 replaces line 4 after midnight. Line 9 takes 35 minutes to the station, line 4 takes 25 minutes.\n",
    "print.md": "# Printing\n\nBlack and white pages cost 5 cents, colour pages four times as much. Staff print for free.\n",
    "race.md": "# Race\n\nThe short course is 5 km long and the long course three times that. Heat 1 starts at 10:00, heat 2 at 10:40.\n",
    "yaml.md": "Queue 1 holds 500 jobs. If queue 1 is full, queue 3 takes the rest; queue 3 holds 2000 jobs.\n",
}
WRONG += [
    ("gym.md", "What does a student pass cost?", "A pass for students costs 15 euros."),
    ("gym.md", "What does group training cost?", "Personal training in groups of three costs 45 euros per hour."),
    ("lab.md", "How long is sample B kept?", "Sample B is kept for 6 months."),
    ("lab.md", "Which freezer has an alarm?", "Freezer 1 has an alarm."),
    ("lab.md", "How cold is freezer 2?", "Freezer 2 is set to -20 degrees."),
    ("bus.md", "How long does line 4 take?", "Line 4 takes 35 minutes to the station."),
    ("bus.md", "How often does line 9 run?", "Line 9 runs every 20 minutes."),
    ("print.md", "What do colour pages cost?", "Colour pages cost 5 cents."),
    ("race.md", "When does heat 2 start?", "Heat 2 starts at 10:00."),
    ("yaml.md", "How many jobs does queue 3 hold?", "Queue 3 holds 500 jobs."),
    ("yaml.md", "How many jobs does queue 1 hold?", "Queue 1 holds 2000 jobs."),
]
RIGHT += [
    ("gym.md", "What does a day pass cost?", "A day pass costs 15 euros."),
    ("gym.md", "What does personal training cost?", "Personal training costs 45 euros per hour."),
    ("lab.md", "How long is sample A kept?", "Sample A is kept for 6 months."),
    ("lab.md", "Which freezer has an alarm?", "Only freezer 2 has an alarm."),
    ("lab.md", "How cold is freezer 2?", "Freezer 2 runs at -80 degrees."),
    ("lab.md", "How cold is freezer 1?", "Freezer 1 is set to -20 degrees."),
    ("bus.md", "How long does line 4 take?", "Line 4 takes 25 minutes."),
    ("bus.md", "How often does line 4 run?", "Line 4 runs every 20 minutes."),
    ("bus.md", "How long does line 9 take?", "Line 9 takes 35 minutes to the station."),
    ("print.md", "What do black and white pages cost?", "Black and white pages cost 5 cents."),
    ("race.md", "How long is the short course?", "The short course is 5 km long."),
    ("race.md", "When does heat 2 start?", "Heat 2 starts at 10:40."),
    ("yaml.md", "How many jobs does queue 3 hold?", "Queue 3 holds 2000 jobs."),
    ("yaml.md", "How many jobs does queue 1 hold?", "Queue 1 holds 500 jobs."),
]

def shown(name: str, question: str, statement: str) -> bool:
    source = {"n": 1, "document_id": "d", "path": name, "title": "", "text": DOCUMENTS[name], "start_line": 1}
    return ground("strict", question, statement, [source])[1]["outcome"] in ("answered", "partial")


@pytest.mark.parametrize(("name", "question", "statement"), WRONG)
def test_a_value_of_something_else_is_withheld(name: str, question: str, statement: str) -> None:
    assert not shown(name, question, statement)


@pytest.mark.parametrize(("name", "question", "statement"), RIGHT)
def test_the_right_value_is_shown(name: str, question: str, statement: str) -> None:
    assert shown(name, question, statement)


@pytest.mark.xfail(reason="known gap, see docs/rc5/KNOWN_LIMITATIONS.md: 'long' names the course and the measure", strict=True)
def test_a_word_that_is_name_and_measure() -> None:
    assert not shown("race.md", "How long is the long course?", "The long course is 5 km long.")


@pytest.mark.xfail(reason="known gap, see docs/rc5/KNOWN_LIMITATIONS.md: a relative amount with its object spelled out", strict=True)
def test_a_relative_amount_in_other_words() -> None:
    assert shown("print.md", "What do colour pages cost?", "Colour pages cost four times as much as black and white pages.")
