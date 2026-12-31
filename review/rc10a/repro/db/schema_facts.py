"""Prints the tables, foreign keys and what a deletion does to them, derived from a database that the application's migrations make.

    AIRAG_SRC=<repo> python schema_facts.py
"""

from dbcommon import temp_data

import airag.db.migrate as M
from airag.db import Database

with temp_data() as data:
    data.mkdir()
    d = Database(data / "a.db")
    M.migrate(d)
    names = [r[0] for r in d.query("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'chunks_fts_%' AND name NOT LIKE 'sqlite%' ORDER BY 1")]
    keys: dict[str, list[str]] = {}
    without = []
    for t in names:
        fk = d.query(f"PRAGMA foreign_key_list({t})")
        for f in fk:
            keys.setdefault(f"{f['table']} -> {f['on_delete']}", []).append(f"{t}.{f['from']}")
        if not fk:
            without.append(t)
    count = {k: d.scalar("SELECT COUNT(*) FROM sqlite_master WHERE type=? AND sql IS NOT NULL", (k,)) for k in ("index", "trigger")}
    print(f"schema {M.current_version(d)}: {len(names)} tables (without the full-text shadow tables), {sum(map(len, keys.values()))} foreign keys, {count['index']} indexes, {count['trigger']} triggers")
    for k, v in sorted(keys.items()):
        print(f"  deleting {k}: {', '.join(sorted(v))}")
    print(f"  no foreign key: {', '.join(without)}")
    d.close()
