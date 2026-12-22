"""Which thing is a value about? One rule instead of many patterns:

A source confirms "the refresh token expires after 15 minutes" only if none of its *other* statements, with another value,
fits that sentence better. "Access tokens expire after 15 minutes. Refresh tokens expire after 30 days." has such a
statement: it matches every word that the first one matches, and "refresh" as well.

Around every value the text is read as a ``Slot``: the words that belong to the value itself (its part of the sentence, or
the row label and column header of a table cell) and the wider ones (rest of the sentence, heading, title).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

from .quantities import weekdays
from .text import ASKING, STOP, stem, terms

# Function words that decide what a value is about, although they are no content words.
_TELLING = re.compile(r"\b(?:first|last|before|after|since|until|without|during|other|only|(?<!per )(?<!a )(?<!\d )second|third|fourth|"
                      r"previous|next|later)\b", re.IGNORECASE)
_FORMER = re.compile(r"\(\s*(?:was|were|had been)\b|\b(?:formerly|previously|originally|used to|instead of|no longer|until now|"
                     r"(?<!years )(?<!year )(?<!-)old)\b|\bbefore\W*$", re.IGNORECASE)     # "now 50 (was 20)"
_WIDE = 0.5                 # weight of a word that is only in the surroundings
_FITS_MOST = 0.75           # share of the sentence another statement must match if it lacks a word that this one has
_CLEARLY = 1.5              # and by which factor it must match better

# Between two values: where does the part about the first one end?
_ENDS = [re.compile(x, re.IGNORECASE) for x in (
    r"[.;|\n]|\((?![^)]*\))", r",\s*(?:and|or|but|while|whereas|then)\b", r"\b(?:and|or|but|while|whereas|then)\b|,|\s[–-]\s")]
_LISTED = re.compile(r"\s*(?:,|,?\s*(?:and|or|&))\s*", re.IGNORECASE)  # "status 429 and 503"
_AUX = re.compile(r"\b(?:is|are|was|were|has|have|had|can|cannot|could|must|may|will|should|shall|does|do|did)\b", re.IGNORECASE)
_LEADING = re.compile(r"^(?:\W|\d+[.)]\s|(?:and|or|but|while|whereas|then|yes|no|so)\b)+", re.IGNORECASE)
# "Breaking: the default port is ..." is about the port.
_LABEL = re.compile(r"^(?:breaking(?: change)?|fixed|new|added|changed|removed|deprecated|security|improved|note|important|warning|tip|hint|"
                    r"attention|caution|reminder|decision)\W{0,3}:\W*", re.IGNORECASE)
_ADVERBIAL = re.compile(r"^(?:in|on|at|for|from|during|after|before|since|until|with|without|when|if|to|by|under|over|within|as|"
                        r"there|per|once|between|up|about|note)\b", re.IGNORECASE)
_PRONOUN = re.compile(r"(?:it|they|this|these|that|those|he|she|we|you|i)\b", re.IGNORECASE)
_LEADING_CODE = re.compile(r"[`\"]?((?=[\w-]*\d)[A-Za-z]+[-_]\w[\w-]*)[`\"]?(?=[\s,])")
_KEY = re.compile(r"^([^:=|.]{2,60}?)\s?(?:[:=]\s|=)")
_PROPER = re.compile(r"[A-Z][\w'’&-]*(?:\s+(?:[A-Z][\w'’&-]*|\d{1,4}[A-Za-z]?\b))+")


class Slot(NamedTuple):
    own: frozenset[str]
    wide: frozenset[str]     # includes ``own``


def tokens(text: str) -> frozenset[str]:
    """Content words, days of the week (as numbers, so that "Mon-Fri" includes Tuesday) and telling function words."""
    telling = {w.lower() for w in _TELLING.findall(re.sub(r"(?i)\b(?:afterwards?|thereafter)\b", "after", text))}
    former = {"~former"} if _FORMER.search(text) else set()
    return terms(text) | {f"@{d}" for d in weekdays(text)} | {f"~{w}" for w in telling} | former


def segments(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The part of ``text`` that belongs to each of the values at ``spans`` (in order). Two values with nothing between
    them that separates statements ("from 9:00 to 17:00") share a part."""
    cuts: list[int | None] = []
    for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
        between = text[end:max(start, end)]
        cuts.append(None if _LISTED.fullmatch(between) else
                    next((end + m.start() for m in (p.search(between) for p in _ENDS) if m), None))
    if not spans:
        return []
    last = text.find("\n", spans[-1][1])
    ends, right = [], last if last != -1 else len(text)
    for c in [None, *reversed(cuts)]:
        right = c if c is not None else right
        ends.append(right)
    starts, left = [], max(text.rfind("\n", 0, spans[0][0]), 0)
    for c in [None, *cuts]:
        left = c if c is not None else left
        starts.append(left)
    return list(zip(starts, reversed(ends), strict=True))


