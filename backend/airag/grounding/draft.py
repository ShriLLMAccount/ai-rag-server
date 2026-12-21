"""What a strict draft looks like and how the application reads it.

The model is asked for JSON with the passages it relies on first and the answer second. Copying a passage before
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
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "evidence": {
            "type": "array", "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {"source": {"type": "integer"}, "quote": {"type": "string", "maxLength": MAX_QUOTE}},
                "required": ["source", "quote"], "additionalProperties": False,
            },
        },
        "answer": {"type": "string", "maxLength": 2000},
    },
    "required": ["evidence", "answer"], "additionalProperties": False,
}
_ECHO = re.compile(r"<source\b[^>\n]{0,400}>.*?(?:</source>|\Z)", re.DOTALL | re.IGNORECASE)
_THINK = re.compile(r"^\s*<think(?:ing)?>.*?</think(?:ing)?>", re.DOTALL | re.IGNORECASE)
_ANSWER = re.compile(r'"answer"\s*:\s*"((?:[^"\\]|\\.){0,8000})')
_QUOTE = re.compile(r'"source"\s*:\s*(\d{1,3})\s*,\s*"quote"\s*:\s*"((?:[^"\\]|\\.){0,2000})"')


@dataclass
class Draft:
    text: str
    quotes: list[tuple[int, str]] = field(default_factory=list)  # (source number as written, copied text)
    structured: bool = False


def _unescape(s: str) -> str:
    try:
        return str(json.loads(f'"{s}"', strict=False))
    except ValueError:
        return s.rstrip("\\").replace('\\"', '"').replace("\\n", "\n")


def read_draft(raw: str) -> Draft:
    """The answer and the copied passages in a model's reply. Accepts broken, truncated and plain-text replies."""
    body = raw = _THINK.sub("", raw, count=1).strip()
    start = body.find("{")
    if start >= 0 and '"answer"' in body[start:]:
        try:
            data, _ = json.JSONDecoder(strict=False).raw_decode(body[start:])
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("answer"), str):
            items = data.get("evidence") if isinstance(data.get("evidence"), list) else [data]
            quotes = [(e["source"], e["quote"].strip()) for e in items[:10] if isinstance(e, dict)
                      and isinstance(e.get("source"), int) and isinstance(e.get("quote"), str) and e["quote"].strip()]
            return Draft(data["answer"].strip(), quotes, True)
        m = _ANSWER.search(body, start)
        if m:  # cut off by the output limit, or slightly invalid
            return Draft(_unescape(m.group(1)).strip(),
                         [(int(n), _unescape(q).strip()) for n, q in _QUOTE.findall(body[start:])[:10]], True)
    return Draft(_ECHO.sub(" ", raw).strip())  # small models sometimes copy whole sources in front of their answer


def _plain(s: str) -> str:
    return re.sub(r"[\s|*_`>#\"“”]+", " ", s).strip(" .,;:-").lower()


def locate(quote: str, number: int, sources: list[Source]) -> tuple[Source, list[Passage]] | None:
    """Where a copied passage really stands; the source the model named is tried first. Whitespace, Markdown marks and
    letter case may differ, words may not. Very short copies prove nothing and are ignored."""
    q = _plain(quote)
    if len(q) < 8 and not (terms(quote) and re.search(r"\d", q)):
        return None
    for s in sorted(sources, key=lambda s: s.n != number):
        joined, spans = "", []
        for p in s.passages:
            t = _plain(p.text)
            if t:
                spans.append((len(joined), len(joined) + len(t), p))
                joined += t + " "
        # A copied sentence can start with the punctuation that ended the previous line in ``joined``.
        at = joined.find(q)
        if at < 0:
            flat, flat_q = (re.sub(r"[ .,;:-]+", " ", x) for x in (joined, q))
            if flat_q.strip() and flat_q in flat:  # same words, other punctuation: find the lines by overlap
                hit = [p for a, b, p in spans if (w := re.sub(r"[ .,;:-]+", " ", joined[a:b]).strip()) and
                       (w in flat_q or flat_q in w)]
                if hit:
                    return s, hit
            continue
        return s, [p for a, b, p in spans if a < at + len(q) and b > at]
    return None
