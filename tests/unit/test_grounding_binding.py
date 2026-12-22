"""One rule decides what a value or name is about (``airag.grounding.binding``): no other statement of the document, with
another value, may fit the sentence better.

The examples were written after the rule, against documents that had not been used before. Of the first 56 wrong and 56
right ones, 5 wrong ones were confirmed at first (20 by the special cases that the rule replaced); see
docs/rc4/INDEPENDENT_REVIEW.md, third review.
"""

from __future__ import annotations

import pytest

from airag.grounding.binding import Slot, beats, segments, subject
from airag.grounding.evidence import build_sources
from airag.grounding.quantities import Quantity, quantities, readable, rhythm, same
from airag.grounding.verify import SUPPORTED, Verifier

GARDEN = ("The greenhouse is heated to 18 degrees in winter. The seed store is kept at 6 degrees. Tomatoes are sown "
    "in March and planted out in May. Beans are sown in June. Volunteers get a key after three visits. "
    "Visitors may bring dogs on Sundays, but not into the seed store. Entry is free for children; adults pay 4"
    " euros. A guided tour takes 75 minutes and costs 90 euros per group.")
ROOMS = """\
| Room | Seats | Projector | Rent per day |
|---|---|---|---|
| Elm | 12 | yes | €80 |
| Oak | 40 | yes | €210 |
| Yew | 6 | no | €45 |"""
CONFIG = """\
[server]
port = 8443
workers = 6
keepalive_s = 75
[cache]
ttl_minutes = 20
enabled = true
max_entries = 5000
compress = false
"""
PEOPLE = """\
## Nadia Volk
Leads the design team since 2019. Works from Trondheim.

## Oskar Lind
Leads the support team since 2022. Works from Malmo."""
LIBRARY = ("The loan period for books is four weeks. Films can be kept for seven days. Overdue books cost 20 cents a "
    "day, overdue films 1 euro a day. A lost card costs 5 euros. Members can borrow up to 15 books and 3 films"
    " at a time. Under-12s need the signature of a parent.")
RELEASES = ("Version 3.2 was released on 4 February 2025 and requires Python 3.10. Version 3.1 was released on 12 "
    "October 2024 and requires Python 3.8. Support for Windows 7 was dropped in 3.1. Exports to CSV were added"
    " in 3.2; exports to XML were removed.")
HOTEL = ("The kitchen is open until 21:30, the bar until midnight. Breakfast is served from 7:00 to 10:00, on "
    "Sundays from 8:00 to 11:00. Rooms are ready from 15:00. Late arrivals after 22:00 collect the key from "
    "the safe. Pets are welcome in the garden rooms only.")
QUARTERS = """\
| Quarter | Revenue (k€) | Costs (k€) |
|---|---|---|
| Q1 2024 | 410 | 350 |
| Q2 2024 | 455 | 362 |
| Q1 2025 | 498 | 371 |"""
MACHINES = ("Machines A1 and A2 run at 1400 rpm. Machine B7 runs at 900 rpm. Oil is changed every 500 hours, filters "
    "every 2000 hours. The noise level must not exceed 85 dB. Ear protection is mandatory above 80 dB.")

