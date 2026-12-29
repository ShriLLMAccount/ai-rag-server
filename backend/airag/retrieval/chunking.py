"""Chunking strategies: Markdown sections, code-aware (Python AST and
regex-based boundaries for other languages), and a generic sliding window.

Chunks carry 1-based line ranges and, for code, the enclosing symbol name so
citations can point at ``path:start-end`` and ``symbol``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Chunk:
    text: str
    start_line: int
    end_line: int
    symbol: str = ""
    kind: str = "text"
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.text)


def estimate_tokens(text: str) -> int:
    # Rough heuristic: ~4 characters per token for English and code, about one token per character for scripts such
    # as Chinese or Japanese. Real tokenizers vary by model; budgets keep a safety margin for this reason.
    wide = 0 if text.isascii() else sum(1 for ch in text if ord(ch) > 0x2E7F)
    return max(1, (len(text) - wide + 3) // 4 + wide)


def _window(lines: list[str], start: int, end: int, max_chars: int, overlap_chars: int,
            symbol: str = "", kind: str = "text") -> list[Chunk]:
    """Split lines[start:end] (0-based) into chunks of <= max_chars, with overlap."""
    out: list[Chunk] = []
    i = start
    while i < end:
        size = 0
        j = i
        while j < end and (size + len(lines[j]) + 1 <= max_chars or j == i):
            size += len(lines[j]) + 1
            j += 1
        text = "\n".join(lines[i:j])
        if len(text) > max_chars:  # one enormous line: hard split
            for k in range(0, len(text), max_chars):
                out.append(Chunk(text[k:k + max_chars], i + 1, i + 1, symbol, kind))
        elif text.strip():
            out.append(Chunk(text, i + 1, j, symbol, kind))
        if j >= end:
            break
        # step back for overlap
        back = 0
        k = j
        while k > i + 1 and back < overlap_chars:
            k -= 1
            back += len(lines[k]) + 1
        i = max(k, i + 1)
    return out


def chunk_markdown(text: str, max_chars: int, overlap: int) -> list[Chunk]:
    lines = text.split("\n")
    heads = [i for i, ln in enumerate(lines) if re.match(r"^#{1,6}\s+\S", ln)]
    if not heads or heads[0] != 0:
        heads = [0, *heads]
    out: list[Chunk] = []
    in_fence = False
    fence_lines = set()
    for i, ln in enumerate(lines):
        if ln.strip().startswith("```"):
            in_fence = not in_fence
        if in_fence:
            fence_lines.add(i)
    heads = [h for h in heads if h not in fence_lines or h == 0]
    bounds = [*heads, len(lines)]
    for a, b in zip(bounds, bounds[1:], strict=False):
        title = lines[a].lstrip("#").strip() if lines[a].startswith("#") else ""
        out += _window(lines, a, b, max_chars, overlap, symbol=title[:120], kind="section")
    return out


def chunk_table(text: str, language: str, max_chars: int) -> list[Chunk]:
    """Rows, each passage beginning with the first row of the table: a row without the names of its columns says little.
    The lines of a passage are those of its rows, without the repeated first one."""
    lines = text.split("\n")
    if language == "xlsx":
        starts = [i for i, ln in enumerate(lines) if ln.startswith("## Sheet: ")] or [0]
    else:
        starts = [0]
    out: list[Chunk] = []
    for a, b in zip(starts, [*starts[1:], len(lines)], strict=True):
        name = lines[a][len("## Sheet: "):] if language == "xlsx" and lines[a].startswith("## Sheet: ") else ""
        rows = [i for i in range(a + bool(name), b) if lines[i].strip()]
        if not rows:
            continue
        head = lines[rows[0]]
        head = head if len(head) <= max_chars // 3 else ""
        room = max_chars - len(head) - len(name) - 20
        for c in _window(lines, rows[0], rows[-1] + 1, room, 0, kind="table"):
            of = [m[1] for ln in c.text.split("\n") if (m := re.match(r"row (\d+): ", ln))] if language == "xlsx" else []
            c.symbol = f"{name[:80]}, rows {of[0]}-{of[-1]}" if of else name[:120]
            if c.start_line - 1 != rows[0] and head:
                c.text = f"{head}\n{c.text}"
            if name:
                c.text = f"Sheet {name}\n{c.text}"
            out.append(c)
    return out


def _python_symbols(text: str) -> list[tuple[int, int, str, str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    spans: list[tuple[int, int, str, str]] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            spans.append((start, end, node.name, kind))
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
                        s2 = min([sub.lineno] + [d.lineno for d in sub.decorator_list])
                        e2 = getattr(sub, "end_lineno", sub.lineno) or sub.lineno
                        spans.append((s2, e2, f"{node.name}.{sub.name}", "method"))
    return spans


_BOUNDARY = {
    "javascript": r"^\s*(export\s+)?(default\s+)?(async\s+)?(function\*?\s+(\w+)|class\s+(\w+)|(const|let|var)\s+(\w+)\s*=\s*(async\s*)?(\(|function))",
    "typescript": r"^\s*(export\s+)?(default\s+)?(abstract\s+)?(async\s+)?(function\*?\s+(\w+)|class\s+(\w+)|interface\s+(\w+)|type\s+(\w+)\s*=|(const|let)\s+(\w+)\s*=\s*(async\s*)?\()",
    "go": r"^func\s+(\([^)]*\)\s*)?(\w+)|^type\s+(\w+)\s+(struct|interface)",
    "rust": r"^\s*(pub(\([^)]*\))?\s+)?(async\s+)?(fn\s+(\w+)|struct\s+(\w+)|enum\s+(\w+)|trait\s+(\w+)|impl\b[^{]*)",
    "java": r"^\s*(public|private|protected|static|final|abstract|\s)*\s*(class|interface|enum|record)\s+(\w+)|^\s*(public|private|protected)[\w<>\[\],\s]*\s(\w+)\s*\([^;]*$",
    "kotlin": r"^\s*(\w+\s+)*(fun|class|object|interface)\s+(\w+)",
    "c": r"^[A-Za-z_][\w\s\*]*\s\**(\w+)\s*\([^;]*$",
    "cpp": r"^([A-Za-z_][\w:<>\s\*&]*\s\**[\w:~]+\s*\([^;]*$|\s*(class|struct|namespace)\s+(\w+))",
    "csharp": r"^\s*(public|private|protected|internal|static|\s)*(class|interface|struct|enum|record)\s+(\w+)|^\s*(public|private|protected|internal)[\w<>\[\],\s]*\s(\w+)\s*\(",
    "ruby": r"^\s*(def|class|module)\s+([\w.:]+)",
    "php": r"^\s*(abstract\s+|final\s+)?(class|interface|trait|function)\s+(\w+)|^\s*(public|private|protected)\s+(static\s+)?function\s+(\w+)",
    "shell": r"^\s*(function\s+)?(\w+)\s*\(\)\s*\{",
}


def _regex_boundaries(text: str, language: str) -> list[tuple[int, str]]:
    pat = _BOUNDARY.get(language)
    if not pat:
        return []
    rx = re.compile(pat)
    out = []
    for i, ln in enumerate(text.split("\n")):
        if len(ln) > 400:
            continue
        m = rx.match(ln)
        if m:
            name = next((g for g in reversed(m.groups()) if g and re.fullmatch(r"[\w.:~]+", g)), "")
            out.append((i, name))
    return out


def chunk_code(text: str, language: str, max_chars: int, overlap: int) -> list[Chunk]:
    lines = text.split("\n")
    n = len(lines)
    if language == "python":
        spans = _python_symbols(text)
        if spans:
            out: list[Chunk] = []
            top = sorted([s for s in spans if s[3] != "method"])
            covered = 0
            for start, end, name, kind in top:
                if start - 1 > covered:
                    out += _window(lines, covered, start - 1, max_chars, overlap, kind="module")
                seg = "\n".join(lines[start - 1:end])
                if len(seg) <= max_chars:
                    out.append(Chunk(seg, start, end, name, kind))
                else:
                    methods = [s for s in spans if s[3] == "method" and s[2].startswith(name + ".")]
                    if methods:
                        cursor = start - 1
                        for ms, me, mname, _ in methods:
                            if ms - 1 > cursor:
                                out += _window(lines, cursor, ms - 1, max_chars, overlap, symbol=name, kind=kind)
                            out += _window(lines, ms - 1, me, max_chars, overlap, symbol=mname, kind="method")
                            cursor = me
                        if cursor < end:
                            out += _window(lines, cursor, end, max_chars, overlap, symbol=name, kind=kind)
                    else:
                        out += _window(lines, start - 1, end, max_chars, overlap, symbol=name, kind=kind)
                covered = max(covered, end)
            if covered < n:
                out += _window(lines, covered, n, max_chars, overlap, kind="module")
            return [c for c in out if c.text.strip()]
    bounds = _regex_boundaries(text, language)
    if not bounds:
        return _window(lines, 0, n, max_chars, overlap, kind="code")
    out = []
    starts = [b[0] for b in bounds]
    if starts[0] != 0:
        bounds = [(0, ""), *bounds]
    for (a, name), (b, _) in zip(bounds, [*bounds[1:], (n, "")], strict=False):
        seg_len = sum(len(x) + 1 for x in lines[a:b])
        if seg_len <= max_chars:
            seg = "\n".join(lines[a:b])
            if seg.strip():
                out.append(Chunk(seg, a + 1, b, name, "code"))
        else:
            out += _window(lines, a, b, max_chars, overlap, symbol=name, kind="code")
    # Merge tiny adjacent chunks to avoid noise.
    merged: list[Chunk] = []
    for c in out:
        if merged and len(merged[-1].text) + len(c.text) < max_chars // 3:
            prev = merged[-1]
            merged[-1] = Chunk(prev.text + "\n" + c.text, prev.start_line, c.end_line,
                               prev.symbol or c.symbol, "code")
        else:
            merged.append(c)
    return merged


CODE_LANGS = set(_BOUNDARY) | {"python", "scala", "swift", "objc", "lua", "perl", "haskell", "elixir",
                               "erlang", "clojure", "dart", "vue", "svelte", "sql", "r", "terraform",
                               "protobuf", "graphql", "groovy", "dockerfile", "make", "cmake", "powershell"}


def chunk_document(text: str, language: str, max_chars: int, overlap: int) -> list[Chunk]:
    if not text.strip():
        return []
    if language in ("markdown", "rst", "docx", "pptx", "notebook"):
        return chunk_markdown(text, max_chars, overlap)
    if language in ("csv", "xlsx"):
        return chunk_table(text, language, max_chars)
    if language in CODE_LANGS:
        return chunk_code(text, language, max_chars, overlap)
    if language == "pdf":
        lines = text.split("\n")
        chunks = _window(lines, 0, len(lines), max_chars, overlap, kind="page")
        pages, page = [], 0
        for ln in lines:
            m = re.fullmatch(r"\[page (\d+)\]", ln)
            page = int(m.group(1)) if m else page
            pages.append(page)
        for c in chunks:
            # The page of the first line that carries text, and the last page the chunk reaches into.
            span = [i for i in range(c.start_line - 1, c.end_line) if lines[i].strip()
                    and not re.fullmatch(r"\[page \d+\]", lines[i])] or [c.start_line - 1]
            c.metadata["page"] = pages[span[0]] or 1
            if pages[span[-1]] > c.metadata["page"]:
                c.metadata["page_end"] = pages[span[-1]]
        return chunks
    return _window(text.split("\n"), 0, text.count("\n") + 1, max_chars, overlap, kind="text")
