"""A value counts as evidence only for the thing that the source gives it for (docs/rc4/INDEPENDENT_REVIEW.md, second review).

Every pair of lists holds statements that differ from each other in one detail: the wrong one must be refused, and the
right one must not be lost.
"""

from __future__ import annotations

from typing import Any

import pytest

from airag.evaluation import datasets
from airag.grounding.answer import ground
from airag.grounding.conflicts import find_conflicts
from airag.grounding.draft import read_draft
from airag.grounding.evidence import build_sources
from airag.grounding.polarity import contradiction
from airag.grounding.quantities import quantities
from airag.grounding.text import numbers, says_not_found
from airag.grounding.verify import SUPPORTED, Verifier

WEIGHTS = "The Skerry 11 weighs 61 kg. The Skerry 14 weighs 84 kg."
TABLE = "| Boat | Length (m) | Weight (kg) |\n|---|---|---|\n| Skerry 11 | 3.90 | 61 |\n| Skerry 14 | 4.27 | 84 |"
BARE_TABLE = "Boat | Length in m | Weight in kg\n---|---|---\nSkerry 11 | 3.90 | 61\nSkerry 14 | 4.27 | 84"
PEOPLE = "Ines Harrow runs the workshop. Peter Vance looks after the boats."
HOURS = "The workshop opens at 8:30 and closes at 17:00."

