"""Do two current documents answer a question with different values?

Deliberately narrow: both passages must be about what is asked, carry its names and codes, have the kind of value asked
for, and give different numbers for the same thing ("port 8417" / "port = 8471", "within 6 weeks" / "up to 30 days"). It
misses conflicts that are not expressed in numbers or use other words. What it reports is quoted, so the reader can judge.
"""

from __future__ import annotations

import re
from typing import Any

from .evidence import Passage, Source
from .relevance import Relevance, has_kind
from .text import STOP, identifiers, names, numbers, stem, terms

# Share of the question (see ``relevance``) that the better and the other passage must cover. Development split.
COVER_FIRST, COVER_SECOND = 0.55, 0.4
_ORDINAL = re.compile(r"^\s*\d{1,3}[.)]\s+")
_VALUE = re.compile(r"(?<![\w.])\d[\d,.:]*\d|(?<![\w.])\d")
_LIMIT = re.compile(r"\b(?:above|over|below|under|more than|less than|from|at least|exceeding)\s+"
                    r"([€$£]?\s?\d[\d,.]*\d|[€$£]?\s?\d)", re.IGNORECASE)
_NUMBERED = re.compile(r"\b([A-Z][a-z]{2,})\s+(\d{1,4})\b(?!\s*[%°:.,]?\d)")
_SETTING = re.compile(r"\s*(?:-\s+|export\s+|const\s+|final\s+|static\s+|let\s+|var\s+|#\s*)*[\"']?[\w.\-\[\]\"' ]{1,80}(?::[^=\n]{1,40})?\s*[:=]\s*[\"']?[-+]?[$€£]?\d")
_YEAR = re.compile(r"(?:19|20)\d\d")
# Lengths of time are compared in minutes; months and years have no fixed length and keep their names.
_MINUTES = {"second": 1 / 60, "sec": 1 / 60, "s": 1 / 60, "minute": 1, "min": 1, "hour": 60, "h": 60, "day": 1440,
            "week": 10080}


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"%|[A-Za-zµ°€£$]+", text.replace("_", " "))]


def values(text: str) -> list[tuple[str, frozenset[str]]]:
    """Every number with what it counts: ``max_attempts = 14`` -> ``("14", {"max", "attempt"})``. Lengths of time are
    ``duration`` in minutes, times of day are ``clock``. Years and the numbers of a list are left out."""
    text = _ORDINAL.sub("", text)
    out: list[tuple[str, frozenset[str]]] = []
    for m in _VALUE.finditer(text):
        n = next(iter(numbers(m.group(0))), None)
        if n is None or _YEAR.fullmatch(m.group(0)):
            continue
        after = _words(re.split(r"[.,;:()|\n]", text[m.end():], maxsplit=1)[0][:40])[:2]
        before = _words(re.split(r"[.,;()|\n]", text[:m.start()])[-1][-40:])[-2:]
        unit = next((w.removesuffix("s") if len(w) > 2 else w for w in (after[:1] + before[-1:])
                     if (w.removesuffix("s") if len(w) > 2 else w) in _MINUTES), None)
        if ":" in n:
            out.append((n, frozenset({"clock"})))
        elif unit:
            out.append((f"{float(n) * _MINUTES[unit]:g}", frozenset({"duration"})))
        else:
            out.append((n, frozenset(stem(w) for w in after + before if w not in STOP)))
    return out


def disagree(a: str, b: str, asked: frozenset[str]) -> bool:
    """Different numbers for the same thing, and none for it that both give. A limit that both give ("for amounts above
    500 euros") is not the value but the condition for it."""
    known = asked | (_limits(a) & _limits(b))
    pairs = [(x, y) for x, lx in values(a) for y, ly in values(b) if lx & ly and x not in known and y not in known]
    return bool(pairs) and all(x != y for x, y in pairs)


def _limits(text: str) -> frozenset[str]:
    return frozenset().union(*(numbers(m.group(1)) for m in _LIMIT.finditer(text)))


def _other_things(rel: Relevance, s1: Source, p1: Passage, s2: Source, p2: Passage) -> bool:
    """Two sentences built alike that differ in a word of the question speak of two things: "Reports are kept for 30 days"
    and "Backups are kept for 90 days"."""
    if len(p1.terms & p2.terms) < 0.5 * max(len(p1.terms), len(p2.terms)):
        return False
    for s, a, b in ((s2, p1, p2), (s1, p2, p1)):
        lacks = [w for w in rel.words if not rel.forms[w].isdisjoint(a.terms) and rel.forms[w].isdisjoint(b.near_terms | terms(s.about))]
        if lacks and b.terms - a.terms - rel.words:
            return True
    return False


def _calculates(s: Source, p: Passage) -> bool:
    """In a program, a line that works something out ("price * share / 100") gives no value that a document could contradict. A setting does."""
    return not s.is_prose and not p.cells and _SETTING.match(p.text) is None


def _numbered(question: str) -> dict[str, str]:
    """Things that a question tells apart by a number after a name: "East 1", "Pump 3". Not the first word, which is always large."""
    return {m.group(1).lower(): m.group(2) for m in _NUMBERED.finditer(question) if question[:m.start()].strip()}


def _another_one(asked: dict[str, str], text: str) -> bool:
    """The passage speaks of East 2 and not of East 1."""
    for name, n in asked.items():
        found = re.findall(rf"\b{re.escape(name)}\s+(\d{{1,4}})\b", text.lower())
        if found and n not in found:
            return True
    return False


def find_conflicts(question: str, sources: list[Source], *, earlier: str = "") -> list[dict[str, Any]]:
    """Pairs of *different documents* that disagree about the asked value, at most three."""
    rel = Relevance(question, sources, earlier=earlier)
    facts, numbered = names(question) | identifiers(question), _numbered(question)
    if len(rel.words) < 2:
        return []
    best: dict[str, tuple[float, Source, Passage]] = {}
    for s in sources:
        if s.outdated:
            continue
        about = terms(s.about)
        for p in s.passages:
            if not p.numbers or not (rel.words & p.terms) or _calculates(s, p):
                continue
            score = rel.cover(p.terms, p.near_terms | about)
            hay = f"{p.near}\n{s.about}".lower()
            if score < COVER_SECOND or any(f not in hay for f in facts) \
                    or not has_kind(question, p.text, f"{p.header}\n{s.about}") \
                    or _another_one(numbered, p.text):
                continue
            key = s.document_id or s.path
            if key not in best or score > best[key][0]:
                best[key] = (score, s, p)
    found = sorted(best.values(), key=lambda x: -x[0])
    asked = numbers(question)
    out: list[dict[str, Any]] = []
    for i, (score, s1, p1) in enumerate(found):
        if score < COVER_FIRST:
            break
        for _, s2, p2 in found[i + 1:]:
            if disagree(p1.text, p2.text, asked) and not _other_things(rel, s1, p1, s2, p2):
                out.append({"sources": [{"n": s.n, "values": sorted(p.numbers - asked), "quote": p.text.strip()[:300], "text": p.readable,
                                         "lines": s.lines(p)} for s, p in ((s1, p1), (s2, p2))]})
    return out[:3]
