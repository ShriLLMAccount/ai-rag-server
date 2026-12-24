"""A small map of a repository: files, what they define, what they import and which names they use.

Python is parsed with the standard library's ``ast`` (``method = 'ast'``). Everything else is read with line patterns and marked
``heuristic``: good enough to find a definition or a neighbour, not a parser. JSON, TOML and Markdown give keys and headings.

Only files whose hash changed are read again. The map holds names, line numbers and first doc lines, not file contents.
"""

from __future__ import annotations

import ast
import json
import math
import re
import sqlite3
import sys
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from ..core.redaction import is_secret_path, redact
from ..db import Database, dumps, loads, now
from ..retrieval.chunking import estimate_tokens
from ..workspace import safefs
from ..workspace.service import WorkspaceService, sha256
from .workcopy import SKIP_DIRS

MAX_FILE_BYTES = 1_000_000
MAX_SYMBOLS = 3000
MAX_REFS = 6000

LANGUAGES = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".vue": "javascript",
    ".svelte": "javascript",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cxx": "cpp",
    ".sh": "shell",
    ".bash": "shell",
    ".json": "json",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "text",
    ".txt": "text",
    ".ini": "ini",
    ".cfg": "ini",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
    ".go": "go",
    ".rs": "rust",
}
_CODE = {"python", "javascript", "typescript", "java", "c", "cpp", "shell", "sql", "go", "rust"}
_CONFIG = {"json", "yaml", "toml", "ini"}
_CONFIG_NAMES = {
    "dockerfile",
    "makefile",
    "cmakelists.txt",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
    "tox.ini",
    "procfile",
}
_TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__)/|(?:^|/)(?:test_[^/]+|tests\.py|conftest\.py|[^/]+_test\.\w+|[^/]+\.(?:test|spec)\.\w+|[^/]+Test\.java)$"
)
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,80}")
_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


@dataclass
class Symbol:
    name: str
    qualname: str
    kind: str
    line: int
    end_line: int
    signature: str = ""
    doc: str = ""


@dataclass
class FileMap:
    path: str
    language: str
    role: str
    method: str = "none"
    error: str = ""
    lines: int = 0
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    refs: list[tuple[str, int, str]] = field(default_factory=list)
    words: list[str] = field(default_factory=list)


def language_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if name in ("makefile", "dockerfile"):
        return name
    return LANGUAGES.get(PurePosixPath(name).suffix, "")