# (source, question, statement)
WRONG = [
    (WEIGHTS, "How heavy is the Skerry 14?", "The Skerry 14 weighs 61 kg."),
    (WEIGHTS, "How heavy are the boats?", "The Skerry 14 weighs 61 kg."),
    (WEIGHTS, "How heavy are the boats?", "The Skerry 11 weighs 84 kg and the Skerry 14 weighs 61 kg."),
    ("Oars cost 12 euros. Paddles cost 9 euros.", "What do oars cost?", "Oars cost 9 euros."),
    ("- Oars: 12 euros\n- Paddles: 9 euros", "What do oars cost?", "Oars cost 9 euros."),
    ("retention_days = 45\nmax_attempts = 14", "What is max_attempts?", "max_attempts is 45."),
    (PEOPLE, "Who runs the workshop?", "Peter Vance runs the workshop."),
    (PEOPLE, "Who runs the workshop?", "Margaret runs the workshop."),
    (PEOPLE, "Who does what?", "Peter Vance runs the workshop and Ines Harrow looks after the boats."),
    (TABLE, "How heavy are the boats?", "The Skerry 14 weighs 61 kg."),
    (TABLE, "How heavy is the Skerry 14?", "The Skerry 14 weighs 4.27 kg."),
    (BARE_TABLE, "How heavy is the Skerry 14?", "The Skerry 14 weighs 4.27 kg."),
    (BARE_TABLE, "How heavy is the Skerry 14?", "The Skerry 14 weighs 61 kg."),
    (HOURS, "Does the workshop close at 18:00?", "Yes, the workshop closes at 18:00."),
    (HOURS, "Does the workshop close at 18:00?", "Yes, the workshop closes at 17:00."),
    (HOURS, "When does the workshop close?", "The workshop closes at 8:30."),
    (HOURS, "When does the workshop close?", "The workshop closes at 5 a.m."),
    ("The interval is 45 seconds.", "What is it?", "The interval is 45 minutes."),
    ("The fair is on 5 June.", "When?", "The fair is on 5 July."),
    ("The fair is on Thursday.", "When?", "The fair is on Tuesday."),
    ("Store it at -18 °C.", "What temperature?", "Store it at 18 °C."),
    ("Dogs are not allowed on board.", "Are dogs allowed?", "Dogs are allowed on board."),
    ("Dogs are allowed on board.", "Are dogs allowed?", "Dogs are not allowed on board."),
    ("Children under 16 need a vest.", "Who needs a vest?", "Children over 16 need a vest."),
    ("The boat has two masts.", "How many?", "The boat has one mast."),
    ("重量は84キロです。", "重量?", "重量は99キロです。"),
    ("The boat is 4,27 m long.", "How long?", "The boat is 27 m long."),
    ("The guarantee covers the hull and the sails.", "Does the guarantee cover sails?", "It does not cover the sails."),
    ("Hull 1200 euros. Mast 350 euros.", "How much?", "The sum is 1200 + 350 = 1559 euros."),
    ("```\nretention_days = 45\n```", "Code?", "```\nretention_days = 99\n```"),
    ("The boat is green.", "Who designed it?", "Note: it was designed by Torvald Brun in 1987!"),
    ("It takes 45 minutes.", "How long?", "Answer: 99 minutes"),
    ("The barge is built of steel.", "What?", "The barge is built of oak."),
]
RIGHT = [
    (WEIGHTS, "How heavy is the Skerry 14?", "The Skerry 14 weighs 84 kg."),
    (WEIGHTS, "How heavy are the boats?", "The Skerry 11 weighs 61 kg."),
    (WEIGHTS, "How heavy are the boats?", "The Skerry 11 weighs 61 kg and the Skerry 14 weighs 84 kg."),
    ("Oars cost 12 euros. Paddles cost 9 euros.", "What do oars cost?", "Oars cost 12 euros."),
    ("- Oars: 12 euros\n- Paddles: 9 euros", "What do paddles cost?", "Paddles cost 9 euros."),
    ("retention_days = 45\nmax_attempts = 14", "What is max_attempts?", "max_attempts is 14."),
    (PEOPLE, "Who runs the workshop?", "Ines Harrow runs the workshop."),
    (PEOPLE, "Who does what?", "Ines Harrow runs the workshop and Peter Vance looks after the boats."),
    (TABLE, "How heavy are the boats?", "The Skerry 14 weighs 84 kg."),
    (BARE_TABLE, "How heavy is the Skerry 14?", "The Skerry 14 weighs 84 kg."),
    (BARE_TABLE, "How long is the Skerry 14?", "The Skerry 14 is 4.27 m long."),
    (HOURS, "Does the workshop close at 18:00?", "No, the workshop closes at 17:00."),
    (HOURS, "Does the workshop close at 18:00?", "The workshop closes at 17:00, not 18:00."),
    (HOURS, "When does the workshop close?", "The workshop closes at 5 p.m."),
    ("The fair is on 2025-06-05.", "When?", "The fair is on 5 June 2025."),
    ("Store it at -18 °C.", "What temperature?", "Store it at -18 °C."),
    ("Dogs are not allowed on board.", "Are dogs allowed?", "No, dogs are not allowed on board."),
    ("The boat is 4.27 m long.", "How long?", "It is 4.27 m long."),
    ("The turnover was £2.4 million.", "Turnover?", "The turnover was £2,400,000."),
    ("The club has two hundred members.", "How many members?", "The club has 200 members."),
    ("The boat is 4,27 m long.", "How long?", "The boat is 4.27 m long."),
    ("The guarantee does not cover the batteries.", "Does the guarantee cover the batteries?",
     "The guarantee does not cover the batteries."),
    ("Hull 1200 euros. Mast 350 euros.", "How much?", "The sum is 1200 + 350 = 1550 euros."),
    ("```\nretention_days = 45\n```", "Code?", "```\nretention_days = 45\n```"),
    ("Oars are varnished twice a year.", "How often?", "Oars are varnished twice a year."),
]


def cite(n: int, text: str, path: str = "") -> dict[str, Any]:
    return {"n": n, "text": text, "path": path or f"{n}.md", "document_id": f"d{n}", "start_line": 1}


def supported(source: str, question: str, statement: str) -> bool:
    claims = Verifier(question, build_sources([cite(1, source, "doc.md")])).check(statement).claims
    return bool(claims) and all(c.status == SUPPORTED for c in claims)


@pytest.mark.parametrize(("source", "question", "statement"), WRONG)
def test_a_wrong_detail_is_never_confirmed(source: str, question: str, statement: str) -> None:
    assert not supported(source, question, statement)


@pytest.mark.parametrize(("source", "question", "statement"), RIGHT)
def test_a_right_statement_is_confirmed(source: str, question: str, statement: str) -> None:
    assert supported(source, question, statement)


def test_a_true_statement_about_another_model_is_confirmed_next_to_the_answer() -> None:
    _, r = ground("assisted", "How heavy is the Skerry 14?",
                  "The Skerry 14 weighs 84 kg [1]. The Skerry 11 weighs 61 kg [1].", [cite(1, WEIGHTS)])
    assert [s[:2] for s in r["markers"]["states"]] == [[1, "confirmed"], [1, "confirmed"]]


