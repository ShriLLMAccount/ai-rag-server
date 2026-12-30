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
_ENDS = re.compile(r"[.!?][\"')\]”*_]{0,3}\s+|[。！？]\s*")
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
    r"\b(?:must|shall|should|has to|have to|needs? to|need|required?|may not|cannot|can not|may only|is to|are to|expected|supposed to|want|wants|ought to|from now on|in future|in the future"
    r"|muss|müssen|sollen?|darf|dürfen|sollte)\b",
    re.I,
)
# A sentence is only an explanation if it says so: it speaks about the present, about who complained, or about the project. A condition
# is taken out before this is looked at: "If the download fails, the old file stays" describes what is wanted.
_NOW = re.compile(
    r"\b(?:at the moment|at present|currently|right now|so far|until now|up to now|still (?:gave|got|had|was|were|did|came|went|showed|printed|said)|by mistake|has no tests|is red"
    r"|no longer (?:match|work)\w*|complain\w*|(?:was|were|has been|have been|i|we|users?|customers?|somebody|someone|colleagues?) (?:\w+ )?(?:noticed|reported)|does not exist yet|two errors|derzeit|im moment)\b",
    re.I,
)
_SYMPTOM = re.compile(
    r"\b(?:(?:is|are|goes|shows?|prints?|writes?|gives?|has|have|with|throws away the) (?:the )?(?:\w+ )?(?:wrong(?:ly)?|incorrect|broken|nonsense)|(?:is|are|goes|shows?|prints?) (?:\w+ )?negative"
    r"|wrong(?:ly)? (?:totals?|results?|values?|numbers?)|crash(?:es|ed)?|fails|nonsense)\b",
    re.I,
)
_MISTAKE = re.compile(  # only read this way in the report of a mistake: "Cancelled orders do not count" describes what is wanted
    r"\b(?:wrong(?:ly)?|bug|broken|instead of|for no reason|too (?:fast|slow|long|short|low|high|many|few|early|late)|does(?:n['’]t| not)|do(?:n['’]t| not)|did(?:n['’]t| not)|never (?:appear|work|run|end)"
    r"|leaves out|lets\b|refuses\b.*\baccepts|accepts\b.*\brefuses|falsch)\b",
    re.I,
)
_IF = re.compile(r"(?:if|without|in case|unless|whenever|as long as)\b", re.I)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|in case|as soon as|as long as|for (?:an?|every|each)|without|wenn|falls)\b[^,;:]*(?:[,;:]|$)", re.I)
_TALK = re.compile(
    r"^(?:we (?:have|are|use|had)|i (?:have|am|think|found)|there (?:was|were)|see (?:the|also)|(?:\w+ )?(?:users?|customers?|colleagues?) (?:\w+ )?(?:complain|report|say|said|told|find|found|want|ask|call|cannot|can['’]t)\w*"
    r"|background|context|thanks|thank you|note that|for (?:context|information)"
    r"|the (?:project|repository|module|package|program|code|application|app|library|service) (?:already|contains|consists of|is an?|is written|is split|has (?:no|a few|several|some|many) (?:tests?|files?|modules?))\b"
    r"|this (?:is|project|repository)\b|find out why)",
    re.I,
)
# What the task lets nobody touch or bring in. It must be about files, code or packages: "Never remove the last administrator" is behaviour.
_GAP = r"(?:(?:the|any|anything|of|in|all|existing|other|public|signatures?|names?|functions?|methods?|class|classes|files?|modules?|wording|text)\s+){0,5}"
_THING = (
    r"(?:(?:program|code|tests?|source(?: files?| code)?|implementation|signatures?|interfaces?|api|configuration|text around)\b|anything (?:else|outside|except|other)\b|other (?:files?|things)\b"
    r"|files?(?=\s*(?:$|[.,;:!]|in\b|under\b|of\b|except\b|outside\b|other\b))|[`'][^`'\n]+[`'])"
)
_CHANGE = r"(?:chang|modif|touch|edit|alter|renam|remov|delet|mov|rewrit|reformat)\w*"
_PACKAGE = r"(?:dependenc(?:y|ies)|packages?|librar(?:y|ies)|frameworks?|third[- ]party\b|standard library|modules?\b(?! of))"
_NOT = r"(?:please\s+)?(?:do not|don['’]t|never|must not|you must not|avoid)"
_ONLY_STANDARD = r"(?:(?:using|with|by using|use)\s+)?only\s+(?:use\s+)?(?:with\s+)?the\s+(?:python\s+)?standard library\b"
_RESTRICTION = re.compile(
    rf"^(?:{_NOT} (?:\w+ly )?{_CHANGE}\s+{_GAP}{_THING}"
    rf"|{_NOT} (?:\w+ly )?(?:add|install|us(?:e|ing)|import|introduc)\w*\s+(?:[\w-]+\s+){{0,4}}?{_PACKAGE}"
    rf"|{_NOT} (?:us(?:e|ing)|import|call)\s+(?:[`'][^`'\n]+[`']|regular expressions|regex\w*|recursion|threads?|global variables?|eval\b)"
    rf"|(?:please\s+)?(?:only (?:change|touch|edit|modify)|(?:change|touch|edit|modify) only)\b"
    rf"|(?:there (?:must|may) be )?no (?:new|other|additional|external|further|third[- ]party) (?:\w+ )?{_PACKAGE}"
    rf"|(?:please\s+)?leave\s+{_GAP}{_THING}[^.]{{0,80}}?\b(?:as (?:it|they) (?:is|are)|alone|unchanged|untouched)"
    rf"|without (?:{_CHANGE}\s+{_GAP}{_THING}|(?:(?:adding|installing|using|introducing|importing)\s+)?(?:[\w-]+\s+){{0,3}}?{_PACKAGE})"
    rf"|{_ONLY_STANDARD}|nothing else (?:changes|may change|is changed)\b)"
    rf"|^(?:the |all |existing |other )*{_THING}(?: itself)? (?:must|may|should) not (?:be )?{_CHANGE}"
    rf"|^(?:the |all |existing |other )*{_THING}(?: itself)? (?:must|has to|have to|should) (?:stay|remain) (?:unchanged|untouched|as (?:it|they) (?:is|are))",
    re.I,
)
# "Add `mean` without new packages" asks for two things: behaviour that a test can show, and something to look up in the change.
_TAILS = (
    re.compile(r"\b(without\s+(?:new|adding|installing|using|introducing|importing|changing|modifying|touching|editing|renaming|removing)\b.*)$", re.I | re.S),
    re.compile(r"\b(?:and|but)\s+((?:please\s+)?(?:do not|don['’]t|never|leave|(?:only (?:change|touch|edit|modify)))\b.*)$", re.I | re.S),
    re.compile(rf"\b({_ONLY_STANDARD}.*)$", re.I | re.S),
)
_COMPATIBLE = re.compile(
    r"\bkeeps? (?:\w+ ){0,2}working|\bexisting (?:calls?|callers?|behaviou?r|code|tests?|clients?|installations?)\b|\bbackwards?[- ]compatib|\bcompatib|\bas before\b|\bunchanged\b"
    r"|\bstays? (?:the same|exactly|as)\b|\b(?:behaves?|works?) (?:differently|the same|exactly)\b|\bmust still\b|\bstill (?:means?|works?|returns?|reads?|raises?|accepts?|be read|gives?)\b|\bregression",
    re.I,
)
_TESTING = re.compile(
    r"\b(?:write|add|include|extend|provide|create|update|cover)\b[^.]{0,60}\b(?:unit |regression |new )*tests?\b|\btests? (?:must|should|for)\b|^cover\b|\btest suite\b", re.I
)
_DOCS = re.compile(
    r"\b(?:readme|change ?log|docstrings?|documentation|release notes?|(?:user|admin\w*|developer) (?:guide|manual|handbook)|dokumentation|handbuch)\b|^(?:please |also )?document\b|\band document\b"
    r"|\b(?:is|are|be) documented\b|\bdocs/|\.(?:md|rst)\b",
    re.I,
)
# A path is read once, from its beginning: tried from every letter of a long run, this took seconds.
_A_DOCUMENT = (
    r"(?:the |our |your )?[`\"“]?(?<![\w./-])(?:readme(?:\.\w{1,8})?|documentation|[\w./-]{1,200}(?:(?<=\.md)|(?<=\.rst))|docs/[\w./-]{1,200})"
    r"[`\"”]?"
)
_DOCS_SAY = re.compile(
    rf"\b(?:according to|per|as (?:described|documented|stated|specified|written|defined) in|laut|gemäß|wie in) {_A_DOCUMENT}"
    rf"|{_A_DOCUMENT} (?:clearly |already )?(?:says?|states?|describes?|requires?|promises?|specif(?:y|ies)|defines?|claims?|sagt|verlangt|beschreibt)\b",
    re.I,
)
_DOCS_TO_SAY = re.compile(r"\b(?:should|must|has to|have to|ought to|needs? to) (?:also |instead )?(?:say|state|describe|mention|document|explain|list)\b", re.I)
_FAST = re.compile(
    r"\bO\([^)]*\)|\blinear time\b|\b(?:be|run|get|made?|make) (?:\S+ )?faster\b|\bperforman|\b\d+ ?(?:ms|milliseconds?)\b|\bmemory (?:use|usage|consumption|footprint)\b|\b(?:less|more|little|constant) memory\b"
    r"|\bin memory\b|\befficient|\bquadratic",
    re.I,
)
_OPTIONAL = re.compile(r"\bnice[- ]to[- ]have\b|\bif possible\b|\bideally\b|\bwould be nice\b|^\W*(?:optional|bonus)\s*[:,(–-]|^\W*optionally\b|\(optional\)", re.I)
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
_ITEM = re.compile(r"^(\s*)(?:[-*+•‣▪◦–]|\(?\d{1,3}[.)]|\(?[A-Za-z]\)|(?:REQ|FR|NFR|AC|US)[- ]?\d{1,4}[:.)]?)\s+(?:\[[ xX]\]\s+)?(?=\S)")
_DATA = re.compile(r"\{|\[(?![^\]\n]{1,40}\]\s+[^\W\d])|<(?!\w{1,10}>[^<\n]*[^\W\d]+ [^\W\d]+)")  # not "[Export] It must …"
_POINTER = re.compile(r"^(?:please )?(?:implement|carry out|do|follow|realise|realize|build) (?:all of |everything in )?(?:the|this) (?:\w+ )?(?:spec\w*|document|plan)\b[^.\n]{0,130}\.?$", re.I)
_VERB = re.compile(r"`[^`\n]+`\s+(?:\w+ ){0,2}?[a-z]{2,}s\b|\b(?:returns?|raises?|rejects?|accepts?|ignores?|writes?|keeps?)\b")
MAX_POINTS = 1000  # of a run, with those that a person adds
MAX_CELLS = 60  # rows of a table that become points of their own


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


