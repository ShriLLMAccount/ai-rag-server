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
from .quantities import quantities, sort_of
from .text import ASKING, identifiers, numbers, sentences, stem, terms

_SHARE = re.compile(r"%|\bper ?cent\b|\bhalf\b|\bthirds?\b|\bquarters?\b", re.IGNORECASE)
_WHEN = re.compile(r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|january|february|march|april|may|june|july|august|"
                   r"september|october|november|december|daily|weekly|monthly|yearly|annually|always|never|immediately|"
                   r"noon|midnight|morning|evening|night)\b"
                   r"|\b(?:first|second|third|fourth|fifth|sixth|seventh|last|next) (?:\w+ )?(?:day|week|month|quarter|year)\b"
                   r"|\b(?:after|before|during|until|once|as soon as|whenever|when) (?:an?|the|your|each|every|you|it|they|he|she)\b", re.IGNORECASE)
_TIME = re.compile(r"\b\d{1,2}[:h]\d\d\b|\b\d{1,2}(?:\.\d\d)? ?[ap]\.?m\b|\b(?:1\d|20)\d\d\b|\b\d{1,2}/\d{1,2}\b|"
                   r"\b\d{4}-\d\d-\d\d\b|\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b\d{1,2}(?:st|nd|rd|th)\b|"
                   r"(?:\b|_)(?:seconds?|minutes?|mins?|hours?|days?|weeks?|months?|quarters?|years?|date|time|"
                   r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b", re.IGNORECASE)
_IN_WORDS = re.compile(r"\b(?:(?<!\bnew )(?<!\bthe )(?<!\bthis )(?<!\bthat )(?<!\bother )one(?=[ -][a-z])|(?:only|just) one|"
                       r"once|no|none|not|never|unlimited|every|hourly|daily|weekly|monthly|yearly|half|full)\b",
                       re.IGNORECASE)
_COUNTED = re.compile(r"\bhow many ((?:[\w'-]+ ){0,4}?)(?:do|does|did|is|are|was|were|has|have|had|can|could|may|will|"
                      r"would|should|must|per|of|in|on|at|for|there|to|need)\b", re.IGNORECASE)
_SPLIT = re.compile(r"(?:,\s*(?:and\s+)?|\s+and\s+|[?;]\s+(?:and\s+)?)(?=(?:(?:in|on|at|for|from|by|to|under|with)\s+)?"
                    r"(?:what|which|who|whom|whose|when|where|why|how)\b)", re.IGNORECASE)
_ASKS = re.compile(r"(?:[\w'-]+\s+){0,3}?(?:what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|"
                   r"could|may|must|should|will|has|have)\b", re.IGNORECASE)
_LASTS = re.compile(r"\bhow long\b[^?.]*\b(last|take|run)s?(?: for)?\s*[?.]?\s*$", re.IGNORECASE)
_HOW = re.compile(r"\bhow (?:old|heavy|far|fast|loud|warm|cold|hot|large|big|high|tall|wide|deep)\b", re.IGNORECASE)
# What a question measures -> the sorts of quantity that can answer it.
_MEASURES = (
    (re.compile(r"\bhow heavy\b|\bhow much (?:do|does|did|can|may|will|should) [^?]{0,60}\bweigh\b|\bwhat [^?]{0,40}\bweight\b"), {"mass"}),
    (re.compile(r"\bhow (?:tall|wide|deep)\b|\bhow far (?!in |back|ahead|along|behind|do i|do we)"), {"length", "duration"}),
    (re.compile(r"\bhow old\b|\bwhat age\b(?! (?:group|range|class))|\b(?:minimum|maximum|lowest|highest) age\b"), {"duration", "age", "date"}),
    (re.compile(r"\bhow long\b(?![^?]*\b(?:password|\w*name|title|text|message|code|key|line|description|summary|essay|report|list|"
                r"book|guide|manual|queue)\b)"),
     {"duration", "length", "date", "clock"}),
    (re.compile(r"\bhow loud\b"), {"loudness"}),
    (re.compile(r"\bhow (?:warm|cold|hot)\b|\b(?:what|which) temperature\b"), {"celsius"}),
)
_ASKS_CODE = re.compile(r"\b(?:what|which) (?:\w+ )?(?:(?:http|exit|response|return) (?:status|code)|status code)\b")
_ASKS_VALUE = re.compile(r"\bwhat(?:'s| is| are| was)? (?:the )?(?:\w+ ){0,3}(?:time-?outs?|delay|interval|duration|limit|threshold|frequency|"
                         r"speed|capacity|temperature|rate|height|length|width|depth|weight)"
                         r"(?=\s*(?:$|[?.,;:()]|(?:of|for|in|on|at|when|after|before|"
                         r"between|by default|to|per|and|or|with|if|during)\b))")
_NO_LIMIT = re.compile(r"\b(?:unlimited|no (?:limit|maximum|minimum)|never|always|forever|indefinitely|permanent(?:ly)?|until|as long as|"
                       r"overnight|immediately|at once|all (?:day|night|year)|the whole|weeks|months|years|days|hours|minutes|life-?time|"
                       r"\w+ (?:nights|sessions|lessons|pages|stages|rounds|semesters|terms|shifts))\b", re.IGNORECASE)
_DEGREE = re.compile(r"\b(?:room|body|ambient|outdoor) temperature\b|\bwalking (?:speed|pace)\b|\b(?:frozen|boiling|refrigerated)\b", re.IGNORECASE)
_FREE = re.compile(r"\b(?:free|no charge|nothing|included)\b", re.IGNORECASE)
_FEE = re.compile(r"\b(?:fees?|commission|surcharge|charges?|interest|tax(?:es)?|tip|penalty)\b")  # often a share of something
_PRICE_WORD = re.compile(r"\b(?:prices?|costs?|fees?|fares?|charges?|rates?|usd|eur|gbp|chf|euros?|pounds?|dollars?|crowns?|kron(?:er|e|or|a)|rupees?|yuan)\b|[$€£¥]", re.IGNORECASE)
_PRESENT = frozenset(stem(w) for w in "today now currently nowadays".split())  # a document that is valid does not say so
_ASKS_ENV = re.compile(r"\b(?:what|which)\b[^?]{0,40}?\b(?:environment variable|env var)", re.IGNORECASE)
_ENV_NAME = re.compile(r"(?<![\w./:-])[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+(?![\w/:-]|\.\w)|(?<![\w./:-])[A-Z][A-Z0-9]{3,}(?![\w/:-]|\.\w)")
MAX_PARTS = 3
SCENE = 0.3  # weight of a word that only describes the situation: "The machine shows E-31. What should I do?"


def split_question(question: str) -> list[str]:
    """The separate questions in "How long is the guarantee, and what does it cost to extend it?" (at most three)."""
    out: list[str] = []
    for p in _SPLIT.split(question.strip()):
        p = p.strip(" ,;")
        if not p:
            continue
        # "..., and why?" cannot be judged alone, and "If it breaks at night, who ..." is one question.
        if out and (not (terms(p) or numbers(p)) or not _ASKS.match(out[-1])):
            out[-1] = f"{out[-1]}, {p}"
        else:
            out.append(p)
    return out if 1 < len(out) <= MAX_PARTS else [question.strip()]


def _scene(question: str) -> frozenset[str]:
    """Words that only occur in sentences that ask nothing, next to one that does."""
    parts = [question[a:b] for a, b in sentences(question)]
    asking = [p for p in parts if p.rstrip(" \"'”)").endswith("?")]
    if not asking or len(asking) == len(parts):
        return frozenset()
    return frozenset().union(*(terms(p) for p in parts if p not in asking)) - terms(" ".join(asking))


def _measured(question: str, text: str, around: str, sorts: set[str]) -> bool:
    """Has ``text`` a quantity of one of these sorts that is not in the question? A number that neither has a unit nor
    counts something ("84" in a table) may be one."""
    known = {q.raw for q in quantities(question)}
    found = [q for q in quantities(text, around) if q.raw not in known]
    digits = re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))  # "three boats instead of two": "two" is no bare number either
    return any(sort_of(q) in sorts or (q.year and "date" in sorts) or not (q.kind or q.year or q.counts) and q.raw in digits
               and not (q.per and "duration" in sorts) for q in found)  # "6 requests per hour" is no time


