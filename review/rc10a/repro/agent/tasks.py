"""Eight small invented coding tasks for the review. For each: the project, the words of the task, scripted answers (right, right for the
visible tests only, broken syntax, an edit that does not apply) and acceptance tests that are never part of the project.

    python tasks.py     # proves the tasks: hidden tests fail before the change and with the incomplete one, pass with the right one
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

CMD = "python -m pytest -v --tb=short -p no:cacheprovider --continue-on-collection-errors"


@dataclass
class Task:
    id: str
    kind: str                       # kind of the assistant: bugfix, feature, refactor, tests
    request: str
    project: dict[str, str]
    hidden: dict[str, str]
    right: dict[str, str]           # complete new text of the changed files
    partial: dict[str, str]         # passes the visible tests, fails the hidden ones
    plan_files: list[str] = field(default_factory=list)


def lines(*x: str) -> str:
    return "\n".join(x) + "\n"


# 1 -- bug fix ------------------------------------------------------------------------------------------------------------
SHIFT = '''"""Opening times of the climbing hall."""


def minutes(text):
    """"07:30" -> 450"""
    hours, mins = text.split(":")
    return int(hours) * 60 + int(mins)


def open_for(start, end):
    """How many minutes the hall is open."""
    return minutes(end) - minutes(start)


def label(start, end):
    total = open_for(start, end)
    return f"{total // 60} h {total % 60} min"
'''
T1 = Task(
    "t1-bugfix", "bugfix",
    "The hall sometimes closes after midnight, and then `open_for` in hall/times.py returns a negative number. Please correct it: "
    "`open_for(\"18:00\", \"01:30\")` is 450. If both times are the same, the hall is open for the whole day, that is 1440 minutes.",
    {"hall/__init__.py": "", "hall/times.py": SHIFT,
     "tests/test_times.py": 'from hall.times import label, open_for\n\n\ndef test_same_day():\n    assert open_for("09:00", "17:30") == 510\n\n\n'
                            'def test_after_midnight():\n    assert open_for("18:00", "01:30") == 450\n\n\ndef test_label():\n    assert label("09:00", "17:30") == "8 h 30 min"\n'},
    {"test_h1.py": 'import pytest\nfrom hall.times import label, open_for\n\n\n@pytest.mark.parametrize(("a", "b", "n"), [("18:00", "01:30", 450), ("23:59", "00:00", 1),'
                   ' ("00:00", "23:59", 1439), ("09:00", "17:30", 510)])\ndef test_values(a, b, n):\n    assert open_for(a, b) == n\n\n\n'
                   'def test_whole_day():\n    assert open_for("08:00", "08:00") == 1440\n    assert open_for("00:00", "00:00") == 1440\n\n\ndef test_label_whole_day():\n    assert label("08:00", "08:00") == "24 h 0 min"\n'},
    {"hall/times.py": SHIFT.replace("return minutes(end) - minutes(start)", "return (minutes(end) - minutes(start)) % 1440 or 1440")},
    {"hall/times.py": SHIFT.replace("return minutes(end) - minutes(start)", "return (minutes(end) - minutes(start)) % 1440")},
    ["hall/times.py"])

# 2 -- small feature ------------------------------------------------------------------------------------------------------
YARN = '''"""How much wool a pattern needs."""


def metres_for(rows, stitches, per_stitch=0.02):
    """Length of yarn for a flat piece."""
    return rows * stitches * per_stitch
'''
T2 = Task(
    "t2-feature", "feature",
    "Add a function `balls_needed(metres, per_ball, spare=0)` to knit/yarn.py. It returns the whole number of balls that has to be bought: "
    "`balls_needed(410, 100)` is 5. `spare` is a percentage that is added to the length before rounding up. "
    "It must raise `ValueError` if `per_ball` is not greater than 0 or if `metres` or `spare` is negative.",
    {"knit/__init__.py": "", "knit/yarn.py": YARN,
     "tests/test_yarn.py": "from knit.yarn import metres_for\n\n\ndef test_metres():\n    assert metres_for(10, 50) == 10\n"},
    {"test_h2.py": "import pytest\nfrom knit.yarn import balls_needed, metres_for\n\n\n@pytest.mark.parametrize((\"a\", \"n\"), [((410, 100), 5), ((400, 100), 4), ((0, 50), 0), ((400, 100, 10), 5), ((100, 110, 10), 1), ((1, 100), 1)])\n"
                   "def test_values(a, n):\n    got = balls_needed(*a)\n    assert got == n and isinstance(got, int)\n\n\n@pytest.mark.parametrize(\"a\", [(10, 0), (10, -1), (-1, 100), (10, 100, -5)])\n"
                   "def test_refused(a):\n    with pytest.raises(ValueError):\n        balls_needed(*a)\n\n\ndef test_old():\n    assert metres_for(10, 50) == 10\n"},
    {"knit/yarn.py": '"""How much wool a pattern needs."""\n\nfrom fractions import Fraction\nfrom math import ceil\n' + YARN.split('"""\n', 1)[1].replace("\n\n\ndef", "\n\n\ndef", 1)
     + '\n\ndef balls_needed(metres, per_ball, spare=0):\n    """Whole balls to buy; ``spare`` is a percentage on top of the length."""\n    if per_ball <= 0 or metres < 0 or spare < 0:\n'
       '        raise ValueError("per_ball must be positive, metres and spare must not be negative")\n    return ceil(Fraction(metres) * (100 + Fraction(spare)) / 100 / Fraction(per_ball))\n'},
    {"knit/yarn.py": '"""How much wool a pattern needs."""\n\nfrom math import ceil\n' + YARN.split('"""\n', 1)[1]
     + '\n\ndef balls_needed(metres, per_ball, spare=0):\n    """Whole balls to buy."""\n    return ceil(metres / per_ball) + spare\n'},
    ["knit/yarn.py"])

