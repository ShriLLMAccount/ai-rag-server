"""Does a sentence say the opposite of the passage whose words it uses? "Dogs are allowed" / "Dogs are not allowed",
"over 16" / "under 16", "rose" / "fell". Compared clause by clause, each with the clause of the passage that shares most
of its words, so that a "not" elsewhere in the passage does not matter.

Two reversals cancel each other: "Files over 10 MB are rejected" and "Files up to 10 MB are accepted" agree.
"""

from __future__ import annotations

import re
import unicodedata

from .binding import Slot, beaten, segments, tokens
from .quantities import quantities, same
from .text import ASKING, NEGATION, clauses, english_not, stem, terms

# Phrases with "no"/"not" that state a limit and deny nothing.
_LIMITS = re.compile(r"\b(?:no|not) (?:less|fewer|more|later|longer|older|younger|larger|smaller|higher|lower|earlier) than\b", re.IGNORECASE)
_EXCEED = re.compile(r"\b(?:not|never|cannot|\w+n[’']t|no)\s+(?:\w+\s+){0,2}?(?:exceed\w*|(?:be\s+)?(?:more|less|larger|older|longer) than|over|above|"
                     r"under|below)\b", re.IGNORECASE)
# Words that deny without a "not".
_DENIES = re.compile(r"\b(?:forbid\w*|forbidden|prohibit\w*|banned|refus\w+|reject\w*|declin\w+|exclud\w+|except(?:ed)?|unable|impossible|"
                     r"un(?:available|supported|necessary|likely)|fail(?:s|ed|ing|ure)? to|den(?:y|ies|ied|ying)|hardly|barely|scarcely|seldom|"
                      r"lacks?|false|disabl\w*|inactiv\w*|optional\w*|voluntary|"
                     r"closed|non(?=-)|(?:is|are|was|were|be|to|set|switched|turned|stays?|remains?) off)\b|[=:]\s*off\b", re.IGNORECASE)
_PAIR = re.compile(r"^(\W*[\w .-]{2,60}?)\s?[:=]\s?(?=[\"']?[\w✓✔✅✗✘❌–—-]+[\"']?\s*$)", re.MULTILINE)  # admin_api: false
_NOTHING_DENIED = re.compile(r"\bnot only\b|^\W*(?:no|yes)\s*[,.;:!–-]\s*|\bwithout (?:any )?(?:charge|cost|fees?|payment)\b"
                              r"|,\s*(?:and\s+)?not\s+(?:\w+\s+){0,2}?[€£$]?\d", re.IGNORECASE)
_UNTOLD = ASKING | terms("size limit level hour day week month year second minute euro")  # shared by unrelated clauses
_CELL = re.compile(r"(?P<yes>yes|true|on|✓|✔|✅|x)|(?P<no>no|none|false|off|never|not included|✗|✘|❌|[-–—])", re.IGNORECASE)
_EXCEPT = re.compile(r"\b(?:but not|except(?: for)?|excluding|apart from|other than)\s+([^.;,\n]{3,80})"
                     r"|\b(?:but|and|though|or) (?:no|without)\s+((?:an?\s+|any\s+)?[\w-]+)"
                     r"|,\s*(?:and\s+)?not\s+((?!only\b|(?:\w+\s+){0,2}?[€£$]?\d)[^.;,\n]{3,80})", re.IGNORECASE)
_NEITHER = re.compile(r"\bneither\b([^.;\n]{1,80}?),?\s+nor\b", re.IGNORECASE)
_VERB = re.compile(r"\b(?:is|are|was|were|do|does|did|has|have|can|may|must|will|should)\b", re.IGNORECASE)
_ELLIPSIS = re.compile(rf"{_VERB.pattern}(?:\s+not|n[’']t)?\W*$", re.IGNORECASE)
# "Do not cut it before it is cold" is "cut it after it is cold".
_NOT_BEFORE = re.compile(r"\b(?:not|never|cannot|\w+n[’']t)\b(?P<x>[^.;\n]{0,80}?)\b(?:before|until)\b(?!\s+(?:\w+\s+)?\d)", re.IGNORECASE)
# Before a number these are part of the limit, which is compared with the value.
_AT_NUMBER = re.compile(r"\b(?:before|prior to|after|following|since|until|till|by|from|(?:larger|longer|higher|smaller|shorter|lower|earlier|later)"
                        r" than)\s+(?=(?:[\w€£$]+\s+){0,2}?[€£$]?\d)", re.IGNORECASE)
