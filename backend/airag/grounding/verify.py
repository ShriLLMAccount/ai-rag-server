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
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .evidence import Passage, Source
from .markers import find_markers, strip_markers
from .polarity import contradiction
from .quantities import UNIT, Date, Quantity, comparable, hide_digits, is_year, quantities, same, weekdays
from .text import (
    ASKING,
    COMMON_CAPS,
    STOP,
    clauses,
    identifiers,
    names,
    numbers,
    plain_numbers,
    refers_back,
    says_not_found,
    sentences,
    terms,
)

VERIFIER = "deterministic/2"
SUPPORTED, UNCERTAIN, UNSUPPORTED, NOT_A_CLAIM = "supported", "uncertain", "unsupported", "not_a_claim"
# Share of a sentence's content words that must occur around the evidence. Chosen on the development split.
COVER_WITH_FACTS = 0.45
COVER_WITHOUT_FACTS = 0.65
COVER_UNCERTAIN = 0.4
COVER_ASSUMED = 0.75                # if the sentence repeats words of the question that no source contains
MAX_NEW = 0.25                      # share of words in a sentence without facts that no source contains
COVER_RIVAL = 0.6                   # another passage that fits the sentence better and gives a different value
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
_SERIES = re.compile(r"\b([A-Z][A-Za-z][\w-]*) (\d{1,4}[A-Za-z]?|[A-Z])\b"
                     rf"(?![.,:]\d|\s?(?:{UNIT})(?!\w))")   # "Skerry 14", "Hall B", but not "Hull 1200 euros"