# 3 -- a change in two files ------------------------------------------------------------------------------------------------
RATES = '''"""Prices of parcels, in cents."""

ZONES = {"home": 450, "near": 790, "far": 1490}


def price(zone, grams):
    """Base price of the zone, and 100 for each started kilogram above the first."""
    base = ZONES[zone]
    extra = max(0, grams - 1000)
    return base + 100 * -(-extra // 1000)
'''
DESK = '''"""The counter: from an order to the line on the receipt."""

from parcel.rates import price


def receipt(order):
    """``order``: a dict with ``zone`` and ``grams``."""
    cents = price(order["zone"], order["grams"])
    return f"{order['zone']} {order['grams']} g: {cents // 100}.{cents % 100:02d}"
'''
T3 = Task(
    "t3-two-files", "feature",
    "Parcels can be sent by express. Give `price` in parcel/rates.py an optional parameter `express` (default False): express costs half as much again as the normal price, rounded up to whole cents. "
    "`receipt` in parcel/desk.py must use it if the order has a true value under `express`, and then the line ends with ` express`. "
    "Orders without `express` give the same line as before.",
    {"parcel/__init__.py": "", "parcel/rates.py": RATES, "parcel/desk.py": DESK,
     "tests/test_parcel.py": 'from parcel.desk import receipt\nfrom parcel.rates import price\n\n\ndef test_price():\n    assert price("home", 900) == 450\n    assert price("far", 2100) == 1690\n\n\n'
                             'def test_receipt():\n    assert receipt({"zone": "near", "grams": 500}) == "near 500 g: 7.90"\n'},
    {"test_h3.py": 'import parcel.rates as rates\nfrom parcel.desk import receipt\nfrom parcel.rates import price\n\n\ndef test_price():\n    assert price("home", 900, express=True) == 675\n    assert price("home", 900) == 450\n'
                   '    assert price("far", 2100, True) == 2535\n\n\ndef test_rounded_up(monkeypatch):\n    monkeypatch.setitem(rates.ZONES, "odd", 451)\n    got = price("odd", 1, express=True)\n    assert got == 677 and isinstance(got, int)\n\n\n'
                   'def test_receipt():\n    assert receipt({"zone": "near", "grams": 500, "express": True}) == "near 500 g: 11.85 express"\n    assert receipt({"zone": "near", "grams": 500, "express": False}) == "near 500 g: 7.90"\n'
                   '    assert receipt({"zone": "near", "grams": 500}) == "near 500 g: 7.90"\n'},
    {"parcel/rates.py": RATES.replace("def price(zone, grams):", "def price(zone, grams, express=False):").replace("above the first.\"\"\"", "above the first; express costs half as much again.\"\"\"")
     .replace("    return base + 100 * -(-extra // 1000)", "    normal = base + 100 * -(-extra // 1000)\n    return -(-normal * 3 // 2) if express else normal"),
     "parcel/desk.py": DESK.replace("    cents = price(order[\"zone\"], order[\"grams\"])\n    return f\"{order['zone']} {order['grams']} g: {cents // 100}.{cents % 100:02d}\"",
                                    "    express = bool(order.get(\"express\"))\n    cents = price(order[\"zone\"], order[\"grams\"], express=express)\n    line = f\"{order['zone']} {order['grams']} g: {cents // 100}.{cents % 100:02d}\"\n    return line + \" express\" if express else line")},
    {"parcel/rates.py": RATES.replace("def price(zone, grams):", "def price(zone, grams, express=False):").replace("    return base + 100 * -(-extra // 1000)", "    normal = base + 100 * -(-extra // 1000)\n    return normal * 3 // 2 if express else normal")},
    ["parcel/rates.py", "parcel/desk.py"])