def _weigh(words: frozenset[str]) -> int:
    """How much the words tell. "After" is what distinguishes two statements that contain it or not."""
    return sum(2 if w[0] in "~^" else 1 for w in words)


def beats(rival: Slot, mine: Slot, said: frozenset[str], asked: frozenset[str]) -> bool:
    """Does the statement ``rival`` fit a sentence with the words ``said`` better than ``mine`` does? ``asked``: words of
    the question, which tell what is meant if the sentence does not repeat them."""
    every = said | asked

    def score(s: Slot, words: frozenset[str]) -> float:
        own = _weigh(words & s.own)
        return own + _WIDE * (_weigh(words & s.wide) - own)

    a, b = every & mine.wide, every & rival.wide
    if a < b and (b - a) & rival.own & said:
        return True  # it matches all that ``mine`` matches and more
    if a <= b and "~former" in mine.own - said - rival.own:
        return True  # "from 85 to 95 euros": the 85 no longer holds
    if a <= b:
        return score(rival, every) > score(mine, every)
    return len(said) > 1 and len(said & rival.wide) >= _FITS_MOST * len(said) \
        and score(rival, said) >= _CLEARLY * score(mine, said)


def beaten(mine: Slot, rivals: Iterable[Slot], said: frozenset[str], asked: frozenset[str]) -> Slot | None:
    return next((r for r in rivals if beats(r, mine, said, asked)), None) if said or asked else None


_CHANGED = re.compile(r"\b(?:up|down|rose|risen?|fell|fallen|falls?|increas\w+|decreas\w+|chang\w+|rais\w+|reduc\w+|cut|gr[eo]w\w*|dropp?\w*|"
                      r"extend\w+|shorten\w+|mov\w+|went|goes|lower\w+)\b[^.;\n]{0,40}\bfrom\s*$", re.IGNORECASE)


def was_changed(before: str) -> bool:
    """Does a text end so that the next value is one that no longer holds ("The rent goes up from")?"""
    return _CHANGED.search(before[-80:]) is not None


def subject(text: str) -> frozenset[str]:
    """The words that a sentence, list item or setting is about, if it says so at its beginning; otherwise empty."""
    t = _LABEL.sub("", _LEADING.sub("", text))
    if _ADVERBIAL.match(t):
        comma = t.find(", ", 0, 90)
        if comma == -1:
            return frozenset()
        t = t[comma + 2:]
        if _ADVERBIAL.match(t):
            return frozenset()
    if _PRONOUN.match(t):
        return frozenset()
    if code := _LEADING_CODE.match(t):  # "BT-115 weighs 43 kg"
        return frozenset({code.group(1).lower()})
    if key := _KEY.match(t):
        return terms(key.group(1)) - ASKING
    if name := _PROPER.match(t):
        return terms(name.group(0))
    aux = _AUX.search(t, 0, 80)
    number = re.search(r"\d", t)
    if aux and not (number and number.start() < aux.start()):
        return terms(t[:aux.start()]) - ASKING
    if number and (before := [w for w in re.findall(r"[^\W\d_]{2,}", t[:number.start()]) if w.lower() not in STOP]) and len(before) < 6:
        return frozenset(map(stem, before[:-1] or before)) - ASKING  # "Overdue books cost 20 cents": all but the verb
    first = next((w for w in re.findall(r"[^\W\d_]{2,}", t[:80]) if w.lower() not in ("the", "an", "our", "your", "each", "every", "all", "any")), "")
    return frozenset({stem(first)}) - ASKING if first and first.lower() not in STOP and len(first) > 2 else frozenset()
