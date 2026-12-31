"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): SIGTERM (systemctl stop, docker stop) while two answers are written: how long the end takes, and what is stored.
Run: python term_chat.py     Expected: soon over; the answers are "interrupted" (nobody pressed Stop); what was written is kept; the ledger is honest."""
import threading

from harness import *

with World() as w:
    w.start()
    w.provider("cloud", "cloud")
    info(f"SIGTERM without any work: {w.term():.2f} s, exit {w.server.returncode}")
    w.start()
    w.control(hold=True, pieces=50)
    a, b = w.conversation("cloud", classification="public"), w.conversation("cloud", classification="public")
    got = []

    def page():
        with w.c.stream("POST", f"/api/conversations/{a}/messages", json={"content": "q"}) as r:
            for line in r.iter_lines():
                if line:
                    got.append(line)
    t = w.bg(page)
    w.wait_requests(1)
    t2 = w.bg(lambda: w.c.post(f"/api/conversations/{b}/messages", json={"content": "q", "stream": False}))
    w.wait_requests(2)
    World.until(lambda: any("piece1" in x for x in got), 10, "pieces")
    took = w.term()
    info("last lines at the page:", [x[:160] for x in got[-2:]])
    check(took < 5, "the server ends within 5 s", f"{took:.2f} s, exit {w.server.returncode}")
    m = w.sql("SELECT status, content, error FROM messages WHERE role = 'assistant'")
    check(all(x["status"] == "interrupted" for x in m), "an answer that the end of the server cut off is called interrupted", [(x["status"], x["content"], x["error"]) for x in m])
    check(all(x["content"] == "piece0 piece1 " for x in m), "what was written is kept")
    info("ledger:", w.sql("SELECT state, cost_kind, detail FROM provider_requests"))
    info("log:", [x[24:180] for x in w.log.read_text().splitlines() if " ERROR " in x or "WARNING" in x][-5:])
    n = w.count()["chat"]
    w.start()
    r = w.c.post(f"/api/conversations/{a}/regenerate", json={"stream": False}) if w.f.post("/control", json={"hold": False}) else None
    check(r.status_code == 200 and w.count()["chat"] == n + 1, "after the restart a new answer can be asked for")
done()
