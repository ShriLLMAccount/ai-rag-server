"""From a model's draft to a grounded answer.

``ground`` is the single entry point after generation. In assisted mode it only describes the answer; in strict mode it
also composes it: statements confirmed in the sources are kept, with the number of the source that confirms them, and
everything else is withheld and reported. If nothing is left, a passage that the model copied is quoted when it is about
the question; otherwise the application says that it cannot answer, and why.

The report is stored with the message (``grounding_json``) and is what the interface shows.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from .conflicts import find_conflicts
from .draft import locate, read_draft
from .evidence import Passage, Source, build_sources
from .markers import strip_markers
from .modes import ASSISTED, GENERAL, STRICT
from .quantities import comparable, quantities, sort_of
from .relevance import Relevance, has_kind, split_question
from .text import aside_of, identifiers, names, numbers, says_not_found, terms
from .verify import NOT_A_CLAIM, SUPPORTED, UNCERTAIN, UNSUPPORTED, VERIFIER, Claim, Verifier, marker_states

log = logging.getLogger("airag.grounding")

MAX_QUESTION_CHARS = 4_000
MAX_CHECKED_CHARS = 60_000   # longer answers are checked up to here; the rest is withheld (strict) or left unmarked
# How much of the question (see ``relevance``) ... Chosen on the development split.
COVER_ANSWER = 0.35          # ... the confirmed statements must cover to count as an answer
COVER_DECLINED = 0.6         # ... if the model also said that the sources do not contain the answer
COVER_COPIED = 0.45          # ... a passage copied by the model must cover to be quoted instead of an answer
COVER_CURRENT = 0.6          # ... a current document must cover to outweigh one that calls itself outdated
_PAST = re.compile(r"\b(?:old|older|previous(?:ly)?|former(?:ly)?|earlier|used to|originally|before|was|were|did|had|"
                   r"history|historical)\b(?<!\bbefore)|\bbefore\b(?! (?:i|you|we|they|it|he|she|the|an?|my|your|our)\b)", re.IGNORECASE)

REASONS = {
    "no_project": "This conversation is not part of a project, so there are no documents to answer from.",
    "no_documents": "No documents are indexed for this project yet. Add documents and index the project first.",
    "no_results": "The search found no passage that is related to this question.",
    "not_mentioned": "The indexed documents never mention {terms}.",
    "model_abstained": "The passages found do not state the answer.",
    "nothing_supported": "An answer was drafted, but it was withheld because none of it could be confirmed in the"
                         " passages found.",
    "off_topic": "The passages found are about something else than this question.",
    "verification_failed": "The answer could not be checked against the documents, so it was withheld.",
}
REFUSAL = "I can't answer this from the project's documents."


def abstain(reason: str, *, missing: list[str] | None = None, mode: str = STRICT) -> tuple[str, dict[str, Any]]:
    """An answer written by the application, not by a model."""
    quoted = ", ".join(f"“{t}”" for t in (missing or [])[:3])
    text = f"{REFUSAL} {REASONS[reason].format(terms=quoted)}"
    report: dict[str, Any] = {"mode": mode, "outcome": "abstained", "reason": reason, "claims": [], "verifier": VERIFIER}
    if missing:
        report["missing"] = missing[:5]
    return text, report


def rank_passages(question: str, sources: list[Source], *, earlier: str = "", any_kind: bool = False,
                  ) -> list[tuple[float, Source, Passage]]:
    """Passages that could answer the question, best first, with their cover (see ``relevance``).

    A passage must be about the names and codes in the question and have the kind of value it asks for. Lines that
    address an AI assistant are no passages at all; documents that call themselves outdated come last.
    """
    rel, v = Relevance(question, sources, earlier=earlier), Verifier(question, sources, earlier=earlier)
    out: list[tuple[float, Source, Passage]] = []
    if not rel.words:
        return out
    for s in sources:
        about = terms(s.about)
        for p in s.passages:
            if re.match(r"\s*#{1,6}\s", p.text) or p.text.rstrip().endswith("?"):
                continue
            score = rel.cover(p.terms, p.near_terms | about)
            if score > 0 and not v.unbound(s, p) and (any_kind or has_kind(question, p.text, f"{p.header}\n{s.about}")):
                out.append((score, s, p))
    return sorted(out, key=lambda x: (x[1].outdated != "", -x[0], x[1].n))


def _quote(s: Source, p: Passage) -> dict[str, Any]:
    return {"n": s.n, "quote": p.text.strip()[:300], "lines": s.lines(p)}


def _line(quote: str) -> str:
    """A passage to be shown inside a sentence or quotation block."""
    return " ".join(quote.replace("\0", " ").split())


def _notices(sources: list[Source], used: set[int]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in sources:
        if s.outdated:
            out.append({"n": s.n, "kind": "outdated", "detail": s.outdated, "used": s.n in used})
        if s.injected:
            lines = s.text.split("\n")
            out.append({"n": s.n, "kind": "instructions", "used": s.n in used,
                        "detail": " ".join(lines[i].strip() for i in s.injected)[:240]})
    return out


def _addresses(rel: Relevance, claims: list[Claim]) -> float:
    """How much of the question the confirmed statements cover, 0 if none has the kind of value it asks for."""
    if not any(has_kind(rel.question, strip_markers(c.text), "\n".join(f"{p.header}\n{s.about}" for s, p in c.used))
               for c in claims):
        return 0.0
    around = "\n".join(f"{p.near}\n{s.about}" for c in claims for s, p in c.used)
    own = frozenset().union(*(terms(strip_markers(c.text)) for c in claims), *(p.terms for c in claims for _, p in c.used))
    return rel.cover(own, terms(around) | identifiers(around))


def _introduces(claims: list[Claim], i: int) -> bool:
    """Is a confirmed statement left of what follows heading, introduction or table header ``i``?"""
    table = claims[i].text.startswith("|")
    for c in claims[i + 1:]:
        if table and not c.text.startswith("|"):
            return False
        if c.status == SUPPORTED:
            return True
        if c.status == NOT_A_CLAIM and not c.text.startswith("|"):
            return False
    return False


def _compose(draft: str, claims: list[Claim]) -> str:
    """The draft without withheld statements; every kept one carries the numbers of the sources that confirm it."""
    out: list[str] = []
    seen: set[str] = set()
    line_no = -1
    for i, c in enumerate(claims):
        if c.status not in (SUPPORTED, NOT_A_CLAIM):
            continue
        text = strip_markers(c.text).strip()
        if text in seen:
            continue
        if c.status == NOT_A_CLAIM:
            if says_not_found(c.text):
                if not terms(text):
                    continue  # "The sources do not say this." next to statements that they do make
            elif not _introduces(claims, i):
                continue  # an introduction or heading with nothing left under it
        elif not text.startswith("```"):
            seen.add(text)
            marks = "".join(f"[{n}]" for n in dict.fromkeys(x["n"] for x in c.sources))
            end = len(text.rstrip("|" if text.startswith("|") else '"”)*_'))  # the numbers go before the full stop
            end -= text[:end].endswith((".", "!", "?", ":", ";")) and not text.startswith("|")
            end = len(text[:end].rstrip())
            text = f"{text[:end]} {marks}{text[end:]}"
        here = draft.count("\n", 0, c.start)
        sep = "" if not out else (" " if here == line_no else ("\n" if here == line_no + 1 else "\n\n"))
        out.append(sep + text)
        line_no = here + c.text.count("\n")
    return "".join(out).strip()


_CLAUSE = re.compile(r"(?:,\s+(?:and|but|while|whereas|although)|;)\s+(?=\S+\s+\S+\s+\S+)"
                     r"(?!(?:only|not|never|just|if|unless|except|until|before|after|when|with|without|provided)\b)", re.IGNORECASE)


def _capital(text: str) -> str:
    """With a capital first letter, except for codes such as ``drain_interval``."""
    return text[:1].upper() + text[1:] if re.match(r"[^\W\d_]+(?:[\s,]|$)", text) else text


def _separate_clauses(text: str, v: Verifier, relied_on: list[int]) -> tuple[str, list[str]]:
    """Make sentences of the clauses of a sentence that is only partly confirmed ("It weighs 84 kg, and it costs 5
    euros."), so that a wrong half does not take the right one with it.

    Of "It weighs 84 kg, as it is made of cedar" and "The head of Alder, the branch that sells boats, is Ada Quill" the added
    part cannot stand alone. If the rest is confirmed, the added part is left out; those are returned as well. Not a
    condition ("..., as long as the plug is pulled"): without it the sentence says something else."""
    def confirmed(sentence: str) -> bool:
        found = {x.status for x in v.check(sentence, relied_on).claims}
        return SUPPORTED in found and found <= {SUPPORTED, NOT_A_CLAIM}

    out, left_out = text, []
    for c in reversed(v.check(text, relied_on).claims):
        if c.status == NOT_A_CLAIM or "\n" in c.text or c.text.lstrip().startswith(("|", "```")):
            continue
        plain = strip_markers(c.text).rstrip()
        closing = plain[len(plain.rstrip("\"”'*_) ")):]
        plain = plain.removesuffix(closing)
        parts = [f"{_capital(p).rstrip(' .')}." for p in _CLAUSE.split(plain) if p.strip(" .,;")]
        if c.status == SUPPORTED:  # "It floats, but the passage does not say how long."
            if len({says_not_found(p) for p in parts}) > 1:
                out = f"{out[:c.start]}{' '.join(parts)}{closing}{out[c.end:]}"
            continue
        cut: list[str] = []
        for i, part in enumerate(parts):
            while not confirmed(parts[i]) and (aside := aside_of(parts[i])):
                cut.append(aside.group(0).strip(" ,."))
                parts[i] = f"{(parts[i][:aside.start()] + parts[i][aside.end():]).rstrip(' .')}."
            if parts[i] != part and not confirmed(parts[i]):
                parts[i] = part
        if (len(parts) > 1 or cut) and any(confirmed(p) for p in parts):
            out = f"{out[:c.start]}{' '.join(parts)}{closing}{out[c.end:]}"
            left_out += [x for x in cut if not any(x in p for p in parts)]
    return out, left_out


def _prefer_current(question: str, claims: list[Claim], ranked: list[tuple[float, Source, Passage]], sources: list[Source],
                    earlier: str) -> tuple[Source, Passage] | None:
    """Withhold a statement that only a document says which calls itself outdated, if a current one covers the question
    about as well. Returns the passage of the current one, if it has the same sort of value.

    Not when the question is about the past ("What was the limit before 2024?")."""
    old = [c for c in claims if c.status == SUPPORTED and all(s.outdated for s, _ in c.used)]
    if not old or _PAST.search(question):
        return None
    # Also if the current passage does not show a value ("The deposit is paid at the desk"): what is known about it now is not
    # what the old document says.
    covered = any(not s.outdated and sc >= COVER_CURRENT
                  for sc, s, _ in rank_passages(question, sources, earlier=earlier, any_kind=True))
    score_of = {id(p): sc for sc, _, p in ranked}
    instead = None
    for c in old:
        values = quantities(strip_markers(c.text))
        theirs = max(score_of.get(id(p), 0.0) for _, p in c.used)
        new = next(((s, p) for sc, s, p in ranked if not s.outdated and sc >= max(COVER_ANSWER, theirs)
                    and any(comparable(a, b) for a in values for b in quantities(p.text, p.header))), None)
        if new or covered:
            c.status, instead = UNSUPPORTED, instead or new
            c.issues.append(f"only source {c.used[0][0].n} says this, and it describes itself as not current")
    return instead


def _of_another(v: Verifier, rel: Relevance, claims: list[Claim]) -> list[Claim]:
    """Values of another thing than the one asked about, if the documents give the same sort of value for that one and no
    statement is about it. "How heavy is the Heron?" - "The Plover weighs 58 kg." """
    if any(v.subject & (names(t := strip_markers(c.text)) | identifiers(t) | {w.lower() for w in t.split()}) for c in claims):
        return []
    out = [c for c in claims if all(v.of_other_name(p) for _, p in c.used)]
    for c in claims if rel.scene else ():
        kinds = {sort_of(q) for q in quantities(strip_markers(c.text)) if q.kind}
        others = [x.terms for s, p in c.used for y in v.sources for x in y.passages if x is not p
                  and kinds & {sort_of(q) for q in quantities(x.text, x.header)}] if kinds else []
        if c not in out and others and rel.of_other_scene(frozenset().union(*(p.terms for _, p in c.used)), others):
            out.append(c)
    return out


_OPEN_QUESTION = re.compile(r"(?:^|[.!?:]\s+)\W*(?:(?:and|so|but|in|on|at|for|from|by|to|of|with)\s+)?"
                            r"(?:what|which|who|whom|whose|when|where|why|how)\b[^.!]*$", re.IGNORECASE)


def _only_repeats(question: str, text: str) -> bool:
    """'A caller asks what E-17 means.' after 'A caller asks what E-17 means. What do I say?' is no answer. Not for "May dogs
    come in when it rains?" and "The north or the south pump?": there the words of the question are the answer."""
    said = strip_markers(text)
    return _OPEN_QUESTION.search(question) is not None and re.search(r"\bor\b", question, re.IGNORECASE) is None \
        and not re.match(r"\W*(?:yes|no)\b", said, re.IGNORECASE) \
        and terms(said) <= terms(question) and numbers(said) <= numbers(question) \
        and identifiers(said) <= identifiers(question) and names(said) <= names(question)


def _nameless_rows(question: str, claims: list[Claim]) -> list[tuple[Source, Passage]]:
    """Table rows of which a statement gives one cell only, while neither it nor the question says which row it is:
    "list all paired scales" is what a command does, not the command."""
    def words(text: str) -> frozenset[str]:
        return terms(text) | identifiers(text) | numbers(text)

    asked = words(question)
    out: list[tuple[Source, Passage]] = []
    for c in claims:
        said = words(strip_markers(c.text))
        for s, p in c.used[:1] if len(c.used) == 1 else ():
            cells = [words(x) for _, x in p.cells]
            at = max(range(len(cells)), key=lambda i: len(cells[i] & said), default=0)
            if cells and cells[at] & said and not any(t and (t <= asked or t <= said) for i, t in enumerate(cells) if i != at) \
                    and not terms(p.cells[at][0]) & said and all(p is not x for _, x in out):
                out.append((s, p))
    return out[:2]


def _strict(question: str, raw: str, v: Verifier, sources: list[Source], report: dict[str, Any], earlier: str) -> str:
    draft = read_draft(raw[:MAX_CHECKED_CHARS])
    copied = [(n, locate(q, n, sources)) for n, q in draft.quotes]
    chosen = [(s, p) for _, found in copied if found for s in [found[0]] for p in found[1]]
    relied_on = list(dict.fromkeys(s.n for s, _ in chosen))
    written, left_out = _separate_clauses(draft.text, v, relied_on)
    check = v.check(written, relied_on)
    known = {s.n for s in sources}
    report["markers"] = check.markers
    if draft.structured:
        report["markers"]["valid"] = sorted({*check.markers["valid"], *(n for n, _ in draft.quotes if n in known)})
        report["markers"]["invalid"] = sorted({*check.markers["invalid"], *(n for n, _ in draft.quotes if n and n not in known)})
        report["copied"] = {"passages": len(copied), "found": sum(1 for _, f in copied if f)}

    parts = split_question(question)
    context = f"{earlier}\n{question}" if len(parts) > 1 else earlier
    ranked = {q: rank_passages(q, sources, earlier=context) for q in parts}
    current = _prefer_current(question, check.claims, ranked[parts[0]], sources, earlier)
    true = check.with_status(SUPPORTED)
    for c in true:
        if all(v.about_another(p) for _, p in c.used) or _only_repeats(question, c.text):
            c.status = UNSUPPORTED
            c.issues.append("true according to the sources, but it does not answer the question")
    for c in _of_another(v, Relevance(question, sources, earlier=earlier), check.with_status(SUPPORTED)):
        c.status = UNSUPPORTED
        c.issues.append("true according to the sources, but said of something else than asked")
    kept = check.with_status(SUPPORTED)
    declined = any(c.status == NOT_A_CLAIM and says_not_found(c.text) for c in check.claims)
    need = COVER_DECLINED if declined else COVER_ANSWER
    answered: list[str] = []
    quotes: list[tuple[str, Source, Passage]] = []
    open_parts: list[str] = []
    for q in parts:
        rel = Relevance(q, sources, earlier=context)
        if kept and _addresses(rel, kept) >= need:
            answered.append(q)
            continue
        # A passage that the model copied, if it is about the question. Quoting whatever covers the question's words
        # best was tried and dropped: on the development split that passage held the answer in 2 of 18 cases.
        mine = [(s, p) for sc, s, p in ranked[q] if any(p is x for _, x in chosen) and sc >= COVER_COPIED]
        if current and q == parts[0]:
            mine.insert(0, current)
        if mine:
            quotes.append((q, *mine[0]))
        else:
            open_parts.append(q)

    shown = kept if answered else []
    for c in kept if not answered else []:
        c.status = UNSUPPORTED
        c.issues.append("true according to the sources, but it does not answer the question")
    withheld = [c for c in check.claims if c.status not in (SUPPORTED, NOT_A_CLAIM)]
    report["withheld"] = [c.to_dict() for c in withheld[:20]] + [
        {"text": t, "status": UNCERTAIN, "issues": ["left out: only the rest of the sentence could be confirmed"]}
        for t in left_out[:20]]
    if len(parts) > 1:
        report["parts"] = [{"question": q, "result": "answered" if q in answered else (
            "not_found" if q in open_parts else "quoted")} for q in parts]
    reason = "off_topic" if true and not shown else ("nothing_supported" if withheld else "model_abstained")
    if not shown and not quotes:
        text, base = abstain(reason)
        report.update({k: base[k] for k in ("outcome", "reason", "claims")})
        # For the details: first what the model had copied, which knows more words for a thing than the ranking does.
        near = chosen[:1] + [(s, p) for _, s, p in ranked[parts[0]][:2]]
        report["closest"] = [_quote(s, p) for i, (s, p) in enumerate(near) if all(p is not x for _, x in near[:i])]
        return text

    out = _compose(written, check.claims) if shown else ""
    # Positions refer to the text that is shown, which differs from the draft.
    claims = v.check(out).claims
    states = marker_states(out, claims, known)
    report["claims"] = [c.to_dict() for c in claims]

    def add(text: str, *cited: int) -> None:
        """Text written by the application. Each NUL in it becomes one of ``cited``, confirmed because the text
        only quotes them."""
        nonlocal out
        out += "\n\n" if out else ""
        pieces = text.split("\0")
        for i, piece in enumerate(pieces):
            out += piece
            if i < len(cited):
                states.append([cited[i], "confirmed", len(out), len(out) + len(str(cited[i])) + 2])
                out += f"[{cited[i]}]"

    for q, s, p in quotes:
        old = " (from a document that describes itself as not current)" if s.outdated else ""
        intro = (f"On “{q}”, the closest passage is{old}:" if len(parts) > 1 else
                 f"I can't confirm a direct answer from the project's documents. The closest passage is{old}:")
        if current and p is current[1]:
            intro = ("An answer was drafted from a document that describes itself as not current. The current one says"
                     + (f" on “{q}”:" if len(parts) > 1 else ":"))
        add(f"{intro}\n\n> {_line(p.readable)} \0", s.n)
    for s, p in _nameless_rows(question, kept) if shown else ():
        add(f"> {_line(p.readable)} \0", s.n)
    if open_parts and not (len(open_parts) == 1 and any(says_not_found(c.text) and terms(c.text) for c in claims)):
        add("The passages found do not answer: " + "; ".join(f"“{q}”" for q in open_parts) + ".")
    if shown and all(s.outdated for c in kept for s, _ in c.used):
        add("Note: this comes from a document that describes itself as not current \0.", kept[0].used[0][0].n)
    if report["conflicts"]:
        a, b = report["conflicts"][0]["sources"]
        add(f"The documents disagree here: “{_line(a['text'])}” \0, but “{_line(b['text'])}” \0.", a["n"], b["n"])
    report["outcome"] = "quoted" if not shown else ("partial" if withheld or left_out or declined or quotes or open_parts else "answered")
    if not shown:
        report["reason"] = reason
    report["markers"]["states"] = states
    return out


def ground(mode: str, question: str, draft: str, citations: list[dict[str, Any]], *, earlier: str = "",
           ) -> tuple[str, dict[str, Any]]:
    """Check ``draft`` against its sources. Returns the text to show and the report. Never raises."""
    if mode == GENERAL:
        return draft, {"mode": GENERAL, "outcome": "not_checked"}
    t0 = time.monotonic()
    report: dict[str, Any] = {"mode": mode, "verifier": VERIFIER}
    text = draft
    question = " ".join(question.split())
    if len(question) > MAX_QUESTION_CHARS:  # with a long text pasted into it: what is asked stands before or after that
        question = f"{question[:MAX_QUESTION_CHARS // 2]} {question[-MAX_QUESTION_CHARS // 2:]}"
    try:
        sources = build_sources(citations)
        v = Verifier(question, sources, earlier=earlier)
        if len(draft) > MAX_CHECKED_CHARS:
            report["unchecked_chars"] = len(draft) - MAX_CHECKED_CHARS
        report["conflicts"] = find_conflicts(question, sources, earlier=earlier)
        if mode == STRICT:
            text = _strict(question, draft, v, sources, report, earlier)
        else:
            check = v.check(draft[:MAX_CHECKED_CHARS])
            report["markers"] = check.markers
            report["claims"] = [c.to_dict() for c in check.claims]
            report["markers"]["states"] = marker_states(draft, check.claims, {s.n for s in sources})
            n_sup, n_bad = len(check.with_status(SUPPORTED)), len(check.with_status(UNSUPPORTED))
            report["outcome"] = "no_sources" if not sources else (
                "supported" if n_sup and not n_bad else ("mixed" if n_sup else "unsupported"))
        used = {x["n"] for c in report["claims"] for x in c.get("sources", [])}
        report["notices"] = _notices(sources, used)
    except Exception:
        log.exception("grounding check failed")
        if mode == STRICT:
            text, report = abstain("verification_failed")
        else:
            report = {"mode": ASSISTED, "outcome": "check_failed", "claims": [], "verifier": VERIFIER}
    report["ms"] = round((time.monotonic() - t0) * 1000, 1)
    return text, report


def question_words(question: str) -> tuple[list[str], list[str]]:
    """(codes, names) in a question that a project may or may not know. Codes have a digit, underscore, dot or dashes."""
    codes = sorted(w for w in identifiers(question) if re.search(r"[\d_./:]|--", w) and not re.fullmatch(r"[\d.:/-]+", w))
    return codes, sorted(names(question) - set(codes))
