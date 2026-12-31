"""From graded answers to numbers. Every number comes with what it was counted from; a number of nothing is ``None``, never zero.

* ``recall_at_k``     share of the documents with the evidence that are among the first k different documents of the search (mean over the questions)
* ``precision_at_k``  share of the first k different documents that contain evidence. Most questions have one such document, so 1/k is the best value for them
* ``mrr``             1 / rank of the first document with evidence, 0 if it was not found (mean over the questions)
* ``handled_well``    answered correctly, or declined where the documents do not have the answer
* ``citation_accuracy``     share of the markers whose passage contains the evidence
* ``unsupported_claims``    share of the answers that state a value which is in no document, or that answer a question the documents do not answer
* ``correct_refusal`` / ``false_refusal``  declined among the unanswerable questions / among those that have an answer
* ``consistency``     share of the repeated questions with the same grade every time. The same text is counted apart

All of it is counted by rules (``grading``). The intervals are Wilson intervals at 95 %; repeated questions are not independent, so with repetitions they are too narrow.
Two runs are compared question by question: a repeated question counts once, with the share of its answers that were handled well.
"""

from __future__ import annotations

from math import comb
from typing import Any

from .grading import ok, rate

KS = (1, 3, 5)


def ranking(found: list[str], expected: list[str]) -> dict[str, Any] | None:
    """``found``: the different documents in the order of the search."""
    want = set(expected)
    if not want:
        return None
    first = next((i + 1 for i, p in enumerate(found) if p in want), 0)
    return {"rank": first, "mrr": 1 / first if first else 0.0, **{f"recall_at_{k}": len(want & set(found[:k])) / len(want) for k in KS},
            **{f"precision_at_{k}": len(want & set(found[:k])) / len(found[:k]) if found else 0.0 for k in KS}}


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def middle(values: list[float], q: float = 0.5) -> float | None:
    s = sorted(values)
    return round(s[min(len(s) - 1, int(len(s) * q))], 1) if s else None


def handled(item: dict[str, Any]) -> bool:
    """As a person judged it, otherwise as the rules did."""
    if item.get("human_outcome"):
        return bool(item["human_outcome"] == "right")
    g = item["result"].get("grade") or {}
    return bool(g.get("passed")) if "passed" in g else ok(g)