def role_of(path: str, language: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if _TEST_PATH.search(path) and language in _CODE | {""}:
        return "test"
    if language in ("markdown", "text") and name not in _CONFIG_NAMES:
        return "docs"
    if language in _CONFIG or name in _CONFIG_NAMES or name.startswith("."):
        return "config"
    return "source" if language in _CODE | {"html", "css"} else "other"


# ---- reading one file ----------------------------------------------------------------------------------------------
def analyze(path: str, text: str) -> FileMap:
    lang = language_of(path)
    f = FileMap(path, lang, role_of(path, lang), lines=text.count("\n") + (not text.endswith("\n") if text else 0))
    if lang == "python":
        try:
            _python(ast.parse(text), text, f)
            f.method = "ast"
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            f.error = f"line {getattr(exc, 'lineno', '?')}: {getattr(exc, 'msg', type(exc).__name__)}"[:200]
            _patterns(text, f)
    elif lang == "json":
        _json(text, f)
    elif lang == "toml":
        _toml(text, f)
    elif lang:
        _patterns(text, f)
    f.symbols, f.refs, f.imports = f.symbols[:MAX_SYMBOLS], f.refs[:MAX_REFS], sorted(set(f.imports))[:500]
    f.words = _bag(text)
    return f


def _bag(text: str) -> list[str]:
    """Distinct parts of the identifiers and words of a file ("parse_unified_diff" gives itself, parse, unified, diff)."""
    out: Counter[str] = Counter()
    for w in _WORD.findall(text[:400_000]):
        out[w.lower()] += 1
        if "_" in w or not w.islower():
            for p in _PART.findall(w):
                if len(p) > 2:
                    out[p.lower()] += 1
    return [w for w, _ in out.most_common(1500)]


def _doc(node: Any) -> str:
    d = ast.get_docstring(node, clean=True) or ""
    return redact(d.strip().split("\n", 1)[0])[0][:160]


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    a = ast.unparse(node.args)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {node.name}({redact(a)[0] if node.args.defaults or node.args.kw_defaults else a}){ret}"[:400]


_BY_FIELDS = re.compile(r"(?:^|\.)(?:dataclass|define|frozen|mutable|attrs?|NamedTuple|TypedDict|BaseModel|Struct)\b")


def _class_signature(node: ast.ClassDef) -> str:
    """For a class that is created from its fields (a data class, a named tuple) with these fields: nobody can call it without them."""
    bases = ", ".join(ast.unparse(b) for b in node.bases)
    head = f"class {node.name}({bases})" if bases else f"class {node.name}"
    marks = [d for d in map(ast.unparse, node.decorator_list) if _BY_FIELDS.search(d)]
    fields = [ast.unparse(x) for x in node.body if isinstance(x, ast.AnnAssign) and isinstance(x.target, ast.Name)]
    if not fields or not (marks or _BY_FIELDS.search(bases)):
        return head
    return redact(f"{''.join(f'@{m} ' for m in marks[:1])}{head}: {'; '.join(fields)}")[0][:600]


def _python(tree: ast.Module, text: str, f: FileMap) -> None:
    package = f.path.split("/")[:-1]

    def imported(module: str | None, level: int, names: list[ast.alias]) -> None:
        base = package[: len(package) - (level - 1)] if level else []
        prefix = ".".join([*base, *([module] if module else [])])
        mark = "/" if level else ""  # "/a.b": resolved from the file's own place
        if module or not level:
            f.imports.append(mark + prefix)
        f.imports.extend(f"{mark}{prefix}.{n.name}" if prefix else f"{mark}{n.name}" for n in names if n.name != "*")

    def visit(body: list[ast.stmt], prefix: str, inside: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                q = f"{prefix}{node.name}"
                start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                f.symbols.append(
                    Symbol(
                        node.name,
                        q,
                        "method" if inside == "class" else "function",
                        start,
                        node.end_lineno or start,
                        _signature(node),
                        _doc(node),
                    )
                )
                visit(node.body, f"{q}.", "function")
            elif isinstance(node, ast.ClassDef):
                q = f"{prefix}{node.name}"
                start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                f.symbols.append(
                    Symbol(
                        node.name,
                        q,
                        "class",
                        start,
                        node.end_lineno or start,
                        _class_signature(node),
                        _doc(node),
                    )
                )
                visit(node.body, f"{q}.", "class")
            elif isinstance(node, ast.Assign | ast.AnnAssign) and inside != "function":
                for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(t, ast.Name):
                        if node.lineno not in shown:  # one line can hold a thousand names
                            line = text_lines[node.lineno - 1] if node.lineno <= len(text_lines) else ""
                            shown[node.lineno] = redact(line.strip())[0][:160]
                        f.symbols.append(
                            Symbol(
                                t.id,
                                f"{prefix}{t.id}",
                                "field" if inside == "class" else "constant",
                                node.lineno,
                                node.end_lineno or node.lineno,
                                shown[node.lineno],
                            )
                        )
            elif isinstance(node, ast.If | ast.Try | ast.With):
                visit([x for x in ast.iter_child_nodes(node) if isinstance(x, ast.stmt)], prefix, inside)

    text_lines = text.split("\n")
    shown: dict[int, str] = {}
    visit(tree.body, "", "")
    spans = sorted((s.line, s.end_line, s.qualname) for s in f.symbols if s.kind in ("function", "method", "class"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            f.imports.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported(node.module, node.level, node.names)
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name:
                f.refs.append((name, node.lineno, ""))
            f.refs += [
                (a.id, a.lineno, "")
                for a in [*node.args, *(k.value for k in node.keywords)]
                if isinstance(a, ast.Name)
            ]
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            f.refs.append((node.attr, node.lineno, ""))
        elif isinstance(node, ast.ExceptHandler) and node.type is not None:
            f.refs += [(x.id, x.lineno, "") for x in ast.walk(node.type) if isinstance(x, ast.Name)]
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
            f.refs.append((node.exc.id, node.lineno, ""))
        elif isinstance(node, ast.ClassDef):
            f.refs += [(x.id, x.lineno, "") for b in node.bases for x in ast.walk(b) if isinstance(x, ast.Name)]
    seen: set[tuple[str, int]] = set()
    refs = []
    for name, line, _ in f.refs:
        if (name, line) not in seen:
            seen.add((name, line))
            refs.append((name, line))
    refs.sort(key=lambda r: r[1])
    f.refs = _within(refs, spans)


def _within(refs: list[tuple[str, int]], spans: list[tuple[int, int, str]]) -> list[tuple[str, int, str]]:
    """Adds the innermost definition around each use. Both lists are in the order of the lines."""
    out, stack, i = [], [], 0
    for name, line in refs:
        while i < len(spans) and spans[i][0] <= line:
            stack.append(spans[i])
            i += 1
        while stack and stack[-1][1] < line:
            stack.pop()
        out.append((name, line, stack[-1][2] if stack else ""))
    return out


_JS_DEF = re.compile(
    r"^(?P<indent>\s*)(?:export\s+(?:default\s+)?)?(?:abstract\s+)?(?:(?P<fn>(?:async\s+)?function\s*\*?)\s+(?P<a>[\w$]+)|(?P<cls>class|interface|enum|type)\s+"
    r"(?P<b>[\w$]+)|(?:const|let|var)\s+(?P<c>[\w$]+)\s*(?::[^=]+)?=\s*(?P<arrow>(?:async\s*)?(?:\([^)]*\)|[\w$]+)\s*(?::[^=]+)?=>|(?:async\s+)?function)?|"
    r"(?:(?:public|private|protected|static|async|readonly|get|set)\s+)*(?P<m>[\w$]+)\s*\([^;{}]*\)\s*(?::[^{;]+)?\{\s*$)"
)
_JAVA_DEF = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|default)\s+)*(?:(?P<cls>class|interface|enum|record)\s+(?P<b>\w+)|"
    r"(?:<[^>]+>\s*)?[\w<>\[\], .?]+\s+(?P<m>\w+)\s*\([^;{}]*\)\s*(?:throws [\w, .]+)?\{?\s*$)"
)
_C_DEF = re.compile(
    r"^(?:(?:static|inline|extern|const|virtual|template<[^>]*>)\s+)*(?:(?P<cls>struct|class|enum|union|namespace)\s+(?P<b>\w+)\s*[^;]*\{?\s*$|"
    r"[\w:<>*&,\s]+?[\s*&](?P<m>~?[\w:]+)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?\{?\s*$)|^#define\s+(?P<d>\w+)"
)
_SH_DEF = re.compile(
    r"^\s*(?:function\s+(?P<a>[\w-]+)\s*(?:\(\))?|(?P<b>[\w-]+)\s*\(\))\s*\{?|^(?:export\s+)?(?P<c>[A-Z][A-Z0-9_]+)="
)
_GO_DEF = re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?(?P<m>\w+)\s*[(\[]|type\s+(?P<b>\w+)\s+(?P<cls>\w+))")
_RUST_DEF = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+|const\s+)*(?:fn\s+(?P<m>\w+)|(?P<cls>struct|enum|trait|mod|type)\s+(?P<b>\w+))"
)
_SQL_DEF = re.compile(
    r"^\s*CREATE\s+(?:TEMP\s+|UNIQUE\s+|VIRTUAL\s+)*(?P<cls>TABLE|VIEW|INDEX|TRIGGER|FUNCTION)\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`]?(?P<b>\w+)",
    re.I,
)
_YAML_KEY = re.compile(r"^(?P<indent> *)(?:- )?(?P<k>[\w./-]+)\s*:(?:\s|$)")
_INI_KEY = re.compile(r"^\[(?P<s>[^\]]+)\]|^(?P<k>[\w.-]+)\s*[=:]")
_IMPORT = {
    # [ \t]* after ^, not \s*: otherwise every empty line of a long run starts a search to its end.
    "javascript": re.compile(r"(?:\bfrom\s+|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)['\"]([^'\"\n]{1,500})['\"]"),
    "java": re.compile(r"^[ \t]*import[ \t]+(?:static[ \t]+)?([\w.]+)[ \t]*;", re.M),
    "c": re.compile(r"^[ \t]*#[ \t]*include[ \t]*[<\"]([^>\"\n]+)[>\"]", re.M),
    "shell": re.compile(r"^[ \t]*(?:source|\.)[ \t]+[\"']?([^\s\"';&|]+)", re.M),
    "python": re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import|import[ \t]+([\w.]+))", re.M),
    "go": re.compile(r"^[ \t]*(?:import[ \t]+)?(?:\w+[ \t]+)?\"([\w./-]+)\"", re.M),
    "rust": re.compile(r"^[ \t]*(?:pub[ \t]+)?(?:use|mod)[ \t]+([\w:]+)", re.M),
}
# What no definition starts with (comments and closing brackets), and runs of spaces, over which the patterns above would backtrack.
_NO_DEF = frozenset("*}])/,;.=+-|&?\"'`")
_SPACES = re.compile(r"[ \t]{2,}")
_IMPORT["typescript"], _IMPORT["cpp"] = _IMPORT["javascript"], _IMPORT["c"]
_DEFS = {
    "javascript": _JS_DEF,
    "typescript": _JS_DEF,
    "java": _JAVA_DEF,
    "c": _C_DEF,
    "cpp": _C_DEF,
    "shell": _SH_DEF,
    "go": _GO_DEF,
    "rust": _RUST_DEF,
    "sql": _SQL_DEF,
    "python": re.compile(r"^\s*(?:async\s+)?(?:def\s+(?P<m>\w+)|(?P<cls>class)\s+(?P<b>\w+))"),
}
_NO_NAME = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "function",
    "else",
    "do",
    "try",
    "new",
    "sizeof",
    "constructor",
    "throw",
    "await",
}
_CALLED = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")


