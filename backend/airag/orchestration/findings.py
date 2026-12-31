"""What reviewers report: reading their answers, joining duplicates, and what the application itself can establish about a finding.

Three things are kept apart everywhere: what a model says (title, severity, confidence, verdict), what the application checked (does the
quoted text stand in the reviewed files?), and what the user decided. Agreement between models is shown, and never counted as proof.
"""

from __future__ import annotations

import bisect
import json
import re
from typing import Any

SEVERITIES = ["critical", "high", "medium", "low", "info"]
CONFIDENCE = ("high", "medium", "low")
PASTED = "pasted text"  # the name of what was not a file
BEFORE = " (before)"  # after the name of a file: its version before the change that is reviewed
TEXTS = {"quote": 2000, "observed": 3000, "expected": 3000, "evidence": 4000, "reproduction": 3000, "test": 4000, "remediation": 4000}

SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["findings", "summary"],
    "properties": {
        "findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "severity", "file", "line", "quote", "observed", "expected", "reproduction", "test", "remediation", "confidence"],
            "properties": {"title": {"type": "string"}, "severity": {"type": "string", "enum": SEVERITIES}, "file": {"type": "string"},
                           "line": {"type": ["integer", "null"]}, **{k: {"type": "string"} for k in ("quote", "observed", "expected", "reproduction", "test", "remediation")},
                           "confidence": {"type": "string", "enum": list(CONFIDENCE)}}}},
        "summary": {"type": "string"}}}
CROSS_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["verdicts", "findings"],
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "verdict", "reason"],
        "properties": {"id": {"type": "string"}, "verdict": {"type": "string", "enum": ["confirmed", "disputed", "unclear"]}, "reason": {"type": "string"}}}},
        "findings": SCHEMA["properties"]["findings"]}}

WHO = ("reviewer", "role", "provider_id", "model", "served", "simulated", "cross")
_WORD = re.compile(r"[a-z0-9_]{3,}")
_COMMON = {"the", "and", "for", "not", "with", "from", "that", "this", "are", "can", "may", "has", "have", "missing", "possible", "potential", "issue", "problem", "bug", "error",
           "code", "function", "method", "value", "values", "when", "without", "should", "instead", "used", "use", "using"}


# -- reading an answer -------------------------------------------------------------------------------------------------
def _objects(text: str) -> list[Any]:
    """All complete objects at the beginning of a list that was cut off: a long answer that hit its limit still counts."""
    out, dec, i = [], json.JSONDecoder(), 0
    while (i := text.find("{", i)) >= 0:
        try:
            obj, i = dec.raw_decode(text, i)
        except ValueError:
            break
        out.append(obj)
        i = next((j for j in range(i, len(text)) if text[j] not in " \r\n\t,"), len(text))
        if i >= len(text) or text[i] != "{":
            break
    return out


def read(text: str) -> dict[str, Any] | None:
    """``{"findings": […], "verdicts": […], "cut": bool}``, or None if there is nothing in it that can be read."""
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S) or [text]
    for b in [*blocks, text]:
        try:
            data = json.loads(b.strip())
        except (json.JSONDecodeError, ValueError, RecursionError):
            continue
        items = data.get("findings") if isinstance(data, dict) else data if isinstance(data, list) else None
        verdicts = data.get("verdicts") if isinstance(data, dict) else None
        if isinstance(items, list) or isinstance(verdicts, list):
            return {"findings": _clean(items or []), "verdicts": _verdicts(verdicts), "cut": False}
    out: dict[str, Any] = {}
    for key in ("findings", "verdicts"):
        if m := re.search(rf'"{key}"\s*:\s*\[', text):
            out[key] = _objects(text[m.end():])
    if out:
        return {"findings": _clean(out.get("findings", [])), "verdicts": _verdicts(out.get("verdicts")), "cut": True}
    return None