# (source, question, statement)
WRONG = [
    (GARDEN, "How warm is the seed store?", "The seed store is kept at 18 degrees."),
    (GARDEN, "How warm is the greenhouse?", "The greenhouse is heated to 6 degrees in winter."),
    (GARDEN, "When are beans sown?", "Beans are sown in March."),
    (GARDEN, "When are tomatoes planted out?", "Tomatoes are planted out in June."),
    (GARDEN, "When do volunteers get a key?", "Volunteers get a key after three months."),
    (GARDEN, "Can I bring my dog?", "Dogs are allowed in the seed store on Sundays."),
    (GARDEN, "What do children pay?", "Children pay 4 euros."),
    (GARDEN, "What does the tour cost?", "A guided tour costs 90 euros per person."),
    (GARDEN, "How long is the tour?", "A guided tour takes 90 minutes."),
    (GARDEN, "What does the tour cost?", "A guided tour costs 4 euros per group."),
    (GARDEN, "Is entry free?", "Entry is free for adults."),
    (ROOMS, "How many seats does Oak have?", "Oak has 12 seats."),
    (ROOMS, "What does Yew cost?", "Yew costs €80 per day."),
    (ROOMS, "Which room has a projector?", "Yew has a projector."),
    (ROOMS, "What does Elm cost?", "Elm costs €80 per hour."),
    (ROOMS, "What does Oak cost?", "The Oak room costs €210 per week."),
    (ROOMS, "How big is Elm?", "The Elm room has 40 seats and costs €80 a day."),
    (CONFIG, "Which port?", "The server listens on port 5000."),
    (CONFIG, "How many workers?", "The server uses 20 workers."),
    (CONFIG, "How long is the TTL?", "The cache TTL is 75 minutes."),
    (CONFIG, "Is compression on?", "Cache compression is enabled."),
    (CONFIG, "Is the cache enabled?", "The cache is disabled."),
    (CONFIG, "How long is keepalive?", "The keepalive is 75 minutes."),
    (PEOPLE, "Who leads support?", "Nadia Volk leads the support team."),
    (PEOPLE, "Where does Oskar work?", "Oskar Lind works from Trondheim."),
    (PEOPLE, "Since when does Nadia lead design?", "Nadia Volk has led the design team since 2022."),
    (LIBRARY, "How long can I keep films?", "Films can be kept for four weeks."),
    (LIBRARY, "What do overdue films cost?", "Overdue films cost 20 cents a day."),
    (LIBRARY, "What do overdue books cost?", "Overdue books cost 1 euro a day."),
    (LIBRARY, "How many films?", "Members can borrow up to 15 films at a time."),
    (LIBRARY, "What does a lost card cost?", "A lost card costs 5 cents."),
    (LIBRARY, "What does a lost book cost?", "A lost book costs 5 euros."),
    (LIBRARY, "What do overdue books cost?", "Overdue books cost 20 cents a week."),
    (RELEASES, "When was 3.2 released?", "Version 3.2 was released on 12 October 2024."),
    (RELEASES, "Which Python does 3.1 need?", "Version 3.1 requires Python 3.10."),
    (RELEASES, "When were CSV exports added?", "Exports to CSV were added in 3.1."),
    (RELEASES, "Is Windows 7 supported?", "Support for Windows 7 was added in 3.1."),
    (RELEASES, "What about XML?", "Exports to XML were added in 3.2."),
    (HOTEL, "How long is the bar open?", "The bar is open until 21:30."),
    (HOTEL, "When is breakfast on Sundays?", "On Sundays breakfast is served from 7:00 to 10:00."),
    (HOTEL, "When can I check in?", "Rooms are ready from 22:00."),
    (HOTEL, "When is the key in the safe?", "Late arrivals before 22:00 collect the key from the safe."),
    (HOTEL, "Are pets allowed?", "Pets are not welcome in the garden rooms."),
    (HOTEL, "When does the kitchen close?", "The kitchen is open until midnight."),
    (QUARTERS, "Revenue in Q1 2024?", "Revenue in Q1 2024 was 498 k€."),
    (QUARTERS, "Costs in Q2 2024?", "Costs in Q2 2024 were 455 k€."),
    (QUARTERS, "Revenue in Q1 2025?", "Revenue in Q1 2025 was 371 k€."),
    (QUARTERS, "Costs in Q1 2025?", "In Q1 2025 costs were 350 k€."),
    (MACHINES, "How fast is B7?", "Machine B7 runs at 1400 rpm."),
    (MACHINES, "How fast is A2?", "Machine A2 runs at 900 rpm."),
    (MACHINES, "How often are filters changed?", "Filters are changed every 500 hours."),
    (MACHINES, "How loud may it be?", "The noise level must not exceed 80 dB."),
    (MACHINES, "When is ear protection needed?", "Ear protection is mandatory below 80 dB."),
    (MACHINES, "When is ear protection needed?", "Ear protection is mandatory above 85 dB."),
    (MACHINES, "How often is the oil changed?", "Oil is changed every 500 days."),
    (MACHINES, "How loud may it be?", "The noise level must exceed 85 dB."),
    # one thing said of another one, in one sentence, a list, a heading or a table
    ("Coffee is free. Lunch costs 6 euros.", "What does coffee cost?", "Coffee costs 6 euros."),
    ("Lena handles invoices. Marek handles returns.", "Who handles returns?", "Lena handles returns."),
    ("For repairs, call Sofia Brandt. For keys, call Emil Horn.", "Who do I call for keys?", "For keys, call Sofia Brandt."),
    ("The north gate opens at 6:00, the south gate at 9:00.", "When does the south gate open?", "The south gate opens at 6:00."),
    ("Wash wool at 30 °C and cotton at 60 °C.", "How do I wash wool?", "Wash wool at 60 °C."),
    ("Alerts are enabled for owners and disabled for guests.", "Do guests get alerts?", "Alerts are enabled for guests."),
    ("The hall may be used daily, except on public holidays.", "When can I use the hall?", "The hall may be used on public holidays."),
    ("In 2021 the club had 80 members. In 2023 it had 130 members.", "How many members in 2021?", "In 2021 the club had 130 members."),
    ("The first round is on 3 May, the second round on 9 June.", "When is the second round?", "The second round is on 3 May."),
    # another unit, limit or direction
    ("Parking costs 2 euros per hour.", "What does parking cost?", "Parking costs 2 euros per day."),
    ("Bags heavier than 20 kg are refused.", "How heavy may a bag be?", "Bags lighter than 20 kg are refused."),
    ("Applications must arrive before 12:00.", "Until when?", "Applications must arrive after 12:00."),
    ("Tests are run after every merge.", "When do the tests run?", "Tests are run before every merge."),
    ("The rent is 700 euros. The deposit is 1400 euros.", "What is the deposit?", "The deposit is 700 euros."),
    ("The trial lasts 14 days, the licence 12 months.", "How long is the trial?", "The trial lasts 12 months."),
    # a detail that no source has
    ("The parcel is stored for 10 days.", "How long is it stored?", "The parcel is stored for 10 days in the basement."),
    ("Adults pay 9 euros.", "What do children pay?", "Children pay 9 euros."),
    ("Entry costs 4 euros.", "What does parking cost?", "Parking is free."),
]
RIGHT = [
    (GARDEN, "How warm is the seed store?", "The seed store is kept at 6 degrees."),
    (GARDEN, "How warm is the greenhouse?", "In winter the greenhouse is heated to 18 degrees."),
    (GARDEN, "When are beans sown?", "Beans are sown in June."),
    (GARDEN, "When are tomatoes planted out?", "Tomatoes are planted out in May."),
    (GARDEN, "When are tomatoes sown?", "Tomatoes are sown in March."),
    (GARDEN, "When do volunteers get a key?", "Volunteers receive a key after 3 visits."),
    (GARDEN, "Can I bring my dog?", "You may bring dogs on Sundays, but not into the seed store."),
    (GARDEN, "What do adults pay?", "Adults pay 4 euros."),
    (GARDEN, "What do children pay?", "Entry is free for children."),
    (GARDEN, "What does the tour cost?", "A guided tour costs 90 euros per group."),
    (GARDEN, "How long is the tour?", "The guided tour takes 75 minutes."),
    (GARDEN, "How long is the tour?", "A guided tour takes 1.25 hours."),
    (ROOMS, "How many seats does Oak have?", "Oak has 40 seats."),
    (ROOMS, "What does Yew cost?", "Yew costs €45 per day."),
    (ROOMS, "Which room has a projector?", "Elm and Oak have a projector."),
    (ROOMS, "What does Elm cost?", "The Elm room can be rented for 80 euros a day."),
    (ROOMS, "What does Oak cost?", "The rent for Oak is €210 per day."),
    (ROOMS, "Which rooms are there?", "Oak has 40 seats and costs €210 per day."),
    (CONFIG, "Which port?", "The server listens on port 8443."),
    (CONFIG, "How many workers?", "The number of workers is 6."),
    (CONFIG, "How long is the TTL?", "The cache TTL is 20 minutes."),
    (CONFIG, "Is the cache enabled?", "Yes, the cache is enabled."),
    (CONFIG, "How long is keepalive?", "The keepalive is 75 seconds."),
    (CONFIG, "How many entries?", "The cache holds up to 5,000 entries."),
    (PEOPLE, "Who leads support?", "Oskar Lind leads the support team."),
    (PEOPLE, "Who leads support?", "The support team is led by Oskar Lind."),
    (PEOPLE, "Where does Oskar work?", "Oskar Lind works from Malmo."),
    (PEOPLE, "Since when does Nadia lead design?", "Nadia Volk has led the design team since 2019."),
    (LIBRARY, "How long can I keep films?", "Films can be kept for 7 days."),
    (LIBRARY, "How long can I keep films?", "You can keep films for one week."),
    (LIBRARY, "How long can I keep books?", "Books can be borrowed for four weeks."),
    (LIBRARY, "What do overdue films cost?", "Overdue films cost 1 euro per day."),
    (LIBRARY, "What do overdue books cost?", "Overdue books cost 0.20 euros per day."),
    (LIBRARY, "How many films?", "Members can borrow up to 3 films at a time."),
    (LIBRARY, "What does a lost card cost?", "A lost card costs 5 euros."),
    (RELEASES, "When was 3.2 released?", "Version 3.2 was released on February 4, 2025."),
    (RELEASES, "Which Python does 3.1 need?", "Version 3.1 requires Python 3.8."),
    (RELEASES, "Which Python does 3.2 need?", "It requires Python 3.10."),
    (RELEASES, "When were CSV exports added?", "CSV exports were added in version 3.2."),
    (RELEASES, "Is Windows 7 supported?", "No, support for Windows 7 was dropped in 3.1."),
    (HOTEL, "How long is the bar open?", "The bar is open until midnight."),
    (HOTEL, "When is breakfast on Sundays?", "On Sundays, breakfast is served from 8:00 to 11:00."),
    (HOTEL, "When can I check in?", "Rooms are ready from 3 pm."),
    (HOTEL, "When does the kitchen close?", "The kitchen closes at 21:30."),
    (HOTEL, "Are pets allowed?", "Pets are only welcome in the garden rooms."),
    (HOTEL, "When is breakfast?", "Breakfast is served between 7:00 and 10:00."),
    (QUARTERS, "Revenue in Q1 2024?", "Revenue in Q1 2024 was 410 k€."),
    (QUARTERS, "Costs in Q2 2024?", "Costs in Q2 2024 were 362 k€."),
    (QUARTERS, "Revenue in Q1 2025?", "In Q1 2025 the revenue was 498 k€."),
    (MACHINES, "How fast is B7?", "Machine B7 runs at 900 rpm."),
    (MACHINES, "How fast is A2?", "Machine A2 runs at 1400 rpm."),
    (MACHINES, "How often are filters changed?", "Filters are changed every 2,000 hours."),
    (MACHINES, "How loud may it be?", "The noise level must be 85 dB or less."),
    (MACHINES, "When is ear protection needed?", "Ear protection is mandatory above 80 dB."),
    (MACHINES, "How often is the oil changed?", "The oil is changed every 500 hours."),
    (MACHINES, "How loud may it be?", "The maximum noise level is 85 dB."),
    ("Coffee is free. Lunch costs 6 euros.", "What does coffee cost?", "Coffee is free."),
    ("Lena handles invoices. Marek handles returns.", "Who handles returns?", "Marek handles returns."),
    ("For repairs, call Sofia Brandt. For keys, call Emil Horn.", "Who do I call for keys?", "For keys, call Emil Horn."),
    ("The north gate opens at 6:00, the south gate at 9:00.", "When does the south gate open?", "The south gate opens at 9:00."),
    ("Wash wool at 30 °C and cotton at 60 °C.", "How do I wash wool?", "Wash wool at 30 °C."),
    ("Alerts are enabled for owners and disabled for guests.", "Do guests get alerts?", "Alerts are disabled for guests."),
    ("In 2021 the club had 80 members. In 2023 it had 130 members.", "How many members in 2021?", "In 2021 the club had 80 members."),
    ("The first round is on 3 May, the second round on 9 June.", "When is the second round?", "The second round is on 9 June."),
    ("Parking costs 2 euros per hour.", "What does parking cost?", "Parking costs €2 an hour."),
    ("Bags heavier than 20 kg are refused.", "How heavy may a bag be?", "Bags up to 20 kg are accepted."),
    ("Bags heavier than 20 kg are refused.", "How heavy may a bag be?", "Bags over 20 kg are refused."),
    ("Applications must arrive before 12:00.", "Until when?", "Applications must arrive by 12:00."),
    ("Do not open the oven before the timer rings.", "When can I open the oven?", "Open the oven after the timer rings."),
    ("The shop closes at 18:00.", "Until when is the shop open?", "The shop is open until 6 pm."),
    ("| Day | Opens | Closes |\n|---|---|---|\n| Monday | 10:00 | 14:00 |\n| Tuesday | 9:00 | 17:00 |", "When is it open on Monday?",
     "On Monday it is open from 10:00 to 14:00."),
    ("Tickets are non-refundable.", "Can I get my money back?", "Tickets cannot be refunded."),
    ("Python 3.8 is no longer supported.", "Is Python 3.8 supported?", "No, Python 3.8 is no longer supported."),
]


