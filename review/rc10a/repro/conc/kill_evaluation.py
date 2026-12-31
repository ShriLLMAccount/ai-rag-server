"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): The server ends in the middle of an evaluation and is started again; then stop and go on; and what "Stop" does to an evaluation that waits.

Run: python kill_evaluation.py [term] [cloud]
Expected: answers that arrived are kept and not asked again; the question on its way is "uncertain" with a cloud provider (repeated only on request),
"pending" on this computer; the state is "paused", nothing goes on by itself; no lock stays."""
import sys
from collections import Counter

from harness import *

LOC = "cloud" if "cloud" in sys.argv else "local"
with World() as w:
    w.start()
    w.provider("fake", LOC)
    w.control(text="I do not know.", piece=0)
    opt = w.c.get("/api/evaluations/options").json()
    sets = [(d["id"], d["kind"], d["cases"]) for d in opt["datasets"]]
    info(sets)
    ds = next(d for d in opt["datasets"] if d["kind"] == "general")

    def begin() -> str:
        body = {"dataset": ds["id"], "provider_id": "fake", "model": "m", "max_tokens": 50}
        p = w.c.post("/api/evaluations/preview", json=body)
        assert p.status_code == 200, p.text
        r = w.c.post("/api/evaluations", json={**body, "token": p.json()["token"]})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    get = lambda i: w.c.get(f"/api/evaluations/{i}").json()  # noqa: E731
    states = lambda i: dict(Counter(x["status"] for x in get(i)["items"]))  # noqa: E731
    w.control(first=0.1)
    e = begin()
    w.wait_requests(4)
    w.control(gate=True)
    World.until(lambda: w.count()["open"] == 1, 10, "one held")
    time.sleep(0.5)
    n = w.count()["chat"]
    info("before:", get(e)["status"], states(e), "requests:", n)
    if "term" in sys.argv:
        info(f"SIGTERM to end: {w.term():.2f} s, exit code {w.server.returncode}")
    else:
        w.kill9()
    info("in the database:", w.sql("SELECT status, reason FROM evaluations"), w.sql("SELECT status, COUNT(*) n FROM evaluation_items GROUP BY 1"))
    w.start()
    w.control(gate=False)
    time.sleep(2)
    x = get(e)
    info("after the restart:", x["status"], "|", x["reason"], "|", states(e))
    check(x["status"] == "paused" and w.count()["chat"] == n, "paused, and nothing is sent by itself", (x["status"], n, w.count()["chat"]))
    check(states(e).get("uncertain", 0) == (1 if LOC == "cloud" else 0) and states(e).get("done") == n - 1, "finished answers kept, the one on its way named honestly", states(e))
    total = len(x["items"])
    r = w.c.post(f"/api/evaluations/{e}/resume", json={"repeat_uncertain": False})
    check(r.status_code == 200, "it can go on", r.text[:100] if r.status_code != 200 else "")
    World.until(lambda: get(e)["status"] not in ("queued", "running"), 40, "end")
    x = get(e)
    info("after going on:", x["status"], "|", x["reason"], "|", states(e), "requests:", w.count()["chat"], "questions:", total)
    check(w.count()["chat"] == total + (0 if LOC == "cloud" else 1), "no finished question was asked again", (w.count()["chat"], total))
    if LOC == "cloud":
        w.c.post(f"/api/evaluations/{e}/resume", json={"repeat_uncertain": True}).raise_for_status()
        World.until(lambda: get(e)["status"] not in ("queued", "running"), 20, "end")
        check(get(e)["status"] == "completed" and w.count()["chat"] == total + 1, "the uncertain one is repeated on request only")
    # stop one that waits for another
    w.control(gate=True)
    n = w.count()["chat"]
    a, b = begin(), begin()
    w.wait_requests(n + 1)
    info("two:", get(a)["status"], get(b)["status"])
    r = w.c.post(f"/api/evaluations/{b}/cancel").json()
    time.sleep(3)
    y = get(b)
    check(y["status"] == "cancelled", "an evaluation that waits for another one ends when it is stopped", (y["status"], "stopping:", y.get("stopping")))
    t0 = time.monotonic()
    w.c.post(f"/api/evaluations/{a}/cancel").raise_for_status()
    World.until(lambda: get(a)["status"] == "cancelled", 10, "stopped")
    info(f"the running one: cancelled after {time.monotonic() - t0:.2f} s, then the other:", get(b)["status"], states(a))
done()
