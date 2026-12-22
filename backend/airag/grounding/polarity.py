"""Does a sentence say the opposite of the passage whose words it uses? "Dogs are allowed" / "Dogs are not allowed",
"over 16" / "under 16", "rose" / "fell". Compared clause by clause, each with the clause of the passage that shares most
of its words, so that a "not" elsewhere in the passage does not matter.

Two reversals cancel each other: "Files over 10 MB are rejected" and "Files up to 10 MB are accepted" agree.
"""

from __future__ import annotations

import re

from .binding import Slot, beaten, segments, tokens
from .quantities import quantities, same
from .text import ASKING, NEGATION, clauses, stem, terms

# Phrases with "no"/"not" that state a limit and deny nothing.
_LIMITS = re.compile(r"\b(?:no|not) (?:less|fewer|more|later|longer|older|younger|larger|smaller|higher|lower|earlier) than\b", re.IGNORECASE)
_EXCEED = re.compile(r"\b(?:not|never|cannot|\w+n[’']t|no)\s+(?:\w+\s+){0,2}?(?:exceed\w*|(?:be\s+)?(?:more|less|larger|older|longer) than|over|above|"
                     r"under|below)\b", re.IGNORECASE)
# Words that deny without a "not".
_DENIES = re.compile(r"\b(?:forbid\w*|forbidden|prohibit\w*|banned|refus\w+|reject\w*|declin\w+|exclud\w+|except|unable|impossible|"
                     r"un(?:available|supported|necessary)|lacks?|false|disabl\w*|inactiv\w*|optional\w*|voluntary|"
                     r"closed|non(?=-)|(?:is|are|was|were|be|to|set|switched|turned|stays?|remains?) off)\b|=\s*(?:no|off)\b", re.IGNORECASE)
_NOTHING_DENIED = re.compile(r"\bnot only\b|^\W*(?:no|yes)\s*[,.;:!–-]\s*|\bwithout (?:any )?(?:charge|cost|fees?|payment)\b"
                              r"|,\s*(?:and\s+)?not\s+(?:\w+\s+){0,2}?[€£$]?\d", re.IGNORECASE)
_UNTOLD = ASKING | terms("size limit level hour day week month year second minute euro")  # shared by unrelated clauses
_CELL = re.compile(r"(?P<yes>yes|true|on|✓|✔|✅|x)|(?P<no>no|none|false|off|never|not included|✗|✘|❌|[-–—])", re.IGNORECASE)
_EXCEPT = re.compile(r"\b(?:but not|except(?: for)?|excluding|apart from|other than)\s+([^.;,\n]{3,80})", re.IGNORECASE)
# "Do not cut it before it is cold" is "cut it after it is cold".
_NOT_BEFORE = re.compile(r"\b(?:not|never|cannot|\w+n[’']t)\b(?P<x>[^.;\n]{0,80}?)\b(?:before|until)\b(?!\s+(?:\w+\s+)?\d)", re.IGNORECASE)
# Before a number these are part of the limit, which is compared with the value.
_AT_NUMBER = re.compile(r"\b(?:before|prior to|after|following|since|until|till|by|from|(?:larger|longer|higher|smaller|shorter|lower|earlier|later)"
                        r" than)\s+(?=(?:[\w€£$]+\s+){0,2}?[€£$]?\d)", re.IGNORECASE)
_OPPOSITES = [tuple(re.compile(rf"\b(?:{x})\b", re.IGNORECASE) for x in pair) for pair in (
    (r"before|prior to", r"after|afterwards|following|since"),
    (r"r[io]se[sn]?|rising|increas\w+|gr[eo]w\w*|went up|(?:higher|heavier|longer|larger)(?! than)",
     r"f[ae]ll(?:s|en|ing)?|decreas\w+|dropp?\w*|shr[iau]nk\w*|went down|(?:lower|lighter|shorter|smaller)(?! than)"),
    (r"first|earliest", r"last|latest"),
    (r"add(?:s|ed|ing)?|introduc\w+", r"remov\w+|drop(?:s|ped)?|discontinu\w+|delet\w+"),
    (r"every|all|always|any", r"first|last|some|most|sometimes|often|usually|few"),
    (r"opens|opened|opening", r"closes|closing|close"),
    (r"arriv\w+", r"depart\w*|leaves?"),
)]
# Words of one topic; which way round they are is what this module checks.
_TOPICS = [frozenset(stem(w) for w in x.split()) for x in (
    "allow permit possible forbidden prohibit prohibited banned refuse reject rejected accept accepted decline able unable",
    "enable enabled disable disabled active activated deactivated inactive true false switched turned",
    "open opens opening opened closed close closes closing", "required require mandatory necessary optional voluntary need needed compulsory",
    "increase rise grow decrease fall drop shrink", "leave leaves depart departs departure", "include includes exclude excluded",
    "free charge fee gratis")]


