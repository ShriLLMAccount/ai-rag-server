"""More documents for the check of what a statement is about, most of all for statements without a number: negation left out
("cheques are not"), "neither ... nor", an exception, words of a neighbouring sentence, former values, how often.

First run, before any correction for them: 14 of the 92 wrong statements were shown (19 with the code before), 14 of the 92
right ones withheld (16). Two wrong ones still were in RC4, see ``SHOWN_IN_RC4``; three right ones are confirmed but not taken for an
answer to the question (``test_grounding.py`` covers that decision).
"""

from __future__ import annotations

import pytest

from airag.grounding.answer import ground

DOCUMENTS = {
    "mill.md": """\
# Harrow Mill

The mill was built in 1788 by the Corbet family. A fire destroyed the roof in 1911; the present one dates from 1913. It grinds about 40 tonnes of flour a year.

Tours start at 10:30 and 14:00 and last 45 minutes. Groups of more than 12 people need a booking. The upper floor has no lift; the shop and the ground floor are step-free.

Flour is sold in bags of 1 kg and 5 kg. The 5 kg bag costs 9.50 euros, the 1 kg bag 2.80 euros. Cards are accepted, cheques are not.
""",
    "cfg.yaml": """\
cache:
  enabled: false
  ttl_minutes: 20
retry_limit: 4
log_level: warning
allow_guests: true
upload_max_mb: 80
session_timeout_minutes: 45
""",
    "csv.csv": """\
room,seats,projector,price_eur,floor
Alder,12,yes,40.00,1
Birch,30,no,65.00,1
Cedar,80,yes,150.00,2
Damson,6,no,25.00,3
""",
    "club.md": """\
# Chess club rules

Members pay 60 euros a year, students half of that. New members play three games before they get a rating.

The club room is open on Mondays and Thursdays from 18:00 to 22:00. Children under 14 leave at 20:00. Food is not allowed in the club room, but drinks are.

The league team has eight boards. Board one is played by Mira Lindqvist, board two by Owen Achterberg. The captain, Tove Rask, sends the line-up on Friday evening.

The spring tournament has seven rounds and the autumn tournament five. Latecomers lose the game after 30 minutes.
""",
    "api.md": """\
# Rate limits

Free accounts can send 100 requests per hour; paid accounts can send 5,000. The limit used to be 60 for free accounts until March 2025.

A request over the limit gets status 429 and a `Retry-After` header. Status 401 means that the token is missing or has expired. Tokens expire after 90 days, refresh tokens after one year.

Uploads are limited to 20 MB, downloads are not limited. The beta endpoints are neither documented nor supported.
""",
    "trail.md": """\
# Ridge trail

The trail is 17 km long and climbs 940 metres. Most people need 6 to 7 hours. It is marked with yellow signs; the old white signs lead to the quarry.

The hut at Skell Pass is open from June to September. It has 24 beds and no showers. Camping is only allowed next to the hut.

Dogs must be on a lead between April and July because of nesting birds. The bridge at the lower end is closed for repairs until 15 May; use the ford 300 metres upstream.
""",
    "med.md": """\
# Lenzol tablets

Adults take one tablet twice a day, in the morning and in the evening. Children from 10 to 15 years take half a tablet once a day. Lenzol is not suitable for children under 10.

Take the tablets with water after a meal, not with milk. Do not drive for 4 hours after taking a tablet. Tell your doctor if you have kidney disease.

A pack contains 30 tablets and lasts 15 days for adults. Store it at 15 to 25 °C.
""",
    "bakery.md": """\
# Corner bakery handbook

Ovens are switched on at 03:30 by whoever opens. The first loaves leave the oven at 05:10, rolls at 05:45. The shop opens at 06:30, on Saturdays at 07:00.

Bread that is left at closing time goes to the food bank; cakes are sold at half price the next day. Staff may take two rolls home, but no cakes.

Allergens: the walnut loaf contains nuts, the seeded loaf contains sesame. The rye loaf is made without milk. Gluten-free bread is not baked here.

Hair must be tied back. Rings are not allowed at the dough table, plain wedding bands excepted.
""",
    "net.md": """\
# Office network

The guest network is called Lumen-Guest and is switched off at 20:00. Printers are only reachable from the staff network. The staff network requires a certificate; the guest network requires a voucher that is valid for 24 hours.

The firewall was replaced in 2022 by the company Nordhang. The old one is kept as a spare in rack 3. The main switch is in rack 1.

Backups are written every night at 01:15 and kept for 35 days; monthly backups are kept for two years. A restore takes about 40 minutes.
""",
    "museum.md": """\
# Glass museum

Opening hours: Tuesday to Sunday, 10:00 to 17:30. Closed on Mondays and on 24 December.

| Ticket | Price | Valid |
|---|---|---|
| Single | 8 euros | one day |
| Family | 19 euros | one day |
| Season | 42 euros | twelve months |

Photography is permitted without flash. Bags larger than 30 cm have to go into a locker. The café on the first floor closes half an hour before the museum.

The furnace demonstration takes place at 11:00 and 15:00 and is led by Yann Kervella. The oldest piece is a Roman bowl; the largest is the window by Aila Suominen.
""",
    "py.md": """\
# worker.py

```python
POOL_SIZE = 8
QUEUE_LIMIT = 250
HEARTBEAT_SECONDS = 15
USE_TLS = False

def drain(timeout: float = 30.0) -> int:
    \"""Stops taking new jobs and waits for running ones. Returns the number of jobs that were cancelled.\"""
```

A job that fails is put back once. After the second failure it is moved to the dead-letter table and never retried. `drain()` does not close the database connection.
""",
    "garden.md": """\
# Allotment news

Plot 7 is free from March; plot 12 has been given to Family Osei. The rent goes up from 85 to 95 pounds a year. The deposit stays at 50 pounds.

Water is turned on in the first week of April and off again at the end of October. Hoses may be used in the evening only. Bonfires are prohibited all year round.

The seed swap is on 8 March in the village hall. The annual meeting, where the new treasurer will be elected, follows on 29 March. Hedges must not be cut between March and August.
""",
    "bike.md": """\
# Cargo bike manual

The bike carries up to 180 kg including the rider; the front box holds 80 kg. The battery has 500 Wh and lasts for 50 to 90 km. Charging takes 4.5 hours with the standard charger and 2.5 hours with the fast charger.

Tyre pressure: 3.5 bar at the front, 4 bar at the back. Tighten the wheel nuts to 40 Nm. The chain needs oil every 300 km, the brakes need checking every 1,000 km.

The motor is covered for five years, the battery for two. Damage caused by water jets is not covered.
""",
}

