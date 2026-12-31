"""Checks docs/rc10a/findings.json and writes FINDINGS.md from it, so that the two never differ.

    python review/rc10a/tools/render_findings.py [--check]
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs" / "rc10a"
FIELDS = ["id", "title", "severity", "classification", "component", "files", "expected_behavior", "observed_behavior", "impact", "evidence", "reproduction",
          "recommended_fix", "recommended_test", "confidence"]
SEVERITY = {"P0": "blocks an isolated trial, or an immediate risk of losing much data", "P1": "must be resolved before real or private data", "P2": "important", "P3": "minor",
            "P4": "optional"}
KINDS = {"confirmed_defect", "suspected_defect", "design_limitation", "documentation_discrepancy", "test_coverage_gap", "unverified_assumption", "future_enhancement"}


def check(items: list[dict]) -> list[str]:
    bad = []
    ids = [f.get("id") for f in items]
    bad += [f"id used twice: {i}" for i, n in Counter(ids).items() if n > 1]
    for f in items:
        bad += [f"{f.get('id')}: {k} is missing" for k in FIELDS if not f.get(k)]
        bad += [f"{f.get('id')}: unknown field {k}" for k in f if k not in [*FIELDS, "rechecked_by_lead"]]
        if f.get("severity") not in SEVERITY or f.get("classification") not in KINDS or f.get("confidence") not in {"high", "medium", "low"}:
            bad.append(f"{f['id']}: severity, classification or confidence has no known value")
        if not re.fullmatch(r"CLAUDE-\d{3}", str(f.get("id"))):
            bad.append(f"{f.get('id')}: not a valid id")
        for ref in f.get("files", []):
            m = re.fullmatch(r"([^:]+)(?::(\d+)(?:-(\d+))?)?", ref)
            p = ROOT / m[1] if m else None
            if not p or not p.exists():
                bad.append(f"{f['id']}: no such file: {ref}")
            elif m[2] and int(m[3] or m[2]) > len(p.read_text(errors="replace").splitlines()):
                bad.append(f"{f['id']}: no such line: {ref}")
    return bad


def render(items: list[dict]) -> str:
    words = {k: k.replace("_", " ") for k in KINDS}
    out = ["# Findings", "", "Written by `review/rc10a/tools/render_findings.py` from `findings.json`; change that file, not this one. Lines refer to the frozen commit `9b72d87`.", "",
           "| Severity | Meaning | Number | of these confirmed defects |", "|---|---|---|---|"]
    for s, text in SEVERITY.items():
        mine = [f for f in items if f["severity"] == s]
        out.append(f"| {s} | {text} | {len(mine)} | {sum(f['classification'] == 'confirmed_defect' for f in mine)} |")
    out += [f"| all | | {len(items)} | {sum(f['classification'] == 'confirmed_defect' for f in items)} |", "", "| Id | Severity | Kind | Finding |", "|---|---|---|---|"]
    items = sorted(items, key=lambda f: (f["severity"], f["id"]))
    out += [f"| [{f['id']}](#{f['id'].lower()}) | {f['severity']} | {words[f['classification']]} | {f['title'].replace('|', chr(92) + '|')} |" for f in items]
    for f in items:
        out += ["", f"## {f['id']}", "", f"**{f['title']}**", "", f"{f['severity']}, {words[f['classification']]}, confidence {f['confidence']}, component: {f['component']}", "",
                "Files: " + ", ".join(f"`{x}`" for x in f["files"]), ""]
        out += [f"* **{label}:** {f[k]}" for k, label in (("expected_behavior", "Expected"), ("observed_behavior", "Observed"), ("impact", "Impact"), ("evidence", "Evidence"),
                                                          ("reproduction", "Reproduction"), ("recommended_fix", "Recommended correction"), ("recommended_test", "Recommended test"))]
        if f.get("rechecked_by_lead"):
            out.append(f"* **Checked a second time by the lead reviewer:** {f['rechecked_by_lead']}")
        elif f["severity"] in ("P0", "P1"):
            sys.exit(f"{f['id']}: a P0 or P1 finding needs a second check")
    return "\n".join(out) + "\n"


def main() -> int:
    items = json.loads((DOCS / "findings.json").read_text())
    bad = check(items)
    print("\n".join(bad) or f"{len(items)} findings, all complete")
    target, text = DOCS / "FINDINGS.md", render(items) if not bad else ""
    if bad:
        return 1
    if "--check" in sys.argv:
        same = target.exists() and target.read_text() == text
        print("FINDINGS.md is up to date" if same else "FINDINGS.md differs from findings.json")
        return int(not same)
    target.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
