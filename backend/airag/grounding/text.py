"""Text analysis for grounding: facts, terms, sentences. Deterministic, language-light, no model.

A *fact* is something a claim can get checkably wrong: a number, date, time, version, identifier or name. Facts are
compared in a canonical form, so ``2,314`` = ``2314``, ``43.0`` = ``43``, ``02:40`` = ``2:40``, ``twenty-five`` = ``25``.
The word lists are English. For other languages facts still work, the term overlap gets stricter, and the usual words for "not" of the larger European
languages are known (``english_not``); other ways to say the opposite are not.
"""

from __future__ import annotations

import math
import re

from ..core.memo import TEXTS, WORDS, remembered

STOP = frozenset("""
a about above after again all also although am an and any are as at be because been before being below between both but by
can could did do does doing down during each either else etc even ever every few for from further get gets give given gives
had has have having he her here hers him his how however i if in into is it its itself just let like made make makes many
may me might more most much must my need needs neither no nor not now of off on once only onto or other our out over own per
please quite rather really said same say says shall she should show since so some still such take tell than that the their
them then there these they thing things this those though through thus to too under until up upon us use used uses using
very via want was we well went were what when where whether which while who whom whose why will with within without would
yes yet you your
non cannot anymore together altogether roughly approximately currently normally usually generally actually exactly directly
according answer based context document documents information mentioned question source sources states stated provided
""".split())
NEGATION = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|\w+n[’']t|nobody|nothing)\b", re.IGNORECASE)
# "Not" in other languages. First what takes two words to say it once ("ne … pas"), then single words that mean nothing else in English, then
# words that do ("sans", "sin"), which count only where the text looks like that language.
_NOT_TWICE = re.compile(
    r"\b(?:ne\s+|n[’'])(?:\w+[\s’'-]+){0,4}?(?:pas|jamais|plus|rien|personne|aucune?|guère)\b"
    r"|\bnon\s+(?:\w+\s+){0,3}?(?:mai|nessun\w*|niente|nulla|più)\b|\b(?:nunca|jamás|ningun[oa]?|ningún|nadie|nada|tampoco)\s+no\b"
    r"|\bno\s+(?:\w+\s+){1,3}?(?:nunca|jamás|ningun[oa]?|ningún|nadie|nada|tampoco)\b|\b(?:никогда|никто|ничто|ничего|никак\w*|нигде)\s+(?:\w+\s+){0,2}?не\b"
    r"|\bnigdy\s+nie\b|\bnão\s+(?:\w+\s+){1,3}?(?:nunca|nenhum\w*|ninguém|nada)\b", re.IGNORECASE)
_NOT_ELSEWHERE = re.compile(
    r"\b(?:nicht|nichts|kein(?:e[mnrs]?|erlei)?|nie|niemals|niemand(?:e[mn])?|nirgend\w*|ohne|weder|jamais|aucune?|senza|nunca|jamás|ningún|ninguna?|nadie|tampoco"
    r"|não|nenhum\w*|ninguém|niet|geen|nooit|zonder|nergens|niemand|inte|ingen|aldrig|ikke|aldri|uden|uten|bez|nigdy|żaden|не|нет|нельзя|никогда|никто|без"
    r")\b|\bnon\b(?!-)", re.IGNORECASE)
# "sans", "sin" and "sem" are words or abbreviations of English too ("it is a sin", "the sans font", "The SEM images do not …"), and a sentence of another
# language can hold English names ("proof of concept", "Sign in with Google"). So the words of both languages are counted, without those that both have.
_ENGLISH = re.compile(r"\b(?:the|is|are|was|were|of|and|with|not|this|that|be|by|from|have|has|does|should|must|can|will|when|which|without|to|for|in|at|it|its|if|but|they|we|you|your)\b", re.IGNORECASE)
_ENGLISH_BEFORE = re.compile(r"\b(?:the|an?|no|of|is|was|this|that|his|her|our|their|my|your|its|every|each|any|mortal|deadly|original)\W*$", re.IGNORECASE)
_NOT_THERE = {word: (re.compile(rf"\b(?:{few})\b|{more}", re.IGNORECASE), re.compile(rf"\b{word}\b", re.IGNORECASE)) for word, few, more in (
    ("sans", "le|la|les|des|est|un|une|dans|du|et|pour|avec|sont|doit|peut|peuvent|au|aux|ce|cette|il|elle|qui|que|sur|ses|être", r"\b(?:qu|[ldnscj])['’]|[éèêçùâîôûœ]"),
    ("sin", "el|la|los|las|es|un|una|para|del|se|debe|puede|está|con|que|por|su|sus|al|lo|fue|más", r"[áéíóúñ¿¡]"),
    ("sem", "o|os|um|uma|para|da|dos|das|deve|pode|está|com|é|que|não|ao|na|nos|pelo|se|foi|são|seu|sua", r"[ãõáâçéêíóôú]"))}


def english_not(text: str) -> str:
    """The usual words for "not" of other languages as "not", so that they are counted."""
    if text.isascii() and not _NOT_ELSEWHERE.search(text) and not re.search(r"\b(?:sans|sin|sem|ne|n')", text, re.IGNORECASE):
        return text
    before, english = text, len({w.lower() for w in _ENGLISH.findall(text)})
    text = _NOT_ELSEWHERE.sub(" not ", _NOT_TWICE.sub(" not ", text))
    for language, word in _NOT_THERE.values():
        if not word.search(before) or not (own := len({w.lower() for w in language.findall(before)})):
            continue

        def replaced(m: re.Match[str], own: int = own) -> str:
            around = m.string[max(0, m.start() - 40):m.start()]  # only the word before it is looked at
            if m[0].isupper():  # an abbreviation, or a word that somebody wants to be seen: only where the sentence clearly is of that language
                return " not " if own > max(english, 1) else m[0]
            if m[0][0].isupper() and re.search(r"\w[ \t]*$", around):  # "Open Sans", "Comic Sans"
                return m[0]
            return m[0] if _ENGLISH_BEFORE.search(around) and own <= english else " not "

        text = word.sub(replaced, text)
    return text


_ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen"
    " eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORDNUM = re.compile(rf"\b(?:({'|'.join(_TENS)})(?:[- ]({'|'.join(list(_ONES)[1:10])}))?|({'|'.join(_ONES)}))\b",
                      re.IGNORECASE)