def has_kind(question: str, text: str, around: str) -> bool:
    """Is there a value of the kind the question asks for in ``text`` (``around``: heading, table header, title)?"""
    q = question.lower()
    asked = numbers(question)
    if _ASKS_ENV.search(question) and not _ENV_NAME.search(question):
        return _ENV_NAME.search(text) is not None
    for asks, sorts in _MEASURES:
        if asks.search(q):
            return _measured(question, text, around, sorts) or (
                "duration" in sorts and _NO_LIMIT.search(text) is not None) or (
                "celsius" in sorts and _DEGREE.search(text) is not None) or ("date" in sorts and _WHEN.search(text) is not None)
    if re.search(r"\b(?:what|which) (?:percentage|share|proportion)\b|\bhow many per ?cent\b", q):
        return _SHARE.search(text) is not None
    if re.search(r"\b(?:price|cost|costs|fee|fees|fare|how much (?:is|are|was|money|(?:do|does|did|must|should|will|would) "
                 r"[^?]{0,60}\b(?:pay|charge|spend|earn)))\b", q) and re.search(r"\b(?:how much|what|which)\b", q):
        return _FREE.search(text) is not None or (
            _SHARE.search(text) is not None and _FEE.search(q) is not None) or (_PRICE_WORD.search(f"{text}\n{around}") is not None
                                                  and _measured(question, text, around, {"money"}))
    if _ASKS_CODE.search(q):
        return bool(numbers(text) - asked)
    if _ASKS_VALUE.search(q):
        return bool(numbers(text) - asked) or any(x.search(text) for x in (_IN_WORDS, _NO_LIMIT, _DEGREE))
    if "phone number" in q or "telephone number" in q:
        return len(re.sub(r"\D", "", text)) >= 5
    if re.search(r"\bhow (?:many|much|long|often|old|heavy|far|fast|loud|warm|cold|hot|large|big|high|tall|wide|deep)\b|\bwhat (?:number|"
                 r"amount|version|port|size|limit)\b|\bwhich (?:version|port|year|(?:\w+ )?size)\b", q):
        versions = {n for n in numbers(text) if n.count(".") > 1} if "version" not in q else set()
        if not (numbers(text) - asked - versions or _IN_WORDS.search(text)):
            return False
        counted = _COUNTED.search(q)
        if counted and counted.group(1).strip():
            thing = stem(counted.group(1).split()[-1])
            return thing in terms(f"{text}\n{around}") or thing in ASKING or len(thing) < 3
        return True
    # Not "What happens when the door is open?"
    if re.search(r"(?:^|[.!?,;:]\s|\b(?:and|until|till|by|since|from|or) )when\b|\bwhen (?:is|are|was|were|do|does|did|will|can|could|should|"
                 r"may|must|has|have|had|would|shall)\b|\b(?:what (?:time|date|year|day)|which day)\b", q):
        some = numbers(text) - asked or _IN_WORDS.search(text)
        return _WHEN.search(text) is not None or (bool(some) and _TIME.search(text) is not None)
    return True


