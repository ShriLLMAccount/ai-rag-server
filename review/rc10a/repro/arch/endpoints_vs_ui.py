"""Compare the HTTP routes of the application with the addresses that the browser code uses.

Purpose: find UI calls to endpoints that do not exist, and endpoints that neither the UI, the worker scripts,
the CLI nor the current docs mention (candidates for removal, not necessarily defects).

Run:  AIRAG_SRC=<checkout> python endpoints_vs_ui.py
Static comparison: "/api/..." literals and template strings in frontend/static/js are matched against the routes
of create_app() and create_worker_app(). Addresses that are built in pieces are shown as "unresolved".
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SRC / "backend"))
os.environ.pop("AIRAG_CONFIG", None)

from airag.api.app import create_app, create_worker_app  # noqa: E402
from airag.config import Settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402


def walk(routes, prefix=""):
    """Routes of an application; newer FastAPI versions keep included routers nested."""
    for r in routes:
        if getattr(r, "methods", None) and getattr(r, "path", None) is not None:
            for m in r.methods - {"HEAD", "OPTIONS"}:
                yield m, prefix + r.path
        inner = getattr(r, "original_router", None)
        if inner is not None:
            c = getattr(r, "include_context", None)
            yield from walk(inner.routes, prefix + (getattr(c, "prefix", "") or ""))


def template(js: str) -> list[tuple[int, str]]:
    out = []
    for m in re.finditer(r"""[`"'](/(?:api|healthz|readyz|worker-api)[^`"']*)""", js):
        s, depth, res, i, start = js, 0, "", m.start(1), m.start(1)
        q = js[m.start()]
        while i < len(s):
            ch = s[i]
            if depth == 0 and ch == q:
                break
            if q == "`" and s.startswith("${", i):
                depth += 1
                if depth == 1:
                    res += "\0"
                i += 2
                continue
            if depth and ch == "{":
                depth += 1
            elif depth and ch == "}":
                depth -= 1
                i += 1
                continue
            if depth == 0:
                res += ch
            i += 1
        out.append((js.count("\n", 0, start) + 1, res.split("?")[0], js[max(0, m.start() - 60):m.start()]))
    return out


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        ctx = build_context(Settings(data_dir=Path(tmp)))
        try:
            routes = sorted(set(walk(create_app(ctx).routes)))
            worker = sorted(set(walk(create_worker_app(ctx).routes)))
        finally:
            ctx.db.close()
    api = [(m, p) for m, p in routes if p.startswith("/api") or p in ("/healthz", "/readyz")]
    rx = [(m, p, re.compile("^" + re.sub(r"\\{[^}]*\\}", "(?:[^/]+)", re.escape(p)) + "$")) for m, p in api]
    used: dict[tuple[str, str], list[str]] = {}
    missing = []
    for f in sorted((SRC / "frontend/static/js").glob("*.js")):
        for line, addr, before in template(f.read_text(encoding="utf-8")):
            probe = addr.replace("\0", "X")
            hits = [(m, p) for m, p, r in rx if r.match(probe)]
            if not hits and "\0" in addr:  # the last piece may be a query or a further path
                cut = re.sub(r"\0+$", "", addr).replace("\0", "X").rstrip("/")
                hits = [(m, p) for m, p, r in rx if r.match(cut)] or [(m, p) for m, p in api if len(cut) > 5 and p.startswith(re.sub(r"X", "{", cut).split("{")[0]) and addr.endswith("\0")]
            if not hits:
                missing.append(f"{f.name}:{line} {addr.replace(chr(0), '${}')}")
            v = re.search(r"\b(get|post|put|patch|del|upload|postText)\($", before)
            method = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "del": "DELETE", "upload": "POST", "postText": "POST"}.get(v.group(1)) if v else None
            m2 = re.search(r"api\(\s*[\"'](\w+)[\"'],\s*$", before)
            method = m2.group(1) if m2 else method
            for h in hits:
                if method is None or method == h[0]:
                    used.setdefault(h, []).append(f"{f.name}:{line}")
            if hits and method and not any(h[0] == method for h in hits):
                missing.append(f"{f.name}:{line} {method} {addr.replace(chr(0), '${}')} (path exists, method does not)")
        # Second pass: addresses put together from a base in the same file, such as this.base("/files/tree") or `${url}/cancel`.
        js = f.read_text(encoding="utf-8")
        bases = {re.sub(r"\0+$", "\0", a) for _, a, _ in template(js) if a.startswith("/api")} | {a.rstrip("\0") for _, a, _ in template(js) if a.startswith("/api") and re.search(r"\w\0$", a)} | {"/api/projects/\0", "/api/agent/runs/\0"}
        rel = [(m.start(), m.group(1), m.group(2)) for m in re.finditer(r"""(?:this\.base|this\.url|this\.act|\burl)\(\s*([`"'])(/[^`"']*)""", js)]
        rel += [(m.start(), "`", m.group(1)) for m in re.finditer(r"`\$\{(?:url|base)\}(/[^`]*)`", js)]
        rel += [(m.start(), '"', "/" + m.group(1)) for m in re.finditer(r'\burl\(id, "(\w+)"', js)]
        for pos, _, suffix in rel:
            suffix = re.sub(r"\$\{[^{}]*\}", "X", re.sub(r"\$\{first.*", "", suffix)).split("?")[0]
            before = js[max(0, pos - 60):pos]
            v = re.search(r"\b(get|post|put|patch|del|upload|postText)\($", before)
            method = {"del": "DELETE", "upload": "POST", "postText": "POST"}.get(v.group(1), v.group(1).upper()) if v else None
            found = False
            for b in bases:
                whole = re.sub("\0", "X", b).rstrip("/") + suffix
                for m, p, r in rx:
                    if r.match(whole) and (method is None or method == m):
                        used.setdefault((m, p), []).append(f"{f.name}:{js.count(chr(10), 0, pos) + 1}")
                        found = True
            if not found:
                missing.append(f"{f.name}:{js.count(chr(10), 0, pos) + 1} {method} <base>{suffix}")
    print(f"{len(api)} UI/API routes, {len(worker)} worker routes")
    for x in missing:
        print("DEFECT? UI address without a route:", x)
    unused = [r for r in api if r not in used]
    text = {p: p.read_text(encoding="utf-8", errors="replace") for d, g in (("backend", "**/*.py"), ("scripts", "*"), ("workers", "**/*"), ("docs", "**/*.md"), ("tests", "**/*.py"), (".", "*.md"), (".", "airagctl"))
            for p in (SRC / d).glob(g) if p.is_file()}
    for m, p in unused:
        lit = re.compile(re.sub(r"\\{[^}]*\\}", "[^/\\\\s\"'`]+", re.escape(p)) + r"(?![\w/])")
        who = sorted({str(q.relative_to(SRC)).split("/")[0] for q, t in text.items() if "api/routes" not in str(q) and lit.search(t)})
        print("not used by the UI:", m, p, "| mentioned in", who)
    print("PASS" if not missing else "DEFECT?", f"{len(missing)} UI addresses without a route; {len(unused)} routes not used by the UI")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