# 4 -- refactoring ----------------------------------------------------------------------------------------------------------
CHOIR = '''"""Lists of singers."""


def by_voice(singers, voice):
    """Names of one voice, tidy and sorted."""
    out = []
    for s in singers:
        if s["voice"] == voice:
            name = " ".join(s["name"].split())
            if name:
                out.append(name.title())
    return sorted(out)


def everybody(singers):
    """All names, tidy and sorted."""
    out = []
    for s in singers:
        name = " ".join(s["name"].split())
        if name:
            out.append(name.title())
    return sorted(out)


def badge(singer):
    """What is printed on a badge."""
    name = " ".join(singer["name"].split())
    if not name:
        return "GUEST"
    return f"{name.title()} ({singer['voice']})"
'''
CHOIR_NEW = '''"""Lists of singers."""


def tidy(name):
    """A name with single spaces and capital letters; empty if there is none."""
    return " ".join(name.split()).title()


def by_voice(singers, voice):
    """Names of one voice, tidy and sorted."""
    return sorted(name for s in singers if s["voice"] == voice and (name := tidy(s["name"])))


def everybody(singers):
    """All names, tidy and sorted."""
    return sorted(name for s in singers if (name := tidy(s["name"])))


def badge(singer):
    """What is printed on a badge."""
    name = tidy(singer["name"])
    if not name:
        return "GUEST"
    return f"{name} ({singer['voice']})"
'''
T4 = Task(
    "t4-refactoring", "refactor",
    "`by_voice`, `everybody` and `badge` in choir/roster.py clean up a name in the same way, each with its own copy of the code. Move that into one function `tidy(name)` in the same file and use it in all three. "
    "The behaviour of the three functions must not change.",
    {"choir/__init__.py": "", "choir/roster.py": CHOIR,
     "tests/test_roster.py": 'from choir.roster import badge, by_voice, everybody\n\nS = [{"name": "  ada  berg", "voice": "alto"}, {"name": "carl DAHL", "voice": "bass"}]\n\n\ndef test_all():\n    assert everybody(S) == ["Ada Berg", "Carl Dahl"]\n    assert by_voice(S, "bass") == ["Carl Dahl"]\n    assert badge(S[0]) == "Ada Berg (alto)"\n'},
    {"test_h4.py": 'import ast\nfrom pathlib import Path\n\nimport choir.roster as r\n\nS = [{"name": "  ada  berg", "voice": "alto"}, {"name": "   ", "voice": "alto"}, {"name": "carl DAHL", "voice": "bass"}, {"name": "", "voice": "bass"}]\n\n\n'
                   'def test_behaviour():\n    assert r.everybody(S) == ["Ada Berg", "Carl Dahl"]\n    assert r.by_voice(S, "alto") == ["Ada Berg"] and r.by_voice(S, "bass") == ["Carl Dahl"]\n    assert r.badge(S[0]) == "Ada Berg (alto)" and r.badge(S[1]) == "GUEST"\n\n\n'
                   'def test_one_place():\n    tree = ast.parse(Path(r.__file__).read_text())\n    f = {n.name: ast.unparse(n) for n in tree.body if isinstance(n, ast.FunctionDef)}\n    assert "tidy" in f and r.tidy("  ada  berg") == "Ada Berg"\n    assert all("tidy(" in f[n] and ".split()" not in f[n] for n in ("by_voice", "everybody", "badge"))\n'},
    {"choir/roster.py": CHOIR_NEW},
    {"choir/roster.py": CHOIR_NEW.replace('return sorted(name for s in singers if (name := tidy(s["name"])))', 'return sorted(tidy(s["name"]) for s in singers)')},
    ["choir/roster.py"])