# "Falls below 3" and "rises above 3" are one difference, not two that cancel each other: the limit is compared by itself.
_CROSSES = re.compile(r"\b(?:r[io]ses?|rising|climbs?|goes|gets|f[ae]lls?|falling|drops?|dropped|sinks?|sank|decreases?|increases?)\s+(?=(?:above|below|over|under)\b)", re.IGNORECASE)
_COMPARED = re.compile(r"\d\s*(?:%|[\w€£$]+)\s+(?:(?P<up>more|higher|greater|larger|longer|heavier|taller|faster|later|older|above|up)|"
                       r"(?P<down>less|fewer|lower|smaller|shorter|lighter|slower|earlier|younger|below|down))\b", re.IGNORECASE)
_OPPOSITES = [tuple(re.compile(rf"\b(?:{x})\b", re.IGNORECASE) for x in pair) for pair in (
    (r"before|prior to", r"after|afterwards|following|since"),
    (r"r[io]se[sn]?|rising|increas\w+|gr[eo]w\w*|went up|(?:higher|heavier|longer|larger)(?! than)",
     r"f[ae]ll(?:s|en|ing)?|decreas\w+|dropp?\w*|shr[iau]nk\w*|went down|(?:lower|lighter|shorter|smaller)(?! than)"),
    (r"first|earliest", r"last|latest"),
    (r"add(?:s|ed|ing)?|introduc\w+", r"remov\w+|drop(?:s|ped)?|discontinu\w+|delet\w+"),
    (r"every|all|always|any", r"first|last|some|most|sometimes|often|usually|few"),
    (r"anywhere|everywhere|any(?:one|body|time)|every(?:one|body)|always|all|any|every", r"only"),
    (r"opens|opened|opening", r"closes|closing|close"),
    (r"arriv\w+", r"depart\w*|leaves?"),
)]
# Words of one topic; which way round they are is what this module checks.
_TOPICS = [frozenset(stem(w) for w in x.split()) for x in (
    "allow permit possible forbidden prohibit prohibited banned refuse reject rejected accept accepted decline able unable",
    "enable enabled disable disabled active activated deactivated inactive true false switched turned",
    "open opens opening opened closed close closes closing", "required require mandatory necessary optional voluntary need needed compulsory",
    "increase rise grow decrease fall drop shrink", "leave leaves depart departs departure", "include includes exclude excluded",
    "free charge fee gratis")]


def same_topic(word: str, known: frozenset[str] | set[str]) -> bool:
    return any(word in t and t & known for t in _TOPICS)


def _parts(text: str) -> list[tuple[frozenset[str], str]]:
    """The words and the text of every clause. "Cards are accepted, cheques are not": the second one means "are not accepted"."""
    out: list[tuple[frozenset[str], str]] = []
    said: frozenset[str] = frozenset()
    for a, b in clauses(text):
        t = terms(text[a:b])
        if out and _ELLIPSIS.search(text[a:b]):
            t |= said
        elif verb := _VERB.search(text[a:b]):
            said = terms(text[a + verb.end():b])
        out.append((t, text[a:b]))
    return out


def _plain(text: str) -> str:
    return _NOT_BEFORE.sub(r"\g<x> after", _EXCEED.sub(" ", _LIMITS.sub(" ", _NOTHING_DENIED.sub(" ", text))))


def _denied(text: str) -> bool:
    t = _plain(english_not(text))
    return (len(NEGATION.findall(t)) + len(_DENIES.findall(t))) % 2 == 1