def summary(items: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    """``items``: ``{case_id, repetition, category, difficulty, status, outcome, human_outcome, result}``"""
    done = [i for i in items if i["status"] == "done"]
    out: dict[str, Any] = {"cases": len({i["case_id"] for i in items}), "answers": len(done),
                           **{k: sum(i["status"] == k for i in items) for k in ("pending", "error", "uncertain")}}
    graded = [i for i in done if (i["result"].get("grade") or {}).get("passed", True) is not None]
    out["handled_well"] = rate(sum(map(handled, graded)), len(graded))
    if kind == "coding":
        out["not_run"] = len(done) - len(graded)
        out["no_code"] = sum(i["outcome"] == "no_code" for i in done)
    else:
        gs = [i["result"]["grade"] for i in done]
        a, u = [g for g in gs if g["answerability"] == "answerable"], [g for g in gs if g["answerability"] == "unanswerable"]
        given = [g for g in gs if g["outcome"] != "abstained"]
        strict = [g for g in a if not g["abstain_ok"]]
        out |= {"accuracy": rate(sum(g["outcome"] == "correct" and not g["hedged"] for g in a), len(a)),
                "false_refusal": rate(sum(g["outcome"] in ("abstained", "mixed") for g in strict), len(strict))}
        if kind == "documents":
            marks, about = sum(g["markers"] for g in gs), [g for g in gs if g["answerability"] != "unanswerable"]
            pairs = sum(g["value_attributions"] for g in gs)
            out |= {"correct_refusal": rate(sum(g["outcome"] == "abstained" for g in u), len(u)),
                    "unsupported_claims": rate(sum(bool(g["invented"]) or (g["answerability"] == "unanswerable" and g["outcome"] in ("wrong", "mixed")) for g in given), len(given)),
                    "citation_validity": rate(sum(g["markers_valid"] for g in gs), marks),
                    "citation_accuracy": rate(sum(g["cited_evidence"] for g in about), sum(g["markers_valid"] for g in about)),
                    "attribution_right": rate(pairs - sum(g["value_attributions_wrong"] for g in gs), pairs)}
            firsts = [i["result"]["ranking"] for i in done if i["repetition"] == 1 and i["result"].get("ranking")]
            again = [i["result"]["reranked"] for i in done if "reranked" in i["result"]]
            blind = sum(bool(i["result"].get("without_vectors")) for i in done)
            out["retrieval"] = ({"reranked": sum(again), "asked_to_rerank": len(again)} if again else {}) | ({"without_vectors": blind} if blind else {}) | {"questions": len(firsts), **{k: mean([r[k] for r in firsts]) for k in ("mrr", *(f"{w}_at_{k}" for w in ("recall", "precision") for k in KS))}}
    out["by_category"] = _by(graded, "category")
    out["by_difficulty"] = _by(graded, "difficulty")
    out["performance"] = performance(done)
    out["consistency"] = consistency(graded)
    judged = [i for i in done if i.get("human_outcome")]
    by_rules = [{**i, "human_outcome": ""} for i in judged]
    out["human"] = {"judged": len(judged), "changed": sum(handled(a) != handled(b) for a, b in zip(judged, by_rules, strict=True))}
    return out


def _by(items: list[dict[str, Any]], key: str) -> dict[str, Any]:
    names = sorted({i[key] for i in items})
    return {n: {"k": sum(handled(i) for i in items if i[key] == n), "n": sum(i[key] == n for i in items)} for n in names}


def performance(done: list[dict[str, Any]]) -> dict[str, Any]:
    """Measured from this application: the time in the queue of the provider counts. Answers of the application itself (nothing found) are left out."""
    asked = [i["result"] for i in done if i["result"].get("requests")]
    speeds = [r["completion_tokens"] / ((r["ms"] - (r["first_token_ms"] or 0)) / 1000) for r in asked
              if r.get("completion_tokens") and r.get("first_token_ms") is not None and r["ms"] - r["first_token_ms"] > 50]
    known = [r for r in asked if r.get("prompt_tokens") is not None]
    return {"requests": sum(r["requests"] for r in asked), "prompt_tokens": sum(r["prompt_tokens"] or 0 for r in known), "completion_tokens": sum(r["completion_tokens"] or 0 for r in known),
            "without_token_count": len(asked) - len(known), "first_token_ms": {"p50": middle([r["first_token_ms"] for r in asked if r.get("first_token_ms") is not None]),
                                                                          "p95": middle([r["first_token_ms"] for r in asked if r.get("first_token_ms") is not None], 0.95)},
            "ms": {"p50": middle([r["ms"] for r in asked]), "p95": middle([r["ms"] for r in asked], 0.95)}, "tokens_per_second": middle(speeds)}


def consistency(done: list[dict[str, Any]]) -> dict[str, Any] | None:
    cases: dict[str, list[dict[str, Any]]] = {}
    for i in done:
        cases.setdefault(i["case_id"], []).append(i)
    several = [v for v in cases.values() if len(v) > 1]
    if not several:
        return None
    return {"same_grade": rate(sum(len({i["outcome"] for i in v}) == 1 for v in several), len(several)),
            "same_text": rate(sum(len({i["result"].get("answer") for i in v}) == 1 for v in several), len(several))}


# -- two runs beside each other --------------------------------------------------------------------------------------------------------------------
NUMBERS = {"handled_well": 1, "accuracy": 1, "false_refusal": -1, "correct_refusal": 1, "unsupported_claims": -1, "citation_validity": 1, "citation_accuracy": 1, "attribution_right": 1}


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """What is different in ``b``, the newer or changed one. Both are reports as the application writes them. The numbers are counted from the questions that both
    have answered; ``missing`` are those that only the first one has. Whoever leaves out the hard questions must not look better."""
    if a["kind"] != b["kind"]:
        return {"comparable": False, "notes": ["One of them tests the application, the other one measures a model. There is nothing to compare."], "kind": ""}
    if a["kind"] == "app":
        return _compare_app(a, b)
    notes = []
    same = a["dataset"]["sha256"] == b["dataset"]["sha256"]
    if not same:
        notes.append("They did not use the same questions and documents, so the numbers do not belong beside each other. Only cases with the same name are compared.")
    ea, eb = (x.get("environment") or {} for x in (a, b))
    if ea.get("grader") != eb.get("grader"):
        same = False
        notes.append(f"They were graded by different rules ({ea.get('grader')} and {eb.get('grader')}), so the numbers do not belong beside each other.")
    if a["evidence"] != b["evidence"]:
        notes.append(f"The first is {NAMES[a['evidence']]}, the second is {NAMES[b['evidence']]}.")
    if "simulated" in (a["evidence"], b["evidence"]):
        notes.append("A simulated provider takes part. Its numbers say nothing about the quality of any model.")
    settings = {k: [a["config"].get(k), b["config"].get(k)] for k in sorted((a["config"].keys() | b["config"].keys()) - NOT_SETTINGS) if a["config"].get(k) != b["config"].get(k)}
    settings |= {k: [ea.get(k), eb.get(k)] for k in ("version", "commit") if ea.get(k) != eb.get(k)}
    if any(ea.get(k) != eb.get(k) for k in ("machine", "processors", "memory_gb")):
        notes.append("They ran on different computers, so the times do not belong beside each other.")
    for name, s in (("first", a), ("second", b)):
        if (n := sum(i["status"] == "done" for i in s["items"])) < len(s["items"]):
            notes.append(f"The {name} run is not complete: {n} of {len(s['items'])} answers are there.")
    ga, gb = _cases(a), _cases(b)
    common, missing = [c for c in ga if c in gb], [c for c in ga if c not in gb]
    if not common:
        return {"comparable": False, "kind": "quality", "notes": [*notes, "There is no question that both have answered, so nothing can be compared."], "settings": settings, "cases": 0, "better": [], "worse": [],
                "missing": missing, "numbers": {}}
    if missing or len(gb) > len(common):
        notes.append(f"{len(common)} questions have a result in both runs. All numbers here are counted from these.")
    change = {"better": [c for c in common if gb[c] > ga[c]], "worse": [c for c in common if gb[c] < ga[c]]}
    out: dict[str, Any] = {"comparable": same, "kind": "quality", "notes": notes, "settings": settings, "cases": len(common), **change, "missing": missing, "numbers": {}}
    lost = [c for c in common if ga[c] == 1]
    out["regression_rate"] = rate(sum(gb[c] < 1 for c in lost), len(lost))  # of what was always right in the first run
    sa, sb = (summary([i for i in s["items"] if i["case_id"] in common], s["dataset"]["kind"]) for s in (a, b))
    for k, good in NUMBERS.items():
        x, y = sa.get(k) or {}, sb.get(k) or {}
        if x.get("rate") is not None and y.get("rate") is not None:
            d = round(y["rate"] - x["rate"], 4)
            out["numbers"][k] = {"a": x, "b": y, "difference": d, "good": None if not d else (d > 0) == (good > 0)}
    up, down = len(change["better"]), len(change["worse"])
    out["handled_well_difference"] = {"n": len(common), "difference": round(sum(gb[c] - ga[c] for c in common) / len(common), 4), "better": up, "worse": down, "p": (p := by_chance(up, down))}
    if up + down:
        notes.append(f"{up} of {len(common)} questions went better and {down} went worse. " + (
            f"That is within what chance alone can produce (exact sign test, p = {p:.2f})." if p > 0.05 else
            f"Chance alone rarely produces that (exact sign test, p = {p:.3f}). It holds for these questions, and says little about others."))
    return out


def by_chance(better: int, worse: int) -> float:
    """Exact sign test, two-sided: how often would changes without any direction be at least as one-sided as this?"""
    n, k = better + worse, max(better, worse)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k, n + 1)) / 2**n) if n else 1.0