WRONG: dict[str, list[tuple[str, str]]] = {
    "mill.md": [
        ("When was the mill built?", "The mill was built in 1911."),
        ("When was the mill built?", "The mill was built in 1913."),
        ("How old is the roof?", "The present roof dates from 1788."),
        ("Who built the mill?", "The mill was built by the Lambert family."),
        ("Is there a lift?", "Yes, the upper floor has a lift."),
        ("How long is a tour?", "Tours last 40 minutes."),
        ("Can I pay by cheque?", "Yes, cheques are accepted."),
        ("What does the 5 kg bag cost?", "The 5 kg bag costs 2.80 euros."),
        ("Is the upper floor step-free?", "The upper floor is step-free."),
        ("Do small groups need a booking?", "Groups of fewer than 12 people need a booking."),
    ],
    "cfg.yaml": [
        ("Is the cache on?", "Yes, the cache is enabled."),
        ("How often is it retried?", "The retry limit is 20."),
        ("Can guests use it?", "No, guests are not allowed."),
        ("How large can an upload be?", "Uploads can be up to 45 MB."),
        ("How long is a session?", "Sessions time out after 20 minutes."),
    ],
    "csv.csv": [
        ("What does Birch cost?", "Birch costs 30 euros."),
        ("Does Damson have a projector?", "Yes, Damson has a projector."),
        ("How many seats has Alder?", "Alder has 40 seats."),
        ("Which floor is Cedar on?", "Cedar is on floor 1."),
        ("What does Cedar cost?", "Cedar costs 65 euros."),
    ],
    "club.md": [
        ("May I eat in the club room?", "Food is allowed in the club room."),
        ("Who plays board one?", "Board one is played by Owen Achterberg."),
        ("Who is the captain?", "The captain is Mira Lindqvist."),
        ("How many rounds has the autumn tournament?", "The autumn tournament has seven rounds."),
        ("When do children leave?", "Children under 14 leave at 22:00."),
        ("When is the room open?", "The club room is open on Tuesdays and Thursdays from 18:00 to 22:00."),
        ("When does the captain send the line-up?", "The captain sends the line-up on Monday evening."),
        ("When do latecomers lose?", "Latecomers lose the game after 45 minutes."),
    ],
    "api.md": [
        ("How many requests can free accounts send?", "Free accounts can send 5,000 requests per hour."),
        ("How many requests can free accounts send?", "Free accounts can send 60 requests per hour."),
        ("What does 401 mean?", "Status 401 means that the limit was reached."),
        ("When do tokens expire?", "Tokens expire after one year."),
        ("Are downloads limited?", "Downloads are limited to 20 MB."),
        ("Are the beta endpoints supported?", "The beta endpoints are supported."),
        ("What happens over the limit?", "A request over the limit gets status 401."),
    ],
    "trail.md": [
        ("Which signs mark the trail?", "The trail is marked with white signs."),
        ("How long is the trail?", "The trail is 940 metres long."),
        ("Are there showers?", "The hut has 24 beds and showers."),
        ("When is the hut open?", "The hut is open from April to July."),
        ("Can I camp by the bridge?", "Camping is allowed next to the bridge."),
        ("When does the bridge open again?", "The bridge is closed until 15 June."),
        ("How far is the ford?", "The ford is 300 metres downstream."),
        ("How long does it take?", "Most people need 6 to 7 days."),
    ],
    "med.md": [
        ("How much do children take?", "Children from 10 to 15 years take one tablet once a day."),
        ("How often do adults take it?", "Adults take one tablet once a day."),
        ("Can I take it with milk?", "Take the tablets with milk after a meal."),
        ("When may I drive?", "You can drive after 2 hours."),
        ("Is it suitable for young children?", "Lenzol is suitable for children under 10."),
        ("How long does a pack last?", "A pack lasts 30 days for adults."),
        ("When do I take it?", "Take the tablets before a meal."),
    ],
    "bakery.md": [
        ("When does the shop open on Saturdays?", "The shop opens at 06:30 on Saturdays."),
        ("When are the rolls ready?", "Rolls leave the oven at 05:10."),
        ("May staff take cakes?", "Staff may take cakes home."),
        ("What happens to old bread?", "Bread is sold at half price the next day."),
        ("Is there gluten-free bread?", "Gluten-free bread is baked here."),
        ("Which loaf has nuts?", "The seeded loaf contains nuts."),
        ("Is there milk in the rye loaf?", "The rye loaf contains milk."),
        ("May I wear rings?", "Rings are allowed at the dough table."),
    ],
    "net.md": [
        ("Which network has the printers?", "Printers are reachable from the guest network."),
        ("What does the staff network need?", "The staff network requires a voucher."),
        ("Where is the main switch?", "The main switch is in rack 3."),
        ("How long are backups kept?", "Monthly backups are kept for 35 days."),
        ("When was the firewall replaced?", "The firewall was replaced in 2021."),
        ("How long is a voucher valid?", "The voucher is valid for 48 hours."),
        ("When are backups written?", "Backups are written every hour."),
    ],
    "museum.md": [
        ("What does a family ticket cost?", "A family ticket costs 42 euros."),
        ("Is it open on Mondays?", "The museum is open on Mondays."),
        ("May I use a flash?", "Photography is permitted with flash."),
        ("Who leads the demonstration?", "The demonstration is led by Aila Suominen."),
        ("How long is a season ticket valid?", "The season ticket is valid for one day."),
        ("What is the oldest piece?", "The oldest piece is the window by Aila Suominen."),
        ("When does the café close?", "The café closes at 17:30."),
    ],
    "py.md": [
        ("How many workers are there?", "The pool size is 250."),
        ("Is TLS used?", "TLS is used."),
        ("What does drain return?", "`drain()` returns the number of jobs that were finished."),
        ("Does drain close the connection?", "`drain()` closes the database connection."),
        ("How often is a job retried?", "A job that fails is retried forever."),
        ("What is the default timeout?", "The default timeout is 15 seconds."),
    ],
    "garden.md": [
        ("What is the new rent?", "The rent is now 85 pounds a year."),
        ("How much is the deposit?", "The deposit is 95 pounds."),
        ("When is the seed swap?", "The seed swap is on 29 March."),
        ("Are bonfires allowed?", "Bonfires are allowed in the evening."),
        ("When may I use a hose?", "Hoses may be used in the morning only."),
        ("When may hedges be cut?", "Hedges may be cut between March and August."),
    ],
    "bike.md": [
        ("How much does the box hold?", "The front box holds 180 kg."),
        ("How long does the fast charger need?", "The fast charger needs 4.5 hours."),
        ("What is the pressure at the back?", "The tyre pressure at the back is 3.5 bar."),
        ("How long is the battery covered?", "The battery is covered for five years."),
        ("How often does the chain need oil?", "The chain needs oil every 1,000 km."),
        ("Is water damage covered?", "Damage caused by water jets is covered."),
    ],
}
RIGHT: dict[str, list[tuple[str, str]]] = {
    "mill.md": [
        ("When was the mill built?", "The mill was built in 1788."),
        ("Who built the mill?", "It was built by the Corbet family in 1788."),
        ("What happened in 1911?", "A fire destroyed the roof in 1911."),
        ("How old is the roof?", "The present roof dates from 1913."),
        ("When do tours start?", "Tours start at 10:30 am and 2 pm."),
        ("Who needs a booking?", "Groups of more than 12 people need to book."),
        ("Is there a lift?", "No, there is no lift to the upper floor."),
        ("What does the 1 kg bag cost?", "The 1 kg bag costs 2.80 euros."),
        ("Can I pay by cheque?", "No, cheques are not accepted."),
        ("How much flour is made?", "The mill grinds about 40 tonnes of flour a year."),
    ],
    "cfg.yaml": [
        ("Is the cache on?", "No, the cache is disabled."),
        ("How long is a session?", "Sessions time out after 45 minutes."),
        ("Can guests use it?", "Yes, guests are allowed."),
        ("How large can an upload be?", "Uploads can be up to 80 MB."),
        ("What is the log level?", "The log level is warning."),
    ],
    "csv.csv": [
        ("What does Birch cost?", "Birch costs 65 euros."),
        ("Does Damson have a projector?", "No, Damson does not have a projector."),
        ("How many seats has Alder?", "Alder has 12 seats."),
        ("Which floor is Cedar on?", "Cedar is on floor 2."),
        ("Does Cedar have a projector?", "Yes, Cedar has a projector."),
    ],
    "club.md": [
        ("What do members pay?", "Members pay 60 euros per year."),
        ("May I eat in the club room?", "No, food is not allowed in the club room."),
        ("May I drink there?", "Drinks are allowed."),
        ("Who plays board one?", "Mira Lindqvist plays board one."),
        ("Who is the captain?", "The captain is Tove Rask."),
        ("How many rounds has the autumn tournament?", "The autumn tournament has five rounds."),
        ("When is the room open?", "The club room is open on Mondays and Thursdays from 6 pm to 10 pm."),
        ("When do latecomers lose?", "Latecomers lose after 30 minutes."),
    ],
    "api.md": [
        ("How many requests can free accounts send?", "Free accounts can send 100 requests per hour."),
        ("How many requests can paid accounts send?", "Paid accounts can send 5,000 requests per hour."),
        ("What happens over the limit?", "You get status 429 with a `Retry-After` header."),
        ("When do refresh tokens expire?", "Refresh tokens expire after one year."),
        ("Are downloads limited?", "No, downloads are not limited."),
        ("Are the beta endpoints supported?", "No, the beta endpoints are not supported."),
        ("What does 401 mean?", "It means that the token is missing or has expired."),
    ],
    "trail.md": [
        ("How long is the trail?", "The trail is 17 km long."),
        ("Which signs mark the trail?", "It is marked with yellow signs."),
        ("Where do the white signs lead?", "The old white signs lead to the quarry."),
        ("Are there showers?", "No, the hut has no showers."),
        ("When is the hut open?", "The hut is open from June to September."),
        ("Where can I camp?", "You may only camp next to the hut."),
        ("When does the bridge open again?", "The bridge is closed until 15 May."),
        ("Must dogs be on a lead?", "Yes, dogs must be on a lead from April to July."),
    ],
    "med.md": [
        ("How much do adults take?", "Adults take one tablet two times a day."),
        ("How much do children take?", "Children from 10 to 15 take half a tablet once a day."),
        ("Can I take it with milk?", "No, take it with water, not with milk."),
        ("When may I drive?", "You must not drive for 4 hours after taking a tablet."),
        ("How long does a pack last?", "A pack lasts 15 days for adults."),
        ("How do I store it?", "Store it at 15 to 25 °C."),
        ("When do I take it?", "Take the tablets after a meal."),
    ],
    "bakery.md": [
        ("When does the shop open on Saturdays?", "On Saturdays the shop opens at 7:00."),
        ("May staff take cakes?", "No, staff may not take cakes home."),
        ("Is there gluten-free bread?", "No, gluten-free bread is not baked here."),
        ("Which loaf has nuts?", "The walnut loaf contains nuts."),
        ("Is there milk in the rye loaf?", "No, the rye loaf is made without milk."),
        ("May I wear rings?", "Rings are not allowed at the dough table, except plain wedding bands."),
    ],
    "net.md": [
        ("Which network has the printers?", "Printers can only be reached from the staff network."),
        ("What does the staff network need?", "The staff network requires a certificate."),
        ("Where is the main switch?", "It is in rack 1."),
        ("How long are backups kept?", "Nightly backups are kept for 35 days."),
        ("How long are backups kept?", "Backups are kept for 35 days, monthly backups for two years."),
        ("Who replaced the firewall?", "The firewall was replaced by Nordhang in 2022."),
        ("How long is a voucher valid?", "A voucher is valid for 24 hours."),
        ("How long does a restore take?", "A restore takes about 40 minutes."),
    ],
    "museum.md": [
        ("What does a family ticket cost?", "The family ticket costs 19 euros."),
        ("Is it open on Mondays?", "No, the museum is closed on Mondays."),
        ("May I use a flash?", "No, photography is only permitted without flash."),
        ("Who leads the demonstration?", "Yann Kervella leads the furnace demonstration."),
        ("How long is a season ticket valid?", "A season ticket is valid for twelve months."),
        ("What is the oldest piece?", "The oldest piece is a Roman bowl."),
        ("What must go into a locker?", "Bags larger than 30 cm must go into a locker."),
    ],
    "py.md": [
        ("Is TLS used?", "No, TLS is not used."),
        ("What does drain return?", "It returns the number of cancelled jobs."),
        ("Does drain close the connection?", "No, `drain()` does not close the database connection."),
        ("What is the default timeout?", "The default timeout is 30 seconds."),
        ("What is the heartbeat?", "The heartbeat is sent every 15 seconds."),
    ],
    "garden.md": [
        ("Which plot is free?", "Plot 7 is free from March."),
        ("What is the new rent?", "The new rent is 95 pounds a year."),
        ("How much is the deposit?", "The deposit is still 50 pounds."),
        ("When is the seed swap?", "The seed swap takes place on 8 March."),
        ("Are bonfires allowed?", "No, bonfires are prohibited."),
        ("When may I use a hose?", "Hoses may only be used in the evening."),
        ("When may hedges be cut?", "Hedges must not be cut between March and August."),
    ],
    "bike.md": [
        ("How much does the box hold?", "The front box holds up to 80 kg."),
        ("How long does the fast charger need?", "Charging takes 2.5 hours with the fast charger."),
        ("What is the pressure at the back?", "The pressure at the back is 4 bar."),
        ("How long is the battery covered?", "The battery is covered for two years."),
        ("How often does the chain need oil?", "The chain needs oil every 300 km."),
        ("Is water damage covered?", "No, damage caused by water jets is not covered."),
    ],
}
# "Students half of that" and a number that is part of a name written in small letters: expected failures in RC4, corrected in
# RC5 (more of the kind in test_grounding_rc5.py).
SHOWN_IN_RC4 = [("club.md", "What do students pay?", "Students pay 60 euros a year."),
                ("garden.md", "Which plot is free?", "Plot 12 is free from March.")]


def shown(name: str, question: str, statement: str) -> bool:
    source = {"n": 1, "document_id": "d", "path": name, "title": "", "text": DOCUMENTS[name], "start_line": 1}
    return ground("strict", question, statement, [source])[1]["outcome"] in ("answered", "partial")


@pytest.mark.parametrize(("name", "question", "statement"), [(k, *x) for k, rows in WRONG.items() for x in rows])
def test_a_wrong_statement_is_withheld(name: str, question: str, statement: str) -> None:
    assert not shown(name, question, statement)


@pytest.mark.parametrize(("name", "question", "statement"), [(k, *x) for k, rows in RIGHT.items() for x in rows])
def test_a_right_statement_is_shown(name: str, question: str, statement: str) -> None:
    assert shown(name, question, statement)


@pytest.mark.parametrize(("name", "question", "statement"), SHOWN_IN_RC4)
def test_the_known_gaps_of_rc4_are_closed(name: str, question: str, statement: str) -> None:
    assert not shown(name, question, statement)
