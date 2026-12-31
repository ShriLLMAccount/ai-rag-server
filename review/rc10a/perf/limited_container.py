#!/usr/bin/env python3
"""What the application needs inside a container with a limit for memory and processors: start, load, index, search, questions, backup.

    python limited_container.py --image airag:rc9 --docs 1000,10000 --limits 4g:4,2g:2,1g:2,512m:1 --out results.json

No language model takes part: questions go to the built-in simulated provider. Every combination has a new, empty data directory (a docker volume that is
removed again). "peak" is memory.peak of the control group and contains the file cache; "anon_mb" is memory of the program alone, read after each step.
OOM_KILLED or an error of a step is a result, not a mistake of the script. Run it alone on the machine. Needs Docker with cgroup v2 and httpx.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

PW = "synthetic-review-password"
WORDS = "harbour ledger relay beacon orchard packet lantern segment archive cobalt meadow signal turbine gravel compass velvet anchor thimble quarry saddle copper willow".split()


def sh(*a: str, inp: str | None = None, check: bool = True) -> str:
    r = subprocess.run(a, input=inp, text=True, capture_output=True, check=False)
    if check and r.returncode:
        raise RuntimeError(f"{a[:4]} ended with {r.returncode}: {r.stderr[-300:]}")
    return r.stdout.strip()


def text(i: int) -> str:
    rnd = random.Random(i)  # noqa: S311 - the same documents in every run
    return f"# The {rnd.choice(WORDS)} {rnd.choice(WORDS)} number {i}\n\n" + "\n\n".join(
        f"## Rule {s}\n\n" + " ".join(f"The {rnd.choice(WORDS)} {rnd.choice(WORDS)} is limited to {rnd.randint(2, 900)} units." for _ in range(6)) for s in range(4))


def one(image: str, docs: int, memory: str, cpus: str) -> dict[str, Any]:
    name = f"rc10a-limit-{uuid.uuid4().hex[:8]}"
    out: dict[str, Any] = {"docs": docs, "memory": memory, "cpus": cpus}
    sh("docker", "volume", "create", name)
    run = ["docker", "run", "-d", "--name", name, "--memory", memory, "--memory-swap", memory, "--cpus", cpus, "-v", f"{name}:/data", "-p", "127.0.0.1::8080",
           "-e", "AIRAG_API_RATE_PER_MINUTE=1000000", "-e", "AIRAG_SEED_SIMULATED_PROVIDER=true"]
    try:
        sh("docker", "run", "--rm", "--user", "0", "--entrypoint", "chown", "-v", f"{name}:/data", image, "1000:1000", "/data")
        sh("docker", "run", "--rm", "-i", "-v", f"{name}:/data", image, "user", "create", "--admin", "--password-stdin", "admin", inp=PW)
        t = time.monotonic()
        cid = sh(*run, image)
        cg = Path(f"/proc/{sh('docker', 'inspect', '-f', '{{.State.Pid}}', name)}/cgroup").read_text().strip().split("::")[-1]
        base = next(p for p in (Path("/sys/fs/cgroup") / cg.lstrip("/"), Path(f"/sys/fs/cgroup/docker/{cid}"), Path(f"/sys/fs/cgroup/memory/docker/{cid}")) if p.exists())

        def mem(step: str) -> None:
            st = {k: int(v) for k, v in (x.split() for x in (base / "memory.stat").read_text().splitlines())}
            now, peak = (("memory.current", "memory.peak") if (base / "memory.current").exists() else ("memory.usage_in_bytes", "memory.max_usage_in_bytes"))
            out.setdefault("memory_mb", {})[step] = {"anon": round(st.get("anon", st.get("total_rss", 0)) / 2**20), "with_cache": round(int((base / now).read_text()) / 2**20),
                                                     "peak_with_cache": round(int((base / peak).read_text()) / 2**20) if (base / peak).exists() else None}

        port = sh("docker", "port", name, "8080").rsplit(":", 1)[1]
        c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=1800, trust_env=False)
        while True:
            try:
                if c.get("/healthz").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        out["start_s"] = round(time.monotonic() - t, 2)
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "admin", "password": PW}).json()["csrf_token"]
        time.sleep(3)
        mem("idle")
        pid = c.post("/api/projects", json={"name": "limits", "classification": "private"}).json()["id"]
        t = time.monotonic()

        def put(i: int) -> None:
            c.put(f"/api/projects/{pid}/files/content", json={"path": f"part{i % 40:02d}/doc{i}.md", "content": text(i)}).raise_for_status()

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(put, range(docs)))
        out["load_s"] = round(time.monotonic() - t, 1)
        t = time.monotonic()
        r = c.post(f"/api/projects/{pid}/index")
        r.raise_for_status()
        out["index_s"], out["index"] = round(time.monotonic() - t, 1), {k: r.json().get(k) for k in ("indexed", "errors", "chunks", "status")}
        mem("after index")
        rnd, ms = random.Random(5), []  # noqa: S311
        for _ in range(200):
            t = time.monotonic()
            c.post(f"/api/projects/{pid}/search", json={"query": f"limit of the {rnd.choice(WORDS)} {rnd.choice(WORDS)} number {rnd.randrange(docs)}", "top_k": 8}).raise_for_status()
            ms.append((time.monotonic() - t) * 1000)
        out["search_ms"] = {"first": round(ms[0], 1), "median": round(statistics.median(ms[1:]), 1), "p95": round(sorted(ms[1:])[188], 1), "max": round(max(ms[1:]), 1)}
        prov = next(p for p in c.get("/api/providers").json() if "simul" in json.dumps(p).lower())
        ms = []
        for i in range(30):
            cid2 = c.post("/api/conversations", json={"title": f"q{i}", "project_id": pid, "provider_id": prov["id"]}).json()["id"]
            t = time.monotonic()
            c.post(f"/api/conversations/{cid2}/messages", json={"content": f"What is the limit of the {rnd.choice(WORDS)}?", "stream": False, "grounding": "assisted"}).raise_for_status()
            ms.append((time.monotonic() - t) * 1000)
        out["question_ms"] = {"median": round(statistics.median(ms), 1), "max": round(max(ms), 1)}
        mem("after questions")
        t = time.monotonic()
        sh("docker", "exec", name, "airag", "backup", "create")
        out["backup_s"] = round(time.monotonic() - t, 1)
        mem("after backup")
        out["sizes_mb"] = {x.split("\t")[1]: round(int(x.split("\t")[0]) / 1024, 1) for x in sh("docker", "exec", name, "sh", "-c", "du -sk /data/* /data/backups/*.tar.gz 2>/dev/null; true").splitlines()}
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    out["OOM_KILLED"] = sh("docker", "inspect", "-f", "{{.State.OOMKilled}} {{.State.Status}}", name, check=False)
    sh("docker", "rm", "-f", name, check=False)
    sh("docker", "volume", "rm", name, check=False)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", default="airag:rc9")
    ap.add_argument("--docs", default="1000")
    ap.add_argument("--limits", default="4g:4")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    rows = []
    for n in a.docs.split(","):
        for lim in a.limits.split(","):
            rows.append(one(a.image, int(n), *lim.split(":")))
            print(json.dumps(rows[-1]), flush=True)
            a.out.write_text(json.dumps(rows, indent=1))