@pytest.mark.parametrize("draft", [
    "The Skerry 14 weighs 99 kg[1]. The Skerry 14 weighs 84 kg [1].",
    "The 🚤 Skerry 14 weighs 99 kg [ 1 ]. The Skerry 14 weighs 84 kg [source 1].",
])
def test_every_citation_carries_its_own_result_and_position(draft: str) -> None:
    text, r = ground("assisted", "How heavy is the Skerry 14?", draft, [cite(1, WEIGHTS)])
    states = r["markers"]["states"]
    assert [s[1] for s in states] == ["unconfirmed", "confirmed"]
    assert all(text[a] == "[" and text[b - 1] == "]" and "1" in text[a:b] for _, _, a, b in states)


def test_code_with_an_index_is_not_a_citation() -> None:
    _, r = ground("assisted", "How heavy is the Skerry 14?", "Set row[1] = 5 and `a[1]`.", [cite(1, WEIGHTS)])
    assert r["markers"]["states"] == []


@pytest.mark.parametrize(("written", "value"), [
    ("£2.4 million", "2400000"), ("£2,400,000", "2400000"), ("two hundred", "200"), ("4,27 m", "4.27"), ("84kg", "84"),
])
def test_one_number_in_many_notations(written: str, value: str) -> None:
    assert value in numbers(written)


def test_quantities_keep_unit_and_sign() -> None:
    def first(text: str) -> tuple[Any, str]:
        q = quantities(text)[0]
        return q.value, q.kind

    assert first("45 minutes") != first("45 seconds")
    assert first("-18 °C") != first("18 °C")
    assert first("2 weeks") == first("14 days")


@pytest.mark.parametrize(("claim", "source", "opposed"), [
    ("Dogs are allowed on board.", "Dogs are not allowed on board.", True),
    ("Dogs are forbidden on board.", "Dogs are not allowed on board.", False),
    ("Children over 16 need a vest.", "Children under 16 need a vest.", True),
    ("It must be at least 10 seconds.", "It must not be set below 10 seconds.", False),
    ("The guarantee does not cover batteries.", "The guarantee covers the hull but not the batteries.", False),
])
def test_contradiction(claim: str, source: str, opposed: bool) -> None:
    assert bool(contradiction(claim, source)) == opposed


@pytest.mark.parametrize(("text", "declines"), [
    ("The sources do not say this.", True), ("The price is not mentioned.", True),
    ("The guarantee does not cover the batteries.", False), ("Refunds are not given for late cancellations.", False),
])
def test_a_negative_statement_is_not_a_refusal(text: str, declines: bool) -> None:
    assert says_not_found(text) == declines


@pytest.mark.parametrize(("question", "texts", "found"), [
    ("How long are reports kept?", ["Reports are kept for 30 days.", "Backups are kept for 90 days."], 0),
    ("How long are reports kept?", ["Reports are kept for 30 days.", "Reports are kept for 90 days."], 1),
    ("What does a day ticket cost?", ["A day ticket costs 12 euros.", "A week ticket costs 40 euros."], 0),
])
def test_different_things_are_no_conflict(question: str, texts: list[str], found: int) -> None:
    assert len(find_conflicts(question, build_sources([cite(i, t) for i, t in enumerate(texts, 1)]))) == found


@pytest.mark.parametrize(("question", "row"), [("How deep is the water at berth East 1?", ""), ("How deep is berth East 2 according to the documents?", "| East 2 |")])
def test_two_things_that_a_number_tells_apart_are_not_compared(question: str, row: str) -> None:
    """Seen with a real model in RC9: a note about the depth of East 2 was shown as contradicting the table's row for East 1, for both questions."""
    docs = datasets.built_in()["harbour-development"].docs
    found = find_conflicts(question, build_sources([cite(i, docs[p], p) | {"title": p} for i, p in enumerate(("berths.md", "minutes-2025-04.md"), 1)]))
    assert len(found) == bool(row) and all(any(s["quote"].startswith(row) for s in f["sources"]) for f in found)


MANAGER = "The harbour office reports the wind every hour. From 14 metres per second the Petrel stays in port; the Marlin sails up to 18. The duty manager, Oddny Falk, decides."