def heading(ln: str) -> tuple[int, str] | None:
    """Level and title of a Markdown heading. Plain string work: headings are looked for in every line of imported text."""
    level = len(ln) - len(ln.lstrip("#"))
    if not 1 <= level <= 6 or ln[level : level + 1] not in (" ", "\t"):
        return None
    title = ln[level:].strip()
    body = title.rstrip("#")
    title = body.rstrip() if body != title and (not body or body[-1] in " \t") else title
    return (level, title) if title else None


def _patterns(text: str, f: FileMap) -> None:
    f.method = "heuristic"
    lines = text.split("\n")
    if f.language == "markdown":
        heads, fence = [], False
        for i, ln in enumerate(lines, 1):
            if ln.lstrip().startswith(("```", "~~~")):
                fence = not fence
            elif not fence and len(ln) < 400 and (h := heading(ln)):
                heads.append((i, *h))
        for n, (i, level, title) in enumerate(heads):
            end = next((j - 1 for j, lv, _ in heads[n + 1 : n + 400] if lv <= level), len(lines))
            f.symbols.append(Symbol(title[:200], title[:200], "heading", i, end, f"{'#' * level} {title}"[:200]))
        return
    if f.language in ("yaml", "ini"):
        for i, ln in enumerate(lines, 1):
            if len(ln) > 400:
                continue
            m = _YAML_KEY.match(ln) if f.language == "yaml" else _INI_KEY.match(ln)
            if m and (f.language == "ini" or len(m.group("indent")) <= 4):
                k = m.group("k") or m.group("s")
                f.symbols.append(Symbol(k, k, "key", i, i, redact(ln.strip())[0][:160]))
        return
    pattern = _DEFS.get(f.language)
    if pattern is not None:
        found: list[tuple[int, str, str, str]] = []
        for i, ln in enumerate(lines, 1):
            short = ln.strip()
            if not short or len(ln) > 400 or short[0] in _NO_DEF or not (m := pattern.match(_SPACES.sub(" ", ln))):
                continue
            g = m.groupdict()
            name = next((g[k] for k in ("a", "b", "c", "m", "d") if g.get(k)), "")
            if not name or name in _NO_NAME:
                continue
            if g.get("cls"):
                kind = "class"
            elif g.get("d") or (g.get("c") and not g.get("arrow")):
                if ln[:1] in " \t":
                    continue  # a local variable
                kind = "constant"
            else:
                kind = "function"
            found.append((i, name, kind, ln.strip()[:200]))
        ends = _block_ends(lines)
        for n, (i, name, kind, sig) in enumerate(found):
            end = found[n + 1][0] - 1 if n + 1 < len(found) else len(lines)
            f.symbols.append(
                Symbol(
                    name,
                    name,
                    kind,
                    i,
                    (ends(i) or end) if kind != "constant" else i,
                    redact(sig)[0].rstrip("{ "),
                )
            )
        for i, ln in enumerate(lines, 1):
            if len(ln) < 2000:
                f.refs += [(n, i, "") for n in dict.fromkeys(_CALLED.findall(ln)) if n not in _NO_NAME]
    if imp := _IMPORT.get(f.language):
        f.imports = [next(x for x in (m if isinstance(m, tuple) else (m,)) if x) for m in imp.findall(text)]