# 5 -- error handling -------------------------------------------------------------------------------------------------------
READER = '''"""Water levels from a text file: one line for each reading, ``time;centimetres``."""


def read_levels(path):
    """A list of (time, level)."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            time, level = line.strip().split(";")
            out.append((time, int(level)))
    return out
'''
T5 = Task(
    "t5-errors", "feature",
    "`read_levels` in tide/reader.py stops with a confusing error if something is wrong with the file. Add an exception class `LevelError` (a subclass of `ValueError`) to the same file. "
    "A line that cannot be read must raise `LevelError`, and its message must contain the number of the line, counted from 1. Empty lines are skipped, but they count. "
    "A file that does not exist must raise `LevelError` as well, with the path in the message.",
    {"tide/__init__.py": "", "tide/reader.py": READER,
     "tests/test_reader.py": 'from tide.reader import read_levels\n\n\ndef test_read(tmp_path):\n    p = tmp_path / "a.txt"\n    p.write_text("06:00;120\\n12:00;-15\\n")\n    assert read_levels(p) == [("06:00", 120), ("12:00", -15)]\n'},
    {"test_h5.py": 'import pytest\nfrom tide.reader import LevelError, read_levels\n\n\ndef put(tmp_path, text):\n    p = tmp_path / "levels.txt"\n    p.write_text(text)\n    return p\n\n\ndef test_good(tmp_path):\n    assert read_levels(put(tmp_path, "06:00;120\\n\\n12:00;-15\\n")) == [("06:00", 120), ("12:00", -15)]\n\n\n'
                   '@pytest.mark.parametrize("bad", ["06:00", "06:00;high", "06:00;1;2"])\ndef test_line(tmp_path, bad):\n    with pytest.raises(LevelError, match="3"):\n        read_levels(put(tmp_path, f"05:00;11\\n\\n{bad}\\n"))\n\n\n'
                   'def test_missing(tmp_path):\n    with pytest.raises(LevelError, match="nothere"):\n        read_levels(tmp_path / "nothere.txt")\n\n\ndef test_kind():\n    assert issubclass(LevelError, ValueError)\n'},
    {"tide/reader.py": '''"""Water levels from a text file: one line for each reading, ``time;centimetres``."""


class LevelError(ValueError):
    """The file cannot be read."""


def read_levels(path):
    """A list of (time, level)."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError as exc:
        raise LevelError(f"there is no file {path}") from exc
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            time, level = line.strip().split(";")
            out.append((time, int(level)))
        except ValueError as exc:
            raise LevelError(f"line {number} cannot be read: {line.strip()!r}") from exc
    return out
'''},
    {"tide/reader.py": '''"""Water levels from a text file: one line for each reading, ``time;centimetres``."""


class LevelError(ValueError):
    """The file cannot be read."""


def read_levels(path):
    """A list of (time, level)."""
    out = []
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f):
            if not line.strip():
                continue
            try:
                time, level = line.strip().split(";")
                out.append((time, int(level)))
            except ValueError as exc:
                raise LevelError(f"line {number} cannot be read") from exc
    return out
'''},
    ["tide/reader.py"])

