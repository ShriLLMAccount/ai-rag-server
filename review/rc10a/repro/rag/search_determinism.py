"""Are the hits of a search the same after a repeat, a rebuild, and when the files were added in another order? 155 files, 60 queries, no model.

SHOWS AN EXISTING LIMIT of RC9 (last lines).  Run:  AIRAG_SRC=<checkout> python search_determinism.py
"""
import json
import os
import random
import subprocess
import sys

from _app import check, client, index, search

r = random.Random(5)
WORDS = [f"w{i}ord" for i in range(60)]
DOCS = {f"d{i:03}.md": " ".join(r.choice(WORDS) for _ in range(r.choice([5, 5, 5, 30]))) + "\n" for i in range(150)}
DOCS |= {f"copy{i}.md": DOCS["d001.md"] for i in range(5)}
q = random.Random(9)
QUERIES = [" ".join(q.choice(WORDS) for _ in range(q.choice([1, 2, 4]))) for _ in range(60)]


def run(pid):
    return [[h["path"] for h in search(pid, x, "hybrid")] for x in QUERIES]


def build(order):
    names = sorted(DOCS)
    if order:
        random.Random(order).shuffle(names)
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    for part in range(0, len(names), 31):
        for n in names[part:part + 31]:
            client.put(f"/api/projects/{pid}/files/content", json={"path": n, "content": DOCS[n]})
        index(pid)
    return pid


if len(sys.argv) > 1:  # one collection in one process: other projects of a database take part in the word statistics (documented)
    pid = build(int(sys.argv[1]))
    before = run(pid)
    assert run(pid) == before, "a repeated search differs"
    assert client.post(f"/api/projects/{pid}/index", params={"force": True}).status_code == 200
    print(json.dumps([before, run(pid)]))
    client.__exit__(None, None, None)
    sys.exit()


def process(order, seed):
    out = subprocess.run([sys.executable, __file__, str(order)], env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().split("\n")[-1])


client.__exit__(None, None, None)
base, rebuilt = process(0, "0")
print("PASS   a repeated search gives the same")
check(rebuilt == base, "after a rebuild: same hits in the same order")
check(process(0, "1")[0] == base, "another process with another hash seed: the same")
for order in (1, 2):
    now, rebuilt = process(order, "0")
    same, sets = sum(a == b for a, b in zip(base, now)), sum(set(a) == set(b) for a, b in zip(base, now))
    check(same == 60, f"files added in another order ({order}): same order {same}/60, same set {sets}/60")
    check(rebuilt == base, "that collection after a rebuild equals the first")
