"""Reading a specification without a model.

A specification is usually written with another AI and can be long. It is stored verbatim and never rewritten. Here ordinary
code finds its sections and the lists that look like requirements, acceptance criteria and restrictions, so that they can be
shown for correction before a run starts and so that a request to a model can contain the parts that matter for one step.

What is found is a *suggestion for the form*. An imported document cannot grant anything: permissions, limits and the test
command are what the user submits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..retrieval.chunking import estimate_tokens

MAX_SPEC_CHARS = 600_000
MAX_LIST = 200

KINDS = {
    "feature": "Implement a feature",
    "bugfix": "Fix a bug",
    "tests": "Add regression tests",
    "refactor": "Refactor code",
    "docs": "Improve documentation",
    "review": "Review an implementation",
    "performance": "Investigate performance",
    "phase": "Complete a development phase",
}

_HEADING = re.compile(r"^(#{1,6})\s+(\S.*?)\s*#*\s*$")
_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d{1,3}[.)])\s+(?:\[(?P<box>[ xX])\]\s+)?(?P<text>\S.*)$")
_FENCE = re.compile(r"^\s{0,3}(```+|~~~+)")
_CRITERIA = re.compile(
    r"accept\w* criteri|definition of done|done when|success criteri|completion (?:criteri|requirement)|\bcriteria\b",
    re.I,
)
_REQUIRED = re.compile(
    r"requirement|\bgoals?\b|objective|expected (?:behaviou?r|result)|\bfeatures?\b|must have|what to (?:build|do)|user stor",
    re.I,
)
_FORBIDDEN = re.compile(
    r"restrict|constraint|out of scope|non-?goals?|do not|don['’]t|must not|limits?\b|boundar|not allowed|prohibit",
    re.I,
)
_TESTING = re.compile(r"\btest(?:s|ing)?\b|verif|validation", re.I)
_DOCS = re.compile(r"\bdocument(?:s|ation)\b|\breferences?\b|\breading\b", re.I)
_NEVER = re.compile(r"^(?:do not|don['’]t|never|must not|avoid|no )\b", re.I)
_PATH = re.compile(r"`([\w@.+-]+(?:/[\w@.+-]+)*/?)`")
_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")
_COMMAND = re.compile(
    r"^\s*\$?\s*((?:python3? -m (?:pytest|unittest)|pytest|npm (?:run )?test|node --test|go test|cargo test|make \w*test\w*|"
    r"ctest|mvn test|gradle test|tox|nox)\b.*)$"
)
_WORD = re.compile(r"[a-z][a-z0-9_]{2,}", re.I)


@dataclass
class Section:
    title: str
    level: int
    start: int  # first line, counted from 1 (the heading)
    end: int
    trail: str = ""  # titles above it, "Phase 2 > Data model"
    text: str = ""

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


@dataclass
class Spec:
    sections: list[Section] = field(default_factory=list)
    criteria: list[str] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    restrictions: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    test_commands: list[str] = field(default_factory=list)
    tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "sections": [
                {"title": s.title, "level": s.level, "line": s.start, "end_line": s.end, "tokens": s.tokens}
                for s in self.sections
            ],
            "criteria": self.criteria,
            "requirements": self.requirements,
            "restrictions": self.restrictions,
            "paths": self.paths,
            "test_commands": self.test_commands,
            "tokens": self.tokens,
        }


def _add(out: list[str], text: str) -> None:
    text = " ".join(text.split())[:1000]
    if text and text not in out and len(out) < MAX_LIST:
        out.append(text)


def _items(lines: list[str]) -> list[tuple[str, bool]]:
    """Top-level list items with their continuation lines and sub-items: ``(text, has a check box)``."""
    out: list[tuple[str, bool]] = []
    depth: int | None = None
    for ln in lines:
        m = _ITEM.match(ln)
        if m:
            indent = len(m.group(1).expandtabs(4))
            if depth is None or indent <= depth:
                depth = indent
                out.append((m.group("text"), m.group("box") is not None))
            elif len(out[-1][0]) < 1000:
                out[-1] = (f"{out[-1][0]} – {m.group('text')}", out[-1][1])
        elif out and ln.strip() and ln[:1] in " \t":
            if len(out[-1][0]) < 1000:
                out[-1] = (f"{out[-1][0]} {ln.strip()}", out[-1][1])
        elif not ln.strip():
            continue
        else:
            depth = None
    return out


def parse(text: str) -> Spec:
    """One pass over the lines; headings and lists inside code blocks do not count."""
    spec = Spec(tokens=estimate_tokens(text))
    lines = text.splitlines()
    code = [False] * len(lines)
    fence = ""
    for i, ln in enumerate(lines):
        m = _FENCE.match(ln)
        if m and not fence:
            fence, code[i] = m.group(1)[0] * 3, True
        elif fence:
            code[i] = True
            if m and m.group(1).startswith(fence) and not ln.strip().strip("`~"):
                fence = ""
    heads = [
        (i, len(m.group(1)), m.group(2)) for i, ln in enumerate(lines) if not code[i] and (m := _HEADING.match(ln))
    ]
    if not heads or heads[0][0] > 0:
        first = heads[0][0] if heads else len(lines)
        if any(ln.strip() for ln in lines[:first]):
            heads.insert(0, (-1, 0, ""))
    above: list[tuple[int, str]] = []
    for n, (i, level, title) in enumerate(heads):
        stop = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        above = [a for a in above if a[0] < level]
        trail = " > ".join(t for _, t in above if t)
        above.append((level, title))
        start = max(i, 0)
        sec = Section(title, level, start + 1, stop, trail, "\n".join(lines[start:stop]))
        spec.sections.append(sec)
        body = [ln if not code[j] else "" for j, ln in enumerate(lines[start:stop], start)][1 if i >= 0 else 0 :]
        # The nearest title that says what the list is about decides; "Tests" below "Acceptance criteria" is a criterion.
        name = next(
            (
                t
                for t in [title, *(t for _, t in reversed(above[:-1]))]
                if _CRITERIA.search(t) or _FORBIDDEN.search(t) or _REQUIRED.search(t) or _DOCS.search(t)
            ),
            title,
        )
        for item, box in _items(body):
            if _CRITERIA.search(name) or box:
                _add(spec.criteria, item)
            elif _NEVER.match(item) or _FORBIDDEN.search(name):
                _add(spec.restrictions, item)
            elif _REQUIRED.search(name) or re.search(r"\b(?:must|shall|required?)\b", item, re.I):
                _add(spec.requirements, item)
        if _TESTING.search(title):
            for ln in lines[start:stop]:
                if m := _COMMAND.match(ln.strip().strip("`")):
                    _add(spec.test_commands, m.group(1).strip("` "))
    for m in _PATH.finditer(text):
        p = m.group(1)
        if ("/" in p or _EXT.search(p)) and ".." not in p and not re.fullmatch(r"[\d./]+", p):
            _add(spec.paths, p)
    return spec


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)}


def select(spec: Spec, about: str, budget_tokens: int) -> tuple[str, list[str]]:
    """The parts of a specification for one step: everything if it fits, otherwise the sections that share most words with
    ``about``, in their original order. Returns the text and the titles of the sections left out."""
    if spec.tokens <= budget_tokens:
        return "\n".join(s.text for s in spec.sections), []
    want = _words(about)
    ranked = sorted(range(len(spec.sections)), key=lambda i: (-_score(spec.sections[i], want), i))
    keep: set[int] = set()
    used = 0
    for i in ranked:
        cost = spec.sections[i].tokens + 1
        if used + cost <= budget_tokens:
            keep.add(i)
            used += cost
    out, dropped = [], []
    for i, s in enumerate(spec.sections):
        if i in keep:
            out.append(s.text)
        else:
            dropped.append(s.title or "(introduction)")
    return "\n".join(out), dropped


def _score(s: Section, want: set[str]) -> float:
    title, body = _words(f"{s.trail} {s.title}"), _words(s.text)
    rules = 2.0 if _FORBIDDEN.search(s.title) or _CRITERIA.search(s.title) else 0.0
    return rules + 3 * len(want & title) + len(want & body) / (1 + len(body)) ** 0.3
