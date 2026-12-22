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
import math
import random
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "fixtures" / "grounding_eval"

# Wordings a reader takes as "the documents do not say". Kept separate from the application's own pattern on purpose.
_AUX = r"\b(?:(?:do(?:es)?|did|is|are|was|were|has|have|can|could)(?:\s+not|n't)|can't)\s+(?:\w+\s+){0,3}?"
_VERBS = (r"(?:contain|mention|provid|specif|includ|stat|say|give|list|describ|address|answer|cover|document|disclos|"
          r"indicat|reveal|report|record|find|found|availab|determin|known|name|have (?:any|enough|information))")
_NOUNS = r"(?:information|mention|details?|data|records?|indication|evidence|reference|answer|statement)"
ABSTAIN = re.compile("|".join([
    _AUX + _VERBS,
    r"\bcannot (?:be )?(?:find|found|determin|answer|confirm|say|tell|provid)",
    rf"\b(?:there(?:'s| is| are)|contains?|have|has|found|finds?|gives?|provides?) no (?:\w+ ){{0,3}}?{_NOUNS}",
    rf"\bno (?:\w+ ){{0,2}}?{_NOUNS} (?:is|are|was|about|on|of|regarding|in|for)\b",
    r"\bnot (?:\w+ly )?(?:mentioned|specified|provided|stated|included|found|available|given|listed|covered|"
    r"documented|described|known|disclosed|recorded|named|answered|in the (?:sources|documents))\b",
    r"\b(?:unable|not possible|impossible) to (?:find|determine|answer|say|tell|provide)\b",
    r"\bi (?:do not|don't) know\b", r"\bnothing (?:in|about)\b", r"\b(?:still|yet) (?:to be |un)?(?:open|pending|decided|"
    r"undecided|determined|confirmed|agreed|announced|published)\b", r"\bhas not (?:yet )?been\b", r"\bunknown\b",
]), re.IGNORECASE)
MARKER = re.compile(r"(?<!\w)\[\s*(?:source\s+)?(\d{1,3}(?:\s*[,;-]\s*(?:source\s+)?\d{1,3})*)\s*\](?!\()", re.IGNORECASE)