def confirmed(source: str, question: str, statement: str) -> bool:
    claims = Verifier(question, build_sources([{"n": 1, "path": "notes.md", "title": "", "text": source}])).check(statement).claims
    return bool(claims) and all(c.status == SUPPORTED for c in claims)


@pytest.mark.parametrize(("source", "question", "statement"), WRONG)
def test_a_detail_of_something_else_is_not_confirmed(source: str, question: str, statement: str) -> None:
    assert not confirmed(source, question, statement)


@pytest.mark.parametrize(("source", "question", "statement"), RIGHT)
def test_the_right_detail_is_confirmed(source: str, question: str, statement: str) -> None:
    assert confirmed(source, question, statement)


def test_an_equal_fit_is_no_reason_to_refuse() -> None:
    a, b = Slot(frozenset({"boat", "red"}), frozenset({"boat", "red"})), Slot(frozenset({"boat", "blue"}), frozenset({"boat", "blue"}))
    assert not beats(a, b, frozenset({"boat"}), frozenset())
    assert beats(a, b, frozenset({"boat", "red"}), frozenset())
    assert not beats(b, a, frozenset({"boat", "red"}), frozenset())


def test_each_value_gets_its_part_of_the_sentence() -> None:
    text = readable("Adults pay 12 euros and children pay 7 euros; dogs are free.")
    parts = [text[a:b].strip() for a, b in segments(text, [q.span for q in quantities(text)])]
    assert parts == ["Adults pay 12 euros", "and children pay 7 euros", "; dogs are free."]


