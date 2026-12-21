"""Does a text say something about what was asked? Deterministic and deliberately simple.

A statement can be true, confirmed by a passage, and still not answer the question ("How many people work here?" -
"Three months of spending are kept in reserve."). Two tests catch most of that:

* *kind*: a question for an amount of money, a percentage, a date or a number of something needs a passage that has one;
* *cover*: the share of the question's content words that the text or its surroundings contain. Words that few of the
  retrieved passages contain count more, and words that none of them contains count most.

The score orders passages and is compared with thresholds chosen on the development split. It is not a probability.
"""

from __future__ import annotations

import math
import re

from .evidence import Source
from .text import numbers, stem, terms

# Words that say what kind of answer is expected, not what it is about.
_ASKING = frozenset(stem(w) for w in """number amount percentage percent share name kind type date time price cost many
long much call mean value exactly please tell explain describe list find show help question answer happen maximum
minimum""".split())
_MONEY = re.compile(r"[$€£¥]|\b(?:pounds?|euros?|dollars?|pence|cents?|francs?|crowns?|usd|eur|gbp|chf|free|no charge|"
                    r"prices?|costs?|fees?|fares?)\b", re.IGNORECASE)
_SHARE = re.compile(r"%|\bper ?cent\b|\bhalf\b|\bthirds?\b|\bquarters?\b", re.IGNORECASE)
_WHEN = re.compile(r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|january|february|march|april|may|june|july|august|"
                   r"september|october|november|december|daily|weekly|monthly|yearly|annually|always|never|immediately|"
                   r"noon|midnight|morning|evening|night)\b", re.IGNORECASE)
_COUNTED = re.compile(r"\bhow many ((?:[\w'-]+ ){0,4}?)(?:do|does|did|is|are|was|were|has|have|had|can|could|may|will|"
                      r"would|should|must|per|of|in|on|at|for|there|to|need)\b", re.IGNORECASE)
_SPLIT = re.compile(r"(?:,\s*(?:and\s+)?|\s+and\s+|[?;]\s+(?:and\s+)?)(?=(?:(?:in|on|at|for|from|by|to|under|with)\s+)?"
                    r"(?:what|which|who|whom|whose|when|where|why|how)\b)", re.IGNORECASE)
_ASKS = re.compile(r"(?:[\w'-]+\s+){0,3}?(?:what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|"
                   r"could|may|must|should|will|has|have)\b", re.IGNORECASE)
MAX_PARTS = 3


def split_question(question: str) -> list[str]:
    """The separate questions in "How long is the guarantee, and what does it cost to extend it?" (at most three)."""
    out: list[str] = []
    for p in _SPLIT.split(question.strip()):
        p = p.strip(" ,;")
        if not p:
            continue
        # "..., and why?" cannot be judged alone, and "If it breaks at night, who ..." is one question.
        if out and (not (terms(p) - _ASKING or numbers(p)) or not _ASKS.match(out[-1])):
            out[-1] = f"{out[-1]}, {p}"
        else:
            out.append(p)
    return out if 1 < len(out) <= MAX_PARTS else [question.strip()]


def has_kind(question: str, text: str, around: str) -> bool:
    """Is there a value of the kind the question asks for in ``text`` (``around``: heading, table header, title)?"""
    q = question.lower()
    asked = numbers(question)
    if re.search(r"\b(?:what|which) (?:percentage|share|proportion)\b|\bhow many per ?cent\b", q):
        return _SHARE.search(text) is not None
    if re.search(r"\b(?:price|cost|costs|fee|fees|fare|how much (?:is|are|was|money|(?:do|does|did|must|should|will|would) "
                 r"[^?]{0,60}\b(?:pay|charge|spend|earn)))\b", q) and re.search(r"\b(?:how much|what|which)\b", q):
        return _MONEY.search(f"{text}\n{around}") is not None and bool(numbers(text) - asked or re.search(
            r"\b(?:free|no charge|nothing|included)\b", text, re.IGNORECASE))
    if "phone number" in q or "telephone number" in q:
        return len(re.sub(r"\D", "", text)) >= 5
    if re.search(r"\bhow (?:many|much|long|often|old|heavy|far|fast|large|big|high|tall|wide|deep)\b|\bwhat (?:number|"
                 r"amount|version|port|size|limit)\b|\bwhich (?:version|port|year)\b", q):
        if not (numbers(text) - asked or re.search(r"\b(?:one|once|no|none|not|never|unlimited|every|daily|weekly|monthly|"
                                                   r"hourly|yearly|half|full)\b", text, re.IGNORECASE)):
            return False
        counted = _COUNTED.search(q)
        if counted and counted.group(1).strip():
            thing = stem(counted.group(1).split()[-1])
            return thing in terms(f"{text}\n{around}") or thing in _ASKING or len(thing) < 3
        return True
    if re.search(r"\b(?:when|what (?:time|date|year|day)|until when|by when|which day)\b", q):
        return bool(numbers(text) - asked) or _WHEN.search(text) is not None
    return True


class Relevance:
    """Scores texts against one question; the weights come from the passages that were retrieved for it."""

    def __init__(self, question: str, sources: list[Source], *, earlier: str = "") -> None:
        self.words = (terms(question) or terms(earlier)) - _ASKING
        passages = [p.near_terms | terms(s.about) for s in sources for p in s.passages]
        n = len(passages)
        self.weight = {w: math.log(1 + n / (1 + sum(1 for t in passages if w in t))) + 0.2 for w in self.words}
        self.question = question

    def cover(self, own: frozenset[str], around: frozenset[str] = frozenset()) -> float:
        """0..1: weighted share of the question's words in ``own``; words only ``around`` it count 0.7."""
        total = sum(self.weight.values())
        if not total:
            return 1.0
        return sum(w * (1.0 if t in own else 0.7) for t, w in self.weight.items() if t in own or t in around) / total

    def missing(self, have: frozenset[str]) -> list[str]:
        """Words of the question that ``have`` lacks, as written in the question."""
        return [w for w in dict.fromkeys(re.findall(r"[^\W\d_]{3,}", self.question))
                if (stem(w) in self.words) and stem(w) not in have]

