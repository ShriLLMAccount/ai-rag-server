"""Numbers with what they measure or count, dates and weekdays.

"45" is in the source is not enough: the source may say 45 seconds, 45 % or the 45 of another line. A quantity has a
kind (length of time, mass, a currency ...) and a value in the base unit of that kind, so that ``2 weeks`` equals
``14 days`` and ``45 minutes`` does not equal ``45 seconds``. Numbers without a known unit keep the word they count.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..core.memo import TEXTS, remembered
from .text import STOP, plain_numbers, stem

_UNITS: dict[str, tuple[str, float]] = {}
for _kind, _table in {
    "duration": {"ms millisecond milliseconds": 1e-3, "s sec secs second seconds": 1, "min mins minute minutes": 60,
                 "h hr hrs hour hours": 3600, "day days": 86400, "week weeks": 604800},
    "months": {"month months": 1, "quarter quarters": 3, "year years yr yrs": 12},
    "mass": {"mg": 1e-6, "g gram grams": 1e-3, "kg kgs kilo kilos kilogram kilograms": 1, "t tonne tonnes ton tons": 1000},
    "length": {"mm millimetre millimetres millimeter millimeters": 1e-3, "cm centimetre centimetres centimeter centimeters": 1e-2,
               "m metre metres meter meters": 1, "km kilometre kilometres kilometer kilometers": 1000,
               "inch inches": 0.0254, "ft foot feet": 0.3048, "mile miles": 1609.344},
    "volume": {"ml millilitre millilitres": 1e-3, "l litre litres liter liters": 1},
    "data": {"byte bytes": 1, "kb kib": 1e3, "mb mib": 1e6, "gb gib": 1e9, "tb tib": 1e12},
    "eur": {"€ euro euros eur": 1}, "gbp": {"£ pound pounds gbp": 1, "pence penny": 0.01},
    "usd": {"$ dollar dollars usd": 1}, "cent": {"cent cents": 1}, "chf": {"chf franc francs": 1}, "yen": {"¥ yen jpy": 1},
    "crown": {"crown crowns krone kroner krona kronor koruna": 1}, "rupee": {"rupee rupees inr": 1}, "yuan": {"yuan renminbi cny": 1},
    "share": {"% percent": 1}, "celsius": {"°c": 1}, "fahrenheit": {"°f": 1}, "degrees": {"° degree degrees": 1},
    "power": {"w watt watts": 1, "kw kilowatt kilowatts": 1e3, "mw": 1e6}, "voltage": {"v volt volts": 1, "kv": 1e3},
    "loudness": {"db decibel decibels": 1}, "rotation": {"rpm": 1},
    "energy": {"wh": 1, "kwh": 1e3, "mwh": 1e6}, "current": {"ma": 1e-3, "a amp amps ampere amperes": 1},
    "charge": {"mah": 1e-3, "ah": 1}, "frequency": {"hz": 1, "khz": 1e3, "mhz": 1e6, "ghz": 1e9},
    "pressure": {"bar": 1}, "speed": {"km/h kph": 1, "mph": 1.609344, "knot knots kn": 1.852},
}.items():
    for _names, _factor in _table.items():
        for _name in _names.split():
            _UNITS[_name] = (_kind, _factor)

_FREE = r"(?<![A-Za-z0-9_.])"
_CODE = re.compile(r"(?<![\w])[A-Za-z]{1,40}[-_][A-Za-z_-]{0,40}\d[\w.-]*|(?<![\w-])[A-Za-z]{2,40}\d[\w.-]*")  # HL-4120, SF_317, RS232
_CLOCK = re.compile(_FREE + r"(\d{1,2})(?:[:.](\d\d))?\s?([ap])\.?\s?m\b\.?|" + _FREE
                    + r"(\d{1,2}):(\d\d)(?::\d\d)?(?![\d:])|\b(noon|midnight)\b", re.IGNORECASE)
_MULTI = re.compile(_FREE + r"v?\d+(?:\.\d+){2,}|" + _FREE + r"\d+(?:[:/-]\d+)+(?![A-Za-z0-9_])")
_NUMBER = re.compile(r"(?P<cur>[€£$¥])?\s?(?P<sign>(?<![\w.,)\]%°-])[-−](?=\d))?" + _FREE.replace("(?<!", "(?<!") +
                     r"(?P<n>\d+(?:\.\d+)?)(?:\s?(?P<scale>k|thousand|million|bn|billion)(?![A-Za-z0-9_]))?"
                     r"(?P<sep>[\s-]?\s?)(?P<unit>%|per cent\b|km/h|°\s?[CF]?|[€£$¥]|[A-Za-zµ]+)?", re.IGNORECASE)
_ELIDED = re.compile(r"(?:,|\s{1,9}and|\s{1,9}or)\s{1,9}(?:[^\W\d]+\s{1,9}){1,4}(?:for|at|to|by|after|within|about|only|costs?|takes?)\s+")
UNIT_WORDS = frozenset(stem(u) for u in _UNITS if len(u) > 2)
_SMALLER = re.compile(r"\s*(?:,|and)?\s*")
_HALF = re.compile(r"\bhalf an? (?P<unit>[A-Za-z]+)\b", re.IGNORECASE)
_IN_YEAR = re.compile(r"\b(?:in|since|until|till|from|by|before|after|around|about|year|early|late|to|and|between)\s+$", re.IGNORECASE)
_ONE = re.compile(r"\bone (?P<unit>[A-Za-z]+)\b", re.IGNORECASE)
_SCALE = {"k": 1e3, "thousand": 1e3, "million": 1e6, "bn": 1e9, "billion": 1e9}
_NOT_COUNTED = frozenset("""more less fewer other another another's ago long old time times later earlier each per or and to of in
""".split())
_MONTHS = {m: i for i, names in enumerate(("january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul",
                                           "august aug", "september sep sept", "october oct", "november nov",
                                           "december dec"), 1) for m in names.split()}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    r"\b(?P<y1>\d{4})-(?P<m1>\d\d)-(?P<d1>\d\d)\b"
    r"|\b(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{4})\b"
    rf"|\b(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m3>{_MONTH})\b\.?(?:,?\s+(?P<y3>(?:19|20)\d\d)\b)?"
    rf"|\b(?P<m4>{_MONTH})\b\.?(?:\s+(?P<d4>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:))?(?:,?\s+(?P<y4>(?:19|20)\d\d)\b)?", re.IGNORECASE)
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAY = re.compile(r"\b(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:days?|s)?\b\.?", re.IGNORECASE)
_KEY_UNIT = re.compile(r"_([A-Za-z]+)[\"'`]{0,2}\s?[:=]\s?[\"'`]?$")  # retention_days = 45


@dataclass(frozen=True)
class Date:
    year: int | None
    month: int
    day: int | None


@dataclass(frozen=True)
class Quantity:
    value: float | str | Date  # in the base unit of ``kind``; text for versions and the like
    kind: str = ""       # "" if the text gives no known unit
    word: str = ""       # what a number without a unit counts, or the key it is assigned to
    raw: str = ""        # the number as written, in canonical form
    mild: bool = False   # "one mast": "one" is often no number, so it only counts against another number of masts
    span: tuple[int, int] = (0, 0)  # where it stands, with its unit, in ``readable(text)``
    per: str = ""        # "60 requests per minute", "400 euros a day": the word after "per"
    limit: str = ""      # "up" for "at least 5", "over 5", "after 11:00"; "down" for "at most 5", "until 11:00"
    counts: bool = False # ``word`` is what is counted ("five attempts"), not a label before the number
    year: bool = False   # "built in 1890"
    ranged: bool = False # one end of "from 9:00 to 17:00", "between 10 and 12"


def _canon(x: float) -> str:
    return str(int(x)) if abs(x) < 1e15 and x == int(x) else f"{x:.10g}"  # (a number of 400 digits is infinite)


UNIT = "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True))
# Digits that belong to a name ("HL-4120", "Skerry 14") are no quantities; as superscripts they are not matched as digits.
_HIDE, _SHOW = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"), str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def hide_digits(m: re.Match[str]) -> str:
    return m.group(0).translate(_HIDE)


def show_digits(text: str) -> str:
    return text.translate(_SHOW)


def _taken(m: re.Match[str]) -> str:
    """Marks a value that has been read, without moving the text after it."""
    n = len(m.group(0))
    return " \x00".ljust(n) if n > 1 else "\x00"


# "Entry is free for children" gives a price, "free space" does not.
_FREE = re.compile(
    r"\b(?:is|are|be|travels?|enters?|admission|entry|shipping|delivery|for)\s+(?:always\s+|completely\s+)?(?P<free>free(?:\s+of\s+charge)?)\b"
    r"(?!\s+(?:space|to|from|of|memory|disk|slots?|places?|seats?|plan|tier|version|account)\b)|\bfree of charge\b|\bfor free\b", re.IGNORECASE)


# -- "per" and limits ------------------------------------------------------------------------------------------------
_TIMES = {w: k for k, names in {"second": "second", "minute": "minute", "hour": "hour hourly hr h", "day": "day daily", "night": "night nightly",
                                "week": "week weekly", "month": "month monthly", "quarter": "quarter quarterly",
                                "year": "year yearly annual annually annum"}.items() for w in names.split()}
_TIME = "|".join(sorted(_TIMES, key=len, reverse=True))
_PER = re.compile(rf"(?:(?:\s+(?!and\b|or\b|but\b|per\b)[A-Za-z-]+){{0,3}}?\s+per\s+|\s?/\s?)(?P<any>[A-Za-z]+)"
                  rf"|(?:\s+(?!and\b|or\b|but\b|on\b|in\b|for\b)[A-Za-z-]+){{0,2}}?\s+(?:an?|each|every)\s+(?P<time>{_TIME})\b"
                  r"|\s+(?P<adverb>hourly|daily|nightly|weekly|monthly|quarterly|yearly|annually)\b",
                  re.IGNORECASE)
_PER_WORD = re.compile(rf"\b(?:{_TIME})\b", re.IGNORECASE)
_THAN_UP = r"(?:more|greater|larger|bigger|longer|higher|heavier|older|later|wider|taller|deeper|faster|warmer) than"
_THAN_DOWN = r"(?:less|fewer|smaller|shorter|lower|lighter|younger|earlier|narrower|slower|colder) than"
_BEFORE_IT = re.compile(
    rf"(?P<no>\b(?:not|never|no|cannot|\w+n[’']t)\s+(?:\w+\s+){{0,2}}?)?"
    rf"(?:\b(?P<up>over|above|exceed(?:s|ed|ing)?|at least|minimum(?: of)?|min\.?|{_THAN_UP})|(?P<gt>>=?|≥)"
    rf"|\b(?P<down>under|below|at most|maximum(?: of)?|max\.?|up to|within|limited to|{_THAN_DOWN})|(?P<lt><=?|≤))"
    r"(?:\s+(?:the|an?|about|around|roughly|age of|aged|total of|another|just|only))*\s*[€£$¥]?\s*$", re.IGNORECASE)
_AFTER_IT = re.compile(r"\s*(?:(?:(?:[A-Za-z]{1,12}\s+)?(?:or|and)\s+)(?:(?P<up>more|above|over|older|longer|higher|upwards?|later|larger)|"
                       r"(?P<down>less|fewer|below|under|younger|shorter|lower|earlier|smaller))\b|(?P<plus>\+)(?!\s?[\d(])|"
                       r"(?:at\s+)?(?:(?P<min>minimum|least)|(?P<max>maximum|most))\b)", re.IGNORECASE)
_TIME_LIMIT = re.compile(r"\b(?:(?P<no>not |no )(?:later|after|before|earlier)(?: than)?|(?P<down>by|until|till|before)|"
                         r"(?P<up>after|from|since|starting|onwards from))\s+(?:about\s+|the\s+|(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)*$",
                         re.IGNORECASE)
_NAMED_LIMIT = re.compile(r"\b(?:(?P<up>minimum|min)|(?P<down>maximum|max|limit))\b", re.IGNORECASE)


def _per(after: str) -> str:
    m = _PER.match(after)
    if not m:
        return ""
    w = (m.group("any") or m.group("time") or m.group("adverb")).lower()
    return _TIMES.get(w, _TIMES.get(w.removesuffix("s"), stem(w)))


def per_words(text: str) -> frozenset[str]:
    """Spans of time a text names: "monthly rent", "price per month", "a day"."""
    return frozenset(_TIMES[w.lower()] for w in _PER_WORD.findall(text))


_SAYS_LIMIT = re.compile(r"[^\W\d_]|[<>≥≤]")
_SENTENCE_END = re.compile(r"[;.]\s|\n")


def _limit(text: str, start: int, end: int, timed: str, hint: str) -> str:
    before = _SENTENCE_END.split(text[max(0, start - 48):start])[-1]
    if not _SAYS_LIMIT.search(before):  # nothing but numbers before it: none of the patterns below can match
        before = ""
    if before and (m := _BEFORE_IT.search(before)):
        up = bool(m.group("up") or m.group("gt"))
        return "up" if up != bool(m.group("no")) else "down"
    if m := _AFTER_IT.match(text, end):
        return "up" if m.group("up") or m.group("plus") or m.group("min") else "down"
    if timed and before and (m := _TIME_LIMIT.search(before)) and (timed != "duration" or re.search("after|before", m.group(0), re.IGNORECASE)):
        if m.group("no"):
            return "down" if re.search("later|after", m.group(0), re.IGNORECASE) else "up"
        return "up" if m.group("up") else "down"
    if not (before or hint):
        return ""
    found = {k for m in _NAMED_LIMIT.finditer(f"{hint} {before}") for k in ("up", "down") if m.group(k)}
    return found.pop() if len(found) == 1 else ""


def without_values(text: str, found: tuple[Quantity, ...] | list[Quantity]) -> str:
    """``text`` without its values, their units and the words that make them limits ("younger than 6 years")."""
    out = list(readable(text))
    for q in found:
        a, b = q.span
        if m := _BEFORE_IT.search("".join(out[max(0, a - 48):a])):
            a = max(0, a - 48) + m.start()
        if m := _AFTER_IT.match("".join(out[b:b + 24])):
            b += m.end()
        out[a:b] = " " * (b - a)
    return "".join(out)


def readable(text: str) -> str:
    """The text that the positions of ``quantities(text)`` refer to."""
    return plain_numbers(text)


_PART_ENDS = re.compile(r"\s*(?:[.,;)]|$)")


def _finish(found: list[Quantity], text: str, hint: str) -> tuple[Quantity, ...]:
    """In the order of the text, with what stands around each value."""
    found.sort(key=lambda q: q.span)
    for i, (a, b) in enumerate(zip(found, found[1:], strict=False)):  # "from 85 to 95 pounds"
        if b.kind and not (a.kind or a.word or a.mild) and isinstance(a.value, float) and isinstance(b.value, float) \
                and re.fullmatch(r"[\d.]*[1-9][\d.]*", b.raw) and re.fullmatch(r"\s*(?:to|or|and|[-–])\s*[€£$¥]?", text[a.span[1]:b.span[0]]):
            found[i] = replace(a, kind=b.kind, value=round(a.value * b.value / float(b.raw), 9))
    i = 0
    while i + 1 < len(found):  # "1 h 40 min", "2 hours and 15 minutes"
        a, b = found[i], found[i + 1]
        if a.kind == b.kind == "duration" and a.word == b.word == "" and _SMALLER.fullmatch(text[a.span[1]:b.span[0]]) \
                and a.value >= 3600 and b.value < 3600:  # type: ignore[operator]
            found[i:i + 2] = [replace(a, value=round(a.value + b.value, 9), raw=f"{a.raw}:{b.raw}",  # type: ignore[operator]
                                       span=(a.span[0], b.span[1]))]
        i += 1
    for i, (a, b) in enumerate(zip(found, found[1:], strict=False)):  # "covered for five years, the battery for two."
        if a.kind in ("duration", "months", "mass", "length", "eur", "gbp", "usd", "share") and not (b.kind or b.word or b.mild) \
                and isinstance(a.value, float) and isinstance(b.value, float) and re.fullmatch(r"[\d.]*[1-9][\d.]*", a.raw) \
                and _ELIDED.fullmatch(text[a.span[1]:b.span[0]]) and _PART_ENDS.match(text, b.span[1]):
            found[i + 1] = replace(b, kind=a.kind, value=round(b.value * a.value / float(a.raw), 9))
    ranged = {i for i, (a, b) in enumerate(zip(found, found[1:], strict=False)) if a.kind == b.kind
              and re.fullmatch(r"\s*(?:to|until|till|through|and|[-–])\s*(?:\w+day,?\s*)?[€£$¥]?", text[a.span[1]:b.span[0]])}
    done = []
    for i, q in enumerate(found):
        per, limit = _per(text[q.span[1]:q.span[1] + 60]), _limit(text, *q.span, q.kind if q.kind in ("clock", "date", "duration") else "", hint)
        in_range = i in ranged or i - 1 in ranged
        done.append(replace(q, per=per, ranged=in_range, limit=limit) if per or limit or in_range else q)
    return tuple(done)


def _dates(text: str) -> tuple[list[Quantity], str]:
    out: list[Quantity] = []

    def take(m: re.Match[str]) -> str:
        g = m.groupdict()
        n = next(i for i in "1234" if g[f"m{i}"])
        word = g[f"m{n}"]
        month = int(word) if word.isdigit() else _MONTHS[word.lower()]
        year, day = (int(x) if x else None for x in (g[f"y{n}"], g[f"d{n}"]))
        if not 1 <= month <= 12 or (day is not None and not 1 <= day <= 31):
            return m.group(0)
        if n == "4" and day is None and year is None and not (word[0].isupper() and len(word) > 2 and (
                word.lower() not in ("may", "march", "mar", "dec", "jan", "sep") or m.start() > 0 and text[m.start() - 1] == " ")):
            return m.group(0)  # "may" and "march" are verbs, too
        out.append(Quantity(Date(year, month, day), "date", "", " ".join(m.group(0).split()), False, m.span()))
        return _taken(m)

    return out, _DATE.sub(take, text)


@remembered(*TEXTS)
def weekdays(text: str) -> frozenset[int]:
    """0..6; "Monday to Friday" and "Mon-Fri" name every day between them."""
    found = [(m.start(), m.end(), next(i for i, d in enumerate(_DAYS) if d.startswith(m.group(1).lower()[:3])))
             for m in _WEEKDAY.finditer(text) if m.group(0)[0].isupper()]
    out = {d for _, _, d in found}
    for (_, e, a), (s, _, b) in zip(found, found[1:], strict=False):
        if re.fullmatch(r"\s*(?:to|until|till|through|-|–)\s*", text[e:s]):
            out |= {(a + i) % 7 for i in range((b - a) % 7 + 1)}
    return frozenset(out)


# Matched at a position of the whole text. (Copies of the rest of the text made the cost quadratic in the number of values.)
_RANGE_GOES_ON = re.compile(r"\s*\x00\s*\d")
_NEXT_WORD = re.compile(r"\s+([a-z]{3,})\b")
_OLD = re.compile(r"[\s-]+(?:old\b|of age\b)")
_LABEL_BEFORE = re.compile(r"([A-Za-z]+)[\s\"'`]*(?:[:=]\s*[\"']?|\s)$")


@remembered(*TEXTS)
def quantities(text: str, hint: str = "") -> tuple[Quantity, ...]:
    """Every number and date in ``text``. ``hint``: a column header that can name the unit ("Length (m)")."""
    full = plain_numbers(text)
    out, t = _dates(_CODE.sub(hide_digits, full))
    default = _hint_unit(hint) if hint else None

    def clock(m: re.Match[str]) -> str:
        if m.group(6):
            minutes = 720 if m.group(6).lower() == "noon" else 0
        elif m.group(3):
            if int(m.group(1)) > 12:
                return m.group(0)
            minutes = (int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)) * 60 + int(m.group(2) or 0)
        else:
            minutes = int(m.group(4)) % 24 * 60 + int(m.group(5))
        out.append(Quantity(float(minutes), "clock", "", f"{minutes // 60}:{minutes % 60:02d}", False, m.span()))
        return _taken(m)

    def multi(m: re.Match[str]) -> str:
        parts = re.split(r"[-/]", m.group(0))
        if len(parts) == 2 and "-" in m.group(0) and len(parts[0]) < 4:   # a range: both ends keep the unit after it
            return f"{parts[0]}\x00{parts[1]}"
        raw = m.group(0).lstrip("v")
        out.append(Quantity(raw.replace("-", "/"), "text", "", raw, False, m.span()))
        return _taken(m)

    def free(m: re.Match[str]) -> str:
        out.append(Quantity(0.0, "free", "", "free", False, m.span("free") if m.group("free") else m.span()))
        return m.group(0)

    _FREE.sub(free, t)
    t = _MULTI.sub(multi, _CLOCK.sub(clock, t))
    after_range: dict[int, tuple[str, float]] = {}
    for m in reversed(list(_NUMBER.finditer(t))):
        x = float(m.group("n")) * (_SCALE[m.group("scale").lower()] if m.group("scale") else 1)
        if m.group("sign"):
            x = -x
        word = (m.group("cur") or m.group("unit") or "").lower().replace(" ", "").replace("percent", "%")
        unit = _UNITS.get(word)
        if unit is None and _RANGE_GOES_ON.match(t, m.end()):
            unit = after_range.get(1)  # "10-12 days"
        after_range = {1: unit} if unit else {}
        if unit is None and (key := _KEY_UNIT.search(t[max(0, m.start("n") - 40):m.start("n")])):
            unit = _UNITS.get(key.group(1).lower())
        unit = unit or default
        unit_end = m.end("unit") if not m.group("cur") and word in _UNITS else max(m.end("n"), m.end("scale"))
        if unit is None and word and (later := _NEXT_WORD.match(t, m.end())) and later.group(1) in _UNITS:
            unit, unit_end = _UNITS[later.group(1)], later.end()  # "5 working days"
        start = m.start("cur") if m.group("cur") else m.start("sign") if m.group("sign") else m.start("n")
        end = max(m.end("n"), m.end("scale"))
        if unit and unit[0] == "months" and _OLD.match(t, unit_end):
            unit = ("age", 1.0)
        if unit:
            out.append(Quantity(round(x * unit[1], 9), unit[0], "", _canon(x), False, (start, unit_end)))
            continue
        counted = word if word.isalpha() and word not in STOP and word not in _NOT_COUNTED and m.group("sep") is not None else ""
        before = _LABEL_BEFORE.search(t[max(0, m.start() - 40):m.start()]) if not counted else None
        label = counted or (before.group(1).lower() if before and before.group(1).lower() not in STOP else "")
        old = 1000 <= x < 1900 and x == int(x) and not counted and _IN_YEAR.search(t[max(0, m.start() - 20):m.start("n")])
        out.append(Quantity(x, "", stem(label) if label else "", _canon(x), False, (start, end),
                            counts=bool(re.search("[^s]s$", counted)), year=bool(old)))
    for m in _ONE.finditer(t):
        w = m.group("unit").lower()
        kind, factor = _UNITS.get(w, ("", 1.0))
        if kind or (w not in STOP and w not in _NOT_COUNTED):
            out.append(Quantity(factor, kind, "" if kind else stem(w), "1", not kind,
                                (m.start(), m.end() if kind else m.start() + 3)))
    for m in _HALF.finditer(t):
        w = m.group("unit").lower()
        kind, factor = _UNITS.get(w, ("", 1.0))
        if kind or (w not in STOP and w not in _NOT_COUNTED):
            out.append(Quantity(0.5 * factor, kind, "" if kind else stem(w), "0.5", False, m.span()))
    return _finish(out, full, hint)


def _hint_unit(hint: str) -> tuple[str, float] | None:
    """The unit in "Length (m)", "Price in EUR", "Weight kg"; a bare word such as "Day" is a name, not a unit."""
    if re.search(r"\b(?:per|an?|each|every|half|full|whole|/)\s+[A-Za-z]+\s*$", hint, re.IGNORECASE):
        return None  # "Price per day", "Full day"
    for w in re.findall(r"[([]\s*([^)\]]+?)\s*[)\]]|\bin\s+([A-Za-z%€£$]+)\s*$|\s([a-zµ%€£$]{1,3})\s*$|_([A-Za-z]+)\s*$", hint):
        name = next(x for x in w if x)
        if unit := _UNITS.get(name.lower()):
            return unit
        large = re.fullmatch(r"([kKmM])\s?([€$£]|EUR|USD|GBP)|([€$£])\s?([kKmM])", name)  # "Revenue (k€)"
        if large:
            unit = _UNITS[(large.group(2) or large.group(3)).lower()]
            return unit[0], unit[1] * (1e3 if (large.group(1) or large.group(4)).lower() == "k" else 1e6)
    return None


_RHYTHM = re.compile(r"\b(?:every|each)\s+(?:(?P<n>\d+|other|second|two|three|four|five|six|eight|ten|twelve)\s+)?"
                     r"(hour|day|night|morning|evening|week|month|quarter|year)s?\b"
                     r"|\b(hour|dai|night|week|month|quarter|year|annual)(?:ly|ily)\b|\b(dai)ly\b", re.IGNORECASE)
_SAME_RHYTHM = {"dai": "day", "night": "day", "morning": "day", "evening": "day", "annual": "year"}
_EVERY = {"": 1, "other": 2, "second": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10, "twelve": 12}
_ROUND = {("hour", 24): ("day", 1), ("day", 7): ("week", 1), ("month", 3): ("quarter", 1), ("month", 12): ("year", 1), ("day", 14): ("week", 2)}


def rhythm(text: str) -> frozenset[str]:
    """How often: "hourly", "every night" -> hour, day; "every two weeks", "every 14 days" -> 2 week."""
    out = set()
    for m in _RHYTHM.finditer(text):
        unit = next(x for x in m.groups()[1:] if x).lower()
        n = (m.group("n") or "").lower()
        unit, times = _SAME_RHYTHM.get(unit, unit), _EVERY[n] if n in _EVERY else int(n)
        unit, times = _ROUND.get((unit, times), (unit, times))
        out.add(unit if times == 1 else f"{times} {unit}")
    return frozenset(out)


def is_year(q: Quantity) -> bool:
    """1900 to 2099, or an earlier one after a word such as "in"."""
    return q.kind == "" and isinstance(q.value, float) and (1900 <= q.value <= 2099 or q.year) and q.value == int(q.value)


def same(claim: Quantity, source: Quantity, source_terms: frozenset[str] = frozenset()) -> bool:
    """Is the claimed quantity the one in the source? If only one of them has a unit, the numbers must agree and the
    claim must not count something else ("12 impellers" is not the 12 of "12 mm bore")."""
    if isinstance(claim.value, Date) and isinstance(source.value, Date):
        return same_date(claim.value, source.value)
    if claim.kind and source.kind:
        if {claim.kind, source.kind} <= {"celsius", "fahrenheit", "degrees"} and "degrees" in (claim.kind, source.kind):
            return claim.value == source.value
        if {claim.kind, source.kind} in ({"cent", "eur"}, {"cent", "usd"}):
            a, b = (q.value * (0.01 if q.kind == "cent" else 1) for q in (claim, source))  # type: ignore[operator]
            return _close(a, b)
        if {claim.kind, source.kind} == {"age", "months"}:
            return claim.raw == source.raw
        return claim.kind == source.kind and _close(claim.value, source.value)
    if claim.raw != source.raw or (claim.kind and source.counts):
        return False
    return not (source.kind and not claim.kind and claim.word and claim.word not in source_terms)


_SORT = {"free": "money", "months": "duration", "eur": "money", "gbp": "money", "usd": "money", "cent": "money", "chf": "money", "yen": "money", "crown": "money", "rupee": "money", "yuan": "money",
         "fahrenheit": "celsius", "degrees": "celsius"}


# Units that are commonly left out: "Minimum age: 18", "Annual leave: 28".
_LEFT_OUT = {
    ("months", 12): re.compile(r"\b(?:age[ds]?|old|young|adults?|child(?:ren)?|kids|pupils|seniors?|members|people|persons?|"
                               r"from|over|under)\b", re.IGNORECASE),
    ("duration", 86400): re.compile(r"\b(?:holidays?|vacation|leave)\b", re.IGNORECASE)}


def units_in(text: str) -> frozenset[tuple[str, float]]:
    """The units that a text names, as (kind, size). "Full day" and "per kg" say what a number is for, not its unit."""
    text = re.sub(r"\b(?:per|an?|each|every|half|full|whole)\s+\w+", " ", text, flags=re.IGNORECASE)
    return frozenset(_UNITS[w] for w in re.findall(r"[a-zµ]+|[%€£$¥]|°[cf]?", text.lower().replace("_", " ")) if w in _UNITS)


def unit_given(q: Quantity, near: frozenset[tuple[str, float]], far: frozenset[tuple[str, float]], text: str) -> bool:
    """May a number without a unit be read with the unit of ``q``? If units of this sort are named next to it (``near``), or
    else anywhere in the document (``far``), it must be one of them ("All prices in pounds"). ``text``: the passage."""
    if not isinstance(q.value, float | int) or q.raw in ("", "0"):
        return True
    try:
        size = q.value / float(q.raw)
    except ValueError:
        return True
    unit = ("months", 12) if q.kind == "age" else (q.kind, size)
    if unit in _LEFT_OUT and _LEFT_OUT[unit].search(text):
        return True
    money = sort_of(q) == "money"
    for units in (near, far):
        if named := {(k, f) for k, f in units if _SORT.get(k, k) == sort_of(q)}:
            return any(k == q.kind and (money or abs(f - size) < 1e-6 * size) for k, f in named)
    return False


def sort_of(q: Quantity) -> str:
    """The kind without the difference between units: "money", "duration" ..."""
    return _SORT.get(q.kind, q.kind)


def comparable(a: Quantity, b: Quantity) -> bool:
    """Could one have been taken for the other? The same sort of measure, or a number for the same thing."""
    if a.kind or b.kind:
        return sort_of(a) == sort_of(b)
    if is_year(a) or is_year(b):
        return is_year(a) and is_year(b)
    return not a.word or not b.word or a.word == b.word


def _close(a: float | str | Date, b: float | str | Date) -> bool:
    if not isinstance(a, float | int) or not isinstance(b, float | int):
        return a == b
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b))


def same_date(claim: Date, source: Date) -> bool:
    """Compatible: what both of them give agrees, and the claim gives no day that the source lacks."""
    return claim.month == source.month and (claim.day is None or claim.day == source.day) \
        and (claim.year is None or source.year is None or claim.year == source.year)
