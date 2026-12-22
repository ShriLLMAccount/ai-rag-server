"""Citation markers (``[1]``, ``[2, 3]``) in model output.

A marker is only a *claim* by the model that source ``n`` supports the text next to it. Whether the number names a
source that was really provided is decided here; whether that source says so is decided in ``verify``.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

# Code spans are skipped: ``row[1]`` in an example is an index, not a citation.
_CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]+`", re.DOTALL)
_NUM = r"(?:source\s+|src\s+|#)?\d{1,3}"
# "84 kg[1]." is a citation, too; ``x[1]``, ``row[1] = 5``, ``args[1].name`` and ``f(x)[0]`` are not.
_MARKER = re.compile(rf"(?<![_)])(?<!\b[A-Za-z])\[\s*({_NUM}(?:\s*(?:,|;|-|–|and|&)\s*{_NUM})*)\s*\](?!\(|\s*=|\.\w|\[\D)", re.IGNORECASE)
# Things models write when they mean a citation but that name no source number.
_MALFORMED = re.compile(r"\[(?:n|x|source|sources|citation|citation needed|ref|reference)\]"
                        r"|【\d[^】\n]{0,20}】|\[\s*\^\d{1,3}\s*\]|\[\s*\d{4,}\s*\]|\(source\s+\d{1,3}\)", re.IGNORECASE)


@dataclass(frozen=True)
class Marker:
    start: int
    end: int
    numbers: tuple[int, ...]  # as written; empty for a malformed marker
    raw: str


def _code_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _CODE.finditer(text)]


def _numbers(body: str) -> tuple[int, ...]:
    out: list[int] = []
    for part in re.split(r"\s*(?:,|;|and|&)\s*", body, flags=re.IGNORECASE):
        nums = [int(x) for x in re.findall(r"\d{1,3}", part)]
        if len(nums) == 2 and nums[0] < nums[1] <= nums[0] + 20:  # a range: [1-3]
            nums = list(range(nums[0], nums[1] + 1))
        out += nums
    return tuple(dict.fromkeys(out))


def find_markers(text: str) -> list[Marker]:
    """All citation markers outside code, in order. ``numbers`` is empty for malformed ones."""
    code = _code_spans(text)
    starts = [a for a, _ in code]

    def in_code(pos: int) -> bool:
        i = bisect.bisect_right(starts, pos) - 1
        return i >= 0 and pos < code[i][1]

    found = [Marker(m.start(), m.end(), _numbers(m.group(1)), m.group(0))
             for m in _MARKER.finditer(text) if not in_code(m.start())]
    taken = {f.start for f in found}
    found += [Marker(m.start(), m.end(), (), m.group(0)) for m in _MALFORMED.finditer(text)
              if not in_code(m.start()) and m.start() not in taken]
    return sorted(found, key=lambda f: f.start)


def strip_markers(text: str) -> str:
    """Remove citation markers (with the space before them); code is left alone."""
    out: list[str] = []
    pos = 0
    for m in find_markers(text):
        start = m.start
        while start > pos and text[start - 1] in " \t":
            start -= 1
        out.append(text[pos:start])
        pos = m.end
    out.append(text[pos:])
    return "".join(out)
