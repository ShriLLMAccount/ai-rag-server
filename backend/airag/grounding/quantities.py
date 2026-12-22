"""Numbers with what they measure or count, dates and weekdays.

"45" is in the source is not enough: the source may say 45 seconds, 45 % or the 45 of another line. A quantity has a
kind (length of time, mass, a currency ...) and a value in the base unit of that kind, so that ``2 weeks`` equals
``14 days`` and ``45 minutes`` does not equal ``45 seconds``. Numbers without a known unit keep the word they count.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass

from .text import STOP, clause_at, plain_numbers, stem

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
    "share": {"% percent": 1}, "celsius": {"°c": 1}, "fahrenheit": {"°f": 1}, "degrees": {"° degree degrees": 1},
    "power": {"w watt watts": 1, "kw kilowatt kilowatts": 1e3, "mw": 1e6}, "voltage": {"v volt volts": 1, "kv": 1e3},
    "energy": {"wh": 1, "kwh": 1e3, "mwh": 1e6}, "current": {"ma": 1e-3, "a amp amps ampere amperes": 1},
    "charge": {"mah": 1e-3, "ah": 1}, "frequency": {"hz": 1, "khz": 1e3, "mhz": 1e6, "ghz": 1e9},
    "pressure": {"bar": 1}, "speed": {"km/h kph": 1, "mph": 1.609344, "knot knots kn": 1.852},
}.items():
    for _names, _factor in _table.items():
        for _name in _names.split():
            _UNITS[_name] = (_kind, _factor)

_FREE = r"(?<![A-Za-z0-9_.])"
_CODE = re.compile(r"(?<![\w])[A-Za-z]+[-_][A-Za-z_-]*\d[\w.-]*|(?<![\w-])[A-Za-z]{2,}\d[\w.-]*")  # HL-4120, SF_317, RS232
_CLOCK = re.compile(_FREE + r"(\d{1,2})(?:[:.](\d\d))?\s?([ap])\.?\s?m\b\.?|" + _FREE
                    + r"(\d{1,2}):(\d\d)(?::\d\d)?(?![\d:])|\b(noon|midnight)\b", re.IGNORECASE)
_MULTI = re.compile(_FREE + r"v?\d+(?:\.\d+){2,}|" + _FREE + r"\d+(?:[:/-]\d+)+(?![A-Za-z0-9_])")
_NUMBER = re.compile(r"(?P<cur>[€£$¥])?\s?(?P<sign>(?<![\w.,)\]%°-])[-−](?=\d))?" + _FREE.replace("(?<!", "(?<!") +
                     r"(?P<n>\d+(?:\.\d+)?)(?:\s?(?P<scale>k|thousand|million|bn|billion)(?![A-Za-z0-9_]))?"
                     r"(?P<sep>[\s-]?\s?)(?P<unit>%|per cent\b|km/h|°\s?[CF]?|[€£$¥]|[A-Za-zµ]+)?", re.IGNORECASE)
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
    clause: str = ""     # the part of the sentence it stands in
    left: tuple[str, ...] = ()   # up to two content words before it in that part, nearest first
    right: tuple[str, ...] = ()  # the same after it


def _canon(x: float) -> str:
    return str(int(x)) if x == int(x) and abs(x) < 1e15 else f"{x:.10g}"


UNIT = "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True))
# Digits that belong to a name ("HL-4120", "Skerry 14") are no quantities; as superscripts they are not matched as digits.
_HIDE, _SHOW = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"), str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def hide_digits(m: re.Match[str]) -> str:
    return m.group(0).translate(_HIDE)


def _around(text: str, start: int, end: int) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    shift = max(0, start - 160)  # a window: generated text can be one endless clause
    a, b = (x + shift for x in clause_at(text[shift:end + 160], start - shift))
    clause = text[a:b]
    before, after = ([stem(w) for w in re.findall(r"[^\W\d_]{3,}", x.translate(_SHOW)) if w.lower() not in STOP and w.lower() not in _UNITS]
                     for x in (text[a:start].replace("_", " "), text[end:b]))
    return clause.translate(_SHOW), tuple(before[::-1][:2]), tuple(after[:2])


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
        out.append(Quantity(Date(year, month, day), "date", "", " ".join(m.group(0).split()), False, *_around(text, *m.span())))
        return " \x00 "

    return out, _DATE.sub(take, text)


@functools.lru_cache(maxsize=16384)
def weekdays(text: str) -> frozenset[int]:
    """0..6; "Monday to Friday" and "Mon-Fri" name every day between them."""
    found = [(m.start(), m.end(), next(i for i, d in enumerate(_DAYS) if d.startswith(m.group(1).lower()[:3])))
             for m in _WEEKDAY.finditer(text) if m.group(0)[0].isupper()]
    out = {d for _, _, d in found}
    for (_, e, a), (s, _, b) in zip(found, found[1:], strict=False):
        if re.fullmatch(r"\s*(?:to|until|till|through|-|–)\s*", text[e:s]):
            out |= {(a + i) % 7 for i in range((b - a) % 7 + 1)}
    return frozenset(out)


@functools.lru_cache(maxsize=16384)
def quantities(text: str, hint: str = "") -> tuple[Quantity, ...]:
    """Every number and date in ``text``. ``hint``: a column header that can name the unit ("Length (m)")."""
    out, t = _dates(plain_numbers(_CODE.sub(hide_digits, text)))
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
        out.append(Quantity(float(minutes), "clock", "", f"{minutes // 60}:{minutes % 60:02d}", False, *_around(m.string, *m.span())))
        return " \x00 "

    def multi(m: re.Match[str]) -> str:
        parts = re.split(r"[-/]", m.group(0))
        if len(parts) == 2 and "-" in m.group(0) and len(parts[0]) < 4:   # a range: both ends keep the unit after it
            return f"{parts[0]} \x00 {parts[1]}"
        raw = m.group(0).lstrip("v")
        out.append(Quantity(raw.replace("-", "/"), "text", "", raw, False, *_around(m.string, *m.span())))
        return " \x00 "

    t = _MULTI.sub(multi, _CLOCK.sub(clock, t))
    after_range: dict[int, tuple[str, float]] = {}
    for m in reversed(list(_NUMBER.finditer(t))):
        x = float(m.group("n")) * (_SCALE[m.group("scale").lower()] if m.group("scale") else 1)
        if m.group("sign"):
            x = -x
        word = (m.group("cur") or m.group("unit") or "").lower().replace(" ", "").replace("percent", "%")
        unit = _UNITS.get(word)
        if unit is None and re.match(r"\s*\x00\s*\d", t[m.end():]):
            unit = after_range.get(1)  # "10-12 days"
        after_range = {1: unit} if unit else {}
        if unit is None and (key := _KEY_UNIT.search(t[max(0, m.start("n") - 40):m.start("n")])):
            unit = _UNITS.get(key.group(1).lower())
        unit = unit or default
        around = _around(t, m.start("n"), max(m.end("n"), m.end("scale")))
        if unit:
            out.append(Quantity(round(x * unit[1], 9), unit[0], "", _canon(x), False, *around))
            continue
        counted = word if word.isalpha() and word not in STOP and word not in _NOT_COUNTED and m.group("sep") is not None else ""
        before = re.search(r"([A-Za-z]+)[\s\"'`]*(?:[:=]\s*[\"']?|\s)$", t[max(0, m.start() - 40):m.start()]) if not counted else None
        label = counted or (before.group(1).lower() if before and before.group(1).lower() not in STOP else "")
        out.append(Quantity(x, "", stem(label) if label else "", _canon(x), False, *around))
    for m in _ONE.finditer(t):
        w = m.group("unit").lower()
        kind, factor = _UNITS.get(w, ("", 1.0))
        if kind or (w not in STOP and w not in _NOT_COUNTED):
            out.append(Quantity(factor, kind, "" if kind else stem(w), "1", not kind, *_around(t, m.start(), m.start() + 3)))
    return tuple(out)


def _hint_unit(hint: str) -> tuple[str, float] | None:
    """The unit in "Length (m)", "Price in EUR", "Weight kg"; a bare word such as "Day" is a name, not a unit."""
    for w in re.findall(r"[([]\s*([^)\]]+?)\s*[)\]]|\bin\s+([A-Za-z%€£$]+)\s*$|\s([a-zµ%€£$]{1,3})\s*$", hint):
        unit = _UNITS.get(next(x for x in w if x).lower())
        if unit:
            return unit
    return None


def is_year(q: Quantity) -> bool:
    return q.kind == "" and isinstance(q.value, float) and 1900 <= q.value <= 2099 and q.value == int(q.value)


def same(claim: Quantity, source: Quantity, source_terms: frozenset[str] = frozenset()) -> bool:
    """Is the claimed quantity the one in the source? If only one of them has a unit, the numbers must agree and the
    claim must not count something else ("12 impellers" is not the 12 of "12 mm bore")."""
    if isinstance(claim.value, Date) and isinstance(source.value, Date):
        return same_date(claim.value, source.value)
    if claim.kind and source.kind:
        if {claim.kind, source.kind} <= {"celsius", "fahrenheit", "degrees"} and "degrees" in (claim.kind, source.kind):
            return claim.value == source.value
        return claim.kind == source.kind and _close(claim.value, source.value)
    if claim.raw != source.raw:
        return False
    return not (source.kind and not claim.kind and claim.word and claim.word not in source_terms)


def comparable(a: Quantity, b: Quantity) -> bool:
    """Could one have been taken for the other? Same kind, or a number for the same thing."""
    if a.kind or b.kind:
        return a.kind == b.kind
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
