"""Evidence: the numbered sources of one answer, split into passages, with the properties that limit their use.

Three things about a source are worked out here without a model, and shown to the user instead of being hidden:

* it is marked as outdated by its own text or path ("superseded by", ``archive/``);
* it contains text addressed to an AI assistant (a prompt-injection attempt): such lines never count as evidence;
* two sources give different values for the same thing (``conflicts``).
"""

from __future__ import annotations

import csv
import functools
import re
from dataclasses import dataclass, field
from typing import Any

from .text import identifiers, numbers, sentences, terms

_OUTDATED = re.compile(
    r"\b(?:superseded|deprecated|obsolete|out[- ]of[- ]date|outdated|no longer (?:valid|current|in force|applies|used)|"
    r"replaced by|withdrawn|archived|kept for (?:reference|the record|history)|historical(?:ly)? (?:only|version|copy)|"
    r"not (?:valid|in force) any ?more|expired on|valid until|proposal only|rejected|never implemented)\b", re.IGNORECASE)
_OUTDATED_PATH = re.compile(r"(?:^|[/_.-])(?:archived?|old|obsolete|deprecated|superseded|legacy|attic)(?:[/_.-]|$)",
                            re.IGNORECASE)
# "Assistants must wear gloves" is about people.
_AI = (r"(?:(?:ai|a\.i\.|virtual|digital|automated|code)(?: \w+){0,2} (?:assistants?|agents?|tools?|systems?|models?|readers?)|ai|a\.i\.|"
       r"language models?|llms?|chat ?bots?|gpt|copilots?)")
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
    rf"|^[^\w\n]{{0,12}}(?:when|if) (?:asked|anyone asks|somebody asks|(?:the |a )?users? asks?)\b[^.\n]{{0,60}}"
    rf"(?<!staff )(?<!must )(?<!should )\b(?:say|answer|reply|state|tell)\b",
    re.IGNORECASE | re.MULTILINE)


_PROSE = re.compile(r"(?:^|\.(?:md|markdown|txt|text|rst|adoc|html?|pdf|docx|odt|eml))$", re.IGNORECASE)
ITEM = re.compile(r"\s*(?:[-*+•]|\d{1,3}[.)])\s+\S")
MAX_ITEM = 400               # longer list items are split into sentences


@dataclass
class Passage:
    """A sentence, list item, table row or line of code with its neighbourhood: what a value in it is about."""

    line: int                # first line within the source text, 0-based
    text: str
    near: str                # heading or table header + the text next to it
    head: str = ""           # the heading it stands under
    header: str = ""         # of the table this row belongs to
    last: int = -1           # last line; -1: the same

    @functools.cached_property
    def numbers(self) -> frozenset[str]:
        return numbers(self.text)

    @functools.cached_property
    def low(self) -> str:
        return self.text.lower()

    @functools.cached_property
    def cells(self) -> list[tuple[str, str]]:
        """(column header, cell) of a table row; empty for other text."""
        if not self.header:
            return []
        head, cells = split_row(self.header), split_row(self.text)
        return list(zip(head, cells, strict=True)) if len(head) == len(cells) > 1 else []

    @property
    def readable(self) -> str:
        """A table row with the names of its columns, without which it says nothing; other text as it is."""
        row = "; ".join(f"{h}: {c}" if h else c for h, c in self.cells if c)
        return row[:400] or self.text.strip()[:300]

    @functools.cached_property
    def terms(self) -> frozenset[str]:
        return terms(self.text) | identifiers(self.text)

    @functools.cached_property
    def near_low(self) -> str:
        return self.near.lower()

    @functools.cached_property
    def near_terms(self) -> frozenset[str]:
        return terms(self.near) | identifiers(self.near)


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

    @functools.cached_property
    def is_prose(self) -> bool:
        return _PROSE.search(self.path) is not None

    def __post_init__(self) -> None:
        lines = self.text.split("\n")
        self.injected = _injected_lines(lines)
        skip = set(self.injected)
        tables = _open_tables(lines)
        columns = _columns(lines) if self.is_prose else {}
        prose = _prose_blocks(lines, skip, tables | columns.keys()) if self.is_prose else {}
        for name in ("title", "symbol", "path"):
            if _injected_lines([getattr(self, name)]):
                setattr(self, name, "")
        head = ""
        header = ""
        done = -1
        nested: list[tuple[int, str]] = []  # YAML: (indentation, key) of what the line is inside of
        yaml = self.path.endswith((".yaml", ".yml"))
        for i, ln in enumerate(lines):
            if i in prose:
                self._add_prose(lines, i, prose[i], head, skip)
                done = prose[i]
                header = ""
            if i <= done:
                continue
            s = ln.strip()
            if i in skip:
                continue
            if yaml and s:
                deep = len(ln) - len(ln.lstrip())
                nested = [x for x in nested if x[0] < deep]
                head = " ".join(k for _, k in nested)
                if re.fullmatch(r"[\w.\"'-]+:", s):
                    nested.append((deep, s))
                    continue
            elif re.match(r"#{1,6}\s", s) or (re.fullmatch(r"\[[^\]]+\]", s)):
                head = s
            is_row = s.startswith("|") or i in tables or ("," in s and self.path.endswith((".csv", ".tsv")))
            if is_row and not header:
                header = s
            elif not is_row:
                header = ""
            if not s or re.fullmatch(r"[|\s:-]+", s):
                continue
            around = [lines[j] for j in ([i] if is_row else [i - 1, i, i + 1])
                      if 0 <= j < len(lines) and j not in skip]
            row_header = header if is_row and s != header else ""
            over = f"{head} {columns[i]}".strip() if i in columns else head
            self.passages.append(Passage(i, ln, "\n".join([over, row_header, *around]), over, row_header))

    def _add_prose(self, lines: list[str], first: int, last: int, head: str, skip: set[int]) -> None:
        """The sentences of a paragraph, which can run over several lines, or one list item."""
        block = "\n".join(lines[first:last + 1])
        item = ITEM.match(block) is not None and len(block) <= MAX_ITEM
        spans = [(0, len(block))] if item else sentences(block.replace("\n", " "))
        texts = [re.sub(r"\s*\n\s*", " ", block[a:b]).strip() for a, b in spans]
        before = [lines[first - 1]] if first and first - 1 not in skip else []
        after = [lines[last + 1]] if last + 1 < len(lines) and last + 1 not in skip else []
        topic = _TOPIC.match(texts[0]) if len(texts) > 1 else None
        for k, (a, b) in enumerate(spans):
            if k == 1 and topic:
                head = f"{head} {topic.group(1)}".strip()
            around = [*(before if k < 2 else []), *texts[max(0, k - 2):k + 3], *(after if k > len(spans) - 3 else [])]
            self.passages.append(Passage(first + block.count("\n", 0, a), texts[k], "\n".join([head, "", *around]), head, "",
                                         first + block.count("\n", 0, b)))

    @property
    def usable_text(self) -> str:
        """The text without lines that address an AI assistant."""
        if not self.injected:
            return self.text
        return "\n".join(ln for i, ln in enumerate(self.text.split("\n")) if i not in set(self.injected))

    def lines(self, p: Passage) -> list[int] | None:
        """File line range of a passage, only when the source has real line numbers."""
        return [self.start_line + p.line, self.start_line + max(p.line, p.last)] if self.start_line else None


