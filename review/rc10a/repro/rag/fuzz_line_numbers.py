"""Property check: do stored passages carry exactly the lines that their citation names, and is every line of a file in some passage?

Random documents (Markdown, plain text, Python, JavaScript, Go, Java, C, Ruby, shell, YAML, JSON, CSV, SQL) with blank lines, fences, very long lines,
CRLF, form feeds, private keys and passwords (redaction must not move lines), cut with the application's own parser, redaction and chunker.
For every passage: text == lines[start-1:end] of the redacted file (CSV: without the repeated header; longer than one passage: a piece of
that line; a passage next to an overlong line may repeat a line or hold a piece of it, which is counted apart). For every file: every non-blank line lies in the range of a passage.
Run:  AIRAG_SRC=<checkout> python fuzz_line_numbers.py [number of documents, default 4000]
"""
import os
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.core.redaction import redact  # noqa: E402
from airag.retrieval.chunking import chunk_document  # noqa: E402
from airag.retrieval.parsers import parse_bytes  # noqa: E402

EXT = ["md", "txt", "py", "js", "ts", "go", "java", "c", "cpp", "rb", "sh", "yaml", "json", "csv", "sql", "rs", "kt", "php", "cs", "rst", "toml"]
WORDS = "alpha beta gamma delta Größe 東京 prix the of 12 3.5 return if x = foo( ) { } ; # ## ``` | , : \t".split(" ")


def line(r: random.Random, ext: str) -> str:
    k = r.random()
    if k < 0.18:
        return "" if r.random() < 0.8 else "   "
    if k < 0.23:
        return "x" * r.choice([399, 401, 1799, 1800, 1801, 5000]) + " end"
    if k < 0.26:
        return "password = " + "s3cr3tvalue" + str(r.randrange(10**6))
    if k < 0.40:
        n = r.randrange(1000)
        return {"py": r.choice([f"def f{n}():", f"class C{n}:", "    def m(self):", "    return 1", "@deco", "x = 1", "async def g():", "    pass"]),
                "md": r.choice([f"# H {n}", f"## S {n}", "```", "~~~", "- item", "| a | b |"]), "rst": "Title\n=====",
                "go": f"func F{n}() {{", "js": f"function f{n}() {{", "ts": f"interface I{n} {{", "java": f"public class A{n} {{", "c": f"int f{n}(int a)",
                "cpp": f"class A{n} {{", "rb": f"def m{n}", "sh": f"f{n}() {{", "rs": f"fn f{n}() {{", "kt": f"fun f{n}() {{", "php": f"function f{n}() {{",
                "cs": f"public class A{n} {{"}.get(ext, f"key{n}: value")
    return " " * r.choice([0, 0, 0, 2, 4]) + " ".join(r.choice(WORDS) for _ in range(r.randrange(1, 14)))


KEY = "-----BEGIN " "PRIVATE KEY-----\n" + "\n".join("A" * 64 for _ in range(5)) + "\n-----END PRIVATE KEY-----"


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    bad: Counter[str] = Counter()
    first: dict[str, str] = {}
    chunks_seen = pieces = cosmetic = 0
    for seed in range(n):
        r = random.Random(seed)
        ext = EXT[seed % len(EXT)]
        body = [line(r, ext) for _ in range(r.choice([1, 3, 20, 80, 300]))]
        if ext == "py" and r.random() < 0.7:  # make most of them parse
            body = [x for i in range(r.randrange(1, 25)) for x in ([f"class K{i}:", "    a = 1", ""] + [y for j in range(r.randrange(1, 9)) for y in (
                ["    @deco"] if r.random() < .3 else []) + [f"    def m{j}(self):", '        """doc', '        more"""', *["        x = 'abcdefgh' * 3"] * r.randrange(1, 40), ""]]
                if r.random() < .5 else [f"def f{i}():", *["    y = 2"] * r.randrange(1, 60), "", "z = 3"])]
        if r.random() < 0.1:
            body.insert(r.randrange(len(body) + 1), KEY)
        nl = "\r\n" if r.random() < 0.25 else "\n"
        raw = nl.join("\n".join(body).split("\n")) + (nl if r.random() < .7 else "")
        d = parse_bytes(f"a.{ext}", raw.encode(), max_bytes=10**8)
        text, _ = redact(d.text)
        if text.count("\n") != raw.count("\n"):
            bad["redaction or parsing moved lines"] += 1
            first.setdefault("redaction or parsing moved lines", f"seed {seed} .{ext}")
        lines = text.split("\n")
        mc, ov = r.choice([(1800, 200), (1800, 200), (400, 80), (300, 0)])
        covered: set[int] = set()
        for c in chunk_document(text, d.language, mc, ov):
            chunks_seen += 1
            covered |= set(range(c.start_line, c.end_line + 1))
            want = "\n".join(lines[c.start_line - 1:c.end_line])
            if ext == "csv" and c.text != want and c.text.endswith("\n" + want):
                continue
            if c.text == want:
                continue
            if c.start_line == c.end_line and (c.text in want or (ext == "csv" and c.text.split("\n", 1)[-1] in want)):
                pieces += 1
                continue
            have, there = c.text.split("\n"), want.split("\n")
            if all(any(a in b for b in there) for a in have) and all(b in have for b in there if b.strip() and len(b) <= mc):
                cosmetic += 1  # the range is right; a line is repeated, or only a piece of an overlong one is in this passage
                continue
            k = "passage text differs from its line range"
            bad[k] += 1
            first.setdefault(k, f"seed {seed} .{ext} lines {c.start_line}-{c.end_line} text={c.text[:120]!r} file={want[:120]!r}")
        if missing := [i + 1 for i, x in enumerate(lines) if x.strip() and i + 1 not in covered]:
            bad["line in no passage"] += 1
            first.setdefault("line in no passage", f"seed {seed} .{ext} {missing[:5]}")
    print(f"{n} documents, {chunks_seen} passages, {pieces} pieces of overlong lines, {cosmetic} with a repeated or partial line next to an overlong one (range right)")
    for k, v in bad.items():
        print("DEFECT", k, v, "first:", first[k])
    if not bad:
        print("PASS every passage is exactly its line range; every non-blank line is in a passage")


if __name__ == "__main__":
    main()
