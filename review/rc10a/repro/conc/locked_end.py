"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): Another process holds the database for HOLD seconds (longer than the 10 s that a writer waits) just when an answer, a review step or an index run
ends. Expected: when the database is free again, everything gets its true end without a restart. Run: python locked_end.py answer|review|index [HOLD]"""
import sqlite3
import sys

from harness import *

what, HOLD = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 24
ANSWER = json.dumps({"findings": []})
with World(AIRAG_RETRIEVAL__EMBEDDER="openai_compatible", AIRAG_RETRIEVAL__EMBEDDING_PROVIDER="fake", AIRAG_RETRIEVAL__EMBEDDING_MODEL="emb") as w:
    w.start()
    w.provider("fake", models=[{"id": "m", "context_length": 32000}, {"id": "emb"}])
    w.control(gate=True, egate=True, text=ANSWER)
    if what == "answer":
        cid = w.conversation()
        t = w.bg(w.c.post, f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False})
        w.wait_requests(1)
        state = lambda: w.sql("SELECT status FROM messages WHERE role='assistant'")[0]["status"]  # noqa: E731
        good = "complete"
    elif what == "review":
        role = next(r["role"] for st in w.c.get("/api/workflows").json()[0]["definition"]["stages"] for r in st.get("reviewers", []))
        d = {"stages": [{"type": "independent", "name": "i", "reviewers": [{"key": "r1", "role": role, "provider_id": "fake", "model": "m"}]}]}
        rid = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public"}).json()["id"]
        w.wait_requests(1)
        state = lambda: w.sql("SELECT status FROM workflow_runs")[0]["status"]  # noqa: E731
        good = "completed"
    else:
        pid = w.project("P", {"a.md": "# A\n\nzebra\n"})
        t = w.bg(w.c.post, f"/api/projects/{pid}/index")
        w.wait_requests(1, "embed")
        state = lambda: w.sql("SELECT status FROM index_state")[0]["status"]  # noqa: E731
        good = "idle"
    db = sqlite3.connect(w.data / "airag.db", isolation_level=None)
    db.execute("BEGIN IMMEDIATE")
    w.control(gate=False, egate=False)
    time.sleep(HOLD)
    db.execute("ROLLBACK")
    db.close()
    for _ in range(80):
        if state() == good:
            break
        time.sleep(0.25)
    end = state()
    check(end == good, f"{what}: has its end after the database was busy for {HOLD} s", end)
    if what == "review":
        info([(s["status"], s["error"]) for s in w.sql("SELECT status, error FROM workflow_steps")], "requests:", w.count()["chat"])
        if end != good:
            r = w.c.post(f"/api/workflow-runs/{rid}/cancel")
            time.sleep(1.5)
            info("Stop:", r.status_code, "| state:", state(), "| Go on:", (x := w.c.post(f"/api/workflow-runs/{rid}/resume", json={})).status_code, x.text[:120])
            check(state() != "running", "it can at least be stopped", state())
            w.kill9()
            w.start()
            time.sleep(2)
            info("after a restart:", w.sql("SELECT status, error FROM workflow_runs"))
    elif what == "index":
        info("the request got:", str(getattr(t.result, "status_code", t.result)), getattr(t.result, "text", "")[:120])
        x = w.c.post(f"/api/projects/{pid}/index").json()
        check(x.get("status") == "ok", "the next run works", x.get("status"))
    info("log:", [x[24:200] for x in w.log.read_text().splitlines() if " ERROR " in x or "WARNING" in x][-5:])
done()
