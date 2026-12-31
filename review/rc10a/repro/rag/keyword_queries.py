"""Which documents does the keyword search find for special words? Through the HTTP API of the unmodified application, no model.

DEMONSTRATES EXISTING LIMITS of RC9 (Chinese/Japanese/Korean words, first 24 words of a question); the other lines are controls that hold.
Run:  AIRAG_SRC=<checkout> python keyword_queries.py
"""
import unicodedata

from _app import check, client, project, search

DOCS = {"tokyo.md": "東京都の人口は約1400万人です。\n", "osaka.md": "大阪の天気は晴れです。\n", "beijing.md": "北京的会议在星期一开始。\n", "korean.md": "회의는 월요일에 시작합니다\n",
        "cafe.md": "Das Café Zürich öffnet um 9 Uhr.\n", "nfd.md": unicodedata.normalize("NFD", "Die Bücherei in Köln schließt früh.") + "\n",
        "id.py": "def send_with_retry(smtpHost, smtp_port=25):\n    return parseHTTPResponse('E-404')\n", "ops.md": "NEAR AND OR NOT column:filter a*b \"quoted\" (paren) -minus\n",
        "num.md": "Section 7 covers part 12-B and phone 0911 555.\n", "arabic.md": "تبدأ الدورة يوم الاثنين\n", "russian.md": "Встреча начинается в понедельник\n",
        "turbine.md": "The turbine calibration interval is 18 weeks.\n"}
LOG = " ".join(f"entry{i}" for i in range(30))
pid = project(DOCS)
total = {}
for group, query, want in [
        ("cjk", "人口", "tokyo.md"), ("cjk", "東京", "tokyo.md"), ("cjk", "大阪", "osaka.md"), ("cjk", "会议", "beijing.md"), ("cjk", "회의", "korean.md"), ("cjk", "월요일", "korean.md"),
        ("accents", "cafe zurich", "cafe.md"), ("accents", unicodedata.normalize("NFD", "Café Zürich"), "cafe.md"), ("accents", "Bücherei Köln", "nfd.md"),
        ("identifiers", "smtp host", "id.py"), ("identifiers", "send with retry", "id.py"), ("identifiers", "parse http response", "id.py"), ("identifiers", "E-404", "id.py"),
        ("operators", 'NEAR("quoted" "b")', "ops.md"), ("operators", "column:filter", "ops.md"), ("operators", "-minus", "ops.md"), ("operators", "part 12-B", "num.md"),
        ("other scripts", "الاثنين", "arabic.md"), ("other scripts", "понедельник", "russian.md"),
        ("long question", "What is the turbine calibration interval?", "turbine.md"), ("long question", LOG + "\nWhat is the turbine calibration interval?", "turbine.md")]:
    found = [h["path"] for h in search(pid, query)]
    ok = check(want in found, f"[{group}] {query[:40]!r} -> {found[:3]}")
    total.setdefault(group, []).append(ok)
for q in ("(((", "*", '"', "how to do it", "AND OR NOT ^"):
    search(pid, q)  # no error
print({k: f"{sum(v)}/{len(v)}" for k, v in total.items()})
client.__exit__(None, None, None)