_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[,\u00a0\u202f’']\d{3})+(?![\d])|(?<![\d.,])\d{1,3}(?: \d{3})+(?![\d.,])"
                      r"|(?<![\w.,])\d{1,3}(?:_\d{3})+(?!\w)")  # 10_000 in code
_DECIMAL_COMMA = re.compile(r"(?<![\d,.])(\d+),(\d{1,2})(?![\d,]|\.\d)")  # 4,27 but not 1,2,3 or 2,314
# Letters before a number make it part of a word ("B12"); scripts without spaces between words do not.
_FREE = r"(?<![A-Za-z0-9_.])"
_COMPOUND = re.compile(_FREE + r"\d+(?:[.:/-]\d+)+(?![A-Za-z0-9_])")  # versions, dates, times, ranges, decimals
_NUMBER = re.compile(_FREE + r"(\d+(?:\.\d+)?)(?:\s?(k|thousand|million|bn|billion))?(?![A-Za-z0-9_])", re.IGNORECASE)
_MILLIONS = re.compile(r"([€£$¥]\s?\d+(?:\.\d+)?)\s?m(?!\w)")   # £2.4m; elsewhere "m" is metres
_UNIT_NUMBER = re.compile(_FREE + r"(\d+(?:\.\d+)?)(?=[A-Za-zµ°%]{1,4}(?![A-Za-z0-9_]))")
_SCALE = {"k": 1e3, "thousand": 1e3, "million": 1e6, "bn": 1e9, "billion": 1e9}
_ROUND_WORDS = re.compile(r"\b(?:(\d+)|a|one) (hundred|thousand)\b", re.IGNORECASE)
_IDENT = re.compile(
    r"`([^`\n]{2,80})`"                                        # `anything quoted as code`
    r"|(?<![\w`-])(--[A-Za-z][\w-]+|[A-Za-z][\w]*(?:[._/:@-][\w]+)+(?:\(\))?)"  # flags, dotted, dashed, path-like
    r"|(?<![\w`])(?=\w{1,100}(?!\w))(\w*[a-z]\w*[A-Z]\w*|[A-Za-z]+_\w+|[A-Z]{2,}\d*|[A-Za-z]+\d+\w*)(?!\w)")