def _block_ends(lines: list[str]) -> Callable[[int], int]:
    """For a line on which a ``{ … }`` block begins (or up to three lines above it): the last line of the block, 0 if the
    brackets do not tell. One pass, so that a file full of unclosed brackets costs no more than any other."""
    depth = [0]  # after each line; depth[0] is before the first
    first = [0] * (len(lines) + 1)  # does the line contain an opening bracket?
    for i, ln in enumerate(lines, 1):
        opened = ln.count("{")
        first[i] = opened > 0
        depth.append(depth[-1] + opened - ln.count("}"))
    back = [0] * len(depth)  # the next line after which the brackets are closed as they were after this one
    stack: list[int] = []
    for i, d in enumerate(depth):
        while stack and depth[stack[-1]] >= d:
            back[stack.pop()] = i
        stack.append(i)

    def end(line: int) -> int:
        at = next((i for i in range(line, min(line + 4, len(depth))) if first[i]), 0)
        return back[at - 1] if at else 0

    return end


def _keys(value: Any, prefix: str, out: list[str], depth: int = 0) -> None:
    if isinstance(value, dict):
        for k, v in list(value.items())[:300]:
            out.append(f"{prefix}{k}")
            if depth < 2:
                _keys(v, f"{prefix}{k}.", out, depth + 1)


def _key_symbols(value: Any, text: str, f: FileMap) -> None:
    names: list[str] = []
    _keys(value, "", names)
    lines = text.split("\n")
    where: dict[str, int] = {}
    for i, ln in enumerate(lines[:20_000], 1):
        for w in re.findall(r"[\w.@/-]+", ln[:400]):
            where.setdefault(w, i)
    for q in names[:800]:
        name = q.rsplit(".", 1)[-1]
        f.symbols.append(Symbol(name, q, "key", where.get(name, 1), where.get(name, 1)))


def _json(text: str, f: FileMap) -> None:
    try:
        _key_symbols(json.loads(text), text, f)
        f.method = "ast"
    except (ValueError, RecursionError) as exc:
        f.error, f.method = f"invalid JSON: {str(exc)[:120]}", "heuristic"


def _toml(text: str, f: FileMap) -> None:
    try:
        _key_symbols(tomllib.loads(text), text, f)
        f.method = "ast"
    except (ValueError, RecursionError) as exc:
        f.error, f.method = f"invalid TOML: {str(exc)[:120]}", "heuristic"


