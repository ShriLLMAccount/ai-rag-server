#!/usr/bin/env python3
"""Measure the real server process and its backups, for this tree or another one (RC6 vs RC7).

    python scripts/bench_server.py [--tree /path/to/rc6] [--docs 0,1000] [--json out.json]
    python scripts/bench_server.py --files 1000,20000,100000     # only backup, check and restore, with many small files

For each number of documents: an installation is filled, then the server is started five times (time until the first answer,
memory, processor use while nothing happens, orderly stop), asked over HTTP by one and by twenty clients, and backed up, checked
and restored with the command line. Uses only what both versions have. Numbers describe the machine they were measured on.
"""

from __future__ import annotations

import argparse
import compileall
import json
import os
import random
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_scale import ROOT, WORDS, write_corpus

PASSWORD = "synthetic-password-1234"  # noqa: S105
TICK = os.sysconf("SC_CLK_TCK")


class Tree:
    def __init__(self, tree: Path, data: Path) -> None:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            b.bind(("127.0.0.1", 0))
            self.port, worker = a.getsockname()[1], b.getsockname()[1]
        self.data = data
        env = {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        self.env = env | {"PYTHONPATH": str(tree / "backend"), "PYTHONDONTWRITEBYTECODE": "1", "AIRAG_DATA_DIR": str(data), "AIRAG_PORT": str(self.port),
                          "AIRAG_WORKER_PORT": str(worker), "AIRAG_LOG_LEVEL": "ERROR", "AIRAG_API_RATE_PER_MINUTE": "1000000", "AIRAG_STATIC_DIR": str(tree / "frontend" / "static")}

    def cli(self, *args: str, data: Path | None = None, stdin: str = "") -> dict[str, Any]:
        """One command: seconds and peak memory of its process."""
        # Not ru_maxrss: a new process begins with the peak of the one that started it.
        code = "import re,sys\nfrom airag.cli import main\ntry: rc = main()\nexcept SystemExit as e: rc = e.code\n" \
               "print('PEAK', re.search('VmHWM:\\\\s+(\\\\d+)', open('/proc/self/status').read())[1], file=sys.stderr)\nsys.exit(rc)"
        t = time.monotonic()
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", code, *args], env=self.env | ({"AIRAG_DATA_DIR": str(data)} if data else {}), input=stdin,
                           capture_output=True, text=True, check=False)
        if r.returncode:
            raise SystemExit(f"{args}: {r.stdout[-500:]} {r.stderr[-1500:]}")
        return {"s": round(time.monotonic() - t, 2), "peak_mb": round(int(r.stderr.split("PEAK")[1].split()[0]) / 1024, 1), "out": r.stdout}

    def serve(self) -> tuple[subprocess.Popen[bytes], float]:
        t = time.monotonic()
        p = subprocess.Popen([sys.executable, "-W", "ignore", "-c", "from airag.cli import main; import sys; sys.exit(main())", "serve"], env=self.env)
        while True:
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/healthz", trust_env=False, timeout=5).status_code == 200:
                    return p, time.monotonic() - t
            except httpx.HTTPError:
                if p.poll() is not None or time.monotonic() - t > 60:
                    raise SystemExit("the server did not start") from None
                time.sleep(0.01)


def rss_mb(pid: int) -> float:
    return next(int(x.split()[1]) / 1024 for x in Path(f"/proc/{pid}/status").read_text().splitlines() if x.startswith("VmRSS"))


def cpu_s(pid: int) -> float:
    f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / TICK


def spread(xs: list[float], digits: int = 2) -> dict[str, float]:
    return {"median": round(statistics.median(xs), digits), "min": round(min(xs), digits), "max": round(max(xs), digits)}


