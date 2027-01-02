"""What RC10D.3A costs: sign-in, sessions, rights, recovery. For comparison it also runs with the version before: copy this file to tests/ of that checkout.

    python tests/rc10d3a_measure.py <empty directory>

A real server as a process of its own on invented data, asked over the loopback interface; about a minute. Times in milliseconds. Nothing else should run on the computer
meanwhile. Checking a password costs about the same everywhere on purpose; here it is measured together with what stands around it."""

from __future__ import annotations

import json
import os
import platform
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, quantiles
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend")]

import httpx  # noqa: E402

PASSWORD = "correct-horse-battery-staple"
PEOPLE = 6


def environment(data: Path, **more: str) -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and k.lower() not in ("http_proxy", "https_proxy", "all_proxy")} | {
        "AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_STATIC_DIR": str(ROOT / "frontend" / "static"), "PYTHONPATH": str(ROOT / "backend")} | more


def airag(data: Path, *args: str, stdin: str = "") -> float:
    t = time.perf_counter()
    subprocess.run([sys.executable, "-m", "airag.cli", *args], env=environment(data), cwd=ROOT, input=stdin, text=True, check=True, capture_output=True)
    return (time.perf_counter() - t) * 1000


def spread(ms: list[float]) -> dict[str, float]:
    return {"median": round(median(ms), 2), "p95": round(quantiles(ms, n=20)[-1], 2), "max": round(max(ms), 2), "n": len(ms)}


def timed(f: Any) -> float:
    t = time.perf_counter()
    r = f()
    assert r is None or r.status_code == 200, r.text
    return (time.perf_counter() - t) * 1000


def memory(pid: int, what: str = "VmRSS") -> float:
    found = re.search(rf"{what}:\s+(\d+) kB", Path(f"/proc/{pid}/status").read_text())
    return round(int(found[1]) / 1024, 1) if found else 0.0


def main(work: Path) -> dict[str, Any]:
    data, out = work / "data", {"python": platform.python_version(), "cpus": os.cpu_count()}  # type: Path, dict[str, Any]
    work.mkdir(parents=True, exist_ok=True)
    for i in range(PEOPLE):
        airag(data, "user", "create", f"u{i}", *(["--admin"] if not i else []), "--password-stdin", stdin=PASSWORD + "\n")
    with socket.socket() as s, socket.socket() as w:
        s.bind(("127.0.0.1", 0))
        w.bind(("127.0.0.1", 0))
        port, worker = s.getsockname()[1], w.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    start = time.perf_counter()
    p = subprocess.Popen([sys.executable, "-m", "airag.cli", "serve"], env=environment(data, AIRAG_PORT=str(port), AIRAG_API_RATE_PER_MINUTE="100000", AIRAG_WORKER_PORT=str(worker)), cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    clients: list[httpx.Client] = []
    try:
        probe = httpx.Client(base_url=base, trust_env=False, timeout=60)
        clients.append(probe)
        while True:
            try:
                probe.get("/healthz").raise_for_status()
                break
            except httpx.HTTPError:
                assert p.poll() is None, "the server has ended"
                time.sleep(0.02)
        out["start until healthy"] = round((time.perf_counter() - start) * 1000)
        time.sleep(5)
        out["memory at rest (MB)"] = memory(p.pid)

        def person(i: int) -> httpx.Client:
            c = httpx.Client(base_url=base, trust_env=False, timeout=60)
            clients.append(c)
            return c

        def sign_in(c: httpx.Client, i: int) -> httpx.Response:
            r = c.post("/api/auth/login", json={"username": f"u{i}", "password": PASSWORD})
            c.headers["X-CSRF-Token"] = r.json().get("csrf_token", "")
            return r

        people = [person(i) for i in range(PEOPLE)]
        out["sign-in, one after another"] = spread([timed(lambda i=i: sign_in(people[i % PEOPLE], i % PEOPLE)) for i in range(24)])
        health: list[float] = []
        waited: list[float] = []
        stop = threading.Event()

        def watch() -> None:  # whoever asks whether the server is alive, and whoever else wants to write, meanwhile
            con = sqlite3.connect(data / "airag.db", timeout=30, isolation_level=None)
            with httpx.Client(base_url=base, trust_env=False, timeout=60) as c:
                while not stop.is_set():
                    health.append(timed(lambda: c.get("/healthz")))
                    t = time.perf_counter()
                    con.execute("BEGIN IMMEDIATE")
                    con.execute("ROLLBACK")
                    waited.append((time.perf_counter() - t) * 1000)
                    time.sleep(0.002)
            con.close()

        t = threading.Thread(target=watch)
        t.start()
        with ThreadPoolExecutor(PEOPLE) as pool:
            at = time.perf_counter()
            out["sign-in, six at the same time"] = spread(list(pool.map(lambda i: timed(lambda: sign_in(people[i % PEOPLE], i % PEOPLE)), range(36))))
            out["36 sign-ins, six at a time, together"] = round((time.perf_counter() - at) * 1000)
        stop.set()
        t.join()
        out["health while six sign in"], out["another writer waits while six sign in"] = spread(health), spread(waited)
        out["memory at most (MB)"] = memory(p.pid, "VmHWM")
        c = people[0]
        me = c.get("/api/auth/me").json()["user"]["id"]
        out["who am I"] = spread([timed(lambda: c.get("/api/auth/me")) for _ in range(600)])
        c.headers["X-AIRAG-User"] = me  # as the page sends it; the version before ignores it
        out["a list, as the page asks for it"] = spread([timed(lambda: c.get("/api/projects")) for _ in range(600)])
        pid = c.post("/api/projects", json={"name": "m"}).json()["id"]
        out["a small change"] = spread([timed(lambda n=n: c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": str(n)})) for n in range(200)])
        big = {"file": ("big.bin", b"x" * 8_000_000, "application/octet-stream")}
        out["an upload of 8 MB"] = spread([timed(lambda: c.post("/api/files", files=big, data={"kind": "attachment"})) for _ in range(12)])
        out["the page itself"] = spread([timed(lambda: c.get("/static/js/app.js")) for _ in range(200)])
        # somebody who is not signed in sends the same again and again
        nobody, seconds = httpx.Client(base_url=base, trust_env=False, timeout=60), time.perf_counter()
        clients.append(nobody)
        took = 0
        for _ in range(12):
            try:
                assert nobody.post("/api/files", files=big).status_code in (401, 403)
            except httpx.TransportError:  # it hangs up without reading
                pass
            took += 1
        out["8 MB from somebody who is not signed in, each"] = round((time.perf_counter() - seconds) * 1000 / took, 1)
    finally:
        for x in clients:
            x.close()
        p.terminate()
        p.wait(timeout=60)
    made = [airag(data, "backup", "create", "--output", str(work / f"b{i}.tar.gz")) for i in range(3)]
    over = [airag(data, "backup", "restore", str(work / "b0.tar.gz"), "--force") for _ in range(5)]
    back = [airag(data, "backup", "undo-restore") for _ in range(5)]
    fresh = [airag(work / f"fresh{i}", "backup", "restore", str(work / "b0.tar.gz")) for i in range(5)]
    out |= {"command: backup": round(median(made)), "command: restore over the same installation": round(median(over)), "command: undo": round(median(back)), "command: restore on a fresh machine": round(median(fresh))}
    return out


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), indent=1))
