#!/usr/bin/env python3
"""Grade raw results of ``grounding_run.py`` and summarise them.

    python scripts/grounding_grade.py --split dev raw-rc3.jsonl raw-rc4.jsonl [--json summary.json] [--show wrong]

Every rule here is mechanical and applied identically to every system: the grader reads the visible answer, its
citations and the dataset. It does not use the application's verification code or status fields, so RC3 (which has
neither) is measured with the same yardstick. Definitions, denominators and known weaknesses are in
``docs/rc4/EVALUATION_METHODOLOGY.md``. Per question the outcome is one of

* ``correct``    every ``must`` group is matched and no ``must_not`` string occurs;
* ``abstained``  not correct, and the answer says that the documents do not cover the question, and nothing else;
* ``mixed``      not correct, it says so, but it also states something or shows a passage;
* ``wrong``      anything else (for an unanswerable question: an answer was invented).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from airag.evaluation.grading import (  # noqa: E402 - the rules are part of the application since RC9, and unchanged
    grade,
    norm,
    ok,
    paired_difference,
    rate,
    summarise,
    values,
    wilson,
)

__all__ = ["DATA", "grade", "load_questions", "norm", "ok", "rate", "wilson"]  # other scripts take them from here
DATA = ROOT / "tests" / "fixtures" / "grounding_eval"

def load_questions(split: str) -> dict[str, dict[str, Any]]:
    out = {}
    for f in sorted((DATA / split).glob("*/questions.json")):
        docs = "\n".join(p.read_text(encoding="utf-8") for p in sorted((f.parent / "docs").rglob("*")) if p.is_file())
        for q in json.loads(f.read_text(encoding="utf-8"))["questions"]:
            out[q["id"]] = {**q, "kb": f.parent.name, "_values": values(docs) | values(q["question"]), "_docs": norm(docs)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--split", choices=["dev", "dev2", "heldout"], required=True)
    ap.add_argument("--json", default="")
    ap.add_argument("--export", default="", help="directory for one compact file per run: the answers and their grades")
    ap.add_argument("--common", action="store_true", help="restrict every file to the questions all files contain")
    ap.add_argument("--show", default="", help="print answers with this outcome (development split only)")
    a = ap.parse_args()
    if a.show and a.split != "dev":
        ap.error("individual held-out answers are not shown: they must not guide changes")
    qs = load_questions(a.split)
    runs = {}
    for f in a.files:
        rows = [json.loads(x) for x in Path(f).read_text(encoding="utf-8").splitlines() if x.strip()]
        runs[Path(f).stem] = {r["id"]: r for r in rows}
    ids = set.intersection(*(set(r) for r in runs.values())) if a.common else None
    graded = {k: [grade(r, qs[i]) for i, r in v.items() if ids is None or i in ids] for k, v in runs.items()}
    out = {k: summarise(v) for k, v in graded.items()}
    first = next(iter(graded))
    for k in list(graded)[1:]:
        out[k]["vs_" + first] = paired_difference(graded[first], graded[k])
        out[k]["vs_" + first + "_lenient"] = paired_difference(graded[first], graded[k], lenient=True)
        out[k]["vs_" + first + "_accuracy"] = paired_difference(graded[first], graded[k], among="answerable", outcome="correct")
        out[k]["vs_" + first + "_hallucination"] = paired_difference(graded[first], graded[k], among="unanswerable", outcome="wrong")
    keys = [k for k in out[first] if isinstance(out[first][k], dict) and "rate" in out[first][k]]
    print(f"{'metric':32}" + "".join(f"{k[-34:]:>36}" for k in out))
    for m in keys:
        print(f"{m:32}" + "".join(
            f"{(x := out[k][m])['k']:>8}/{x['n']:<5}{(x['rate'] or 0) * 100:6.1f}% [{x['ci95'][0] * 100:3.0f}-{x['ci95'][1] * 100:3.0f}]"
            for k in out))
    for m in ("llm_seconds", "llm_calls_mean", "prompt_tokens_mean", "completion_tokens_mean", "truncated", "not_complete"):
        print(f"{m:32}" + "".join(f"{str(out[k][m])[:34]:>36}" for k in out))
    print("ok by category " + json.dumps({c: [f"{out[k]['by_category_ok'].get(c, {}).get('k')}/{out[k]['by_category_ok'].get(c, {}).get('n')}"
                                              for k in out] for c in out[first]["by_category_ok"]}))
    for k in list(graded)[1:]:
        for part in ("", "_lenient", "_accuracy", "_hallucination"):
            print(f"{k} vs {first}{part}: {out[k]['vs_' + first + part]}")
    if a.show:
        for k, v in graded.items():
            for g in v:
                if g["outcome"] == a.show or a.show == "all":
                    q = qs[g["id"]]
                    print(f"\n[{k}] {g['id']} {g['category']}/{g['answerability']} -> {g['outcome']} inv={g['invented']} "
                          f"mn={g['must_not']} ev={g['evidence_retrieved']}\n  Q: {q['question']}\n  must: {q['must']}"
                          f"\n  A: {runs[k][g['id']]['answer'][:700]}")
    for k, v in graded.items() if a.export else ():  # what was shown and how it was graded, for others to check
        lines = [json.dumps({**{x: g[x] for x in ("id", "category", "answerability", "outcome", "hedged", "invented", "cited_docs")},
                             "application": [(runs[k][g["id"]].get("grounding") or {}).get(x) for x in ("outcome", "reason")],
                             "answer": runs[k][g["id"]]["answer"]}, ensure_ascii=False) for g in v]
        Path(a.export).mkdir(parents=True, exist_ok=True)
        (Path(a.export) / f"{k}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps({"split": a.split, "summary": out, "questions": graded}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