def same_topic(word: str, known: frozenset[str] | set[str]) -> bool:
    return any(word in t and t & known for t in _TOPICS)


def _plain(text: str) -> str:
    return _NOT_BEFORE.sub(r"\g<x> after", _EXCEED.sub(" ", _LIMITS.sub(" ", _NOTHING_DENIED.sub(" ", text))))


def _denied(text: str) -> bool:
    t = _plain(text)
    return (len(NEGATION.findall(t)) + len(_DENIES.findall(t))) % 2 == 1


def _opposites(said: str, other: str) -> list[str]:
    said, other = (_AT_NUMBER.sub(" ", _plain(x)) for x in (said, other))
    out = []
    for one, two in _OPPOSITES:
        for mine, theirs in ((one, two), (two, one)):
            m = mine.search(said)
            if m and not theirs.search(said) and theirs.search(other) and not mine.search(other):
                out.append(m.group(0))
    return out


def _excepted(claim: str, source: str) -> str:
    """ "On Sundays, but not in the hall" and "in the hall on Sundays"."""
    if _denied(claim):
        return ""
    said = terms(claim)
    for m in _EXCEPT.finditer(source):
        t = terms(m.group(1)) - terms(source[:m.start()] + source[m.end():])
        if t and t <= said:
            return "the passage excludes this"
    return ""


def _mixed_up(claim: str, source: str) -> str:
    """ "Enabled for admins and disabled for guests" and "enabled for guests": which of the two is said of this?"""
    for topic in _TOPICS:
        found = [m for m in re.finditer(r"[A-Za-z]{4,}", source) if stem(m.group(0)) in topic]
        mine = next((w for w in re.findall(r"[A-Za-z]{4,}", claim) if stem(w) in topic), "")
        if not mine or len(found) < 2 or len(found) > 20:
            continue
        slots = []
        for m, (a, b) in zip(found, segments(source, [m.span() for m in found]), strict=True):
            own = tokens(source[a:m.start()] + source[m.end():b]) - topic
            slots.append((_denied(source[a:b]), Slot(own, own | tokens(source[:a]) - topic)))
        said = tokens(claim) - topic
        same_way = [x for d, x in slots if d == _denied(claim)]
        rivals = [x for d, x in slots if d != _denied(claim)]
        if rivals and (not same_way or all(beaten(x, rivals, said, frozenset()) for x in same_way)):
            return f"“{mine}” is said of something else in the passage"
    return ""


def cell_disagrees(claim: str, header: str, cell: str) -> bool:
    """Does "yes" or "no" in the column ``header`` say the opposite of a sentence about it?"""
    says = _CELL.fullmatch(cell.strip())
    t = terms(header)
    return bool(says and t and t <= terms(claim)) and (says.group("no") is not None) != _denied(claim)  # type: ignore[union-attr]


def reversals(said: str, other: str) -> int:
    """In how many ways two clauses about the same thing say the opposite of each other; an even number is agreement."""
    return (_denied(said) != _denied(other)) + len(_opposites(said, other))


def _other_limit(claim: str, source: str) -> str:
    """ "over 16" where the passage says "under 16"."""
    theirs = quantities(source)
    for q in quantities(claim):
        limits = [x.limit for x in theirs if same(q, x)]
        if q.limit and limits and all(x and x != q.limit for x in limits):
            return f"{q.raw} is {'an upper' if q.limit == 'up' else 'a lower'} limit in the passage"
    return ""


def contradiction(claim: str, source: str) -> str:
    """Why ``claim`` seems to say the opposite of ``source``, or an empty string."""
    limit = _other_limit(claim, source)
    if mixed := _excepted(claim, source) or _mixed_up(claim, source):
        return mixed
    parts = [(terms(source[a:b]), source[a:b]) for a, b in clauses(source)]
    for a, b in clauses(claim):
        said = claim[a:b]
        t = terms(said) - _UNTOLD
        top = max((len(t & u) for u, _ in parts), default=0)
        if not top:
            continue
        best = [x for u, x in parts if len(t & u) == top]
        known = frozenset().union(*(u for u, _ in parts if len(t & u) == top))
        # "covers the hull but not the batteries": the clause about the batteries counts, too.
        related = [x for u, x in parts if len(t & u) == top or (t & u) - known]
        here = limit if re.search(r"\d", said) else ""
        denied = 2 * top >= len(t) and all(_denied(x) != _denied(said) for x in related)
        opposite = [_opposites(said, x) for x in best]
        reasons = [here] if here else []
        if denied:
            reasons.append("the sentence is negated, the passage is not" if _denied(said) else "the passage is negated, the sentence is not")
        if all(opposite):
            reasons += [f"“{w}” is not what the passage says" for w in opposite[0]]
        if len(reasons) % 2:
            return reasons[0]
    return ""
