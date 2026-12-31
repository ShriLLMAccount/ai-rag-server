"""Document parsing with defensive limits.

Supported: plain text, Markdown, source code, configuration files, notebooks, HTML (tags stripped), PDF (pypdf, text layer only - no OCR),
DOCX, XLSX and PPTX (``office.py``). Binary and unsupported files are skipped with a reason, never crash indexing.

``parse_bytes`` does the work. ``read_document`` is what the application calls: it reads PDF and Office files in a process of their own with
limits for time and memory, because these formats are complicated and the files come from anywhere.
"""

from __future__ import annotations

import html.parser
import io
import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from . import office

LANG_BY_EXT = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript", ".go": "go", ".rs": "rust",
    ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".scala": "scala", ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".cs": "csharp",
    ".rb": "ruby", ".php": "php", ".swift": "swift", ".m": "objc", ".sh": "shell", ".bash": "shell",
    ".zsh": "shell", ".ps1": "powershell", ".sql": "sql", ".r": "r", ".lua": "lua", ".pl": "perl",
    ".hs": "haskell", ".ex": "elixir", ".exs": "elixir", ".erl": "erlang", ".clj": "clojure",
    ".dart": "dart", ".vue": "vue", ".svelte": "svelte", ".css": "css", ".scss": "scss",
    ".html": "html", ".htm": "html", ".xml": "xml", ".md": "markdown", ".markdown": "markdown",
    ".rst": "rst", ".txt": "text", ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml",
    ".ini": "ini", ".cfg": "ini", ".conf": "conf", ".env.example": "dotenv", ".csv": "csv", ".tsv": "csv",
    ".tf": "terraform", ".proto": "protobuf", ".graphql": "graphql", ".gradle": "groovy",
    ".cmake": "cmake", ".mk": "make", ".ipynb": "json", ".tex": "latex", ".pdf": "pdf", ".docx": "docx",
    ".xlsx": "xlsx", ".xlsm": "xlsx", ".pptx": "pptx",
}
NAME_LANG = {"dockerfile": "dockerfile", "makefile": "make", "cmakelists.txt": "cmake", "gemfile": "ruby",
             "rakefile": "ruby", "justfile": "make", "license": "text", "readme": "text", "changelog": "text"}

BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff", ".svgz", ".mp3", ".mp4", ".wav",
    ".ogg", ".flac", ".avi", ".mov", ".mkv", ".webm", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z",
    ".rar", ".jar", ".war", ".class", ".so", ".dll", ".dylib", ".exe", ".bin", ".o", ".a", ".lib", ".pyc",
    ".pyo", ".whl", ".egg", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".sqlite", ".db", ".gguf",
    ".safetensors", ".pt", ".pth", ".onnx", ".npy", ".npz", ".pkl", ".parquet", ".avro", ".iso", ".dmg",
    ".xls", ".xlsb", ".ppt", ".doc", ".odt", ".ods", ".odp", ".rtf", ".pages", ".numbers", ".key", ".heic", ".psd", ".ai", ".sketch", ".fig", ".lock.bin",
}


PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff", ".heic", ".psd"}
ARCHIVES = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war"}
OLD_OFFICE = {".doc": "DOCX", ".odt": "DOCX", ".rtf": "DOCX", ".pages": "DOCX", ".xls": "XLSX", ".xlsb": "XLSX", ".ods": "XLSX", ".numbers": "XLSX",
              ".ppt": "PPTX", ".odp": "PPTX", ".key": "PPTX"}
MIMES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
# What can be read, in the words of the interface: files, what is kept, what is lost.
FORMATS = [
    {"files": "Text, Markdown, source code, configuration, logs (UTF-8 or UTF-16)", "kept": "everything, with line numbers", "lost": ""},
    {"files": "CSV, TSV", "kept": "rows with line numbers; the first line is repeated in every passage", "lost": ""},
    {"files": "XLSX", "kept": "sheets, row numbers, stored results of formulas, dates", "lost": "charts, comments, colours, formulas themselves"},
    {"files": "DOCX", "kept": "headings, lists, tables, footnotes", "lost": "pictures, comments, page numbers, headers"},
    {"files": "PPTX", "kept": "slides with titles, tables, speaker notes", "lost": "pictures, diagrams"},
    {"files": "PDF", "kept": "text with page numbers", "lost": "layout of tables, pictures; a scan without a text layer cannot be read"},
    {"files": "Jupyter notebooks", "kept": "cells and the text of their output", "lost": "pictures"},
    {"files": "HTML", "kept": "text", "lost": "scripts, styles, pictures"},
]


