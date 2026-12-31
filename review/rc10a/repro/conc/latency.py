"""How long /healthz and the pieces of a running answer wait while large work goes on in the same server. Prints numbers; "SLOW" marks a wait above 1 s.

Two clocks: /healthz (a thread of the pool and the event loop) and the gaps between pieces of an answer that a model sends every 50 ms (event loop only).
Run: python latency.py [part ...]     parts: upload index index5 delete attach long check export (default: all but the slow ones)"""
import random
import sys

from harness import *
from latency_text import WORDS, text

class Gaps:
    """An answer that streams all the time; the longest gap between two pieces."""

    def __init__(self, w):
        self.w = w

    def __enter__(self):
        w = self.w
        w.control(piece=0.05, pieces=100000, first=0, text="", hold=False, gate=False)
        cid = w.conversation("fake")
        self.gaps, self.stop, c = [], False, w.client()

        def run():
            with c.stream("POST", f"/api/conversations/{cid}/messages", json={"content": "go"}) as r:
                last = None
                for line in r.iter_lines():
                    if not line:
                        continue
                    t = time.perf_counter()
                    if last is not None:
                        self.gaps.append((t - last) * 1000)
                    last = t
                    if '"meta"' in line:
                        self.mid = json.loads(line[6:])["message_id"]
                    if self.stop:
                        break
        self.t = w.bg(run)
        while not self.gaps:
            time.sleep(0.02)
        w.control(piece=0, pieces=3)
        self.gaps.clear()
        return self

    def __exit__(self, *e):
        self.stop = True
        self.t.join(10)
        self.w.c.post(f"/api/messages/{self.mid}/cancel")

    def text(self):
        g = sorted(self.gaps)
        return f"gaps n={len(g)} p95={g[int(len(g) * .95)]:.0f} max={g[-1]:.0f} ms" if g else "none"


def measure(w, name, f):
    with Gaps(w) as g, Latency(w.url) as h:
        time.sleep(0.3)
        t0 = time.monotonic()
        r = f()
        took = time.monotonic() - t0
        time.sleep(0.1)
    worst = max(h.ms + g.gaps)
    print(f"{'SLOW ' if worst > 1000 else 'ok   '} {name}: took {took:.2f} s | healthz {h.text()} | {g.text()}", flush=True)
    return r


parts = sys.argv[1:] or ["idle", "upload", "index", "delete", "attach", "long"]
with World() as w:
    w.start()
    w.provider("fake", "local", models=[{"id": "m", "context_length": 200000}])
    if "idle" in parts:
        measure(w, "nothing else", lambda: time.sleep(3))
    if "upload" in parts:
        big = text(1_000_000) * 45
        pid = w.project("U")
        measure(w, "upload of 45 MB", lambda: w.upload(pid, "big.txt", big))
        c2 = w.client()
        measure(w, "4 uploads of 20 MB at once", lambda: [t.join() for t in [w.bg(w.upload, pid, f"b{i}.txt", big[:20_000_000]) for i in range(4)]])
    if "index" in parts or "delete" in parts:
        pid = w.project("I")
        files = [(f"d{i}.md", text(20_000)) for i in range(400)]
        for n, t in files:
            assert w.upload(pid, n, t).status_code == 200
        r = measure(w, "index of 400 documents of 20 KB (8 MB)", lambda: w.c.post(f"/api/projects/{pid}/index").json())
        info({k: r[k] for k in ("status", "indexed", "chunks", "seconds") if k in r})
        measure(w, "20 searches", lambda: [w.c.post(f"/api/projects/{pid}/search", json={"query": " ".join(random.sample(WORDS, 5))}).status_code for _ in range(20)])
        measure(w, "status of the index", lambda: w.c.get(f"/api/projects/{pid}/index").status_code)
        r = measure(w, "deletion of this project", lambda: w.c.delete(f"/api/projects/{pid}"))
        info(r.status_code)
    if "index5" in parts:
        pid = w.project("F")
        w.upload(pid, "five.txt", text(4_900_000))
        r = measure(w, "index of one text of 4.9 MB", lambda: w.c.post(f"/api/projects/{pid}/index").json())
        info({k: r[k] for k in ("status", "indexed", "chunks") if k in r})
        measure(w, "deletion of this document", lambda: w.c.delete(f"/api/files/{w.c.get('/api/files', params={'project_id': pid}).json()[0]['id']}"))
    if "attach" in parts:
        f = w.c.post("/api/files", files={"file": ("a.txt", text(4_900_000).encode())}, data={"kind": "attachment"}).json()
        cid = w.conversation("fake")
        r = measure(w, "question with an attachment of 4.9 MB", lambda: w.c.post(f"/api/conversations/{cid}/messages", json={"content": "What is it?", "attachment_ids": [f["id"]], "stream": False}))
        info(r.status_code, r.json().get("status"))
    if "long" in parts:
        cid = w.conversation("fake")
        w.control(piece=0, text=text(4000))
        t0 = time.monotonic()
        for i in range(150):
            assert w.c.post(f"/api/conversations/{cid}/messages", json={"content": f"question {i}", "stream": False}).status_code == 200
        info(f"150 turns took {time.monotonic() - t0:.1f} s")
        measure(w, "opening a conversation of 300 messages, 10 times", lambda: [w.c.get(f"/api/conversations/{cid}") for _ in range(10)])
        w.control(piece=0, text="ok")
        measure(w, "10 questions in it", lambda: [w.c.post(f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False}) for _ in range(10)])
        measure(w, "export", lambda: w.c.get(f"/api/conversations/{cid}/export"))
        measure(w, "activity, 10 times", lambda: [w.c.get("/api/activity") for _ in range(10)])
    if "check" in parts:
        docs = {f"n{i}.md": f"# Part {i}\n\n" + "\n\n".join(f"The device K-{i}{j} has {i * j} units and weighs {j},{i} kg. {text(300)}" for j in range(40)) for i in range(20)}
        pid = w.project("G", docs)
        w.c.post(f"/api/projects/{pid}/index")
        ans = " ".join(f"The device K-{i}{j} has {i * j} units and weighs {j},{i} kg [1]. " for i in range(20) for j in range(40))
        for mode, n in (("assisted", 10_000), ("assisted", 50_000), ("strict", 30_000), ("assisted", 200_000)):
            cid = w.c.post("/api/conversations", json={"provider_id": "fake", "model": "m", "project_id": pid, "classification": "public"}).json()["id"]
            w.control(piece=0, text=((ans * 10)[:n]))
            r = measure(w, f"{mode} answer of {n} characters, with its check", lambda: w.c.post(f"/api/conversations/{cid}/messages", json={"content": "How many units has the device K-35?", "grounding": mode, "stream": False}).json())
            info(r.get("status"), (r.get("grounding_report") or {}).get("outcome"))
info("load average now:", __import__("os").getloadavg())
done()
