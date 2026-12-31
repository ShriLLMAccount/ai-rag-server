"""Are values of XLSX and DOCX files kept as the office program shows them, or is their loss reported? Files are made here.

DEMONSTRATES EXISTING DEFECTS of RC9 (retrieval/office.py). Needs openpyxl and python-docx.  Run:  AIRAG_SRC=<checkout> python office_fidelity.py
"""
import datetime
import io
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
import docx  # noqa: E402
import openpyxl  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from airag.retrieval.parsers import parse_bytes  # noqa: E402


def check(what, text, note, want):
    print("PASS  " if want in text or note else "DEFECT", f"{what}: wanted {want!r}, got {text!r}, note {note!r}")


wb = openpyxl.Workbook()
ROWS = [("whole number", 45, "General", "45"), ("date", datetime.date(2026, 3, 1), "yyyy-mm-dd", "2026-03-01"), ("duration 36:30", datetime.timedelta(hours=36, minutes=30), "[h]:mm:ss", "36:30"),
        ("duration 36:30 as h:mm", datetime.timedelta(hours=36, minutes=30), "[h]:mm", "36:30"), ("percent", 0.25, "0%", "25"), ("postcode", 1067, "00000", "01067"),
        ("dollars", 1234.5, '"$"#,##0.00', "$")]
for i, (name, value, fmt, _) in enumerate(ROWS, 1):
    wb.active.cell(i, 1, name)
    wb.active.cell(i, 2, value).number_format = fmt
wide = wb.create_sheet("Wide")
wide.cell(1, 1, "first")
wide.cell(1, 501, "column501")
b = io.BytesIO()
wb.save(b)
d = parse_bytes("a.xlsx", b.getvalue(), max_bytes=10**7)
lines = {ln.split(": ", 1)[1].split(" | ")[0]: ln.split(" | ")[-1] for ln in d.text.split("\n") if " | " in ln}
for name, _, _, want in ROWS:
    check(f"XLSX {name}", lines[name], d.note, want)
check("XLSX column 501", "column501" if "column501" in d.text else "nothing", d.note, "column501")

doc = docx.Document()
p = doc.add_paragraph()
r = p.add_run("temperature ")
r._r.append(OxmlElement("w:noBreakHyphen"))
r.add_text("5 degrees, call 555")
r._r.append(OxmlElement("w:noBreakHyphen"))
r.add_text("1234")
t = doc.add_table(rows=2, cols=3)
for j, x in enumerate(("Item", "Low", "Max")):
    t.cell(0, j).text = x
t.cell(1, 0).merge(t.cell(1, 1)).text = "Widget"
t.cell(1, 2).text = "99"
b = io.BytesIO()
doc.save(b)
d = parse_bytes("a.docx", b.getvalue(), max_bytes=10**7)
got = d.text.replace("\u2011", "-")
check("DOCX sign", got.split(" degrees")[0], d.note, "-5")
check("DOCX phone number", got.split("call ")[1].split("\n")[0], d.note, "555-1234")
row = next(x for x in got.split("\n") if "Widget" in x)
print("PASS  " if len(row.strip("|").split("|")) == 3 else "DEFECT", f"DOCX merged cell keeps 99 under 'Max': {row!r}")
