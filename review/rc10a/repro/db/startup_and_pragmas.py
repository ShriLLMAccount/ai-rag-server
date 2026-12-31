"""Settings of every connection, repeated starts, size of the file after deletions, reviews that nobody can delete, and the message about a
full disk after something was changed all the same (the last three print DEFECT where the behaviour differs from what is said).

    AIRAG_SRC=<repo> python startup_and_pragmas.py
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time

from dbcommon import app, done, new_conv, new_project, note, ok, say, temp_data, upload, verdict


def state(db) -> dict:
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    out = {t: sorted(json.dumps(dict(r), default=repr, sort_keys=True) for r in c.execute(f"SELECT * FROM {t}"))  # noqa: S608
           for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'chunks_fts%'").fetchall()}
    c.close()
    return out


def main() -> None:
    with temp_data() as data:
        with app(data) as (c, ctx):
            seen = []

            def look() -> None:
                with ctx.db.tx(relaxed=True):
                    pass
                seen.append(tuple(ctx.db.scalar(f"PRAGMA {p}") for p in ("journal_mode", "synchronous", "foreign_keys", "busy_timeout", "secure_delete")))
            look()
            for _ in range(4):
                t = threading.Thread(target=look)
                t.start()
                t.join()
            verdict(set(seen) == {("wal", 2, 1, 10000, 1)}, f"journal, synchronous (2 = FULL), foreign keys, busy timeout, secure_delete on 5 threads, also after a relaxed transaction: {set(seen)}")
            p = new_project(c)
            for i in range(30):
                upload(c, f"d{i}.md", f"# {i}\n\n" + f"The kiln {i} fires at {i} degrees. " * 4000, project_id=p, kind="document")
            ok(c.post(f"/api/projects/{p}/index"))
            say(c, new_conv(c, project_id=p), "kiln 3?")
        size = (data / "airag.db").stat().st_size
        a = state(data / "airag.db")
        for _ in range(3):
            from airag.core.context import build_context
            from dbcommon import settings
            import asyncio

            ctx = build_context(settings(data))

            async def once(ctx=ctx) -> None:
                await ctx.startup(background=False)
                await ctx.shutdown()
            asyncio.run(once())
        b = state(data / "airag.db")
        verdict(a == b, f"three more starts and stops change no row: {[t for t in a if a[t] != b[t]]}")
        with app(data) as (c, ctx):
            ok(c.delete(f"/api/projects/{p}"))
        after = (data / "airag.db").stat().st_size
        free = sqlite3.connect(data / "airag.db").execute("PRAGMA freelist_count").fetchone()[0] * 4096
        verdict(after < size / 2, f"the disk gets back what a deleted project used: {size >> 20} MB before, {after >> 20} MB after, {free >> 20} MB of it unused inside the file")

        with app(data, raise_errors=False) as (c, ctx):
            wf = next(w for w in ok(c.get("/api/workflows")) if w["builtin"])["id"]
            r = c.post("/api/workflow-runs", json={"workflow_id": wf, "text": "def f(): return 'zqwvkmarker'", "title": "Review", "classification": "private"})
            rid = ok(r)["id"]
            c.post(f"/api/workflow-runs/{rid}/cancel")
            r = c.delete(f"/api/workflow-runs/{rid}")
            n = ctx.db.scalar("SELECT COUNT(*) FROM workflow_runs WHERE instr(input_json, 'zqwvkmarker')")
            verdict(r.status_code < 300 and not n, f"a review of a pasted text can be deleted: DELETE says {r.status_code}, rows with the text: {n}")

            # the disk becomes full between the change and the line in the audit log (both are transactions of their own)
            p = new_project(c)
            real = ctx.db.execute

            def full(sql, params=()):
                if "INSERT INTO audit_log" in sql:
                    exc = sqlite3.OperationalError("database or disk is full")
                    exc.sqlite_errorcode = 13
                    raise exc
                return real(sql, params)
            ctx.db.execute = full
            r1 = c.put(f"/api/projects/{p}/files/content", json={"path": "a.txt", "content": "new"})
            r2 = c.post("/api/files", files={"file": ("d.md", b"doc")}, data={"project_id": p, "kind": "document"})
            r3 = c.post("/api/projects", json={"name": "twin"})
            ctx.db.execute = real
            done_all_the_same = [(data / "workspaces" / p / "a.txt").exists(), ctx.db.scalar("SELECT COUNT(*) FROM files WHERE project_id=?", (p,)) == 1,
                                 ctx.db.scalar("SELECT COUNT(*) FROM projects WHERE name='twin'") == 1]
            verdict(not any(done_all_the_same), f"after {[r.status_code for r in (r1, r2, r3)]} {r2.json()['detail'][-36:]!r}: file saved, document stored, project created: {done_all_the_same}")
            t0 = time.monotonic()
            note(f"integrity: {ctx.db.integrity_check()} in {time.monotonic() - t0:.2f} s")
    done()


if __name__ == "__main__":
    main()
