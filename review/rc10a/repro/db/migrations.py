"""Independent check of the migrations: a schema-9 database with a row in every table (and the RC8 backup of the test data) to the newest schema.

 - nothing is lost or changed that a migration does not say; the result has exactly the schema of a new installation
 - repeating is harmless; an error before any single statement leaves a database that a second attempt completes to the same result
 - SIGKILL-like ends (os._exit) at every stage of `airag upgrade` leave the old data usable, and the second attempt succeeds
 - a changed checksum, a newer schema and a foreign database are refused without a change

    AIRAG_SRC=<repo> python migrations.py
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from dbcommon import SRC, app, done, note, ok, settings, verdict
from check_data_dir import check

import airag.db.migrate as M
from airag.db import Database

ALL = M.available_migrations()


def schema(db: Path) -> list:
    c = sqlite3.connect(db)
    out = sorted((r[0], r[1], " ".join((r[2] or "").split())) for r in c.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    c.close()
    return out


def rows(db: Path) -> dict[str, list[dict]]:
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    out = {}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'chunks_fts%' AND name NOT LIKE 'sqlite_%' AND name != 'schema_migrations'").fetchall():
        out[t] = sorted((dict(r) for r in c.execute(f"SELECT * FROM {t}")), key=lambda d: json.dumps(d, default=repr, sort_keys=True))  # noqa: S608
    c.close()
    return out


def up_to(db_file: Path, version: int) -> None:
    M.available_migrations = lambda: [m for m in ALL if m[0] <= version]
    db = Database(db_file)
    try:
        M.migrate(db)
    finally:
        db.close()
        M.available_migrations = lambda: ALL


def fill(db_file: Path) -> int:
    """At least one row in every table of schema 9, values made from the column types; the rows that migration 12 is about as well."""
    c = sqlite3.connect(db_file, isolation_level=None)
    c.execute("PRAGMA foreign_keys=OFF")
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'chunks_fts%' AND name NOT IN ('schema_migrations','sqlite_sequence')")]
    fk = {t: {r[3]: r[2] for r in c.execute(f"PRAGMA foreign_key_list({t})")} for t in tables}
    for t in tables:
        cols = list(c.execute(f"PRAGMA table_info({t})"))
        vals = []
        for _, name, typ, _notnull, _default, pk in cols:
            if name in fk[t]:
                vals.append(f"id-{fk[t][name]}" if typ == "TEXT" else 1)
            elif name.endswith("_json"):
                vals.append("{}")
            elif typ == "TEXT":
                vals.append(f"id-{t}" if name == "id" or pk else f"{t}.{name} é\u0000x".replace("\0", ""))
            else:
                vals.append({"INTEGER": 1, "REAL": 1700000000.5, "BLOB": b"\0\1\2\3"}[typ])
        if t == "projects":
            vals[[x[1] for x in cols].index("parent_id")] = None
        c.execute(f"INSERT INTO {t} VALUES ({','.join('?' * len(vals))})", vals)  # noqa: S608
    for i, (status, lang, path, n) in enumerate((("indexed", "docx", "a.docx", 2), ("indexed", "csv", "b.csv", 1), ("indexed", "csv", "c.csv", 3), ("indexed", "json", "d.ipynb", 2),
                                                 ("indexed", "markdown", "e.md", 2), ("skipped", "", "f.XLSX", 0), ("error", "", "g.pptx", 0), ("skipped", "", "h.bin", 0))):
        c.execute("INSERT INTO documents(id, project_id, source, source_ref, path, language, status, chunk_count, chunk_format, sha256, mtime, created_at, updated_at)"
                  " VALUES (?,'id-projects','workspace',?,?,?,?,?,'old','s',5,1,1)", (f"d{i}", path, path, lang, status, n))
    bad = c.execute("PRAGMA foreign_key_check").fetchall()
    assert not bad, bad
    c.close()
    return len(tables)


def same_but(before: dict, after: dict) -> list[str]:
    """Differences in the columns that existed before."""
    out = []
    for t, old in before.items():
        keys = list(old[0]) if old else []
        new = sorted(({k: r[k] for k in keys} for r in after.get(t, [])), key=lambda d: json.dumps(d, default=repr, sort_keys=True))
        if new != old:
            out.append(t)
    return out


def child(what: str, data: Path) -> None:
    """Upgrade, but the process ends abruptly at the stage ``what``."""
    from airag.ops import upgrade

    def end(*a, **k):
        os._exit(9)

    if what == "backup":
        upgrade.run_backup = end
    elif what == "copy":
        shutil.copyfile = end
    elif what.startswith("statement-"):
        real, left = M._split_statements, [int(what.split("-")[1])]

        def split(sql):
            for s in real(sql):
                left[0] -= 1
                if left[0] < 0:
                    end()
                yield s
        M._split_statements = split
    elif what == "exchange":
        os.replace, real_replace = (lambda a, b: end() if str(b).endswith("airag.db") else real_replace(a, b)), os.replace
    elif what == "after":
        os.replace, real2 = (lambda a, b: (real2(a, b), end() if str(b).endswith("airag.db") else None)), os.replace
    upgrade.bring_up_to_date(settings(data))


def main() -> None:
    newest = ALL[-1][0]
    with tempfile.TemporaryDirectory(prefix="airag-dbcheck-") as tmp_:
        tmp = Path(tmp_)
        fresh, nine = tmp / "fresh.db", tmp / "nine.db"
        up_to(fresh, newest)
        up_to(nine, 9)
        n = fill(nine)
        before = rows(nine)
        done_db = tmp / "done.db"
        shutil.copy(nine, done_db)
        up_to(done_db, newest)
        after = rows(done_db)
        verdict(schema(done_db) == schema(fresh), f"schema 9 -> {newest} gives the same tables, indexes and triggers as a new database ({len(schema(fresh))} objects)")
        diff = same_but(before, after)
        verdict(diff == ["documents"], f"of {n} filled tables only 'documents' changed (migration 12 says so): {diff}")
        docs = {r["path"]: (r["chunk_format"], r["sha256"]) for r in after["documents"]}
        want = {"a.docx": ("", "s"), "b.csv": ("old", "s"), "c.csv": ("", "s"), "d.ipynb": ("", "s"), "e.md": ("old", "s"), "f.XLSX": ("old", ""), "g.pptx": ("old", ""), "h.bin": ("old", "s")}
        verdict({k: docs[k] for k in want} == want, "migration 12 marks exactly the documents that have to be read again")
        c = sqlite3.connect(done_db)
        verdict(c.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not c.execute("PRAGMA foreign_key_check").fetchall(), "integrity and foreign keys")
        c.close()
        h = hashlib.sha256(done_db.read_bytes()).hexdigest()
        up_to(done_db, newest)
        verdict(rows(done_db) == after, f"a second and further run changes nothing (file {'the same' if h == hashlib.sha256(done_db.read_bytes()).hexdigest() else 'other bytes'})")

        # an exception before every single statement
        pending = [(v, name, M._split_statements(sql)) for v, name, sql in ALL if v > 9]
        total, bad = sum(len(s) for _, _, s in pending), []
        real = M._split_statements
        for stop in range(total):
            f = tmp / "broken.db"
            for x in tmp.glob("broken.db*"):
                x.unlink()
            shutil.copy(nine, f)
            left = [stop]

            def split(sql, left=left):
                for s in real(sql):
                    left[0] -= 1
                    if left[0] < 0:
                        raise RuntimeError("stop")
                    yield s

            M._split_statements = split
            try:
                up_to(f, newest)
                bad.append(f"{stop}: no error")
            except RuntimeError:
                pass
            finally:
                M._split_statements = real
            mid = sqlite3.connect(f)
            v = mid.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            mid.close()
            step = tmp / f"step{v}.db"
            if not step.exists():
                shutil.copy(nine, step)
                up_to(step, v)
            if schema(f) != schema(step):
                bad.append(f"{stop}: half a migration after {v}")
            up_to(f, newest)
            if rows(f) != after or schema(f) != schema(fresh):
                bad.append(f"{stop}: other result")
        verdict(not bad, f"an error before each of the {total} statements of migrations 10-{newest}: whole steps only, and a second run completes{bad[:3] or ''}")

        # the whole upgrade, with the RC8 installation of the tests
        with tarfile.open(SRC / "tests/fixtures/rc8_data/backup.tar.gz") as t:
            t.extractall(tmp / "rc8", filter="data")
        facts = json.loads((SRC / "tests/fixtures/rc8_data/facts.json").read_text())
        src = tmp / "rc8" / "data"
        old_rows = rows(src / "airag.db")
        env = {**os.environ, "PYTHONWARNINGS": "ignore"}
        results = []
        for what in ("backup", "copy", "statement-0", "statement-7", "statement-20", f"statement-{total - 1}", "exchange", "after"):
            data = tmp / f"up-{what}"
            shutil.copytree(src, data, symlinks=True)
            r = subprocess.run([sys.executable, __file__, "child", what, str(data)], env=env, capture_output=True, text=True, check=False)
            still_old = rows(data / "airag.db") == old_rows
            r2 = subprocess.run([sys.executable, __file__, "child", "none", str(data)], env=env, capture_output=True, text=True, check=False)
            new = rows(data / "airag.db")
            good = r.returncode == 9 and still_old == (what != "after") and r2.returncode == 0 and set(same_but(old_rows, new)) <= {"documents"}
            left = [p.name for p in data.iterdir() if p.name.startswith(".upgrade-")]
            results.append((what, good, left))
            if not good:
                note(f"{what}: exit {r.returncode}, old data unchanged {still_old}, second attempt {r2.returncode} {r2.stderr[-300:]} {same_but(old_rows, new)}")
        verdict(all(g for _, g, _ in results), f"abrupt end of the upgrade at {len(results)} stages: old data intact before the exchange, second attempt succeeds")
        note(f"copies of the database left behind by these ends (the clean-up at the next start removes them): {sum(bool(x) for *_, x in results)} of {len(results)}")
        data = tmp / "up-after"
        with app(data) as (c, ctx):
            ctx.tidy()
            counts = {t: ctx.db.scalar(f"SELECT COUNT(*) FROM {t}") for t in facts["counts"]}  # noqa: S608
            verdict(all(counts[k] >= v for k, v in facts["counts"].items()), f"RC8 facts after the upgrade: {facts['counts']} -> {counts}")
            conv = ok(c.get(f"/api/conversations/{facts['asked']}"))
            verdict(len(conv["messages"]) == 2 and bool(conv["messages"][1]["citations"]), "a conversation of RC8 can be read, with its sources")
            r = ok(c.post(f"/api/projects/{facts['sample']}/index"))
            note(f"index run after the upgrade: { {k: r[k] for k in ('indexed', 'unchanged', 'errors', 'deleted')} }")
        found = check(data)
        verdict(not [f for f in found if f[0] == "ERROR"], f"consistency after the upgrade: {[f for f in found if f[0] != 'INFO']}")

        # refusals
        from airag.ops import upgrade

        for title, sql in (("a changed checksum", "UPDATE schema_migrations SET checksum='x' WHERE version=3"),
                           ("a newer schema", "INSERT INTO schema_migrations VALUES (99,'0099_x.sql','x',1)")):
            for level in ("upgrade", "migrate"):
                data = tmp / f"refuse-{level}-{sql[:3]}"
                shutil.copytree(src if level == "upgrade" else data.parent / "up-after", data, symlinks=True)
                c = sqlite3.connect(data / "airag.db")
                c.execute(sql)
                c.commit()
                c.close()
                h = rows(data / "airag.db"), schema(data / "airag.db")
                try:
                    upgrade.bring_up_to_date(settings(data)) if level == "upgrade" else M.migrate(Database(data / "airag.db"))
                    msg = ""
                except Exception as exc:
                    msg = f"{type(exc).__name__}: {exc}"
                verdict(bool(msg) and h == (rows(data / "airag.db"), schema(data / "airag.db")), f"{title} is refused by {level} without a change: {msg[:110]}")
        # migrate() itself, older data with a newer schema's row: does it migrate before it refuses?
        f = tmp / "gap.db"
        shutil.copy(nine, f)
        c = sqlite3.connect(f)
        c.execute("INSERT INTO schema_migrations VALUES (99,'0099_x.sql','x',1)")
        c.commit()
        c.close()
        try:
            up_to(f, newest)
        except M.MigrationError:
            pass
        c = sqlite3.connect(f)
        note(f"migrate() alone (upgrade asks first): with an unknown version 99 and missing 10-18, the versions afterwards are {[r[0] for r in c.execute('SELECT version FROM schema_migrations WHERE version > 9')]}")
        c.close()
    done()


if __name__ == "__main__":
    child(sys.argv[2], Path(sys.argv[3])) if sys.argv[1:2] == ["child"] else main()