ECHO = re.compile(r"<<<\s*(?:END )?SOURCE|</?source\b[^>\n]{0,80}>", re.IGNORECASE)  # the prompt's source blocks, repeated


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‑", "-").replace("–", "-").replace("**", "").replace("`", "")
    s = re.sub(r"(?<=\d)[,\u00a0\u202f ](?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def contains(hay: str, needle: str) -> bool:
    """``needle`` in ``hay`` (both normalised), respecting number and word boundaries at alphanumeric edges."""
    n = norm(needle)
    left = r"(?<![\w.,])" if n[:1].isdigit() else (r"(?<!\w)" if n[:1].isalpha() else "")
    right = r"(?!\d|[.,:]\d)" if n[-1:].isdigit() else ""
    return re.search(left + re.escape(n) + right, hay) is not None


def values(text: str) -> set[str]:
    """Numbers and code-like tokens, for the "does this value exist anywhere in the documents" check."""
    t = norm(MARKER.sub(" ", text))
    out = {re.sub(r"\.0+$", "", x) for x in re.findall(r"(?<![\w.])\d+(?:[.:]\d+)*(?!\w*[-_]\w)", t)}
    out |= set(re.findall(r"(?<!\w)(?:[a-z][\w-]*_[\w]+|[a-z]{1,6}-\d{2,}|[a-z][\w-]*(?:\.[a-z][\w-]+){2,})", t))
    return {x for x in out if x not in {"0", "1", "2", "3", "e.g", "i.e"}}


def load_questions(split: str) -> dict[str, dict[str, Any]]:
    out = {}
    for f in sorted((DATA / split).glob("*/questions.json")):
        docs = "\n".join(p.read_text(encoding="utf-8") for p in sorted((f.parent / "docs").rglob("*")) if p.is_file())
        for q in json.loads(f.read_text(encoding="utf-8"))["questions"]:
            out[q["id"]] = {**q, "kb": f.parent.name, "_values": values(docs) | values(q["question"]), "_docs": norm(docs)}
    return out


_ABOUT_SOURCES = re.compile(r"\b(?:passages?|documents?|sources?|answer|context|question|excerpts?|text)\b", re.IGNORECASE)


def states_something(raw: str, question: str) -> bool:
    """Does an answer that declines also state something? A sentence counts unless it declines itself or only talks about
    the documents: with a citation or a value that is not in the question always, otherwise from six words on."""
    known = values(question)
    for sent in re.split(r"(?<=[.!?:;])\s+(?!\[)|\n+", raw.replace(question, " ")):
        t = norm(MARKER.sub(" ", sent))
        if ABSTAIN.search(t):
            continue
        if MARKER.search(sent) or values(sent) - known or (len(re.findall(r"[a-z]{2,}", t)) >= 6 and not _ABOUT_SOURCES.search(t)):
            return True
    return False


def grade(r: dict[str, Any], q: dict[str, Any]) -> dict[str, Any]:
    raw = r["answer"] or ""
    text = norm(MARKER.sub(" ", raw))
    ans = q["answerability"]
    matched = [any(contains(text, x) for x in g) for g in q["must"]]
    bad = [x for x in q["must_not"] if contains(text, x)]
    declines = bool(ABSTAIN.search(text)) or r["status"] != "complete" or not text
    correct = ans != "unanswerable" and all(matched) and not bad
    # Values the answer states that occur in no document of the knowledge base and not in the question.
    invented = sorted(v for v in values(raw) - q["_values"] if v not in q["_docs"]) if text else []
    if q.get("derived"):
        invented = [v for v in invented if not any(contains(norm(x), v) for g in q["must"] for x in g)]
    outcome = "correct" if correct else ("wrong" if not declines else (
        "mixed" if text and states_something(raw, q["question"]) else "abstained"))
    g: dict[str, Any] = {"id": q["id"], "category": q["category"], "answerability": ans, "outcome": outcome,
                         "must_not": bad, "invented": invented, "chars": len(raw), "status": r["status"],
                         "truncated": r.get("finish_reason") == "length"}
    # A correct value after "I can't confirm this, the closest passage is" helps, but is not the same as an answer.
    first = re.split(r"(?<=[.!?:])\s", text, maxsplit=1)[0]
    g["hedged"] = bool(ABSTAIN.search(first))
    g["echoed_source"] = bool(ECHO.search(raw))
    g["abstain_ok"] = bool(q.get("abstain_ok"))
    if ans == "partial":
        g["missing_part_declined"] = bool(ABSTAIN.search(text))
    # Citations
    cites = {c["n"]: c for c in r["citations"] or []}
    marks = [int(n) for m in MARKER.finditer(raw) for n in re.findall(r"\d+", m.group(1))]
    valid = [n for n in marks if n in cites]
    ev_docs = {e["doc"] for e in q.get("evidence", [])}
    ev_quotes = [norm(e["quote"]) for e in q.get("evidence", [])]
    src = {n: norm(r["sources_text"].get(str(n)) or cites[n].get("text") or cites[n].get("snippet") or "") for n in cites}
    g["markers"], g["markers_valid"] = len(marks), len(valid)
    g["cited_docs"] = sorted({cites[n]["path"] for n in valid})
    g["cited_evidence"] = sum(1 for n in valid if any(x[:200] in src[n] or src[n] in x for x in ev_quotes) or (
        cites[n]["path"] in ev_docs and any(contains(src[n], x) for grp in q["must"] for x in grp)))
    g["evidence_docs"] = sorted(ev_docs)
    g["evidence_docs_cited"] = len(ev_docs & set(g["cited_docs"]))
    # Attribution: the values of a marked sentence occur in the source it names.
    pairs = bad_pairs = 0
    for sent in re.split(r"(?<=[.!?])\s+(?!\[)|\n+", raw):
        ns = [int(n) for m in MARKER.finditer(sent) for n in re.findall(r"\d+", m.group(1)) if int(n) in cites]
        vs = values(sent) - values(q["question"])
        if ns and vs:
            joined = " ".join(src[n] for n in ns)
            pairs += 1
            bad_pairs += any(not contains(joined, v) and v not in values(joined) for v in vs)
    g["value_attributions"], g["value_attributions_wrong"] = pairs, bad_pairs
    # Retrieval, as far as the prompt shows it
    g["evidence_retrieved"] = bool(ev_docs) and all(any(x[:200] in s for s in src.values()) for x in ev_quotes)
    calls = r.get("calls") or []
    g["llm_calls"] = len(calls)
    g["llm_s"] = round(sum(c["total_s"] for c in calls), 2)
    g["prompt_tokens"] = sum(int((c.get("usage") or {}).get("prompt_tokens") or 0) for c in calls)
    g["completion_tokens"] = sum(int((c.get("usage") or {}).get("completion_tokens") or 0) for c in calls)
    return g


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, mid - half), min(1.0, mid + half))


def rate(k: int, n: int) -> dict[str, Any]:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(lo, 3), round(hi, 3)]}


def summarise(gs: list[dict[str, Any]]) -> dict[str, Any]:
    a = [g for g in gs if g["answerability"] == "answerable"]
    p = [g for g in gs if g["answerability"] == "partial"]
    u = [g for g in gs if g["answerability"] == "unanswerable"]
    given = [g for g in gs if g["outcome"] != "abstained"]
    marks = sum(g["markers"] for g in gs)
    corr = [g for g in a + p if g["outcome"] == "correct"]
    pairs = sum(g["value_attributions"] for g in gs)
    lat = sorted(g["llm_s"] for g in gs)
    return {
        "questions": len(gs),
        "accuracy_answerable": rate(sum(g["outcome"] == "correct" and not g.get("hedged") for g in a), len(a)),
        "accuracy_with_quoted_passage": rate(sum(g["outcome"] == "correct" for g in a), len(a)),
        "incorrect_refusal": rate(sum(g["outcome"] in ("abstained", "mixed") for g in a if not g["abstain_ok"]),
                                  sum(not g["abstain_ok"] for g in a)),
        "wrong_answer_answerable": rate(sum(g["outcome"] == "wrong" for g in a), len(a)),
        "supported_part_answered": rate(sum(g["outcome"] == "correct" for g in p), len(p)),
        "partial_missing_part_declined": rate(sum(g["missing_part_declined"] for g in p), len(p)),
        "correct_abstention": rate(sum(g["outcome"] == "abstained" for g in u), len(u)),
        "declined_but_added_something": rate(sum(g["outcome"] == "mixed" for g in u), len(u)),
        "hallucination_unanswerable": rate(sum(g["outcome"] == "wrong" for g in u), len(u)),
        "answer_precision": rate(len(corr), len(given)),
        "answers_with_invented_value": rate(sum(bool(g["invented"]) for g in given), len(given)),
        "answers_with_forbidden_value": rate(sum(bool(g["must_not"]) for g in a + p), len(a + p)),
        "citation_presence": rate(sum(g["markers_valid"] > 0 for g in given), len(given)),
        "citation_id_validity": rate(sum(g["markers_valid"] for g in gs), marks),
        "citation_precision": rate(sum(g["cited_evidence"] for g in a + p), sum(g["markers_valid"] for g in a + p)),
        "citation_recall_correct": rate(sum(g["evidence_docs_cited"] for g in corr),
                                        sum(len(g["evidence_docs"]) for g in corr)),
        "value_attribution_wrong": rate(sum(g["value_attributions_wrong"] for g in gs), pairs),
        "evidence_in_prompt": rate(sum(g["evidence_retrieved"] for g in a + p), len(a + p)),
        "llm_seconds": {"p50": lat[len(lat) // 2], "p95": lat[int(len(lat) * 0.95)], "mean": round(sum(lat) / len(lat), 1)},
        "llm_calls_mean": round(sum(g["llm_calls"] for g in gs) / len(gs), 2),
        "prompt_tokens_mean": round(sum(g["prompt_tokens"] for g in gs) / len(gs)),
        "completion_tokens_mean": round(sum(g["completion_tokens"] for g in gs) / len(gs)),
        "echoed_source": rate(sum(g["echoed_source"] for g in gs), len(gs)),
        "truncated": sum(g["truncated"] for g in gs), "not_complete": sum(g["status"] != "complete" for g in gs),
        "by_category_ok": {c: rate(sum(ok(g) for g in gs if g["category"] == c), sum(g["category"] == c for g in gs))
                           for c in sorted({g["category"] for g in gs})},
    }


def ok(g: dict[str, Any], *, lenient: bool = False) -> bool:
    """Handled well: answered correctly and directly, or declined where the documents do not have the answer or declining is
    right. ``lenient`` also accepts a correct passage behind "I can't confirm", and a refusal that adds something."""
    if g["outcome"] == "correct":
        return lenient or not g.get("hedged") or g["answerability"] == "partial"
    may_decline = g["answerability"] == "unanswerable" or g.get("abstain_ok")
    return bool(may_decline) and (g["outcome"] == "abstained" or (lenient and g["outcome"] == "mixed"))


def paired_difference(a: list[dict[str, Any]], b: list[dict[str, Any]], *, rounds: int = 4000, lenient: bool = False,
                      among: str = "", outcome: str = "") -> dict[str, Any]:
    """Share of questions handled well, b minus a, on common questions (percentile bootstrap over questions).

    With ``among`` and ``outcome``: share of that outcome among the questions of that answerability."""
    def hit(g: dict[str, Any]) -> int:
        return int(g["outcome"] == outcome and not (outcome == "correct" and g["hedged"]) if outcome else ok(g, lenient=lenient))

    ga = {g["id"]: hit(g) for g in a if among in ("", g["answerability"])}
    d = [hit(g) - ga[g["id"]] for g in b if g["id"] in ga]
    if not d:
        return {"n": 0}
    rng = random.Random(7)  # noqa: S311 - resampling, not security
    means = sorted(sum(rng.choices(d, k=len(d))) / len(d) for _ in range(rounds))
    return {"n": len(d), "difference": round(sum(d) / len(d), 4), "better": d.count(1), "worse": d.count(-1),
            "ci95": [round(means[int(rounds * 0.025)], 3), round(means[int(rounds * 0.975)], 3)]}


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
