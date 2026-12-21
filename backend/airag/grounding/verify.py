"""Deterministic check of an answer against its sources.

For every sentence of the answer ("claim") it asks three questions, in this order:

1. *Do its facts exist in the sources?* A number, identifier or name that occurs in no source (nor in the question) is
   the clearest sign of an invented detail.
2. *Do they belong together there?* A value counts only if a passage states it about the thing asked for: the price of
   the "Skerry 11" does not support a sentence about the "Skerry 14".
3. *Is the sentence about what that passage says?* Share of its content words found near the evidence.

The result is ``supported``, ``uncertain`` or ``unsupported``, with the reason and the passage. It is a consistency
check, not a proof: it cannot see that a sentence misreads a passage whose words it reuses, and it calls a correct but
heavily reworded sentence ``uncertain``. It never produces a probability.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .evidence import Passage, Source, split_row
from .markers import find_markers, strip_markers
from .text import ASKING, NEGATION, STOP, identifiers, names, numbers, says_not_found, sentences, terms

VERIFIER = "deterministic/1"
SUPPORTED, UNCERTAIN, UNSUPPORTED, NOT_A_CLAIM = "supported", "uncertain", "unsupported", "not_a_claim"
# Share of a sentence's content words that must occur around the evidence. Chosen on the development split.
COVER_WITH_FACTS = 0.45
COVER_WITHOUT_FACTS = 0.65
COVER_UNCERTAIN = 0.4
COVER_ASSUMED = 0.75                # if the sentence repeats words of the question that no source contains
_FILLER = re.compile(r"^(?:here (?:is|are)|in summary|to summari[sz]e|based on|sources?|references?|answer|note)\b[^.]{0,80}:?$",
                     re.IGNORECASE)
_NUM = r"(?<![\d,.])(\d[\d,.]{0,20})"
_SUM = re.compile(_NUM + r"\s?(?:[A-Za-z%]{1,20}\s?)?([-+*x×/÷−])\s?" + _NUM + r"\s?(?:[A-Za-z%]{1,20}\s?)?=\s?(?:about |~|≈)?\s?" + _NUM)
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
    """``[number, state]`` for every citation in ``text``, in order: ``confirmed`` the source states what the sentence
    says; ``unconfirmed`` it was provided but does not (or this cannot be decided); ``invalid`` there is no such source.
    """
    out: list[list[Any]] = []
    for m in find_markers(text):
        c = next((c for c in claims if c.start <= m.start < c.end), None)
        ok = {s["n"] for s in c.sources} if c and c.status == SUPPORTED else set()
        out += [[n, "invalid" if n not in known else ("confirmed" if n in ok else "unconfirmed")] for n in m.numbers]
    return out


def _arithmetic_facts(text: str, allowed: set[str]) -> set[str]:
    """Results of calculations the sentence spells out (``48 * 6 = 288``) from allowed numbers, if they are right."""
    out: set[str] = set()
    for m in _SUM.finditer(text):
        a, b, r = (next(iter(numbers(x.rstrip(".,"))), None) for x in (m.group(1), m.group(3), m.group(4)))
        if not (a and b and r) or not {a, b} <= (allowed | out):
            continue
        try:
            x, y, z = float(a), float(b), float(r)
            val = {"+": x + y, "-": x - y, "−": x - y, "*": x * y, "x": x * y, "×": x * y}.get(m.group(2))
            val = x / y if val is None else val
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        if abs(val - z) <= max(0.006 * abs(val), 1e-9):
            out.add(r)
    return out


_SIZE = re.compile(r"(?<![\w.,])(\d[\d.,]*)\s?(mm|cm|m|km|g|kg|l|ml|kw|w|v|gb|mb|tb|inch|ft|m²)\b", re.IGNORECASE)


def _full_names(text: str) -> set[str]:
    """Codes and whole names, so that "Larch Gateway" is not taken for "Larch Ledger"."""
    found = re.findall(r"\b[A-Z][\w-]*(?: (?:[A-Z]|\d)[\w-]*)*", text)
    whole = {" ".join(w for w in f.split() if w.lower() not in STOP).lower() for f in found}
    return {w for w in whole if len(w) > 2} | set(identifiers(text))


def _sizes(text: str) -> set[tuple[str, str]]:
    return {(n, m.group(2).lower()) for m in _SIZE.finditer(text) for n in numbers(m.group(1))}


class Verifier:
    def __init__(self, question: str, sources: list[Source], *, earlier: str = "") -> None:
        """``earlier``: previous user questions of the conversation; they name the subject of a follow-up."""
        self.sources = sources
        self.question = question
        asked = f"{question}\n{earlier}"
        self.q_numbers = set(numbers(asked))
        # "And the Skerry 11?" is about the Skerry 11 alone, whatever was asked before.
        subject_text = question if names(question) or identifiers(question) else asked
        self.q_words = set(names(subject_text) | identifiers(subject_text))
        self.q_terms = terms(asked)
        self._num = {s.n: numbers(s.usable_text) for s in sources}
        self._low = {s.n: f"{s.usable_text}\n{s.about}".lower() for s in sources}
        self._all_low = "\n".join(self._low.values())
        self._all_terms: frozenset[str] = frozenset().union(*(terms(s.usable_text) | terms(s.about) for s in sources))
        self._all_num: set[str] = set().union(*self._num.values()) if sources else set()
        # "The 2.7 m oars": a size the sources know is part of the subject as well.
        self.sizes = {(n, u) for n, u in _sizes(question) if (n, u) in _sizes("\n".join(s.usable_text for s in sources))}
        self._mentions: dict[tuple[str, ...], list[tuple[Source, Passage]]] = {}
        # The subject: names and codes from the question that the sources know. A number right after a name
        # ("Skerry 14") is part of the name.
        self.subject = {w for w in self.q_words if self._has_word(self._all_low, w)}
        self.variants = {f"{a.lower()} {b.lower()}" for a, b in
                         re.findall(r"\b([A-Z][\w-]+) (\d+[A-Za-z]?|[A-Z])\b", subject_text)}

    @staticmethod
    def _has_word(hay: str, word: str) -> bool:
        return word in hay and re.search(rf"(?<![\w]){re.escape(word)}(?:s|'s)?(?![\w])", hay) is not None  # "in" is faster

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
                                   if all(self._has_word(p1.text.lower(), m) for m in miss)]
        return next(((s1, p1) for s1, p1 in self._mentions[key] if p1 is not p
                     and any(self._has_word(p1.text.lower(), w) for w in links)), None)

    def missing_terms(self) -> list[str]:
        """Names, codes and variants in the question that no source contains."""
        out = [w for w in sorted(self.q_words) if not self._has_word(self._all_low, w)]
        return out + [v for v in sorted(self.variants) if not self._has_word(self._all_low, v)
                      and not any(v.startswith(w) for w in out)]

    # -- one claim ------------------------------------------------------------------------------------------------
    def _facts(self, plain: str) -> tuple[set[str], set[str]]:
        nums = set(numbers(plain)) - self.q_numbers
        words = (set(identifiers(plain)) | set(names(plain))) - self.q_words
        return nums, words

    def _best(self, nums: set[str], words: set[str], c_terms: frozenset[str], cited: list[int], text: str,
              skip: list[Passage], problems: list[str], bridges: dict[int, tuple[Source, Passage]],
              ) -> tuple[Source, Passage, set[str], set[str]] | None:
        """The passage that carries most of the claim, and which of its facts it carries.

        Passages that have the facts but state them about something else are not evidence; why is added to
        ``problems``.
        """
        best: tuple[float, Source, Passage, set[str], set[str]] | None = None
        for s in self.sources:
            about, about_low = terms(s.about), s.about.lower()
            for p in s.passages:
                if p in skip:
                    continue
                got_n = nums & p.near_numbers
                got_w = {w for w in words if self._has_word(p.near_low, w) or self._has_word(about_low, w)}
                if (nums or words) and not got_n and not got_w:
                    continue
                if got_n or got_w:
                    miss = self.unbound(s, p)
                    column = self._wrong_column(p, got_n, text)
                    if miss and not column and (link := self._bridge(p, text, miss)):
                        bridges[id(p)] = link
                        miss = []
                    if miss or column:
                        problems.append(f"source {s.n} does not state this about {', '.join(miss)}" if miss else
                                        f"source {s.n} gives this value for {column}")
                        continue
                n = len(c_terms) or 1
                rank = (2.0 * (len(got_n) + len(got_w)) + len(got_n & p.numbers) + (0.75 if s.n in cited else 0.0)
                        + len(c_terms & (p.near_terms | about)) / n + 0.5 * len(c_terms & p.terms) / n)
                if best is None or rank > best[0]:
                    best = (rank, s, p, got_n, got_w)
        return best[1:] if best else None

    def _wrong_column(self, p: Passage, nums: set[str], text: str) -> str:
        """In a table row: the header of the value's column, if question and claim name a parallel column instead."""
        if not p.header or not nums:
            return ""
        head, cells = split_row(p.header), split_row(p.text)
        if len(head) != len(cells) or len(head) < 3:
            return ""
        asked = f"{self.question}\n{text}"
        a_num, a_terms = numbers(asked), terms(asked)

        def named(h: str) -> bool:
            return bool(numbers(h) or terms(h)) and numbers(h) <= a_num and terms(h) <= a_terms

        def parallel(a: str, b: str) -> bool:
            a, b = (re.sub(r"\d+", "#", x.lower()).split() for x in (a, b))
            return a == b or (len(a) == len(b) and bool(set(a) & set(b)))

        for n in nums:
            at = [i for i, c in enumerate(cells) if i and n in numbers(c)]
            if at and not any(named(head[i]) for i in at):
                for i in at:
                    if any(j not in at and named(h) and parallel(h, head[i]) for j, h in enumerate(head) if j):
                        return head[i]
        return ""

    def unbound(self, s: Source, p: Passage) -> list[str]:
        """Parts of the asked subject that neither the passage's surroundings nor the source's title mention."""
        hay = f"{p.near}\n{s.about}\n".lower()
        miss = [v for v in sorted(self.variants) if self._has_word(self._all_low, v) and not self._has_word(hay, v)]
        return miss + [w for w in sorted(self.subject) if not self._has_word(hay, w)
                       and not any(w in v for v in miss)]

    def check_claim(self, c: Claim) -> None:
        plain = strip_markers(c.text)
        body = plain.strip(" \t-*#>|")
        c_terms = terms(plain)
        nums, words = self._facts(plain)
        if c.text.startswith("```"):
            nums, words = set(), set(identifiers(plain)) - self.q_words
        elif _FILLER.match(body) or body.startswith("#") or (not c_terms and not nums and not words):
            return
        if not self.sources:
            c.status, c.issues = UNSUPPORTED, ["there are no sources"]
            return
        nums -= _arithmetic_facts(plain, self._all_num | self.q_numbers)
        # Names and codes count even if they are repeated from the question: an answer about something that the sources
        # never mention cannot come from them.
        said = words | {w for w in self.q_words if self._has_word(plain.lower(), w)}
        absent = sorted(n for n in nums if n not in self._all_num) + sorted(
            w for w in said if not self._has_word(self._all_low, w))
        other = self._other_size(plain)
        if other and not absent:
            c.status = UNSUPPORTED
            c.issues.append(f"states {other}")
            return
        if absent:
            c.status = UNSUPPORTED
            c.issues.append("not in the sources: " + ", ".join(absent[:6]))
            return
        assumed = sorted((c_terms & self.q_terms) - self._all_terms - ASKING)

        todo_n, todo_w = set(nums), set(words)
        used: list[tuple[Source, Passage]] = []
        cover_terms: set[str] = set()
        problems: list[str] = []
        bridges: dict[int, tuple[Source, Passage]] = {}
        while len(used) < 4 and (todo_n or todo_w or not used):  # facts may come from several passages
            found = self._best(todo_n, todo_w, c_terms, c.cited, plain, [p for _, p in used], problems, bridges)
            if found is None:
                break
            s, p, got_n, got_w = found
            used += [bridges[id(p)], (s, p)] if id(p) in bridges and bridges[id(p)] not in used else [(s, p)]
            todo_n -= got_n
            todo_w -= got_w
            for s2, p2 in used:
                cover_terms |= p2.near_terms | terms(s2.about)
        cover = len(c_terms & cover_terms) / len(c_terms) if c_terms else 1.0
        need = COVER_WITH_FACTS if nums or words else COVER_WITHOUT_FACTS
        c.sources = [{"n": s.n, "by": "model" if s.n in c.cited else "application",
                      "quote": p.text.strip()[:300], "lines": s.lines(p)} for s, p in used]
        if todo_n or todo_w:
            c.status = UNSUPPORTED if problems else UNCERTAIN
            c.issues += list(dict.fromkeys(problems))[:2] or ["no single passage states all of this: " + ", ".join(sorted(todo_n | todo_w)[:6])]
            if c.status == UNSUPPORTED:
                c.sources = []
        elif not used or cover < COVER_UNCERTAIN:
            c.status, c.sources = UNSUPPORTED, []
            c.issues.append("the sources do not talk about this")
        elif cover < need:
            c.status = UNCERTAIN
            c.issues.append("only part of this sentence matches the sources")
        elif assumed and cover < COVER_ASSUMED and len(assumed) >= 0.2 * len(c_terms):
            c.status = UNCERTAIN
            c.issues.append("taken from the question, not from the sources: " + ", ".join(assumed[:4]))
        else:
            c.status = SUPPORTED
            c.used = used
            quote = " ".join(p.text for _, p in used)
            if bool(NEGATION.search(plain)) != bool(NEGATION.search(" ".join(p.near for _, p in used))) \
                    and NEGATION.search(plain):
                c.status = UNCERTAIN
                c.issues.append("the sentence is negated, the passage is not")
            wrong = [n for n in c.cited if n not in {s.n for s, _ in used}]
            if wrong and (nums or words) and quote:
                c.issues.append("supported by a different source than the one cited: " + ", ".join(map(str, wrong)))

    # -- a whole answer -------------------------------------------------------------------------------------------
    def check(self, answer: str, relied_on: list[int] | None = None) -> Check:
        """``relied_on``: sources the model named for the whole answer; used if it wrote no markers."""
        known = {s.n for s in self.sources}
        named = [n for n in relied_on or [] if n in known and not find_markers(answer)]
        claims: list[Claim] = []
        done: dict[tuple[str, tuple[int, ...]], Claim] = {}  # models that loop repeat the same sentences
        for a, b in sentences(answer):
            text = answer[a:b]
            cited = [n for m in find_markers(text) for n in m.numbers if n in known]
            c = Claim(a, b, text, list(dict.fromkeys(cited)) or named)
            if not strip_markers(text).strip(" .\t"):
                continue
            if says_not_found(text) and not (numbers(strip_markers(text)) - self.q_numbers):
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
