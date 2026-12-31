"""pytest plugin: random order of files, and of tests inside of each file, for the OUTER run only (small projects that tests run keep their order).

Run: PYTHONPATH=backend:<this directory> SHUFFLE_SEED=1 python -m pytest -p shuffle_outer <files>
SHUFFLE_MODE=all mixes the tests of all files.
"""
import os
import random


def pytest_collection_modifyitems(session, config, items):
    r = random.Random(os.environ.get("SHUFFLE_SEED", "0"))
    if os.environ.get("SHUFFLE_MODE") == "all":
        r.shuffle(items)
        return
    files = {}
    for i in items:
        files.setdefault(i.location[0], []).append(i)
    names = list(files)
    r.shuffle(names)
    out = []
    for n in names:
        r.shuffle(files[n])
        out += files[n]
    items[:] = out


def pytest_report_header(config):
    return f"order: seed {os.environ.get('SHUFFLE_SEED', '0')}, {os.environ.get('SHUFFLE_MODE', 'by file')}"
