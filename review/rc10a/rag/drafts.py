#!/usr/bin/env python3
"""What does the evidence check of strict mode do to the answers of a real model? Compares the draft with what was shown, by the frozen scoring rules.

    python drafts.py --corpus corpus/heldout --answers answers.jsonl [--out drafts.json]

``answers.jsonl`` comes from ``evaluate.py answers --mode strict``. The draft is put together from the statements that the application stored: those that were shown
and those that were withheld. A draft of "I do not know" by the model has none. Nothing is asked again.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "corpus"))
sys.dont_write_bytecode = True
import scoring  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--corpus", type=Path, required=True)
ap.add_argument("--answers", type=Path, required=True)
ap.add_argument("--out", type=Path)
a = ap.parse_args()
qs = {q["id"]: q for q in map(json.loads, (a.corpus / "questions.jsonl").read_text().splitlines())}
rows = []
for r in map(json.loads, a.answers.read_text().splitlines()):
    q, g = qs[r["id"]], r["grounding"] or {}
    parts = sorted([*g.get("withheld", []), *g.get("claims", [])], key=lambda c: c.get("start", 0))
    draft, shown = " ".join(c["text"] for c in parts), re.sub(r"\s*\[\d+(?:[,; ]+\d+)*\]", "", r["answer"])

    def grade(text: str, said_no: bool, q: dict = q) -> str:
        if said_no:
            return "false_refusal" if q["answerable"] else "refused"
        return (scoring.score_answer if q["answerable"] else scoring.score_unanswerable)(q, text)["verdict"]

    rows.append({"id": r["id"], "category": q["category"], "answerable": q["answerable"], "question": q["question"], "expected": q["answer"], "outcome": g.get("outcome"), "reason": g.get("reason"),
                 "draft_verdict": grade(draft, not parts), "shown_verdict": grade(shown, g.get("outcome") == "abstained"), "draft": draft, "shown": shown,
                 "issues": [i for c in g.get("withheld", []) for i in c.get("issues", [])]})
for name, part in (("answerable", True), ("unanswerable", False)):
    mine = [x for x in rows if x["answerable"] is part]
    print(name, len(mine))
    for (d, s), n in sorted(Counter((x["draft_verdict"], x["shown_verdict"]) for x in mine).items()):
        print(f"  draft {d:15} -> shown {s:15} {n}")
print("reasons of refusals:", dict(Counter(x["reason"] for x in rows if x["outcome"] == "abstained")))
if a.out:
    a.out.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