_NAME = re.compile(r"(?<![\w`'’.-])([A-Z][a-zà-öø-ÿ]{2,}|[A-Z][a-z]?[A-Z]\w+)(?![\w`])")
_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
COMMON_CAPS = frozenset("""january february march april may june july august september october november december monday
tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays
fridays saturdays sundays the this that these those there here when where which what who how why
yes no not and but for from with without please note first second third next then finally however therefore also since
according based yes given""".split())


def _trim(x: float | str) -> str:
    f = float(x)
    if not math.isfinite(f):  # more digits than a number can have here
        return str(x)
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else repr(f).rstrip("0")


_TWICE = re.compile(r"\b(?:two|2) times(?=\s+(?:an?|per|every|each)\b)", re.IGNORECASE)


@remembered(*TEXTS)
def plain_numbers(text: str) -> str:
    """``text`` with numbers in one notation: ``2,314`` -> ``2314``, ``4,27`` -> ``4.27``, ``twenty-five`` -> ``25``."""
    def word(m: re.Match[str]) -> str:
        if m.group(1):
            return str(_TENS[m.group(1).lower()] + (_ONES[m.group(2).lower()] if m.group(2) else 0))
        return str(_ONES[m.group(3).lower()]) if m.group(3).lower() != "one" else m.group(0)  # mostly a pronoun

    text = _TWICE.sub("twice", text)
    text = _GROUPED.sub(lambda m: re.sub(r"\D", "", m.group(0)), text)
    text = _MILLIONS.sub(r"\1 million", _DECIMAL_COMMA.sub(r"\1.\2", text))
    text = _WORDNUM.sub(word, text)
    return _ROUND_WORDS.sub(lambda m: str(int(m.group(1) or 1) * (100 if m.group(2).lower() == "hundred" else 1000)), text)


def _clock(raw: str) -> str:
    return raw[1:] if re.fullmatch(r"0\d:\d\d(?::\d\d)?", raw) else raw


@remembered(*TEXTS)
def numbers(text: str) -> frozenset[str]:
    """Canonical numbers, versions, dates and times in ``text``."""
    t = plain_numbers(text)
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
        scale = m.group(2) if m.re is _NUMBER else None
        out.add(_trim(float(m.group(1)) * (_SCALE[scale.lower()] if scale else 1)))
    return frozenset(out)


@remembered(*TEXTS)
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


@remembered(*TEXTS)
def names(text: str) -> frozenset[str]:
    """Capitalised words that are not merely the start of a sentence, lower-cased."""
    out: set[str] = set()
    for m in _NAME.finditer(text):
        w = m.group(1)
        before = text[:m.start()].rstrip(" \t*_\"“(>#|-")
        starts_sentence = not before or before[-1] in ".!?:\n"
        if w.lower() in COMMON_CAPS or w.lower() in STOP or starts_sentence:
            continue
        out.add(w.lower())
    return frozenset(out)