# "sans", "sin" and "sem" mean "without", and also "the sans font", "a sin", "SEM images" (in every language), "Café Sans Souci". Which of these it is cannot
# be told from the words around it: three attempts have each confirmed the opposite of some source. So nothing is guessed here. The two texts are compared
# for the word itself, and if only one of them has it, the statement is not confirmed, unless both are plainly English.
_WITHOUT = r"\b(?:sans(?![- ]serif)(?! doute)|sin(?! embargo| duda|\(| ?[²^])|sem(?! dúvida))\b"
_THING = r"[\s\"“«]+(?:(?:le|la|les|un|une|des|de|du|el|los|las|una|o|a|os|as|um|uma)\s+|[ld]['’])*(\w{2,})"
_SANS, _SANS_THING = (re.compile(x, re.IGNORECASE) for x in (_WITHOUT, _WITHOUT + _THING))
_AVEC_THING = re.compile(r"(?<![\w.@])(?:avec|con|com)\b" + _THING, re.IGNORECASE)
_LINKS = terms("sans sin sem avec con com")  # two clauses that share one of these need not speak of the same thing
# No "of", "for" and "by", which stand in names ("Out of Office"), and no "do" and "a", which are Portuguese.
_SMALL_ENGLISH = re.compile(r"\b(?:the|is|are|was|were|and|this|that|be|have|does|not|must|can|will|it)\b", re.IGNORECASE)
_SMALL_OTHER = re.compile(r"\b(?:le|la|les|des|est|un|une|dans|du|et|pour|avec|sont|doit|peut|au|aux|ce|cette|il|elle|qui|que|sur|el|los|las|es|una|para|del|se|debe|puede|está|con"
                          r"|por|su|sus|al|lo|fue|más|o|os|um|uma|da|dos|das|deve|pode|com|é|que|não|ao|na|nos|pelo|foi|são|seu|sua)\b", re.IGNORECASE)


def _things(rx: re.Pattern[str], text: str) -> set[str]:
    """What is there, or is not: the word behind "avec" or "sans", without accents, which capitals often leave out."""
    plain = (unicodedata.normalize("NFKD", w.lower()) for w in rx.findall(text))
    return {"".join(c for c in w if not unicodedata.combining(c)).rstrip("s") for w in plain}


def _with_and_without(said: str, other: str) -> set[str]:
    """ "avec batterie" and "sans batterie", in either order."""
    with_, without = ((_things(rx, said), _things(rx, other)) for rx in (_AVEC_THING, _SANS_THING))
    return ((with_[0] & without[1]) - with_[1]) | ((without[0] & with_[1]) - without[1])


def against(said: str, other: str) -> bool | None:
    """Does one of two clauses about the same thing deny what the other one says? ``None``: that cannot be told."""
    differ = _denied(said) != _denied(other)
    one, two = len(_SANS.findall(said)), len(_SANS.findall(other))
    if not one and not two:
        return differ
    if _with_and_without(said, other):
        return not differ
    if one == two or (_SMALL_ENGLISH.search(f"{said} {other}") and not _SMALL_OTHER.search(f"{said} {other}")):
        return differ
    return None


def _opposites(said: str, other: str) -> list[str]:
    said, other = (_AT_NUMBER.sub(" ", _plain(_CROSSES.sub(" ", x))) for x in (said, other))
    out = []
    for one, two in _OPPOSITES:
        for mine, theirs in ((one, two), (two, one)):
            m = mine.search(said)
            if m and not theirs.search(said) and theirs.search(other) and not mine.search(other):
                out.append(m.group(0))
    there = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", other)}
    here = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", said)}
    # "paid" and "unpaid"; words with "un" that are no opposites are not found without it either
    return out + [w for a, b in ((here, there), (there, here)) for w in sorted(a)
                  if w.startswith("un") and len(w) > 5 and w != "unless" and w[2:] in b and w[2:] not in a and w not in b][:1]


def _excepted(claim: str, source: str) -> str:
    """ "On Sundays, but not in the hall" and "in the hall on Sundays"."""
    if _denied(claim):
        return ""
    said = terms(claim)
    said -= frozenset().union(*(terms(m.group(0)) for m in _EXCEPT.finditer(claim)))  # it names the exception itself
    for m in _EXCEPT.finditer(source):
        t = terms(m.group(1) or m.group(2) or m.group(3)) - terms(source[:m.start()] + source[m.end():])
        if t and t <= said:
            return "the passage excludes this"
    return ""