def _begins(text: str, at: int) -> bool:
    """Can a sentence begin here? With a capital letter of any script, a number, or a name in code."""
    i = at
    while i < len(text) and i < at + 3 and text[i] in "\"'([“*_`":
        if text[i] == "`":
            return True
        i += 1
    return i < len(text) and (text[i].isupper() or text[i].isdigit() or ord(text[i]) > 0x2E7F)


def sentences(text: str) -> list[tuple[int, str]]:
    """Sentences of one paragraph with their positions. A full stop inside code or quotation marks ends none."""
    masked = _CODE.sub(lambda m: m[0][0] + "x" * (len(m[0]) - 2) + m[0][-1], text)
    out, start = [], 0
    for m in _ENDS.finditer(masked):
        if m[0][0] in ".!?" and (not _begins(masked, m.end()) or _SHORT.search(masked[max(start, m.start() - 12) : m.start() + 1])):  # only the last word counts
            continue
        out.append((start, text[start : m.end()]))
        start = m.end()
    out.append((start, text[start:]))
    return [(a + len(s) - len(s.lstrip()), s.strip()) for a, s in out if re.search(r"\w", s)]


def _clauses(words: str) -> list[tuple[int, str]]:
    """One sentence, or two if a restriction hangs on it that has to be looked up in another way."""
    masked = _CODE.sub(lambda m: m[0][0] + "x" * (len(m[0]) - 2) + m[0][-1], words)
    for rx in _TAILS:
        m = rx.search(masked)
        if m and (head := words[: m.start()].rstrip(" ,;\t\n")) and len(head.split()) > 1 and _RESTRICTION.search(words[m.start(1) :]) and not _RESTRICTION.search(_plain(head)):
            return [(0, head), (m.start(1), words[m.start(1) :])]
    return [(0, words)]