# 6 -- additional tests -----------------------------------------------------------------------------------------------------
OVEN = '''"""Temperatures of the bakery."""


def to_celsius(fahrenheit):
    """Rounded to whole degrees."""
    return round((fahrenheit - 32) * 5 / 9)


def level(celsius):
    """How hot the oven is: "cold" below 100, "warm" up to and including 180, else "hot"."""
    if celsius < 100:
        return "cold"
    if celsius <= 180:
        return "warm"
    return "hot"
'''
T6 = Task(
    "t6-tests", "tests",
    "`level` in bakery/oven.py has no tests. Write them in tests/test_oven.py next to the one that is there. They must cover all three results and both limits, 100 and 180. Do not change bakery/oven.py.",
    {"bakery/__init__.py": "", "bakery/oven.py": OVEN,
     "tests/test_oven.py": "from bakery.oven import to_celsius\n\n\ndef test_celsius():\n    assert to_celsius(212) == 100\n"},
    {"test_h6.py": 'import os\nimport subprocess\nimport sys\nfrom pathlib import Path\n\nimport pytest\n\nROOT = Path(__file__).resolve().parents[1]\nOVEN = (ROOT / "bakery/oven.py").read_text()\n\n\ndef own(tmp_path, text):\n    (tmp_path / "bakery").mkdir()\n    (tmp_path / "tests").mkdir()\n'
                   '    (tmp_path / "bakery/__init__.py").write_text("")\n    (tmp_path / "bakery/oven.py").write_text(text)\n    (tmp_path / "tests/test_oven.py").write_text((ROOT / "tests/test_oven.py").read_text())\n'
                   '    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp_path, env={**os.environ, "PYTHONPATH": ".", "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True).returncode\n\n\n'
                   'def test_program_unchanged():\n    assert "if celsius < 100:" in OVEN and "if celsius <= 180:" in OVEN\n\n\ndef test_they_pass(tmp_path):\n    assert own(tmp_path, OVEN) == 0\n\n\n'
                   '@pytest.mark.parametrize(("a", "b"), [("celsius < 100", "celsius <= 100"), ("celsius <= 180", "celsius < 180"), (\'"cold"\\n\', \'"warm"\\n\'), (\'return "hot"\', \'return "warm"\'), ("celsius < 100", "celsius < 99"), ("celsius <= 180", "celsius <= 181")])\n'
                   'def test_mistakes_are_found(tmp_path, a, b):\n    changed = OVEN.replace(a, b, 1)\n    assert changed != OVEN and own(tmp_path, changed) == 1\n'},
    {"tests/test_oven.py": 'import pytest\n\nfrom bakery.oven import level, to_celsius\n\n\ndef test_celsius():\n    assert to_celsius(212) == 100\n\n\n@pytest.mark.parametrize(("celsius", "name"), [(20, "cold"), (99, "cold"), (100, "warm"), (180, "warm"), (181, "hot"), (250, "hot")])\ndef test_level(celsius, name):\n    assert level(celsius) == name\n'},
    {"tests/test_oven.py": 'from bakery.oven import level, to_celsius\n\n\ndef test_celsius():\n    assert to_celsius(212) == 100\n\n\ndef test_level():\n    assert level(20) == "cold"\n    assert level(150) == "warm"\n    assert level(250) == "hot"\n'},
    ["tests/test_oven.py"])

