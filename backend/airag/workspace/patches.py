"""Patch proposals with explicit human approval.

A patch records, for every file it touches, the SHA-256 of the file as it was
when the patch was generated (``base_sha256``; ``None`` for new files) and the
proposed new content. Applying a patch:

1. Re-verifies every base hash. If anything changed since generation, the
   patch is marked ``stale`` and nothing is written.
2. Prepares everything beside the workspace, in ``<data>/patch-backups/<patch_id>``: the new contents, a second name for every original and a
   list of both. This is the part that needs room on the disk, and until it is done no file of the workspace has changed.
3. Moves the new files to their places. If one cannot be moved, or the end cannot be recorded, the originals are moved back. Neither needs
   room for contents, so a disk that is full by then does not stand in the way.
4. Records the end together with its audit entry.

After a crash in between, the originals are moved back at the next start (``recover``), which can be interrupted and repeated. A file that
somebody has changed in the meantime is never replaced; it is named, and its original is kept.

Where the data and the workspaces are on different file systems, files cannot be moved from one to the other. They are copied then, and the way
back needs room. What cannot be put back is named, its original is kept, and it is tried again when there is room.

Model-generated content is never applied without an explicit approval call.
"""

from __future__ import annotations

import contextlib
import difflib
import errno
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import threading
from collections.abc import Container, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from .. import outcome
from ..core.audit import audit
from ..db import Database, dumps, loads, new_id, now
from . import safefs
from .safefs import PathError
from .service import MAX_EDIT_BYTES, WorkspaceError, WorkspaceService, sha256

log = logging.getLogger("airag.patches")

MAX_PATCH_FILES = 200
ROOM_TO_RECORD = 1 << 20  # beside the files themselves: for the record of the end in the database
MOST = 5000  # entries of a folder that is deleted so that it can be brought back


class PatchError(Exception):
    """``more``: for the answer to the request, beside the message. ``whole``: no file of the workspace is left changed."""

    def __init__(self, message: str, status: int = 400, *, whole: bool = True, **more: Any) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.whole = whole
        self.more = more


# What of the storage has nothing to do with the patch itself: what is said, what can be done, and the status of the answer.
_IN_THE_WAY = {
    outcome.FULL: ("the server's storage is full", "Free disk space, then apply it again", 507),
    outcome.NOT_WRITABLE: ("the server's storage cannot be written", "The administrator must look at it; then apply it again", 503),
    outcome.BUSY: ("the database was busy", "Apply it again in a moment", 503),
}


class _Drifted(Exception):
    """A file was changed by somebody else while the patch was being applied."""


@dataclass
class _Back:
    """What became of the way back. ``left``: still as the patch wrote it. ``edited``: changed by somebody since, and not touched."""

    restored: list[str] = field(default_factory=list)
    edited: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)  # its original is not there, or not complete
    left: list[str] = field(default_factory=list)
    why: str = ""

    def in_words(self) -> str:
        parts = []
        if self.left:
            parts.append(f"{', '.join(self.left)[:300]} could not be restored{f' ({self.why})' if self.why else ''}; the originals are kept and this is tried again")
        if self.edited:
            parts.append(f"{', '.join(self.edited)[:300]} changed in the meantime and were not touched; the originals are kept (could not roll back automatically)")
        if self.lost:
            parts.append(f"{', '.join(self.lost)[:300]}: there is no complete original to put back (could not roll back automatically)")
        return "; ".join(parts)


def _lines(text: str) -> list[str]:
    """Split at line feeds only. ``splitlines()`` also splits at form feeds and the like, which no viewer of a diff does."""
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def unified_diff(path: str, old: str | None, new: str | None) -> str:
    a = _lines(old or "")
    b = _lines(new or "")
    if a and not a[-1].endswith("\n"):
        a[-1] += "\n\\ No newline at end of file\n"
    if b and not b[-1].endswith("\n"):
        b[-1] += "\n\\ No newline at end of file\n"
    fa = "/dev/null" if old is None else f"a/{path}"
    fb = "/dev/null" if new is None else f"b/{path}"
    return "".join(difflib.unified_diff(a, b, fa, fb, n=3))


# ---------------------------------------------------------------------------
# Unified diff parsing / application (strict context matching)
# ---------------------------------------------------------------------------
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NO_END = "\n"  # at the end of a hunk's line: the file ends here without a line end (a line cannot contain it otherwise)


def parse_unified_diff(text: str) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    hunk: dict[str, Any] | None = None
    lines = [ln.removesuffix("\n") for ln in _lines(text)]
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = ln[4:].split("\t")[0].strip()
            new = lines[i + 1][4:].split("\t")[0].strip()
            name = {"old": None if old == "/dev/null" else re.sub(r"^a/", "", old), "new": None if new == "/dev/null" else re.sub(r"^b/", "", new)}
            if cur is None or not cur.get("renamed") or cur["hunks"] or {k: cur[k] for k in name} != name:
                cur = {**name, "hunks": []}
                files.append(cur)
            hunk = None
            i += 2
            continue
        m = _HUNK.match(ln)
        if m and cur is not None:
            hunk = {"old_start": int(m.group(1)), "lines": []}
            cur["hunks"].append(hunk)
        elif ln.startswith("rename from ") and i + 1 < len(lines) and lines[i + 1].startswith("rename to "):
            # Git writes the two lines above the changes, and nothing else if only the name changes.
            cur, hunk = {"old": ln[12:].strip(), "new": lines[i + 1][10:].strip(), "hunks": [], "renamed": True}, None
            files.append(cur)
            i += 1
        elif hunk is not None and ln[:1] in (" ", "+", "-"):
            hunk["lines"].append(ln)
        elif hunk is not None and ln in ("", "\r"):
            hunk["lines"].append(" " + ln)
        elif ln.startswith("\\ No newline"):
            if hunk is not None and hunk["lines"]:
                hunk["lines"][-1] = hunk["lines"][-1] + _NO_END
        i += 1
    return files


def apply_hunks(original: str, hunks: list[dict[str, Any]]) -> str:
    src = original.split("\n")
    trailing_nl = original.endswith("\n")
    if trailing_nl:
        src = src[:-1]
    # A diff that was written or sent with other line ends than the file has.
    has_cr = any(ln.endswith("\r") for ln in src)
    cr = {ln.removesuffix(_NO_END).endswith("\r") for h in hunks for ln in h["lines"]}

    def ends(ln: str) -> str:
        ln = ln[1:].removesuffix(_NO_END)
        return ln.removesuffix("\r") if not has_cr else ln + "\r" if cr == {False} else ln

    out: list[str] = []
    pos = 0
    no_nl_end = False
    for h in hunks:
        old_block = [ends(ln) for ln in h["lines"] if ln[:1] in (" ", "-")]
        new_block = [ends(ln) for ln in h["lines"] if ln[:1] in (" ", "+")]
        no_nl_end = any(ln.endswith(_NO_END) and ln[:1] in (" ", "+") for ln in h["lines"])
        start = max(0, h["old_start"] - 1) if old_block else h["old_start"]
        # Find the block at the declared position, else search nearby (fuzz on offset only).
        found = -1
        for delta in range(0, 200):
            for cand in (start + delta, start - delta):
                if pos <= cand <= len(src) - len(old_block) and src[cand:cand + len(old_block)] == old_block:
                    found = cand
                    break
            if found >= 0:
                break
        if found < 0:
            raise PatchError("diff does not apply: context mismatch", 409)
        out += src[pos:found]
        out += new_block
        pos = found + len(old_block)
    rest = src[pos:] if original else []
    out += rest
    text = "\n".join(out)
    if rest:
        return text + ("\n" if trailing_nl else "")  # the end of the file is not part of the change
    return text.removesuffix("\r") if no_nl_end else text + ("\n" if out else "")