def pieces(text: str) -> list[tuple[int, str, str]]:
    """``(position, words, introduction)`` for each sentence, each list entry on every level and each row of a table that a sentence
    introduces. A code block belongs to what stands before it. ``introduction``: what stands above a list or table with a colon, or
    the entry above a sub-list, without which an entry says too little."""
    out: list[tuple[int, str, str]] = []
    lines = text.splitlines(keepends=True)
    at, i, intro = 0, 0, ""
    above: list[tuple[int, str]] = []  # the entries of the list that this entry belongs to, by their depth

    def sort_of(j: int) -> str:
        """What stands in the next line that is not empty."""
        while j < len(lines) and not lines[j].strip():
            j += 1
        return "" if j == len(lines) else "item" if _ITEM.match(lines[j]) else "table" if lines[j].lstrip().startswith("|") else "text"

    while i < len(lines):
        ln, begin = lines[i], at
        if not ln.strip():
            at, i = at + len(ln), i + 1
            continue
        if f := _FENCE.match(ln):  # up to its end, as part of the piece before it
            j = _fence_end(lines, i, f)
            block = "".join(lines[i:j])
            _attach(out, text, begin, block, intro)
            at, i = at + len(block), j
            continue
        if ln.lstrip().startswith("|"):
            j = i + 1
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            rows = _table(lines[i:j]) if intro and not above else []
            if rows:
                head = f"{intro} {rows[0][1]}" if rows[0][0] < 0 else intro
                out += [(begin + a, words, head) for a, words in rows if a >= 0]
            else:
                _attach(out, text, begin, "".join(lines[i:j]), intro)
            at, i = at + sum(map(len, lines[i:j])), j
            continue
        if m := _ITEM.match(ln):
            depth, j = len(m.group(1).expandtabs(4)), i + 1
            while j < len(lines) and lines[j].strip() and not _ITEM.match(lines[j]):
                if f := _FENCE.match(lines[j].strip()):
                    j = _fence_end(lines, j, f)
                elif lines[j][:1] in " \t" or lines[j][0].islower() or lines[j][0] in "`(":  # also the next line of a sentence without an indent
                    j += 1
                else:
                    break
            block = "".join(lines[i:j])
            words = block[m.end() :].rstrip()
            above = [a for a in above if a[0] < depth]
            over = " ".join([intro, *(w for _, w in above)]).strip()
            nxt = next((k for k in range(j, min(j + 3, len(lines))) if lines[k].strip()), len(lines))
            n = _ITEM.match(lines[nxt]) if nxt < len(lines) else None
            has_more = bool(n and len(n.group(1).expandtabs(4)) > depth)
            above.append((depth, " ".join(words.split())[:300]))
            if not (has_more and words.endswith(":")):
                for a, s in sentences(words) if "\n```" not in words and "~~~" not in words else [(0, words)]:
                    out.append((begin + m.end() + a, s, over))
            at, i = at + len(block), j
            continue
        above = []
        if _DATA.match(ln.lstrip()) or ln.startswith("    "):  # data and code without marks
            j = i + 1
            while j < len(lines) and lines[j].strip():
                j += 1
            block = "".join(lines[i:j])
            _attach(out, text, begin, block, intro)
            at, i = at + len(block), j
            continue
        j = i
        while j < len(lines) and lines[j].strip() and not (j > i and (_ITEM.match(lines[j]) or _FENCE.match(lines[j]) or lines[j].lstrip().startswith("|"))):
            j += 1
        block = "".join(lines[i:j])
        found, intro = sentences(block), ""
        if found and found[-1][1].endswith((":", "：")) and sort_of(j) in ("item", "table"):
            intro = " ".join(found.pop()[1].split())  # it says nothing without its list, and every entry repeats it
        out += [(begin + a, s, "") for a, s in found]
        at, i = at + len(block), j
    return out


