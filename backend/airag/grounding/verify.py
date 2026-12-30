"""Deterministic check of an answer against its sources.

For every sentence of the answer ("claim") it asks three questions, in this order:

1. *Do its facts exist in the sources?* A quantity ("45 minutes" is not "45 seconds"), date, identifier or name that
   occurs in no source is the clearest sign of an invented detail.
2. *Do they belong together there?* A value counts only if a passage states it about the thing the sentence and the
   question name: not the price of the "Skerry 11" for the "Skerry 14", not the value of another table column, and not
   the one of a neighbouring sentence if another passage gives a different value for the same statement.
3. *Is the sentence about what that passage says?* Share of its content words found near the evidence, and no "not",
   "over" or "rose" where the passage says the opposite.

The result is ``supported``, ``uncertain`` or ``unsupported``, with the reason and the passage. It is a consistency
check, not a proof: it cannot see that a sentence misreads a passage whose words it reuses, and it calls a correct but
heavily reworded sentence ``uncertain``. It never produces a probability.
"""

from __future__ import annotations

import bisect
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

from .binding import Slot, beaten, beats, segments, subject, tokens, was_changed
from .evidence import ITEM, Passage, Source
from .markers import find_markers, strip_markers
from .polarity import cell_disagrees, contradiction, reversals, same_topic
from .quantities import (
    UNIT,
    UNIT_WORDS,
    Date,
    Quantity,
    comparable,
    hide_digits,
    is_year,
    per_words,
    quantities,
    readable,
    rhythm,
    same,
    show_digits,
    sort_of,
    unit_given,
    units_in,
    weekdays,
    without_values,
)
from .text import (
    ASKING,
    COMMON_CAPS,
    STOP,
    aside_of,
    clauses,
    identifiers,
    names,
    numbers,
    plain_numbers,
    refers_back,
    says_not_found,
    sentences,
    stem,
    terms,
)

VERIFIER = "deterministic/3"
SUPPORTED, UNCERTAIN, UNSUPPORTED, NOT_A_CLAIM = "supported", "uncertain", "unsupported", "not_a_claim"
# Share of a sentence's content words that must occur around the evidence. Chosen on the development split.
COVER_WITH_FACTS = 0.45
COVER_WITHOUT_FACTS = 0.65
COVER_UNCERTAIN = 0.4
COVER_ASSUMED = 0.75                # if the sentence repeats words of the question that no source contains
MAX_NEW = 0.25                      # share of words in a sentence without facts that no source contains
MAX_NEW_WITH_FACTS = 0.34
MAX_RIVALS = 3000                   # other values of a document that one value is compared with
_NOTHING = re.compile(r"(?:[-–—]|n/?a|none|no|never|not \w+(?: \w+)?|unnecessary)?", re.IGNORECASE)  # an empty table cell
MAX_COLUMNS = 40  # of one table, for comparisons that take long
_PERIODS = terms("hour day night week weekend month quarter year")
_NUMERIC_CODE = re.compile(r"\b(?:what does|error|code|status|http)\s+(?:(?:error|code|status|http)\s+){0,2}(\d{3,5})\b", re.IGNORECASE)
_POINTS_BACK = re.compile(r"\W*(?:it|its|they|their|this|these|that|those|he|she|his|her)\b", re.IGNORECASE)
# "Here are the details:", "Sources:", "In summary"
_FILLER = re.compile(r"^(?:(?:here (?:is|are)|in summary|to summari[sz]e|based on|sources?|references?|answer|note)\b[^.!?]{0,80}:"
                     r"|in summary|sources?|references?|answer|note)$", re.IGNORECASE)
_VERB = re.compile(r"\b(?:is|are|was|were|has|have|had|can|could|must|may|will|should|shall|do|does|did|not|no|never|cannot)\b",
                   re.IGNORECASE)
_NUM = r"(?<![\d,.])(\d[\d,.]{0,20})"
_SUM = re.compile(_NUM + r"\s?(?:[A-Za-z%]{1,20}\s?)?([-+*x×/÷−])\s?" + _NUM + r"\s?(?:[A-Za-z%]{1,20}\s?)?"
                  r"=\s?(about |roughly |~|≈)?\s?" + _NUM)
_YES = re.compile(r"^\W*(yes|no)\s*[,.;:!–-]\s*", re.IGNORECASE)
_DENIED = r"(?:\bnot|n[’']t|\brather than|\binstead of|\bno longer|\bnever)\s+(?:[A-Za-z]+\s+){0,4}?"
_NO_UNIT = rf"(?![.,:]\d|\s?(?:{UNIT})(?!\w))"
_SERIES = re.compile(r"\b([A-Z][A-Za-z][\w-]*) (\d{1,4}[A-Za-z]?|[A-Z])\b"
                     + _NO_UNIT)   # "Skerry 14", "Hall B", but not "Hull 1200 euros"
# An amount that is given by another one: "students half of that", "an admin session three times as long", "on Mondays a third less".
_PORTION = (r"(?:(?:only\s+|just\s+)?(?:half|double|twice|triple|thrice)|(?:an?|one|\d)\s+(?:third|quarter|fifth|tenth)s?"
            r"|\d{1,3}\s+times|\d{1,3}\s?%)")  # (number words have become digits)
_RELATIVE = re.compile(
    rf"\b{_PORTION}\s+(?:(?:of\s+)?(?:that|this|it|what|the\s+(?:\w+\s+){{0,2}}(?:price|amount|fee|rate|cost|time|size|number|length|sum))\b"
    rf"|as\s+(?:much|many|long|large|big|high|fast|often|heavy|far)\b|(?:less|more|fewer|longer|shorter|higher|lower|cheaper|faster|slower)\b)"
    r"|\b(?:only|just|pays?|costs?|gets?)\s+(?:half|double)(?=\s*(?:[.,;)]|$))", re.IGNORECASE)
_LEAD = re.compile(r"\W*(?:(?:The|A|An|Our)\s+)?([A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*)")
# Ordinary words at the start of a sentence that the sources need not contain ("Additionally", "Maintenance").
_ORDINARY = re.compile(r"(?:ly|tion|ment|ness|ing|ity|ed|ible|able|ful|ive|ous)$")
_PEOPLE = frozenset("""employees users customers guests visitors members people students staff participants applicants children adults
everyone drivers players readers developers administrators admins managers owners parents patients clients""".split())
# Words that name no topic: "the limit is 5 MB", "it takes 3 days". What they say is in the value.
_SAYS_LITTLE = frozenset(stem(w) for w in """maximum minimum limit size amount number total rate value duration period length
sum time cost costs price take takes last lasts set equal equals allow allowed require required need needed available possible default
""".split())
_DESCRIBED = re.compile(r"\b(?:[Tt]he|[Aa]n?|[Oo]ur|[Tt]heir|[Ii]ts)\s+((?:[a-z][\w-]*\s+){1,3})(?=[A-Z][a-z])")
# "The captain of the Marlin is Oddny Falk", "Oddny Falk is the captain": the word that says who somebody is.
_TITLE = r"((?:[a-z][\w-]*\s+){0,2}[a-z][\w-]*)"
_TITLES = (re.compile(rf"\b(?:[Tt]he|[Oo]ur|[Tt]heir|[Ii]ts)\s+{_TITLE}\s+(?:(?:of|for|at|in|on)\s+[^.;:]{{1,60}}?\s+)?(?:is|was)\s+(?:called\s+|named\s+)?[A-Z][a-zà-öø-ÿ]"),
           re.compile(rf"[A-Z][\w'’-]+\s+(?:is|was)\s+(?:the|our|their|its|an?)\s+{_TITLE}(?=\s+(?:of|for|at|in|on)\b|\W*$|[,.;])"))
# Not "Is the plumber called when …?", "What was she called about?", "How are the names of the copies made up?" and "Which signs are allowed in the names of branches?"
_ASKS_NAME = re.compile(r"^(?!\W*how\s+(?:is|are|was|were)\b)[^\n]*?(?<!\bin )(?<!\bfor )(?<!\bwith )(?<!\bfrom )(?<!\bin the )(?<!\bfor the )(?<!\bwith the )(?<!\bfrom the )\bnames? of\b"
                        r"|\b(?:what|how)(?:\s+(?:is|are|was|were)|['’]s)\b[^.?!]{1,80}\b(?:called|named)\b(?!\s+(?:about|out|off|upon)\b|\s+(?:for|up)\W*$)", re.IGNORECASE)


def _gives_names(plain: str, things: list[str]) -> bool:
    """ "The dairy makes a cheese called gouda", "sold in the colours red, blue and green": the word that no source has only says what the names belong to."""
    no_name = r"when|if|for|by|to|at|in|on|after|before|until|because|as|out|about|up|off|and|or|only|every|each|once|the|an?"
    return all(re.search(rf"\b{re.escape(w)}\w*(?:\s+(?:is |are |was |were )?(?:called|named)\s+(?!(?:{no_name})\b)\w|:?\s+\w+(?:, \w+)+,? (?:and|or) \w)", plain, re.IGNORECASE) for w in things)