# Questions ask "how heavy", tables say "weight": pairs that no suffix rule connects.
_SAME = {"heavy": "weigh", "weight": "weigh", "weighs": "weigh", "length": "long", "height": "high", "tall": "high",
         "width": "wide", "depth": "deep", "costs": "price", "cost": "price", "paid": "pay", "sold": "sell",
         "bought": "buy", "held": "hold", "kept": "keep", "retention": "keep", "retain": "keep",
         "retained": "keep", "retains": "keep", "built": "build", "led": "lead", "left": "leave",
         "began": "begin", "written": "write", "wrote": "write", "chosen": "choose", "chose": "choose", "sent": "send",
         "spoken": "speak", "spoke": "speak", "given": "give",
         "taken": "take", "fell": "fall", "fallen": "fall", "rose": "rise", "risen": "rise", "grew": "grow", "grown": "grow"}


@remembered(*WORDS)
def stem(w: str) -> str:
    """A small suffix stripper: enough to match ``waits``/``waiting``/``waited`` without a dictionary."""
    w = w.lower()
    w = _SAME.get(w, w)
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 5 and w.endswith("ied"):
        return w[:-3] + "y"
    if len(w) > 8 and w.endswith(("able", "ible")):  # refundable, refunded
        return w[:-4]
    if w.endswith(("oval", "ival", "ewal", "usal", "osal")):  # approval, approved
        return w[:-2]
    for suf in ("ings", "ing", "edly", "ed", "ments", "ment", "ations", "ation", "es", "ly", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not (suf == "s" and w.endswith("ss")):
            base = w[: -len(suf)]
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "aeiouls":
                base = base[:-1]
            return base.removesuffix("e") if len(base) > 3 else base
    return w.removesuffix("e") if len(w) > 3 else w


@remembered(*TEXTS)
def terms(text: str) -> frozenset[str]:
    """Stemmed content words, with snake_case and camelCase split."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).replace("_", " ")
    spaced = re.sub(r"(?i)\b(min|max)\b", r"\1imum", spaced)  # min_version
    return frozenset(stem(w) for w in _WORD.findall(spaced) if w.lower() not in STOP and len(w) > 2)


# Words that say what kind of answer is expected, not what it is about.
ASKING = frozenset(stem(w) for w in """number amount percentage percent share name kind type date time price cost many
long much call mean value exactly please tell explain describe list find show help question answer happen maximum
minimum instead""".split())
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


_BREAK = re.compile(r"[,;:](?=\s)|[.!?](?=\s+[A-Z])|\n|\s[–-]\s|\b(?:and|but|while|whereas|although|because|unless)\b", re.IGNORECASE)


@remembered(*TEXTS)
def clauses(text: str) -> tuple[tuple[int, int], ...]:
    """Spans between commas, "and", "but" ...: roughly, the parts of a sentence that each say one thing."""
    out, pos = [], 0
    for m in _BREAK.finditer(text):
        out.append((pos, m.start()))
        pos = m.end()
    return (*out, (pos, len(text)))


def clause_at(text: str, pos: int) -> tuple[int, int]:
    return next(((a, b) for a, b in clauses(text) if a <= pos < b), (0, len(text)))


# Ways to say "the sources do not answer this".
# It has to be about the sources, or use a verb of reporting: "The guarantee does not cover the sails" is a statement.
_WHERE = r"(?:sources?|documents?|documentation|passages?|excerpts?|quot(?:e|ation)s?|context|text|files?|materials?|knowledge base)"
_TELL = (r"(?:contain|mention|provide|specif(?:y|ie)|include|state|say|give|list|describe|address|answer|cover|disclose|indicate|"
         r"reveal|report|record|tell|talk about|refer to|have|discuss)")
_NOT = r"(?:(?:do(?:es)?|did|is|are|was|were|has|have|had|can|could)(?:\s+not|n[’']t)|can(?:[’']t|not))"
_ABSTAIN = re.compile(
    rf"\b{_WHERE}\b(?:,?\s+\w+){{0,10}}?\s+(?:{_NOT}\s+(?:\w+\s+){{0,2}}?{_TELL}|{_TELL}s?\s+(?:no|nothing)\b)"
    rf"|\b(?:I|we)\s+(?:{_NOT}|could not)\s+(?:\w+\s+){{0,2}}?(?:know|find|answer|determine|confirm|say|tell|see)\b"
    r"|\b(?:there\s+(?:is|was|are)\s+(?:no|not\s+any|not\s+enough)|there\s+(?:is|was|are)n[’']t\s+(?:any|enough)|there[’']s\s+no|"
    r"(?:have|has|find|found|contains?|provides?|gives?)\s+(?:no|not\s+enough))\s+"
    r"(?:\w+\s+){0,2}?(?:information|mention|details?|data|indication|record|evidence|reference|answer)\b"
    r"|^\W*no\s+(?:\w+\s+){0,2}?(?:information|mention|details?|indication|record|evidence|reference|answer)\b"
    rf"|(?:\bnot|n[’']t)\s+(?:explicitly\s+|directly\s+|specifically\s+)?(?:mentioned|specified|stated|documented|disclosed|"
    rf"known|indicated|(?:\w+ed|found|given|available)\s+(?:in|by)\s+(?:the|these|any|this)\s+(?:\w+\s+){{0,2}}?{_WHERE})\b"
    r"|\bcannot\s+be\s+(?:found|determined|answered|confirmed)\b|\b(?:unable|(?:im|not )possible) to (?:find|determine|answer|say|tell)\b"
    r"|\b(?:is|are|remains?)\s+unknown\b"
    rf"|\bnothing\s+(?:in|about)\b.{{0,40}}\b{_WHERE}\b|\b{_WHERE}\s+(?:say|state|mention)s?\s+nothing\b", re.IGNORECASE)


def says_not_found(text: str) -> bool:
    return bool(_ABSTAIN.search(text))


_REFERS_BACK = re.compile(r"\b(?:it|its|they|them|their|that|those|these|this|he|she|his|her|him|ones|"
                           r"(?:the|this|that|each|other|larger|smaller|newer|older) one|same|(?<!is )(?<!are )there|else|"
                          r"instead|former|latter|previous|above)\b", re.IGNORECASE)


def refers_back(text: str) -> bool:
    return _REFERS_BACK.search(text) is not None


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


# What can be cut off or out of a sentence without changing what the rest says.
_ASIDE = re.compile(r",\s+(?:as|because|since|which|so(?: that)?|making|allowing|meaning|helping|providing)\b"
                    r"(?:[^,]|,(?=\d)|,\s+(?:(?:and|or)\s+)?\w+(?=\W*$|,))*$", re.IGNORECASE)
_BRACKETS = re.compile(r"\s*\([^()]{8,}\)(?=\W*$|[\s,;])")
_INSERTED = re.compile(r",\s+(?:the|a|an|which|who|whose|also|formerly)\s[^,]{3,120},(?=\s+(?:is|are|was|were|has|have|had|costs?|weighs?|"
                       r"opens?|closes?|takes?|lasts?|needs?|starts?|ends?|must|may|can|will)\b)", re.IGNORECASE)


# A part that says when, whether or how far the rest holds cannot be left out: "..., as long as the mains plug is pulled".
CONDITION = re.compile(r"\b(?:(?:as|so) (?:long|soon|far|often|much) as|as (?:of|from)|"
                       r"(?:mak|ensur)\w+ (?:sure|that)|ensuring|provided|unless|until|if|when(?:ever)?|"
                       r"whether|except|only|just|no|not|never|none|nothing|nobody|without|cannot|\w+n[’']t|must|should|"
                       r"needs?|requires?|required|allowed|forbidden|(?:im)?possible|before|after|during|while|within|at (?:least|most)|"
                       r"up to|limited)\b", re.IGNORECASE)


def aside_of(text: str) -> re.Match[str] | None:
    """The added part of a sentence that can be left out: "The head of Alder, which sells boats, is Ada Quill"."""
    for pattern in (_BRACKETS, _ASIDE, _INSERTED):
        if (m := pattern.search(text)) and not CONDITION.search(m.group(0)):
            return m
    return None
