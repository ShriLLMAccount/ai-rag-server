"""The server indexes a project while ``airag reindex`` does the same one. Expected: no error, no double passages, a true end state.
Run: python two_indexers.py"""
from collections import Counter

from harness import *

N = 12
with World(AIRAG_RETRIEVAL__EMBEDDER="openai_compatible", AIRAG_RETRIEVAL__EMBEDDING_PROVIDER="fake", AIRAG_RETRIEVAL__EMBEDDING_MODEL="emb") as w:
    w.start()
    w.provider("fake", models=[{"id": "m"}, {"id": "emb"}])
    w.control(egate=True)
    p = w.project(files={f"doc{i:02}.md": f"# Title {i}\n\nThe unique word zebra{i:02} stands here.\n" for i in range(N)})
    t = w.bg(w.c.post, f"/api/projects/{p}/index")
    w.wait_requests(1, "embed")
    c = w.bg(w.cli, "reindex", "--project", p)
    w.wait_requests(2, "embed", 40)
    both = w.count()["embed"]
    w.control(egate=False, embed=0.05)
    t.join(40), c.join(40)
    info("both at work:", both == 2, "| server:", t.result.json()["status"], t.result.json()["indexed"], "| command:", c.result.returncode, c.result.stdout.strip()[:200], c.result.stderr.strip()[-300:])
    r = w.sql("SELECT (SELECT COUNT(*) FROM documents) d, (SELECT COUNT(*) FROM chunks) c, (SELECT COUNT(DISTINCT document_id) FROM chunks) cd, (SELECT COUNT(*) FROM embeddings) e")[0]
    check(r["d"] == r["c"] == r["cd"] == r["e"] == N, "one entry, one passage and one vector for each document", r)
    st = w.c.get(f"/api/projects/{p}/index").json()
    check(st["status"] == "idle" and c.result.returncode == 0 and t.result.status_code == 200, "true end state", st["status"])
    sent = Counter(json.loads(x)["last"].split("\n")[0] for x in w.flog.read_text().splitlines())
    info("documents embedded twice:", sum(1 for n in sent.values() if n > 1), "of", N)
    x = w.c.post(f"/api/projects/{p}/search", json={"query": "zebra07"}).json()["results"]
    check(sum("zebra07" in y["text"] for y in x) == 1, "a search finds each passage once")
done()