def _fence_end(lines: list[str], i: int, f: re.Match[str]) -> int:
    """The line after a code block that begins in line ``i``."""
    mark, j = f.group(1), i + 1
    while j < len(lines) and not (lines[j].strip().startswith(mark) and not lines[j].strip().strip(mark[0])):
        j += 1
    return min(j + 1, len(lines))


def _table(lines: list[str]) -> list[tuple[int, str]]:
    """``(position, text)`` of the rows; the head has the position -1. Empty if it is too large for that."""
    rule = next((n for n, ln in enumerate(lines) if "-" in ln and not ln.strip().strip("|-: \t")), None)
    if len(lines) - (rule or -1) - 1 > MAX_CELLS:
        return []
    out, at = [], 0
    for n, ln in enumerate(lines):
        if rule is not None and n < rule:
            out.append((-1, " ".join(ln.split())))
        elif n != rule and re.search(r"\w", ln):
            out.append((at + len(ln) - len(ln.lstrip()), ln.strip()))
        at += len(ln)
    return out


def _attach(out: list[tuple[int, str, str]], text: str, begin: int, block: str, intro: str) -> None:
    if out:
        a, _, i = out[-1]
        out[-1] = (a, text[a : begin + len(block)].rstrip(), i)
    else:
        out.append((begin + len(block) - len(block.lstrip()), block.strip(), intro))


