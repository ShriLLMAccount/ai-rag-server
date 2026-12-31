"""kill -9 while answers are written (cloud provider with a price and a budget; general, strict, and one that waits for its first piece), then a restart.

Expected: what had arrived is kept, the state is honest (interrupted), nothing is sent again, the reservations become "unknown" and still count
against the budget. Run: python kill_chat.py   (AIRAG_SRC as in harness.py)"""
from harness import *

with World() as w:
    w.start()
    w.provider("cloud", "cloud", daily_budget_usd=5)
    w.control(piece=0.0, hold=False, pieces=5)
    a = w.conversation("cloud", classification="public")
    r = w.c.post(f"/api/conversations/{a}/messages", json={"content": "first question", "stream": False}).json()
    check(r["status"] == "complete", "an answer before the kill is complete", r.get("error"))
    n0 = w.count()["chat"]
    w.control(hold=True, pieces=50)
    b = w.conversation("cloud", classification="public")
    t1 = w.bg(w.c.post, f"/api/conversations/{b}/messages", json={"content": "second question"})
    w.wait_requests(n0 + 1)
    World.until(lambda: w.c.get(f"/api/conversations/{b}").json()["messages"][-1]["content"] != "" or True, 3, "x")
    time.sleep(1.5)
    c = w.conversation("cloud", classification="public")
    w.control(gate=True)
    w.bg(w.c.post, f"/api/conversations/{c}/messages", json={"content": "third question"})
    w.wait_requests(n0 + 2)
    info("ledger before:", w.sql("SELECT state, cost_kind, holder FROM provider_requests ORDER BY id"))
    w.kill9()
    before = w.count()["chat"]
    up = w.start()
    info(f"restart until healthy: {up:.2f} s")
    time.sleep(3)
    check(w.count()["chat"] == before, "no request is sent again after the restart", (before, w.count()["chat"]))
    m = w.c.get(f"/api/conversations/{b}").json()["messages"]
    check([x["role"] for x in m] == ["user", "assistant"] and m[1]["status"] == "interrupted", "streamed answer: interrupted", (m[1]["status"], m[1]["error"], m[1]["content"]))
    m = w.c.get(f"/api/conversations/{c}").json()["messages"]
    check(m[0]["content"] == "third question" and m[1]["status"] == "interrupted", "answer without a first piece: question kept, interrupted", m[1]["status"])
    m = w.c.get(f"/api/conversations/{a}").json()["messages"]
    check(m[1]["status"] == "complete" and m[1]["content"].startswith("piece0"), "the answer from before is whole")
    led = w.sql("SELECT state, cost_kind, reserved_usd, detail FROM provider_requests ORDER BY id")
    check([x["cost_kind"] for x in led] == ["estimated", "unknown", "unknown"] and all(x["state"] == "settled" for x in led), "reservations end as unknown", [(x["state"], x["cost_kind"]) for x in led])
    lim = [x for x in w.c.get("/api/providers").json() if x["id"] == "cloud"][0]
    info("costs today:", lim.get("costs_today", {}).get("unknown"))
    w.control(hold=False, gate=False, pieces=3000, piece=0.05)
    e = w.conversation("cloud", classification="public")
    w.bg(w.c.post, f"/api/conversations/{e}/messages", json={"content": "a flowing answer"})
    w.wait_requests(before + 1)
    time.sleep(5)
    w.kill9()
    w.start()
    m = w.c.get(f"/api/conversations/{e}").json()["messages"][-1]
    got = len(m["content"].split())
    check(m["status"] == "interrupted" and got >= 60, "an answer that flowed for 5 s (about 100 pieces): all but the last second or so is kept", (m["status"], got))
    w.control(pieces=3, piece=0)
    r = w.c.post(f"/api/conversations/{b}/regenerate", json={"stream": False}).json()
    check(r.get("status") == "complete", "asking again works after the restart", r)
    acts = [x for x in w.c.get("/api/activity").json().get("entries", []) if x["kind"] == "answer"] if w.c.get("/api/activity").status_code == 200 else None
    info("activity:", [(x["state"], x["group"], x["detail"]) for x in acts or []])
done()
