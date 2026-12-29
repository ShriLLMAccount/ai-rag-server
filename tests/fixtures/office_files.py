"""Small Office files, a PDF and pictures, made from text at the time of the test. Everything in them is invented."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from typing import Any
from xml.sax.saxutils import escape

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
P = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
     ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"


def archive(parts: dict[str, str | bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return b.getvalue()


def rels(targets: dict[str, str]) -> str:
    return f'<Relationships xmlns="{RELS}">' + "".join(f'<Relationship Id="{k}" Type="t" Target="{v}"/>' for k, v in targets.items()) + "</Relationships>"


def para(text: str, style: str = "", extra: str = "") -> str:
    pr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
    return f"<w:p>{f'<w:pPr>{pr}</w:pPr>' if pr else ''}<w:r><w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>"


def docx(body: str, **parts: str) -> bytes:
    styles = f'<w:styles {W}><w:style w:styleId="berschrift1"><w:name w:val="heading 1"/></w:style><w:style w:styleId="H2"><w:name w:val="heading 2"/></w:style></w:styles>'
    return archive({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>", "word/styles.xml": styles, **{f"word/{k}.xml": v for k, v in parts.items()}})


def table(rows: list[list[str]]) -> str:
    return "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in r) + "</w:tr>" for r in rows) + "</w:tbl>"


def xlsx(sheets: dict[str, list[tuple[int, dict[str, Any]]]], hidden: tuple[str, ...] = ()) -> bytes:
    """``sheets``: rows as (number, {column: value}). A tuple as value is (number, style); style 1 is a date, 2 a percentage."""
    shared: list[str] = []
    parts: dict[str, str | bytes] = {}
    for n, rows in enumerate(sheets.values(), 1):
        xml = ""
        for number, cells in rows:
            xml += f'<row r="{number}">'
            for col, v in cells.items():
                at = f'r="{col}{number}"'
                if isinstance(v, str):
                    shared.append(v)
                    xml += f'<c {at} t="s"><v>{len(shared) - 1}</v></c>'
                elif isinstance(v, bool):
                    xml += f'<c {at} t="b"><v>{int(v)}</v></c>'
                elif isinstance(v, tuple):
                    xml += f'<c {at} s="{v[1]}"><v>{v[0]}</v></c>'
                else:
                    xml += f'<c {at}><f>SUM(A1:A2)</f><v>{v!r}</v></c>'
            xml += "</row>"
        parts[f"xl/worksheets/sheet{n}.xml"] = f"<worksheet {S}><sheetData>{xml}</sheetData></worksheet>"
    parts["xl/workbook.xml"] = f"<workbook {S}><sheets>" + "".join(
        f'<sheet name="{escape(name)}" sheetId="{n}" r:id="r{n}"{" state=" + chr(34) + "hidden" + chr(34) if name in hidden else ""}/>' for n, name in enumerate(sheets, 1)) + "</sheets></workbook>"
    parts["xl/_rels/workbook.xml.rels"] = rels({f"r{n}": f"worksheets/sheet{n}.xml" for n in range(1, len(sheets) + 1)})
    parts["xl/sharedStrings.xml"] = f"<sst {S}>" + "".join(f"<si><t>{escape(t)}</t></si>" for t in shared) + "</sst>"
    parts["xl/styles.xml"] = (f'<styleSheet {S}><numFmts><numFmt numFmtId="170" formatCode="dd/mm/yyyy"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/>'
                              '<xf numFmtId="10"/></cellXfs></styleSheet>')
    return archive(parts)


def pptx(slides: list[tuple[str, list[str], str]]) -> bytes:
    def shape(text: list[str], kind: str = "") -> str:
        ph = f'<p:nvPr><p:ph type="{kind}"/></p:nvPr>' if kind else "<p:nvPr/>"
        return f"<p:sp><p:nvSpPr>{ph}</p:nvSpPr><p:txBody>" + "".join(f"<a:p><a:r><a:t>{escape(t)}</a:t></a:r></a:p>" for t in text) + "</p:txBody></p:sp>"

    parts: dict[str, str | bytes] = {"ppt/presentation.xml": f"<p:presentation {P}><p:sldIdLst>" + "".join(f'<p:sldId id="{255 + n}" r:id="r{n}"/>' for n in range(1, len(slides) + 1))
                                     + "</p:sldIdLst></p:presentation>",
                                     # the numbers of the files say nothing about the order: here they are the other way round
                                     "ppt/_rels/presentation.xml.rels": rels({f"r{n}": f"slides/slide{len(slides) + 1 - n}.xml" for n in range(1, len(slides) + 1)})}
    for n, (title, lines, notes) in enumerate(slides, 1):
        file = len(slides) + 1 - n
        parts[f"ppt/slides/slide{file}.xml"] = f"<p:sld {P}><p:cSld><p:spTree>{shape([title], 'title')}{shape(lines)}{shape([str(n)], 'sldNum')}</p:spTree></p:cSld></p:sld>"
        if notes:
            parts[f"ppt/slides/_rels/slide{file}.xml.rels"] = rels({"n": f"../notesSlides/notesSlide{file}.xml"})
            parts[f"ppt/notesSlides/notesSlide{file}.xml"] = f"<p:notes {P}><p:cSld><p:spTree>{shape([notes], 'body')}</p:spTree></p:cSld></p:notes>"
    return archive(parts)


def pdf(pages: list[str]) -> bytes:
    """A PDF with one line of text on every page; an empty string gives a page without text."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [" + " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages))) + f"] /Count {len(pages)} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, t in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 700 Td ({t}) Tj ET" if t else ""
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R /Resources << /Font << /F1 3 0 R >> >> >>",
                 f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at) + f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF"
    return out.encode("latin-1")


def exif(orientation: int, secret: bytes) -> bytes:
    """An Exif block as a phone writes it: the orientation, and a text (here for the place)."""
    n = len(secret) + 1
    return b"II\x2a\x00\x08\x00\x00\x00" + struct.pack("<HHHIHHHHII", 2, 0x0112, 3, 1, orientation, 0, 0x010E, 2, n, 38) + b"\x00\x00\x00\x00" + secret + b"\x00"


def jpeg(orientation: int, secret: bytes) -> bytes:
    """The parts of a JPEG file in their order; the picture in it is not a real one."""
    def part(kind: int, data: bytes) -> bytes:
        return bytes([0xFF, kind]) + struct.pack(">H", len(data) + 2) + data

    return (b"\xff\xd8" + part(0xE0, b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00") + part(0xE1, b"Exif\x00\x00" + exif(orientation, secret))
            + part(0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + secret) + part(0xED, b"Photoshop 3.0\x00" + secret) + part(0xE2, b"ICC_PROFILE\x00\x01\x01colours")
            + part(0xFE, secret) + part(0xDB, bytes(65)) + part(0xC2, bytes(9)) + part(0xDA, bytes(6)) + b"\x12\xff\x00\x34\xff\xd0\x56"
            + part(0xC4, b"\x00\xff\xd9\x01") + part(0xDA, bytes(6)) + b"\x78\xff\xd9" + secret)


def png(secret: bytes, orientation: int = 6) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"tEXt", b"Comment\x00" + secret)
            + chunk(b"eXIf", exif(orientation, secret)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))