_TIME_WORDS = frozenset(stem(w) for w in "hour hourly day daily week weekly month monthly year yearly annual annually annum".split())
_PHRASE = re.compile(r"(?<![\w.])[A-Z][\w'’&-]*(?:[ \t]+(?:[A-Z][\w'’&-]*|\d{1,4}[A-Za-z]?\b(?![.,:]\d)))*")
_RULE = re.compile(r"\|?[\s:|-]*-[\s:|-]*")  # |---|---|
MAX_FACTS = 60                      # numbers and names in one sentence; more is a table or noise and stays "uncertain"
MAX_CLAIMS = 400                    # further sentences stay "uncertain"; long answers repeat themselves


def _alike(a: str, b: str) -> bool:
    """ "Lubrication" and "lubricated"."""
    return min(len(a), len(b)) > 5 and a[:-2] == b[:len(a) - 2] and abs(len(a) - len(b)) < 4


@dataclass
class Claim:
    start: int
    end: int
    text: str
    cited: list[int]                 # valid source numbers the model wrote next to it
    status: str = NOT_A_CLAIM
    sources: list[dict[str, Any]] = field(default_factory=list)  # {n, by, quote, lines}
    issues: list[str] = field(default_factory=list)
    used: list[tuple[Source, Passage]] = field(default_factory=list, repr=False)  # the passages behind ``sources``

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"start": self.start, "end": self.end, "text": self.text[:600], "status": self.status}
        if self.sources:
            d["sources"] = self.sources
        if self.issues:
            d["issues"] = self.issues
        return d


@dataclass
class Check:
    claims: list[Claim]
    markers: dict[str, Any]

    def with_status(self, *status: str) -> list[Claim]:
        return [c for c in self.claims if c.status in status]


def check_markers(text: str, known: set[int]) -> dict[str, Any]:
    """Which citation markers name a source that was provided. Nothing about whether the source agrees."""
    found = find_markers(text)
    nums = [n for m in found for n in m.numbers]
    dup = sum(1 for m, nxt in zip(found, found[1:], strict=False)
              if m.numbers and m.numbers == nxt.numbers and not text[m.end:nxt.start].strip())
    return {"valid": sorted({n for n in nums if n in known}), "invalid": sorted({n for n in nums if n not in known}),
            "malformed": sum(1 for m in found if not m.numbers), "repeated": dup}


def marker_states(text: str, claims: list[Claim], known: set[int]) -> list[list[Any]]:
    """``[number, state, start, end]`` for every citation in ``text``, in order, with the position of its brackets.

    ``confirmed``: the source states what the sentence says; ``unconfirmed``: it was provided but does not, or this cannot
    be decided; ``invalid``: there is no such source.
    """
    out: list[list[Any]] = []
    starts = [c.start for c in claims]  # in text order
    for m in find_markers(text):
        i = bisect.bisect_right(starts, m.start) - 1
        c = claims[i] if i >= 0 and m.start < claims[i].end else None
        ok = {s["n"] for s in c.sources} if c and c.status == SUPPORTED else set()
        out += [[n, "invalid" if n not in known else ("confirmed" if n in ok else "unconfirmed"), m.start, m.end]
                for n in m.numbers]
    return out


def _arithmetic_facts(text: str, allowed: set[str]) -> tuple[set[str], set[str]]:
    """(results, operands) of the calculations the sentence spells out (``48 * 6 = 288``) from allowed numbers, if right."""
    results: set[str] = set()
    operands: set[str] = set()
    for m in _SUM.finditer(plain_numbers(text)):
        a, b, r = (next(iter(numbers(x.rstrip(".,"))), None) for x in (m.group(1), m.group(3), m.group(5)))
        if not (a and b and r) or not {a, b} <= (allowed | results):
            continue
        try:
            x, y, z = float(a), float(b), float(r)
            val = {"+": x + y, "-": x - y, "−": x - y, "*": x * y, "x": x * y, "×": x * y}.get(m.group(2))
            exact = val is not None
            val = x / y if val is None else val
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        # Exact, but a quotient may be rounded to the digits given, and "about" allows 1 %.
        slack = 0.01 * abs(val) if m.group(4) else (0.0 if exact else 0.5 * 10.0 ** -len(r.partition(".")[2]))
        if abs(val - z) <= max(slack, 1e-9 * abs(val)):
            results.add(r)
            operands |= {a, b}
    return results, operands


_SIZE = re.compile(r"(?<![\w.,])(\d[\d.,]*)\s?(mm|cm|m|km|g|kg|l|ml|kw|w|v|gb|mb|tb|inch|ft|m²)\b", re.IGNORECASE)


def _full_names(text: str) -> set[str]:
    """Codes and whole names, so that "Larch Gateway" is not taken for "Larch Ledger"."""
    found = re.findall(r"\b[A-Z][\w-]*(?: (?:[A-Z]|\d)[\w-]*)*", text)
    whole = {" ".join(w for w in f.split() if w.lower() not in STOP).lower() for f in found}
    return {w for w in whole if len(w) > 2} | set(identifiers(text))


def _series_names(text: str) -> set[str]:
    return {f"{m.group(1)} {m.group(2)}".lower() for m in _SERIES.finditer(text)
            if m.group(1).lower() not in STOP and m.group(1).lower() not in COMMON_CAPS}


def _marks(q: Quantity) -> frozenset[str]:
    """A value as a word about another value: "in 2022" of "in 2022 we sold 400"; dates and years with ``^``."""
    if isinstance(q.value, Date):
        return frozenset(f"^{x}" for x in (q.value.year, f"{q.value.month}-{q.value.day or ''}") if x)
    if is_year(q):
        return frozenset({f"^{q.raw}"})
    return frozenset({f"#{q.raw}", f"#{q.raw}:{q.limit}"} if q.limit else {f"#{q.raw}"})


def _statements(text: str) -> list[str]:
    """A passage can be a list item with several sentences. A semicolon separates statements as well, and so does a comma
    between two of the same build ("the walnut loaf contains nuts, the seeded loaf contains sesame")."""
    out: list[str] = []
    for t in re.split(r"(?<=[.;])\s+(?=\S+\s+\S+\s+\S)", text):
        parts = re.split(r",\s+(?:(?:and|but|while|whereas)\s+)?", t)
        for i, x in enumerate(parts):
            if i and not (len(terms(x)) > 2 and len(terms(x) & terms(parts[i - 1])) > 1):
                out[-1] += f", {x}"
            elif x.strip():
                out.append(x)
    return out or [text]


_SUPERLATIVE = re.compile(r"\b(?!guest|request|test|rest|west|forest|interest|harvest|chest|quest|nest|pest|vest|honest|modest)"
                          r"[a-z]{2,}est\b|\b(?:most|least)\b",
                          re.IGNORECASE)


def _sizes(text: str) -> set[tuple[str, str]]:
    return {(n, m.group(2).lower()) for m in _SIZE.finditer(text) for n in numbers(m.group(1))}


@dataclass
class _Said:
    """What has to be found for one sentence."""
    text: str
    low: str
    terms: frozenset[str]
    numbers: list[Quantity]
    words: set[str]                  # names, codes and whole names such as "skerry 14", lower-cased
    tokens: frozenset[str] = frozenset()
    slots: list[tuple[Quantity, Slot, str]] = field(default_factory=list)  # with the part of the sentence
    names: list[tuple[str, tuple[str, ...], frozenset[str]]] = field(default_factory=list)  # name, sort, words about it

    def part(self, q: Quantity) -> tuple[str, frozenset[str]]:
        """The part of the sentence a number stands in, and the words that say what it is the value of."""
        slot, part = next(((slot, part) for x, slot, part in self.slots if x == q), (Slot(self.tokens, self.tokens), self.text))
        few = sum(1 for w in slot.own if w[0] not in "@~^#") < 2
        when = {w for w in self.tokens | frozenset().union(*map(_marks, self.numbers)) if w[0] == "^"} - _marks(q)
        return part, slot.wide if few or refers_back(part) else slot.own | when if len(when) == 1 else slot.own

    def clause_of(self, word: str) -> str:
        return next((self.text[a:b] for a, b in clauses(self.text) if word in self.text[a:b].lower()), self.text)


