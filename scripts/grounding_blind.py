#!/usr/bin/env python3
"""Check the automatic grader against a reader who does not know which system wrote an answer.

    python scripts/grounding_blind.py sample --split heldout --n 30 --out sheet.jsonl --key key.json rc3.jsonl rc4.jsonl
    python scripts/grounding_blind.py compare --split heldout --key key.json --grades grades.jsonl rc3.jsonl rc4.jsonl

``sample`` takes the same ``n`` questions from every file (spread over answerability), shuffles the answers and writes them
with the question, the kind of question and the passages that hold the answer. The reader writes one line per item:
``{"item": 7, "grade": "correct|wrong|declined|mixed", "unsupported": 0}``. ``compare`` prints how often reader and rules
agree and the rates by reader. Only counts are printed, never texts.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grounding_grade import grade, load_questions, ok, rate

RULE = {"correct": "correct", "abstained": "declined", "wrong": "wrong", "mixed": "mixed"}


def load(files: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
    return {Path(f).stem: {r["id"]: r for r in map(json.loads, filter(None, Path(f).read_text(encoding="utf-8").split("\n")))}
            for f in files}


def sample(a: argparse.Namespace) -> None:
    qs, runs, rng = load_questions(a.split), load(a.files), random.Random(a.seed)  # noqa: S311 - a sample, no secret
    common = sorted(set.intersection(*(set(r) for r in runs.values())))
    picked: list[str] = []
    kinds = {k: [i for i in common if qs[i]["answerability"] == k] for k in ("answerable", "partial", "unanswerable")}
    for ids in kinds.values():
        rng.shuffle(ids)
        picked += ids[:max(1, round(a.n * len(ids) / len(common)))]
    items = [(run, i) for run in runs for i in picked]
    rng.shuffle(items)
    key, lines = {}, []
    for n, (run, i) in enumerate(items, 1):
        key[str(n)] = [run, i]
        q = qs[i]
        lines.append(json.dumps({"item": n, "question": q["question"], "answerability": q["answerability"],
                                 "declining_is_fine": bool(q.get("abstain_ok")), "evidence": q.get("evidence", []),
                                 "expected_contains": q["must"], "known_wrong_values": q["must_not"],
                                 "documents": f"tests/fixtures/grounding_eval/{a.split}/{q['kb']}/docs",
                                 "answer": runs[run][i]["answer"]}, ensure_ascii=False))
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(a.key).write_text(json.dumps(key), encoding="utf-8")
    print(f"{len(items)} answers to {len(picked)} questions")


def compare(a: argparse.Namespace) -> None:
    qs, runs = load_questions(a.split), load(a.files)
    key = json.loads(Path(a.key).read_text())
    by_reader = {str(g["item"]): g for g in map(json.loads, filter(None, Path(a.grades).read_text().split("\n")))}
    if missing := set(key) - set(by_reader):
        raise SystemExit(f"{len(missing)} items have no grade")
    out: dict[str, Any] = {"table_rules_to_reader": {}, "systems": {}}
    same = 0
    for run in runs:
        rows = [(grade(runs[r][i], qs[i]), by_reader[n]) for n, (r, i) in key.items() if r == run]
        for g, h in rows:
            pair = f"{RULE[g['outcome']]} -> {h['grade']}"
            out["table_rules_to_reader"][pair] = out["table_rules_to_reader"].get(pair, 0) + 1
            same += RULE[g["outcome"]] == h["grade"]
        ans = [(g, h) for g, h in rows if g["answerability"] == "answerable"]
        un = [(g, h) for g, h in rows if g["answerability"] == "unanswerable"]
        well = [(g, {**g, "outcome": next(k for k, v in RULE.items() if v == h["grade"]), "hedged": False}) for g, h in rows]
        out["systems"][run] = {
            "correct (answerable), reader": rate(sum(h["grade"] == "correct" for _, h in ans), len(ans)),
            "correct (answerable), rules": rate(sum(g["outcome"] == "correct" for g, _ in ans), len(ans)),
            "declined (unanswerable), reader": rate(sum(h["grade"] == "declined" for _, h in un), len(un)),
            "declined (unanswerable), rules": rate(sum(g["outcome"] == "abstained" for g, _ in un), len(un)),
            "handled well, reader": rate(sum(ok(x) for _, x in well), len(well)),
            "handled well, rules": rate(sum(ok(g) for g, _ in rows), len(rows)),
            "answers with an unsupported statement, reader": rate(sum(bool(h.get("unsupported")) for _, h in rows), len(rows)),
        }
    out["agreement"] = rate(same, len(key))
    print(json.dumps(out, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["sample", "compare"])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--split", choices=["dev", "dev2", "heldout"], required=True)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--out", default="")
    ap.add_argument("--key", required=True)
    ap.add_argument("--grades", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    (sample if a.action == "sample" else compare)(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
