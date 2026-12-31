"""Further checks of storage behaviour. The DEFECT lines show existing defects.

 1. a database that has become read-only while the server runs (PRAGMA query_only gives the same SQLite error code 8)
 2. the process ends between the two steps of deleting / replacing a document
 3. repeated imports of the same archive and repeated uploads
 4. another program holds the write lock: what happens to requests that only read?

    AIRAG_SRC=<repo> python interruptions.py
"""

from __future__ import annotations

import io
import logging
import sqlite3
import threading
import time
import zipfile

import httpx
from check_data_dir import check
from dbcommon import PASSWORD, app, done, new_conv, new_project, note, ok, say, temp_data, upload, verdict

WORD = "zqwvkmarker"


def read_only() -> None:
    from airag.db import Database

    with temp_data() as data, app(data, raise_errors=False) as (c, ctx):
        p, cid = new_project(c), new_conv(c)
        real = Database.tx

        def ro(self, **kw):
            self.conn.execute("PRAGMA query_only=ON")
            return real(self, **kw)
        Database.tx = ro
        files = len(list((data / "uploads").iterdir()))
        try:
            got = {"question": c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False}),
                   "upload": c.post("/api/files", files={"file": ("n.md", b"x")}, data={"project_id": p, "kind": "document"}),
                   "project": c.post("/api/projects", json={"name": "q"}), "index": c.post(f"/api/projects/{p}/index"),
                   "delete": c.delete(f"/api/conversations/{cid}")}
        finally:
            Database.tx = real
        verdict({r.status_code for r in got.values()} == {503}, f"read-only: { {k: r.status_code for k, r in got.items()} } {got['question'].json()}")
        verdict(len(list((data / "uploads").iterdir())) == files, "the refused upload has left no file")
        for t in list(ctx.db._all):
            t[1].execute("PRAGMA query_only=OFF")
        verdict(c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False}).status_code == 200, "goes on without a restart when writable again")


def between_steps() -> None:
    logging.getLogger("airag.app").disabled = True  # the errors are made on purpose
    with temp_data() as data:
        with app(data, raise_errors=False) as (c, ctx):
            p = new_project(c)
            f = upload(c, "a.md", f"# A\n\nThe word is {WORD}.", project_id=p, kind="document")
            old = upload(c, "b.md", "# B\n\nold price 10 crowns", project_id=p, kind="document")
            ok(c.post(f"/api/projects/{p}/index"))
            new = upload(c, "b.md", "# B\n\nnew price 12 crowns", project_id=p, kind="document")
            real = ctx.db.execute

            def stop(sql, params=()):
                if sql.startswith("DELETE FROM documents WHERE project_id"):
                    raise RuntimeError("the process ends here")
                return real(sql, params)
            ctx.db.execute = stop
            c.delete(f"/api/files/{f['id']}")
            ctx.db.execute = real

            from airag.core.files import FileStore

            whole, FileStore.delete = FileStore.delete, lambda *a: (_ for _ in ()).throw(RuntimeError("the process ends here"))
            c.post(f"/api/projects/{p}/documents/replace", json={"old": old["id"], "new": new["id"]})
            FileStore.delete = whole
        with app(data) as (c, ctx):
            hits = ok(c.post(f"/api/projects/{p}/search", json={"query": f"{WORD}"}))["results"]
            verdict(not any(WORD in h["text"] for h in hits), f"end of the process between deleting a file and its document: after a restart the search finds the deleted text {len(hits)} time(s)")
            note(f"checker: {[x for x in check(data) if x[0] == 'ERROR']}")
            ok(c.post(f"/api/projects/{p}/index"))
            verdict(not [x for x in check(data) if x[0] == "ERROR"], "the next index run repairs it")
            hits = ok(c.post(f"/api/projects/{p}/search", json={"query": "price crowns"}))["results"]
            verdict(not any("old price" in h["text"] for h in hits), f"end of the process while a document is replaced: after the next index run the search gives {sorted(h['text'][-22:] for h in hits)}")


