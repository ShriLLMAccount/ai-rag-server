"""kill -9 while an index is built (30 documents, provider embeddings that take 0.15 s each), then a restart, then the index is continued.

Expected: finished documents stay, the state is "interrupted", the next run embeds only the rest (each document is sent once, the one in flight twice at
most), keyword search works meanwhile. Run: python kill_index.py [term]   (``term``: SIGTERM instead of kill -9)"""
import sys
from collections import Counter

from harness import *

N = 30
with World(AIRAG_RETRIEVAL__EMBEDDER="openai_compatible", AIRAG_RETRIEVAL__EMBEDDING_PROVIDER="fake", AIRAG_RETRIEVAL__EMBEDDING_MODEL="emb") as w:
    w.start()
    w.provider("fake", "private_remote", models=[{"id": "m"}, {"id": "emb"}])
    w.control(embed=0.15)
    p = w.project(files={f"doc{i:02}.md": f"# Title {i}\n\nThe unique word zebra{i:02} stands here.\n" for i in range(N)})
    r = w.c.post(f"/api/projects/{p}/index").json()
    tok = r["embedding"]["consent"]
    info("without consent:", r["status"], "embeds sent:", w.count()["embed"])
    check(w.count()["embed"] == 0, "nothing is embedded without consent")
    t = w.bg(w.c.post, f"/api/projects/{p}/index?agree={tok}")
    w.wait_requests(10, "embed")
    if "term" in sys.argv:
        info(f"SIGTERM to end: {w.term():.2f} s, exit code {w.server.returncode}")
        t.join(5)
        info("client got:", type(t.result).__name__, str(getattr(t.result, "text", t.result))[:120])
    else:
        w.kill9()
    info("state in the database after the end:", w.sql("SELECT status, error FROM index_state"))
    before = w.count()["embed"]
    w.start()
    st = w.c.get(f"/api/projects/{p}/index").json()
    check(st["status"] in ("interrupted", "idle"), "state after the restart is not 'indexing'", (st["status"], st["error"]))
    emb = st["embedding"]["embedded"]
    info(f"embedded and kept: {emb} of {N}; sent before the end: {before}")
    check(emb >= before - 1, "what was finished is kept", (emb, before))
    s = w.c.post(f"/api/projects/{p}/search", json={"query": "zebra29", "mode": "keyword"}).json()
    check(bool(s["results"]), "keyword search works although the index is not complete")
    time.sleep(1)
    check(w.count()["embed"] == before, "nothing is sent again by itself", (before, w.count()["embed"]))
    r = w.c.post(f"/api/projects/{p}/index").json()
    check(r["embedding"]["embedded"] == N, "the next run completes it", {k: r[k] for k in ("status", "indexed", "unchanged")})
    sent = Counter(json.loads(x)["last"].split("\n")[0] for x in w.flog.read_text().splitlines() if json.loads(x)["path"] == "embeddings")
    twice = {k: n for k, n in sent.items() if n > 1}
    check(len(twice) <= 1 and sum(sent.values()) <= N + 1, "no finished document is embedded a second time", twice)
done()
