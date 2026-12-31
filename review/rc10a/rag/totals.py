#!/usr/bin/env python3
"""Totals of two answer runs after the reading, with 95 % Wilson intervals and an exact paired test.

    python totals.py --corpus corpus/heldout --reading human_reading.json --strict score-strict.json --assisted score-assisted.json

The two score files come from ``evaluate.py score --out``. Strict score: only "correct" counts. Lenient score as in SCORING.md.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
for x in ("corpus", "reading", "strict", "assisted"):
    ap.add_argument(f"--{x}", type=Path, required=True)
a = ap.parse_args()
Q = {q["id"]: q for q in map(json.loads, (a.corpus / "questions.jsonl").read_text().splitlines())}
H = json.loads(a.reading.read_text())


def wilson(k: int, n: int) -> str:
    z, p = 1.96, k / n
    m, d = (p + z * z / 2 / n) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n) / (1 + z * z / n)
    return f"{k} of {n} = {100 * p:.0f} % ({100 * (m - d):.0f}-{100 * (m + d):.0f} %)"


right: dict[str, dict[str, bool]] = {}
for way in ("strict", "assisted"):
    D = {d["id"]: d for d in json.loads(getattr(a, way).read_text())["detail"]}
    final = {i: H[way].get(i, [d["verdict"]])[0] for i, d in D.items() if Q[i]["answerable"]}
    right[way] = {i: v == "correct" for i, v in final.items()}
    auto = [D[i]["verdict"] == "correct" for i in final]
    ok = [right[way][i] for i in final]
    plain = [i for i in final if Q[i]["category"] != "ambiguous"]
    no = [i for i in D if not Q[i]["answerable"]]
    print(f"== {way}")
    print("automatic:", wilson(sum(auto), len(auto)), "| after reading:", wilson(sum(ok), len(ok)))
    print("without ambiguous:", wilson(sum(right[way][i] for i in plain), len(plain)), "| lenient, with 'names both, right one clear':", wilson(sum(v in ("correct", "lenient") for v in final.values()), len(final)))
    print("refused although answerable:", wilson(sum(v == "false_refusal" for v in final.values()), len(final)))
    print("states something wrong:", wilson(len(H["concretely_wrong"][way]), len(final)))
    print("unanswerable handled well:", wilson(len(no) - len(H["unanswerable_not_ok"][way]), len(no)))
    up = [i for i in final if final[i] == "correct" != D[i]["verdict"]]
    down = [i for i in final if final[i] != "correct" == D[i]["verdict"]]
    print("changed by reading: to correct", len(up), up, "| from correct", len(down), down)
    print(dict(Counter(final.values())))
    print("by category:", {c: f"{sum(right[way][i] for i in final if Q[i]['category'] == c)}/{sum(Q[i]['category'] == c for i in final)}" for c in dict.fromkeys(q["category"] for q in Q.values() if q["answerable"])})
s_only = sum(right["strict"][i] and not right["assisted"][i] for i in right["strict"])
a_only = sum(right["assisted"][i] and not right["strict"][i] for i in right["strict"])
n, k = s_only + a_only, min(s_only, a_only)
print(f"only strict right {s_only}, only assisted right {a_only}, sign test p = {min(1, 2 * sum(math.comb(n, j) for j in range(k + 1)) / 2 ** n):.2g}")