@pytest.mark.parametrize(("text", "about"), [
    ("Overdue books cost 20 cents a day.", {"overdu", "book"}), ("- max_attempts = 14", {"attempt"}), ("In May it rains.", set()),
    ("The south gate is closed.", {"south", "gat"}), ("Ines Harrow runs the workshop.", {"ine", "harrow"})])
def test_subject(text: str, about: set[str]) -> None:
    assert subject(text) == about


@pytest.mark.parametrize(("text", "value", "kind"), [
    ("1 h 40 min", 6000, "duration"), ("2 hours and 15 minutes", 8100, "duration"), ("half an hour", 1800, "duration"), ("half a year", 6, "months"),
    ("half a tablet", 0.5, "")])
def test_values_in_several_words(text: str, value: float, kind: str) -> None:
    assert [(q.value, q.kind) for q in quantities(f"It takes {text}.")] == [(value, kind)]


@pytest.mark.parametrize(("text", "kinds"), [
    ("The fee rises from 85 to 95 pounds.", ["gbp", "gbp"]), ("The hull is covered for five years, the sails for two.", ["months", "months"]),
    ("It weighs 5 kg and has 3 doors.", ["mass", ""]), ("The box weighs 5 kg and has 3.", ["mass", ""])])
def test_a_unit_that_is_said_once_holds_for_both(text: str, kinds: list[str]) -> None:
    assert [q.kind for q in quantities(text)] == kinds


