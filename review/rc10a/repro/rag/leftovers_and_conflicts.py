"""DEMONSTRATES EXISTING DEFECTS of RC9 in strict mode, found with a real 3B model and repeated here with scripted drafts.

    AIRAG_SRC=/path/to/rc9 PYTHONPATH=$AIRAG_SRC/backend python leftovers_and_conflicts.py

1. The rest of an answer is shown although the sentence that it refers to was withheld ("This fine ...", "This price ...", "It is also due ...").
2. "The documents disagree here" about things that do not contradict each other: other periods, the next meeting in the minutes of two meetings.
3. A sentence about car mileage is confirmed with lines about passenger fares.
All documents are those of the invented held-out collection, shortened.
"""
from _app import ask, check, project

FARES = "fare_code,route,category,single_eur,return_eur,valid_from,valid_to,remark\n"
CASES = [
    ("rest of an answer: fine", {"spill.md": "# Diesel spill\n\n- Clean-up cost €6,150.\n- The environment office fined the Trust €2,400.\n"}, "What fine did the Trust have to pay because of the diesel spill?",
     "The Trust had to pay a fine of €2,400 due to the diesel spill [1]. This fine was imposed by the environment office [1].", "2,400"),
    ("rest of an answer: price", {"fares-2025.csv": FARES + "DK-MON,Dunmarra-Kharrow,monthly pass adult,167.00,,2025-01-01,2025-12-31,not transferable\nDB-MON,Dunmarra-Brunnay,monthly pass adult,201.00,,2025-01-01,2025-12-31,not transferable\n"},
     "Price of a monthly pass for adults between Dunmarra and Brunnay in 2025?",
     "The price of a monthly pass for adults between Dunmarra and Brunnay in 2025 is €167.00 [1]. This price is not transferable to other routes [1].", "201"),
]
for name, files, question, draft, key in CASES:
    m, _ = ask(project(files), question, draft)
    print(f"--- {name}\n{m['content']}")
    left = [c["text"] for c in m["grounding"]["claims"] if c["status"] == "supported" and c["text"].startswith(("This", "It "))]
    check(not (left and key not in m["content"]), "a sentence that points back is shown without the sentence it points to" if left and key not in m["content"] else "no such rest")

for name, files, question, draft in [
    ("next meeting", {"minutes-march.md": "# Minutes of the board meeting, 19 March 2025\n\nThe board approved the budget.\n\nNext meeting: 24 September 2025.\n",
                      "minutes-september.md": "# Minutes of the board meeting, 24 September 2025\n\nThe board approved the jetty.\n\nNext meeting: 18 March 2026.\n"},
     "On which date was the board going to meet next after its September 2025 meeting?", "The board was going to meet next on 24 September 2025 [1]."),
    ("passengers", {"annual-2024.md": "# Annual report 2024\n\nThe Trust carried 412,600 passengers in 2024, which is 3.1 percent more than in 2023.\n",
                    "half-year-2025.md": "# Half-year report 2025\n\nFrom January to June 2025 the Trust carried 188,300 passengers.\n"},
     "How many passengers did the Trust carry in 2024?", "The Trust carried 412,600 passengers in 2024 [1]."),
]:
    m, _ = ask(project(files), question, draft)
    print(f"--- {name}\n{m['content']}")
    n = len(m["grounding"].get("conflicts") or [])
    check(n == 0, f"{n} note(s) of a contradiction between documents that do not contradict each other")
    if name == "next meeting":
        check("24 September 2025 [" not in m["content"].split("disagree")[0], "the meeting itself is confirmed as the meeting after it")

m, _ = ask(project({"travel-expenses.md": "# Travel expenses 2025\n\n| Means of transport | Rate |\n|---|---|\n| Private car | €0.31 per kilometre |\n| Train | second class |\n",
                    "fares-2024.csv": FARES + "DB-CAR,Dunmarra-Brunnay,car up to 5 m with driver,39.00,70.00,2024-01-01,2024-12-31,\n",
                    "fares-2025.csv": FARES + "DK-AD,Dunmarra-Kharrow,adult,12.40,22.30,2025-01-01,2025-12-31,\nDB-AD,Dunmarra-Brunnay,adult,14.80,26.60,2025-01-01,2025-12-31,\n"}),
           "What do staff get per kilometre for using their own car on a trip in 2025?",
           "Staff get €0.31 per kilometre for using their own car on a trip in 2025 [1]. This rate is lower than the rate for private cars on trips in 2024, which was €0.31 per kilometre for DK-AD and DB-AD routes,"
           " and €0.31 per kilometre for DB-CAR route, according to fares-2024.csv [1][2][3].")
print("--- mileage\n" + m["content"])
check(not any("DB-CAR" in c["text"] and c["status"] == "supported" for c in m["grounding"]["claims"]), "an invented comparison is confirmed")
