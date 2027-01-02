"""Another program saves a file again and again while a patch to it is applied and undone: python rc10d2c_rivals.py <empty directory> [rounds].

Real processes and the real kernel; nothing is arranged, so each run is different. A round: one save at a random moment, by a new file that takes the place
of the old one, and at the same time a patch that writes down from which version it was made is applied and undone. Afterwards the last
version that was saved has to be there: in its place, as what the patch in its place was made from, or kept by the server. Started by
test_rc10d2c_independent.py. Prints one line of JSON."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

SAVER = """
import os, random, sys, time
path, last = sys.argv[1], 0
for line in sys.stdin:
    time.sleep(random.random() * float(line))
    last += 1
    with open(path + "~", "w") as fh:
        fh.write(f"version {last} ")
    os.replace(path + "~", path)
    print(last, flush=True)
"""
FILES = [f"f{i:02}.txt" for i in range(25)]  # the last one is saved by the other program


def main(data: Path, rounds: int) -> None:
    from airag.workspace.patches import PatchError
    from rc10d2c_crash import context

    ctx = context(data)
    u = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
    pid = "p_" + "a" * 32
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, settings_json, created_at, updated_at) VALUES (?, ?, 'p', 'private', '{}', 1, 1)", (pid, u.id))
    for f in FILES:
        ctx.workspace.write(pid, f, "version 0 ")
    mine = data / "workspaces" / pid / FILES[-1]
    saver = subprocess.Popen([sys.executable, "-c", SAVER, str(mine)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert saver.stdin is not None and saver.stdout is not None
    seen: dict[str, int] = {"applied": 0, "undone": 0, "refused": 0}
    lost, took = [], 0.1
    for n in range(rounds):
        pt = ctx.patches.propose(pid, {f: (ctx.patches.current_text(pid, f) or "") + "and a patch " for f in FILES}, title="t")["id"]
        work = [("applied", ctx.patches.apply), ("undone", ctx.patches.revert)]
        if n % 2:  # only the undo has a rival
            work.pop(0)[1](pid, pt, u.id)
        start = time.monotonic()
        saver.stdin.write(f"{took}\n")
        saver.stdin.flush()
        for what, do in work:
            try:
                do(pid, pt, u.id)
                seen[what] += 1
            except PatchError:
                seen["refused"] += 1
        took = time.monotonic() - start
        last = int(saver.stdout.readline())
        kept = [p.read_text() for p in data.rglob("*.kept-*")]
        if not any(t.startswith(f"version {last} ") for t in (mine.read_text() if mine.exists() else "", *kept)):
            lost.append(f"round {n}: version {last}; there is: {mine.read_text()}")
        for f in FILES[:-1]:
            ctx.workspace.write(pid, f, "version 0 ")
    saver.stdin.close()
    saver.wait()
    print(json.dumps({"rounds": rounds, **seen, "lost": lost}))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 150)