class ParseSkip(Exception):
    """File intentionally not indexed (binary, unsupported, too large...)."""


class ParseError(Exception):
    """File could not be parsed (malformed)."""


class Busy(ParseError):
    """Not read now, because others are being read. Says nothing about the file."""


@dataclass
class ParsedDocument:
    text: str
    language: str
    mime: str
    title: str = ""
    pages: int | None = None
    note: str = ""  # what of the file could not be read, although the rest was

    @property
    def has_source_lines(self) -> bool:
        """Do lines of ``text`` correspond to lines of the file? Not for text that was taken out of another format."""
        return self.language not in ("html", "docx", "xlsx", "pptx", "notebook", "pdf")


def detect_language(path: str) -> str:
    p = PurePosixPath(path)
    name = p.name.lower()
    if name in NAME_LANG:
        return NAME_LANG[name]
    if name.endswith(".env.example"):
        return "dotenv"
    return LANG_BY_EXT.get(p.suffix.lower(), "")


def looks_binary(data: bytes) -> bool:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) and not data.startswith(b"\xff\xfe\x00\x00"):  # UTF-16 says so at its beginning, and is full of zeros
        try:
            data[:8192 - 8192 % 2].decode("utf-16")
            return False
        except UnicodeDecodeError as exc:
            if exc.start < min(len(data), 8192) - 4:  # not only a character that was cut in two
                return True
            return False
    sample = data[:8192]
    if b"\x00" in sample:
        return True
    if not sample:
        return False
    # Count control bytes outside common whitespace.
    ctrl = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return ctrl / len(sample) > 0.10


def decode_text(data: bytes) -> str:
    for enc in ("utf-8", "utf-16"):
        try:
            if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


class _HTMLText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript", "template"):
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "pre", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "template") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if not self._skip:
            self.parts.append(data)


def _parse_pdf(data: bytes, max_pages: int) -> ParsedDocument:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise ParseSkip("PDF support requires pypdf") from exc
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ParseSkip("encrypted PDF")
        n = len(reader.pages)
        if n > max_pages:
            raise ParseSkip(f"PDF has {n} pages (limit {max_pages})")
        parts, empty = [], []
        for i, page in enumerate(reader.pages):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if not t.strip():
                empty.append(i + 1)
            parts.append(f"\n\n[page {i + 1}]\n{t}")
        text = "".join(parts)
    except (PdfReadError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        raise ParseError(f"malformed PDF: {type(exc).__name__}") from exc
    if len(re.sub(r"\[page \d+\]|\s", "", text)) < 20:
        raise ParseSkip("it has no text layer, probably a scan. Text in pictures is not read here; save it with text recognition (OCR) first")
    some = ", ".join(map(str, empty[:8])) + (" and more" if len(empty) > 8 else "")
    return ParsedDocument(text=text, language="pdf", mime="application/pdf", pages=n,
                          note=f"no text was found on {len(empty)} of {n} pages ({some}): empty pages, pictures or scans" if empty else "")


def _parse_office(kind: str, data: bytes, limit: int) -> ParsedDocument:
    pages, note = None, ""
    try:
        if kind == "docx":
            text = office.docx(data, limit)
        elif kind == "xlsx":
            text, note = office.xlsx(data, limit)
        else:
            text, pages, note = office.pptx(data, limit)
    except office.TooLarge as exc:
        raise ParseSkip(str(exc)) from exc
    except (office.Malformed, RecursionError) as exc:
        raise ParseError(f"malformed {kind.upper()}: {exc}") from exc
    return ParsedDocument(text=text, language=kind, mime=MIMES[kind], pages=pages, note=note)


def _why_not(ext: str) -> str:
    if ext in PICTURES:
        return "a picture: what it shows is not searched. Attach it to a question for a model that accepts pictures"
    if ext in ARCHIVES:
        return "an archive: import a ZIP file into the workspace of the project to use what is in it"
    if ext in OLD_OFFICE:
        return f"this format ({ext}) cannot be read. Save it as {OLD_OFFICE[ext]} or PDF"
    return f"binary file type {ext}"


def parse_bytes(path: str, data: bytes, *, max_bytes: int, max_pdf_pages: int = 500) -> ParsedDocument:
    if len(data) > max_bytes:
        raise ParseSkip(f"file too large ({len(data)} bytes > {max_bytes})")
    ext = PurePosixPath(path).suffix.lower()
    lang = detect_language(path)
    if ext == ".pdf" or data[:5] == b"%PDF-":
        return _parse_pdf(data, max_pdf_pages)
    if lang in MIMES:
        return _parse_office(lang, data, max_bytes * 4)
    if ext in BINARY_EXTS:
        raise ParseSkip(_why_not(ext))
    if looks_binary(data):
        raise ParseSkip("binary content")
    text = decode_text(data)
    if lang == "html":
        parser = _HTMLText()
        try:
            parser.feed(text)
            parser.close()
        except Exception as exc:
            raise ParseError("malformed HTML") from exc
        return ParsedDocument(text=re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)), language="html",
                              mime="text/html", title=parser.title.strip()[:200])
    if ext == ".ipynb":
        try:
            return ParsedDocument(text=office.notebook(text), language="notebook", mime="application/x-ipynb+json")
        except office.Malformed as exc:
            raise ParseError(f"malformed notebook: {exc}") from exc
    mime = "text/markdown" if lang == "markdown" else "text/plain"
    return ParsedDocument(text=text.replace("\r\n", "\n"), language=lang or "text", mime=mime)


