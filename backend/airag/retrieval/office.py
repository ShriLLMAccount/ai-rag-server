"""Text of DOCX, XLSX and PPTX files and of notebooks, with the structure that a search and a model need: headings, tables, sheets, slides.

Only the standard library. The files are archives from anywhere: every part is read up to a limit, declarations of entities are refused,
and nothing in them is run (macros, formulas, links to other files).
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from xml.etree import ElementTree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
STRICT = (("http://purl.oclc.org/ooxml/wordprocessingml/main", W), ("http://purl.oclc.org/ooxml/drawingml/main", A),
          ("http://purl.oclc.org/ooxml/presentationml/main", P), ("http://purl.oclc.org/ooxml/spreadsheetml/main", S),
          ("http://purl.oclc.org/ooxml/officeDocument/relationships", R))  # "Strict Open XML" uses other names for the same things
DATE_FORMATS = {*range(14, 23), *range(45, 48)}  # built into the format, never written into the file


class Malformed(Exception):
    """The file is not what its name says, or damaged."""


class TooLarge(Exception):
    pass


class Package:
    """The parts of an Office file, up to a number of bytes altogether."""

    def __init__(self, data: bytes, limit: int) -> None:
        self.left = limit
        try:
            self.zf = zipfile.ZipFile(io.BytesIO(data))
            self.names = set(self.zf.namelist())
        except (zipfile.BadZipFile, ValueError, NotImplementedError) as exc:
            raise Malformed("it is not a readable archive") from exc

    def read(self, name: str, *, needed: bool = False) -> bytes:
        if name not in self.names:
            if needed:
                raise Malformed(f"the part {posixpath.basename(name)} is missing")
            return b""
        info = self.zf.getinfo(name)
        if info.file_size > self.left:
            raise TooLarge(f"unpacked, its text has more than the allowed size (part {posixpath.basename(name)})")
        try:
            with self.zf.open(info) as f:
                data = f.read(self.left + 1)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as exc:  # RuntimeError: with a password
            raise Malformed("a part of it cannot be unpacked (damaged, or protected with a password)") from exc
        self.left -= len(data)
        if self.left < 0:
            raise TooLarge("unpacked, its text has more than the allowed size")
        head = data[:4096]
        if b"\x00" in head or b"<!DOCTYPE" in head or b"<!ENTITY" in data:
            raise Malformed("it declares entities or uses an unusual encoding, which Office does not write")
        for strict, usual in STRICT:
            data = data.replace(strict.encode(), usual[1:-1].encode())
        return data

    def tree(self, name: str, *, needed: bool = False) -> Any:
        data = self.read(name, needed=needed)
        if not data:
            return None
        try:
            return ElementTree.fromstring(data)  # noqa: S314 - declarations of entities were refused above
        except (ElementTree.ParseError, ValueError) as exc:
            raise Malformed("its XML is damaged") from exc

    def related(self, name: str) -> dict[str, str]:
        """The parts that a part refers to, by their id."""
        folder, base = posixpath.split(name)
        root = self.tree(f"{folder}/_rels/{base}.rels")
        out = {}
        for r in root if root is not None else ():
            if r.get("TargetMode") != "External":
                out[r.get("Id", "")] = posixpath.normpath(posixpath.join(folder, r.get("Target", ""))) if not r.get("Target", "").startswith("/") else r.get("Target", "")[1:]
        return out


def _one_line(text: str) -> str:
    return " ".join(text.split())


# -- DOCX --------------------------------------------------------------------------------------------------------------
def _words(el: Any, out: list[str]) -> None:
    for c in el:
        if c.tag == W + "t":
            out.append(c.text or "")
        elif c.tag in (W + "tab", W + "ptab"):
            out.append("\t")
        elif c.tag in (W + "br", W + "cr"):
            out.append("\n")
        elif c.tag == W + "footnoteReference":
            out.append(f"[note {c.get(W + 'id')}]")
        elif c.tag not in (MC + "Fallback", W + "del", W + "moveFrom", W + "pPr", W + "rPr"):  # Fallback: the same text once more
            _words(c, out)


def _paragraph(p: Any, names: dict[str, str]) -> str:
    out: list[str] = []
    _words(p, out)
    text = "".join(out).strip()
    if not text:
        return ""
    style = p.find(f"{W}pPr/{W}pStyle")
    name = names.get(style.get(W + "val", ""), style.get(W + "val", "")) if style is not None else ""
    level = p.find(f"{W}pPr/{W}outlineLvl")
    if m := re.fullmatch(r"(?i)heading\s*([1-9])", name):
        return f"\n{'#' * min(6, int(m[1]))} {_one_line(text)}\n"
    if name.lower() == "title":
        return f"\n# {_one_line(text)}\n"
    if level is not None and (level.get(W + "val") or "9") < "6" and len(text) < 200:
        return f"\n{'#' * (int(level.get(W + 'val')) + 1)} {_one_line(text)}\n"
    return f"- {text}" if p.find(f"{W}pPr/{W}numPr") is not None else text


WRAPPERS = (W + "sdt", W + "sdtContent", W + "ins", W + "smartTag", W + "customXml", W + "moveTo")


def _within(el: Any, tag: str, depth: int = 0) -> Iterator[Any]:
    """The parts of a table, also those inside a control or a tracked change."""
    for c in el:
        if c.tag == tag:
            yield c
        elif c.tag in WRAPPERS and depth < 40:
            yield from _within(c, tag, depth + 1)


def _blocks(el: Any, names: dict[str, str], depth: int = 0) -> Iterator[str]:
    if depth > 40:
        return
    for c in el:
        if c.tag == W + "p":
            yield _paragraph(c, names)
        elif c.tag == W + "tbl":
            rows = []
            for tr in _within(c, W + "tr"):  # its own rows: those of a table in a cell are read with that cell
                cells = [_one_line(" ".join(_blocks(tc, names, depth + 1))) for tc in _within(tr, W + "tc")]
                if any(cells):
                    rows.append("| " + " | ".join(cells) + " |")
            if rows:
                yield "\n" + "\n".join([rows[0], "|" + " --- |" * (rows[0].count(" | ") + 1), *rows[1:]]) + "\n"
        elif c.tag in WRAPPERS:
            yield from _blocks(c, names, depth + 1)


def docx(data: bytes, limit: int) -> str:
    z = Package(data, limit)
    root = z.tree("word/document.xml", needed=True)
    styles = z.tree("word/styles.xml")
    names = {}
    for s in styles.iter(W + "style") if styles is not None else ():
        n = s.find(W + "name")
        names[s.get(W + "styleId", "")] = n.get(W + "val", "") if n is not None else ""
    body = root.find(W + "body")
    out = list(_blocks(body if body is not None else root, names))
    notes = z.tree("word/footnotes.xml")
    for n in notes.iter(W + "footnote") if notes is not None else ():
        words = _one_line(" ".join(_blocks(n, names)))
        if words and n.get(W + "type") in (None, "normal"):
            out.append(f"[note {n.get(W + 'id')}] {words}")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


# -- XLSX --------------------------------------------------------------------------------------------------------------
def _column(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _date(number: str, base_1904: bool) -> str:
    try:
        v = float(number)
        if not 0 <= v < 2_958_466:
            return number
        if v < 1:
            return (datetime(2000, 1, 1) + timedelta(seconds=round(v * 86400))).strftime("%H:%M:%S")
        base = datetime(1904, 1, 1) if base_1904 else datetime(1899, 12, 30) if v >= 60 else datetime(1899, 12, 31)
        d = base + timedelta(seconds=round(v * 86400))
        return d.strftime("%Y-%m-%d" if v == int(v) else "%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError):
        return number


def _number(v: str) -> str:
    """0.30000000000000004 is how the file stores what the user sees as 0.3."""
    try:
        return f"{float(v):.15g}" if "." in v or "e" in v.lower() else v
    except ValueError:
        return v


def _cell(c: Any, shared: list[str], dates: set[int], base_1904: bool) -> str:
    kind, v = c.get("t", "n"), c.find(S + "v")
    if kind == "inlineStr":
        return _one_line("".join(t.text or "" for t in c.iter(S + "t")))
    if v is None or v.text is None:
        return f"={c.find(S + 'f').text}" if c.find(S + "f") is not None and c.find(S + "f").text else ""
    if kind == "s":
        i = int(v.text) if v.text.isdigit() else -1
        return shared[i] if 0 <= i < len(shared) else ""
    if kind == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    if kind in ("str", "e", "d"):
        return _one_line(v.text)
    style = c.get("s", "")
    return _date(v.text, base_1904) if style.isdigit() and int(style) in dates else _number(v.text)


def xlsx(data: bytes, limit: int, max_rows: int = 50_000, max_text: int = 8_000_000) -> tuple[str, str]:
    """Text and a note about what was left out. Every line names its row as the program shows it; cells hold the stored results of formulas."""
    z = Package(data, limit)
    book = z.tree("xl/workbook.xml", needed=True)
    rel = z.related("xl/workbook.xml")
    shared = []
    strings = z.tree("xl/sharedStrings.xml")
    for si in strings if strings is not None else ():
        shared.append(_one_line("".join(t.text or "" for r in si if r.tag != S + "rPh" for t in r.iter(S + "t"))))
    dates: set[int] = set()
    styles = z.tree("xl/styles.xml")
    if styles is not None:
        own = {f.get("numFmtId"): f.get("formatCode", "") for f in styles.iter(S + "numFmt")}
        for i, xf in enumerate(styles.find(S + "cellXfs") if styles.find(S + "cellXfs") is not None else ()):
            n = xf.get("numFmtId", "0")
            plain = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", own.get(n, ""))
            if (n.isdigit() and int(n) in DATE_FORMATS) or re.search(r"(?i)[ydhs]|m{1,4}[/.\- ]", plain):
                dates.add(i)
    props = book.find(S + "workbookPr")
    base_1904 = props is not None and props.get("date1904") in ("1", "true")
    out, size, rows, left_out = [], 0, 0, False
    for sheet in book.iter(S + "sheet"):
        part = rel.get(sheet.get(R + "id", ""), "")
        if "worksheets/" not in part:
            continue  # a sheet that is only a chart
        hidden = " (hidden)" if sheet.get("state") in ("hidden", "veryHidden") else ""
        out.append(f"\n## Sheet: {_one_line(sheet.get('name', ''))}{hidden}\n")
        raw, number = z.read(part), 0
        try:
            for _, el in ElementTree.iterparse(io.BytesIO(raw)):  # noqa: S314 - declarations of entities were refused above
                if el.tag != S + "row":
                    continue
                number = int(el.get("r") or number + 1)
                cells: list[str] = []
                room = max_text - size  # a short file can name one long text in a million cells
                for i, c in enumerate(el.findall(S + "c")):
                    at = _column(c.get("r", "")) if c.get("r") else i
                    if not 0 <= at < 16_384:
                        raise Malformed("a cell has an impossible address")
                    text = _cell(c, shared, dates, base_1904)
                    if text and at < 500:
                        cells += [""] * (at + 1 - len(cells))
                        cells[at] = text
                        room -= len(text)
                        if room < 0:
                            break
                el.clear()
                if not cells:
                    continue
                if rows >= max_rows or room < 0:
                    left_out = True
                    break
                line = f"row {number}: " + " | ".join(cells)
                out.append(line)
                size += len(line)
                rows += 1
        except (ElementTree.ParseError, ValueError) as exc:
            raise Malformed("its XML is damaged") from exc
        if left_out:
            break
    return "\n".join(out).strip() + "\n", f"only the first {rows} rows were read" if left_out else ""


# -- PPTX --------------------------------------------------------------------------------------------------------------
def _slide_text(root: Any) -> tuple[str, list[str]]:
    title, lines = "", []
    for shape in root.iter(P + "sp"):
        ph = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
        kind = ph.get("type", "") if ph is not None else ""
        if kind in ("sldNum", "dt", "ftr"):
            continue
        text = [_one_line("".join((t.text or "") if t.tag == A + "t" else " " for t in p.iter() if t.tag in (A + "t", A + "br"))) for p in shape.iter(A + "p")]
        text = [t for t in text if t]
        if kind in ("title", "ctrTitle") and text and not title:
            title = " ".join(text)
        else:
            lines += text
    for tr in root.iter(A + "tr"):
        lines.append("| " + " | ".join(_one_line(" ".join(t.text or "" for t in tc.iter(A + "t"))) for tc in tr.findall(A + "tc")) + " |")
    return title, lines


def pptx(data: bytes, limit: int, max_slides: int = 1000) -> tuple[str, int, str]:
    z = Package(data, limit)
    show = z.tree("ppt/presentation.xml", needed=True)
    rel = z.related("ppt/presentation.xml")
    slides = [rel.get(s.get(R + "id", ""), "") for s in show.iter(P + "sldId")]
    out = []
    for n, part in enumerate(slides[:max_slides], 1):
        root = z.tree(part)
        if root is None:
            continue
        title, lines = _slide_text(root)
        out.append(f"\n## Slide {n}{': ' + title if title else ''}\n")
        out += lines
        for target in z.related(part).values():
            if "notesSlide" in target and (notes := z.tree(target)) is not None:
                said = [x for x in _slide_text(notes)[1] if x]
                if said:
                    out.append("Speaker notes: " + " ".join(said))
    return "\n".join(out).strip() + "\n", len(slides), f"only the first {max_slides} slides were read" if len(slides) > max_slides else ""


# -- Notebooks ---------------------------------------------------------------------------------------------------------
def notebook(text: str, max_output: int = 2000) -> str:
    """Cells of a Jupyter notebook with the text of their outputs; pictures and the bookkeeping of the format are left out."""
    try:
        nb = json.loads(text)
        cells = nb["cells"]
        lang = str((nb.get("metadata") or {}).get("kernelspec", {}).get("language") or "python")[:20]

        def joined(x: Any) -> str:
            return "".join(str(y) for y in x) if isinstance(x, list) else str(x or "")

        out = []
        for i, c in enumerate(cells, 1):
            source = joined(c.get("source")).rstrip()
            if c.get("cell_type") == "markdown":
                out.append(source + "\n")
                continue
            if source:
                out.append(f"## Cell {i}\n```{lang}\n{source}\n```")
            for o in c.get("outputs") or []:
                shown = joined(o.get("text") or (o.get("data") or {}).get("text/plain")) or (f"{o.get('ename')}: {o.get('evalue')}" if o.get("ename") else "")
                if shown.strip():
                    out.append(f"Output:\n```\n{shown[:max_output].rstrip()}\n{'… (shortened)' + chr(10) if len(shown) > max_output else ''}```")
        return "\n".join(out).strip() + "\n"
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise Malformed("it is not a notebook in the present format") from exc