# ---------------------------------------------------------------------------
# Extract proposed edits from model output
# ---------------------------------------------------------------------------
_DIFF_FENCE = re.compile(r"```(?:diff|patch)\s*\n(.*?)```", re.S)

CODE_MODE_INSTRUCTIONS = (
    "When proposing code changes, output each changed file in full using exactly this format:\n"
    "<<<FILE relative/path/to/file.ext\n<entire new file content>\nFILE>>>\n"
    "To delete a file use <<<DELETE relative/path>>>. Alternatively provide a unified diff in a ```diff block. "
    "Changes are only proposals: the user reviews a diff and must approve before anything is written. "
    "Never propose changes to files outside the project, to .git internals or to credentials."
)


def _file_blocks(text: str) -> Iterator[tuple[str, str]]:
    """Yield (path, content) for ``<<<FILE path\\n...\\nFILE>>>`` blocks in one linear pass.

    Model output is untrusted: a regex with a lazy ``(.*?)`` rescans the whole remainder for every unterminated
    opener (quadratic; 128 KB took 13 s with the GIL held). Here a missing terminator ends the scan, because no
    later opener can have one either, and a malformed header only skips ahead.
    """
    n = len(text)
    pos = 0
    while True:
        i = text.find("<<<FILE", pos)
        if i < 0:
            return
        j = i + 7
        k = j
        while k < n and text[k].isspace():
            k += 1
        if k == j or k >= n:
            pos = i + 1
            continue
        nl = text.find("\n", k)
        if nl < 0:
            return  # no header can be completed any more
        gt = text.find(">", k, nl)
        if gt >= 0:
            pos = gt + 1  # openers before the '>' on this line would fail the same way
            continue
        name = text[k:nl].strip()
        end = text.find("\nFILE>>>", nl + 1)
        if end < 0:
            return  # unterminated: neither this nor any later block can be closed
        if name:
            yield name, text[nl + 1:end]
        pos = end + 8


def _delete_blocks(text: str) -> Iterator[str]:
    """Yield paths of ``<<<DELETE path>>>`` markers in one linear pass."""
    n = len(text)
    pos = 0
    while True:
        i = text.find("<<<DELETE", pos)
        if i < 0:
            return
        j = i + 9
        k = j
        while k < n and text[k].isspace():
            k += 1
        if k == j or k >= n:
            pos = i + 1
            continue
        m = k
        while m < n and text[m] not in "\n>":
            m += 1
        if m >= n:
            return
        if text[m] == "\n":
            pos = m + 1
            continue
        if text.startswith(">>>", m) and text[k:m].strip():
            yield text[k:m].strip()
            pos = m + 3
        else:
            pos = m + 1


def extract_edits(text: str) -> tuple[dict[str, str | None], list[dict[str, Any]]]:
    """Return (full-file edits {path: content|None for delete}, parsed diffs)."""
    edits: dict[str, str | None] = {}
    for path, body in _file_blocks(text):
        edits[path] = body + "\n"
    for path in _delete_blocks(text):
        edits[path] = None
    diffs: list[dict[str, Any]] = []
    for m in _DIFF_FENCE.finditer(text):
        diffs += parse_unified_diff(m.group(1))
    return edits, diffs


# ---------------------------------------------------------------------------
# Change blocks with search/replace (coding agents)
# ---------------------------------------------------------------------------
@dataclass
class EditBlock:
    path: str
    kind: str                                   # write | edit | delete
    content: str = ""
    edits: list[Edit] = field(default_factory=list)
    error: str = ""
    closed: bool = True                         # False: the end mark was missing or written in another way


# What to find and what to put there. A third entry lists other readings, for a text that itself contains a ======= line.
Edit = tuple[str, str] | tuple[str, str, list[tuple[str, str]]]

# These run over whole answers. A model can loop on spaces or line breaks, so every line is stripped first and no pattern has
# two neighbouring parts that match the same characters: the time stays proportional to the length.
# Seen with real models: "FILE: <<<FILE a.py" and "<<<<<<< FILE a.py".
_KIND = re.compile(r"(?:(?:FILE|EDIT|DELETE)[ \t:*`]*)?<{3,9}[ \t]*(FILE|EDIT|DELETE)(?=[ \t:])")
# DATA>>> is how files are ended when the agent shows them; small models copy it. It never stands in a shown text itself.
_CLOSE = re.compile(r"(?:<<<[ \t]*)?(?:(?:END[ _]?)?(?:FILE|EDIT)|END|DATA)[ \t]*>>>")
# Only looked for in a block without a proper end mark: </FILE>, FILE>>, >>>FILE, <<<FILE>>>, FILE>>>. DATA>>}> or just >>>
_CLOSE_LIKE = re.compile(r"(?:(?:<{0,3}/?(?:END[ _]?)?(?:FILE|EDIT)|DATA[ \t]*>)[ \t]*>[>})\]]{0,3}|>>>[ \t]*(?:/?(?:END[ _]?)?(?:FILE|EDIT))?)\.?")
# The same for whole files only, because it ends a part of an EDIT block: >>>>>>>, >>>>>>> REPLACE, >>>>>>> FILE>>>
_CLOSE_WHOLE = re.compile(r">{4,9}[ \t]*(?:(?:REPLACE|FILE|END|EDIT|DATA)[ \t]*>{0,9})?")
# Any other line of nothing but such words and signs: <<<FILE_END>>>, <<<END OF FILE>>>, [/FILE]>>
_CLOSE_ANY = re.compile(r"(?=.*(?:<<|>>))[<>/|{}\[\]_ \t:.-]*(?:(?:END|EOF|OF|FILE|EDIT|DATA)[<>/|{}\[\]_ \t:.-]*)+")
_SEARCH = re.compile(r"^[ \t]*<{5,9}[ \t]*(?:SEARCH|ORIGINAL|OLD|HEAD)\b")
_SPLIT = re.compile(r"^[ \t]*={5,9}[ \t]*$")
_REPLACE = re.compile(r"^[ \t]*>{5,9}[ \t]*(?:$|(?:REPLACE|UPDATED|NEW)\b)")
_FENCE_LINE = re.compile(r"(?:`{3,}|~{3,})[ \t]*[\w+.:/#-]*")
_PATH = re.compile(r"(?:[\w@.+-]+/)*[\w@.+-]+")
MAX_SPLITS = 20


def _opens(ln: str) -> tuple[str, str] | None:
    """Kind and path of a line like ``<<<FILE src/a.py``."""
    if "<<<" not in ln or len(ln) > 2000:
        return None
    t = ln.strip(" \t`*")
    m = _KIND.match(t)
    if not m:
        return None
    path = t[m.end():].lstrip(" \t:").rstrip(" \t>").strip(" \t`*\"'")
    return (m.group(1), path) if 0 < len(path) <= 500 and "<" not in path and ">" not in path else None


def _closes(ln: str, how: re.Pattern[str] = _CLOSE) -> bool:
    return ">" in ln and len(ln) < 200 and how.fullmatch(ln.strip(" \t`")) is not None


def _is_fence(ln: str) -> bool:
    return len(ln) < 500 and _FENCE_LINE.fullmatch(ln.strip()) is not None


