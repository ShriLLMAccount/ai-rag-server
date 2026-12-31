"""A number with a unit in capitals after a capitalised name is not seen by the evidence check; function level, no model.

DEMONSTRATES EXISTING DEFECTS of RC9 (grounding/verify.py, _NO_UNIT and _SERIES).  Run:  AIRAG_SRC=<checkout> python unit_case.py
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.grounding.answer import ground  # noqa: E402

TWO = "The Falke costs 1,290 euros, the Merlin 1,740 euros."
CASES = [  # what it shows, source, question, statement, true?
    ("control: small letters", "Storage: the free account has 5 gb, Premium 200 gb and Business 1000 gb.", "How much storage does Premium have?", "Premium has 200 gb of storage.", True),
    ("control: small letters", "Storage: the free account has 5 gb, Premium 200 gb and Business 1000 gb.", "How much storage does Premium have?", "Premium has 5 gb of storage.", False),
    ("GB", "Storage: the free account has 5 GB, Premium 200 GB and Business 1000 GB.", "How much storage does Premium have?", "Premium has 200 GB of storage.", True),
    ("GB", "Storage: the free account has 5 GB, Premium 200 GB and Business 1000 GB.", "How much storage does Premium have?", "Premium has 5 GB of storage.", False),
    ("EUR", "Shipping costs 6 EUR. Shipping to Norway 19 EUR.", "What does shipping to Norway cost?", "Shipping to Norway costs 19 EUR.", True),
    ("EUR", "Shipping costs 6 EUR. Shipping to Norway 19 EUR.", "What does shipping to Norway cost?", "Shipping to Norway costs 6 EUR.", False),
    ("kWh", "The Kestrel uses 320 kWh a year, the Falke 280 kWh.", "How much energy does the Falke use?", "The Falke uses 280 kWh a year.", True),
    ("German", "Ein Stadtrad kostet 12 Euro pro Tag, ein Elektrorad 29 Euro pro Tag.", "Was kostet ein Elektrorad pro Tag?", "Ein Elektrorad kostet 29 Euro pro Tag.", True),
    ("two names in a sentence", TWO, "What does the Merlin cost?", "The Merlin costs 1,740 euros.", True),
    ("two names in a sentence", TWO, "What does the Falke cost?", "The Falke costs 1,290 euros.", True),
    ("control: two sentences", "The Falke costs 1,290 euros.\nThe Merlin costs 1,740 euros.", "What does the Falke cost?", "The Falke costs 1,290 euros.", True),
]
for what, source, question, statement, label in CASES:
    cite = {"n": 1, "document_id": "d", "path": "d.md", "title": "", "text": source, "start_line": 1}
    _, r = ground("strict", question, statement, [cite])
    ok = (r["outcome"] in ("answered", "partial")) == label
    print("PASS  " if ok else "DEFECT", f"[{what}] {statement!r} is {label}: {r['outcome']}", [i for w in r.get("withheld", []) for i in w["issues"]])
