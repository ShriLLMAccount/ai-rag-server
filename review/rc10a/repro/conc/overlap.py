"""DEMONSTRATES EXISTING DEFECTS (lines "DEFECT"): Overlapping operations against one running server; the order is set by gates in the fake provider (no sleeps for order).
Run: python overlap.py [part ...]   Lines marked DEFECT show existing behaviour that differs from the expectation written in the line."""
import sys

from harness import *

want = set(sys.argv[1:])
part = lambda n: not want or n in want  # noqa: E731
with World(AIRAG_RETRIEVAL__EMBEDDER="openai_compatible", AIRAG_RETRIEVAL__EMBEDDING_PROVIDER="fake", AIRAG_RETRIEVAL__EMBEDDING_MODEL="emb") as w:
    w.start()
    w.provider("fake", models=[{"id": "m", "context_length": 32000}, {"id": "emb"}])
    base = dict(gate=False, egate=False, hold=False, piece=0, pieces=3, first=0, text="", embed=0, status=200)
    msgs = lambda cid: w.c.get(f"/api/conversations/{cid}").json()["messages"]  # noqa: E731
    post = lambda cid, text="q", **k: w.c.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **k})  # noqa: E731

    def held(cid, text="q", **k):
        """A question whose answer has begun and is held after two pieces."""
        n = w.count()["chat"]
        w.control(**{**base, "hold": True})
        t = w.bg(post, cid, text, **k)
        w.wait_requests(n + 1)
        World.until(lambda: len(msgs(cid)) and msgs(cid)[-1]["status"] == "streaming", 10, "streaming")
        return t

    if part("same"):
        w.control(**{**base, "gate": True})
        cid, n = w.conversation(), w.count()["chat"]
        ts = [w.bg(post, cid, "the same question", request_id="req-0001-same") for _ in range(2)]
        w.wait_requests(n + 2, timeout=4)
        w.control(gate=False)
        [t.join() for t in ts]
        got = w.count()["chat"] - n
        check(got == 1, "a question that arrives twice with one request_id is asked once", f"requests to the model: {got}, messages: {len(msgs(cid))}, http {[t.result.status_code for t in ts]}")
    if part("two"):
        w.control(**{**base, "gate": True})
        cid, n = w.conversation(), w.count()["chat"]
        a = w.bg(post, cid, "first")
        w.wait_requests(n + 1)
        b = w.bg(post, cid, "second")
        w.wait_requests(n + 2, timeout=4)
        info("while both are open:", [(m["role"], m["status"], m["content"]) for m in msgs(cid)])
        w.control(gate=False)
        a.join(), b.join()
        info("two questions in one conversation:", a.result.status_code, b.result.status_code, [(m["role"], m["status"]) for m in msgs(cid)])
        check(all(m["status"] == "complete" for m in msgs(cid)), "both answers end")
    if part("cancel"):
        for where, ctl in (("before the first piece", {"gate": True}), ("in the middle", {"hold": True})):
            w.control(**{**base, **ctl})
            cid, n, c0 = w.conversation(), w.count()["chat"], w.count()["closed_early"]
            t = w.bg(post, cid)
            w.wait_requests(n + 1)
            World.until(lambda: len(msgs(cid)) == 2, 5, "message")
            t0 = time.monotonic()
            r = w.c.post(f"/api/messages/{msgs(cid)[-1]['id']}/cancel")
            t.join(10)
            took = time.monotonic() - t0
            m = msgs(cid)[-1]
            World.until(lambda: w.count()["closed_early"] == c0 + 1, 5, "the provider sees the end")
            check(r.status_code == 200 and m["status"] == "cancelled" and took < 1, f"stop {where}: ends, and the connection to the model is closed", (m["status"], m["content"], f"{took:.2f} s"))
        w.control(**{**base, "egate": True})
        pid = w.project("C", {"a.md": "# A\n\nThe zebra lives here.\n"})
        w.control(egate=False)
        tok = w.c.post(f"/api/projects/{pid}/index").json()["embedding"].get("consent")
        w.c.post(f"/api/projects/{pid}/index", params={"agree": tok} if tok else {})
        w.control(egate=True)
        cid = w.conversation(project_id=pid)
        e, n = w.count()["embed"], w.count()["chat"]
        t = w.bg(post, cid, "zebra?", request_id="req-0002-stop")
        w.wait_requests(e + 1, "embed")
        r = w.c.post(f"/api/conversations/{cid}/withdraw", json={"request_id": "req-0002-stop"})
        w.control(egate=False)
        t.join(10)
        time.sleep(0.3)
        check(w.count()["chat"] == n and not any(m["status"] == "streaming" for m in msgs(cid)), "stop during the search: the model is not asked", (r.status_code, t.result.status_code, t.result.text[:100], [(m["role"], m["status"]) for m in msgs(cid)]))
    if part("disconnect"):
        cid, n = w.conversation(), w.count()["chat"]
        w.control(**{**base, "hold": True})
        with w.c.stream("POST", f"/api/conversations/{cid}/messages", json={"content": "q"}) as r:
            for line in r.iter_lines():
                if '"text"' in line or "delta" in line:
                    break
        w.control(hold=False)
        World.until(lambda: msgs(cid)[-1]["status"] != "streaming", 10, "end")
        m = msgs(cid)[-1]
        check(m["status"] == "complete" and m["content"] == "piece0 piece1 piece2 ", "the page goes away: the answer is finished and stored", (m["status"], w.count()["chat"] - n))
    if part("edit"):
        cid = w.conversation()
        w.control(**base)
        post(cid, "one")
        t = held(cid, "two")
        u = msgs(cid)[0]["id"]
        a = w.c.post(f"/api/messages/{u}/edit", json={"content": "changed", "stream": False})
        b = w.c.post(f"/api/conversations/{cid}/regenerate", json={"stream": False})
        w.control(hold=False)
        t.join(10)
        check(a.status_code == b.status_code == 409 and [m["content"] for m in msgs(cid) if m["role"] == "user"] == ["one", "two"], "edit and new answer while an answer is written: refused, nothing changes", (a.status_code, b.status_code, a.text[:90]))
        n = w.count()["chat"]
        w.control(gate=True)
        ts = [w.bg(w.c.post, f"/api/conversations/{cid}/regenerate", json={"stream": False}) for _ in range(3)]
        w.wait_requests(n + 1)
        time.sleep(0.5)
        w.control(gate=False)
        [t.join(10) for t in ts]
        check(sorted(t.result.status_code for t in ts) == [200, 409, 409] and w.count()["chat"] == n + 1, "three requests for a new answer at once: one works", ([t.result.status_code for t in ts], w.count()["chat"] - n))
    if part("delete"):
        cid = w.conversation()
        t = held(cid)
        c0 = w.count()["closed_early"]
        r = w.c.delete(f"/api/conversations/{cid}")
        t.join(10)
        World.until(lambda: w.count()["closed_early"] == c0 + 1, 5, "closed")
        check(r.status_code == 200 and w.c.get(f"/api/conversations/{cid}").status_code == 404 and t.result.status_code < 500, "deleting a conversation ends its answer, and who waits for it (stream=false) gets a clear answer", (t.result.status_code, t.result.text[:120]))
        w.control(**base)
        pid = w.project("D", {"a.md": "# A\n\nThe zebra lives here.\n"})
        tok = w.c.post(f"/api/projects/{pid}/index").json()["embedding"].get("consent")
        w.c.post(f"/api/projects/{pid}/index", params={"agree": tok} if tok else {})
        for what in ("conversation", "project"):
            w.control(**{**base, "egate": True})
            cid = w.conversation(project_id=pid)
            e, n = w.count()["embed"], w.count()["chat"]
            t = w.bg(post, cid, f"zebra {what}?")
            w.wait_requests(e + 1, "embed")
            r = w.c.delete(f"/api/conversations/{cid}" if what == "conversation" else f"/api/projects/{pid}")
            w.control(egate=False)
            t.join(15)
            check(t.result.status_code < 500 and w.count()["chat"] == n, f"the {what} is deleted while a question in it searches: a clear answer, no request", (r.status_code, t.result.status_code, t.result.text[:140], "model requests:", w.count()["chat"] - n))
    if part("provider"):
        cid = w.conversation()
        t = held(cid)
        r = w.c.get("/api/providers").json()
        w.provider("fake", models=[{"id": "m", "context_length": 32000}, {"id": "emb"}], max_concurrency=1)
        w.control(hold=False)
        t.join(10)
        check(t.result.json()["status"] == "complete", "settings changed while an answer is written: it is finished", t.result.json()["status"])
        t = held(cid)
        c2 = w.conversation()
        n = w.count()["chat"]
        b = w.bg(post, c2, "waits for its turn")
        World.until(lambda: msgs(c2) and msgs(c2)[-1]["status"] == "streaming", 10, "waits")
        p = next(x for x in w.c.get("/api/providers").json() if x["id"] == "fake")
        body = {k: p[k] for k in ("id", "kind", "display_name", "locality", "base_url", "approved_classifications", "config")}
        r = w.c.put("/api/providers/fake", json={**body, "enabled": False})
        time.sleep(0.5)
        w.control(hold=False)
        t.join(10), b.join(10)
        info("switched off", r.status_code, "| the running answer:", t.result.json().get("status"), t.result.json().get("error"), "| the waiting one:", b.result.status_code, b.result.json().get("status"), b.result.json().get("error"))
        check(w.count()["chat"] == n, "a question that still waits is not sent to a provider that was switched off", w.count()["chat"] - n)
        w.provider("fake", models=[{"id": "m", "context_length": 32000}, {"id": "emb"}])
    if part("index"):
        w.control(**{**base, "egate": True})
        pid = w.project("X", {f"a{i}.md": f"# A{i}\n\nThe zebra{i} lives here.\n" for i in range(5)})
        e = w.count()["embed"]
        t = w.bg(w.c.post, f"/api/projects/{pid}/index")
        w.wait_requests(e + 1, "embed", 5)
        u = w.upload(pid, "late.md", "# Late\n\nThe giraffe arrives.\n")
        s = w.bg(w.c.post, f"/api/projects/{pid}/search", json={"query": "zebra4", "mode": "keyword"})
        s.join(5)  # nothing is stored yet, so there may be no result
        check(getattr(s.result, "status_code", None) == 200, "search answers while the index is built", getattr(s.result, "text", "")[:80])
        r2 = w.c.post(f"/api/projects/{pid}/index").json()
        info("upload during the index:", u.status_code, "| a second request for the index:", r2["status"])
        w.control(egate=False)
        t.join(30)
        World.until(lambda: w.c.get(f"/api/projects/{pid}/index").json()["status"] != "indexing", 20, "end")
        st = w.c.get(f"/api/projects/{pid}/index").json()
        hit = w.c.post(f"/api/projects/{pid}/search", json={"query": "giraffe", "mode": "keyword"}).json()
        docs = w.c.get(f"/api/projects/{pid}/documents").json()
        late = [d for d in docs["items"] if "late" in json.dumps(d)]
        check(bool(hit["results"]) or bool(late) and late[0].get("status") in ("waiting", "pending"), "a document that came during the index is indexed, or shown as waiting", (st["status"], late[0].get("status") if late else None, "found by search:", bool(hit["results"])))
        # deletion of a document and of the project while it is indexed
        w.upload(pid, "z1.md", "# Z1\n\nnew text one\n"), w.upload(pid, "z2.md", "# Z2\n\nnew text two\n")
        w.control(egate=True)
        e = w.count()["embed"]
        t = w.bg(w.c.post, f"/api/projects/{pid}/index")
        w.wait_requests(e + 1, "embed", 5)
        r = w.c.delete(f"/api/projects/{pid}")
        w.control(egate=False)
        t.join(20)
        left = {x: w.sql(f"SELECT COUNT(*) n FROM {x} WHERE project_id = ?", pid)[0]["n"] for x in ("documents", "chunks", "embeddings", "index_state", "files")}
        check(r.status_code == 200 and t.result.status_code < 500 and not any(left.values()), "the project is deleted while it is indexed: no rows stay", (t.result.status_code, t.result.text[:100], left))
    info("errors in the server log:", [x[:220] for x in w.log.read_text().splitlines() if " ERROR " in x or "Traceback" in x or "exception was never" in x][:8])
    info("tasks at the end:", w.count())
done()
