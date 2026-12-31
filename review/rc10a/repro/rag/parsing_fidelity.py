"""Is text of HTML files and of files in other encodings kept, or its loss reported? Function level.

DEMONSTRATES EXISTING DEFECTS of RC9 (retrieval/parsers.py).  Run:  AIRAG_SRC=<checkout> python parsing_fidelity.py
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.retrieval.parsers import ParseSkip, parse_bytes  # noqa: E402


def show(what, name, data, want):
    try:
        d = parse_bytes(name, data, max_bytes=10**6)
    except ParseSkip as e:
        print("PASS  ", what, "-> refused with a reason:", e)
        return
    missing = [w for w in want if w not in d.text.replace("|", " ").split()]
    print("DEFECT" if missing and not d.note else "PASS  ", what, "->", repr(d.text.strip()[:90]), "| note:", repr(d.note), "| not found as words:", missing)


show("HTML paragraphs", "a.html", b"<p>Widget</p><p>12</p>", ["Widget", "12"])
show("HTML table, compact", "a.html", b"<table><tr><td>Widget</td><td>12</td><td>34</td></tr></table>", ["Widget", "12", "34"])
show("HTML definition list", "a.html", b"<dl><dt>Port</dt><dd>8080</dd><dt>Host</dt><dd>pump</dd></dl>", ["Port", "8080", "Host", "pump"])
show("HTML options", "a.html", b"<select><option>A4</option><option>A5</option></select>", ["A4", "A5"])
text = "Die Miete beträgt 450 € – kalt"
show("UTF-8", "a.txt", text.encode(), text.split())
show("UTF-16 with BOM", "a.txt", text.encode("utf-16"), text.split())
show("UTF-16 without BOM", "a.txt", text.encode("utf-16-le"), text.split())
show("Windows-1252", "a.txt", text.encode("cp1252"), text.split())
show("Windows-1251", "a.txt", "Аренда стоит 450".encode("cp1251"), ["Аренда", "стоит"])
show("Shift-JIS", "a.txt", "東京 会議".encode("shift_jis"), ["東京", "会議"])
show("GBK", "a.txt", "北京 会议".encode("gbk"), ["北京", "会议"])
show("UTF-8 with one bad byte at the end", "a.txt", "Herr Müller zahlt 5 Euro ".encode() + b"\xff", ["Herr", "Müller"])
show("UTF-8 with BOM: the first heading", "a.md", "# Titel\n".encode("utf-8-sig"), ["#"])
show("line ends CRLF", "a.txt", b"one\r\ntwo\r\n", ["one", "two"])
