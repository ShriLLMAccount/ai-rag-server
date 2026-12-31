"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): A project is deleted while its review works on a cloud provider; and a review whose stop arrives in the middle.
Expected: no further request leaves, the open one is closed, the log has no traceback, nothing hangs. Run: python review_deleted.py"""
from harness import *

ANSWER = json.dumps({"findings": []})
with World() as w:
    w.start()
    w.provider("cloud", "cloud")
    role = next(r["role"] for st in w.c.get("/api/workflows").json()[0]["definition"]["stages"] for r in st.get("reviewers", []))
    d = {"stages": [{"type": "independent", "name": "i", "reviewers": [{"key": f"r{i}", "role": role, "provider_id": "cloud", "model": "m"} for i in range(3)]}],
         "budget": {"max_parallel": 1}}
    pid = w.project("R")

    def begin(**kw):
        w.control(text=ANSWER, gate=True)
        n = w.count()["chat"]
        r = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public", **kw})
        assert r.status_code == 200, r.text
        w.wait_requests(n + 1)
        World.until(lambda: w.count()["open"] == 1, 5, "open")
        return r.json()["id"], n + 1

    rid, n = begin()
    t0 = time.monotonic()
    r = w.c.post(f"/api/workflow-runs/{rid}/cancel")
    World.until(lambda: w.c.get(f"/api/workflow-runs/{rid}").json()["status"] == "cancelled", 10, "stopped")
    x = w.c.get(f"/api/workflow-runs/{rid}").json()
    check(w.count()["chat"] == n and w.count()["open"] == 0, "stop: ends, connection closed, no further request", (f"{time.monotonic() - t0:.2f} s", [s["status"] for s in x["steps"]]))
    rid, n = begin(project_id=pid)
    info("run belongs to the project:", w.sql("SELECT project_id IS NOT NULL p FROM workflow_runs WHERE id = ?", rid))
    r = w.c.delete(f"/api/projects/{pid}")
    info("deletion:", r.status_code, r.text[:100], "| runs left:", len(w.sql("SELECT id FROM workflow_runs WHERE id = ?", rid)))
    time.sleep(1.5)
    check(w.count()["open"] == 0, "the request of the deleted review is ended", w.count())
    w.control(gate=False)
    time.sleep(2)
    check(w.count()["chat"] == n, "no further request leaves for the deleted review", (n, w.count()["chat"]))
    errs = [x[:200] for x in w.log.read_text().splitlines() if " ERROR " in x or "never retrieved" in x or "Error:" in x]
    check(not errs, "no error in the log", errs[:4])
    r2, n = None, w.count()["chat"]
    w.control(text=ANSWER)
    r = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public"}).json()
    World.until(lambda: w.c.get(f"/api/workflow-runs/{r['id']}").json()["status"] == "completed", 20, "the next review")
    check(True, "the next review works")
    info("ledger open:", w.sql("SELECT COUNT(*) n FROM provider_requests WHERE state='in_flight'"))
done()
