"""Grading by rules: what an answer contains, which passages it names, and whether it declines. No model grades here.

The rules read the visible answer, its sources and the data set, not the application's own check, so that the check is measured too. Version 1 are
the ones of ``scripts/grounding_grade.py``, unchanged since RC4 (definitions and weaknesses: ``docs/rc4/EVALUATION_METHODOLOGY.md``), for the frozen sets and
results of RC4 to RC6. Version 2 looks for the facts of the sets of RC9 more exactly, see ``finds``. A rule can be wrong: it does not understand an answer that
says the right thing in other words. A person can correct every grade, and that is stored apart from it.
"""

from __future__ import annotations

import math
import random
import re
from functools import partial
from typing import Any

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


_SIGN = re.compile(r"€|\beur(?=\b|\d)")
_LEFT, _RIGHT = re.compile(r"(\d+(?:[.,]\d+)*)(\s*)$"), re.compile(r"(\s*)(\d+(?:[.,]\d+)*)")
_NO_AMOUNT = re.compile(r"(?:\b(?:19|20)\d\d|(?:\b(?:aged?)|\d ?-) ?\d+)$")  # "since 2024", "from age 15", "6-14"
_SINCE = re.compile(r"\b(?:from|to|until|over|under|above|below|up to) ?\d+$")  # "from 15": an age or an amount
_UNIT = re.compile(r"\s*\d++(?: ?%| ?x\b|\+|/\d|(?:\.\d+){2}| (?:days?|nights?|hours?|weeks?|months?|years?|minutes?|persons?|people|child(?:ren)?|adults?|times?)\b)")
_YEAR = re.compile(r"\s*(?:19|20)\d\d\b")
# "2 children", "6 to 14", "10%", "2. children"
_COUNTS = re.compile(r"\s*\d++(?:[.,]\d+)*+(?:[\w:)]| ?%|\. [a-z]| ?(?:-|to) ?\d|\s+(?!(?:per|for|each|and(?! (?:over|under|older|younger|up)\b)|or(?! (?:over|under|older|younger)\b)|an?|in|on|if|to|from|until|with|plus|extra|only|now|is|was)\b)[a-z])")
_WRAPPED = re.compile(r"(?<!\d)(?<!\d )(€|\bEUR)[ \t]*\n\s*(?=\d)", re.IGNORECASE)
_EURO = re.compile(r"\s*(?:€|\beur(?:os?)?\b)")
_DENIED = r"(?<!\bnot )(?<!n't )(?<!\bno )(?<!\bnever )"


def _euros(s: str) -> str:
    """Every amount of a line as "9 euro". Between two numbers ("9 € 2 children", "since 2024 € 9") the sign belongs to the one that it touches; else as at the
    other signs of the line; else what is an age is no amount, nor what counts something; else it belongs to the number behind it. A year is never an amount."""
    if not _SIGN.search(s):
        return _EURO.sub(" euro", s)
    signs = []
    for m in _SIGN.finditer(s):
        left, right = _LEFT.search(s, max(0, m.start() - 24), m.start()), _RIGHT.match(s, m.end())
        touches = (bool(left and not left[2]), bool(right and not right[1]))
        signs.append((m, right, "before" if left and (not right or touches == (True, False)) else "behind" if right and (not left or touches == (False, True)) else ""))
    usual = {where for _, _, where in signs if where}
    out, at = "", 0
    for m, right, where in signs:
        if not where and right:
            left = s[max(0, m.start() - 40):m.start()].rstrip()
            where = ("before" if _YEAR.match(s, m.end()) else "behind" if _NO_AMOUNT.search(left) else min(usual) if len(usual) == 1 else "before" if _UNIT.match(s, m.end())
                     else "behind" if _SINCE.search(left) else "before" if _COUNTS.match(s, m.end()) else "behind")
        end = right.end() if right and where == "behind" else m.end()
        out += s[at:m.start()] + (f"{right[2]} euro" if right and where == "behind" else " euro")
        at = end
    return _EURO.sub(" euro", out + s[at:])


def _read(text: str) -> str:
    """An answer as ``finds`` reads it: like ``norm``, but amounts of money line by line."""
    return " ".join(x for line in _WRAPPED.sub(r"\1 ", text).splitlines() if (x := _euros(norm(line))))


def finds(hay: str, needle: str, *, claimed: bool = False) -> bool:
    """Version 2 of ``contains``. A word is a whole word: ``no`` is not in "north". ``throw*`` is the beginning of a word, ``^no`` the beginning of
    the answer. 68 is also found as 68.00, and "9 euros" as €9 or 9 EUR. ``claimed``: not right behind a "not"."""
    begins, n = needle.startswith("^"), _euros(norm(needle.removeprefix("^")))
    stem, n = n.endswith("*"), n.rstrip("*")
    if n[:1] in ("{", "["):  # JSON: spaces between its parts mean nothing
        return re.sub(r"\s", "", n) in re.sub(r"\s", "", hay)
    parts = re.split(r"(\d+(?:[.,:]\d+)*)", n)
    body = "".join(re.escape(p) + (r"(?:[.,]0+)?" if p.isdigit() else "0*" if "." in p and ":" not in p else "") if i % 2 else re.sub(r"^(?:\\ )", r"\\s?", re.escape(p)) if i else re.escape(p) for i, p in enumerate(parts))
    left = r"^\W*" if begins else r"(?<![\w.,])" if n[:1].isdigit() else r"(?<!\w)" if n[:1].isalpha() else ""
    right = r"(?!\d|[.,:]\d)" if n[-1:].isdigit() else r"(?!\w)" if n[-1:].isalpha() and not stem else ""
    return re.search(left + (_DENIED if claimed and not begins else "") + body + right, _euros(hay)) is not None


def values(text: str) -> set[str]:
    """Numbers and code-like tokens, for the "does this value exist anywhere in the documents" check."""
    t = norm(MARKER.sub(" ", text))
    out = {re.sub(r"\.0+$", "", x) for x in re.findall(r"(?<![\w.])\d+(?:[.:]\d+)*(?!\w*[-_]\w)", t)}
    out |= set(re.findall(r"(?<!\w)(?:[a-z][\w-]*_[\w]+|[a-z]{1,6}-\d{2,}|[a-z][\w-]*(?:\.[a-z][\w-]+){2,})", t))
    return {x for x in out if x not in {"0", "1", "2", "3", "e.g", "i.e"}}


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


def grade(r: dict[str, Any], q: dict[str, Any], *, version: int = 1) -> dict[str, Any]:
    has = contains if version == 1 else finds
    claims = contains if version == 1 else partial(finds, claimed=True)
    raw = r["answer"] or ""
    text = norm(MARKER.sub(" ", raw)) if version == 1 else _read(MARKER.sub(" ", raw))
    ans = q["answerability"]
    matched = [any(claims(text, x) for x in g) for g in q["must"]]
    bad = [x for x in q["must_not"] if has(text, x)]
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
        cites[n]["path"] in ev_docs and any(has(src[n], x) for grp in q["must"] for x in grp)))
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