def repeated() -> None:
    with temp_data() as data, app(data) as (c, ctx):
        p = new_project(c)
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            for i in range(20):
                f.writestr(f"src/m{i}.py", f"x = {i}\n")
        root = data / "workspaces" / p

        def tree():
            return {str(x.relative_to(root)): x.read_bytes() for x in root.rglob("*") if x.is_file()}

        def imp(**kw):
            return c.post(f"/api/projects/{p}/archive/import", files={"file": ("a.zip", z.getvalue())}, data=kw)
        ok(imp())
        ok(c.post(f"/api/projects/{p}/index"))
        a, codes = tree(), [imp().status_code, imp(overwrite="true").status_code]
        r = ok(c.post(f"/api/projects/{p}/index"))
        verdict(tree() == a and r["indexed"] == 0, f"the same archive three times: {codes}, files the same ({len(a)}), index run {r['indexed']} read, {r['unchanged']} unchanged")
        for _ in range(3):
            upload(c, "same.md", "# same\n\ntext", project_id=p, kind="document")
        ok(c.post(f"/api/projects/{p}/index"))
        note(f"the same document three times without once=true (interface only; the page sends it): {ctx.db.scalar('SELECT COUNT(*) FROM documents WHERE source=?', ('upload',))} documents")
        q = new_project(c)
        cid = new_conv(c, project_id=p)
        att = upload(c, "x.txt", "text", conversation_id=cid, project_id=p, kind="attachment")
        say(c, cid, "what?", attachment_ids=[att["id"]])
        fork = ok(c.post(f"/api/messages/{ok(c.get(f'/api/conversations/{cid}'))['messages'][-1]['id']}/fork"))["id"]
        ok(c.patch(f"/api/conversations/{fork}", json={"project_id": q}))
        note(f"a new question in a moved continuation: {c.post(f'/api/conversations/{fork}/messages', json={'content': 'and?', 'stream': False}).status_code} (only asking again is refused)")


def foreign_lock() -> None:
    from airag.api.app import create_app
    from airag.core.context import build_context
    from dbcommon import settings
    from fixtures.servers import LiveServer

    with temp_data() as data:
        ctx = build_context(settings(data, allowed_hosts="127.0.0.1"))
        ctx.auth.create_user("alice", PASSWORD, is_admin=True)
        with LiveServer(create_app(ctx)) as srv, httpx.Client(base_url=srv.url, timeout=40) as c, httpx.Client(base_url=srv.url, timeout=40) as other:
            r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            cid = ok(c.post("/api/conversations", json={"title": "t", "provider_id": "simulated"}))["id"]
            lock = sqlite3.connect(data / "airag.db", isolation_level=None)
            lock.execute("BEGIN IMMEDIATE")
            got: dict = {}

            def ask() -> None:
                t = time.monotonic()
                r = c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False})
                got["ask"] = r.status_code, round(time.monotonic() - t, 1), r.text[:90]
            t = threading.Thread(target=ask)
            t.start()
            time.sleep(0.5)
            slow, end = 0.0, time.monotonic() + 9
            while time.monotonic() < end and t.is_alive():
                s = time.monotonic()
                other.get("/healthz")
                slow = max(slow, time.monotonic() - s)
                time.sleep(0.1)
            t.join()
            lock.execute("ROLLBACK")
            note(f"question while another program holds the write lock: {got['ask']}")
            verdict(slow < 1, f"meanwhile a request that only reads (/healthz) waits at most {slow:.1f} s")
            r = c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False})
            verdict(r.status_code == 200, f"after the lock is gone the question is answered: {r.status_code}")


if __name__ == "__main__":
    for part in (read_only, between_steps, repeated, foreign_lock):
        print(f"\n== {part.__name__}")
        part()
    done()