def _mixed_up(claim: str, source: str) -> str:
    """ "Enabled for admins and disabled for guests" and "enabled for guests": which of the two is said of this?"""
    for topic in _TOPICS:
        found = [m for m in re.finditer(r"[A-Za-z]{4,}", source) if stem(m.group(0)) in topic]
        mine = next((w for w in re.findall(r"[A-Za-z]{4,}", claim) if stem(w) in topic), "")
        if not mine or len(found) < 2 or len(found) > 20:
            continue
        slots = []
        for m, (a, b) in zip(found, segments(source, [m.span() for m in found]), strict=True):
            own = tokens(source[a:m.start()] + source[m.end():b]) - topic
            slots.append((_denied(source[a:b]), Slot(own, own | tokens(source[:a]) - topic)))
        said = tokens(claim) - topic
        same_way = [x for d, x in slots if d == _denied(claim)]
        rivals = [x for d, x in slots if d != _denied(claim)]
        if rivals and (not same_way or all(beaten(x, rivals, said, frozenset()) for x in same_way)):
            return f"“{mine}” is said of something else in the passage"
    return ""


def cell_disagrees(claim: str, header: str, cell: str) -> bool:
    """Does "yes" or "no" in the column ``header`` say the opposite of a sentence about it?"""
    says = _CELL.fullmatch(cell.strip())
    t = terms(header)
    return bool(says and t and t <= terms(claim)) and (says.group("no") is not None) != _denied(claim)  # type: ignore[union-attr]


def reversals(said: str, other: str) -> int:
    """In how many ways two clauses about the same thing say the opposite of each other; an even number is agreement."""
    return (against(said, other) is not False) + len(_opposites(said, other))


def _other_limit(claim: str, source: str) -> str:
    """ "over 16" where the passage says "under 16", "6 percent less than" where it says "6 percent more than"."""
    theirs = quantities(source)
    for m in _COMPARED.finditer(claim):
        ways = {x.lastgroup for x in _COMPARED.finditer(source) if x.group(0).split()[0] == m.group(0).split()[0]}
        if ways and m.lastgroup not in ways:
            return f"“{m.group(0)}” is not what the passage says"
    for q in quantities(claim):
        limits = [x.limit for x in theirs if same(q, x)]
        if q.limit and limits and all(x and x != q.limit for x in limits):
            return f"{q.raw} is {'an upper' if q.limit == 'up' else 'a lower'} limit in the passage"
    return ""


def contradiction(claim: str, source: str) -> str:
    """Why ``claim`` seems to say the opposite of ``source``, or an empty string."""
    limit = _other_limit(claim, source)
    source = _PAIR.sub(r"\1 = ", source)
    if mixed := _excepted(claim, source) or _mixed_up(claim, source):
        return mixed
    claim, source = (_NEITHER.sub(lambda m: f"not{m.group(1)}, not", x) for x in (claim, source))
    if (what := _with_and_without(claim, source)) and not _denied(claim) and not _denied(source):
        return f"with or without “{min(what)}”: the passage says otherwise"
    parts = _parts(source)
    for a, b in clauses(claim):
        said = claim[a:b]
        t = terms(said) - _UNTOLD - (_LINKS if _SANS.search(said) or _AVEC_THING.search(said) else frozenset())
        top = max((len(t & u) for u, _ in parts), default=0)
        if not top:
            continue
        best = [x for u, x in parts if len(t & u) == top]
        known = frozenset().union(*(u for u, _ in parts if len(t & u) == top))
        # "covers the hull but not the batteries": the clause about the batteries counts, too.
        related = [x for u, x in parts if len(t & u) == top or (t & u) - known]
        here = limit if re.search(r"\d", said) else ""
        ways = [against(said, x) for x in related] if 2 * top >= len(t) else [False]
        if None in ways and False not in ways:
            return "only one of the two says “sans”, “sin” or “sem”"
        denied = all(ways)
        opposite = [_opposites(said, x) for x in best]
        reasons = [here] if here else []
        if denied:
            reasons.append("the sentence is negated, the passage is not" if _denied(said) else "the passage is negated, the sentence is not")
        if all(opposite):
            reasons += [f"“{w}” is not what the passage says" for w in opposite[0]]
        if len(reasons) % 2:
            return reasons[0]
    return ""