class Verifier:
    def __init__(self, question: str, sources: list[Source], *, earlier: str = "") -> None:
        """``earlier``: previous user questions of the conversation; they name the subject of a follow-up."""
        self.sources = sources
        self.question = question
        asked = f"{question}\n{earlier}"
        texts = [s.usable_text for s in sources]
        self._all_low = "\n".join(f"{s.usable_text}\n{s.about}" for s in sources).lower()
        self._all_terms: frozenset[str] = frozenset().union(*(terms(s.usable_text) | terms(s.about) for s in sources))
        self._all_num: set[str] = set().union(*(numbers(t) for t in texts), *(numbers(s.about) for s in sources))
        # Words that the sources write only with a capital, wherever they stand: names.
        lower = set(re.findall(r"\b[a-zà-öø-ÿ]{3,}", "\n".join(texts)))
        self._proper = {w for s, t in zip(sources, texts, strict=True) for w in names(t) | names(s.about)} - lower
        # The first name of "Ines Harrow", if it only ever starts a sentence.
        self._proper |= {a.lower() for t in texts for a, b in re.findall(r"\b([A-Z][\w'’-]+) (?=([A-Z][\w'’-]+))", t)
                         if b.lower() in self._proper and a.lower() not in STOP and a.lower() not in COMMON_CAPS} - lower
        # Things told apart by a number: {"skerry": {"skerry 11", "skerry 14"}}.
        self._series: dict[str, set[str]] = {}
        for x in [*texts, *(s.about for s in sources), asked]:
            for v in _series_names(x):
                self._series.setdefault(v.split(" ")[0], set()).add(v)
        # "Plot 7 is free; plot 12 is not": the noun of such a name can be written small elsewhere. A word that ends like a
        # verb or plural ("Seats 40", "it seats 12") does not name one thing.
        nouns = [w for w in self._series if len(w) > 2 and not re.search(r"[^su]s$", w)]
        self._small = re.compile(rf"\b((?i:{'|'.join(map(re.escape, sorted(nouns, key=len, reverse=True)))})) (\d{{1,4}}[A-Za-z]?|[A-Z])\b{_NO_UNIT}") \
            if nouns else None
        if self._small:
            for x in [*texts, *(s.about for s in sources), asked]:
                for m in self._small.finditer(x):
                    self._series[m.group(1).lower()].add(m.group(0).lower())
        self._q_of: dict[int, tuple[Quantity, ...]] = {}
        self._own_of: dict[int, str] = {}
        self._slots_of: dict[int, list[tuple[Quantity, Slot]]] = {}
        self._relative_of: dict[int, list[tuple[Quantity, Slot]]] = {}
        self._names_of: dict[int, list[tuple[str, tuple[str, ...], Slot]]] = {}
        self._keys_of: dict[int, set[str]] = {}
        self._checked: dict[tuple[str, tuple[int, ...]], tuple[Any, ...]] = {}
        self._sorted: dict[tuple[str, tuple[str, ...]], list[tuple[str, Slot]]] = {}
        self._whole_of: dict[int, frozenset[str]] = {}
        self._document: dict[str, list[tuple[Source, Passage]]] = {}
        self._others: dict[tuple[str, Quantity], list[tuple[Quantity, Slot]]] = {}
        self._known = [q for s in sources for p in s.passages for q in self._quantities(p)]
        self._known += [q for s in sources for q in self.quantities(f"{s.title} . {s.symbol}")]

        # In how many passages a word stands: "showers" tells more than "hut" about where to look.
        self._found_in = Counter(w for s in sources for p in s.passages for w in p.terms)

        self.q_numbers = self.quantities(asked)
        self._q_raw = set(numbers(asked))
        # "And the Skerry 11?" is about the Skerry 11 alone, whatever was asked before.
        subject_text = question if names(question) or identifiers(question) else asked
        self.q_words = set(names(subject_text) | identifiers(subject_text))
        self.q_terms = terms(asked)
        self._asked = self._tok(subject_text) - ASKING
        # "The 2.7 m oars": a size the sources know is part of the subject as well.
        self.sizes = {(n, u) for n, u in _sizes(question) if (n, u) in _sizes("\n".join(texts))}
        self._units_of: dict[int, frozenset[tuple[str, float]]] = {}
        # "What does 404 mean?"
        self.codes = frozenset(_NUMERIC_CODE.findall(question))
        self._mentions: dict[tuple[str, ...], list[tuple[Source, Passage]]] = {}
        # The subject: names and codes from the question that the sources know. A number right after a name
        # ("Skerry 14") is part of the name.
        self.subject = {w for w in self.q_words if self._has_word(self._all_low, w)}
        self.variants = {f"{a.lower()} {b.lower()}" for a, b in
                         re.findall(r"\b([A-Z][\w-]+) (\d+[A-Za-z]?|[A-Z])\b", subject_text) if a.lower() not in STOP
                         and a.lower() not in COMMON_CAPS} | self._series_in(subject_text)

    # -- reading --------------------------------------------------------------------------------------------------
    @staticmethod
    def _has_word(hay: str, word: str) -> bool:
        if word not in hay:  # faster
            return False
        edge = r"[^\W_]" if word.isalpha() else r"\w"  # "ttl" is in ``ttl_minutes``
        return re.search(rf"(?<!{edge}){re.escape(word)}(?:s|'s)?(?!{edge})", hay) is not None

    def quantities(self, text: str, hint: str = "") -> tuple[Quantity, ...]:
        """Quantities without the numbers that belong to a name ("Skerry 14")."""
        return quantities(self._hidden(text), hint)

    def _series_in(self, text: str) -> set[str]:
        """The numbered things that a text names, also in small letters."""
        found = {v for v in _series_names(text) if v in self._series.get(v.split(" ")[0], ())}
        return found | {m.group(0).lower() for m in self._small.finditer(text)} if self._small else found

    def _hidden(self, text: str) -> str:
        text = _SERIES.sub(lambda m: hide_digits(m) if m.group(0).lower() in self._series.get(m.group(1).lower(), ())
                           else m.group(0), text)
        return self._small.sub(hide_digits, text) if self._small else text

    def _quantities(self, p: Passage) -> tuple[Quantity, ...]:
        if id(p) not in self._q_of:
            self._q_of[id(p)] = tuple(q for h, c in p.cells for q in self.quantities(c, h)) if p.cells else self.quantities(p.text)
        return self._q_of[id(p)]

    def _own(self, s: Source, p: Passage) -> str:
        """What the passage says itself, with its heading, table header and the document's title; lower-cased."""
        if id(p) not in self._own_of:
            self._own_of[id(p)] = f"{p.text}\n{p.head}\n{p.header}\n{s.about}".lower()
        return self._own_of[id(p)]

    def _read(self, plain: str) -> _Said:
        words = set(identifiers(plain)) | set(names(plain))
        first = re.match(r"\W*([A-Z][\w'’-]+)", plain)  # a name at the start of a sentence looks like any other word there
        if first and first.group(1).lower() in self._proper:
            words.add(first.group(1).lower())
        words |= self._series_in(plain)
        found_q = self.quantities(plain)
        rest = without_values(self._hidden(plain), found_q)
        words -= identifiers(plain) - identifiers(show_digits(rest))  # "MB"
        said = _Said(plain, plain.lower(), terms(rest) - _TIME_WORDS, list(found_q), words, self._tok(plain))
        if len(said.numbers) + len(words) > MAX_FACTS:
            return said  # is not checked
        shown = show_digits(readable(self._hidden(plain)))
        parts, _ = self._parts(shown, said.numbers)
        said.slots = [(q, slot, shown[a:b]) for (q, slot), (a, b) in zip(self._slots_in(plain), parts, strict=True)]
        found = self._names_in(plain)
        for (at, name, sort), (a, b) in zip(found, segments(plain, [x[0] for x in found]), strict=True):
            own = self._tok(plain[a:b]) | frozenset().union(*(_marks(q) for q in self.quantities(plain[a:b])))
            own = own if len(own) > 2 else said.tokens | frozenset().union(*(_marks(q) for q in said.numbers))
            said.names.append((name, sort, own - self._tok(plain[slice(*at)]) - {f"={name}"}))
        return said

    def _other_size(self, text: str) -> str:
        """A size in the claim that differs from the one asked about ("2.4 m" for a question about the 2.7 m oars)."""
        said = _sizes(text)
        for n, u in sorted(self.sizes):
            others = sorted(x for x, v in said if v == u and x != n)
            if others and (n, u) not in said:
                return f"{others[0]} {u}, the question is about {n} {u}"
        return ""

    def _bridge(self, p: Passage, claim: str, miss: list[str]) -> tuple[Source, Passage] | None:
        """For evidence in two steps ("HL-5032 comes from Larch Ledger", "Larch Ledger belongs to Team Sedge"): a passage
        that links everything ``p`` does not mention to a full name or code which both the claim and ``p`` mention."""
        links = [w for w in _full_names(claim) if self._has_word(p.near_low, w)]
        key = tuple(miss)
        if key not in self._mentions:
            self._mentions[key] = [(s1, p1) for s1 in self.sources for p1 in s1.passages
                                   if all(self._has_word(p1.low, m) for m in miss)]
        return next(((s1, p1) for s1, p1 in self._mentions[key] if p1 is not p
                     and any(self._has_word(p1.low, w) for w in links)), None)

    def missing_terms(self) -> list[str]:
        """Names, codes and variants in the question that no source contains."""
        out = [w for w in sorted(self.q_words) if not self._has_word(self._all_low, w)]
        return out + [v for v in sorted(self.variants) if not self._has_word(self._all_low, v)
                      and not any(v.startswith(w) for w in out)]

    def _rival(self, p: Passage, word: str, said: str) -> str:
        """Another thing of the same sort that ``p`` is about, while it does not mention ``word`` itself ("Skerry 11" for
        "skerry 14", another name at the start of the sentence for a name). ``said``: things that are no surprise."""
        base = word.split(" ")[0]
        if " " in word:
            others = {v for v in self._series.get(base, ()) if v != word and self._has_word(p.low, v)}
        elif re.search(r"\d", word):
            shape = re.sub(r"\d+", "#", word)
            others = {w for w in identifiers(p.text) if w != word and re.sub(r"\d+", "#", w) == shape}
        else:
            lead = _LEAD.match(p.text) if not p.header else None
            found = [w for w in lead.group(1).lower().split() if w not in STOP] if lead else []
            others = {" ".join(found)} if any(w in self._proper for w in found) and word not in found else set()
        return next((o for o in sorted(others) if not any(self._has_word(said, w) for w in o.split())
                     or " " in word and not self._has_word(said, o)), "")

    def about_another(self, p: Passage) -> bool:
        """Is ``p`` about another code or number of a series than the question ("HL-4042" for "HL-4092")? Of names in
        general it says nothing: "Perran will ask for 1,250 pounds" can be about the company in the question."""
        if self.codes and self.codes.isdisjoint(numbers(f"{p.near} {p.head}")):
            return True
        asked = [w for w in self.subject | self.variants if re.search(r"\d", w) and self._has_word(self._all_low, w)]
        return not any(self._has_word(p.low, w) for w in asked) and any(self._rival(p, w, self.question.lower()) for w in asked)

    def of_other_name(self, p: Passage) -> bool:
        """Does ``p`` state a measure of one name, while another passage states the same sort for the name in the question?
        "How heavy is the Heron?": "The Plover weighs 58 kg." """
        kinds = {sort_of(q) for q in self._quantities(p) if q.kind}
        return bool(kinds) and any(
            not self._has_word(p.low, w) and self._rival(p, w, self.question.lower())
            and any(self._has_word(x.low, w) and kinds & {sort_of(q) for q in self._quantities(x)} for s in self.sources for x in s.passages)
            for w in self.subject if not re.search(r"\d", w))

    def unbound(self, s: Source, p: Passage, said: _Said | None = None) -> list[str]:
        """Parts of the asked subject that the passage is not about: neither it nor its surroundings mention them, or they
        do and the passage itself names something else of that sort. If the claim names some of them, only those count."""
        hay, own = f"{p.near}\n{s.about}\n".lower(), self._own(s, p)
        subject = [v for v in sorted(self.variants) if self._has_word(self._all_low, v)]
        subject += [w for w in sorted(self.subject) if not any(w in v for v in subject)]
        if said:
            named = [w for w in subject if self._has_word(said.low, w)]
            subject = named if named or self._other_subject(said, subject) else subject
        no_surprise = f"{self.question}\n{said.low if said else ''}".lower()
        return [w for w in subject if not self._has_word(own, w)
                and (not self._has_word(hay, w) or self._rival(p, w, no_surprise))]

    def _other_subject(self, said: _Said, subject: list[str]) -> bool:
        """The sentence itself says that it is about another one of the things asked about ("The Skerry 11 weighs 58 kg").
        Not for names in general: "Larch Gateway belongs to Team Reed" would read as the answer about the asked code."""
        return any(self._has_word(said.low, v) for w in subject for v in self._series.get(w.split(" ")[0], ()))

    # -- what a value is about ------------------------------------------------------------------------------------
    def _tok(self, text: str) -> frozenset[str]:
        """Words with codes and whole names ("skerry 14")."""
        low = text.lower()
        return tokens(text) | identifiers(text) | {f"={v}" for v in self._series_in(text) if self._has_word(low, v)}

    def _parts(self, shown: str, qs: list[Quantity] | tuple[Quantity, ...]) -> tuple[list[tuple[int, int]], list[tuple[Quantity, tuple[int, int]]]]:
        """The part of a sentence that belongs to each value, and the values given relative to one of them with their parts:
        "members pay 60 euros, students half of that" says nothing about 60 euros for students."""
        spans, relative = [q.span for q in qs], []
        for m in _RELATIVE.finditer(shown):
            i = next((i for i, q in enumerate(qs) if q.span[0] >= m.end()), len(qs))
            earlier = [q for q in reversed(qs[:i]) if q.span[1] <= m.start()]  # not the 3 of "three times as long"
            before = next((q for q in earlier if q.kind), earlier[0] if earlier else None)
            told = i < len(qs) and not self._content(shown[m.end():qs[i].span[0]])
            if told:  # "half of that (4 euros)", "twice the price, 16 euros": the amount itself follows
                spans[i] = (m.start(), spans[i][1])
            elif before and not isinstance(before.value, Date | str) and self._content(shown[before.span[1]:m.start()]):
                relative.append((replace(before, raw=" ".join(m.group(0).split()), span=m.span()), m.span()))
        order = sorted([*spans, *(at for _, at in relative)])
        part = dict(zip(order, segments(shown, order), strict=True))
        return [part[x] for x in spans], [(q, part[at]) for q, at in relative]

    @staticmethod
    def _content(between: str) -> bool:
        return bool(terms(between) - _TIME_WORDS or weekdays(between))

    def _slots_in(self, text: str, around: frozenset[str] = frozenset(),
                  others: list[tuple[Quantity, Slot]] | None = None) -> list[tuple[Quantity, Slot]]:
        """Every quantity of a sentence with the words that belong to it. ``others`` receives those given relative to one."""
        qs = self.quantities(text)
        if not qs:
            return []
        shown = show_digits(readable(self._hidden(text)))
        blank = list(shown)
        for q in qs:
            blank[slice(*q.span)] = " " * (q.span[1] - q.span[0])
        rest = "".join(blank)
        if len(qs) > MAX_FACTS:  # data, not a sentence
            return [(q, Slot(w, w | around)) for q in qs for w in [self._tok(rest[max(0, q.span[0] - 80):q.span[1] + 80])]]
        marks = [_marks(q) for q in qs]
        out = []
        parts, relative = self._parts(shown, qs)
        if others is not None:
            others += [(q, Slot(own, own | self._tok(rest[:a]) | around)) for q, (a, b) in relative for own in [self._tok(rest[a:b])]]
        for i, (q, (a, b)) in enumerate(zip(qs, parts, strict=True)):
            near = frozenset().union(*(m for j, m in enumerate(marks) if j != i and a <= qs[j].span[0] < b))
            own = self._tok(rest[a:b]) | near
            if a and len(terms(rest[a:q.span[0]])) < 2:  # "Backups are written at 01:15 and kept for 35 days": who or what?
                own |= subject(rest[rest.rfind(";", 0, a) + 1:a])
            if was_changed(rest[a:q.span[0]]):
                own |= {"~former"}
            # What stands before the part counts for it, too ("9 hours, or 14 in eco mode"), what follows does not.
            before = self._tok(rest[:a]).union(*(m for j, m in enumerate(marks) if qs[j].span[0] < a))
            out.append((q, Slot(own, own | before | around)))
        return out

    def _around(self, s: Source, p: Passage) -> frozenset[str]:
        out = self._tok(p.head) | self._tok(s.about)
        return out | self._tok(p.near) if refers_back(" ".join(p.text.split()[:4])) else out

    def _slots(self, s: Source, p: Passage) -> list[tuple[Quantity, Slot]]:
        if id(p) not in self._slots_of:
            around = self._around(s, p)
            if p.cells:
                heads = [self._tok(h) | frozenset().union(*(_marks(q) for q in self.quantities(h))) for h, _ in p.cells]
                cells = [(self.quantities(c, h), self._tok(c)) for h, c in p.cells]
                marks = [frozenset().union(*(_marks(q) for q in qs)) for qs, _ in cells]
                row = frozenset().union(*(t for _, t in cells), *marks) | around
                label = cells[0][1] | marks[0]
                out = []
                for i, (qs, t) in enumerate(cells):
                    # A row's first cell is what the row is about, so the whole row belongs to a value there.
                    own = heads[i] | t | (label if i else row - around)
                    out += [(q, Slot(own - _marks(q), (own | row) - _marks(q))) for q in qs]
            else:
                self._relative_of[id(p)] = []
                out = self._slots_in(p.text, around | self._tok(p.header), self._relative_of[id(p)])
            self._slots_of[id(p)] = out
        return self._slots_of[id(p)]

    def _names_in(self, text: str) -> list[tuple[tuple[int, int], str, tuple[str, ...]]]:
        """(position, name, sort) of the names in a text. Only names of one sort can be taken for each other: numbered
        things of one series, codes of one pattern, places after "in" or "from", and all others."""
        out = []
        for m in _PHRASE.finditer(text):
            words = list(re.finditer(r"\S+", m.group(0)))
            while words and (w := words[0].group(0).lower()) and (w in STOP or w in COMMON_CAPS):
                words.pop(0)
            if not words:
                continue
            a, b = m.start() + words[0].start(), m.end()
            name = text[a:b].lower().rstrip(".,;:'’")
            series = sorted(self._series_in(text[a:b]))
            if series:
                out.append(((a, b), series[0], ("series", series[0].split(" ")[0])))
            elif any(w in self._proper for w in re.findall(r"[^\W\d_][\w'’-]*", name)):
                place = re.search(r"\b(?:in|at|from|to|near|via|into|between|on)\s+(?:the\s+)?$", text[max(0, a - 16):a], re.IGNORECASE)
                out.append(((a, b), name, ("place" if place else "name",)))
        if self._small:
            taken = [x[0] for x in out]
            out += [(m.span(), m.group(0).lower(), ("series", m.group(1).lower())) for m in self._small.finditer(text)
                    if not any(a < m.end() and m.start() < b for a, b in taken)]
        for w in identifiers(text):
            if re.search(r"\d", w) and (at := text.lower().find(w)) >= 0:
                out.append(((at, at + len(w)), w, ("code", re.sub(r"\d+", "#", w))))
        return sorted(out)

    def _name_slots(self, s: Source, p: Passage) -> list[tuple[str, tuple[str, ...], Slot]]:
        if id(p) not in self._names_of:
            around = self._around(s, p)
            numbers_ = frozenset().union(*(_marks(q) for q in self._quantities(p)))
            out = []
            if p.cells:
                row = frozenset().union(*(self._tok(h) | self._tok(c) for h, c in p.cells)) | numbers_
                label = self._tok(p.cells[0][1])
                for i, (h, c) in enumerate(p.cells):
                    for _, name, sort in self._names_in(c):
                        mine = self._tok(name) | {f"={name}"}
                        own = row if i == 0 else self._tok(h) | label | self._tok(c)
                        out.append((name, ("cell", str(i), *sort), Slot(own - mine, (own | row | around) - mine)))
            else:
                found = self._names_in(p.text)
                for (at, name, sort), (a, b) in zip(found, segments(p.text, [x[0] for x in found]), strict=True):
                    mine = self._tok(p.text[slice(*at)]) | {f"={name}"}
                    own = self._tok(p.text[a:b]) | frozenset().union(*(_marks(q) for q in self.quantities(p.text[a:b])))
                    out.append((name, sort, Slot(own - mine, (own | self._tok(p.text[:a]) | around) - mine)))
                if not found and p.head:  # "## Ines Harrow" / "Runs the workshop."
                    everything = self._tok(p.text) | numbers_ | around
                    out += [(name, sort, Slot(everything, everything)) for _, name, sort in self._names_in(p.head)]
            self._names_of[id(p)] = out
        return self._names_of[id(p)]

    def _same_document(self, s: Source) -> list[tuple[Source, Passage]]:
        key = s.document_id or s.path or str(s.n)
        if key not in self._document:
            self._document[key] = [(x, p) for x in self.sources if (x.document_id or x.path or str(x.n)) == key
                                   for p in x.passages if not p.text.lstrip().startswith("#")]
        return self._document[key]

    def _other_names(self, s: Source, sort: tuple[str, ...]) -> list[tuple[str, Slot]]:
        """All names of one sort in the document, wherever they stand."""
        key = (s.document_id or s.path or str(s.n), sort)
        if key not in self._sorted:
            self._sorted[key] = [(n, slot) for x, y in self._same_document(s) for n, k, slot in self._name_slots(x, y)
                                 if k[-len(sort):] == sort][:MAX_RIVALS]
        return self._sorted[key]

    def _agrees(self, q: Quantity, x: Quantity, s: Source, p: Passage) -> bool:
        """The same quantity, including what it is counted per."""
        if not same(q, x, p.terms):
            return False
        return not q.per or q.per == x.per or (not x.per and (
            q.per in per_words(f"{p.text} {p.header} {p.head} {s.about}") or q.per in p.terms))

    def _other_values(self, s: Source, q: Quantity) -> list[tuple[Quantity, Slot]]:
        key = (s.document_id or s.path or str(s.n), replace(q, span=(0, 0)))
        if key not in self._others:
            found = [(y, slot) for x, p in self._same_document(s) for y, slot in self._slots(x, p)
                     if comparable(q, y) and not self._agrees(q, y, x, p)]
            found += [(y, slot) for _, p in self._same_document(s) for y, slot in self._relative_of.get(id(p), ()) if comparable(q, y)]
            self._others[key] = found[:MAX_RIVALS]
        return self._others[key]

    @staticmethod
    def _keys(q: Quantity) -> set[str]:
        """Two quantities that are the same, or almost, have one of these in common. Most passages have none of them,
        which is quicker to see than to compare every value with every other."""
        if isinstance(q.value, Date):
            return {f"month {q.value.month}"}
        if isinstance(q.value, str):
            return {q.raw, q.value}
        factor = {"cent": 0.01}.get(q.kind, 1.0)
        return {q.raw, f"{q.value * factor:.5g}"}

    def _passage_keys(self, s: Source, p: Passage) -> set[str]:
        if id(p) not in self._keys_of:
            found = (*self._quantities(p), *self.quantities(f"{p.header}\n{p.head}"))
            years = {str(x.value.year) for x in found if isinstance(x.value, Date)}
            self._keys_of[id(p)] = years.union(numbers(f"{p.near} {s.about}"), *(self._keys(x) for x in found))
        return self._keys_of[id(p)]

    # -- does this passage state it? ------------------------------------------------------------------------------
    def _states_number(self, s: Source, p: Passage, q: Quantity, said: _Said) -> str | None:
        """None: the passage does not have this quantity. "": it states it. Otherwise: why it does not."""
        if self._keys(q).isdisjoint(self._passage_keys(s, p)):
            return None
        have = self._slots(s, p)
        xs = [(x, slot) for x, slot in have if self._agrees(q, x, s, p)]
        if not xs:
            if other := next((x for x, _ in have if x.per and same(q, x, p.terms)), None):
                return f"source {s.n} gives {q.raw} per {other.per}"
            context = numbers(f"{p.head} {p.header} {s.about}")
            # The year of a neighbouring sentence only tells when something else was so ("In 2022 it sold 400").
            year = is_year(q) and (any(isinstance(x.value, Date) and str(x.value.year) == q.raw for x, _ in have) or (
                q.raw in numbers(p.near) and refers_back(p.text)
                and any(not is_year(o) and any(same(o, x, p.terms) for x, _ in have) for o in said.numbers)))
            named = not q.kind and q.raw in context or any(same(q, x) for x in self.quantities(f"{p.header}\n{p.head}"))
            return "" if year or named else None
        part, words = said.part(q)
        for w in sorted(w for w in said.words if self._has_word(part.lower(), w)):
            if not self._has_word(self._own(s, p), w) and (other := self._rival(p, w, part.lower())):
                return f"source {s.n} gives {q.raw} for {other}"
        if not q.ranged and (column := self._wrong_column(p, q, said)):
            return f"source {s.n} gives {q.raw} for {column}"
        if q.kind and not any(x.kind for x, _ in xs) and (
                not unit_given(q, units_in(f"{p.text}\n{p.header}"), self._units(s) | units_in(self.question), f"{p.text} {p.head}")
                or not q.per and sort_of(q) != "money" and all(x.per for x, _ in xs)):  # "6 requests per hour" are no 6 minutes
            return f"source {s.n} gives {q.raw} without a unit"
        dates = {w for w in words if w[0] == "^"}
        if dates and q.kind != "date" and not is_year(q):
            theirs = [{w for w in slot.wide if w[0] == "^"} for _, slot in xs]
            if all(t and not t & dates for t in theirs):
                return f"source {s.n} gives {q.raw} for {', '.join(sorted(theirs[0]))}".replace("^", "")
        if all(self._about_another(s, p, part, said, x) for x, _ in xs):
            other = self._about_another(s, p, part, said, xs[0][0])
            return f"source {s.n} gives {q.raw} for {other}"
        rivals = self._other_values(s, q)
        if q.ranged:  # "open from 9:00 to 17:00": the other end is no contradiction
            rivals = [(y, slot) for y, slot in rivals if not any(o.ranged and same(o, y) for o in said.numbers)]
        # Values that the sentence states as well can only have been mixed up; what stands next to each decides.
        listed = [slot for y, slot in rivals if any(same(o, y) for o in said.numbers if o != q)]
        others = [slot for y, slot in rivals if not any(slot is x for x in listed)]
        beside = next((slot.own for x, slot, _ in said.slots if x == q), words)
        why = ""
        for _, mine in xs:
            better = beaten(mine, others, words, self._asked) or beaten(mine, listed, beside, frozenset())
            if better is None:
                return ""
            why = next(y.raw for y, slot in rivals if slot is better)
        return f"source {s.n} gives {why} for this, not {q.raw}"

    def _units(self, s: Source) -> frozenset[tuple[str, float]]:
        """The units that a document names; often once for all its numbers ("Prices are in dollars")."""
        if id(s) not in self._units_of:
            self._units_of[id(s)] = units_in(f"{s.about}\n{s.text}")
        return self._units_of[id(s)]

    def _about_another(self, s: Source, p: Passage, part: str, said: _Said, x: Quantity) -> str:
        """The passage begins with what it is about ("Lunch costs 6 euros"). Is that neither in the sentence nor in the
        question, while the sentence is about something that this passage does not mention but another one does?"""
        text = p.text if p.cells else readable(p.text)
        start = 0 if p.cells else text.rfind(";", 0, x.span[0]) + 1  # "Entry is free for children; adults pay 4 euros."
        text = text[start:]
        if not p.cells and refers_back(" ".join(text.split()[:4])):
            return ""
        theirs = self._tok(p.cells[0][1]) if p.cells else subject(text)
        theirs = theirs - UNIT_WORDS or theirs  # HEARTBEAT_SECONDS = 15
        mine = (subject(part) or subject(said.text)) - UNIT_WORDS  # "33 pounds"
        if not theirs or not mine or theirs & (said.tokens | self._asked) or not mine & self._all_terms:
            return ""
        return "" if mine & (terms(text) | terms(f"{p.head} {p.header} {s.about}")) else " ".join(text.split()[:4]).strip(" |") + " …"

    def _states_word(self, s: Source, p: Passage, w: str, said: _Said) -> str | None:
        """The same for a name or code."""
        if w not in self._own(s, p) and w not in p.near_low:
            return None
        clause = said.clause_of(w)
        if not self._has_word(self._own(s, p), w):
            # The line of code next to a name belongs to it, a sentence only if it says so ("It weighs 84 kg").
            if not self._has_word(p.near_low, w) or (s.is_prose and not refers_back(p.text)):
                return None
            if other := self._rival(p, w, clause.lower()):
                return f"source {s.n} says this about {other}, not about {w}"
        name, sort, words = next(((n, k, t) for n, k, t in said.names if w == n or self._has_word(n, w)), ("", (), frozenset()))
        if not name:
            return ""
        slots = self._name_slots(s, p)
        mine = [slot for n, _, slot in slots if self._has_word(n, w) or self._has_word(name, n)]
        if not mine:
            whole = self._tok(p.text) | frozenset().union(*(_marks(q) for q in self._quantities(p)))
            mine = [Slot(whole, whole | self._around(s, p))]
        low, why = clause.lower(), ""
        for m in mine:
            better = next((n for n, slot in self._other_names(s, sort) if beats(slot, m, words, frozenset()) and not (
                self._has_word(n, name) or self._has_word(name, n) or self._has_word(low, n)
                or set(n.split()) <= set(name.split()))), "")  # "Dr Quill", "Dr Nerys Quill"
            if not better:
                return ""
            why = better
        return f"source {s.n} says this about {why}, not about {w}"

    def _wrong_column(self, p: Passage, q: Quantity, said: _Said) -> str:
        """In a table row: the header of the value's column, if the claim or the question names another column."""
        if len(p.cells) < 3:
            return ""
        cells = [self.quantities(c, h) for h, c in p.cells]
        at = [i for i, xs in enumerate(cells) if any(same(q, x, p.terms) for x in xs)]
        if not at or at == [0]:
            return ""
        value = next(x for x in cells[at[-1]] if same(q, x, p.terms))
        # "6 oars of 2.7 m in stock": the column "Stock" has no lengths, so it does not compete for the 2.7 m.
        rivals = {i for i, xs in enumerate(cells) if i and (i in at or any(comparable(value, x) for x in xs))}
        if any(rhythm(p.cells[i][1]) for i in at) or re.search(r"\bevery\b", p.cells[at[-1]][1], re.IGNORECASE):
            rivals |= {i for i, (_, c) in enumerate(p.cells) if i and rhythm(c)}  # "every three months | every month"
        rivals |= {i for i, (_, c) in enumerate(p.cells) if i and _NOTHING.fullmatch(c.strip())}
        part = said.part(q)[0]
        mine, theirs = terms(part) & _PERIODS, [terms(p.cells[i][0]) & _PERIODS for i in at]
        if mine and all(theirs) and not any(mine & t for t in theirs):  # "for a week" and the column "Weekend"
            return p.cells[at[-1]][0]
        return self._not_named(p, at, rivals, part, said.text)

    def _not_named(self, p: Passage, at: list[int], rivals: set[int], *texts: str) -> str:
        """The header of the columns ``at``, if a text (or else the question) names another one of ``rivals`` instead."""
        for text in (*texts, f"{self.question}\n{texts[-1]}"):
            found: set[int] = set()
            have, nums = terms(text) | identifiers(text), numbers(text)
            for i in sorted(rivals, key=lambda i: -len(p.cells[i][0])):
                h = p.cells[i][0]
                ht, hn = terms(h) | identifiers(h), numbers(h)
                if (ht or hn) and hn <= nums and all(x in have or any(_alike(x, y) for y in have) for x in ht):
                    found.add(i)  # "Meadow Plus" does not name the column "Meadow" as well
                    text = re.sub(rf"(?<!\w){re.escape(h)}(?!\w)", " ", text, flags=re.IGNORECASE)
                    have, nums = terms(text) | identifiers(text), numbers(text)
                    if len(found) >= MAX_COLUMNS:
                        break
            if found:
                return "" if found & set(at) else p.cells[at[-1]][0]
        return ""

    def _best(self, said: _Said, todo: list[Quantity], words: set[str], cited: list[int], skip: list[Passage],
              problems: list[str], bridges: dict[int, tuple[Source, Passage]],
              ) -> tuple[Source, Passage, list[Quantity], set[str]] | None:
        """The passage that carries most of the claim, and which of its facts it carries.

        Passages that have the facts but state them about something else are not evidence; why is added to
        ``problems``.
        """
        best: tuple[float, Source, Passage, list[Quantity], set[str]] | None = None
        n = len(said.terms) or 1
        for s in self.sources:
            about = terms(s.about)
            for p in s.passages:
                if p in skip:
                    continue
                got_n, got_w = [], set()
                for q in todo:
                    if (why := self._states_number(s, p, q, said)) == "":
                        got_n.append(q)
                    elif why:
                        problems.append(why)
                for w in sorted(words):  # the reasons are the same words every time
                    if (why := self._states_word(s, p, w, said)) == "":
                        got_w.add(w)
                    elif why:
                        problems.append(why)
                if (todo or words) and not got_n and not got_w:
                    continue
                miss = self.unbound(s, p, said)
                if miss and not (got_n or got_w):  # only words: about what the sentence itself names, if it names something
                    miss = [w for w in miss if self._has_word(said.low, w)]
                if miss:
                    if link := self._bridge(p, said.text, miss):
                        bridges[id(p)] = link
                    else:
                        problems.append(f"source {s.n} does not state this about {', '.join(miss)}")
                        continue
                rank = (3.0 * len(got_n) + 2.0 * len(got_w) + (0.75 if s.n in cited else 0.0)
                        + len(said.terms & (p.near_terms | about)) / n
                        + 0.5 * sum(1 + 0.5 / self._found_in[w] for w in said.terms & p.terms) / n)
                if best is None or rank > best[0]:
                    best = (rank, s, p, got_n, got_w)
        return best[1:] if best else None

    def _absent(self, said: _Said, plain: str) -> tuple[list[Quantity], list[str], list[str]]:
        """(quantities to look for, facts that no source has, facts that only the question has)."""
        results, operands = _arithmetic_facts(plain, self._all_num | self._q_raw)
        flat = plain_numbers(plain)
        todo: list[Quantity] = []
        absent: list[str] = []
        assumed: list[str] = []
        for q in said.numbers:
            asked = any(same(q, x) for x in self.q_numbers)
            if q.mild and not any(x.word == q.word and not x.mild for x in self._known):
                continue
            if q.raw in results or (asked and (q.raw in operands or re.search(_DENIED + re.escape(q.raw), flat, re.IGNORECASE))):
                continue
            year = is_year(q) and q.raw in self._all_num
            if year or any(same(q, x, self._all_terms) for x in self._known):
                todo.append(q)
            else:
                (assumed if asked else absent).append(q.raw if q.raw not in self._all_num or not q.kind else f"{q.raw} ({q.kind})")
        # Names and codes count even if they are repeated from the question: an answer about something that the sources
        # never mention cannot come from them.
        named = said.words | {w for w in self.q_words if self._has_word(said.low, w)}
        absent += sorted(w for w in named if not self._has_word(self._all_low, w))
        first = re.match(r"\W*([A-Z][a-zà-öø-ÿ]{2,})(?=[\s'’])", plain)
        if first and not absent:
            w = first.group(1)
            if w.lower() not in STOP and w.lower() not in COMMON_CAPS and not _ORDINARY.search(w) and w.lower() not in _PEOPLE \
                    and not terms(w) <= (self._all_terms | self.q_terms):
                assumed.append(w)
        return todo, absent, assumed

    def check_claim(self, c: Claim) -> None:
        plain = strip_markers(c.text)
        yes = _YES.match(plain)
        plain = plain[yes.end():] if yes and plain[yes.end():].strip() else plain
        code = c.text.startswith("```")
        said = self._read(plain)
        if code:
            said.words = set(identifiers(plain))
        elif not said.numbers and not said.words and (
                not said.terms or _FILLER.match(plain.strip(" \t-*#>|"))
                or (plain.lstrip().startswith("#") and not _VERB.search(plain))
                or (plain.rstrip().endswith(":") and said.terms <= self.q_terms | ASKING)):  # "The steps are:"
            return
        if not self.sources:
            c.status, c.issues = UNSUPPORTED, ["there are no sources"]
            return
        if len(said.numbers) + len(said.words) > MAX_FACTS:
            c.status, c.issues = UNCERTAIN, ["not checked: too many values in one sentence"]
            return
        other = self._other_size(plain)
        numbers_, absent, from_question = self._absent(said, plain)
        if absent or other:
            c.status = UNSUPPORTED
            c.issues.append("not in the sources: " + ", ".join(absent[:6]) if absent else f"states {other}")
            return

        words = said.words - self.q_words
        todo_n, todo_w = list(numbers_), set(words)
        used: list[tuple[Source, Passage]] = []
        cover_terms: set[str] = set()
        problems: list[str] = []
        bridges: dict[int, tuple[Source, Passage]] = {}
        while len(used) < 4 and (todo_n or todo_w or not used):  # facts may come from several passages
            found = self._best(said, todo_n, todo_w, c.cited, [p for _, p in used], problems, bridges)
            if found is None:
                break
            s, p, got_n, got_w = found
            used += [bridges[id(p)], (s, p)] if id(p) in bridges and bridges[id(p)] not in used else [(s, p)]
            todo_n = [q for q in todo_n if q not in got_n]
            todo_w -= got_w
            for s2, p2 in used:
                cover_terms |= p2.near_terms | terms(s2.about)
        # Words that name no topic of their own count if they match, and do not count against the sentence.
        about = {w for w in said.terms if w in cover_terms or w not in _SAYS_LITTLE}
        size = len(about) + len(numbers_)  # a value that the passage has is a match as well
        cover = (sum(1 for w in about if w in cover_terms or same_topic(w, cover_terms)) + len(numbers_)) / size if size else 1.0
        facts = bool(numbers_ or words)
        c.sources = [{"n": s.n, "by": "model" if s.n in c.cited else "application",
                      "quote": p.text.strip()[:300], "lines": s.lines(p)} for s, p in used]
        if todo_n or todo_w:
            c.status = UNSUPPORTED if problems else UNCERTAIN
            left = sorted({q.raw for q in todo_n} | todo_w)
            c.issues += list(dict.fromkeys(problems))[:2] or ["no single passage states all of this: " + ", ".join(left[:6])]
            if c.status == UNSUPPORTED:
                c.sources = []
            return
        if not used or cover < COVER_UNCERTAIN:
            c.status, c.sources = UNSUPPORTED, []
            c.issues.append("the sources do not talk about this")
            return
        here = frozenset().union(*(terms(f"{p.header} {p.text}") for _, p in used))
        assumed = sorted(w for w in (said.terms & self.q_terms) - self._all_terms - ASKING - _SAYS_LITTLE
                         if not same_topic(w, self._all_terms) and not any(_alike(w, x) for x in here))
        if assumed and cover < COVER_ASSUMED and len(assumed) >= 0.2 * size:
            from_question += assumed
        elif invented := [w for w in assumed if any(w in terms(t.split()[-1]) for rx in _TITLES for t in rx.findall(plain))]:
            from_question += invented  # a name that the sources do have, with a title that they do not give to anybody
        elif assumed and not words and _ASKS_NAME.search(self.question) and not _gives_names(plain, assumed):
            # "What is the name of the restaurant?" "The restaurant stops when the wind is strong": no name, and no source mentions a restaurant.
            # Without the question for a name this would also hit other words for the same: "traders" for "stallholders".
            from_question += assumed
        else:  # "Which plan is the cheapest?": that needs a comparison, which is not made here
            from_question += [w for w in assumed if re.search(rf"\b{w}\w*est\b|\b{w}\b(?<=est)", said.low)]
        days = weekdays(plain) - frozenset().union(*(weekdays(f"{p.text} {p.head} {p.header}") for _, p in used))
        doubt = ""
        new = sorted(w for w in said.terms - self._all_terms - self.q_terms - _SAYS_LITTLE if not same_topic(w, self._all_terms))
        # After the last value a new word is no other way to say it, but a detail ("rest for 12 hours in the fridge").
        tail = terms(without_values(plain, said.numbers)[said.numbers[-1].span[1]:]) & set(new) if said.numbers and not code else set()
        # Neither is one that says who somebody is ("the sculptor Edda Falk").
        tail |= {w for x in _DESCRIBED.findall(plain) for w in terms(x) & set(new)}
        # Nor is an added clause of which most is new ("..., which has a swimming pool, ...").
        if not code and (aside := aside_of(plain)):
            added = terms(aside.group(0)) - _SAYS_LITTLE
            have = frozenset().union(*(p.terms | terms(f"{p.head} {s.about}") for s, p in used)) | self.q_terms
            if any(len(added - p.terms) * 2 < len(added) and (p.near_terms if refers_back(p.text) else p.terms) & (said.terms - added)
                   for s in self.sources for p in s.passages):
                have |= added  # another passage says it
            if len(more := {w for w in added - have if not same_topic(w, have)}) * 2 > len(added):
                tail |= more
        if tail or len(new) > (MAX_NEW_WITH_FACTS if facts else MAX_NEW) * size:
            doubt = "not in the sources: " + ", ".join(new[:4])
        elif not code and (other := self._stitched(said, used) or self._other_row(said, used)
                                      or self._of_another_file(said, used)
                                      or self._said_of_another(said, used) or self._denied_elsewhere(said, used)):
            doubt = other
        elif not facts and not code and (loose := self._loose(said, used)):
            doubt = "said of something else: " + ", ".join(loose[:4])
        elif from_question:
            doubt = "taken from the question or added, not from the sources: " + ", ".join(from_question[:4])
        elif cover < (COVER_WITH_FACTS if facts else COVER_WITHOUT_FACTS):
            doubt = "only part of this sentence matches the sources"
        elif days:
            doubt = "the passage names other days"
        elif not code and (other := self._other_degree(plain, used)):
            doubt = other
        elif not code:
            # Of a table row, "no" in one column says nothing about the others.
            stated = [f"{h}: {c}" for _, p in used for h, c in p.cells[1:MAX_COLUMNS]] + [p.text for _, p in used if not p.cells]
            cell = next((h for _, p in used for h, c in p.cells[1:] if cell_disagrees(plain, h, c)), "")
            doubt = f"the table says otherwise in “{cell}”" if cell else contradiction(plain, " \n".join(stated)) or self._wrong_yes(yes, said)
        if doubt:
            c.status = UNCERTAIN
            c.issues.append(doubt)
            return
        c.status, c.used = SUPPORTED, used
        wrong = [n for n in c.cited if n not in {s.n for s, _ in used}]
        if wrong and facts:
            c.issues.append("supported by a different source than the one cited: " + ", ".join(map(str, wrong)))

    @staticmethod
    def _stitched(said: _Said, used: list[tuple[Source, Passage]]) -> str:
        """Is the sentence put together from passages that have nothing to do with each other?"""
        about = (said.terms - _SAYS_LITTLE - UNIT_WORDS) | identifiers(said.text)
        docs = [s.document_id or s.path or str(s.n) for s, _ in used]
        items = [(s, p) for s, p in used if ITEM.match(p.text) and not p.cells and s.is_prose]
        # Points of a list of which the sentence leaves out more than it takes: it is not about them.
        apart = [(s, p) for s, p in items if len(p.terms & about) * 2 < len(p.terms)]
        lists = re.search(r"[,;]|\band\b", said.low)
        if lists and len(apart) > 1:  # each part of the sentence from one point: "The pump cost 90 pounds and half plots stay at 32."
            pieces = [t for x in re.split(r"[,;]\s+(?:and\s+)?|\s+and\s+", said.text) if (t := terms(x) - _SAYS_LITTLE)]
            if len(pieces) > 1 and all(len(t) > 1 and any(len(t - p.terms) * 3 <= len(t) for _, p in items) for t in pieces):
                return ""
        if len(apart) > 1 or (apart and len(items) > 1 and not lists):
            return "it joins separate points of a list"
        for s, p in apart if not lists else ():
            rest = about - p.terms - terms(f"{p.head} {s.about}")
            if any(len(rest & x.terms) > 1 for x in s.passages if x is not p and x.head == p.head and ITEM.match(x.text)):
                return "it joins separate points of a list"
        if len(used) < 2:
            return ""
        for i, (s, p) in enumerate(used):
            text = p.text.lstrip()
            if text.startswith("#") and not p.cells and docs.count(docs[i]) == 1 and s.is_prose:
                return f"of source {s.n} only a heading fits"
            if _POINTS_BACK.match(text):  # "It takes about six minutes": what does?
                before = s.passages[:next(k for k, x in enumerate(s.passages) if x is p)]
                known = p.terms | terms(f"{p.head} {s.symbol}")
                while before:
                    known |= before[-1].terms
                    if not _POINTS_BACK.match(before.pop().text):
                        break
                # What the whole document is about connects nothing.
                if (own := about - terms(f"{s.path} {s.title}")) and not known & own:
                    return f"source {s.n} says this about something else"
        return ""

    def _of_another_file(self, said: _Said, used: list[tuple[Source, Passage]]) -> str:
        """The question is about the worker, the setting stands in the file of the gateway."""
        if len(used) != 1 or used[0][0].is_prose:
            return ""
        s, p = used[0]
        asked = (said.terms & self.q_terms) - terms(f"{s.about}\n{s.text}")
        other = next((x for x in self.sources if x is not s and asked & terms(x.about)), None)
        return f"source {s.n} does not mention {', '.join(sorted(asked & terms(other.about)))}" if other else ""

    def _other_row(self, said: _Said, used: list[tuple[Source, Passage]]) -> str:
        """Another row of the same table has the name that the sentence uses, the row relied on only a part of it:
        "Orwin ear drops" and "Orwin eye gel"."""
        for s, p in used if len(used) == 1 else ():
            if (name := self._tok(p.cells[0][1]) if p.cells else frozenset()) and name <= said.tokens:
                continue
            for i, (_, cell) in enumerate(p.cells):
                mine = terms(cell)
                if len(mine) < 2 or not mine & said.terms or mine <= said.terms:
                    continue
                for x in s.passages:
                    if x is not p and x.header == p.header and len(x.cells) == len(p.cells):
                        theirs = terms(x.cells[i][1])
                        if len(theirs) > 1 and theirs <= said.terms and not mine & said.terms - theirs:
                            return f"source {s.n} says this about {cell}"
        return ""

    def _said_of_another(self, said: _Said, used: list[tuple[Source, Passage]]) -> str:
        """The passage is about what the sentence is about, but the rest of the sentence is said of something else:
        "Porto hosts the spring fair. Ghent hosts the autumn fair." and "Porto hosts the autumn fair."."""
        for name in sorted(said.words & self.q_words):  # names from the question are not looked for as facts
            why = [self._states_word(s, p, name, said) for s, p in used]
            if any(why) and "" not in why:
                return next(w for w in why if w)
        mine = subject(said.text) - UNIT_WORDS
        if not mine:
            return ""
        values = frozenset().union(*(_marks(q) for q in said.numbers))
        words = said.tokens - mine | values
        have = frozenset().union(*(self._whole(s, p) for s, p in used))
        missing = mine - have
        elsewhere = {id(p): (s, p) for x, _ in used for s, p in self._same_document(x) if all(p is not y for _, y in used)}.values()
        about = said.tokens | self._asked
        subjects = [self._tok(p.cells[0][1]) if p.cells else subject(p.text) for _, p in used]
        if missing and all(subjects) and (
                any(missing <= p.terms for _, p in elsewhere) and not any(t <= about for t in subjects)
                or any(missing <= subject(p.text) and comparable(q, x) for _, p in elsewhere for x in self._quantities(p) for q in said.numbers)):
            return f"source {used[0][0].n} says this about “{' '.join(used[0][1].text.split()[:4]).strip(' |')} …”"
        if all(subjects) and mine - _SAYS_LITTLE and not mine & (self._all_terms | self.q_terms) and not any(t <= about for t in subjects):
            return f"source {used[0][0].n} does not say this about “{' '.join(said.text.split()[:4])} …”"
        for s, p in elsewhere if len(words) > 1 else ():
            theirs = self._tok(p.cells[0][1]) if p.cells else subject(p.text)
            if theirs and not theirs & about and words & have < words & self._whole(s, p):
                return f"source {s.n} says this about “{' '.join(p.text.split()[:4]).strip(' |')} …”"
        return ""

    def _other_degree(self, plain: str, used: list[tuple[Source, Passage]]) -> str:
        """ "Every hour" where the passage says "every night"; "the oldest" where the statement is about the largest."""
        most = {w.lower() for w in _SUPERLATIVE.findall(plain)}
        for _, p in used if most else ():
            best = max(_statements(p.text), key=lambda t: len(terms(t) & terms(plain)))
            others = {w.lower() for w in _SUPERLATIVE.findall(best)}
            if others and not others & most:
                return f"the passage says this about the {min(others)}"
        mine, theirs = rhythm(plain), rhythm(" ".join(f"{p.text} {p.head} {p.header}" for _, p in used))
        for _, p in used if mine else ():
            often = {i: rhythm(c) for i, (_, c) in enumerate(p.cells)
                     if i and (rhythm(c) or _NOTHING.fullmatch(c.strip()) or re.search(r"\bevery\b", c, re.IGNORECASE))}
            at = [i for i, r in often.items() if r & mine]
            if at and (column := self._not_named(p, at, set(often), plain)):
                return f"the passage says this for {column}"
        return f"the passage says how often: every {min(theirs)}, not every {min(mine)}" if mine and theirs and not mine & theirs else ""

    def _denied_elsewhere(self, said: _Said, used: list[tuple[Source, Passage]]) -> str:
        """Another sentence of the document has all the words of this one and says the opposite, while the passages used
        do not have them all: "You can return items within 30 days. Earrings cannot be returned." """
        words = said.terms - _SAYS_LITTLE
        if len(words) < 2 or any(words <= p.terms for _, p in used):
            return ""
        for x, _ in used:
            for s, p in self._same_document(x):
                if words <= p.terms and not p.cells and any(words <= terms(t) and reversals(said.text, t) % 2 for t in _statements(p.text)):
                    return f"source {s.n} says otherwise in “{' '.join(p.text.split()[:4])} …”"
        return ""

    def _loose(self, said: _Said, used: list[tuple[Source, Passage]]) -> list[str]:
        """Words that only other statements have, although nothing says that they belong together. (A statement such as
        "It is marked with yellow signs" belongs to what stands before it.)"""
        own = _SAYS_LITTLE
        for s, p in used:
            if not s.is_prose or p.cells:
                return []
            parts = _statements(p.text)
            i = max(range(len(parts)), key=lambda i: len(terms(parts[i]) & said.terms))
            own |= terms(parts[i]) | identifiers(parts[i]) | terms(f"{p.head} {s.about}")
            if refers_back(parts[i]):
                own |= terms(p.near.partition(p.text)[0]) | terms(" ".join(parts[:i]))
        return sorted((said.terms - own) & self._all_terms)

    def _whole(self, s: Source, p: Passage) -> frozenset[str]:
        """All words and values of a passage with its heading and title."""
        if id(p) not in self._whole_of:
            values = frozenset().union(*(_marks(q) for q in self._quantities(p)))
            self._whole_of[id(p)] = self._tok(f"{p.text}\n{p.header}") | values | self._around(s, p)
        return self._whole_of[id(p)]

    def _wrong_yes(self, yes: re.Match[str] | None, said: _Said) -> str:
        """ "Yes, it closes at 17:00." is no answer to "Does it close at 18:00?"."""
        if yes is None:
            return ""
        pairs = [same(q, x) for q in said.numbers for x in self.quantities(self.question) if comparable(q, x)]
        reversed_ = len(said.terms & terms(self.question)) * 2 >= len(said.terms) and reversals(said.text, self.question) % 2 == 1
        if not pairs and not reversed_:
            return ""
        if (reversed_ or not any(pairs)) == (yes.group(1).lower() == "yes"):
            return f"“{yes.group(1)}” does not fit the rest of the sentence"
        return ""

    def _adds(self, plain: str) -> bool:
        """Does a sentence that says "the sources do not state this" go on to state something?"""
        if re.search(r"(?:,|;|\.)\s*(?:but|however|although|though|yet|still|instead)\b\W+(?:\w+\W+){3}", plain, re.IGNORECASE):
            return True
        said = self._read(plain)
        return any(not any(same(q, x) for x in self.q_numbers) for q in said.numbers) or bool(
            {w for w in said.words - self.q_words if not self._has_word(self.question.lower(), w)})

    # -- a whole answer -------------------------------------------------------------------------------------------
    def check(self, answer: str, relied_on: list[int] | None = None) -> Check:
        """``relied_on``: sources the model named for the whole answer; used if it wrote no markers."""
        known = {s.n for s in self.sources}
        named = [n for n in relied_on or [] if n in known and not find_markers(answer)]
        claims: list[Claim] = []
        done: set[tuple[str, tuple[int, ...]]] = set()  # models that loop repeat the same sentences
        spans = sentences(answer)
        for i, (a, b) in enumerate(spans):
            text = answer[a:b]
            cited = [n for m in find_markers(text) for n in m.numbers if n in known]
            c = Claim(a, b, text, list(dict.fromkeys(cited)) or named)
            if not strip_markers(text).strip(" .\t"):
                continue
            header = text.startswith("|") and i + 1 < len(spans) and _RULE.fullmatch(answer[slice(*spans[i + 1])])
            if header and len(text) < 300 and all(q.raw in self._all_num for q in self.quantities(text)):
                pass  # column names; the rows are checked
            elif says_not_found(text) and not self._adds(strip_markers(text)):
                c.issues.append("says that the sources do not cover something")
            else:
                key = (c.text, tuple(c.cited))
                if key in done or len(done) < MAX_CLAIMS:
                    done.add(key)
                    if key not in self._checked:
                        self.check_claim(c)
                        self._checked[key] = (c.status, c.sources, c.issues, c.used)
                    c.status, c.sources, c.issues, c.used = (x if isinstance(x, str) else list(x) for x in self._checked[key])
                else:
                    c.status, c.issues = UNCERTAIN, ["not checked: the answer is too long"]
            claims.append(c)
        return Check(claims, check_markers(answer, known))