def _named(ln: str) -> str:
    """The file a line names if it does nothing else, like ``### `src/a.py`:``"""
    if len(ln) > 600:
        return ""
    t = ln.lstrip(" \t#*`>-\"").rstrip(" \t*`\":")
    if t[:4].lower() == "file":
        t = t[4:].lstrip(" \t:`*\"")
    return t if _PATH.fullmatch(t) else ""


def change_blocks(text: str, known: Container[str] = ()) -> tuple[list[EditBlock], str, str]:
    """``<<<FILE``, ``<<<EDIT`` and ``<<<DELETE`` blocks of a model's answer, in one pass over its lines.

    Returns the blocks, the text around them, and the path of a last block that has no end mark ("" if there is none).
    A block also ends where the next one begins. Search/replace parts with a file name on the line above and without the
    ``<<<EDIT`` around them are understood, too, and ``FILE src/a.py`` without the ``<<<`` if that is one of the ``known`` files.
    """
    blocks: list[EditBlock] = []
    rest: list[str] = []
    cur: EditBlock | None = None
    body: list[str] = []
    loose = False
    prose = False                                # text stands between the last end mark and here

    def finish(closed: bool = True) -> None:
        nonlocal cur, body, loose, prose
        if cur is not None:
            prose = False
            if not closed and not loose:
                cur.closed = False
                whole = cur.kind == "write" and not any(_SEARCH.match(x) for x in body)
                at = next((i for i in range(len(body) - 1, -1, -1)
                           if _closes(body[i], _CLOSE_LIKE) or _closes(body[i].replace(cur.path, ""), _CLOSE_ANY)
                           or whole and _closes(body[i], _CLOSE_WHOLE)), None)
                if at is None and whole:
                    at = _bare_end(cur.path, body)
                if at is None and whole and not _is_markdown(cur.path) and (end := _fence_end(body)):
                    rest.extend(body[end:])
                    body = body[:end]
                elif at is not None:
                    rest.extend(body[at + 1:])
                    body = body[:at]
            parts = any(_SEARCH.match(x) for x in body)
            if cur.kind == "write" and parts and _SEARCH.match(next((x for x in body if x.strip()), "")):
                cur.kind = "edit"                # the parts of an edit in the wrong kind of block
            if cur.kind == "edit":
                cur.edits, cur.error = _search_replace(body)
            else:
                cur.content = _file_text(cur.path, body)
                if parts:
                    cur.error = "the text of the file contains <<<<<<< SEARCH lines; use an EDIT block for parts of a file"
            blocks.append(cur)
        cur, body, loose = None, [], False

    lines = text.replace("\r\n", "\n").split("\n")      # not splitlines(): a form feed is no line end
    for n, ln in enumerate(lines):
        if found := _opens(ln):
            finish(closed=False)
            kind, path = found
            if kind == "DELETE":
                blocks.append(EditBlock(path, "delete"))
            else:
                cur = EditBlock(path, "write" if kind == "FILE" else "edit")
        elif cur is not None and not loose:
            if _closes(ln):
                finish()
            else:
                body.append(ln)
        elif loose:
            body.append(ln)
            if _REPLACE.match(ln):
                path = cur.path if cur else ""
                finish()
                rest.append(path)              # the next part may follow without repeating the name
        elif (ln.startswith(("FILE ", "FILE:")) and (path := _named(ln)) in known
              and not _is_fence(next((x for x in lines[n + 1:n + 4] if x.strip()), "```"))):
            cur = EditBlock(path, "write")
        elif _SEARCH.match(ln):
            name = next((x for x in reversed(rest[-3:]) if x.strip() and not _is_fence(x)), "")
            if path := _named(name):
                cur, body, loose = EditBlock(path, "edit"), [ln], True
            else:
                rest.append(ln)
        else:
            if prose and blocks and blocks[-1].kind == "write" and "FILE" in ln and _closes(ln):
                blocks[-1].error = ("a second end mark follows after more text, so it is not clear where the file ends."
                                    " If the file itself contains such marks, change it with an EDIT block")
            prose = prose or bool(ln.strip()) and not _is_fence(ln)
            rest.append(ln)
    unfinished = cur.path if cur is not None else ""
    finish(closed=False)
    merged: list[EditBlock] = []
    for b in blocks:                            # several edits of one file are one change
        if b.kind == "edit" and merged and merged[-1].kind == "edit" and merged[-1].path == b.path:
            merged[-1].edits += b.edits
            merged[-1].error = merged[-1].error or b.error
        else:
            merged.append(b)
    return merged, "\n".join(rest), unfinished


def _is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown", ".mdx"))


def _bare_end(path: str, body: list[str]) -> int | None:
    """The line that ends a file with the word FILE alone. After it nothing but signs or a call may follow; EOF or END can belong to a script."""
    n, junk = len(body) - 1, None
    while n >= 0 and (not (t := body[n].strip()) or len(t) < 200 and set(t) <= set("<>") or t.startswith("<<<CALL")):
        junk, n = n if body[n].strip() else junk, n - 1
    if n > 0 and body[n].strip() in ("FILE", "END FILE", "FILE END", "FILE:"):
        return n
    return junk if path.endswith(".py") else None         # such a line is never Python


def _fence_end(body: list[str]) -> int:
    """How many lines belong to a file whose end mark is missing and that a code fence ends; words may follow. 0: no such fence."""
    marks = [i for i, x in enumerate(body) if _is_fence(x)]
    if not marks or body[marks[-1]].strip() not in ("```", "~~~"):
        return 0
    opened = not any(x.strip() for x in body[:marks[0]])
    return marks[-1] + 1 if opened == (len(marks) % 2 == 0) else 0


def _file_text(path: str, body: list[str]) -> str:
    """The lines of a file; without the code fence that many models put around them, or only at the end."""
    lines = list(body)
    while lines and not lines[0].strip():
        lines.pop(0)
    tail = len(lines)
    while tail and not lines[tail - 1].strip():
        tail -= 1
    if tail >= 2 and _is_fence(lines[0]) and lines[tail - 1].strip() in ("```", "~~~"):
        info = lines[0].strip().strip("`~").strip().lower()
        if not _is_markdown(path) or info in ("markdown", "md"):
            lines = lines[1:tail - 1]
    elif tail >= 2 and not _is_markdown(path) and lines[tail - 1].strip() in ("```", "~~~") and sum(map(_is_fence, lines)) % 2:
        lines = lines[:tail - 1]                 # a fence that nothing has opened
    return "\n".join(lines).rstrip("\n") + "\n" if lines else ""


def _search_replace(body: list[str]) -> tuple[list[Edit], str]:
    edits: list[Edit] = []
    part: list[str] | None = None                # the lines after a SEARCH line
    at: list[int] = []                           # where ======= lines are among them

    def add() -> None:
        ways = [("\n".join(part[:i]), "\n".join(part[i + 1:])) for i in at[:MAX_SPLITS]]
        edits.append(ways[0] if len(ways) == 1 else (*ways[0], ways[1:]))

    for ln in body:
        if part is not None and at and (_REPLACE.match(ln) or _SEARCH.match(ln)):
            add()
            part, at = None if _REPLACE.match(ln) else [], []
        elif _SEARCH.match(ln):
            part, at = [], []
        elif part is not None:
            if _SPLIT.match(ln):
                at.append(len(part))
            part.append(ln)
    if part is not None:
        if not at:
            return edits, "a SEARCH part has no ======= line and no replacement"
        add()
    return edits, "" if edits else "an EDIT block needs <<<<<<< SEARCH, ======= and >>>>>>> REPLACE lines"


