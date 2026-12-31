"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): How long the WHOLE server stands still while one writer holds the database, and somebody sends a question at that moment.

The database allows one writer. The event loop writes, too (a new question, the end of an answer, the counter of requests), and waits for its turn
up to 10 s in ``Database.tx`` ON the event loop: during that time nobody gets any answer, also not /healthz.
  1. a large project is deleted (the rows are multiplied with SQL while the server is stopped; the deletion goes through the API)
  2. another process holds the database for 5 s (as a maintenance command could)
Run: python latency_locked.py [chunks]     (default 60000 passages, a project of about 100 MB of text)"""
import sqlite3
import sys

from harness import *
from latency_text import text

N = int(sys.argv[1]) if len(sys.argv) > 1 else 60_000
with World() as w:
    w.start()
    w.provider("fake")
    w.control(piece=0, pieces=3)
    pid = w.project("Large", {f"d{i}.md": text(20_000) for i in range(60)})
    r = w.c.post(f"/api/projects/{pid}/index").json()
    w.term()
    db = sqlite3.connect(w.data / "airag.db", isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    t0, have = time.monotonic(), r["chunks"]
    cols = "document_id, project_id, path, text, start_line, end_line, symbol, kind, token_estimate, metadata_json"
    top = db.execute("SELECT MAX(ordinal) + 1 FROM chunks").fetchone()[0]
    db.execute("BEGIN")
    for k in range(1, N // have):
        db.execute(f"INSERT INTO chunks(ordinal, {cols}) SELECT ordinal + ?, {cols} FROM chunks WHERE ordinal < ?", (k * top, top))
    db.execute("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector) SELECT c.id, c.project_id, e.model_key, e.dim, e.vector FROM chunks c JOIN embeddings e ON e.chunk_id = (SELECT MIN(chunk_id) FROM embeddings)"
               " WHERE c.id NOT IN (SELECT chunk_id FROM embeddings)")
    db.execute("COMMIT")
    n = db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    db.close()
    info(f"{n} passages, made in {time.monotonic() - t0:.0f} s, database {(w.data / 'airag.db').stat().st_size >> 20} MB")
    w.start()
    cid = w.conversation("fake")
    c2 = w.client()

    def during(name, start):
        stop, times = [], []

        def ask():
            while not stop:
                t0 = time.perf_counter()
                r = c2.post(f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False})
                times.append((round(time.perf_counter() - t0, 2), r.status_code, r.json().get("status") if r.status_code == 200 else r.text[:80]))
                time.sleep(0.1)
        a = w.bg(ask)
        with Latency(w.url) as h:
            time.sleep(0.5)
            t0 = time.monotonic()
            r = start()
            took = time.monotonic() - t0
            time.sleep(0.5)
            stop.append(1)
            a.join(30)
        print(f"{name}: {took:.1f} s, result {r} | healthz {h.text()} | questions: longest {max(times)[0]} s, not complete: {[x for x in times if x[2] != 'complete']}", flush=True)
        return max(h.ms)

    ms = during("deletion of the project", lambda: w.c.delete(f"/api/projects/{pid}", timeout=100).status_code)
    check(ms < 2000, "the server answers others while a large project is deleted", f"longest /healthz {ms / 1000:.1f} s")

    def hold(s):
        db = sqlite3.connect(w.data / "airag.db", isolation_level=None)
        db.execute("BEGIN IMMEDIATE")
        time.sleep(s)
        db.execute("ROLLBACK")
        db.close()
    ms = during("another process writes for 5 s", lambda: hold(5))
    check(ms < 2000, "the server answers others while another process holds the database", f"longest /healthz {ms / 1000:.1f} s")
    ms = during("another process writes for 14 s", lambda: hold(14))
    info(f"longest /healthz {ms / 1000:.1f} s")
    w.c.get("/healthz")
    info("server log:", [x[-160:] for x in w.log.read_text().splitlines() if "WARN" in x or "ERROR" in x][-6:])
done()
