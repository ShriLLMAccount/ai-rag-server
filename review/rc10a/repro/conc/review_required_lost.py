"""DEMONSTRATES AN EXISTING DEFECT: a required reviewer that failed is forgotten if the server ends before the reviewers beside it are done.

Two required reviewers work at the same time. The first one's provider refuses (400), so its step is "failed". While the second one still works
  (a) nothing happens       -> the review pauses: "a required reviewer failed; fix the provider and resume, or go on without it" (right)
  (c) no restart, but a cost limit that lets the others only work one after the other -> the same loss: Orchestrator._drive looks again ("continue")
      and sees only the steps that are still pending.
  (b) kill -9 and a restart -> expected the same; observed: the review becomes "completed" without the required reviewer, and nobody is asked.
Run: python review_required_lost.py"""
from harness import *

ANSWER = json.dumps({"findings": []})


def review(w, end: bool) -> dict:
    w.control(text=ANSWER, gate=True)
    role = next(r["role"] for st in w.c.get("/api/workflows").json()[0]["definition"]["stages"] for r in st.get("reviewers", []))
    d = {"stages": [{"type": "independent", "name": "indep", "reviewers": [{"key": "security", "role": role, "provider_id": "broken", "model": "m"},
                                                                         {"key": "second", "role": role, "provider_id": "fake", "model": "m"}]}],
         "budget": {"max_parallel": 2}}
    n = w.count()["chat"]
    r = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    get = lambda: w.c.get(f"/api/workflow-runs/{rid}").json()  # noqa: E731
    w.wait_requests(n + 1)
    World.until(lambda: {s["reviewer_key"]: s["status"] for s in get()["steps"]} == {"security": "failed", "second": "running"}, 20, "one failed, one at work")
    if end:
        w.kill9()
        w.start()
    w.control(gate=False)
    World.until(lambda: get()["status"] not in ("pending", "running"), 25, "end of the review")
    return get()


with World() as w:
    w.start()
    w.provider("fake")
    w.provider("broken", capabilities={"structured_output": False})
    # an address where nothing listens: refused at once
    r = w.c.put("/api/providers/broken", json={"id": "broken", "kind": "openai_compatible", "display_name": "broken", "locality": "local", "base_url": f"http://127.0.0.1:{__import__('harness').free_port()}/v1",
                                              "approved_classifications": ["public"], "config": {"models": [{"id": "m", "context_length": 32000}], "trust_env_proxy": False, "max_retries": 0}})
    r.raise_for_status()
    a = review(w, False)
    info("without an interruption:", a["status"], "|", a["error"])
    check(a["status"] == "paused", "a failed required reviewer pauses the review")
    b = review(w, True)
    info("with a restart:", b["status"], "|", b["error"], "|", [(s["reviewer_key"], s["status"], (s["error"] or "")[:60]) for s in b["steps"]])
    check(b["status"] == "paused", "the same after a restart", b["status"])
    w.provider("cloud", "cloud")
    role = b["steps"][0]["role"]
    d = {"stages": [{"type": "independent", "name": "indep", "reviewers": [{"key": "security", "role": role, "provider_id": "broken", "model": "m"},
                                                                         *({"key": k, "role": role, "provider_id": "cloud", "model": "m"} for k in ("two", "three"))]}],
         "budget": {"max_parallel": 3, "max_answer_tokens": 1000, "max_cost_usd": 0.0023}}
    time.sleep(31)  # the pause after three failures of the provider ("circuit") ends, so that the review may begin
    r = w.c.post("/api/workflow-runs", json={"definition": d, "title": "T", "text": "x = 1\n", "classification": "public"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    World.until(lambda: w.c.get(f"/api/workflow-runs/{rid}").json()["status"] not in ("pending", "running"), 25, "end of the review")
    x = w.c.get(f"/api/workflow-runs/{rid}").json()
    info("with a cost limit, no restart:", x["status"], "|", x["error"], "|", [(s["reviewer_key"], s["status"], (s["error"] or "")[:70]) for s in x["steps"]])
    if all(s["status"] == "completed" for s in x["steps"] if s["reviewer_key"] != "security"):
        check(x["status"] == "paused", "a failed required reviewer pauses the review, also with a cost limit", x["status"])
    rep = w.c.get(f"/api/workflow-runs/{b['id']}/report").text
    info("the report after the restart names the missing reviewer in:", [x[:200] for x in rep.replace("\\n", "\n").splitlines() if "security" in x or "failed" in x or "without" in x.lower()][:5])
done()