_LEAD = re.compile(r"\W*(?:(?:The|A|An|Our)\s+)?([A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*)")
# Ordinary words at the start of a sentence that the sources need not contain ("Additionally", "Maintenance").
_ORDINARY = re.compile(r"(?:ly|tion|ment|ness|ing|ity|ed|ible|able|ful|ive|ous)$")
_RULE = re.compile(r"\|?[\s:|-]*-[\s:|-]*")  # |---|---|
MAX_FACTS = 60                      # numbers and names in one sentence; more is a table or noise and stays "uncertain"
MAX_CLAIMS = 400                    # further sentences stay "uncertain"; long answers repeat themselves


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
        # Things told apart by a number: {"skerry": {"skerry 11", "skerry 14"}}.
        self._series: dict[str, set[str]] = {}
        for x in [*texts, *(s.about for s in sources), asked]:
            for v in _series_names(x):
                self._series.setdefault(v.split(" ")[0], set()).add(v)
        self._q_of: dict[int, tuple[Quantity, ...]] = {}
        self._own_of: dict[int, str] = {}
        self._rivals: dict[tuple[int, Quantity | str, frozenset[str], frozenset[str]], int] = {}
        self._known = [q for s in sources for p in s.passages for q in self._quantities(p)]
        self._known += [q for s in sources for q in self.quantities(f"{s.title} . {s.symbol}")]

        self.q_numbers = self.quantities(asked)
        self._q_raw = set(numbers(asked))
        # "And the Skerry 11?" is about the Skerry 11 alone, whatever was asked before.
        subject_text = question if names(question) or identifiers(question) else asked
        self.q_words = set(names(subject_text) | identifiers(subject_text))
        self.q_terms = terms(asked)
        # "The 2.7 m oars": a size the sources know is part of the subject as well.
        self.sizes = {(n, u) for n, u in _sizes(question) if (n, u) in _sizes("\n".join(texts))}
        self._mentions: dict[tuple[str, ...], list[tuple[Source, Passage]]] = {}
        # The subject: names and codes from the question that the sources know. A number right after a name
        # ("Skerry 14") is part of the name.
        self.subject = {w for w in self.q_words if self._has_word(self._all_low, w)}
        self.variants = {f"{a.lower()} {b.lower()}" for a, b in
                         re.findall(r"\b([A-Z][\w-]+) (\d+[A-Za-z]?|[A-Z])\b", subject_text) if a.lower() not in STOP
                         and a.lower() not in COMMON_CAPS}

    # -- reading --------------------------------------------------------------------------------------------------
    @staticmethod
    def _has_word(hay: str, word: str) -> bool:
        return word in hay and re.search(rf"(?<![\w]){re.escape(word)}(?:s|'s)?(?![\w])", hay) is not None  # "in" is faster

    def quantities(self, text: str, hint: str = "") -> tuple[Quantity, ...]:
        """Quantities without the numbers that belong to a name ("Skerry 14")."""
        def hide(m: re.Match[str]) -> str:
            return hide_digits(m) if m.group(0).lower() in self._series.get(m.group(1).lower(), ()) else m.group(0)

        return quantities(_SERIES.sub(hide, text), hint)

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
        words |= {v for v in _series_names(plain) if v in self._series.get(v.split(" ")[0], ())}
        return _Said(plain, plain.lower(), terms(plain), list(self.quantities(plain)), words)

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

    # -- does this passage state it? ------------------------------------------------------------------------------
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

    def _fits(self, s: Source, p: Passage, wanted: frozenset[str], words: set[str]) -> int:
        own = p.terms | terms(p.head) | terms(p.header)
        return len(wanted & own) + sum(1 for w in words if self._has_word(self._own(s, p), w))

    def _statement(self, said: _Said, clause: str, fact: frozenset[str]) -> tuple[frozenset[str], set[str]]:
        """The words and names around a fact that say what it is the value of."""
        low = clause.lower()
        words = {w for w in said.words if self._has_word(low, w)} - fact
        wanted = terms(clause) - fact
        if len(wanted) < 2 or refers_back(clause):
            wanted = said.terms - fact
            words = words or {w for w in said.words if w not in fact}
        if len(wanted) < 2 or refers_back(said.text):
            wanted |= self.q_terms - ASKING
            words = words or self.subject | {v for v in self.variants if self._has_word(self._all_low, v)}
        return wanted, words

    def _better(self, s: Source, p: Passage, fact: Quantity | str, wanted: frozenset[str], words: set[str],
                differs: Callable[[Passage], bool]) -> bool:
        """Does another passage of this source fit the statement better, but give something else than ``fact``?"""
        key = (s.n, fact, wanted, frozenset(words))
        if key not in self._rivals:
            self._rivals[key] = max((self._fits(s, x, wanted, words) for x in s.passages
                                     if not x.text.lstrip().startswith("#") and differs(x)), default=0)
        rival = self._rivals[key]
        return rival >= COVER_RIVAL * (len(wanted) + len(words)) and rival > self._fits(s, p, wanted, words)

    def _states_number(self, s: Source, p: Passage, q: Quantity, said: _Said) -> str | None:
        """None: the passage does not have this quantity. "": it states it. Otherwise: why it is about something else."""
        have = self._quantities(p)
        xs = [x for x in have if same(q, x, p.terms)]
        if not xs:
            context = numbers(f"{p.head} {p.header} {s.about}")
            year = is_year(q) and (q.raw in numbers(p.near) or any(isinstance(x.value, Date) and str(x.value.year) == q.raw for x in have))
            return "" if year or (not q.kind and q.raw in context) else None
        words = {w for w in said.words if self._has_word(q.clause.lower(), w)}
        for w in sorted(words):
            if not self._has_word(self._own(s, p), w) and (other := self._rival(p, w, q.clause.lower())):
                return other
        if column := self._wrong_column(p, q, said):
            return column
        others = [x for x in have if comparable(q, x) and not same(q, x, p.terms)]
        if others and not p.cells:  # "opens at 8:30 and closes at 17:00": which word stands next to which value?
            mine = {w for x in xs for w in (*x.left[:1], *x.right[:1])}
            theirs = {w for x in others for w in (*x.left[:1], *x.right[:1])}
            claimed = {*q.left, *q.right}
            if claimed & (theirs - mine) and not claimed & (mine - theirs):
                return " ".join(sorted(mine - claimed)[:1]) or "something else"
        wanted, words = self._statement(said, q.clause, frozenset())

        def differs(x: Passage) -> bool:
            ys = self._quantities(x)
            return any(comparable(q, y) for y in ys) and not any(same(q, y, x.terms) for y in ys)

        return "something else" if self._better(s, p, q, wanted, words, differs) else ""

    def _states_word(self, s: Source, p: Passage, w: str, said: _Said) -> str | None:
        """The same for a name or code."""
        if not self._has_word(self._own(s, p), w):
            if not self._has_word(p.near_low, w):
                return None
            if other := self._rival(p, w, said.clause_of(w).lower()):
                return other
        if w not in self._proper or w in self.q_words:
            return ""
        clause = said.clause_of(w)
        here = {n for n in said.words if self._has_word(clause.lower(), n)}
        wanted, _ = self._statement(said, clause, terms(w))
        wanted -= frozenset().union(*(terms(x) for x in said.words))

        def differs(x: Passage) -> bool:
            return not any(self._has_word(x.low, n) for n in here) and self._rival(x, w, clause.lower()) != ""

        return "something else" if self._better(s, p, w, wanted, set(), differs) else ""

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

        def named(h: str, t: frozenset[str], n: frozenset[str]) -> float:
            """How much of the column's name occurs."""
            ht, hn = terms(h), numbers(h)
            return (len(ht & t) + len(hn & n)) / (len(ht) + len(hn)) if ht or hn else 0.0

        for text in (q.clause, said.text, f"{self.question}\n{said.text}"):
            t, n = terms(text), numbers(text)
            got = {i: named(h, t, n) for i, (h, _) in enumerate(p.cells) if i in rivals}
            if max(got.values(), default=0.0) == 1.0:
                return "" if any(got.get(i, 0.0) == 1.0 for i in at) else p.cells[at[-1]][0]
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
                        problems.append(f"source {s.n} gives {q.raw} for {why}")
                for w in words:
                    if (why := self._states_word(s, p, w, said)) == "":
                        got_w.add(w)
                    elif why:
                        problems.append(f"source {s.n} says this about {why}, not about {w}")
                if (todo or words) and not got_n and not got_w:
                    continue
                if (got_n or got_w) and (miss := self.unbound(s, p, said)):
                    if link := self._bridge(p, said.text, miss):
                        bridges[id(p)] = link
                    else:
                        problems.append(f"source {s.n} does not state this about {', '.join(miss)}")
                        continue
                rank = (3.0 * len(got_n) + 2.0 * len(got_w) + (0.75 if s.n in cited else 0.0)
                        + len(said.terms & (p.near_terms | about)) / n + 0.5 * len(said.terms & p.terms) / n)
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
            if w.lower() not in STOP and w.lower() not in COMMON_CAPS and not _ORDINARY.search(w) \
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
        cover = len(said.terms & cover_terms) / len(said.terms) if said.terms else 1.0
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
        assumed = sorted((said.terms & self.q_terms) - self._all_terms - ASKING)
        if assumed and cover < COVER_ASSUMED and len(assumed) >= 0.2 * len(said.terms):
            from_question += assumed
        days = weekdays(plain) - frozenset().union(*(weekdays(f"{p.text} {p.head} {p.header}") for _, p in used))
        doubt = ""
        new = sorted(said.terms - self._all_terms - self.q_terms) if not facts else []
        if len(new) > MAX_NEW * len(said.terms):
            doubt = "not in the sources: " + ", ".join(new[:4])
        elif from_question:
            doubt = "taken from the question or added, not from the sources: " + ", ".join(from_question[:4])
        elif cover < (COVER_WITH_FACTS if facts else COVER_WITHOUT_FACTS):
            doubt = "only part of this sentence matches the sources"
        elif days:
            doubt = "the passage names other days"
        elif not code:
            doubt = contradiction(plain, " \n".join(p.text for _, p in used)) or self._wrong_yes(yes, said)
        if doubt:
            c.status = UNCERTAIN
            c.issues.append(doubt)
            return
        c.status, c.used = SUPPORTED, used
        wrong = [n for n in c.cited if n not in {s.n for s, _ in used}]
        if wrong and facts:
            c.issues.append("supported by a different source than the one cited: " + ", ".join(map(str, wrong)))

    def _wrong_yes(self, yes: re.Match[str] | None, said: _Said) -> str:
        """ "Yes, it closes at 17:00." is no answer to "Does it close at 18:00?"."""
        if yes is None:
            return ""
        pairs = [same(q, x) for q in said.numbers for x in self.quantities(self.question) if comparable(q, x)]
        if pairs and any(pairs) != (yes.group(1).lower() == "yes"):
            return f"“{yes.group(1)}” does not fit the value"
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
        done: dict[tuple[str, tuple[int, ...]], Claim] = {}  # models that loop repeat the same sentences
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
                if key in done:
                    d = done[key]
                    c.status, c.sources, c.issues, c.used = d.status, d.sources, d.issues, d.used
                elif len(done) < MAX_CLAIMS:
                    self.check_claim(c)
                    done[key] = c
                else:
                    c.status, c.issues = UNCERTAIN, ["not checked: the answer is too long"]
            claims.append(c)
        return Check(claims, check_markers(answer, known))