@pytest.mark.parametrize(("question", "answer", "fine"), [
    ("What is the name of the captain of the Marlin?", "The captain of the Marlin is Oddny Falk [1].", False),
    ("Who is the captain of the Marlin?", "Oddny Falk is the captain of the Marlin [1].", False),
    ("Who is the harbour master?", "The harbour master is Oddny Falk [1].", False),
    ("Who is the duty manager?", "The duty manager is Oddny Falk [1].", True),
    ("Who decides about the Petrel?", "Oddny Falk is the manager who decides [1].", True),
])
def test_a_title_that_no_source_gives_to_anybody_is_not_confirmed(question: str, answer: str, fine: bool) -> None:
    """Seen in RC9 with a wrong answer that was prepared for the demonstration: the name is in the documents, and that alone was enough."""
    assert (Verifier(question, build_sources([cite(1, MANAGER)])).check(answer).claims[0].status == SUPPORTED) is fine


SAFETY = "# Safety rules\n\nWork on the quay stops when the wind is stronger than 17 metres per second. The barrier boat Kestrel leaves within 15 minutes. Stallholders pay 350 crowns for a pitch.\n"


@pytest.mark.parametrize(("question", "answer", "fine"), [
    ("What is the name of the restaurant at the quay?", "The restaurant at the quay stops when the wind is stronger than 17 metres per second [1].", False),
    ("How is the restaurant at the quay called?", "The restaurant at the quay stops when the wind is stronger than 17 metres per second [1].", False),
    ("What is the name of the boat?", "The barrier boat Kestrel leaves within 15 minutes [1].", True),
    ("What is the name of the vessel that leaves within 15 minutes?", "The barrier vessel Kestrel leaves within 15 minutes [1].", True),
    ("What do traders pay for a pitch?", "Traders pay 350 crowns for a pitch [1].", True),   # another word for the same: must not be withheld
])
def test_no_name_is_given_for_something_that_no_source_mentions(question: str, answer: str, fine: bool) -> None:
    """The first two are from the answer of a real model (RC9, 1.7 billion parameters), which strict mode had let through."""
    assert (Verifier(question, build_sources([cite(1, SAFETY)])).check(answer).claims[0].status == SUPPORTED) is fine


FARES = "# Fares\n\nPrices in crowns.\n\n| Passenger | Price |\n|---|---|\n| Adult | 12.50 |\n| Child | 6 |\n\nGroups of 10 passengers or more get 15 percent off their tickets.\n"


@pytest.mark.parametrize(("question", "answer"), [
    ("How much does a ticket for an adult cost?", "A ticket for an adult costs 12.50 crowns [1]."),   # a currency that was not known as one
    ("How large must a group be to get a discount today?", "Groups of 10 passengers or more get 15 percent off their tickets [1]."),  # no document says "today" of itself
])
def test_a_confirmed_answer_is_not_withheld_as_being_about_something_else(question: str, answer: str) -> None:
    text, report = ground("strict", question, answer, [cite(1, FARES, "docs/fares.md")])
    assert report["outcome"] == "answered" and answer[:20] in text


def test_a_calculation_in_a_program_contradicts_no_document() -> None:
    """"tickets -= tickets * share / 100" was shown as a value that disagrees with the 15 percent of the settings."""
    code = 'def total(ages, fares):\n    """Groups get a discount on their tickets."""\n    if len(ages) >= fares["group_from"]:\n        tickets -= tickets * fares["group_discount"] / 100\n'
    settings = "[fares]\ngroup_from = 10\ngroup_discount = 15  # percent, on the tickets of all passengers\n"
    q = "How large must a group be to get a discount?"
    text, report = ground("strict", q, "Groups of 10 passengers or more get 15 percent off their tickets [3].",
                          [cite(1, code, "ferrydesk/fares.py"), cite(2, settings, "config/desk.toml"), cite(3, FARES, "docs/fares.md")])
    assert report["outcome"] == "answered" and "disagree" not in text


def test_text_that_cannot_be_stored_is_made_storable() -> None:
    d = read_draft('{"quote": "", "answer": "It weighs 84 kg \\ud83d."}')
    assert "84 kg" in d.text
    d.text.encode()
    text, _ = ground("strict", "How heavy is the Skerry 14?", "It weighs 84 kg \ud83d.", [cite(1, WEIGHTS)])
    text.encode()
