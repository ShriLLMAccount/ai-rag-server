"""What the corrections of RC10D.2C cost. For comparison it also runs with the version before: copy this file to tests/ of that checkout.

    python tests/rc10d2c_measure.py <empty directory> [rounds]

Through the interface in this process, with the simulated provider and invented texts; the start is a process of its own. Times in milliseconds, medians
over the rounds. ``lock``: the longest time that a second connection waited for the write lock. Nothing else should run on the computer meanwhile."""

from __future__ import annotations

import io
import json
import os
import resource
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from conftest import login, make_settings  # noqa: E402
from rc10d2a_measure import Lock  # noqa: E402

START = """
import sys, time
t = time.perf_counter()
from airag.config import load_settings
from airag.core.context import build_context
from airag.api.app import create_app
ctx = build_context(load_settings())
create_app(ctx)
if ctx.patches: ctx.patches.recover_on_startup()
print(time.perf_counter() - t)
"""


def ok(r: Any) -> Any:
    assert r.status_code == 200, r.text
    return r.json()


def size(p: Path) -> int:
    n = 0
    for f in p.rglob("*"):
        try:
            n += f.stat().st_blocks * 512 if f.is_file() and f.stat().st_nlink == 1 else 0
        except FileNotFoundError:
            pass
    return n


class Largest:
    """The most that a directory occupied beside what has another name in a workspace."""

    def __init__(self, where: Path) -> None:
        self.where, self.most, self.end = where, 0, threading.Event()

    def __enter__(self) -> Largest:
        self.thread = threading.Thread(target=self.look)
        self.thread.start()
        return self

    def look(self) -> None:
        while not self.end.wait(0.002):
            self.most = max(self.most, size(self.where))

    def __exit__(self, *exc: Any) -> None:
        self.end.set()
        self.thread.join()


def main() -> None:
    where, rounds = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 20
    ctx = build_context(make_settings(where))
    data, out = ctx.settings.data_dir, {}  # type: ignore[var-annotated]
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
        ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
        login(c, "alice")
        pid = ok(c.post("/api/projects", json={"name": "p"}))["id"]
        base = f"/api/projects/{pid}"

        def timed(name: str, work: Callable[[int], Any], n: int = rounds) -> None:
            times = []
            with Lock(ctx.settings.db_path) as lock:
                for i in range(n):
                    t = time.perf_counter()
                    work(i)
                    times.append(time.perf_counter() - t)
                lock.end.set()
                lock.thread.join()
            out[name] = {"ms": round(1000 * median(times), 2), "worst_ms": round(1000 * max(times), 1), "lock_ms": round(1000 * lock.longest, 1)}

        timed("create a project", lambda i: ok(c.post("/api/projects", json={"name": f"n{i}"})))
        timed("write a file (10 kB)", lambda i: ok(c.put(f"{base}/files/content", json={"path": "w.txt", "content": f"{i:09}\n" * 1000})), rounds * 4)
        for i in range(20):
            ok(c.put(f"{base}/files/content", json={"path": f"d/f{i}.txt", "content": f"old {i}\n" * 1500}))
        ids = [ok(c.post(f"{base}/patches", json={"edits": {f"d/f{i}.txt": f"new {i}\n" * 1500 for i in range(20)}}))["id"] for _ in range(rounds)]
        applied: list[float] = []
        undone: list[float] = []
        with Largest(data / "patch-backups"), Lock(ctx.settings.db_path) as lock:
            for p in ids:
                t = time.perf_counter()
                ok(c.post(f"{base}/patches/{p}/decision", json={"approve": True}))
                applied.append(time.perf_counter() - t)
                t = time.perf_counter()
                ok(c.post(f"{base}/patches/{p}/revert"))
                undone.append(time.perf_counter() - t)
            lock.end.set()
            lock.thread.join()
        out["apply a patch (20 files)"] = {"ms": round(1000 * median(applied), 1), "worst_ms": round(1000 * max(applied), 1), "lock_ms": round(1000 * lock.longest, 1)}
        out["undo it"] = {"ms": round(1000 * median(undone), 1), "worst_ms": round(1000 * max(undone), 1)}
        p = ok(c.post(f"{base}/patches", json={"edits": {f"d/f{i}.txt": f"new {i}\n" * 1500 for i in range(20)}}))["id"]
        kept = size(data / "patch-backups")
        with Largest(data / "patch-backups") as most:
            ok(c.post(f"{base}/patches/{p}/decision", json={"approve": True}))
        out["patch: room beside the files"] = {"kB": round((most.most - kept) / 1024), "kB_after": round((size(data / "patch-backups") - kept) / 1024)}
        body = os.urandom(1 << 20)
        timed("upload (1 MB)", lambda i: ok(c.post("/api/files", files={"file": (f"u{i}.bin", io.BytesIO(body + bytes([i])))}, data={"project_id": pid, "kind": "attachment"})))
        cid = ok(c.post("/api/conversations", json={"title": "t", "provider_id": "simulated"}))["id"]
        timed("question and simulated answer", lambda i: ok(c.post(f"/api/conversations/{cid}/messages", json={"content": f"hello {i}", "stream": False, "use_retrieval": False})))
        timed("health", lambda i: ok(c.get("/healthz")), rounds * 4)
        # a patch of 100 files that was killed after all of them: what the next start has to do
        edits = {f"k/f{i}.txt": f"x {i}\n" * 1500 for i in range(100)}
        for path in edits:
            ok(c.put(f"{base}/files/content", json={"path": path, "content": "before\n"}))
        p = ok(c.post(f"{base}/patches", json={"edits": edits}))["id"]
        ok(c.post(f"{base}/patches/{p}/decision", json={"approve": True}))
        ctx.db.execute("UPDATE patches SET status='applying' WHERE id=?", (p,))
    out["peak memory (MB)"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    env = os.environ | {"AIRAG_DATA_DIR": str(data), "PYTHONPATH": str(ROOT / "backend"), "AIRAG_LOG_LEVEL": "CRITICAL"}

    def start() -> float:
        r = subprocess.run([sys.executable, "-c", START], env=env, capture_output=True, text=True, check=True)
        return round(1000 * float(r.stdout), 1)

    out["start, with a patch of 100 files to put back"] = {"ms": start()}
    out["start"] = {"ms": median(start() for _ in range(5))}
    assert (data / "workspaces" / pid / "k" / "f0.txt").read_text() == "before\n"
    print(json.dumps(out))


if __name__ == "__main__":
    main()
