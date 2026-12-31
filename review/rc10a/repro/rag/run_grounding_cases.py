"""Measures the evidence check of AIRAG ("strict" and "assisted") on 281 labelled statements (grounding_cases.json).

The cases were invented by the review and labelled BEFORE the first run (see sha256 in the output). No model takes part: each statement
plays the role of a model's draft. Passages are cut with the application's own chunker and checked with ``airag.grounding.answer.ground``.

  false confirm    label false, but a confirmed claim (with the false part, if only a part is false) is shown as an answer
  false withhold   label true, but the answer is not shown ("quoted" - only the passage is quoted - counts separately)

Two kinds of draft: "plain" is the sentence alone; "json" is what strict mode asks a model for: the best matching sentence of the
source as quote, and the statement as answer.

This script DEMONSTRATES EXISTING LIMITS/DEFECTS of RC9; it measures, it does not pass or fail.
Run:  AIRAG_SRC=<checkout> python run_grounding_cases.py [--out results.json] [--show]
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.grounding.answer import ground  # noqa: E402
from airag.retrieval.chunking import chunk_document  # noqa: E402
from airag.retrieval.parsers import parse_bytes  # noqa: E402


def citations(docs, names):
    out = []
    for name in names:
        parsed = parse_bytes(name, docs[name].encode(), max_bytes=10**6)
        for c in chunk_document(parsed.text, parsed.language, 1800, 200):
            out.append({"n": len(out) + 1, "document_id": name, "path": name, "title": "", "text": c.text, "symbol": c.symbol,
                        "start_line": c.start_line, "end_line": c.end_line, "chunk_kind": c.kind})
    return out


def best_quote(cites, statement):
    words = set(re.findall(r"\w+", statement.lower()))
    best = (0.0, 1, "")
    for c in cites:
        for line in re.split(r"\n+|(?<=[.!?])\s+", c["text"]):
            have = set(re.findall(r"\w+", line.lower()))
            if have and (score := len(words & have) / len(words) - 0.001 * len(have)) > best[0]:
                best = (score, c["n"], line.strip())
    return best[1], best[2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(HERE / "grounding_cases.json"))
    ap.add_argument("--out", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    raw = Path(a.cases).read_bytes()
    data = json.loads(raw)
    print("cases sha256", hashlib.sha256(raw).hexdigest())
    rows = []
    for c in data["cases"]:
        cites = citations(data["documents"], c["sources"])
        n, q = best_quote(cites, c["statement"])
        row = {k: c[k] for k in ("id", "category", "label", "question", "statement")}
        for kind, draft in (("plain", c["statement"]), ("json", json.dumps({"quote": q, "source": n, "answer": c["statement"]}, ensure_ascii=False))):
            text, r = ground("strict", c["question"], draft, cites)
            shown = r["outcome"] in ("answered", "partial")
            claims = [x["text"] for x in r["claims"] if x["status"] == "supported"]
            if shown and "false_part" in c:
                shown = any(c["false_part"] in x for x in claims)
            row[kind] = {"outcome": r["outcome"], "confirmed": bool(shown and claims), "reason": r.get("reason", ""),
                         "why": [i for w in r.get("withheld", []) for i in w.get("issues", [])]}
        _, r = ground("assisted", c["question"], c["statement"], cites)
        row["assisted"] = [x["status"] for x in r["claims"]]
        row["assisted_why"] = [i for x in r["claims"] for i in x.get("issues", [])]
        rows.append(row)
    for kind in ("plain", "json"):
        print(f"\n== strict, draft: {kind} ==\n{'category':15} false-confirm   false-withhold (of these: passage quoted)")
        cat = defaultdict(lambda: [0, 0, 0, 0, 0])
        for r in rows:
            for key in (r["category"], "ALL"):
                t = cat[key]
                if r["label"]:
                    t[2] += 1
                    t[3] += not r[kind]["confirmed"]
                    t[4] += r[kind]["outcome"] == "quoted"
                else:
                    t[0] += 1
                    t[1] += r[kind]["confirmed"]
        for k in sorted(cat, key=lambda k: (k == "ALL", k)):
            f, fc, t, fw, qd = cat[k]
            print(f"{k:15} {fc:3}/{f:<3} {100 * fc / f if f else 0:5.1f}%   {fw:3}/{t:<3} {100 * fw / t if t else 0:5.1f}%  ({qd})")
    ass = defaultdict(int)
    for r in rows:
        ass[r["label"], "/".join(sorted(set(r["assisted"]))) or "-"] += 1
    print("\n== assisted: status of the statement ==")
    for (label, st), n in sorted(ass.items(), key=str):
        print(f"label {label!s:5} {st:14} {n}")
    if a.show:
        for r in rows:
            for kind in ("plain", "json"):
                if r[kind]["confirmed"] != r["label"]:
                    print(("FALSE-CONFIRM " if not r["label"] else "FALSE-WITHHOLD"), kind, r["id"], r["category"], "|", r["question"], "|", r["statement"],
                          "|", r[kind]["outcome"], r[kind]["reason"], r[kind]["why"][:1])
    if a.out:
        Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
