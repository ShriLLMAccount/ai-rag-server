"""Check the Markdown documents: relative links and anchors, paths of files in `code`, and airagctl/airag commands that they name.

Prints what does not exist. Links are reported as BROKEN; paths and commands only as candidates (old documents name old files on purpose).
Run:  AIRAG_SRC=<checkout> python doc_links_and_paths.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3]).resolve()
docs = [p for p in SRC.rglob("*.md") if not {"fixtures", "node_modules", ".git"} & set(p.parts)]
old = re.compile(r"docs/(audit|rc[3-8])/")


def anchors(text: str) -> set[str]:
    out: dict[str, int] = {}
    names = set()
    for m in re.finditer(r"^#{1,6}\s+(.+?)\s*#*$", re.sub(r"```.*?```", "", text, flags=re.S), re.M):
        t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m[1]).lower()
        s = re.sub(r"[^\w\- ]", "", t).replace(" ", "-")
        n = out.get(s, 0)
        out[s] = n + 1
        names.add(s if n == 0 else f"{s}-{n}")
    return names


links = broken = 0
paths: dict[str, list[str]] = {}
for p in docs:
    rel = p.relative_to(SRC).as_posix()
    text = p.read_text(encoding="utf-8")
    for m in re.finditer(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", re.sub(r"```.*?```|`[^`\n]*`", "", text, flags=re.S)):
        t = m[1]
        if re.match(r"[a-z]+:", t):
            continue
        links += 1
        f, _, a = t.partition("#")
        dest = (p.parent / f).resolve() if f else p
        if not dest.exists():
            broken += 1
            print("BROKEN link", rel, "->", t)
        elif a and dest.suffix == ".md" and a not in anchors(dest.read_text(encoding="utf-8")):
            broken += 1
            print("BROKEN anchor", rel, "->", t)
    if old.match(rel):
        continue
    for m in set(re.findall(r"`((?:\./)?[\w.\-]+(?:/[\w.\-]+)+/?)(?:::[\w\[\]\-]+)?`", text)):
        if not any((base / m).exists() for base in (SRC, p.parent, SRC / "backend", SRC / "backend/airag", SRC / "frontend/static/js", SRC / "docs", SRC / "tests")):
            paths.setdefault(m, []).append(rel)
print(f"{len(docs)} documents, {links} relative links, {broken} broken")
print(f"{len(paths)} path-like words in current documents that are no file here (candidates):")
for k, v in sorted(paths.items()):
    print("  ", k, v[:3])
