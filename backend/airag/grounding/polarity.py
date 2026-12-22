"""Does a sentence say the opposite of the passage whose words it uses? "Dogs are allowed" / "Dogs are not allowed",
"over 16" / "under 16", "rose" / "fell". Compared clause by clause, each with the clause of the passage that shares most
of its words, so that a "not" elsewhere in the passage does not matter.
"""

from __future__ import annotations

import re

from .text import NEGATION, clauses, terms

_UP = (r"over|above|exceed\w*|at least|more than|minimum|min|older than|no less than|not less than|no fewer than|or more|or older|"
       r"or above|onwards")
_DOWN = (r"under|below|at most|less than|fewer than|maximum|max|up to|no more than|not more than|younger than|within|or less|"
         r"or fewer|or younger|limited to|no later than|not later than|no longer than")
_BOUND = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b", re.IGNORECASE)
_FLIPPED = re.compile(rf"\b(?:not|never|cannot|\w+n[’']t|no)\s+(?:\w+\s+){{0,3}}?(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b", re.IGNORECASE)
_BY_ITSELF = re.compile(r"\bno (?:less|fewer|more|later|longer) than\b|\bnot (?:less|more|later) than\b", re.IGNORECASE)
# Words that deny without a "not".
_DENIES = re.compile(r"\b(?:forbid\w*|forbidden|prohibit\w*|banned|refus\w+|exclud\w+|except|unable|impossible|unavailable|lacks?)\b",
                     re.IGNORECASE)
_NOT_ONLY = re.compile(r"\bnot only\b|^\W*(?:no|yes)\s*[,.;:!–-]\s*", re.IGNORECASE)
_OPPOSITES = [tuple(re.compile(rf"\b(?:{x})\b", re.IGNORECASE) for x in pair) for pair in (
    (r"before|prior to", r"after|following"),
    (r"r[io]se[sn]?|rising|increas\w+|gr[eo]w\w*|went up|higher|heavier|longer|larger",
     r"f[ae]ll(?:s|en|ing)?|decreas\w+|dropp?\w*|shr[iau]nk\w*|declin\w+|went down|lower|lighter|shorter|smaller"),
    (r"first|earliest", r"last|latest"),
    (r"opens?|opened|opening", r"clos(?:es?|ed|ing)"),
    (r"arriv\w+", r"depart\w*|leaves?"),
)]


def _bound(text: str) -> tuple[str, str]:
    """("up", word) for a lower limit ("at least 5"), ("down", word) for an upper one; ("", "") for none or both."""
    found: dict[str, str] = {}
    rest = text
    for m in _BY_ITSELF.finditer(text):
        found["up" if re.search("less|fewer", m.group(0), re.IGNORECASE) else "down"] = m.group(0)
    rest = _BY_ITSELF.sub(" ", rest)
    for m in _FLIPPED.finditer(rest):
        found["down" if m.group("up") else "up"] = m.group(0)
    for m in _BOUND.finditer(_FLIPPED.sub(" ", rest)):
        found["up" if m.group("up") else "down"] = m.group(0)
    return next(iter(found.items())) if len(found) == 1 else ("", "")


def _denied(text: str) -> bool:
    t = _FLIPPED.sub(" ", _BY_ITSELF.sub(" ", _NOT_ONLY.sub(" ", text)))
    return (len(NEGATION.findall(t)) + len(_DENIES.findall(t))) % 2 == 1


def contradiction(claim: str, source: str) -> str:
    """Why ``claim`` seems to say the opposite of ``source``, or an empty string."""
    parts = [(terms(source[a:b]), source[a:b]) for a, b in clauses(source)]
    for a, b in clauses(claim):
        said = claim[a:b]
        t = terms(said)
        top = max((len(t & u) for u, _ in parts), default=0)
        if not top:
            continue
        best = [x for u, x in parts if len(t & u) == top]
        known = frozenset().union(*(u for u, _ in parts if len(t & u) == top))
        # "covers the hull but not the batteries": the clause about the batteries counts, too.
        if 2 * top >= len(t) and all(_denied(x) != _denied(said) for u, x in parts if len(t & u) == top or (t & u) - known):
            return "the sentence is negated, the passage is not" if _denied(said) else "the passage is negated, the sentence is not"
        side, word = _bound(said)
        others = [_bound(x)[0] for x in best]
        if side and all(o and o != side for o in others):
            return f"“{word}” is not what the passage says"
        for pair in _OPPOSITES:
            for mine, other in (pair, pair[::-1]):
                m = mine.search(said)
                if m and not other.search(said) and all(other.search(x) and not mine.search(x) for x in best):
                    return f"“{m.group(0)}” is not what the passage says"
    return ""
