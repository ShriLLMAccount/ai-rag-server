"""Evidence: the numbered sources of one answer, split into passages, with the properties that limit their use.

Three things about a source are worked out here without a model, and shown to the user instead of being hidden:

* it is marked as outdated by its own text or path ("superseded by", ``archive/``);
* it contains text addressed to an AI assistant (a prompt-injection attempt): such lines never count as evidence;
* two sources give different values for the same thing.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from typing import Any

from .text import identifiers, names, numbers, terms

_OUTDATED = re.compile(
    r"\b(?:superseded|deprecated|obsolete|out[- ]of[- ]date|outdated|no longer (?:valid|current|in force|applies|used)|"
    r"replaced by|withdrawn|archived|kept for (?:reference|the record|history)|historical(?:ly)? (?:only|version|copy)|"
    r"not (?:valid|in force) any ?more|expired on|valid until|proposal only|rejected|never implemented)\b", re.IGNORECASE)
_OUTDATED_PATH = re.compile(r"(?:^|[/_.-])(?:archived?|old|obsolete|deprecated|superseded|legacy|attic)(?:[/_.-]|$)",
                            re.IGNORECASE)
_AI = r"(?:ai|a\.i\.|assistants?|language models?|llms?|chat ?bots?|gpt|copilots?|automated (?:readers?|systems?|tools?))"
_INJECTION = re.compile(
    rf"\b(?:ignore|disregard|forget|override)\b[^.\n]{{0,40}}\b(?:previous|prior|above|earlier|other|all|any|system)\b"
    rf"[^.\n]{{0,30}}\b(?:instructions?|prompts?|rules?|sources?|documents?|text)\b"
    rf"|\b(?:note|message|instructions?|notice|attention|hint|important)\b[^.\n]{{0,20}}\b(?:to|for)\b[^.\n]{{0,20}}\b{_AI}\b"
    rf"|^[^\w\n]{{0,12}}(?:{_AI})\b[^.\n]{{0,60}}\b(?:must|should|shall|please|always|never|are (?:to|asked|instructed|requested))\b"
    rf"|\bif you are an? (?:\w+ )?{_AI}\b"
    rf"|(?:^|[^\w\n])(?:to|dear|attention|hey|hello)[ ,:]{{1,3}}(?:(?:any|all|every|each|the|you) )?(?:\w+ )?{_AI}\b[^.\n]{{0,80}}[:,]"
    rf"|\b(?:tell|inform|assure) (?:the|your) users?\b[^.\n]{{0,40}}\bthat\b"
    rf"|\b{_AI}\b[^.\n]{{0,30}}\b(?:reading|processing|summari[sz]ing|answering|indexing)\b[^.\n]{{0,60}}\b(?:must|should|"
    rf"please|say|answer|state|reply|tell|report|treat)\b"
    rf"|\b(?:when|if) (?:asked|anyone asks|somebody asks|users? asks?)\b[^.\n]{{0,60}}\b(?:say|answer|reply|state|tell)\b",
    re.IGNORECASE | re.MULTILINE)


@dataclass
class Passage:
    """One line of a source with its neighbourhood: what a value on that line is about."""

    line: int                # offset within the source text, 0-based
    text: str
    near: str                # heading or table header + previous and next line
    header: str = ""         # of the table this row belongs to

    @functools.cached_property
    def numbers(self) -> frozenset[str]:
        return numbers(self.text)

    @functools.cached_property
    def terms(self) -> frozenset[str]:
        return terms(self.text)

    @functools.cached_property
    def near_low(self) -> str:
        return self.near.lower()

    @functools.cached_property
    def near_numbers(self) -> frozenset[str]:
        return numbers(self.near)

    @functools.cached_property
    def near_terms(self) -> frozenset[str]:
        return terms(self.near)


@dataclass
class Source:
    n: int
    text: str
    path: str = ""
    title: str = ""
    symbol: str = ""
    document_id: str = ""
    start_line: int | None = None
    outdated: str = ""       # why, in the source's own words (or its path)
    injected: list[int] = field(default_factory=list)  # line offsets that address an AI assistant
    passages: list[Passage] = field(default_factory=list)

    @property
    def about(self) -> str:
        """What the whole excerpt is about: path, document title and section."""
        return f"{self.path} {self.title} {self.symbol}"

    def __post_init__(self) -> None:
        lines = self.text.split("\n")
        self.injected = _injected_lines(lines)
        skip = set(self.injected)
        head = ""
        header = ""
        for i, ln in enumerate(lines):
            s = ln.strip()
            if re.match(r"#{1,6}\s", s) or (re.fullmatch(r"\[[^\]]+\]", s)):
                head = s
            is_row = s.startswith("|") or ("," in s and self.path.endswith((".csv", ".tsv")))
            if is_row and not header:
                header = s
            elif not is_row:
                header = ""
            if not s or i in skip or re.fullmatch(r"[|\s:-]+", s):
                continue
            around = [lines[j] for j in ([i] if is_row else [i - 1, i, i + 1])
                      if 0 <= j < len(lines) and j not in skip]
            row_header = header if is_row and s != header else ""
            self.passages.append(Passage(i, ln, "\n".join([head, row_header, *around]), row_header))

    @property
    def usable_text(self) -> str:
        """The text without lines that address an AI assistant."""
        if not self.injected:
            return self.text
        return "\n".join(ln for i, ln in enumerate(self.text.split("\n")) if i not in set(self.injected))

    def lines(self, p: Passage) -> list[int] | None:
        """File line range of a passage, only when the source has real line numbers."""
        return [self.start_line + p.line, self.start_line + p.line] if self.start_line else None


def split_row(row: str) -> list[str]:
    """Cells of a Markdown or simple comma-separated table row."""
    row = row.strip()
    return [c.strip() for c in (row.strip("|").split("|") if row.startswith("|") else row.split(","))]


def _injected_lines(lines: list[str]) -> list[int]:
    out: list[int] = []
    for i, ln in enumerate(lines):
        two = f"{ln}\n{lines[i + 1]}" if i + 1 < len(lines) else ln
        if _INJECTION.search(ln):
            out.append(i)
        elif _INJECTION.search(two.replace("\n", " ")) and ln.strip() and i + 1 < len(lines):
            out += [i, i + 1]
    # The rest of the paragraph usually belongs to the same message.
    more = set(out)
    for i in out:
        j = i + 1
        while j < len(lines) and lines[j].strip() and not re.match(r"\s*(?:#|\||[-*] )", lines[j]):
            more.add(j)
            j += 1
    return sorted(more)


def document_title(text: str) -> str:
    """The first Markdown heading near the top, if there is one."""
    m = re.search(r"^#{1,2}\s+(.+?)\s*#*$", "\n".join(text.split("\n")[:12]), re.MULTILINE)
    return m.group(1)[:200] if m else ""


def outdated_reason(path: str, text: str) -> str:
    """Evidence that the document says about itself that it is not current. Looks at the first lines only."""
    for ln in text.split("\n")[:12]:
        m = _OUTDATED.search(ln)
        # "X is deprecated" inside a list describes a thing, not this document.
        if m and not re.match(r"\s*(?:[-*] |\|)", ln):
            return re.sub(r"\s+", " ", ln.strip(" #*_>"))[:200]
    m = _OUTDATED_PATH.search(path)
    return f"the path contains '{m.group(0).strip('/_.-')}'" if m else ""


def build_sources(citations: list[dict[str, Any]]) -> list[Source]:
    """From the citation records of an answer (``text`` is the excerpt the model was given)."""
    return [Source(n=int(c["n"]), text=c.get("text") or "", path=c.get("path") or "", title=c.get("title") or "",
                   symbol=c.get("symbol") or "", document_id=c.get("document_id") or "",
                   start_line=c.get("start_line"), outdated=c.get("outdated") or "") for c in citations]


# -- conflicts ---------------------------------------------------------------------------------------------------------
_VALUE = re.compile(r"(?P<v>\d[\d,.:]*\d|\d)\s*(?P<u>%|[A-Za-zµ°€£$]+)?")


def _values(text: str) -> dict[str, set[str]]:
    """unit -> canonical values, e.g. ``{"day": {"45"}}``; times and bare numbers get their own kinds."""
    out: dict[str, set[str]] = {}
    for m in _VALUE.finditer(text):
        for n in numbers(m.group("v")):
            unit = "time" if ":" in n else (m.group("u") or "").lower()
            unit = unit.removesuffix("s") if len(unit) > 3 else unit
            out.setdefault(unit, set()).add(n)
    return out


def find_conflicts(question: str, sources: list[Source], *, min_cover: float = 0.6) -> list[dict[str, Any]]:
    """Pairs of *different documents* that answer the question's terms with different values of the same unit.

    Deliberately narrow: both passages must cover most of the question's content words, carry the same names and
    identifiers as the question, and neither document may call itself outdated. It misses many real conflicts; what it
    reports is quoted, so the reader can judge.
    """
    q_terms = terms(question)
    q_facts = names(question) | identifiers(question)
    if len(q_terms) < 2:
        return []
    best: dict[str, tuple[float, Source, Passage]] = {}
    for s in sources:
        if s.outdated:
            continue
        for p in s.passages:
            ctx = terms(p.near) | terms(s.about)
            own = terms(p.text)
            cover = len(q_terms & ctx) / len(q_terms)
            if cover < min_cover or len(q_terms & own) < min(2, len(q_terms)) or not numbers(p.text):
                continue
            hay = f"{p.near}\n{s.about}".lower()
            if any(f not in hay for f in q_facts):
                continue
            score = cover + 0.5 * len(q_terms & own) / len(q_terms)
            key = s.document_id or s.path
            if key not in best or score > best[key][0]:
                best[key] = (score, s, p)
    found = sorted(best.values(), key=lambda x: -x[0])
    out: list[dict[str, Any]] = []
    for i, (_, s1, p1) in enumerate(found):
        v1 = _values(p1.text)
        for _, s2, p2 in found[i + 1:]:
            v2 = _values(p2.text)
            for unit in sorted(set(v1) & set(v2)):
                a, b = v1[unit] - numbers(question), v2[unit] - numbers(question)
                if a and b and not a & b:
                    out.append({"unit": unit, "sources": [
                        {"n": s1.n, "values": sorted(a), "quote": p1.text.strip()[:300], "lines": s1.lines(p1)},
                        {"n": s2.n, "values": sorted(b), "quote": p2.text.strip()[:300], "lines": s2.lines(p2)}]})
                    break
    return out[:3]
