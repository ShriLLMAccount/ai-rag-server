"""The server ends in the middle of a review with three reviewers (one answered, two on their way) and is started again.

Run: python kill_review.py [term] [cloud]    (default: kill -9, a provider on this computer)
Expected (README, module text, page: "Every answer that arrived is stored and is not asked for again"): what was finished is kept. On this
computer the open steps are asked again by themselves; with a cloud provider the review waits as "paused" and nothing is sent twice by itself.
In no case does a restart END the review: nobody asked for that."""
import sys

from harness import *

LOC = "cloud" if "cloud" in sys.argv else "local"
ANSWER = json.dumps({"findings": [{"title": "A finding", "severity": "low", "file": "x", "line": 1, "observed": "o", "expected": "e", "evidence": "x = 1", "confidence": "low", "remediation": "r"}]})
with World() as w:
    w.start()
    w.provider("fake", LOC)
    w.control(text=ANSWER, first=0.5)
    d = {"stages": [{"type": "independent", "name": "indep", "reviewers": [{"key": f"r{i}", "role": role, "provider_id": "fake", "model": "m"} for i, role in
                                                                         enumerate(["correctness_reviewer", "security_reviewer", "test_reviewer"])]}],
         "budget": {"max_parallel": 1, "max_model_requests": 12}}
    roles = w.c.get("/api/workflows").json()[0]["definition"]
    known = [r["role"] for st in roles["stages"] for r in st.get("reviewers", [])]
    for r, k in zip(d["stages"][0]["reviewers"], (known * 3)):
        r["role"] = k
    r = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    w.wait_requests(1)
    World.until(lambda: any(s["status"] == "completed" for s in w.c.get(f"/api/workflow-runs/{rid}").json()["steps"]), 20, "first step")
    # the second (or third) one is held at its beginning
    w.control(gate=True)
    if all(s["status"] == "completed" for s in w.c.get(f"/api/workflow-runs/{rid}").json()["steps"]):
        raise SystemExit("too fast: run again")
    World.until(lambda: any(s["status"] == "running" for s in w.c.get(f"/api/workflow-runs/{rid}").json()["steps"]) and w.count()["open"] >= 1, 10, "a step at work")
    x = w.c.get(f"/api/workflow-runs/{rid}").json()
    info("before:", x["status"], [s["status"] for s in x["steps"]], w.count())
    if "term" in sys.argv:
        info(f"SIGTERM to end: {w.term():.2f} s, exit code {w.server.returncode}")
    else:
        w.kill9()
    info("in the database:", w.sql("SELECT status, error, cancel_requested FROM workflow_runs"), [s["status"] for s in w.sql("SELECT status FROM workflow_steps ORDER BY seq, reviewer_key")])
    n = w.count()["chat"]
    w.start()
    w.control(gate=False, first=0)
    if LOC == "local":
        try:
            World.until(lambda: w.c.get(f"/api/workflow-runs/{rid}").json()["status"] not in ("pending", "running"), 20, "end")
        except RuntimeError:
            pass
    else:
        time.sleep(3)
    x = w.c.get(f"/api/workflow-runs/{rid}").json()
    info("after the restart:", x["status"], x["error"], [(s["status"], s["error"]) for s in x["steps"]], "requests before/after:", n, w.count()["chat"])
    check(x["status"] == ("completed" if LOC == "local" else "paused"), "the review goes on, or waits for its owner", x["status"])
    if LOC == "cloud":
        check(w.count()["chat"] == n, "nothing is sent to the cloud again by itself", (n, w.count()["chat"]))
    r = w.c.post(f"/api/workflow-runs/{rid}/resume", json={}) if x["status"] != "completed" else None
    if r is not None:
        check(r.status_code == 200, "it can be continued", (r.status_code, r.text[:160]))
        if r.status_code == 200:
            World.until(lambda: w.c.get(f"/api/workflow-runs/{rid}").json()["status"] not in ("pending", "running"), 20, "end")
            x = w.c.get(f"/api/workflow-runs/{rid}").json()
            check(x["status"] == "completed", "and then completes", (x["status"], w.count()["chat"]))
    led = w.sql("SELECT state, cost_kind, COUNT(*) n FROM provider_requests GROUP BY 1, 2")
    info("ledger:", led)
done()