# ---- the stored map ------------------------------------------------------------------------------------------------
class RepoMap:
    def __init__(self, db: Database, ws: WorkspaceService, *, max_files: int = 20_000) -> None:
        self.db = db
        self.ws = ws
        self.max_files = max_files

    def update(self, project_id: str) -> dict[str, int]:
        """Bring the map up to date. Blocking; run it in a thread."""
        root = self.ws.ensure(project_id)
        known = {
            r["path"]: (r["sha256"], r["size"])
            for r in self.db.query("SELECT path, sha256, size FROM repo_files WHERE project_id=?", (project_id,))
        }
        seen: set[str] = set()
        stats = {"files": 0, "parsed": 0, "removed": 0, "skipped": 0}
        batch: list[tuple[FileMap, str, int]] = []
        for rel, typ, st in safefs.walk(root, max_entries=self.max_files * 3, skip_dirs=SKIP_DIRS):
            if typ != "file" or is_secret_path(rel) or stats["files"] >= self.max_files:
                continue
            if st.st_size > MAX_FILE_BYTES:
                stats["skipped"] += 1
                continue
            try:
                data = safefs.read_file(root, rel, MAX_FILE_BYTES)
            except (OSError, safefs.PathError):
                continue
            if b"\x00" in data[:8192]:
                stats["skipped"] += 1
                continue
            stats["files"] += 1
            seen.add(rel)
            digest = sha256(data)
            if known.get(rel, ("", 0))[0] == digest:
                continue
            batch.append((analyze(rel, data.decode("utf-8", "replace")), digest, len(data)))
            stats["parsed"] += 1
            if len(batch) >= 100:
                self._store(project_id, batch)
                batch = []
        self._store(project_id, batch)
        gone = [p for p in known if p not in seen]
        if gone:
            with self.db.tx() as c:
                for p in gone:
                    self._forget(c, project_id, p)
            stats["removed"] = len(gone)
        return stats

    def _forget(self, c: sqlite3.Connection, project_id: str, path: str) -> None:
        for table in ("repo_files", "repo_symbols", "repo_refs"):
            c.execute(f"DELETE FROM {table} WHERE project_id=? AND path=?", (project_id, path))  # noqa: S608 - fixed names

    def _store(self, project_id: str, batch: list[tuple[FileMap, str, int]]) -> None:
        if not batch:
            return
        t = now()
        with self.db.tx() as c:
            for f, digest, size in batch:
                self._forget(c, project_id, f.path)
                c.execute(
                    "INSERT INTO repo_files(project_id, path, sha256, size, lines, language, role, method, error, imports_json,"
                    " words, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        project_id,
                        f.path,
                        digest,
                        size,
                        f.lines,
                        f.language,
                        f.role,
                        f.method,
                        f.error,
                        dumps(f.imports),
                        " ".join(f.words),
                        t,
                    ),
                )
                c.executemany(
                    "INSERT INTO repo_symbols(project_id, path, name, qualname, kind, line, end_line, signature, doc)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    [
                        (project_id, f.path, s.name, s.qualname, s.kind, s.line, s.end_line, s.signature, s.doc)
                        for s in f.symbols
                    ],
                )
                c.executemany(
                    "INSERT INTO repo_refs(project_id, path, name, line, within) VALUES (?,?,?,?,?)",
                    [(project_id, f.path, *r) for r in f.refs],
                )

    def copy_from(self, source: str, target: str) -> None:
        """Start the map of a working copy with the map of its project (contents are compared by hash afterwards)."""
        with self.db.tx() as c:
            for table, cols in (
                (
                    "repo_files",
                    "path, sha256, size, lines, language, role, method, error, imports_json, words, updated_at",
                ),
                ("repo_symbols", "path, name, qualname, kind, line, end_line, signature, doc"),
                ("repo_refs", "path, name, line, within"),
            ):
                c.execute(f"DELETE FROM {table} WHERE project_id=?", (target,))  # noqa: S608 - fixed names
                c.execute(
                    f"INSERT INTO {table}(project_id, {cols}) SELECT ?, {cols} FROM {table} WHERE project_id=?",  # noqa: S608
                    (target, source),
                )

    # -- questions ---------------------------------------------------------------------------------------------------
    def files(self, project_id: str) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self.db.query(
                "SELECT path, sha256, size, lines, language, role, method, error FROM repo_files WHERE project_id=? ORDER BY path",
                (project_id,),
            )
        ]

    def symbols(self, project_id: str, path: str) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self.db.query(
                "SELECT name, qualname, kind, line, end_line, signature, doc FROM repo_symbols"
                " WHERE project_id=? AND path=? ORDER BY line, id",
                (project_id, path),
            )
        ]

    def find_symbol(self, project_id: str, name: str, limit: int = 30) -> list[dict[str, Any]]:
        """Definitions of a name; "Class.method" and a wrong upper/lower case are understood."""
        q = "SELECT path, name, qualname, kind, line, end_line, signature, doc FROM repo_symbols WHERE project_id=? AND "
        last = re.split(r"[.:#]+", name.strip().strip("()"))[-1]
        rows = self.db.query(q + "name=? LIMIT 200", (project_id, last)) or self.db.query(
            q + "name=? COLLATE NOCASE LIMIT 200", (project_id, last)
        )
        order = {"class": 0, "function": 0, "method": 1, "constant": 2, "field": 3, "key": 4, "heading": 5}
        full = [r for r in rows if r["qualname"].endswith(name.strip().strip("()").replace("::", "."))]
        return [
            dict(r)
            for r in sorted(full or rows, key=lambda r: (order.get(r["kind"], 9), r["path"], r["line"]))[:limit]
        ]

    def locate(self, project_id: str, name: str) -> tuple[str, str] | None:
        """File and full name of a function or class if the name fits exactly one in the program (not in tests). ``csvio.dumps`` is
        ``dumps`` in a file csvio.*, ``Store.all`` a method."""
        parts = name.split(".")
        rows = self.db.query(
            "SELECT s.path, s.qualname FROM repo_symbols s JOIN repo_files f ON f.project_id=s.project_id AND f.path=s.path"
            " WHERE s.project_id=? AND s.name=? AND s.kind IN ('function','class','method') AND f.role='source' LIMIT 50",
            (project_id, parts[-1]),
        )
        found = {(r["path"], r["qualname"]) for r in rows if r["qualname"] == name}
        if not found and len(parts) > 1:
            for r in rows:
                n = r["qualname"].count(".") + 1
                if parts[-n:] == r["qualname"].split(".") and len(parts) > n and _stem(r["path"]) == parts[-n - 1]:
                    found.add((r["path"], r["qualname"]))
        return found.pop() if len(found) == 1 else None

    def references(self, project_id: str, name: str, limit: int = 60) -> list[dict[str, Any]]:
        last = re.split(r"[.:#]+", name.strip().strip("()"))[-1]
        return [
            dict(r)
            for r in self.db.query(
                "SELECT path, line, within FROM repo_refs WHERE project_id=? AND name=? ORDER BY path, line LIMIT ?",
                (project_id, last, limit),
            )
        ]

    def graph(self, project_id: str) -> Graph:
        return Graph(self.db, project_id)

    def outline(self, project_id: str, path: str, *, docs: bool = True) -> str:
        """The definitions of a file as a list. On purpose not in the form of a file: small models copy what looks like one."""
        return outline_of(self.symbols(project_id, path), docs=docs)


def outline_of(symbols: Iterable[dict[str, Any]], *, docs: bool = True) -> str:
    out = []
    for s in symbols:
        if s["kind"] == "field" or (s["kind"] in ("function", "method") and s["qualname"].count(".") > 1):
            continue
        depth = s["qualname"].count(".") if s["kind"] not in ("key", "heading", "constant") else 0
        text = s["signature"] or s["qualname"]
        out.append(f"{'  ' * depth}- line {s['line']}: `{text}`" + (f" ({s['doc']})" if docs and s["doc"] else ""))
    return "\n".join(out)