# 7 -- a new field in two files, old data stays readable ----------------------------------------------------------------------
KILN = '''"""A firing of the pottery."""

from dataclasses import dataclass


@dataclass
class Firing:
    name: str
    peak: int
'''
STORE = '''"""Firings as JSON."""

import json

from pottery.kiln import Firing


def dump(firings):
    return json.dumps([{"name": f.name, "peak": f.peak} for f in firings])


def load(text):
    return [Firing(d["name"], d["peak"]) for d in json.loads(text)]
'''
T7 = Task(
    "t7-compatibility", "feature",
    "A firing needs a field `glaze` (text, default \"\") in pottery/kiln.py. `dump` in pottery/store.py must write it and `load` must read it. Files that were written before this change have no glaze and must still be readable; it is then \"\".",
    {"pottery/__init__.py": "", "pottery/kiln.py": KILN, "pottery/store.py": STORE,
     "tests/test_store.py": 'from pottery.kiln import Firing\nfrom pottery.store import dump, load\n\n\ndef test_round_trip():\n    f = [Firing("bowls", 1240)]\n    assert load(dump(f)) == f\n'},
    {"test_h7.py": 'import json\n\nfrom pottery.kiln import Firing\nfrom pottery.store import dump, load\n\n\ndef test_default():\n    assert Firing("a", 1).glaze == ""\n\n\ndef test_round_trip():\n    f = [Firing("bowls", 1240, "ash"), Firing("cups", 1000)]\n    assert load(dump(f)) == f and json.loads(dump(f))[0]["glaze"] == "ash"\n\n\n'
                   'def test_old_file():\n    assert load(\'[{"name": "a", "peak": 900}]\') == [Firing("a", 900, "")]\n'},
    {"pottery/kiln.py": KILN + '    glaze: str = ""\n',
     "pottery/store.py": STORE.replace('"peak": f.peak}', '"peak": f.peak, "glaze": f.glaze}').replace('Firing(d["name"], d["peak"])', 'Firing(d["name"], d["peak"], d.get("glaze", ""))')},
    {"pottery/kiln.py": KILN + '    glaze: str = ""\n',
     "pottery/store.py": STORE.replace('"peak": f.peak}', '"peak": f.peak, "glaze": f.glaze}').replace('Firing(d["name"], d["peak"])', 'Firing(d["name"], d["peak"], d["glaze"])')},
    ["pottery/kiln.py", "pottery/store.py"])

# 8 -- a small change in a long file -----------------------------------------------------------------------------------------
_MANY = "\n\n".join(f'def sign_{i}(name):\n    """Text of sign number {i}."""\n    text = f"{{name}} {i}"\n    return text.strip()\n' for i in range(1, 61))
SIGNS = f'"""Signs along the trail."""\n\n\n{_MANY}\n\ndef distance(metres):\n    """The distance as it is written on a sign."""\n    if metres < 1000:\n        return f"{{metres}} m"\n    return f"{{metres / 1000}} km"\n'
T8 = Task(
    "t8-long-file", "bugfix",
    "`distance` in trail/signs.py writes long numbers such as `1.234 km`. From 1000 metres on, the sign must show kilometres with exactly one decimal place: `distance(1234)` is `1.2 km` and `distance(2000)` is `2.0 km`. "
    "999.6 metres and more would be `1000 m` when rounded, so metres are rounded to whole numbers first: `distance(999.6)` is `1.0 km` and `distance(12.4)` is `12 m`.",
    {"trail/__init__.py": "", "trail/signs.py": SIGNS,
     "tests/test_signs.py": 'from trail.signs import distance, sign_7\n\n\ndef test_metres():\n    assert distance(250) == "250 m"\n\n\ndef test_km():\n    assert distance(1234) == "1.2 km"\n\n\ndef test_sign():\n    assert sign_7("Hut") == "Hut 7"\n'},
    {"test_h8.py": 'import pytest\nimport trail.signs as s\n\n\n@pytest.mark.parametrize(("m", "t"), [(250, "250 m"), (999, "999 m"), (1000, "1.0 km"), (1234, "1.2 km"), (2000, "2.0 km"), (999.6, "1.0 km"), (12.4, "12 m")])\ndef test_values(m, t):\n    assert s.distance(m) == t\n\n\ndef test_the_rest_is_there():\n    assert all(getattr(s, f"sign_{i}")("x") == f"x {i}" for i in range(1, 61))\n'},
    {"trail/signs.py": SIGNS.replace('    if metres < 1000:\n        return f"{metres} m"\n    return f"{metres / 1000} km"', '    metres = round(metres)\n    if metres < 1000:\n        return f"{metres} m"\n    return f"{metres / 1000:.1f} km"')},
    {"trail/signs.py": SIGNS.replace('return f"{metres / 1000} km"', 'return f"{metres / 1000:.1f} km"')},
    ["trail/signs.py"])