NOT_SETTINGS = {"agreed", "outside", "provider_name"}
NAMES = {"simulated": "simulated", "local": "a real model on your own machines", "external": "a real model of an external provider", "app": "a test of the application"}


def _cases(report: dict[str, Any]) -> dict[str, float]:
    """How often each case was handled well, 0 to 1."""
    out: dict[str, list[bool]] = {}
    for i in report["items"]:
        if i["status"] == "done" and (i["result"].get("grade") or {}).get("passed", True) is not None:
            out.setdefault(i["case_id"], []).append(handled(i))
    return {k: sum(v) / len(v) for k, v in out.items()}


def _compare_app(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    one, two = ({i["case_id"]: i for i in r["items"] if i["repetition"] == 1 and i["status"] == "done"} for r in (a, b))
    common, missing = [c for c in one if c in two], [c for c in one if c not in two]
    other = [c for c in common if one[c]["result"].get("fingerprint") != two[c]["result"].get("fingerprint")]
    return {"comparable": bool(common), "kind": "app", "cases": len(common), "better": [c for c in common if one[c]["outcome"] != "passed" and two[c]["outcome"] == "passed"],
            "worse": [c for c in common if one[c]["outcome"] == "passed" and two[c]["outcome"] != "passed"], "observed_differently": other, "missing": missing,
            "only_in_one": sorted(one.keys() ^ two.keys()), "settings": {}, "numbers": {},
            "notes": ["Both runs observed exactly the same."] if common and not other and one.keys() == two.keys() else [] if common else ["There is no situation that both have run, so nothing can be compared."]}