def apply_edits(original: str, edits: Sequence[Edit]) -> tuple[str, list[str]]:
    """Replace each ``find`` by its replacement. Raises ``PatchError`` unless it names exactly one place.

    If the exact text is not there, lines are compared without trailing white space, then with a common difference in
    indentation (which is applied to the replacement as well). Such cases are returned as notes for the reviewer.
    """
    text, notes = original, []
    for n, e in enumerate(edits, 1):
        label = f"edit {n}" if len(edits) > 1 else "the edit"
        if len(e) == 2:
            text, more = _apply(text, e[0], e[1], label)
        else:                                    # which ======= line separates the two? The longest text that is in the file
            first: PatchError | None = None
            for find, replace in sorted([(e[0], e[1]), *e[2]], key=lambda x: -len(x[0])):
                try:
                    text, more = _apply(text, find, replace, label)
                    break
                except PatchError as exc:
                    first = first or exc
            else:
                raise PatchError(f"{label}: there are several ======= lines, and the text before none of them is in the file", 409) from first
            more.append(f"{label}: contains several ======= lines; the one that fits the file was used")
        notes += more
    return text, notes


def _apply(text: str, find: str, replace: str, label: str) -> tuple[str, list[str]]:
    if not find.strip():
        if text.strip():
            raise PatchError(f"{label}: the text to search for is empty; quote the lines to change")
        return replace if not replace or replace.endswith("\n") else replace + "\n", []
    if find == replace:
        return text, []
    count = text.count(find)
    if count == 1 and _whole_lines(text, find) and (replace or find.endswith("\n")):
        return text.replace(find, replace, 1), []
    lines = text.split("\n")
    want, put = find.strip("\n").split("\n"), replace.strip("\n").split("\n") if replace.strip("\n") else []
    for how in (lambda s: s, str.rstrip, str.strip):
        key = [how(x) for x in want]
        have = [how(x) for x in lines]
        at = [i for i in range(len(lines) - len(key) + 1) if have[i] == key[0] and have[i:i + len(key)] == key]
        if at:
            break
    if not at and count == 1:                    # part of a line
        i = text.find(find)
        if _word(text[i - 1:i]) and _word(find[:1]) or _word(find[-1:]) and _word(text[i + len(find):i + len(find) + 1]):
            raise PatchError(f"{label}: this text only occurs inside a longer word or name; quote whole lines: {_quote(want)}", 409)
        return text.replace(find, replace, 1), [f"{label}: replaces a part of a line"]
    if not at:
        raise PatchError(f"{label}: these lines are not in the file: {_quote(want)}", 409)
    if len(at) > 1:
        raise PatchError(f"{label}: these lines occur {len(at)} times (lines {', '.join(str(i + 1) for i in at[:5])});"
                         f" quote more of the text around them: {_quote(want)}", 409)
    i, notes = at[0], []
    if how is str.rstrip:
        notes.append(f"{label}: found with other white space at the ends of lines")
    elif how is str.strip:
        shift = _shift(want, lines[i:i + len(want)])
        if shift is None:
            raise PatchError(f"{label}: the indentation of these lines does not match the file: {_quote(want)}", 409)
        put = [_indent(x, shift) for x in put]
        notes.append(f"{label}: indentation adjusted")
    lines[i:i + len(want)] = put
    return "\n".join(lines), notes


def _word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _whole_lines(text: str, find: str) -> bool:
    i = text.find(find)
    j = i + len(find)
    return (i == 0 or text[i - 1] == "\n" or find[0] == "\n") and (j == len(text) or text[j] == "\n" or find[-1] == "\n")


def _quote(lines: list[str]) -> str:
    shown = next((x.strip() for x in lines if x.strip()), "")
    return repr(shown[:120]) + (f" (and {len(lines) - 1} more)" if len(lines) > 1 else "")


def _shift(want: list[str], have: list[str]) -> str | int | None:
    """What has to be put before (text) or taken from (number) every line of ``want`` to give ``have``."""
    found: set[str | int] = set()
    for a, b in zip(want, have, strict=True):
        if not a.strip():
            continue
        x, y = a[:len(a) - len(a.lstrip())], b[:len(b) - len(b.lstrip())]
        if y.endswith(x):
            found.add(y[:len(y) - len(x)])
        elif x.startswith(y):
            found.add(len(x) - len(y))
        else:
            return None
    return found.pop() if len(found) == 1 else None


def _indent(line: str, shift: str | int) -> str:
    if not line.strip():
        return line
    if isinstance(shift, str):
        return shift + line
    return line[min(shift, len(line) - len(line.lstrip())):]


