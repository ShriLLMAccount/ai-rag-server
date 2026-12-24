"""The points of a task as records that outlive every request to a model.

They are found by ordinary code: every sentence and every list entry of the task becomes a row, so none can disappear. A model
may point at rows (which step is for which), but it neither writes nor deletes one. The task as it was given stays the authority;
a person can correct, add or waive a point, and the original words stay next to it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..core.redaction import redact
from ..db import Database, dumps, new_id, now
from . import spec as specs

TYPES = {
    "functional": "behaviour",
    "compatibility": "what has to stay as it is",
    "performance": "speed or memory",
    "testing": "tests",
    "docs": "documentation",
    "restriction": "restriction",
    "excluded": "not part of this task",
    "context": "explanation, not a requirement",
}
PRIORITIES = ("must", "optional")
DECISIONS = ("", "confirmed", "waived", "not_applicable")
TESTABLE = ("functional", "compatibility", "performance")  # a test of its own can show them
SOURCES = {
    "request": "the task",
    "spec": "the specification",
    "criteria": "the acceptance criteria",
    "restriction": "the restrictions",
    "user": "added by you",
    "model": "suggested by a model",
}
MAX_ROWS = 300
MAX_TEXT = 4000

_CODE = re.compile(r"``[^`]+``|`[^`\n]+`|\"[^\"\n]{1,200}\"|“[^”\n]{1,200}”")
_ENDS = re.compile(r"[.!?][\"')\]”*_]{0,3}\s+(?=[\"'(\[“*_`]{0,3}[A-ZÄÖÜ0-9`])")
_SHORT = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|cf|approx|no|nr|fig|incl|resp|z\.B|d\.h|bzw|ca)|\b[A-Z])\.$", re.I)
_IMPERATIVE = re.compile(
    r"^(?:(?:please|then|also|additionally|finally|first|next|now|and|instead|so),?\s+)*(?:do not|don['’]t|never|only|add|adapt|adjust|allow|apply|avoid|bring|build"
    r"|cache|calculate|change|check|clean|compute|convert|correct|cover|create|define|delete|deprecate|describe|detect|disable|display|document|drop|emit|enable|ensure"
    r"|expose|extend|extract|fall back|find|fix|format|generate|give|handle|hide|ignore|implement|improve|include|introduce|join|keep|leave|let|limit|load|log|make|merge"
    r"|migrate|move|normali[sz]e|optimi[sz]e|parse|prevent|print|process|provide|put|raise|read|record|refactor|refuse|reject|remove|rename|replace|report|require|reset|restore|return"
    r"|retry|round|run|save|send|separate|set|show|simplify|skip|sort|speed|split|stop|store|strip|support|switch|take|teach|treat|trim|turn|unify|update|use|validate|warn|wrap|write"
    r"|füge|ändere|korrigiere|schreibe|erstelle|lass|entferne|nutze|verwende|benutze|ergänze|sorge|prüfe)\b",
    re.I,
)
_MODAL = re.compile(
    r"\b(?:must|shall|should|has to|have to|needs? to|need|required?|may not|cannot|can not|may only|is to|are to|expected to|supposed to|want|wants|ought to"
    r"|muss|müssen|sollen?|darf|dürfen|sollte)\b",
    re.I,
)
# What a report of a mistake sounds like. The second pattern is only read this way in the report of a mistake: "Cancelled orders do not
# count" describes what is wanted, unless something is wrong at the moment.
_SYMPTOM = re.compile(
    r"\b(?:(?:is|are|goes|shows?|prints?|writes?|has|have|with|throws away the) (?:the )?(?:\w+ )?(?:wrong(?:ly)?|incorrect|broken|negative)|wrong(?:ly)? (?:totals?|results?|values?|numbers?)|crash(?:es|ed)?|fails|at the moment|currently|right now|so far|until now"
    r"|still (?:gave|got|had|was|were|did|came|went|showed|printed|said)|complain\w*|noticed|reported|has no tests|is red|no longer (?:match|work)\w*|nonsense|does not exist yet|by mistake|two errors|derzeit|im moment)\b",
    re.I,
)
_MISTAKE = re.compile(
    r"\b(?:wrong(?:ly)?|bug|broken|instead of|for no reason|too (?:fast|slow|long|short|low|high|many|few|early|late)|does(?:n['’]t| not)|do(?:n['’]t| not)|did(?:n['’]t| not)|never (?:appear|work|run|end)"
    r"|leaves out|lets\b|refuses\b.*\baccepts|accepts\b.*\brefuses|falsch)\b",
    re.I,
)
_IF = re.compile(r"(?:if|without|in case|unless|whenever|as long as)\b", re.I)
_TALK = re.compile(
    r"^(?:we (?:have|are|use|had)|i (?:have|am|think|found)|there (?:was|were)|see (?:the|also)|users?\b|customers?\b|background|context|thanks|thank you|note that|for (?:context|information)"
    r"|the (?:project|repository|module|package|program|code|file|application|app|library|service) (?:is|has|contains|consists|already)\b|this (?:is|project|repository)\b|find out why)",
    re.I,
)
_THING = r"(?:program|code|tests?|files?|source|implementation|signature|interface|api|dependenc\w+|packages?|librar\w+|modules?|configuration|text around|[`'][^`']+\.[a-z]{1,5}[`'])"
_RESTRICTION = re.compile(
    rf"^(?:please\s+)?(?:(?:do not|don['’]t|never|must not|avoid)\b[^.]{{0,80}}?\b(?:chang|modif|touch|edit|alter|renam|remov|delet|add|install|us(?:e|ing)\b|import|introduc)\w*|leave\b|only (?:change|touch|edit|modify)|no (?:new|other|additional|external|third[- ]party)\b)"
    rf"|\bmust not (?:be )?(?:chang|modif|touch|edit|install)\w*\b[^.]{{0,60}}\b{_THING}|\bwithout (?:changing|modifying|touching|adding|new)\b|\bstandard library\b"
    rf"|\b{_THING}(?: itself)? (?:must|may|should) not (?:be )?(?:chang|modif|touch|edit)\w*|\bnothing else (?:changes|may change|is changed)\b",
    re.I,
)
_COMPATIBLE = re.compile(
    r"\bkeeps? (?:\w+ ){0,2}working|\bexisting (?:calls?|callers?|behaviou?r|files?|users?|code|tests?|data|clients?|settings?)\b|\bbackwards?[- ]compatib|\bcompatib|\bas before\b|\bunchanged\b"
    r"|\bstays? (?:the same|exactly|as)\b|\b(?:behaves?|works?) (?:differently|the same|exactly)\b|\bmust still\b|\bstill (?:means?|works?|returns?|reads?|raises?|accepts?|be read|gives?)\b|\bregression",
    re.I,
)
_TESTING = re.compile(
    r"\b(?:write|add|include|extend|provide|create|update|cover)\b[^.]{0,60}\b(?:unit |regression |new )*tests?\b|\btests? (?:must|should|for)\b|^cover\b|\btest suite\b", re.I
)
_DOCS = re.compile(r"\b(?:readme|change ?log|docstrings?|documentation|document(?:ed|s)?|release notes?|manual|dokumentation)\b|\bdocs/|\.(?:md|rst)\b", re.I)
_FAST = re.compile(r"\bO\([^)]*\)|\blinear time\b|\b(?:be|run|get|made?) (?:\w+ )?faster\b|\bperforman|\b\d+ ?(?:ms|milliseconds?)\b|\bmemory\b|\befficient|\bquadratic", re.I)
_OPTIONAL = re.compile(r"\bnice[- ]to[- ]have\b|\bif possible\b|\bideally\b|\bwould be nice\b|\bbonus\b|\bcould also\b|^optional(?:ly)?\b|\(optional\)", re.I)
_OUT = re.compile(r"out of scope|non-?goals?|not (?:part|in scope)|nicht-ziele?|nicht im umfang|abgrenzung", re.I)
_VAGUE = re.compile(
    r"\b(?:appropriate(?:ly)?|reasonabl[ey]|suitabl[ey]|sensibl[ey]|user[- ]friendly|as needed|if necessary|somehow|TBD|to be (?:decided|defined|agreed)|nicer|good enough|robust|modern|clean(?:er)?\b(?= (?:code|design)))\b",
    re.I,
)
_ELSEWHERE = re.compile(
    r"\b(?:agreed|discussed|decided|mentioned|described|specified|announced) (?:in|on|at|with|by|last|yesterday|earlier)\b(?! (?:readme|docs|`))|\bas (?:discussed|agreed)\b|\bthe new format\b|\bsee (?:the )?(?:ticket|issue|mail|e-mail|meeting)\b",
    re.I,
)
_FENCE = re.compile(r"^\s{0,3}(```+|~~~+)")
_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(?=\S)")


@dataclass
class Found:
    text: str
    quote: str
    source: str
    pos: int
    type: str
    priority: str = "must"
    question: str = ""
    section: str = ""


def sentences(text: str) -> list[tuple[int, str]]:
    """Sentences of one paragraph with their positions. A full stop inside code or quotation marks ends none."""
    masked = _CODE.sub(lambda m: m[0][0] + "x" * (len(m[0]) - 2) + m[0][-1], text)
    out, start = [], 0
    for m in _ENDS.finditer(masked):
        if _SHORT.search(masked[max(start, m.start() - 12) : m.start() + 1]):  # only the last word counts
            continue
        out.append((start, text[start : m.end()]))
        start = m.end()
    out.append((start, text[start:]))
    return [(a + len(s) - len(s.lstrip()), s.strip()) for a, s in out if re.search(r"\w", s)]


def pieces(text: str) -> list[tuple[int, str, str]]:
    """``(position, words, introduction)`` for each sentence and each list entry. A code block or table belongs to what stands
    before it. ``introduction``: the sentence with a colon above a list, without which an entry says too little."""
    out: list[tuple[int, str, str]] = []
    lines = text.splitlines(keepends=True)
    at, i, intro = 0, 0, ""
    while i < len(lines):
        ln, begin = lines[i], at
        if not ln.strip():
            at, i = at + len(ln), i + 1
            continue
        if f := _FENCE.match(ln):  # up to its end, as part of the piece before it
            j = i + 1
            while j < len(lines) and not (lines[j].strip().startswith(f.group(1)[0] * 3) and not lines[j].strip(" \t\r\n`~")):
                j += 1
            block = "".join(lines[i : j + 1])
            _attach(out, text, begin, block, intro)
            at, i = at + len(block), i + len(lines[i : j + 1])
            continue
        if ln.lstrip()[0] in "|{[<" or ln.startswith("    ") and not _ITEM.match(ln):  # a table, or data and code without marks
            j = i + 1
            while j < len(lines) and lines[j].strip() and (ln.lstrip()[0] != "|" or lines[j].lstrip().startswith("|")):
                j += 1
            block = "".join(lines[i:j])
            _attach(out, text, begin, block, intro)
            at, i = at + len(block), j
            continue
        if m := _ITEM.match(ln):
            depth, j = len(m.group(1).expandtabs(4)), i + 1
            while j < len(lines) and lines[j].strip():
                n = _ITEM.match(lines[j])
                if n and len(n.group(1).expandtabs(4)) <= depth or not n and lines[j][:1] not in " \t":
                    break
                j += 1
            block = "".join(lines[i:j])
            words = block[m.end() :].rstrip()
            out.append((begin + m.end(), words, intro))
            at, i = at + len(block), j
            continue
        j = i
        while j < len(lines) and lines[j].strip() and not (j > i and (_ITEM.match(lines[j]) or _FENCE.match(lines[j]) or lines[j].lstrip().startswith("|"))):
            j += 1
        block = "".join(lines[i:j])
        found = sentences(block)
        intro = ""
        ends_list = j < len(lines) and next((bool(_ITEM.match(x)) for x in lines[j:] if x.strip()), False)
        if found and ends_list and found[-1][1].endswith(":"):
            intro = found.pop()[1]  # it says nothing without its list, and every entry repeats it
        out += [(begin + a, s, "") for a, s in found]
        at, i = at + len(block), j
    return out


def _attach(out: list[tuple[int, str, str]], text: str, begin: int, block: str, intro: str) -> None:
    if out:
        a, _, i = out[-1]
        out[-1] = (a, text[a : begin + len(block)].rstrip(), i)
    else:
        out.append((begin + len(block) - len(block.lstrip()), block.strip(), intro))


def classify(text: str, kind: str) -> tuple[str, str]:
    """Type and priority of one sentence. When in doubt it is a requirement: an explanation too much is seen and can be corrected."""
    s = " ".join(re.sub(r"^[*_\s]+", "", text).split())
    plain = _CODE.sub("x", s)
    wanted = _IMPERATIVE.search(s) or _MODAL.search(plain)
    priority = "optional" if _OPTIONAL.search(s) else "must"
    if _RESTRICTION.search(s):
        return "restriction", priority
    if not wanted and (_TALK.search(s) or _SYMPTOM.search(plain) or kind == "bugfix" and _MISTAKE.search(plain) and not _IF.match(s)):
        return "context", priority
    if _TALK.search(s) and not _MODAL.search(plain):
        return "context", priority
    if kind == "tests" or _TESTING.search(s):
        return "testing", priority
    if kind == "docs" or _DOCS.search(s) and not re.search(r"\b(?:returns?|raises?|function|method)\b", s):
        return "docs", priority
    if _COMPATIBLE.search(s):
        return "compatibility", priority
    if _FAST.search(s):
        return "performance", priority
    return "functional", priority


def doubt(text: str) -> str:
    """What a reader could not decide from this sentence alone. A hint for the person, never a reason to stop."""
    if m := _ELSEWHERE.search(text):
        return f"“{' '.join(m[0].split())}” points to something that is not part of the task."
    if m := _VAGUE.search(_CODE.sub("", text)):
        return f"“{m[0]}” does not say exactly what is expected."
    return ""


def extract(request: str, spec: str, criteria: list[str], restrictions: list[str], kind: str) -> list[Found]:
    out: list[Found] = []
    seen: set[str] = set()

    def add(words: str, source: str, pos: int, type_: str, priority: str = "must", *, intro: str = "", section: str = "") -> None:
        text = " ".join(words.split()) if "\n```" not in words and "|" not in words else words.strip()
        plain = re.sub(r"\W+", " ", text).strip().lower()
        if not plain or plain in seen:
            return
        seen.add(plain)
        if intro and type_ not in ("context",):
            text = f"{' '.join(intro.split())} {text}"
        out.append(Found(text[:MAX_TEXT], words[:MAX_TEXT], source, pos, type_, priority, doubt(words) if type_ != "context" else "", section))

    for pos, words, intro in pieces(request):
        type_, priority = classify(f"{intro} {words}" if intro else words, kind)
        add(words, "request", pos, type_, priority, intro=intro)
    if spec:
        _from_spec(spec, kind, add)
    for text in criteria:
        type_, priority = classify(text, kind)
        add(text, "criteria", -1, "functional" if type_ in ("context", "restriction") and kind not in ("docs", "tests") else type_, priority)
    for text in restrictions:
        add(text, "restriction", -1, "restriction")
    if out and not any(f.type not in ("context", "excluded") for f in out):  # "The test suite is red." is all that is said
        for f in out:
            if f.type == "context":
                f.type = {"docs": "docs", "tests": "testing"}.get(kind, "functional")
                f.question = doubt(f.text)
    return out


def _from_spec(spec: str, kind: str, add: Any) -> None:
    lines = spec.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    n = 0
    for s in specs.parse(spec).sections:
        title = f"{s.trail} > {s.title}".strip(" >")
        first = s.start if s.title else s.start - 1  # without the line of the heading
        begin, end = starts[min(first, len(lines))], starts[min(s.end, len(lines))]
        body = spec[begin:end]
        if s.title and (under := re.match(r"[=-]{3,}\s*\n", body)):
            begin, body = begin + under.end(), body[under.end() :]
        out = bool(_OUT.search(title))
        found = pieces(body)
        if n + len(found) > MAX_ROWS:
            if found:
                add(f"Everything that the section “{s.title or 'introduction'}” asks for ({len(found)} points)", "spec", begin, "functional", section=title)
                n += 1
            continue
        for pos, words, intro in found:
            type_, priority = classify(f"{intro} {words}" if intro else words, kind)
            if out:
                type_ = "excluded"
            elif specs.is_restriction(s.title) and type_ == "functional":
                type_ = "restriction"
            elif specs.is_criteria(s.title) and type_ == "context":
                type_ = "functional"
            n += 1
            add(words, "spec", begin + pos, type_, priority, intro=intro, section=title)


def annotate(text: str, rows: list[dict[str, Any]], source: str) -> str:
    """The task with the key of each requirement in front of its words, so that a model can refer to them without a second list."""
    marks = sorted(
        ((r["pos"], r["key"]) for r in rows if r["source"] == source and r["pos"] >= 0 and r["type"] not in ("context", "excluded") and r["decision"] not in ("waived", "not_applicable")),
        reverse=True,
    )
    for pos, key in marks:
        if pos <= len(text):
            text = f"{text[:pos]}[{key}] {text[pos:]}"
    return text


class Requirements:
    """The rows of a run. Only a person changes them; every change is an event of the run."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, run: dict[str, Any], criteria: list[str], restrictions: list[str]) -> int:
        rows = extract(run["request_text"], run["spec_text"], criteria, restrictions, run["kind"])
        t = now()
        with self.db.tx() as c:
            for i, f in enumerate(rows, 1):
                c.execute(
                    "INSERT INTO agent_requirements(id, run_id, seq, key, text, quote, source, pos, section, type, priority, question, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (new_id("rq_"), run["id"], i, f"R{i}", redact(f.text)[0], redact(f.quote)[0], f.source, f.pos, f.section[:300], f.type, f.priority, f.question, t, t),
                )
        return len(rows)

    def rows(self, run_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT * FROM agent_requirements WHERE run_id=? ORDER BY seq", (run_id,))]

    def active(self, run_id: str) -> list[dict[str, Any]]:
        """What a change has to respect: no explanations, nothing that a person has waived."""
        return [r for r in self.rows(run_id) if r["type"] not in ("context", "excluded") and r["decision"] not in ("waived", "not_applicable")]

    def add(self, run_id: str, text: str, *, type_: str = "functional", priority: str = "must", source: str = "user", question: str = "") -> dict[str, Any]:
        t = now()
        with self.db.tx() as c:
            n = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM agent_requirements WHERE run_id=?", (run_id,)).fetchone()[0]
            c.execute(
                "INSERT INTO agent_requirements(id, run_id, seq, key, text, source, type, priority, question, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (new_id("rq_"), run_id, n, f"R{n}", redact(text.strip())[0][:MAX_TEXT], source, type_, priority, question, t, t),
            )
        return self.get(run_id, f"R{n}")

    def get(self, run_id: str, key: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM agent_requirements WHERE run_id=? AND key=?", (run_id, key))
        if r is None:
            raise KeyError(key)
        return dict(r)

    def change(self, run_id: str, key: str, *, user_id: str, content: str = "", **new: Any) -> dict[str, Any]:
        """``text``, ``type``, ``priority``, ``answer``, ``decision`` with ``decision_note``. A new text or answer makes evidence
        for the old one worthless; a confirmation holds only for ``content``."""
        old = self.get(run_id, key)
        row = {k: old[k] for k in ("text", "type", "priority", "answer", "decision", "decision_note", "decision_content", "decided_by", "decided_at", "rev")}
        for k in ("text", "type", "priority", "answer"):
            if new.get(k) is not None:
                row[k] = redact(str(new[k]).strip())[0][:MAX_TEXT]
        if row["text"] != old["text"] or row["answer"] != old["answer"] or row["type"] != old["type"]:
            row["rev"] = old["rev"] + 1
            row.update(decision="", decision_note="", decision_content="", decided_by=None, decided_at=None)
        if new.get("decision") is not None:
            row.update(
                decision=new["decision"],
                decision_note=redact(str(new.get("decision_note") or "").strip())[0][:1000],
                decision_content=content if new["decision"] == "confirmed" else "",
                decided_by=user_id if new["decision"] else None,
                decided_at=now() if new["decision"] else None,
            )
        sql = f"UPDATE agent_requirements SET {', '.join(f'{k}=?' for k in row)}, updated_at=? WHERE run_id=? AND key=?"  # noqa: S608 - fixed names
        self.db.execute(sql, (*row.values(), now(), run_id, key))
        return self.get(run_id, key)

    def digest_part(self, run_id: str) -> str:
        """What a person sees of the requirements when approving a plan."""
        return dumps([[r["key"], r["rev"], r["type"], r["priority"], r["decision"]] for r in self.rows(run_id)])