_DOTTED = re.compile(r"(?<![\w./])[A-Za-z_]\w{2,}(?:\.[A-Za-z_]\w+)+(?![\w/.])")
# Words of a request that say nothing about which file it is about.
COMMON = frozenset(
    """a an and any are as at be been being but by can could do does done each else every for from has have having how if in into is it its
 just like make makes more most must need needs new no not now of on one only or other our out over same should so some such than that the their them then
 there these they this those to too under until up use used uses using very was way we were what when where which while who why will with without would you
 your add added adds change changed changes code correct create error file files fix function get give implement line lines please project return returns
 right set show step sure task test tests text update value values want work works wrong write""".split()
)


# What a request says about the kind of file it is about.
_CUES = {
    "test": re.compile(r"\b(?:regression )?tests?\b|\bcoverage\b", re.I),
    "docs": re.compile(r"\b(?:document(?:ation)?|docs?|readme|changelog|guide|explain|describe)\b", re.I),
    "config": re.compile(r"\b(?:configur\w+|settings? files?|example|environment|dependenc\w+|workflow|pipeline)\b", re.I),
}


def stem(word: str) -> str:
    """Enough to make "hashed" and "hash", "retries" and "retry", "failures" and "failure" the same word."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    for end in ("ing", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            w = w[: -len(end)]
            break
    return w[:-1] if len(w) > 4 and w.endswith("e") else w


def stems(text: str) -> set[str]:
    """The words of a text or of a name (``max_upload_mb``, ``readFile``) that say something about its subject."""
    out: set[str] = set()
    for w in _WORD.findall(text):
        for p in _PART.findall(w) if "_" in w or not w.islower() else (w,):
            if len(p) > 2 and p.lower() not in COMMON:
                out.add(stem(p))
    return out


_SCRIPT_EXT = (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")


def _scripts(base: str) -> list[str]:
    """The files that an import of ``base`` can mean in JavaScript and TypeScript."""
    compiled = re.sub(r"\.([mc]?)js$", r".\1ts", base)
    return [base, *(base + e for e in _SCRIPT_EXT), *(f"{base}/index{e}" for e in _SCRIPT_EXT), compiled, compiled + "x"]


class Graph:
    """Imports between the files of one project, resolved to paths."""

    def __init__(self, db: Database, project_id: str) -> None:
        self.db = db
        self.project_id = project_id
        rows = db.query(
            "SELECT path, role, language, imports_json, words FROM repo_files WHERE project_id=?", (project_id,)
        )
        self.role = {r["path"]: r["role"] for r in rows}
        self.language = {r["path"]: r["language"] for r in rows}
        self._words = {r["path"]: r["words"] for r in rows}
        self._stems: dict[str, tuple[set[str], set[str], set[str]]] | None = None
        self._modules: dict[str, list[str]] = defaultdict(list)
        self._names: dict[str, list[str]] = defaultdict(list)
        for p in self.role:
            self._names[p.rsplit("/", 1)[-1]].append(p)
            if self.language[p] in ("python", "java"):
                parts = p.rsplit(".", 1)[0].split("/")
                if parts[-1] == "__init__":
                    parts.pop()
                for i in range(len(parts)):
                    self._modules[".".join(parts[i:])].append(p)
        self.imports: dict[str, set[str]] = {}
        self.imported_by: dict[str, set[str]] = defaultdict(set)
        for r in rows:
            targets = {
                t for name in loads(r["imports_json"], []) if (t := self._resolve(r["path"], name)) and t != r["path"]
            }
            self.imports[r["path"]] = targets
            for t in targets:
                self.imported_by[t].add(r["path"])

    def _resolve(self, path: str, name: str) -> str:
        lang = self.language[path]
        here = path.rsplit("/", 1)[0] if "/" in path else ""
        if lang in ("python", "java"):
            fixed = name.startswith("/")
            name = name.lstrip("/")
            for cut in (name, name.rsplit(".", 1)[0] if "." in name else ""):
                found = self._modules.get(cut, []) if cut else []
                if cut.split(".")[0] in sys.stdlib_module_names and lang == "python" and not fixed:
                    # "import logging" means a file of the project only where that file would really be found first.
                    found = [p for p in found if p.rsplit(".", 1)[0].removesuffix("/__init__").removeprefix("src/") == cut.replace(".", "/")]
                if fixed:
                    found = [
                        p for p in found if p.rsplit(".", 1)[0].removesuffix("/__init__") == cut.replace(".", "/")
                    ]
                if len(found) == 1 or (found and all(len(p) >= len(found[0]) for p in found)):
                    return found[0]
                if found:
                    return min(found, key=lambda p: (-_common(p, path), len(p), p))
            return ""
        if name.startswith("."):
            return next((c for c in _scripts(_join(here, name)) if c in self.role), "")
        if name.startswith(("@/", "~/")):  # the usual short names of the source directory, wherever that is
            for cand in _scripts(name[2:]):
                found = [p for p in self._names.get(cand.rsplit("/", 1)[-1], []) if p == cand or p.endswith("/" + cand)]
                if found:
                    return min(found, key=lambda p: (-_common(p, path), len(p), p))
            return ""
        found = [p for p in self._names.get(name.rsplit("/", 1)[-1], []) if p.endswith(name)]
        return min(found, key=lambda p: (-_common(p, path), len(p), p)) if found else ""

    def tests_for(self, path: str) -> list[str]:
        """Test files that import a file, or that are named after it."""
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        direct = {p for p in self.imported_by.get(path, ()) if self.role[p] == "test"}
        named = {
            p
            for p, r in self.role.items()
            if r == "test"
            and re.fullmatch(
                rf"(?:test_)?{re.escape(stem)}(?:_tests?|\.test|\.spec|Test)?", p.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            )
            and p != path
        }
        return sorted(direct | named, key=lambda p: (p not in named, p not in direct, p))

    def trail(self, starts: list[tuple[str, str, int]], *, files: int = 12, most: int = 30) -> dict[str, list[tuple[int, int]]]:
        """What a test runs through, read from the code: the files of the program and the first and last line of the definitions in them, the nearest first.
        ``starts``: file, name of the test and the line where it failed; what that line calls comes first. A name is followed into the same
        file and into what the file imports; a method also elsewhere if hardly anything else has its name."""
        out: dict[str, list[tuple[int, int]]] = {}
        seen = {(p, q) for p, q, _ in starts}
        level, n = [s for s in starts if s[0] in self.role], 0
        while level and n < most:
            below: list[tuple[str, str, int]] = []
            for path, within, line in level:
                rows = self.db.query(
                    "SELECT name, line FROM repo_refs WHERE project_id=? AND path=? AND (within=? OR substr(within, 1, ?)=?) ORDER BY line",
                    (self.project_id, path, within, len(within) + 1, within + "."),
                )
                names = dict.fromkeys([r["name"] for r in rows if r["line"] == line] + [r["name"] for r in rows])
                near = {path, *self.imports.get(path, ())}
                near |= {q for p in near if p.endswith("__init__.py") for q in self.imports.get(p, ())}
                near = {p for p in near if self.role.get(p) == "source"}
                for name in list(names)[:80]:
                    found = "SELECT path, qualname, line, end_line FROM repo_symbols WHERE project_id=? AND name=? AND "
                    hits = self.db.query(
                        f"{found}kind IN ('function', 'method') AND path IN (SELECT value FROM json_each(?)) ORDER BY path, line LIMIT 6",  # noqa: S608 - fixed text
                        (self.project_id, name, dumps(sorted(near))),
                    )
                    if not hits:  # in a large project many things have the same name: then nobody can say which one is meant
                        hits = self.db.query(f"{found}kind='method' LIMIT 3", (self.project_id, name))
                        hits = [h for h in hits if self.role.get(h["path"]) == "source"] if len(hits) < 3 else []
                    for h in hits:
                        if (h["path"], h["qualname"]) in seen or n >= most or h["path"] not in out and len(out) >= files:
                            continue
                        seen.add((h["path"], h["qualname"]))
                        out.setdefault(h["path"], []).append((h["line"], h["end_line"]))
                        below.append((h["path"], h["qualname"], 0))
                        n += 1
            level = below
        return out

    def _fields(self) -> dict[str, tuple[set[str], set[str], set[str]]]:
        """Stems of a file's path, of the names it defines, and of all its words."""
        if self._stems is None:
            names: dict[str, set[str]] = defaultdict(set)
            for r in self.db.query(
                "SELECT DISTINCT path, name FROM repo_symbols WHERE project_id=? AND kind!='key'", (self.project_id,)
            ):
                names[r["path"]] |= {stem(x) for x in _PART.findall(r["name"]) if len(x) > 2}
            self._stems = {
                p: ({stem(x) for x in _PART.findall(p) if len(x) > 2}, names[p], {stem(w) for w in words.split()})
                for p, words in self._words.items()
            }
        return self._stems

    def _similar(self, words: set[str], text: str) -> dict[str, tuple[float, list[str]]]:
        """How much a file has in common with the task: rare words count more, words in its path and in the names it defines
        more than words anywhere, and long files, in which every word occurs, less."""
        files = self._fields()
        want = {stem(w): w for w in sorted(words)}
        n = len(files) or 1
        df = [Counter(w for f in files.values() for w in want.keys() & f[i]) for i in range(3)]
        mean = [sum(len(f[i]) for f in files.values()) / n or 1 for i in range(3)]
        cues = {r for r, rx in _CUES.items() if rx.search(text)}
        out = {}
        for p, (path, names, body) in files.items():
            common = want.keys() & (path | names | body)
            if not common:
                continue
            s = 0.0
            for w in common:
                for i, weight in enumerate((0.8, 0.5, 1.0)):
                    field_words = (path, names, body)[i]
                    if w in field_words:
                        size = 0.4 + 0.6 * len(field_words) / mean[i]
                        s += weight * math.log(1 + n / (1 + df[i][w])) / (1 + (1.2 if i else 0.3) * size)
            role = self.role[p]
            s *= (1.5 if role in cues else 0.5) if role in _CUES else 1.0 if role == "source" else 0.3
            out[p] = (2 * s, [want[w] for w in sorted(common, key=lambda w: df[2][w])[:4]])
        return out

    def rank(self, text: str, limit: int = 12) -> list[tuple[str, float, str]]:
        """Files that a task is probably about: ``(path, score, why)``. Names and paths in the task count most, then rare
        words, then the neighbours of what was found."""
        words = {w.lower() for w in _WORD.findall(text)} - COMMON
        for w in _WORD.findall(text):
            if "_" in w or not w.islower():
                words |= {p.lower() for p in _PART.findall(w) if len(p) > 2}
        idents = {
            w
            for w in _WORD.findall(text)
            if "_" in w or re.search(r"[a-z][A-Z]", w) or f"{w}(" in text or f"`{w}" in text
        }
        idents |= {part for m in _DOTTED.findall(text) for part in m.split(".")}  # Orders.add, module.function
        score: dict[str, float] = defaultdict(float)
        why: dict[str, str] = {}

        def add(p: str, s: float, reason: str) -> None:
            score[p] += s
            why.setdefault(p, reason)

        for p in self.role:
            name = p.rsplit("/", 1)[-1]
            # The plain test first: a pattern per file has to be compiled, which adds up in a large project.
            if p in text and re.search(rf"(?<![\w/.-]){re.escape(p)}(?![\w/-])", text):
                add(p, 30, "named in the task")
            elif len(name) > 4 and name in text and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text):
                add(p, 12, "file name in the task")
        for ident in list(idents)[:40]:
            hits = self.db.query(
                "SELECT DISTINCT path, kind FROM repo_symbols WHERE project_id=? AND name=?", (self.project_id, ident)
            )
            for r in hits[:10]:
                add(
                    r["path"],
                    (8 if r["kind"] in ("function", "class", "method") else 4) / max(1, len(hits)) ** 0.5,
                    f"defines {ident}",
                )
        for p, (s, shared) in self._similar(words, text).items():
            add(p, s, "shares words with the task: " + ", ".join(shared))
        best = sorted(score, key=lambda p: (-score[p], p))[:5]
        for p in best:
            for t in self.tests_for(p)[:3]:  # comes along with the file, but not before it
                add(t, max(0.0, 0.5 * score[p] - score[t]), f"tests {p}")
            for t in sorted(self.imports.get(p, ()))[:8]:
                add(t, max(0.0, 0.3 * score[p] - score[t]), f"used by {p}")
        return [(p, round(score[p], 2), why[p]) for p in sorted(score, key=lambda p: (-score[p], p))[:limit]]


