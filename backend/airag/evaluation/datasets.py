"""Data sets for the quality of answers. The built-in ones are invented and belong to this repository; others can be read from a directory.

``split`` says what a set may be used for: ``development`` (look at every question, change the program), ``validation`` (choose between settings, look at sums),
``held-out`` (measure at the end, change nothing because of it). Whoever has read the single answers of a held-out set has used it up: write a new one.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("airag.evaluation")
BUILT_IN = Path(__file__).with_name("data")
FORMAT = "airag-dataset/1"
SPLITS = ("development", "validation", "held-out")
KINDS = ("documents", "general", "coding")
MAX_CASES, MAX_BYTES = 500, 5_000_000


class DatasetError(ValueError):
    pass


@dataclass
class Dataset:
    id: str
    title: str
    kind: str
    split: str
    version: int
    description: str
    cases: list[dict[str, Any]]
    docs: dict[str, str] = field(default_factory=dict)
    sha256: str = ""  # of the questions and the documents: two results are only comparable with the same one

    def about(self) -> dict[str, Any]:
        """Without the questions."""
        return {"id": self.id, "title": self.title, "kind": self.kind, "split": self.split, "version": self.version, "description": self.description, "sha256": self.sha256,
                "cases": len(self.cases), "documents": len(self.docs), "characters": sum(map(len, self.docs.values())),
                "categories": sorted({c["category"] for c in self.cases}), "difficulties": sorted({c.get("difficulty", "medium") for c in self.cases})}


def load(directory: Path) -> Dataset:
    """Read one set and check it: a mistake in a question would look like a mistake of the model."""
    try:
        if (f := directory / "dataset.json").is_file():
            d = json.loads(f.read_text(encoding="utf-8"))
        else:  # the layout of the sets for grounding, since RC4
            d = json.loads((directory / "questions.json").read_text(encoding="utf-8"))
            d = {"format": FORMAT, "id": d["kb"], "title": d["kb"], "description": d.get("description", ""), "kind": "documents", "version": 1,
                 "split": {"heldout": "held-out"}.get(directory.parent.name, "development"), "questions": d["questions"]}
        root = directory / "docs"
        # An installation with pip puts __pycache__ beside every .py file, also beside those that are only text to be asked about.
        docs = {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*"))
                if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts} if root.is_dir() else {}
    except (OSError, UnicodeDecodeError, ValueError, KeyError) as exc:
        raise DatasetError(f"{directory.name}: cannot be read ({type(exc).__name__}: {exc})"[:300]) from exc
    cases = d.get("tasks" if d.get("kind") == "coding" else "questions")
    out = Dataset(str(d.get("id", "")), str(d.get("title", "")), str(d.get("kind", "")), str(d.get("split", "")), int(d.get("version", 1)), str(d.get("description", "")),
                  cases if isinstance(cases, list) else [], docs)
    if problems := check(d, out):
        raise DatasetError(f"{directory.name}: " + "; ".join(problems[:5]))
    out.sha256 = hashlib.sha256(json.dumps([out.kind, out.cases, sorted(docs.items())], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return out


def check(d: dict[str, Any], s: Dataset) -> list[str]:
    out = []
    if d.get("format") != FORMAT:
        out.append(f"the format must be {FORMAT}")
    if s.kind not in KINDS or s.split not in SPLITS or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,60}", s.id):
        out.append("id, kind or split is wrong")
    if not 0 < len(s.cases) <= MAX_CASES or sum(map(len, s.docs.values())) > MAX_BYTES:
        out.append(f"a set has 1 to {MAX_CASES} cases and at most {MAX_BYTES // 1_000_000} MB of documents")
    ids = [c.get("id") for c in s.cases]
    if len(set(ids)) != len(ids):
        out.append("two cases have the same id")
    for c in s.cases:
        name = c.get("id")
        if s.kind == "coding":
            if not all(c.get(k) for k in ("task", "files", "answer_file", "tests", "command")) or c["answer_file"] not in c["files"]:
                out.append(f"{name}: task, files, answer_file, tests and command are needed")
            elif any(p.startswith(("/", ".")) or ".." in p for p in (*c["files"], *c["tests"])) or set(c["files"]) & set(c["tests"]):
                out.append(f"{name}: a path is not allowed, or a test has the name of a file")
            continue
        if not c.get("question") or not c.get("category") or c.get("answerability") not in ("answerable", "partial", "unanswerable"):
            out.append(f"{name}: question, category and answerability are needed")
            continue
        if (c["answerability"] == "unanswerable") == bool(c.get("must")):
            out.append(f"{name}: an answerable question needs facts to look for, an unanswerable one must not have any")
        if missing := [p for p in c.get("expected_docs", []) if p not in s.docs]:
            out.append(f"{name}: there is no document {missing[0]}")
        out += [f"{name}: {e['doc']} does not contain the quoted evidence" for e in c.get("evidence", []) if e["quote"] not in s.docs.get(e["doc"], "")]
    return out


def built_in(faulty: list[str] | None = None) -> dict[str, Dataset]:
    """A set with a mistake is left out and named in ``faulty``: it must not take the others and the earlier results with it."""
    out = {}
    for p in sorted(BUILT_IN.iterdir()):
        if p.is_dir():
            try:
                s = load(p)
            except DatasetError as exc:
                log.error("data set left out: %s", exc)
                if faulty is not None:
                    faulty.append(str(exc))
            else:
                out[s.id] = s
    return out