def _plain(text: str) -> str:
    return " ".join(re.sub(r"^[*_\s]+", "", text).split())


def _to_document(s: str) -> bool:
    """Is documentation to be written or corrected? A document that is only named as the authority ("although docs/fares.md says that
    it should") asks for a change of what the program does."""
    if _DOCS_TO_SAY.search(s):
        return True
    return _DOCS.search(_DOCS_SAY.sub(" ", s)) is not None


def classify(text: str, kind: str, intro: str = "") -> tuple[str, str]:
    """Type and priority of one sentence. When in doubt it is a requirement: an explanation too much is seen and can be corrected."""
    s, whole = _plain(text), _plain(f"{intro} {text}")
    code = _CODE.sub("x", whole)
    wanted = _IMPERATIVE.search(s) or _MODAL.search(code) or intro and _IMPERATIVE.search(whole)
    priority = "optional" if _OPTIONAL.search(whole) else "must"
    if _RESTRICTION.search(s) or intro and _RESTRICTION.search(whole):
        return "restriction", priority
    if not wanted:
        rest = _CONDITION.sub(" ", code)
        if _TALK.search(whole) or _NOW.search(code) or _SYMPTOM.search(rest) or kind == "bugfix" and _MISTAKE.search(rest) and not _IF.match(whole):
            return "context", priority
    if _TALK.search(whole) and not _MODAL.search(code):
        return "context", priority
    if kind == "tests" or _TESTING.search(s):
        return "testing", priority
    if kind == "docs" or _to_document(s) and not re.search(r"\b(?:returns?|raises?|function|method)\b", s):
        return "docs", priority
    if _COMPATIBLE.search(s):
        return "compatibility", priority
    if _FAST.search(s):
        return "performance", priority
    return "functional", priority


def doubt(text: str) -> str:
    """What a reader could not decide from this sentence alone. A hint for the person, never a reason to stop."""
    if len(text) > MAX_TEXT:
        return f"This point is longer than {MAX_TEXT} characters; only its beginning is shown here."
    if m := _ELSEWHERE.search(text):
        return f"“{' '.join(m[0].split())}” points to something that is not part of the task."
    if m := _VAGUE.search(_CODE.sub("", text)):
        return f"“{m[0]}” does not say exactly what is expected."
    return ""