def _stem(path: str) -> str:
    return path.rsplit("/", 1)[-1].split(".")[0]


def folders(paths: list[str], first: list[str], max_tokens: int, program: set[str] | None = None) -> str:
    """All folders of a project on few lines: ``shop/{order, voucher}/: api.py rules.py store.py``. Folders with the same files
    stand together. A list of single files would end somewhere in the middle of a large project, and what is missing in it cannot
    be asked for. ``first``: files that matter most; their folders are always written out. ``program``: files of the program itself;
    if there is no room for all names, the names of tests, documents and data go first."""
    names: dict[str, list[str]] = defaultdict(list)
    for p in sorted(paths):
        folder, _, name = p.rpartition("/")
        names[folder].append(name)
    near = {p.rpartition("/")[0] for p in first}

    def lines(whole: Callable[[str], bool]) -> list[str]:
        same: dict[tuple[str, str], list[str]] = defaultdict(list)
        for folder, files in names.items():
            parent, _, last = folder.rpartition("/")
            many = f" and {len(files) - 14} more" if len(files) > 16 and folder not in near else ""
            shown = [*(f for f in files if f"{folder}/{f}" in first), *(f for f in files if f"{folder}/{f}" not in first)][:14] if many else files
            text = ": " + " ".join(shown) + many if whole(folder) else f" ({len(files)} files)" if len(files) > 1 else " (1 file)"
            same[parent + "/" if parent else "", text].append(last)
        out = []
        for (parent, text), last in same.items():
            place = f"{parent}{{{', '.join(last)}}}/" if len(last) > 1 else f"{parent}{last[0]}/" if last[0] else "(top)"
            out.append(place + text)
        return out

    main = near | {p.rpartition("/")[0] for p in program or ()}
    for whole in (lambda f: True, lambda f: f in main, lambda f: f in near, lambda f: False):
        text = "\n".join(lines(whole))
        if estimate_tokens(text) <= max_tokens:
            return text
    return f"{len(paths)} files in {len(names)} folders\n" + text[: max_tokens * 3].rsplit("\n", 1)[0] + "\n(cut off)"


