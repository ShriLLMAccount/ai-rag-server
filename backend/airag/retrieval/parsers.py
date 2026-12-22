"""Document parsing with defensive limits.

Supported: plain text, Markdown, source code, configuration files, HTML
(tags stripped), PDF (pypdf, text layer only - no OCR), DOCX (stdlib zip+XML).
Binary and unsupported files are skipped with a reason, never crash indexing.
"""

from __future__ import annotations

import html.parser
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree import ElementTree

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
}
NAME_LANG = {"dockerfile": "dockerfile", "makefile": "make", "cmakelists.txt": "cmake", "gemfile": "ruby",
             "rakefile": "ruby", "justfile": "make", "license": "text", "readme": "text", "changelog": "text"}

BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff", ".svgz", ".mp3", ".mp4", ".wav",
    ".ogg", ".flac", ".avi", ".mov", ".mkv", ".webm", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z",
    ".rar", ".jar", ".war", ".class", ".so", ".dll", ".dylib", ".exe", ".bin", ".o", ".a", ".lib", ".pyc",
    ".pyo", ".whl", ".egg", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".sqlite", ".db", ".gguf",
    ".safetensors", ".pt", ".pth", ".onnx", ".npy", ".npz", ".pkl", ".parquet", ".avro", ".iso", ".dmg",
    ".xlsx", ".xls", ".pptx", ".ppt", ".doc", ".odt", ".psd", ".ai", ".sketch", ".fig", ".lock.bin",
}


class ParseSkip(Exception):
    """File intentionally not indexed (binary, unsupported, too large...)."""


class ParseError(Exception):
    """File could not be parsed (malformed)."""


@dataclass
class ParsedDocument:
    text: str
    language: str
    mime: str
    title: str = ""
    pages: int | None = None

    @property
    def has_source_lines(self) -> bool:
        """Do lines of ``text`` correspond to lines of the file? Not for text extracted from HTML, DOCX or PDF."""
        return self.language not in ("html", "docx", "pdf")


def detect_language(path: str) -> str:
    p = PurePosixPath(path)
    name = p.name.lower()
    if name in NAME_LANG:
        return NAME_LANG[name]
    if name.endswith(".env.example"):
        return "dotenv"
    return LANG_BY_EXT.get(p.suffix.lower(), "")


def looks_binary(data: bytes) -> bool:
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
        parts = []
        for i, page in enumerate(reader.pages):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            parts.append(f"\n\n[page {i + 1}]\n{t}")
        text = "".join(parts)
    except (PdfReadError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        raise ParseError(f"malformed PDF: {type(exc).__name__}") from exc
    if not text.strip() or len(re.sub(r"\[page \d+\]|\s", "", text)) < 20:
        raise ParseSkip("PDF has no extractable text layer (OCR not supported)")
    return ParsedDocument(text=text, language="pdf", mime="application/pdf", pages=n)


def _parse_docx(data: bytes, max_uncompressed: int) -> ParsedDocument:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo("word/document.xml")
            if info.file_size > max_uncompressed:
                raise ParseSkip("DOCX document part too large")
            xml = zf.read(info)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ParseError("malformed DOCX") from exc
    if b"<!DOCTYPE" in xml[:2048] or b"<!ENTITY" in xml:
        raise ParseError("DOCX contains a DTD/entity declaration (rejected)")
    try:
        root = ElementTree.fromstring(xml)  # noqa: S314 - DTDs rejected above; expat limits expansion
    except ElementTree.ParseError as exc:
        raise ParseError("malformed DOCX XML") from exc
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras = []
    for p in root.iter(f"{ns}p"):
        paras.append("".join(t.text or "" for t in p.iter(f"{ns}t")))
    return ParsedDocument(
        text="\n".join(paras),
        language="docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def parse_bytes(path: str, data: bytes, *, max_bytes: int, max_pdf_pages: int = 500) -> ParsedDocument:
    if len(data) > max_bytes:
        raise ParseSkip(f"file too large ({len(data)} bytes > {max_bytes})")
    ext = PurePosixPath(path).suffix.lower()
    lang = detect_language(path)
    if ext == ".pdf" or data[:5] == b"%PDF-":
        return _parse_pdf(data, max_pdf_pages)
    if ext == ".docx":
        return _parse_docx(data, max_uncompressed=max_bytes * 4)
    if ext in BINARY_EXTS:
        raise ParseSkip(f"binary file type {ext}")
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
    mime = "text/markdown" if lang == "markdown" else "text/plain"
    return ParsedDocument(text=text.replace("\r\n", "\n"), language=lang or "text", mime=mime)
