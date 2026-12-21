"""Text analysis for grounding: facts, terms, sentences. Deterministic, language-light, no model.

A *fact* is something a claim can get checkably wrong: a number, date, time, version, identifier or name. Facts are
compared in a canonical form, so ``2,314`` = ``2314``, ``43.0`` = ``43``, ``02:40`` = ``2:40``, ``twenty-five`` = ``25``.
The word lists are English; for other languages facts still work and only the term overlap gets stricter.
"""

from __future__ import annotations

import functools
import re

STOP = frozenset("""
a about above after again all also although am an and any are as at be because been before being below between both but by
can could did do does doing down during each either else etc even ever every few for from further get gets give given gives
had has have having he her here hers him his how however i if in into is it its itself just let like made make makes many
may me might more most much must my need needs neither no nor not now of off on once only onto or other our out over own per
please quite rather really said same say says shall she should show since so some still such take tell than that the their
them then there these they thing things this those though through thus to too under until up upon us use used uses using
very via want was we well went were what when where whether which while who whom whose why will with within without would
yes yet you your
together altogether roughly approximately currently normally usually generally actually exactly directly
according answer based context document documents information mentioned question source sources states stated provided
""".split())
NEGATION = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|\w+n[’']t|nobody|nothing)\b", re.IGNORECASE)

_ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen"
    " eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORDNUM = re.compile(rf"\b(?:({'|'.join(_TENS)})(?:[- ]({'|'.join(list(_ONES)[1:10])}))?|({'|'.join(_ONES)}))\b",
                      re.IGNORECASE)
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[,\u00a0\u202f’']\d{3})+(?![\d])|(?<![\d.,])\d{1,3}(?: \d{3})+(?![\d.,])")
_COMPOUND = re.compile(r"(?<![\w.])\d+(?:[.:/-]\d+)+(?![\w])")  # versions, dates, times, ranges, decimals
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(k|thousand|m|million|bn|billion)?(?![\w])", re.IGNORECASE)
_UNIT_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?=[A-Za-zµ°%]{1,4}\b)")
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}
_IDENT = re.compile(
    r"`([^`\n]{2,80})`"                                        # `anything quoted as code`
    r"|(?<![\w`-])(--[A-Za-z][\w-]+|[A-Za-z][\w]*(?:[._/:@-][\w]+)+(?:\(\))?)"  # flags, dotted, dashed, path-like
    r"|(?<![\w`])(?=\w{1,100}(?!\w))(\w*[a-z]\w*[A-Z]\w*|[A-Za-z]+_\w+|[A-Z]{2,}\d*|[A-Za-z]+\d+\w*)(?!\w)")
_NAME = re.compile(r"(?<![\w`'’.-])([A-Z][a-zà-öø-ÿ]{2,}|[A-Z][a-z]?[A-Z]\w+)(?![\w`])")
_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
_COMMON_CAPS = frozenset("""january february march april may june july august september october november december monday
tuesday wednesday thursday friday saturday sunday the this that these those there here when where which what who how why
yes no not and but for from with without please note first second third next then finally however therefore also since
according based yes given""".split())


def _trim(x: float | str) -> str:
    f = float(x)
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else repr(f).rstrip("0")


def _ungroup(text: str) -> str:
    return _GROUPED.sub(lambda m: re.sub(r"\D", "", m.group(0)), text)


def _clock(raw: str) -> str:
    return raw[1:] if re.fullmatch(r"0\d:\d\d(?::\d\d)?", raw) else raw


