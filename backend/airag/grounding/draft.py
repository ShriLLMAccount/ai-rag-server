"""What a strict draft looks like and how the application reads it.

The model is asked for JSON with the passage it relies on first and the answer second. Copying a passage before
answering keeps small models on the documents, and a copied passage can be verified letter by letter. Not every server
enforces a schema, so any text is accepted: what is not the requested JSON is read as a plain answer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .evidence import Passage, Source
from .text import terms

MAX_QUOTE = 300
# One passage, not a list: asked for several, a 1.7B model copied unrelated ones and answered from those. No source
# number: the application finds the copy itself, and the same model nearly always wrote 1 and then read source 1.
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "quote": {"type": "string", "maxLength": MAX_QUOTE},
        "answer": {"type": "string", "maxLength": 2000},
    },
    "required": ["quote", "answer"], "additionalProperties": False,
}
_ECHO = re.compile(r"<source\b[^>\n]{0,400}>.*?(?:</source>|\Z)", re.DOTALL | re.IGNORECASE)
_THINK = re.compile(r"^\s*<think(?:ing)?>.*?</think(?:ing)?>", re.DOTALL | re.IGNORECASE)
_ANSWER = re.compile(r'"answer"\s*:\s*"((?:[^"\\]|\\.){0,8000})')
_QUOTE = re.compile(r'(?:"source"\s*:\s*(\d{1,3})\s*,\s*)?"quote"\s*:\s*"((?:[^"\\]|\\.){0,2000})"')


@dataclass
class Draft:
    text: str
    quotes: list[tuple[int, str]] = field(default_factory=list)  # (source number as written or 0, copied text)
    structured: bool = False


def _unescape(s: str) -> str:
    try:
        return str(json.loads(f'"{s}"', strict=False))
    except ValueError:
        return s.rstrip("\\").replace('\\"', '"').replace("\\n", "\n")


def read_draft(raw: str) -> Draft:
    """The answer and the copied passages in a model's reply. Accepts broken, truncated and plain-text replies."""
    # JSON escapes can hold half of a surrogate pair, which no database or response can store.
    draft = _read(raw)
    draft.text = _storable(draft.text)
    draft.quotes = [(n, _storable(q)) for n, q in draft.quotes]
    return draft


def _storable(s: str) -> str:
    return s.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _read(raw: str) -> Draft:
    body = raw = _THINK.sub("", raw, count=1).strip()
    start = body.find("{")
    if start >= 0 and '"answer"' in body[start:]:
        try:
            data, _ = json.JSONDecoder(strict=False).raw_decode(body[start:])
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("answer"), str):
            items = data.get("evidence") if isinstance(data.get("evidence"), list) else [data]
            quotes = [(e["source"] if isinstance(e.get("source"), int) else 0, e["quote"].strip()) for e in items[:10]
                      if isinstance(e, dict) and isinstance(e.get("quote"), str) and e["quote"].strip()]
            return Draft(data["answer"].strip(), quotes, True)
        m = _ANSWER.search(body, start)
        if m:  # cut off by the output limit, or slightly invalid
            return Draft(_unescape(m.group(1)).strip(),
                         [(int(n or 0), _unescape(q).strip()) for n, q in _QUOTE.findall(body[start:])[:10]], True)
    return Draft(_ECHO.sub(" ", raw).strip())  # small models sometimes copy whole sources in front of their answer


_MARKS = re.compile(r"[\s|*`>#\"“”]+|[.,;:]+(?=[\s|*`\"”]|$)|(?<=\s)[-–]+(?=\s)")


def _plain(s: str) -> str:
    """Lower case, without Markdown marks and the punctuation between words; "17:00" and "4.27" stay as they are."""
    return re.sub(r" +", " ", _MARKS.sub(" ", s)).strip(" -").lower()


def locate(quote: str, number: int, sources: list[Source]) -> tuple[Source, list[Passage]] | None:
    """Where a copied passage really stands; the source the model named is tried first. Whitespace, punctuation between
    words, Markdown marks and letter case may differ, words and numbers may not. Very short copies prove nothing."""
    q = _plain(quote)
    if len(quote) >= MAX_QUOTE - 2 and " " in q:
        q = q.rsplit(" ", 1)[0]  # cut off by the schema's length limit, probably inside a word
    if len(q) < 8 and not (terms(quote) and re.search(r"\d", q)):
        return None
    for s in sorted(sources, key=lambda s: s.n != number):
        joined, spans = " ", []
        for p in s.passages:
            if t := _plain(p.text):
                spans.append((len(joined), len(joined) + len(t), p))
                joined += t + " "
        at = joined.find(f" {q} ")
        if at >= 0:
            return s, [p for a, b, p in spans if a < at + 1 + len(q) and b > at + 1]
    return None