# -- in a process of its own -------------------------------------------------------------------------------------------
TIME_S = 60
MOST_TEXT = 8_000_000
READERS = threading.BoundedSemaphore(2)  # each may use as much memory as MEMORY says
MEMORY = 1024 * 1024 * 1024
_CHILD = """import json, resource, sys
def least(what, n):
    hard = resource.getrlimit(what)[1]
    resource.setrlimit(what, (n if hard == resource.RLIM_INFINITY else min(n, hard), hard))
a = json.loads(sys.argv[1])
least(resource.RLIMIT_CPU, a["time"]); least(resource.RLIMIT_FSIZE, 0); least(resource.RLIMIT_CORE, 0)
if sys.platform == "linux": least(resource.RLIMIT_AS, a["memory"])
sys.path.insert(0, a["root"])
from airag.retrieval.parsers import answer
answer(a)
"""


def answer(a: dict[str, Any]) -> None:
    """What the other process does: file on standard input, result on standard output."""
    try:
        out: dict[str, Any] = asdict(parse_bytes(a["path"], sys.stdin.buffer.read(), max_bytes=a["max_bytes"], max_pdf_pages=a["max_pdf_pages"]))
    except (ParseSkip, ParseError) as exc:
        out = {"skip" if isinstance(exc, ParseSkip) else "error": str(exc)}
    except MemoryError:
        out = {"error": "reading it needs more memory than allowed"}
    if len(out.get("text", "")) > MOST_TEXT:  # a small file can unpack to a text that no search and no model can use
        out["text"] = out["text"][:MOST_TEXT]
        out["note"] = f"only the first {MOST_TEXT // 1_000_000} million characters of its text are used" + (f"; {out['note']}" if out.get("note") else "")
    sys.stdout.buffer.write(json.dumps(out).encode())


def read_document(path: str, data: bytes, *, max_bytes: int, max_pdf_pages: int = 500, time_s: int = TIME_S) -> ParsedDocument:
    """Like ``parse_bytes``. A file that never ends, needs too much memory or crashes its reader costs only that one file, and no more than two
    are read at once."""
    if len(data) > max_bytes or not (detect_language(path) in {"pdf", *MIMES} or data[:5] == b"%PDF-"):
        return parse_bytes(path, data, max_bytes=max_bytes, max_pdf_pages=max_pdf_pages)
    if not READERS.acquire(timeout=time_s * 2):
        raise Busy("other files are being read at this moment. Try again in a minute")
    try:
        return _in_a_process(path, data, max_bytes, max_pdf_pages, time_s)
    finally:
        READERS.release()


def _in_a_process(path: str, data: bytes, max_bytes: int, max_pdf_pages: int, time_s: int) -> ParsedDocument:
    a = {"path": path, "max_bytes": max_bytes, "max_pdf_pages": max_pdf_pages, "time": time_s, "memory": MEMORY, "root": str(Path(__file__).resolve().parents[2])}
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _CHILD, json.dumps(a)], input=data, capture_output=True, timeout=time_s + 5, check=False,
                           cwd="/", env={"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"})
        out = json.loads(r.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ParseError(f"reading it took longer than {time_s} seconds and was ended") from exc
    except ValueError as exc:
        raise ParseError("reading it took too much time or memory, or its content broke the reader") from exc
    if "skip" in out:
        raise ParseSkip(out["skip"])
    if "error" in out:
        raise ParseError(out["error"])
    return ParsedDocument(**out)
