"""pytest plugin: which ``assert all(... for ...)`` in the tests were true because there was nothing to check, and which assert lines never ran?

Run: PYTHONPATH=backend:<this directory> VACUOUS_LOG=out.txt python -m pytest -p vacuous_all <files>
Writes 'path:line' for every call of ``all`` in a file below tests/ that got no element. A line can also have been called with elements elsewhere:
'both' is said then.
"""
import atexit
import builtins
import os
import sys

_all, seen = builtins.all, {}


def counted(it):
    f = sys._getframe(1)
    name = f.f_code.co_filename
    if "/tests/" not in name or "/fixtures/" in name:
        return _all(it)
    n, ok = 0, True
    for x in it:
        n += 1
        if not x:
            ok = False
            break
    seen.setdefault((name.split("/tests/")[1], f.f_lineno), set()).add(n > 0)
    return ok


builtins.all = counted


@atexit.register
def write():
    if path := os.environ.get("VACUOUS_LOG"):
        with open(path, "a") as f:
            for (name, line), what in sorted(seen.items()):
                if False in what:
                    f.write(f"{name}:{line} {'both' if True in what else 'only empty'}\n")
            f.write(f"# {len(seen)} places with all()\n")
