"""What one request to a model contains.

Two kinds of parts: *required* ones (the task, criteria, restrictions, the current step, answers of the user) are never
shortened silently; if they do not fit, the run stops and says so. The specification is required too, but may be long: at least
its shortest version has to fit, and that version names the sections it leaves out. *Optional* parts (files, notes) are added in
the order of their usefulness while there is room. Everything that was included, shortened or left out is recorded with its size,
so that one can later see why a model did not know something.

Token counts are estimates (about four characters per token), hence the safety margin.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..core.redaction import redact
from ..retrieval.chunking import estimate_tokens

MARGIN = 0.12
NAMES_TOKENS = 80  # for the names of files that do not fit


class ContextTooSmall(Exception):
    """``refused``: a finished request was too long, which a shorter one can cure. Otherwise the task itself does not fit."""

    def __init__(self, needed: int, room: int, *, refused: bool = False) -> None:
        self.refused = refused
        self.message = (
            f"a request of about {needed} tokens was refused as too long for this model. Choose a model with a larger context window, or lower the"
            " limit 'context' of the run"
            if refused
            else
            f"the task itself needs about {needed} tokens, but one request to this model has room for about {room}."
            " Shorten the task or the criteria, split it, or choose a model with a larger context window"
        )
        super().__init__(self.message)


@dataclass
class Part:
    kind: str  # request, criteria, file, outline, test_result, spec, memory ...
    title: str
    text: str
    ref: str = ""  # path or id
    sha256: str = ""
    mode: str = "complete"  # complete | excerpt | outline
    why: str = ""
    required: bool = False
    smaller: Part | None = None  # used if this one does not fit
    rank: int = 5  # optional parts with a lower rank get the room first

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text) + 6

    def smallest(self) -> Part:
        p = self
        while p.smaller is not None and p.smaller.tokens < p.tokens:
            p = p.smaller
        return p

    def record(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "title": self.title, "tokens": self.tokens, "mode": self.mode}
        for k in ("ref", "why"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.sha256:
            d["sha256"] = self.sha256[:16]
        return d


@dataclass
class Built:
    text: str
    included: list[Part] = field(default_factory=list)
    left_out: list[dict[str, Any]] = field(default_factory=list)
    room: int = 0
    used: int = 0

    def shortened(self, p: Part, shown: Part) -> None:
        why = f"no room; shown as {shown.mode}"
        self.left_out.append({"kind": p.kind, "title": p.title, "ref": p.ref, "tokens": p.tokens, "why": why})

    def manifest(self) -> dict[str, Any]:
        return {
            "room_tokens": self.room,
            "used_tokens": self.used,
            "included": [p.record() for p in self.included],
            "left_out": self.left_out,
        }


def data_block(path: str, text: str, note: str = "") -> tuple[str, int]:
    """A file as a model sees it: marked as content, secrets hidden. Returns also how many values were hidden."""
    clean, hidden = redact(text)
    clean = re.sub(r"<{3,}(\s*DATA)", r"<<\1", re.sub(r"DATA(\s*)>{3,}", r"DATA\1>>", clean)).rstrip("\n")
    path, note = (" ".join(re.sub(r"[<>]{3,}", "..", x).split()) for x in (path, note))
    return f"<<<DATA {path}{f' ({note})' if note else ''}\n{clean}\nDATA>>>", hidden


def room_for_input(window: int, answer_tokens: int) -> tuple[int, int]:
    """Tokens for the input and for the answer. A small window is shared, so that the answer keeps at least a quarter."""
    answer = min(answer_tokens, max(256, int(window * 0.4)))
    return max(0, int((window - answer) * (1 - MARGIN))), answer


def build(parts: list[Part], room: int) -> Built:
    """``parts`` in the order in which they appear in the request; the room is given to them in the order of ``rank``."""
    out = Built("", room=room)
    needed = sum(p.smallest().tokens for p in parts if p.required)
    if needed > room:
        raise ContextTooSmall(needed, room)
    left = room - needed
    # Files that do not fit are named, so that nobody takes them for not existing. Room for that is kept before it is given away.
    kept = min(NAMES_TOKENS, left) if sum(p.tokens for p in parts) > room else 0
    left -= kept
    chosen: list[tuple[int, Part]] = []
    for i, p in enumerate(parts):
        if not p.required or not p.text.strip():
            continue
        cand, least = p, p.smallest().tokens
        while cand.tokens - least > left:
            cand = cand.smaller or p.smallest()
        left -= cand.tokens - least
        chosen.append((i, cand))
        if cand is not p:
            out.shortened(p, cand)
    seen: set[tuple[str, str]] = {(p.ref, p.sha256) for _, p in chosen if p.ref}
    for i, p in sorted(((i, p) for i, p in enumerate(parts) if not p.required), key=lambda x: (x[1].rank, x[0])):
        if not p.text.strip():
            continue
        if p.ref and (p.ref, p.sha256) in seen:
            continue
        cand: Part | None = p
        while cand is not None and cand.tokens > left:
            cand = cand.smaller
        if cand is None:
            out.left_out.append(
                {"kind": p.kind, "title": p.title, "ref": p.ref, "tokens": p.tokens, "why": "no room"}
            )
            continue
        if cand is not p:
            out.shortened(p, cand)
        chosen.append((i, cand))
        left -= cand.tokens
        if p.ref:
            seen.add((p.ref, p.sha256))
    out.included = [p for _, p in sorted(chosen, key=lambda x: x[0])]
    if (gone := missing_files(out)) and kept >= 25:
        n = len(gone)
        while n and estimate_tokens(note := _not_shown(gone, n)) + 6 > kept:
            n -= 1
        if n or estimate_tokens(note := _not_shown(gone, 0)) + 6 <= kept:
            out.included.insert(max(0, len(out.included) - 1), Part("left_out", "", note))
    sections: list[str] = []
    last = ""
    for p in out.included:
        head = f"## {p.title}\n" if p.title and p.title != last else ""
        last = p.title
        sections.append(head + p.text)
    out.text = "\n\n".join(sections)
    out.used = estimate_tokens(out.text)
    return out


def missing_files(built: Built) -> list[str]:
    """Files that a request should have shown and of which it contains nothing."""
    there = {p.ref for p in built.included if p.ref}
    return list(dict.fromkeys(d["ref"] for d in built.left_out if d["kind"] == "file" and d["ref"] and d["ref"] not in there))


def _not_shown(paths: list[str], n: int) -> str:
    if not n:
        return f"({len(paths)} more files are not shown for lack of room.)"
    return f"(Not shown for lack of room: {', '.join(paths[:n])}{f' and {len(paths) - n} more' if len(paths) > n else ''}.)"


def excerpt(text: str, ranges: list[tuple[int, int]], *, pad: int = 2) -> tuple[str, int]:
    """Some line ranges of a file with their line numbers noted in between. Returns also how many lines are shown."""
    lines = text.split("\n")
    merged: list[list[int]] = []
    for a, b in sorted((max(1, a - pad), min(len(lines), b + pad)) for a, b in ranges):
        if merged and a <= merged[-1][1] + 3:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, shown = [], 0
    for a, b in merged:
        out.append(f"[lines {a} to {b} of {len(lines)}]")
        out += lines[a - 1 : b]
        shown += b - a + 1
    return "\n".join(out), shown