def _clean(items: list[Any]) -> list[dict[str, Any]]:
    out = []
    for f in items[:200]:
        if not isinstance(f, dict):
            continue
        sev, conf = str(f.get("severity", "info")).lower(), str(f.get("confidence", "")).lower()
        out.append({
            "title": str(f.get("title", ""))[:300],
            "severity": sev if sev in SEVERITIES else "info",
            "file": str(f.get("file", "") or "")[:300],
            "line": f.get("line") if isinstance(f.get("line"), int) and not isinstance(f.get("line"), bool) else None,
            **{k: str(f.get(k) or "")[:n] for k, n in TEXTS.items()},
            "confidence": conf if conf in CONFIDENCE else "",
            "verdict": str(f.get("verdict", ""))[:40],
        })
    return out


def whole(f: dict[str, Any]) -> dict[str, Any]:
    """A stored finding with all fields; older versions knew fewer."""
    return {**dict.fromkeys(("title", "file", "confidence", "verdict", *TEXTS), ""), "severity": "info", "line": None, **f}


def letter(n: int) -> str:
    """A, B, … Z, AA: the name of a reviewer for the others, who must not know which model it is."""
    return (letter(n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def _verdicts(items: Any) -> list[dict[str, str]]:
    out = []
    for v in items if isinstance(items, list) else []:
        if isinstance(v, dict) and (word := verdict(str(v.get("verdict", "")))):
            out.append({"id": str(v.get("id", "")).strip().upper()[:12], "verdict": word, "reason": str(v.get("reason") or "")[:2000]})
    return out[:400]


def verdict(word: str) -> str:
    w = word.strip().lower()
    return "confirmed" if w.startswith(("confirm", "support", "agree")) else "disputed" if w.startswith(("disput", "reject", "refut", "disagree")) else "unclear" if w else ""


# -- what the application can check ----------------------------------------------------------------------------------------
def _flat(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _quotes(f: dict[str, Any]) -> list[str]:
    """What the finding quotes: its own field, and only if that is empty, pieces of code in its evidence. A real line there says nothing about an
    invented one in the field."""
    out = [f.get("quote", "")]
    if not out[0].strip():
        out += re.findall(r"```\w*\n(.*?)```", f.get("evidence", ""), re.S) + re.findall(r"`([^`\n]{6,})`", f.get("evidence", "")) + f.get("evidence", "").split("\n")
    lines = ["\n".join(re.sub(r"^\s*(?:\d+\s*[|:]\s?|[+-](?![+-]))", "", ln) for ln in q.strip().split("\n")) for q in out]
    return [q for q in dict.fromkeys(lines) if len(_flat(q)) >= 8][:12]


class Material:
    """The files that were reviewed, prepared to look for quotations in them, blanks aside."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self._flat: dict[str, tuple[str, list[int]]] = {}

    def line_of(self, path: str, quote: str, near: int | None) -> int:
        """The line at which a quotation begins; of several places the one next to ``near``. 0: it does not stand there."""
        if path not in self._flat:
            parts, ends, n = [], [], 0
            for line in self.files[path].split("\n"):
                parts.append(_flat(line))
                n += len(parts[-1])
                ends.append(n)
            self._flat[path] = "".join(parts), ends
        flat, ends = self._flat[path]
        want, best, i = _flat(quote), 0, -1
        for _ in range(200):
            i = flat.find(want, i + 1)
            if i < 0:
                break
            line = bisect.bisect_right(ends, i) + 1
            if not best or abs(line - (near or 0)) < abs(best - (near or 0)):
                best = line
        return best

    def look_up(self, f: dict[str, Any]) -> dict[str, Any]:
        """Does what the finding quotes stand in the files that were reviewed, and where?

        ``found``: yes, with file and line. ``elsewhere``: in another file than the one it names. ``not_found``: nowhere.
        ``before``: what it quotes stands only in the version before the change, and ``line`` is the line there.
        ``no_quote``: it quotes nothing, or too little to look it up. ``no_files``: what was reviewed did not consist of files, so nothing can be looked up."""
        if not self.files:
            return {"state": "no_files"}
        name = f["file"].split(":")[0].removeprefix("./").lstrip("/")
        named = [p for p in self.files if name and ((b := p.removesuffix(BEFORE)) == name or b.endswith("/" + name) or name.endswith("/" + b))]
        named.sort(key=lambda p: p.endswith(BEFORE))
        if not named and PASTED in self.files:  # pasted code has no name, so any name that a model gives it is fine
            named = [PASTED]
        strange = {"unknown_file": True} if name and not named else {}
        quotes = _quotes(f)
        for q in quotes:
            for p in [*named, *(p for p in self.files if p not in named)]:
                if line := self.line_of(p, q, f["line"] if p in named else None):
                    return {"state": "found" if p in named or not name else "elsewhere", "file": p.removesuffix(BEFORE), "line": line,
                            **({"before": True} if p.endswith(BEFORE) else {})}
        return {"state": "not_found" if quotes else "no_quote", **strange}


# -- joining -----------------------------------------------------------------------------------------------------------------
def _base(path: str) -> str:
    return path.split(":")[0].split("/")[-1]


def _words(title: str) -> set[str]:
    return {re.sub(r"(?:ing|ed|es|s)$", "", w) for w in _WORD.findall(title.lower())} - _COMMON


def _about(f: dict[str, Any]) -> set[str]:
    """The words in which a finding describes what is wrong, without those that stand in the code: these are the same for every defect of a line."""
    text = " ".join(str(f.get(k) or "") for k in ("title", "observed", "expected", "remediation"))
    return _words(text) - _words(f"{f.get('quote') or ''} {f.get('evidence') or ''}")


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Do two findings speak of the same thing? The same place or the same quotation, and in similar words: one line can have two defects.

    In doubt no. The same defect twice in the list costs a look; two defects under one title would hide the second one, and look like agreement."""
    if a["file"] and b["file"] and _base(a["file"]) != _base(b["file"]):
        return False
    ta, tb = (set(_WORD.findall(x["title"].lower())) for x in (a, b))
    alike = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    wa, wb = _words(a["title"]), _words(b["title"])
    shared = len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0
    ea, eb = (_flat(x.get("quote") or x["evidence"]) for x in (a, b))
    if len(ea) >= 12 and len(eb) >= 12 and (ea in eb or eb in ea):
        da, db = _about(a), _about(b)
        both = len(da & db)
        return alike >= 0.5 or shared >= 0.5 or (both >= 2 and both / min(len(da), len(db)) >= 0.25)
    if a["line"] and b["line"]:
        return abs(a["line"] - b["line"]) <= 3 and (alike >= 0.6 or shared >= 0.5)
    return alike >= 0.6


def consolidate(reports: list[dict[str, Any]], material: Material) -> list[dict[str, Any]]:
    """Findings of all reviewers with duplicates joined.

    ``reports``: one for each finished step: letter, cross (a second look?), reviewer, role, provider_id, model, simulated, findings, verdicts.
    A finding joins the first one that it equals, so the result does not depend on anything but the order of the reviewers."""
    out: list[dict[str, Any]] = []
    by_ref: dict[str, dict[str, Any]] = {}
    for r in reports:
        who = {k: r.get(k) for k in WHO}
        for n, f in enumerate(r["findings"], 1):
            if not (f["title"] or f["observed"] or f["evidence"]).strip():
                continue
            seen = material.look_up(f)
            place = {**f, "file": seen.get("file") or f["file"], "line": seen.get("line") or f["line"]}
            home = next((c for c in out if same(c, place)), None)
            says = verdict(f["verdict"])
            if home is None:
                home = {**place, "check": seen, "members": [], "verdicts": []}
                out.append(home)
            elif r["cross"] and not all(m["cross"] for m in home["members"]):
                # The finding once more, after it was shown to this reviewer: no independent report, and without a word on it no judgement either.
                home["verdicts"].append({**who, "verdict": says or "repeated", "reason": f["observed"] or f["evidence"]})
                continue
            ref = f"{r['letter']}{n}" if not r["cross"] else ""
            if ref:
                by_ref[ref] = home
            home["members"].append({**who, "ref": ref, "title": f["title"], "severity": f["severity"], "confidence": f["confidence"], "line": place["line"], "check": seen["state"],
                                    "says": {k: f[k] for k in TEXTS if f[k] and home[k] and f[k] != home[k]}})  # where it differs from what is shown above
            if SEVERITIES.index(f["severity"]) < SEVERITIES.index(home["severity"]):
                home["severity"] = f["severity"]
            if home["check"]["state"] != "found" and seen["state"] == "found":
                home.update(check=seen, file=place["file"], line=place["line"], quote=f["quote"] or home["quote"])
            for k in TEXTS:  # what one reviewer left out, another may have said
                home[k] = home[k] or f[k]
    for r in reports:
        for v in r["verdicts"]:
            if home := by_ref.get(v["id"]):
                home["verdicts"] = [x for x in home["verdicts"] if (x["reviewer"], x["verdict"]) != (r["reviewer"], "repeated")]
                home["verdicts"].append({**{k: r.get(k) for k in WHO}, "verdict": v["verdict"], "reason": v["reason"]})
    for c in out:
        _judge(c)
    order = {"found": 0, "no_files": 0, "elsewhere": 1, "no_quote": 2, "not_found": 3}
    out.sort(key=lambda c: (SEVERITIES.index(c["severity"]), order[c["check"]["state"]], -c["models"], c["file"], c["line"] or 0))
    return out


def _model(x: dict[str, Any]) -> tuple[str, str]:
    """The model that answered, as far as its provider has said so. Two names can lead to one model."""
    return str(x["provider_id"]), str(x.get("served") or x["model"] or "")


def _judge(c: dict[str, Any]) -> None:
    """What is known about a joined finding beside its text."""
    models = {_model(m) for m in c["members"]}
    c["models"] = len(models)
    c["simulated"] = all(m["simulated"] for m in c["members"])
    # A verdict of a model that reported the finding itself says nothing new.
    for v in c["verdicts"]:
        v["own"] = _model(v) in models
    said = {k: [v for v in c["verdicts"] if v["verdict"] == k and not v["own"]] for k in ("confirmed", "disputed")}
    differ = []
    sev = sorted({SEVERITIES.index(m["severity"]) for m in c["members"]})
    if sev[-1] - sev[0] >= 2:
        differ.append(f"the severity: from {SEVERITIES[sev[0]]} to {SEVERITIES[sev[-1]]}")
    if said["disputed"]:
        differ.append("whether it is a defect at all")
    c["disagreement"] = differ
    c["confirmed_by"], c["disputed_by"] = len({_model(v) for v in said["confirmed"]}), len({_model(v) for v in said["disputed"]})


def independence(reviewers: list[dict[str, Any]]) -> dict[str, Any]:
    """How different the reviewers are. ``reviewers``: provider_id, model, simulated, account (what two entries can share)."""
    models = {_model(r) for r in reviewers}
    at: dict[str, set[str]] = {}  # each model without the name of its maker, and the providers it is asked at
    for r in reviewers:
        name, _, tag = _model(r)[1].split("/")[-1].lower().partition(":")
        size = re.search(r"\d+(?:\.\d+)?[bm]\b", tag)  # ":70b" is another model than ":8b", ":q4" or ":free" is not
        at.setdefault(f"{name}:{size[0]}" if size else name, set()).add(str(r["provider_id"]))
    warn = []
    sim = [r for r in reviewers if r["simulated"]]
    if sim:
        warn.append(("All reviewers are" if len(sim) == len(reviewers) else f"{len(sim)} of {len(reviewers)} reviewers are") + " simulated: their answers are invented by the application, no model reads anything")
    if len(reviewers) > 1 and len(models) == 1:
        warn.append("All reviewers are the same model. It makes the same mistakes each time, so their agreement says little")
    elif len(models) < len(reviewers):
        warn.append(f"{len(reviewers)} reviewers, but only {len(models)} different models")
    elif any(len(x) > 1 for x in at.values()) and len(sim) < len(reviewers):
        warn.append("Some reviewers have the same model under different providers. They are not independent of each other")
    if len(models) > 1 and len({r["provider_id"] for r in reviewers}) == 1 and not sim:
        warn.append("All models come from one provider: if it fails, no reviewer is left")
    return {"reviewers": len(reviewers), "models": len(models), "simulated": len(sim), "warnings": warn}


# -- comparing with an earlier review -----------------------------------------------------------------------------------------
def compare(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> dict[str, Any]:
    """Which findings of an earlier review come again. One that does not come again is not proved to be corrected."""
    left = list(old)
    out: dict[str, Any] = {"again": {}, "new": [], "not_again": []}
    for f in new:
        # Lines move between two versions, so the place counts only as far as the file.
        hit = next((o for o in left if same({**o, "line": None}, {**f, "line": None})), None)
        if hit is None:
            out["new"].append(f["id"])
        else:
            left.remove(hit)
            out["again"][f["id"]] = {k: hit.get(k) for k in ("number", "status", "note")}
    out["not_again"] = [{k: o.get(k) for k in ("number", "title", "severity", "file", "status")} for o in left]
    return out


# -- report ------------------------------------------------------------------------------------------------------------------
CHECK_WORDS = {"found": "the quoted text stands there", "elsewhere": "the quoted text stands in another file than the reviewer said", "no_quote": "the reviewer quoted nothing that can be looked up",
               "not_found": "**the quoted text does not stand in the reviewed files**", "no_files": "not possible, the reviewed text did not come from files"}


def _who(x: dict[str, Any]) -> str:
    served = f", answered by {x['served']}" if x.get("served") else ""
    return f"{x['reviewer']} ({x['provider_id']}/{x['model'] or 'default'}{served}{', simulated' if x['simulated'] else ''})"


def markdown(findings: list[dict[str, Any]]) -> list[str]:
    """The findings as text. Everything that came from a model is written as it is; the report is shown with an escaping viewer."""
    lines: list[str] = []
    for f in findings:
        where = f"{f['file']}:{f['line']}" if f["file"] and f["line"] else (f["file"] or "-")
        lines += [f"### F{f['number']} [{f['severity'].upper()}] {f['title']}", f"- Location: {where}", f"- Evidence checked: {CHECK_WORDS[f['check']['state']]}{', in the version before the change' if f['check'].get('before') else ''}",
                  ("- Found in the second look by: " if all(m["cross"] for m in f["members"]) else "- Reported independently by: ") + ", ".join(_who(m) for m in f["members"])]
        if f["confidence"]:
            lines.append(f"- Confidence, in the words of the model: {f['confidence']}")
        for v in f["verdicts"]:
            lines.append(f"- {v['verdict'].capitalize()} by {_who(v)}{' (the same model as the reporter)' if v['own'] else ''}" + (f": {v['reason']}" if v["reason"] else ""))
        if f["disagreement"]:
            lines.append(f"- The reviewers disagree about {'; '.join(f['disagreement'])}")
        for key, label in (("quote", "Code"), ("observed", "Observed"), ("expected", "Expected"), ("evidence", "Evidence"), ("reproduction", "How to reproduce"),
                           ("test", "Proposed regression test"), ("remediation", "Remediation")):
            if f[key]:
                lines += [f"- {label}:", "", "```", f[key].replace("```", "'''"), "```", ""] if "\n" in f[key] or key == "quote" else [f"- {label}: {f[key]}"]
        for m in f["members"]:
            for key, text in (m.get("says") or {}).items():
                lines += [f"- {key.capitalize()}, in the words of {m['reviewer']}:", "", "```", text.replace("```", "'''"), "```", ""]
        if f.get("status", "open") != "open":
            lines.append(f"- Decision: **{f['status']}**" + (f" ({f['note']})" if f.get("note") else ""))
        lines.append("")
    return lines
