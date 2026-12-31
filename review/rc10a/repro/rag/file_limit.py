"""DEMONSTRATES AN EXISTING DEFECT of RC9: the index of a workspace ends silently after 50,000 files. Needs about two minutes and 300 MB of disk.

    AIRAG_SRC=/path/to/rc9 PYTHONPATH=$AIRAG_SRC/backend python file_limit.py

50,020 very small invented files are laid into the workspace of a project; every one contains its own word. Expected: all can be found, or the answer
of the index run, or its state, says that files were left out.
"""
from pathlib import Path

from _app import client, ctx, search

N = 50_020
pid = client.post("/api/projects", json={"name": "many"}).json()["id"]
client.put(f"/api/projects/{pid}/files/content", json={"path": "part000/f000000.md", "content": "word x000000"}).raise_for_status()
root = Path(ctx.workspace.root(pid))
for i in range(1, N):
    d = root / f"part{i // 500:03d}"
    d.mkdir(exist_ok=True)
    (d / f"f{i:06d}.md").write_text(f"word x{i:06d}\n")
r = client.post(f"/api/projects/{pid}/index").json()
state = client.get(f"/api/projects/{pid}/index").json()
for x in (r, state):
    print({k: v for k, v in x.items() if isinstance(v, int | str | bool)})
tried = [*range(0, N, 5000), *range(N - 25, N)]
missing = [i for i in tried if not search(pid, f"x{i:06d}")]
print("not found:", len(missing), "of the", len(tried), "that were tried:", missing)
print("DEFECT files are missing and nothing says so" if missing else "PASS")