def definition(path: str, text: str, qualname: str) -> str:
    """The text of one function or class, or nothing."""
    lines = text.split("\n")
    return next(("\n".join(lines[s.line - 1 : s.end_line]) for s in analyze(path, text).symbols if s.qualname == qualname), "")


def _common(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a.split("/"), b.split("/"), strict=False):
        if x != y:
            break
        n += 1
    return n


def _join(base: str, rel: str) -> str:
    parts = [p for p in base.split("/") if p]
    for p in rel.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p not in ("", "."):
            parts.append(p)
    return "/".join(parts)


def search_text(
    ws: WorkspaceService, project_id: str, paths: Iterable[str], query: str, *, limit: int = 60, context: int = 0
) -> tuple[list[dict[str, Any]], bool]:
    """Lines that contain ``query`` (a plain text; case counts only if it contains upper case). Returns also whether more exist."""
    root = ws.ensure(project_id)
    exact = query != query.lower()
    out: list[dict[str, Any]] = []
    for p in paths:
        try:
            data = safefs.read_file(root, p, MAX_FILE_BYTES)
        except (OSError, safefs.PathError):
            continue
        if b"\x00" in data[:8192]:
            continue
        text = data.decode("utf-8", "replace")
        if query not in text and (exact or query not in text.lower()):
            continue
        # Hidden in the whole file first: a line from the middle of a key does not look like a secret.
        lines = redact(text)[0].split("\n")
        for i, ln in enumerate(lines, 1):
            if query in ln or (not exact and query in ln.lower()):
                if len(out) >= limit:
                    return out, True
                out.append({"path": p, "line": i, "text": ln.strip()[:240]})
    return out, False