@functools.lru_cache(maxsize=4096)
def numbers(text: str) -> frozenset[str]:
    """Canonical numbers, versions, dates and times in ``text``."""
    t = _ungroup(text)
    out: set[str] = set()
    for m in _COMPOUND.finditer(t):
        raw = m.group(0)
        if re.fullmatch(r"\d+\.\d+", raw):
            continue  # a decimal: handled as a number
        parts = re.split(r"[-/]", raw)  # a range or an ISO date also states its parts
        if len(parts) != 2 or not all(re.fullmatch(r"\d+(?:\.\d+)?|\d?\d:\d\d", x) for x in parts):
            out.add(_clock(raw))  # (of a plain range, "21:30-07:15", only the parts count)
        for part in parts:
            if re.fullmatch(r"\d+(?:\.\d+)?", part):
                out.add(_trim(part))
            elif re.fullmatch(r"\d?\d:\d\d", part):
                out.add(_clock(part))
    spans = [m.span() for m in _COMPOUND.finditer(t) if not re.fullmatch(r"\d+\.\d+", m.group(0))]
    for m in [*_NUMBER.finditer(t), *_UNIT_NUMBER.finditer(t)]:
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.add(_trim(m.group(1)))
        scale = m.group(2) if m.re is _NUMBER else None
        if scale:
            out.add(_trim(float(m.group(1)) * _SCALE[scale.lower()]))
    for m in _WORDNUM.finditer(t):
        n = _TENS[m.group(1).lower()] + (_ONES[m.group(2).lower()] if m.group(2) else 0) if m.group(1) else \
            _ONES[m.group(3).lower()]
        if n > 1:  # "one" is mostly a pronoun
            out.add(str(n))
    return frozenset(out)


@functools.lru_cache(maxsize=4096)
def identifiers(text: str) -> frozenset[str]:
    """Code-like tokens, lower-cased: ``drain_interval``, ``HL-4120``, ``Spool.compact()``, ``--set``."""
    out: set[str] = set()
    for m in _IDENT.finditer(text):
        raw = (m.group(1) or m.group(2) or m.group(3)).strip().rstrip(".,;:").removesuffix("()")
        if m.group(1) is None:
            plain_hyphen = re.fullmatch(r"[A-Za-z]?[a-z]+(?:-[a-z]+)+", raw)  # "read-only", "Best-effort" are words
            if plain_hyphen or re.fullmatch(r"[A-Za-z]+/[A-Za-z]+", raw) or raw.lower() in ("e.g", "i.e", "a.m", "p.m"):
                continue
        if len(raw) >= 2:
            out.add(raw.lower())
    return frozenset(out)


@functools.lru_cache(maxsize=4096)
def names(text: str) -> frozenset[str]:
    """Capitalised words that are not merely the start of a sentence, lower-cased."""
    out: set[str] = set()
    for m in _NAME.finditer(text):
        w = m.group(1)
        before = text[:m.start()].rstrip(" \t*_\"“(>#|-")
        starts_sentence = not before or before[-1] in ".!?:\n"
        if w.lower() in _COMMON_CAPS or w.lower() in STOP or starts_sentence:
            continue
        out.add(w.lower())
    return frozenset(out)


# Questions ask "how heavy", tables say "weight": pairs that no suffix rule connects.
_SAME = {"heavy": "weigh", "weight": "weigh", "weighs": "weigh", "length": "long", "height": "high", "tall": "high",
         "width": "wide", "depth": "deep", "costs": "price", "cost": "price", "paid": "pay", "sold": "sell",
         "bought": "buy", "held": "hold", "kept": "keep", "built": "build", "led": "lead", "left": "leave",
         "began": "begin", "written": "write", "wrote": "write", "chosen": "choose", "chose": "choose", "sent": "send"}