def one(tree: Path, docs: int) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="airag-server-"))
    data = tmp / "data"
    t = Tree(tree, data)
    out: dict[str, Any] = {"documents": docs}
    try:
        out["new installation and first user (s)"] = t.cli("user", "create", "--admin", "bench", "--password-stdin", stdin=PASSWORD + "\n")["s"]
        p, _ = t.serve()
        c = httpx.Client(base_url=f"http://127.0.0.1:{t.port}", trust_env=False, timeout=600)

        def login() -> None:
            c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "bench", "password": PASSWORD}).json()["csrf_token"]

        login()
        pid = c.post("/api/projects", json={"name": "bench"}).json()["id"]
        write_corpus(data / "workspaces" / pid, docs)
        begin, cpu = time.monotonic(), cpu_s(p.pid)
        c.post(f"/api/projects/{pid}/index").raise_for_status()
        out["index all documents over the API (s)"], out["the same, processor (s)"] = round(time.monotonic() - begin, 2), round(cpu_s(p.pid) - cpu, 2)
        out["memory after indexing (MB)"] = round(rss_mb(p.pid), 1)

        def ask(name: str, n: int, fn: Any) -> None:
            ms = []
            for i in range(n):
                b = time.monotonic()
                r = fn(i)
                ms.append((time.monotonic() - b) * 1000)
                if r.status_code >= 400:
                    raise SystemExit(f"{name}: {r.status_code} {r.text[:300]}")
            ms.sort()
            out[name + " (ms)"] = {"p50": round(ms[n // 2], 1), "p95": round(ms[int(n * 0.95)], 1)}

        rnd = random.Random(5)  # noqa: S311
        blob = os.urandom(50_000).hex().encode()
        ask("projects", 200, lambda i: c.get("/api/projects"))
        ask("new conversation", 200, lambda i: c.post("/api/conversations", json={"title": f"t{i}"}))
        ask("conversations", 100, lambda i: c.get("/api/conversations"))
        ask("search", 60, lambda i: c.post(f"/api/projects/{pid}/search", json={"query": " ".join(rnd.sample(WORDS, 3)), "top_k": 8}))
        ask("write a file of 5 KB", 200, lambda i: c.put(f"/api/projects/{pid}/files/content", json={"path": f"new/f{i}.txt", "content": "x" * 5000}))
        ask("read it", 200, lambda i: c.get(f"/api/projects/{pid}/files/content", params={"path": f"new/f{i}.txt"}))
        ask("upload 100 KB", 60, lambda i: c.post("/api/files", files={"file": (f"u{i}.txt", blob, "text/plain")}))
        ask("admin page", 20, lambda i: c.get("/api/admin/status"))
        chat = c.post("/api/conversations", json={"title": "chat", "provider_id": "simulated"}).json()["id"]
        ask("chat with the simulated provider", 5, lambda i: c.post(f"/api/conversations/{chat}/messages", json={"content": "hello", "stream": False, "use_retrieval": False}))
        cookies, headers = dict(c.cookies), dict(c.headers)

        def client(k: int) -> int:
            with httpx.Client(base_url=c.base_url, trust_env=False, timeout=60, cookies=cookies, headers=headers) as x:
                return sum(x.get(("/api/projects", "/api/conversations?limit=20", "/api/auth/status")[i % 3]).status_code == 200 for i in range(60))

        begin = time.monotonic()
        with ThreadPoolExecutor(20) as ex:
            if sum(ex.map(client, range(20))) != 1200:
                raise SystemExit("a request failed")
        out["20 clients at once (answers per s)"] = round(1200 / (time.monotonic() - begin))
        out["memory after all this (MB)"] = round(rss_mb(p.pid), 1)
        p.send_signal(signal.SIGTERM)
        p.wait()

        starts, idle, stops, mem = [], [], [], []
        for _ in range(5):
            p, s = t.serve()
            starts.append(s)
            time.sleep(1.5)
            mem.append(rss_mb(p.pid))
            a = cpu_s(p.pid)
            time.sleep(3)
            idle.append((cpu_s(p.pid) - a) / 3 * 100)
            b = time.monotonic()
            p.send_signal(signal.SIGTERM)
            p.wait()
            stops.append(time.monotonic() - b)
        out |= {"start until the first answer (s)": spread(starts), "memory when idle (MB)": spread(mem, 1), "processor when idle (% of a core)": spread(idle), "stop (s)": spread(stops)}
        out["data (MB)"] = round(sum(f.stat().st_size for f in data.rglob("*") if f.is_file()) / 1e6, 1)

        backups(t, data, tmp, out)
        out["left in tmp"] = sum(1 for _ in (data / "tmp").iterdir()) if (data / "tmp").is_dir() else 0
        c.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def backups(t: Tree, data: Path, tmp: Path, out: dict[str, Any], times: int = 3) -> None:
    for name, args, target in (("backup", ["backup", "create"], None), ("check of the backup", ["backup", "verify"], None), ("restore on a new machine", ["backup", "restore"], tmp / "other")):
        runs = []
        for i in range(times):
            extra = [] if name == "backup" else [str(max((data / "backups").glob("*.tar.gz"), key=lambda f: f.stat().st_mtime))]
            if target:
                extra += ["--target-dir", str(target.with_name(f"other{i}"))]
            runs.append(t.cli(*args, *extra))
            time.sleep(1.1 if name == "backup" else 0)  # names have seconds
        out[name + " (s)"] = spread([r["s"] for r in runs])
        out[name + ", peak memory (MB)"] = max(r["peak_mb"] for r in runs)
    out["archive (MB)"] = round(max(f.stat().st_size for f in (data / "backups").glob("*.tar.gz")) / 1e6, 1)


def many_files(tree: Path, files: int) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="airag-server-"))
    out: dict[str, Any] = {"files": files}
    try:
        t = Tree(tree, tmp / "data")
        t.cli("user", "create", "--admin", "bench", "--password-stdin", stdin=PASSWORD + "\n")
        write_corpus(tmp / "data" / "workspaces" / "p", files)
        backups(t, tmp / "data", tmp, out, times=1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", type=Path, default=ROOT)
    ap.add_argument("--docs", default="0,1000")
    ap.add_argument("--files", default="")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    # Without this a new checkout seems to be slower than an old one: Python compiles all files again at every start (0.5 s, 7 MB).
    compileall.compile_dir(a.tree / "backend", quiet=1)
    runs = []
    for n in (a.files or a.docs).split(","):
        runs.append((many_files if a.files else one)(a.tree.resolve(), int(n)))
        print(json.dumps(runs[-1], indent=1), flush=True)
    if a.json:
        a.json.write_text(json.dumps({"tree": a.tree.resolve().name, "runs": runs}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