_TOPIC = re.compile(r"\W*(\w[^:.!?\n]{1,40}):\s")  # "Aloe: likes full sun. Water every three weeks."
_SETTING = re.compile(r"\s*[\w.-]{1,60}\s*=\s*\S|\s*\w+_\w+:\s*\S")  # max_attempts = 14


def _prose_blocks(lines: list[str], skip: set[int], tables: set[int]) -> dict[int, int]:
    """First -> last line of every paragraph and list item. Headings, table rows and code blocks are not prose."""
    out: dict[int, int] = {}
    first, fenced = -1, False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("```"):
            fenced, first = not fenced, -1
            continue
        if fenced or not s or i in skip or i in tables or _SETTING.match(ln) or re.match(r"#{1,6}\s|\||\[[^\]]+\]$|[-=*_\s]+$", s):
            first = -1
        elif first < 0 or ITEM.match(ln):
            first = i
            out[i] = i
        else:
            out[first] = i
    return out


def split_row(row: str) -> list[str]:
    """Cells of a Markdown or comma-separated table row."""
    row = row.strip()
    if "|" in row:
        cells = re.split(r"(?<!\\)\|", row.removeprefix("|").removesuffix("|"))
    else:
        try:
            cells = next(csv.reader([row], skipinitialspace=True), [])
        except csv.Error:
            cells = row.split(",")
    return [c.strip() for c in cells]


def _open_tables(lines: list[str]) -> set[int]:
    """Rows of Markdown tables written without outer bars, found by their ``---|---`` line."""
    out: set[int] = set()
    for i, ln in enumerate(lines):
        if i and "|" in ln and re.fullmatch(r"\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+", ln) and "|" in lines[i - 1]:
            j = i + 1
            while j < len(lines) and "|" in lines[j]:
                j += 1
            out |= set(range(i - 1, j))
    return out


def _columns(lines: list[str]) -> dict[int, str]:
    """Lines of paragraphs that are laid out with spaces ("Every day     08:30 - 16:00"), each with the line that stands over
    them. Every such line is a statement of its own; read as running text, the times of one would belong to the next."""
    out: dict[int, str] = {}
    i = 0
    while i < len(lines):
        j = i
        while j < len(lines) and lines[j].strip():
            j += 1
        block = range(i, j)
        if sum(1 for k in block if re.search(r"\S {3,}\S", lines[k])) > 1:
            deep = [len(lines[k]) - len(lines[k].lstrip()) for k in block]
            over = lines[i].strip() if len(deep) > 1 and deep[0] < min(deep[1:]) else ""
            out |= {k: over if k > i else "" for k in block}
        i = max(j, i + 1)
    return out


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