@functools.lru_cache(maxsize=16384)
def stem(w: str) -> str:
    """A small suffix stripper: enough to match ``waits``/``waiting``/``waited`` without a dictionary."""
    w = w.lower()
    w = _SAME.get(w, w)
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    for suf in ("ings", "ing", "edly", "ed", "ments", "ment", "ations", "ation", "es", "ly", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not (suf == "s" and w.endswith("ss")):
            base = w[: -len(suf)]
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "aeiouls":
                base = base[:-1]
            return base.removesuffix("e") if len(base) > 3 else base
    return w.removesuffix("e") if len(w) > 4 else w


@functools.lru_cache(maxsize=16384)
def terms(text: str) -> frozenset[str]:
    """Stemmed content words, with snake_case and camelCase split."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).replace("_", " ")
    return frozenset(stem(w) for w in _WORD.findall(spaced) if w.lower() not in STOP and len(w) > 2)


# Words that say what kind of answer is expected, not what it is about.
ASKING = frozenset(stem(w) for w in """number amount percentage percent share name kind type date time price cost many
long much call mean value exactly please tell explain describe list find show help question answer happen maximum
minimum""".split())
_FENCE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_ABBREV = r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\bapprox)(?<!\bNo)(?<!\bvs)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bSt)(?<!\bp\.m)(?<!\ba\.m)"
# A sentence ends at punctuation, including citation markers written after it: "It is 12. [1] The next ..."
_SENT_END = re.compile(_ABBREV + r"[.!?][\"”)*_]*((?:\s*\[\s*\d{1,3}(?:\s*[,;-]\s*\d{1,3})*\s*\])*)(?=\s+[^a-z\s]|\s*$)")


def sentences(text: str) -> list[tuple[int, int]]:
    """Spans of sentences, list items, table rows and code blocks (a code block is one unit)."""
    out: list[tuple[int, int]] = []

    def add(a: int, b: int) -> None:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))

    def plain(a: int, b: int) -> None:
        for line in re.finditer(r"[^\n]+", text[a:b]):
            pos = a + line.start()
            whole = re.match(r"\s*#{1,6}\s|\s*\|", line.group(0))  # headings and table rows are not split
            for m in _SENT_END.finditer(line.group(0)):
                if whole or re.fullmatch(r"\W*\d{1,3}\.", line.group(0)[pos - a - line.start():m.end()]):
                    continue  # the "1." of a numbered list ends no sentence
                add(pos, a + line.start() + m.end())
                pos = a + line.start() + m.end()
            add(pos, a + line.end())

    pos = 0
    for f in _FENCE.finditer(text):
        plain(pos, f.start())
        add(f.start(), f.end())
        pos = f.end()
    plain(pos, len(text))
    return out


# Ways to say "the sources do not answer this".
_ABSTAIN = re.compile(
    r"\b(?:(?:do(?:es)?|did|is|are|was|were|has|have|had|can|could)(?:\s+not|n[’']t)|can(?:[’']t|not))\s+"
    r"(?:\w+\s+){0,3}?(?:contain|mention|"
    r"provide|specif|include|state|say|give|list|describe|address|answer|cover|document|disclos|indicat|reveal|report|"
    r"record|find|found|available|determin|known|have (?:any|enough|information))"
    r"|\bcannot\s+(?:be\s+)?(?:find|found|determin|answer|confirm|say|tell|provid)"
    r"|\b(?:no|any)\s+(?:\w+\s+){0,3}?(?:information|mention|details?|data|indication|record|evidence|reference|answer)\b"
    r"|\bnot\s+(?:explicitly\s+|directly\s+|specifically\s+)?(?:mentioned|specified|provided|stated|included|found|"
    r"available|given|listed|covered|documented|described|known|disclosed|recorded|in the (?:sources|documents))\b"
    r"|\b(?:unable|impossible) to (?:find|determine|answer|say|tell)\b|\bI (?:do not|don[’']t) know\b|\bunknown\b"
    r"|\bnothing (?:in|about)\b", re.IGNORECASE)


def says_not_found(text: str) -> bool:
    return bool(_ABSTAIN.search(text))


_REFERS_BACK = re.compile(r"\b(?:it|its|they|them|their|that|those|these|this|he|she|his|her|him|one|ones|same|(?<!is )(?<!are )there|else|"
                          r"instead|former|latter|previous|above)\b", re.IGNORECASE)


_CONTINUES = re.compile(r"\W*(?:and|but|or|so|then|also|what about|how about|what if|why|since when|really|compared)\b",
                        re.IGNORECASE)


def is_follow_up(question: str) -> bool:
    """A question that needs the previous one to be understood: "And the larger one?", "Why?", "What about Kyoto?".

    A short question that names its own subject ("Workshop hours?") is not one: the previous subject would be searched
    for and demanded of the evidence as well.
    """
    n = len(terms(question))
    return n == 0 or (n < 5 and _CONTINUES.match(question) is not None) or (
        n < 7 and _REFERS_BACK.search(question) is not None)