class Relevance:
    """Scores texts against one question; the weights come from the passages that were retrieved for it."""

    def __init__(self, question: str, sources: list[Source], *, earlier: str = "") -> None:
        # Codes ("SF-317", "drain_interval") say most about what is asked.
        codes = {w for w in identifiers(question) if re.search(r"[A-Za-z]", w) and re.search(r"[\d_]", w)}
        said = _HOW.sub(" ", question)
        if m := _LASTS.search(said):  # "How long does it last?": the verb only asks for the time
            said = said[:m.start(1)]
        self.words = (terms(said) - ASKING - _PRESENT) | codes or (terms(earlier) - ASKING)
        passages = [p.near_terms | terms(s.about) for s in sources for p in s.passages]
        n = len(passages)
        known = frozenset().union(*passages)
        # "thunderstorm" and "thunder" are the same thing here, "port" and "portable" are not.
        self.forms = {w: {w} | {t for t in known if min(len(t), len(w)) >= 5 and (t.startswith(w) or w.startswith(t))}
                      for w in self.words}
        scene = _scene(question) - codes
        self.weight = {w: (math.log(1 + n / (1 + sum(1 for t in passages if not t.isdisjoint(self.forms[w])))) + 0.2)
                       * (SCENE if w in scene else 1.0) for w in self.words}
        self.question = question
        self.scene = scene & self.words

    def of_other_scene(self, text: frozenset[str], others: list[frozenset[str]]) -> bool:
        """ "We booked the garden room. What is the price per night?": is one of ``others`` about the garden room, ``text`` not?"""
        mine = {w for w in self.scene if self.forms[w] & text}
        asked = {w for w in self.words - self.scene if self.forms[w] & text}
        return bool(self.scene) and any(
            mine < {w for w in self.scene if self.forms[w] & x} and asked <= {w for w in self.words if self.forms[w] & x} for x in others)

    def cover(self, own: frozenset[str], around: frozenset[str] = frozenset()) -> float:
        """0..1: weighted share of the question's words in ``own``; words only ``around`` it count 0.7."""
        total = sum(self.weight.values())
        if not total:
            return 1.0
        return sum(0.0 if (f := self.forms[t]).isdisjoint(own) and f.isdisjoint(around) else
                   (w * 0.7 if f.isdisjoint(own) else w) for t, w in self.weight.items()) / total

    def missing(self, have: frozenset[str]) -> list[str]:
        """Words of the question that ``have`` lacks, as written in the question."""
        return [w for w in dict.fromkeys(re.findall(r"[^\W\d_]{3,}", self.question))
                if (stem(w) in self.words) and stem(w) not in have]

