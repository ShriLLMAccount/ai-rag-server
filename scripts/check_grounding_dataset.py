#!/usr/bin/env python3
"""Validate the grounding evaluation dataset and (for the held-out split) check or write its freeze manifest.

    python scripts/check_grounding_dataset.py                    # both splits + the manifest
    python scripts/check_grounding_dataset.py heldout/<kb>       # one knowledge base while writing it
    python scripts/check_grounding_dataset.py --freeze           # write heldout.sha256 (refuses to overwrite)

Mechanical checks only: schema, verbatim evidence quotes, answers that occur in the evidence documents, duplicate
questions. It cannot tell whether a question is good or a ground truth is right; that needs a reader.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "grounding_eval"
MANIFEST = ROOT / "heldout.sha256"
CATEGORIES = {"factual", "paraphrase", "identifier", "numeric", "multi_document", "multi_step", "ambiguous",
              "missing_information", "contradictory", "outdated", "similar_entity", "unanswerable", "mixed_support",
              "code", "misleading_premise", "injection"}
KEYS = {"id", "question", "category", "answerability", "must", "must_not", "expected_docs", "evidence", "abstain_ok",
        "conflict", "distractors", "derived", "notes"}


def norm(s: str) -> str:
    s = re.sub(r"(?<=\d)[,\u00a0\u202f](?=\d{3}\b)", "", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def check_kb(kb: Path) -> tuple[list[str], list[dict[str, Any]]]:
    errs: list[str] = []
    try:
        data = json.loads((kb / "questions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{kb.name}: questions.json: {exc}"], []
    docs = {p.relative_to(kb / "docs").as_posix(): p.read_text(encoding="utf-8")
            for p in sorted((kb / "docs").rglob("*")) if p.is_file()}
    if not docs:
        errs.append(f"{kb.name}: no documents")
    seen: dict[str, str] = {}
    qs = data.get("questions", [])
    for q in qs:
        qid = q.get("id", "?")

        def bad(msg: str, qid: str = qid) -> None:
            errs.append(f"{qid}: {msg}")

        if set(q) - KEYS:
            bad(f"unknown fields {sorted(set(q) - KEYS)}")
        if not str(qid).startswith(kb.name + "-"):
            bad("id must start with the knowledge base directory name")
        if q.get("category") not in CATEGORIES:
            bad(f"unknown category {q.get('category')!r}")
        a = q.get("answerability")
        if a not in ("answerable", "partial", "unanswerable"):
            bad(f"bad answerability {a!r}")
        k = re.sub(r"\W+", " ", str(q.get("question", "")).lower()).strip()
        if not k:
            bad("empty question")
        if k in seen:
            bad(f"same question as {seen[k]}")
        seen[k] = qid
        must, ev = q.get("must", []), q.get("evidence", [])
        for e in [*ev, *q.get("distractors", [])]:
            if e.get("doc") not in docs:
                bad(f"no such document {e.get('doc')!r}")
            elif e.get("quote", "") not in docs[e["doc"]] or len(e.get("quote", "")) < 3:
                bad(f"quote is not verbatim in {e['doc']}: {e.get('quote', '')[:70]!r}")
        for d in q.get("expected_docs", []):
            if d not in docs:
                bad(f"no such expected document {d!r}")
        if a == "unanswerable":
            if must or ev or q.get("expected_docs") or not q.get("abstain_ok"):
                bad("unanswerable questions have no must/evidence/expected_docs and abstain_ok = true")
            continue
        if not must or not ev or not q.get("expected_docs"):
            bad("needs must, evidence and expected_docs")
            continue
        if {e.get("doc") for e in ev} - set(q["expected_docs"]):
            bad("evidence documents must be listed in expected_docs")
        if not all(isinstance(g, list) and g and all(isinstance(x, str) and x.strip() for x in g) for g in must):
            bad("must is a list of non-empty lists of strings")
            continue
        text = norm(" ".join(docs.get(d, "") for d in q["expected_docs"]))
        if not q.get("derived") and q["category"] not in ("misleading_premise",):
            for g in must:
                if not any(norm(x) in text for x in g):
                    bad(f"no alternative of {g} occurs in the expected documents (set derived=true if computed)")
        if q.get("conflict") and len(must) < 2:
            bad("a conflict question needs one must group per value")
    return errs, qs


def manifest_lines() -> list[str]:
    base = ROOT / "heldout"
    return [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(ROOT).as_posix()}"
            for p in sorted(base.rglob("*")) if p.is_file()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("kb", nargs="*", help="<split>/<kb>")
    ap.add_argument("--freeze", action="store_true")
    args = ap.parse_args(argv)
    kbs = [ROOT / k for k in args.kb] or sorted(p.parent for p in ROOT.glob("*/*/questions.json"))
    errs: list[str] = []
    per_split: dict[str, Counter[str]] = {}
    ids: Counter[str] = Counter()
    for kb in kbs:
        e, qs = check_kb(kb)
        errs += e
        c = per_split.setdefault(kb.parent.name, Counter())
        for q in qs:
            ids[q.get("id", "?")] += 1
            c["total"] += 1
            c[str(q.get("answerability"))] += 1
            c["category:" + str(q.get("category"))] += 1
        print(f"{kb.parent.name}/{kb.name}: {len(qs)} questions, {len(e)} problems")
    errs += [f"duplicate id {i}" for i, n in ids.items() if n > 1]
    for split, c in per_split.items():
        print(split, json.dumps(dict(sorted(c.items()))))
    if args.freeze:
        if MANIFEST.exists():
            print("refusing to overwrite the freeze manifest", file=sys.stderr)
            return 1
        if errs:
            print("\n".join(errs), file=sys.stderr)
            return 1
        MANIFEST.write_text("\n".join(manifest_lines()) + "\n")
        print(f"froze {len(manifest_lines())} files")
    elif not args.kb and MANIFEST.exists() and MANIFEST.read_text().splitlines() != manifest_lines():
        errs.append("the held-out split differs from its freeze manifest")
    print("\n".join(errs))
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