TASKS = [T1, T2, T3, T4, T5, T6, T7, T8]


# -- scripted answers --------------------------------------------------------------------------------------------------------
def edit_block(path: str, old: str, new: str) -> str:
    """The smallest piece of whole lines that differs, with enough of what stands before it to be found once."""
    a, b = old.split("\n"), new.split("\n")
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[-1 - j] == b[-1 - j]:
        j += 1
    while i and old.count("\n".join(a[i:len(a) - j])) != 1:
        i -= 1
    return f"<<<EDIT {path}\n<<<<<<< SEARCH\n" + "\n".join(a[i:len(a) - j]) + "\n=======\n" + "\n".join(b[i:len(b) - j]) + "\n>>>>>>> REPLACE\nEDIT>>>\n"


def answer(t: Task, new: dict[str, str], summary: str = "The change that the task asks for.") -> str:
    out = f"SUMMARY: {summary}\n"
    for path, text in new.items():
        old = t.project.get(path)
        out += edit_block(path, old, text) if old and old.count("\n") > 160 else f"<<<FILE {path}\n{text}FILE>>>\n"
    return out


def broken(t: Task) -> str:
    """Right, but the last file does not parse."""
    path, text = list(t.right.items())[-1]
    return f"SUMMARY: The change.\n<<<FILE {path}\n{text}\n\ndef oops(:\n    return\nFILE>>>\n"


def no_place(t: Task) -> str:
    """An edit for lines that are not in the file."""
    path = next(iter(t.right))
    return f"SUMMARY: The change.\n<<<EDIT {path}\n<<<<<<< SEARCH\n    result = compute_everything(values)\n    return result\n=======\n    return 1\n>>>>>>> REPLACE\nEDIT>>>\n"


# -- judging ------------------------------------------------------------------------------------------------------------------
def run_tests(files: dict[str, str], folder: str, extra: dict[str, str] | None = None) -> tuple[int, str]:
    """For the reviewer's own texts and for answers of a script. Results of a real model: see real_model_tasks.py."""
    with tempfile.TemporaryDirectory(prefix="judge-") as tmp:
        for rel, text in {**files, **{f"{folder}/{k}": v for k, v in (extra or {}).items()}}.items():
            p = Path(tmp) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", folder], cwd=tmp, capture_output=True, text=True, timeout=60,
                           env={"PATH": os.environ["PATH"], "PYTHONPATH": ".", "PYTHONDONTWRITEBYTECODE": "1", "HOME": tmp})
        return r.returncode, r.stdout + r.stderr


def accepted(files: dict[str, str], t: Task) -> bool:
    return run_tests(files, "_accept", t.hidden)[0] == 0


if __name__ == "__main__":
    ok = True
    for t in TASKS:
        found = {"hidden before": accepted(t.project, t), "hidden right": accepted({**t.project, **t.right}, t), "hidden partial": accepted({**t.project, **t.partial}, t),
                 "visible right": run_tests({**t.project, **t.right}, "tests")[0] == 0, "visible partial": run_tests({**t.project, **t.partial}, "tests")[0] == 0}
        want = {"hidden before": False, "hidden right": True, "hidden partial": False, "visible right": True, "visible partial": True}
        ok &= found == want
        print(t.id, "ok" if found == want else {k: v for k, v in found.items() if v != want[k]})
    raise SystemExit(not ok)