class PatchService:
    def __init__(self, db: Database, ws: WorkspaceService, backups_dir: Path) -> None:
        self.db = db
        self.ws = ws
        self.backups_dir = backups_dir
        self._at_work: set[str] = set()  # patches that are being applied by this process
        self._stopped_here: set[str] = set()  # interrupted by the storage while this server ran, and not by its end
        self._as_before: set[str] = set()  # taken back because the disk was full, and not even that could be recorded
        self._unwanted: set[str] = set()  # records of deletions that did not take place and could not be removed yet
        self._at_work_lock = threading.Lock()

    # -- creation ----------------------------------------------------------------------------
    def _current_text(self, project_id: str, rel: str) -> tuple[str | None, str | None]:
        try:
            data = self.ws.read_bytes(project_id, rel, MAX_EDIT_BYTES)
        except WorkspaceError as exc:
            if exc.status == 404:
                return None, None
            raise PatchError(exc.message, exc.status) from exc
        if b"\x00" in data[:8192]:
            raise PatchError(f"{rel} is binary and cannot be patched", 400)
        try:
            return data.decode("utf-8", errors="strict"), sha256(data)
        except UnicodeDecodeError as exc:
            raise PatchError(f"{rel} is not stored as UTF-8 text and cannot be patched", 400) from exc

    def current_text(self, project_id: str, rel: str) -> str | None:
        """The present text of a file, ``None`` if it does not exist. Raises ``PatchError`` for files that are not UTF-8 text."""
        return self._current_text(project_id, rel)[0]

    @staticmethod
    def _name(path: str) -> str:
        try:
            return safefs.normalize_rel(path)
        except PathError as exc:
            raise PatchError(f"invalid path {path!r}: {exc}") from exc

    def propose(self, project_id: str, edits: dict[str, str | None], *, title: str, description: str = "",
                origin: str = "user", created_by: str = "", conversation_id: str | None = None,
                diffs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        files: list[dict[str, Any]] = []
        diff_parts: list[str] = []
        # One name for each file, however it was written: "a.py" and "./a.py" twice in one patch could not be taken back.
        all_edits = {self._name(p): new for p, new in edits.items()}
        # Names that a renamed file has got, with what was there before it (and is meant by "b -> c" after "a -> b"), or None if nothing was.
        arrived: dict[str, str | None] = {}
        modes: dict[str, int] = {}
        for d in diffs or []:
            path, src = self._name(d["new"] or d["old"] or ""), self._name(d["old"]) if d["old"] else None
            if d["new"] is None:
                all_edits[path] = None
                continue
            # Another difference for the same file before this one: this one goes on from there, or it does not fit and is refused.
            moved = bool(d.get("renamed") and src and src != path)
            earlier = arrived.get(src) if moved and src else None  # without one, "a -> n, n -> m" goes on with the renamed file
            cur = earlier if earlier is not None else all_edits[src] if src in all_edits else self._current_text(project_id, src)[0] if src else None
            if moved and cur is None:
                raise PatchError(f"{src} does not exist, so it cannot be renamed to {path}")
            text = apply_hunks(cur or "", d["hunks"])
            if moved and src:
                arrived[path] = all_edits[path] if path in all_edits else self._current_text(project_id, path)[0]
                if earlier is not None:
                    arrived[src] = None  # moved on; what stands under this name now is the file that came
                else:
                    all_edits[src] = None
                    if arrived.pop(src, "") is None and src in modes:
                        modes[path] = modes.pop(src)
                if path not in modes or earlier is not None:
                    with contextlib.suppress(FileNotFoundError, NotADirectoryError):
                        modes[path] = safefs.mode_of(self.ws.root(project_id), src)
            all_edits[path] = text
        if not all_edits:
            raise PatchError("no file changes found")
        if len(all_edits) > MAX_PATCH_FILES:
            raise PatchError("too many files in one patch")
        for rel, new in all_edits.items():
            if new is not None and len(new.encode()) > MAX_EDIT_BYTES:
                raise PatchError(f"{rel} is too large")
            old, base = self._current_text(project_id, rel)
            if old is None and new is None:
                continue
            if old == new:
                continue
            op = "create" if old is None else ("delete" if new is None else "modify")
            files.append({"path": rel, "op": op, "base_sha256": base, "new_content": new, **({"mode": modes[rel]} if new is not None and rel in modes else {})})
            diff_parts.append(unified_diff(rel, old, new))
        if not files:
            raise PatchError("proposed changes are identical to the current files")
        pid = new_id("pt_")
        self.db.execute(
            "INSERT INTO patches(id, project_id, conversation_id, title, description, status, files_json, diff_text,"
            " origin, created_by, created_at) VALUES (?,?,?,?,?,'proposed',?,?,?,?,?)",
            (pid, project_id, conversation_id, title[:200] or "Proposed change", description[:5000], dumps(files),
             "".join(diff_parts), origin, created_by, now()),
        )
        audit(self.db, created_by or origin, "patch_proposed", "patch", pid, project_id=project_id, origin=origin,
              files=[f["path"] for f in files])
        return self.get(project_id, pid)

    def split(self, project_id: str, patch_id: str, paths: Sequence[str], user_id: str) -> dict[str, Any]:
        """Keep only these files in the patch; the others become a proposal of their own, which can still be applied or refused.
        Returns the narrowed patch, with ``rest``: the id of the other one."""
        r = self.db.one("SELECT * FROM patches WHERE id=? AND project_id=?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        files, want = loads(r["files_json"], []), set(paths)
        if unknown := want - {f["path"] for f in files}:
            raise PatchError(f"not part of this patch: {', '.join(sorted(unknown))[:300]}")
        chosen, rest = [f for f in files if f["path"] in want], [f for f in files if f["path"] not in want]
        if not chosen or not rest:
            raise PatchError("choose some of the files, not all or none")
        if stale := self.check_stale(project_id, patch_id):
            raise PatchError(f"patch is stale: {', '.join(stale)[:300]} changed since it was generated", 409)

        def diff(part: list[dict[str, Any]]) -> str:
            return "".join(unified_diff(f["path"], self._current_text(project_id, f["path"])[0], f["new_content"]) for f in part)

        first, second, other = diff(chosen), diff(rest), new_id("pt_")
        with self.db.tx() as c:
            cur = c.execute("UPDATE patches SET files_json=?, diff_text=? WHERE id=? AND status='proposed' AND files_json=?",
                            (dumps(chosen), first, patch_id, r["files_json"]))
            if cur.rowcount != 1:
                raise PatchError("patch is not awaiting a decision", 409)
            c.execute("INSERT INTO patches(id, project_id, conversation_id, title, description, status, files_json, diff_text, origin, created_by,"
                      " created_at) VALUES (?,?,?,?,?,'proposed',?,?,?,?,?)",
                      (other, project_id, r["conversation_id"], f"Rest of: {r['title']}"[:200], r["description"], dumps(rest), second, r["origin"],
                       r["created_by"], now()))
        audit(self.db, user_id, "patch_split", "patch", patch_id, project_id=project_id, rest=other, files=[f["path"] for f in chosen])
        return {**self.get(project_id, patch_id), "rest": other}

    def delete_path(self, project_id: str, path: str, user_id: str) -> dict[str, Any]:
        """Delete a file or a folder so that it can be brought back: it is recorded and backed up like an applied patch."""
        root = self.ws.ensure(project_id)
        self._writable(project_id)
        try:
            rel = safefs.existing(root, path)
            files, total = [], 0
            mode = safefs.lstat(root, rel).st_mode
            entries = list(safefs.walk(root, rel, max_entries=MOST + 1)) if stat.S_ISDIR(mode) else [(rel, "file" if stat.S_ISREG(mode) else "other", None)]
            if len(entries) > MOST:  # the walk ends there without a word: what comes after would be lost
                raise PatchError(f"this folder has more than {MOST} entries, so it could not be brought back", 422)
            for p, typ, _ in entries:
                if typ == "dir":
                    continue
                if typ != "file" or len(files) >= MAX_PATCH_FILES:
                    raise PatchError("this is too much, or not only files, so it could not be brought back", 422)
                data = self.ws.read_bytes(project_id, p, MAX_EDIT_BYTES)
                total += len(data)
                if total > 4 * MAX_EDIT_BYTES:
                    raise PatchError("this is too large to be kept, so it could not be brought back", 422)
                files.append((p, data))
        except WorkspaceError as exc:  # one file that is too large for a backup
            raise PatchError(f"{exc.message}, so it could not be brought back", 422 if exc.status != 404 else 404) from exc
        except PathError as exc:
            raise PatchError(str(exc), 422 if "large" in str(exc) else 400) from exc
        except FileNotFoundError as exc:
            raise PatchError("not found", 404) from exc
        pid = ""
        if files:
            def shown(p: str, data: bytes) -> str:
                try:
                    return unified_diff(p, data.decode("utf-8"), None) if b"\x00" not in data else f"--- a/{p}\n+++ /dev/null\n(binary file)\n"
                except UnicodeDecodeError:
                    return f"--- a/{p}\n+++ /dev/null\n(not UTF-8 text)\n"

            pid = new_id("pt_")
            self.db.execute(
                "INSERT INTO patches(id, project_id, title, description, status, files_json, diff_text, origin, created_by, created_at)"
                " VALUES (?,?,?,'','proposed',?,?,'user',?,?)",
                (pid, project_id, f"Deleted {rel}"[:200], dumps([{"path": p, "op": "delete", "base_sha256": sha256(d), "new_content": None} for p, d in files]),
                 "".join(shown(p, d) for p, d in files), user_id, now()))
            try:
                self.apply(project_id, pid, user_id)
            except PatchError as exc:
                if exc.whole:  # a wish to delete that came to nothing is no proposal that somebody should find there later
                    self._unwanted.add(pid)
                    with contextlib.suppress(sqlite3.Error):
                        self._drop_unwanted()
                raise
        with self.ws.lock(project_id):
            if safefs.exists(root, rel):  # the folder itself
                if left := [p for p, typ, _ in safefs.walk(root, rel, max_entries=MOST + 1) if typ != "dir"]:
                    raise PatchError(f"{left[0]} was written while the folder was being deleted. The folder stays; what was deleted is under Patches", 409)
                self.ws.delete(project_id, rel)
        return {"path": rel, "files": len(files), "patch_id": pid}

    def _writable(self, project_id: str) -> None:
        try:
            self.ws.check_writable(project_id)
        except WorkspaceError as exc:
            raise PatchError(exc.message, exc.status) from exc

    def get(self, project_id: str, patch_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM patches WHERE id = ? AND project_id = ?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        d = dict(r)
        files = loads(d.pop("files_json"), [])
        d["files"] = [{k: v for k, v in f.items() if k != "new_content"} for f in files]
        return d

    def list(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, title, status, origin, created_at, decided_at, applied_at, error,"
                             " files_json FROM patches WHERE project_id = ? ORDER BY created_at DESC LIMIT 200",
                             (project_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["files"] = [{"path": f["path"], "op": f["op"]} for f in loads(d.pop("files_json"), [])]
            out.append(d)
        return out

    def _hash(self, project_id: str, path: str) -> str | None:
        """The content that stands there now, ``None`` if nothing does. Something that is no file, such as a link, is no content that a patch knows."""
        try:
            return self.ws.current_hash(project_id, path)
        except WorkspaceError as exc:
            if isinstance(exc.__cause__, OSError):
                raise
            return "no file"

    # -- decisions ---------------------------------------------------------------------------
    def check_stale(self, project_id: str, patch_id: str) -> list[str]:
        r = self.db.one("SELECT files_json FROM patches WHERE id = ? AND project_id = ?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        changed = []
        for f in loads(r["files_json"], []):
            if self._hash(project_id, f["path"]) != f["base_sha256"]:
                changed.append(f["path"])
        return changed

    def reject(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        with self.db.tx() as c:
            cur = c.execute("UPDATE patches SET status='rejected', decided_at=?, decided_by=? WHERE id=? AND"
                            " project_id=? AND status='proposed'", (now(), user_id, patch_id, project_id))
            if cur.rowcount != 1:
                raise PatchError("patch is not awaiting a decision", 409)
        audit(self.db, user_id, "patch_rejected", "patch", patch_id, project_id=project_id)
        return self.get(project_id, patch_id)

    def apply(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        self._writable(project_id)
        with self._at_work_lock:
            busy = patch_id in self._at_work
            if not busy:
                self._at_work.add(patch_id)
        if busy:
            raise PatchError("patch is applying, not proposed", 409)
        try:
            if self.db.scalar("SELECT status FROM patches WHERE id=? AND project_id=?", (patch_id, project_id)) == "applying":
                self.recover(patch_id)  # nobody is at work on it: the end of an earlier attempt could not be written down
                self._refuse_unfinished(project_id, patch_id)
            with self.ws.lock(project_id):
                try:
                    return self._apply(project_id, patch_id, user_id)
                finally:
                    self._changed(patch_id)
        finally:
            with self._at_work_lock:
                self._at_work.discard(patch_id)

    def _refuse_unfinished(self, project_id: str, patch_id: str) -> None:
        r = self.db.one("SELECT status, error FROM patches WHERE id=? AND project_id=?", (patch_id, project_id))
        if r is not None and r["status"] == "applying" and patch_id in self._as_before:
            raise PatchError("not applied: the server's storage does not take anything at present. All files are as they were before this patch. Free disk space, then"
                             " try again", 507, outcome=outcome.REJECTED)
        if r is not None and r["status"] == "applying":
            raise PatchError("an earlier attempt to apply this patch is not in order yet" + (f": {r['error']}" if r["error"] else
                             ". All its files were looked at, but the result cannot be recorded at present") + ". Free disk space, then try again", 507, whole=False,
                             outcome=outcome.PARTIAL)

    def finish(self, project_id: str, patch_id: str) -> dict[str, Any]:
        """Put the files of an interrupted patch back now, and not only at the next start or the next look of the server."""
        if self.get(project_id, patch_id)["status"] != "applying":
            raise PatchError("this patch is not waiting to be brought in order", 409)
        with self._at_work_lock:
            if patch_id in self._at_work:
                raise PatchError("this patch is being applied at the moment", 409)
            self._at_work.add(patch_id)
        try:
            self.recover(patch_id)
            self._refuse_unfinished(project_id, patch_id)
        finally:
            with self._at_work_lock:
                self._at_work.discard(patch_id)
        return self.get(project_id, patch_id)

    def _changed(self, patch_id: str) -> None:
        if (r := self.db.one("SELECT project_id, files_json FROM patches WHERE id=?", (patch_id,))) is not None:
            self.ws.changed(r["project_id"], [f["path"] for f in loads(r["files_json"], [])])

    def _apply(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        # Claim the patch atomically so concurrent approvals cannot double-apply.
        with self.db.tx() as c:
            r = c.execute("SELECT * FROM patches WHERE id=? AND project_id=?", (patch_id, project_id)).fetchone()
            if r is None:
                raise PatchError("patch not found", 404)
            if r["status"] != "proposed":
                raise PatchError(f"patch is {r['status']}, not proposed", 409)
            c.execute("UPDATE patches SET status='applying', decided_at=?, decided_by=? WHERE id=?",
                      (now(), user_id, patch_id))
        files = loads(r["files_json"], [])
        stale = [f["path"] for f in files if self._hash(project_id, f["path"]) != f["base_sha256"]]
        if stale:
            self._note(patch_id, user_id, "stale", f"files changed since the patch was generated: {', '.join(stale)[:500]}", "patch_stale", files=stale)
            raise PatchError("patch is stale: files changed since it was generated", 409)
        root = self.ws.ensure(project_id)
        bdir = self.backups_dir / patch_id
        before = outcome.files_so_far()
        try:
            self._prepare(root, bdir, files, len(r["files_json"]) + len(r["diff_text"]))
        except Exception as exc:
            shutil.rmtree(bdir, ignore_errors=True)
            if isinstance(exc, _Drifted):
                self._stale(patch_id, user_id, str(exc), exc)
            self._give_up(patch_id, user_id, exc, f"could not back up files before applying: {type(exc).__name__}", "could not back up files; nothing was changed")
        reached = 0
        try:
            for reached, f in enumerate(files):
                self._place(root, bdir, reached, f)
            reached = len(files)
            safefs.sync_dirs(root, [f["path"] for f in files])
            with self.db.tx():  # if this cannot be written, the files go back too: both or nothing
                self.db.execute("UPDATE patches SET status='applied', applied_at=?, backup_ref=?, error=NULL WHERE id=?",
                                (now(), patch_id, patch_id))
                audit(self.db, user_id, "patch_applied", "patch", patch_id, project_id=project_id,
                      files=[f["path"] for f in files])
        except Exception as exc:
            back = self._put_back(root, bdir, files, project_id, reached)
            if not (back.left or back.edited or back.lost):
                outcome.undone(before)
                shutil.rmtree(bdir, ignore_errors=True)
                if isinstance(exc, _Drifted):
                    self._stale(patch_id, user_id, str(exc), exc)
                self._give_up(patch_id, user_id, exc, f"apply failed and was rolled back: {type(exc).__name__}: {str(exc)[:300]}",
                              "failed to apply patch; changes were rolled back")
            msg = f"apply failed ({type(exc).__name__}: {str(exc)[:200]}) and the rollback is incomplete: {back.in_words()}"
            if not back.left:  # nothing that a further attempt could do: a person decides about the rest
                self._note(patch_id, user_id, "failed", msg, "patch_failed", error=type(exc).__name__)
            else:  # it stays "applying", which is what ``recover`` looks for
                self._note(patch_id, user_id, "applying", msg, "patch_failed", error=type(exc).__name__)
            self._stopped_here.add(patch_id)
            changed = {*back.left, *back.edited, *back.lost}
            raise PatchError(msg, 507 if outcome.storage_trouble(exc) == outcome.FULL else 500, whole=False, outcome=outcome.PARTIAL,
                             files={"as_before": [f["path"] for f in files if f["path"] not in changed], "still_changed": back.left,
                                    "edited_since": back.edited, "without_original": back.lost}) from exc
        return self.get(project_id, patch_id)

    def _note(self, patch_id: str, user_id: str, status: str, said: str, action: str, **details: Any) -> bool:
        """The end of an attempt and its audit entry. False: the database does not take it. The patch stays "applying" then, and ``recover``
        brings it in order; what has happened to the files is what the caller says, not what could be recorded."""
        try:
            with self.db.tx():
                self.db.execute("UPDATE patches SET status=?, error=? WHERE id=?", (status, said, patch_id))
                audit(self.db, user_id, action, "patch", patch_id, **details)
            return True
        except sqlite3.Error as exc:
            log.error("the end of patch %s (%s) could not be recorded: %s", patch_id, status, exc)
            return False

    def _stale(self, patch_id: str, user_id: str, paths: str, exc: Exception) -> NoReturn:
        self._note(patch_id, user_id, "stale", f"files changed while the patch was being applied: {paths[:500]}", "patch_stale", files=paths[:500])
        raise PatchError("patch is stale: files changed while it was being applied; nothing was written", 409) from exc

    def _give_up(self, patch_id: str, user_id: str, exc: Exception, error: str, message: str) -> NoReturn:
        """All files are as they were. If only the storage stood in the way, the patch can be applied when it does not: it stays a proposal, and
        nobody has to ask a model for it again."""
        kind = outcome.storage_trouble(exc)
        if kind not in _IN_THE_WAY:
            self._note(patch_id, user_id, "failed", error, "patch_failed", error=type(exc).__name__)
            raise PatchError(message, 500, outcome=outcome.REJECTED) from exc
        why, then, code = _IN_THE_WAY[kind]
        error = f"not applied: {why}. All files are as they were before"
        if not self._note(patch_id, user_id, "proposed", error, "patch_postponed", error=type(exc).__name__):
            self._as_before.add(patch_id)
        raise PatchError(f"{error}. {then}", code, outcome=outcome.REJECTED) from exc

    def _prepare(self, root: str, bdir: Path, files: list[dict[str, Any]], record: int) -> None:
        """Everything that needs room, before the first file of the workspace is touched. ``record``: how large the record of the patch is; SQLite writes it
        anew with every change of its state."""
        if bdir.exists():
            shutil.rmtree(bdir)
        bdir.mkdir(parents=True)
        room, count = safefs.room(bdir)
        need = ROOM_TO_RECORD + 2 * record + sum(len(f["new_content"].encode("utf-8")) // 4096 * 4096 + 8192 for f in files if f["new_content"] is not None)
        if room < need or count < 2 * len(files) + 2:
            raise OSError(errno.ENOSPC, f"not enough room to prepare the patch ({need} bytes needed, {room} free)")
        listed, drifted = [], []
        for i, f in enumerate(files):
            entry: dict[str, Any] = {"i": i, "path": f["path"], "op": f["op"], "mode": None, "new_dirs": []}
            mode = f.get("mode")
            if f["op"] != "create":
                orig = bdir / f"{i}.orig"
                try:
                    entry["same_file"] = safefs.keep(root, f["path"], orig, MAX_EDIT_BYTES * 4)
                except FileNotFoundError:
                    drifted.append(f["path"])
                    continue
                if sha256(orig.read_bytes()) != f["base_sha256"]:
                    drifted.append(f["path"])  # edited after the staleness check: never overwrite it
                entry["mode"] = 0o755 if orig.stat().st_mode & stat.S_IXUSR else 0o644
                mode = entry["mode"] if mode is None else mode
            else:
                entry["new_dirs"] = safefs.missing_dirs(root, f["path"])
            if f["new_content"] is not None and f["op"] != "delete":
                safefs.save_beside(bdir / f"{i}.new", f["new_content"].encode("utf-8"), (0o644 if mode is None else mode) & 0o777)
            listed.append(entry)
        if drifted:
            raise _Drifted(", ".join(drifted))
        safefs.save_beside(bdir / "manifest.json", json.dumps(listed).encode())
        safefs.sync_dir(bdir)
        safefs.sync_dir(bdir.parent)

    def _place(self, root: str, bdir: Path, i: int, f: dict[str, Any]) -> None:
        path = f["path"]
        if f["op"] != "create":  # still the file that was compared, and not one that an editor has put there since
            try:
                same = sha256(safefs.read_file(root, path, MAX_EDIT_BYTES * 4)) == f["base_sha256"]
            except FileNotFoundError:
                same = False
            if not same:
                raise _Drifted(path)
        if f["op"] == "delete":
            safefs.delete(root, path)
        else:
            try:
                safefs.put(root, path, bdir / f"{i}.new", overwrite=f["op"] != "create")
            except FileExistsError as exc:  # appeared since the comparison: it must not be silently replaced
                raise _Drifted(path) from exc

    def _put_back(self, root: str, bdir: Path, files: list[dict[str, Any]], project_id: str, reached: int | None = None) -> _Back:
        """Every file as it was before the patch, from wherever an attempt has ended. Can be repeated; does nothing twice. Only a file that holds exactly
        what the patch has written (or that it has deleted, and nobody has made again) is touched. ``reached``: the file at which the attempt ended;
        ``None``: it is not known, because the server was ended."""
        back, listed = _Back(), self._listed(bdir)
        copied = any(e.get("same_file") is False for e in listed.values())
        for i, f in reversed(list(enumerate(files))):
            path, orig, entry = f["path"], bdir / f"{i}.orig", listed.get(i, {})
            try:
                cur = self._hash(project_id, path)
                if cur == f["base_sha256"]:
                    continue  # never written, or back already
                if cur != (None if f["op"] == "delete" else sha256(f["new_content"].encode("utf-8"))):
                    # If the patch had not come to this file yet, there is nothing to put back. A file that lies ready is moved to its place, and
                    # then it is gone here; where it has to be copied, that does not say anything.
                    untouched = i >= reached if reached is not None else not copied and ((bdir / f"{i}.new").exists() or self._same_file(root, path, orig))
                    if not untouched:
                        back.edited.append(path)
                elif f["op"] == "create":
                    safefs.delete(root, path)
                    safefs.remove_empty(root, entry.get("new_dirs", []))
                    back.restored.append(path)
                elif self._original_ok(orig, f, entry):
                    self._restore(root, orig, path, entry)
                    back.restored.append(path)
                else:
                    back.lost.append(path)
            except (OSError, PathError, WorkspaceError) as exc:
                log.error("%s could not be put back: %s", path, exc)
                back.left.append(path)
                back.why = str(getattr(exc, "strerror", None) or exc)[:100]
        with contextlib.suppress(OSError):
            safefs.sync_dirs(root, back.restored)
        return back

    @staticmethod
    def _same_file(root: str, path: str, orig: Path) -> bool:
        try:
            here, there = safefs.lstat(root, path), orig.stat()
            return (here.st_ino, here.st_dev) == (there.st_ino, there.st_dev)
        except OSError:
            return False

    @staticmethod
    def _listed(bdir: Path) -> dict[int, dict[str, Any]]:
        try:
            return {int(e["i"]): e for e in json.loads((bdir / "manifest.json").read_text())}
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return {}  # interrupted before it was written: then no file of the workspace was touched either

    @staticmethod
    def _original_ok(orig: Path, f: dict[str, Any], entry: dict[str, Any]) -> bool:
        """A copy can be incomplete, and is then no original. A second name for the same file cannot."""
        try:
            return bool(entry.get("same_file")) and orig.is_file() or sha256(orig.read_bytes()) == f["base_sha256"]
        except FileNotFoundError:
            return False

    @staticmethod
    def _restore(root: str, orig: Path, path: str, entry: dict[str, Any]) -> None:
        """With its content and its executable bit. The same file has both, and its time."""
        if not entry.get("same_file"):
            os.chmod(orig, entry.get("mode") or safefs.mode_of_or(root, path))
        safefs.put(root, path, orig)

    def recover_on_startup(self) -> int:
        """Roll back patches left in 'applying' by a crash, using the pre-apply backups.

        A file is restored only when it still holds exactly what the patch wrote (or, for deletions,
        is absent); anything else is left untouched and reported, so manual edits are never overwritten.
        """
        return self.recover()

    def recover(self, patch_id: str = "") -> int:
        """Patches whose application has not come to an end. ``patch_id``: only this one; the caller knows that nobody is applying it at the
        moment. Says how many are in order now. Files are put back also if the database cannot be written; the rest is done the next time."""
        done = 0
        for r in self.db.query("SELECT id, project_id FROM patches WHERE status='applying' AND ? IN ('', id)", (patch_id,)):
            pid, project_id = r["id"], r["project_id"]
            if not patch_id:
                with self._at_work_lock:
                    if pid in self._at_work:
                        continue
                    self._at_work.add(pid)
            try:
                with self.ws.lock(project_id):
                    row = self.db.one("SELECT * FROM patches WHERE id=? AND status='applying'", (pid,))  # it may have come to its end since the look
                    done += row is not None and self._recover(row)
            finally:
                if not patch_id:
                    with self._at_work_lock:
                        self._at_work.discard(pid)
        self._drop_unwanted()
        return done

    def _drop_unwanted(self) -> None:
        for pid in list(self._unwanted):
            self.db.execute("DELETE FROM patches WHERE id=? AND status IN ('proposed', 'failed')", (pid,))
            if self.db.scalar("SELECT status FROM patches WHERE id=?", (pid,)) != "applying":
                self._unwanted.discard(pid)

    def _recover(self, r: sqlite3.Row) -> bool:
        pid, project_id, files, bdir = r["id"], r["project_id"], loads(r["files_json"], []), self.backups_dir / r["id"]
        try:
            back = self._put_back(self.ws.ensure(project_id), bdir, files, project_id)
        except (OSError, WorkspaceError) as exc:
            back = _Back(left=[f["path"] for f in files], why=str(exc)[:100])
        whole = not (back.left or back.edited or back.lost)
        status, msg = "failed", f"interrupted while applying{'' if pid in self._stopped_here else ' (server restart)'}; changes were rolled back"
        if not whole:
            msg += f", but not all of them: {back.in_words()}"
        if back.left:
            status = "applying"
        elif whole and pid in self._as_before:
            status, msg = "proposed", "not applied: the server's storage did not allow it. All files are as they were before"
        self._changed(pid)
        if status == "applying" and r["error"] == msg:
            return False  # nothing new to write down
        if not self._note(pid, "system", status, msg, "patch_recovered", project_id=project_id, conflicts=[*back.left, *back.edited, *back.lost]):
            return False
        self._as_before.discard(pid)
        if whole:
            shutil.rmtree(bdir, ignore_errors=True)
        return status != "applying"

    def unfinished(self) -> int:
        """Patches that are neither applied nor taken back, and that nobody is at work on."""
        with self._at_work_lock:
            busy = set(self._at_work)
        return len(self._unwanted) + sum(r["id"] not in busy for r in self.db.query("SELECT id FROM patches WHERE status='applying'"))

    def revert(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        with self.ws.lock(project_id):
            try:
                return self._revert(project_id, patch_id, user_id)
            finally:
                self._changed(patch_id)

    def _revert(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        """Undo an applied patch if the files still match what the patch wrote. A file that already is as it was before the patch stays so:
        an undo that was interrupted half way can be repeated."""
        r = self.db.one("SELECT * FROM patches WHERE id=? AND project_id=?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        if r["status"] != "applied":
            raise PatchError("only applied patches can be reverted", 409)
        self._writable(project_id)
        files = loads(r["files_json"], [])
        back = set()
        for f in files:
            cur = self._hash(project_id, f["path"])
            expected = None if f["op"] == "delete" else sha256(f["new_content"].encode("utf-8"))
            if cur != expected and cur == f["base_sha256"]:
                back.add(f["path"])
            elif cur != expected:
                raise PatchError(f"{f['path']} changed after the patch was applied; revert manually", 409)
        root = self.ws.ensure(project_id)
        bdir = self.backups_dir / patch_id
        listed = self._listed(bdir)
        todo = [(i, f) for i, f in enumerate(files) if f["path"] not in back]
        if lost := [f["path"] for i, f in todo if f["op"] != "create" and not self._original_ok(bdir / f"{i}.orig", f, listed.get(i, {}))]:
            raise PatchError(f"there is no complete original of {', '.join(lost)[:300]} any more, so this cannot be undone; nothing was changed", 409)
        undone: list[str] = []
        try:
            for i, f in todo:
                if f["op"] == "create":
                    safefs.delete(root, f["path"])
                else:
                    self._restore(root, bdir / f"{i}.orig", f["path"], listed.get(i, {}))
                    safefs.touch(root, f["path"])  # its old time would tell a build that nothing has changed since the patch
                undone.append(f["path"])
            safefs.sync_dirs(root, undone)
        except (OSError, PathError) as exc:
            rest = [f["path"] for _, f in todo if f["path"] not in undone]
            full = outcome.storage_trouble(exc) == outcome.FULL
            raise PatchError(f"the undo is incomplete ({'the storage is full' if full else type(exc).__name__}). As before the patch: {', '.join([*sorted(back), *undone])[:300] or 'none'}."
                             f" Still as the patch left them: {', '.join(rest)[:300]}. Nothing is lost: revert it again, and the rest follows",
                             507 if full else 500, whole=False, outcome=outcome.PARTIAL, files={"as_before": [*sorted(back), *undone], "still_changed": rest}) from exc
        try:
            with self.db.tx():
                self.db.execute("UPDATE patches SET status='reverted', error=NULL WHERE id=?", (patch_id,))
                audit(self.db, user_id, "patch_reverted", "patch", patch_id, project_id=project_id)
        except sqlite3.Error as exc:
            full = outcome.storage_trouble(exc) == outcome.FULL
            raise PatchError("all files are as they were before the patch, but that could not be recorded" + (" because the server's storage is full" if full else "")
                             + ", so the patch is still shown as applied. Revert it again later: that only records it", 507 if full else 503, whole=False,
                             outcome=outcome.PARTIAL, files={"as_before": [f["path"] for f in files], "still_changed": []}) from exc
        shutil.rmtree(bdir, ignore_errors=True)
        return self.get(project_id, patch_id)