def extract(request: str, spec: str, criteria: list[str], restrictions: list[str], kind: str) -> list[Found]:
    out: list[Found] = []
    seen: dict[tuple[str, ...], Found] = {}

    def same(text: str) -> str:  # nothing but spaces and the full stop: a sign or an operator can be the whole difference
        return " ".join(text.split()).rstrip(" .;,")

    def add(words: str, source: str, pos: int, type_: str, priority: str = "must", *, intro: str = "", section: str = "") -> None:
        text = " ".join(words.split()) if "\n```" not in words and "\n" not in words.strip() or "|" not in words and "\n```" not in words else words.strip()
        if not re.search(r"\w", text):
            return
        if intro and type_ != "context":
            text = f"{intro} {text}"
        found = Found(text[:MAX_TEXT], words[:MAX_TEXT], source, pos, type_, priority, doubt(words) if type_ != "context" else "", section)
        if source in ("criteria", "restriction"):  # what a person entered counts, also if the same sentence of the text was read as an explanation
            if old := next((f for f in out if same(f.quote) == same(words) or same(f.text) == same(words)), None):
                if old.type in ("context", "excluded") and type_ != "context":
                    old.type, old.priority, old.question = type_, priority, found.question
                return
        elif seen.setdefault((same(words), same(intro), section, source), found) is not found:
            return
        out.append(found)

    if not (spec and _POINTER.match(request.strip())):
        _from_text(request, "request", kind, add)
    if spec:
        _from_text(spec, "spec", kind, add)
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


def asks(text: str) -> list[Found]:
    """The points that are clearly demands: an entry of a list, or a sentence that says what must be, or what something does. A run treats every
    sentence as a point, so that nothing is lost; this is for the question whether a text asks for anything at all."""
    entries = [" ".join(words.split()) for words, _ in specs.list_items(text)]
    return [f for f in extract("", text, [], [], "feature") if f.type not in ("context", "excluded")
            and (_MODAL.search(f.text) or _VERB.search(f.text) or _IMPERATIVE.search(f.text) or any(" ".join(f.quote.split()) in e for e in entries))]


def _is_point(title: str, body: str) -> bool:
    """Does a heading or a bold line ask for something itself? "## `export` closes the file" does, "## Format" does not."""
    s = re.sub(r"^\d{1,3}[.)]\s*", "", _plain(title).strip("*: "))
    if specs.is_restriction(s) and len(s.split()) < 4:
        return False
    return bool(len(s.split()) > 2 and (_VERB.search(s) or _MODAL.search(_CODE.sub("x", s))) or not body.strip() and len(s.split()) > 2 and _IMPERATIVE.search(s))


def _from_text(text: str, source: str, kind: str, add: Any) -> None:
    lines = text.splitlines(keepends=True)
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln))
    n = 0
    for s in specs.parse(text).sections:
        title = f"{s.trail} > {s.title}".strip(" >")
        first = s.start if s.title else s.start - 1  # without the line of the heading
        begin, end = starts[min(first, len(lines))], starts[min(s.end, len(lines))]
        body = text[begin:end]
        if s.title and (under := re.match(r"[=-]{3,}\s*\n", body)):
            begin, body = begin + under.end(), body[under.end() :]
        out = bool(_OUT.search(s.title) or _OUT.search(s.trail) and not specs.is_criteria(s.title))
        says = bool(s.title) and _is_point(s.title, body)
        found = pieces(body)
        if says:
            pos = max(text.find(s.title, starts[min(s.start - 1, len(lines))]), 0) - begin
            found.insert(0, (pos, s.title, ""))
        if n + len(found) > MAX_ROWS:
            if found:
                add(f"Everything that the section “{s.title or 'introduction'}” asks for ({len(found)} points)", source, begin, "functional", section=title)
                n += 1
            continue
        for at, piece, intro in found:
            for a, words in _clauses(piece):
                type_, priority = classify(words, kind, intro)
                if out:
                    type_ = "excluded"
                elif not says and specs.is_restriction(s.title) and type_ == "functional":
                    type_ = "restriction"
                elif specs.is_criteria(s.title) and type_ == "context":
                    type_ = "functional"
                n += 1
                add(words, source, begin + at + a, type_, priority, intro=intro, section=title)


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

    def create(self, run: dict[str, Any], rows: list[Found]) -> int:
        """``rows`` come from ``extract``, which is called before the database is locked: a long text takes a moment."""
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