def test_years_before_1900() -> None:
    built, closed = quantities("Built in 1788 and closed in 1911.")
    assert (built.year, built.raw, closed.raw) == (True, "1788", "1911")
    assert not quantities("It weighs 1788 grams.")[0].year and not quantities("in 1788 boxes")[0].year


def test_how_often() -> None:
    assert rhythm("hourly, every night, each year") == {"hour", "day", "year"} and not rhythm("20 cents a day")


def test_the_unit_can_stand_in_the_name_of_a_column() -> None:
    price: Quantity = quantities("40.00", "price_eur")[0]
    assert price.kind == "eur" and same(quantities("40 euros")[0], price)


def test_keys_of_a_yaml_file_belong_to_what_they_are_inside_of() -> None:
    text = "cache:\n  enabled: false\n  store:\n    path: /tmp/x\nport: 80\n"
    source = build_sources([{"n": 1, "document_id": "d", "path": "a.yaml", "title": "", "text": text, "start_line": 1}])[0]
    assert [(p.head, p.text.strip()) for p in source.passages] == [
        ("cache:", "enabled: false"), ("cache: store:", "path: /tmp/x"), ("", "port: 80")]


def test_lines_laid_out_with_spaces_are_separate_statements() -> None:
    text = ("Summer season\n  Every day        06:45 - 20:15\n  Mondays          from 11:00\n\n"
            "Winter season\n  Every day        08:30 - 16:00\n  Christmas        closed\n\nAn ordinary\nparagraph.")
    source = build_sources([{"n": 1, "document_id": "d", "path": "hours.txt", "title": "", "text": text, "start_line": 1}])[0]
    assert [p.head for p in source.passages] == ["", "Summer season", "Summer season", "", "Winter season", "Winter season", ""]
    assert source.passages[-1].text == "An ordinary paragraph."
    check = Verifier("When does it close?", [source]).check
    assert check("In winter it is open until 16:00 every day.").claims[0].status == SUPPORTED
    assert check("In summer it is open until 16:00 every day.").claims[0].status != SUPPORTED
