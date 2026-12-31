"""Many answers, a third of them left by the page in the middle and a third stopped: threads, open files, memory and the fake's open streams stay bounded.
Run: python soak.py [rounds]"""
import os
import sys

from harness import *

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
with World() as w:
    w.start()
    w.provider("fake")
    w.control(piece=0.002, pieces=20)

    def facts():
        p = f"/proc/{w.server.pid}"
        st = open(p + "/status").read()
        val = lambda k: int(next(x for x in st.splitlines() if x.startswith(k)).split()[1])  # noqa: E731
        return {"rss_mb": val("VmRSS") // 1024, "threads": val("Threads"), "files": len(os.listdir(p + "/fd"))}

    def one(i):
        cid = w.conversation()
        if i % 3 == 0:
            w.c.post(f"/api/conversations/{cid}/messages", json={"content": f"q{i}", "stream": False})
            return
        with w.c.stream("POST", f"/api/conversations/{cid}/messages", json={"content": f"q{i}"}) as r:
            mid = None
            for line in r.iter_lines():
                if '"meta"' in line:
                    mid = json.loads(line[6:])["message_id"]
                if '"delta"' in line:
                    if i % 3 == 1:
                        w.c.post(f"/api/messages/{mid}/cancel")
                    break
    for i in range(30):
        one(i)
    a = facts()
    t0 = time.monotonic()
    for i in range(N):
        one(i)
    time.sleep(1)
    b = facts()
    info("after 30:", a, f"| after {N} more ({time.monotonic() - t0:.0f} s):", b)
    info(w.sql("SELECT status, COUNT(*) n FROM messages WHERE role='assistant' GROUP BY 1"), w.count())
    check(b["threads"] <= a["threads"] + 10 and b["files"] <= a["files"] + 15, "threads and files stay bounded")
    check(b["rss_mb"] - a["rss_mb"] < 60, "memory grows little", b["rss_mb"] - a["rss_mb"])
    check(w.count()["open"] == 0 and not w.sql("SELECT 1 FROM messages WHERE status='streaming'"), "nothing stays open")
done()
