#!/usr/bin/env python3
"""Hours of mixed work against a real installation in containers, with outages, restarts and kills; and what became of it.

    python scripts/stability.py --image airag:local --work DIR --hours 5     # starts, or goes on where it was stopped
    python scripts/stability.py --work DIR --report                         # evaluates what was recorded

Three people chat, load documents, search, write files, commit, run commands in the sandbox and let the coding agent work, with
models that are scripts. The operator makes and checks a backup every 12 minutes. The model server disappears for 45 seconds
every 17 minutes; the application is restarted in an orderly way or killed at the times in RESTARTS. Whatever the application
confirmed is asked for again later. Every 25 minutes everybody rests for three minutes, except for bursts of 20 browsers. The
amount of data stays bounded: old projects and conversations are deleted, so that memory that keeps growing means a leak. That
shows only in a long time without a restart: --restart-every 200.

Everything is written to DIR as it happens: samples.jsonl (every 30 s), events.jsonl, segments.json. A run that was stopped and
went on is reported as several segments, never as one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migration_drill as drill
from migration_drill import CALC, PASSWORDS, WORDS, Host, complete_run, sh

RESTARTS = [("orderly", 15), ("kill", 30), ("orderly", 45), ("kill", 60)]  # minutes; afterwards --restart-every, by turns
RESTART_EVERY = 80
BACKUP_EVERY, OUTAGE_EVERY, OUTAGE_S, SAMPLE_EVERY = 12 * 60, 17 * 60, 45, 30
REST_EVERY, REST_S = 25 * 60, 180  # nobody works for a while, except bursts of 20 browsers at once


class Unexpected(Exception):
    pass


class Run:
    def __init__(self, host: Host, work: Path, begin: float, segment: int = 0) -> None:
        self.h, self.work, self.begin, self.segment = host, work, begin, segment
        self.stop = threading.Event()
        self.rest = threading.Event()  # set: nobody works
        self.calm_from = 0.0  # until then errors of connections are the consequence of what this script did
        self.no_model_until = 0.0
        self.lock = threading.Lock()
        self.done: Counter[str] = Counter()
        self.latency: dict[str, deque[float]] = {}
        self.people: list[threading.Thread] = []
        self.gone: set[str] = set()

    def log(self, file: str, **what: Any) -> None:
        with self.lock, open(self.work / file, "a") as fh:
            fh.write(json.dumps({"t": round(time.time() - self.begin, 1), "segment": self.segment, **what}) + "\n")

    def watch(self) -> None:
        for p in self.people:
            if not p.is_alive() and p.name not in self.gone:
                self.gone.add(p.name)
                self.log("events.jsonl", kind="UNEXPECTED", who=p.name, what="this person does not work any more: an error in the script")

    def disturbed(self) -> bool:
        return time.time() < self.calm_from

    def call(self, c: httpx.Client, method: str, url: str, *, kind: str, ok: tuple[int, ...] = (), **kw: Any) -> httpx.Response:
        for _ in range(60):
            t = time.monotonic()
            try:
                r = c.request(method, url, **kw)
            except httpx.HTTPError as exc:
                if not self.disturbed():
                    raise Unexpected(f"{kind}: {type(exc).__name__}: {exc}") from exc
                time.sleep(1)
                if method != "GET":
                    raise  # nobody knows whether it happened; the loop of the person starts again
                continue
            with self.lock:
                self.done[kind] += 1
                self.latency.setdefault(kind, deque(maxlen=400)).append(time.monotonic() - t)
            if r.status_code == 429 or (r.status_code == 503 and self.disturbed()):
                self.done[f"told to wait ({r.status_code})"] += 1
                time.sleep(2)
                continue
            if r.status_code >= 400 and r.status_code not in ok:
                raise Unexpected(f"{kind}: {method} {url.split('?')[0]}: {r.status_code} {r.text[:300]}")
            return r
        raise Unexpected(f"{kind}: no answer for a minute")


class Person(threading.Thread):
    """One loop of work. What was confirmed is in ``mine`` and is checked again and again."""

    def __init__(self, run: Run, user: str, work: Callable[[Person], None], seed: int) -> None:
        super().__init__(daemon=True, name=f"{user}-{work.__name__}")
        self.run_, self.user, self.work = run, user, work
        self.rnd = random.Random(seed)  # noqa: S311
        self.mine: dict[str, dict[str, Any]] = {}
        self.c = run.h.login(user)

    def __call__(self, method: str, url: str, kind: str, **kw: Any) -> Any:
        r = self.run_.call(self.c, method, url, kind=kind, **kw)
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def text(self, n: int) -> str:
        return " ".join(self.rnd.choices(WORDS, k=n))

    def run(self) -> None:
        while not self.run_.stop.is_set():
            if self.run_.rest.is_set():
                self.run_.stop.wait(1)
                continue
            try:
                self.work(self)
            except BaseException as exc:  # whatever it is: a loop that ended would only make the application look good
                if self.run_.disturbed() and not str(exc).startswith(("DATA LOSS", "DOUBLE EXECUTION")):
                    self.run_.log("events.jsonl", kind="interrupted", who=self.name, what=str(exc)[:200])
                    time.sleep(3)
                else:
                    self.run_.log("events.jsonl", kind="UNEXPECTED", who=self.name, what=f"{type(exc).__name__}: {exc}"[:600])
                    time.sleep(5)
            self.run_.stop.wait(self.rnd.uniform(0.3, 1.5))


class Patient:
    """The client that the drill expects, which waits like everybody else when the limit of requests is reached."""

    def __init__(self, p: Person) -> None:
        self.p = p

    def get(self, url: str, **kw: Any) -> httpx.Response:
        return self.p.run_.call(self.p.c, "GET", url, kind="agent run", **kw)

    def post(self, url: str, **kw: Any) -> httpx.Response:
        return self.p.run_.call(self.p.c, "POST", url, kind="agent run", **kw)


def chatting(p: Person) -> None:
    """Conversations: read to the end, left in the middle, cancelled, with a provider that breaks, without the model server."""
    cid = p("POST", "/api/conversations", "new conversation", json={"title": p.text(3), "provider_id": "drill", "model": "scripted"})["id"]
    p.mine[cid] = {}
    for _ in range(p.rnd.randint(1, 4)):
        how = p.rnd.choice(["read"] * 12 + ["leave"] * 4 + ["cancel"] * 4 + ["broken"])
        body = {"content": p.text(30), "use_retrieval": False}
        if how in ("leave", "cancel"):
            body |= {"provider_id": "slow", "model": "m"}
        if how == "broken":
            body |= {"provider_id": "broken", "model": "m"}
        out = p.run_.no_model_until > time.time() - 5
        events = []
        with p.c.stream("POST", f"/api/conversations/{cid}/messages", json=body) as r:
            if r.status_code == 409 and b"repeated failures" in r.read():
                p.run_.done["provider set aside after failures"] += 1  # as it should be: the circuit breaker
                p.run_.stop.wait(3)
                continue
            if r.status_code == 429:
                p.run_.done["told to wait (429)"] += 1
                p.run_.stop.wait(2)
                continue
            if r.status_code != 200:
                raise Unexpected(f"chat: {r.status_code} {r.read()[:300]!r}")
            for line in r.iter_lines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:]))
                    if how == "leave" and len(events) > 4:
                        break
                    if how == "cancel" and len(events) == 5:
                        mid = next(e["message_id"] for e in events if "message_id" in e)
                        p.run_.call(p.run_.h.clients[p.user], "POST", f"/api/messages/{mid}/cancel", kind="cancel")
        expect = {"read": "complete", "leave": "complete", "cancel": "cancelled", "broken": "interrupted"}[how]
        end = time.monotonic() + 30
        while (last := p("GET", f"/api/conversations/{cid}", "read conversation")["messages"][-1])["status"] == "streaming" and time.monotonic() < end:
            time.sleep(0.5)
        out = out or p.run_.no_model_until > time.time() - 5
        if last["status"] != expect and not (how == "read" and out and last["status"] == "error") and not (how == "cancel" and last["status"] == "complete"):
            raise Unexpected(f"chat: {how} ended as {last['status']}: {last['error']}")
        p.mine[cid][last["id"]] = [last["status"], last["content"]]
        p.run_.done["answers " + last["status"]] += 1
    # An earlier conversation is still as it was, and a very old one goes
    old = p.rnd.choice(list(p.mine))
    have = {m["id"]: [m["status"], m["content"]] for m in p("GET", f"/api/conversations/{old}", "read conversation")["messages"]}
    lost = {k: v for k, v in p.mine[old].items() if have.get(k) != v}
    if lost:
        raise Unexpected(f"DATA LOSS: conversation {old}: {lost} is {[have.get(k) for k in lost]}")
    if len(p.mine) > 60:
        gone = next(iter(p.mine))
        p("DELETE", f"/api/conversations/{gone}", "delete conversation")
        del p.mine[gone]


def documents(p: Person) -> None:
    """Projects with documents and uploads: indexed, searched, asked about, deleted when they are old."""
    word = "q" + hashlib.sha256(str(p.rnd.random()).encode()).hexdigest()[:12]
    pid = p("POST", "/api/projects", "new project", json={"name": p.text(2)})["id"]
    texts = {f"docs/n{i}.md": f"# {p.text(3)}\n\n" + "\n\n".join(p.text(60) for _ in range(5)) for i in range(40)}
    texts["docs/n7.md"] += f"\n\nThe word is {word}.\n"
    for path, text in texts.items():
        p("PUT", f"/api/projects/{pid}/files/content", "write file", json={"path": path, "content": text})
    up = f"Upload up{word}. {p.text(50)}".encode()
    fid = p("POST", "/api/files", "upload", data={"project_id": pid, "kind": "document"}, files={"file": ("u.txt", up, "text/plain")})["id"]
    p("POST", f"/api/projects/{pid}/index", "index")
    p.mine[pid] = {"word": word, "files": texts, "upload": [fid, hashlib.sha256(up).hexdigest()]}
    for q in p.rnd.sample(list(p.mine), min(3, len(p.mine))):
        m = p.mine[q]
        for query in (m["word"], "up" + m["word"]):
            r = p("POST", f"/api/projects/{q}/search", "search", json={"query": query, "top_k": 5, "mode": "hybrid"})
            if not any(query in x["text"] for x in r["results"]):
                state = p("GET", f"/api/projects/{q}/index", "index state")
                if state.get("status") in ("interrupted", "stale", "indexing", "error"):
                    p("POST", f"/api/projects/{q}/index", "index")  # what a person does after an interruption
                    continue
                raise Unexpected(f"search: {query} not found in {q}, index is {state}")
        path = p.rnd.choice(list(m["files"]))
        if p("GET", f"/api/projects/{q}/files/content", "read file", params={"path": path})["content"] != m["files"][path]:
            raise Unexpected(f"DATA LOSS: {q}/{path} changed")
        if hashlib.sha256(p.run_.call(p.c, "GET", f"/api/files/{m['upload'][0]}/content", kind="read upload").content).hexdigest() != m["upload"][1]:
            raise Unexpected(f"DATA LOSS: upload {m['upload'][0]} changed")
    if len(p.mine) > 12:
        gone = next(iter(p.mine))
        p("DELETE", f"/api/projects/{gone}", "delete project")
        del p.mine[gone]


def coding(p: Person) -> None:
    """A repository: files, commits, patches, commands in the sandbox, and a run of the coding agent now and then."""
    pid = p("POST", "/api/projects", "new project", json={"name": "code " + p.text(1)})["id"]
    for path, text in CALC.items():
        p("PUT", f"/api/projects/{pid}/files/content", "write file", json={"path": path, "content": text})
    p("POST", f"/api/projects/{pid}/git/init", "git")
    expected = ""
    for i in range(6):
        expected += f"line {i} {p.text(5)}\n"
        p("PUT", f"/api/projects/{pid}/files/content", "write file", json={"path": "log.txt", "content": expected})
        p("POST", f"/api/projects/{pid}/git/commit", "git", json={"message": f"change {i}"})
        patch = p("POST", f"/api/projects/{pid}/patches", "patch", json={"title": "x", "edits": {"notes.txt": expected}})["id"]
        p("POST", f"/api/projects/{pid}/patches/{patch}/decision", "patch", json={"approve": True})
        x = p("POST", f"/api/projects/{pid}/executions", "command", json={"command": f"echo once-{i} >> ran.txt; wc -l < log.txt"})["id"]
        end = time.monotonic() + 60
        while (e := p("GET", f"/api/projects/{pid}/executions/{x}", "command state"))["status"] in ("queued", "running") and time.monotonic() < end:
            time.sleep(0.3)
        if e["status"] != "completed" and not p.run_.disturbed():
            raise Unexpected(f"command: {e['status']} {e['error']} {e.get('output', '')[:200]}")
    ran = p("GET", f"/api/projects/{pid}/files/content", "read file", params={"path": "ran.txt"})["content"].split()
    if len(ran) != len(set(ran)):
        raise Unexpected(f"DOUBLE EXECUTION: {ran}")
    if p.run_.no_model_until < time.time() - 5:
        try:
            complete_run(Patient(p), pid)  # type: ignore[arg-type]
            p.run_.done["agent runs completed"] += 1
        except (Unexpected, SystemExit):
            if p.run_.no_model_until < time.time() - 5:
                raise
            p.run_.done["agent runs that an outage met"] += 1  # it began after the question above
    log = p("GET", f"/api/projects/{pid}/git/log", "git")
    if len(log if isinstance(log, list) else log.get("commits", [])) < 6:
        raise Unexpected(f"git: {log}")
    p.mine[pid] = {}
    if len(p.mine) > 5:
        gone = next(iter(p.mine))
        p("DELETE", f"/api/projects/{gone}", "delete project")
        del p.mine[gone]


def looking(p: Person) -> None:
    """Somebody with many open tabs."""
    for url in ("/api/projects", "/api/conversations", "/api/admin/status", "/api/providers", "/api/auth/status", "/healthz"):
        p("GET", url, "pages")
    p.run_.stop.wait(2)


def burst(run: Run, clients: int = 20) -> None:
    """Many browsers at once for a moment; afterwards the threads that answered them end one by one."""
    def one() -> None:
        try:
            c = run.h.login("bob")
            for _ in range(5):
                run.call(c, "GET", "/api/conversations", kind="parallel pages")
            c.close()
        except Exception as exc:
            if not run.disturbed():
                run.log("events.jsonl", kind="UNEXPECTED", who="burst", what=f"{type(exc).__name__}: {exc}"[:600])

    threads = [threading.Thread(target=one, daemon=True) for _ in range(clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)


# -- the operator --------------------------------------------------------------------------------------------------------
def process(h: Host, service: str) -> tuple[int, str]:
    cid = h.compose("ps", "-q", service, ok=False).stdout.strip()
    pid = sh("docker", "inspect", "-f", "{{.State.Pid}}", cid, ok=False).stdout.strip() if cid else ""
    children = Path(f"/proc/{pid}/task/{pid}/children")  # process 1 only starts the application and collects its children
    pid = (children.read_text().split() or [pid])[0] if pid and children.is_file() else pid
    return (int(pid) if pid.isdigit() else 0), cid


def sample(h: Host) -> dict[str, Any]:
    """Read from the outside, so that measuring does not change the container."""
    out: dict[str, Any] = {}
    for service in ("app", "sandbox-broker"):
        pid, _ = process(h, service)
        if not pid:
            out[service] = None
            continue
        try:
            status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            out[service] = {"pid": pid, "rss_mb": round(int(status["VmRSS"].split()[0]) / 1024, 1), "threads": int(status["Threads"]),
                            "fds": len(os.listdir(f"/proc/{pid}/fd")), "cpu_s": (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")}
            group = Path(f"/proc/{pid}/cgroup").read_text().strip().splitlines()
            for line in group:
                _, ctl, path = line.split(":", 2)
                base = Path("/sys/fs/cgroup") / ("memory" if ctl else "") / path.lstrip("/")
                for f in ("memory.current", "memory.usage_in_bytes"):
                    if (ctl in ("", "memory")) and (base / f).is_file():
                        out[service]["cgroup_mb"] = round(int((base / f).read_text()) / 1e6, 1)
        except (OSError, KeyError, ValueError):
            out[service] = None
    size = lambda p: p.stat().st_size if p.exists() else 0  # noqa: E731
    out["db_mb"], out["wal_mb"] = (round(size(h.data / f) / 1e6, 2) for f in ("airag.db", "airag.db-wal"))
    out["tmp_files"] = sum(1 for _ in (h.data / "tmp").iterdir()) if (h.data / "tmp").is_dir() else 0
    out["data_mb"] = round(int(sh("du", "-sk", h.data, ok=False).stdout.split()[0]) / 1000, 1)
    out["sandbox_containers"] = len(sh("docker", "ps", "-aq", "--filter", "label=airag.execution", ok=False).stdout.split())
    return out


def operate(run: Run, until: float, minutes: float) -> None:
    h = run.h
    last_backup = last_outage = last_rest = time.time()
    plan = [(k, m) for k, m in RESTARTS if m > minutes]
    m = max(RESTARTS[-1][1], minutes) + RESTART_EVERY
    while len(plan) < 40:
        plan.append((("orderly", "kill")[len(plan) % 2], m))
        m += RESTART_EVERY
    while time.time() < until:
        t = time.time()
        with run.lock:
            done = dict(run.done)
            ms = {k: round(1000 * statistics.median(v), 1) for k, v in run.latency.items() if v}
            p95 = {k: round(1000 * sorted(v)[int(len(v) * 0.95)], 1) for k, v in run.latency.items() if v}
        run.log("samples.jsonl", **sample(h), done=done, median_ms=ms, p95_ms=p95, resting=run.rest.is_set())
        run.watch()
        if t - last_rest > REST_EVERY:
            run.rest.set()
            last_rest = t
        elif run.rest.is_set():
            if t - last_rest > REST_S:
                run.rest.clear()
                run.log("events.jsonl", kind="rest", what="nobody worked, bursts of 20 browsers", seconds=round(t - last_rest))
            else:
                burst(run)
        if t - last_outage > OUTAGE_EVERY:
            last_outage = t
            run.no_model_until = t + OUTAGE_S + 45  # after three failures a provider is left alone for 30 seconds
            sh("docker", "stop", "-t", "1", f"{h.project}-model")
            time.sleep(OUTAGE_S)
            sh("docker", "start", f"{h.project}-model")
            run.log("events.jsonl", kind="outage", what="model server away", seconds=OUTAGE_S)
        if t - last_backup > BACKUP_EVERY:
            last_backup = begin = time.time()
            b = h.ctl("backup", ok=False)
            seconds = round(time.time() - begin, 1)
            names = sorted((h.data / "backups").glob("airag-backup-*.tar.gz"))
            v = h.ctl("verify", names[-1].name, ok=False) if names else b
            check = h.sql("PRAGMA integrity_check")
            good = b.returncode == 0 and v.returncode == 0 and check == [["ok"]]
            run.log("events.jsonl", kind="backup" if good else "UNEXPECTED", what="" if good else (b.stderr + v.stderr + str(check))[:600], seconds=seconds,
                    mb=round(names[-1].stat().st_size / 1e6, 2) if names else 0)
            h.ctl("prune", "3", ok=False)
        if plan and time.time() - run.begin > plan[0][1] * 60:
            kind, _ = plan.pop(0)
            run.calm_from = time.time() + 300
            t = time.time()
            if kind == "kill":
                os.kill(process(h, "app")[0], 9)  # Docker starts it again
            else:
                h.ctl("restart")
            while h.ctl("health", ok=False).returncode:
                if time.time() - t > 120:
                    run.log("events.jsonl", kind="UNEXPECTED", what=f"no health 120 s after {kind}")
                    break
                time.sleep(0.5)
            run.log("events.jsonl", kind="restart", what=kind, seconds=round(time.time() - t, 1))
            run.calm_from = time.time() + 10
        run.stop.wait(max(0.0, SAMPLE_EVERY - (time.time() - t)))


def slope(points: list[tuple[float, float]]) -> float:
    """MB per hour, from a straight line through the points."""
    if len(points) < 10:
        return float("nan")
    return statistics.linear_regression([x / 3600 for x, _ in points], [y for _, y in points]).slope


def report(work: Path) -> dict[str, Any]:
    segments = json.loads((work / "segments.json").read_text())
    samples = [json.loads(x) for x in (work / "samples.jsonl").read_text().splitlines()]
    events = [json.loads(x) for x in (work / "events.jsonl").read_text().splitlines()] if (work / "events.jsonl").exists() else []
    lives: dict[int, list[dict[str, Any]]] = {}
    for s in samples:
        if s.get("app"):
            lives.setdefault(s["app"]["pid"], []).append(s)
    out: dict[str, Any] = {
        "segments": [{"hours": round((s["end"] - s["begin"]) / 3600, 2), "commit": s["commit"], "image": s["image"]} for s in segments],
        "events": dict(Counter(e["kind"] for e in events)),
        "unexpected": [e for e in events if e["kind"] == "UNEXPECTED"],
        "operations": {},
        "processes": [],
    }
    total: Counter[str] = Counter()
    for i, _ in enumerate(segments):
        if own := [s for s in samples if s.get("segment", 0) == i]:
            total.update(own[-1]["done"])
    out["operations"] = dict(total.most_common())
    for own in lives.values():
        warm = [s for s in own if s["t"] - own[0]["t"] > 600]
        cpu = [(b["app"]["cpu_s"] - a["app"]["cpu_s"]) / (b["t"] - a["t"]) for a, b in zip(own, own[1:], strict=False) if b["t"] > a["t"]]
        out["processes"].append({
            "minutes": round((own[-1]["t"] - own[0]["t"]) / 60), "rss_mb_first_last_max": [own[0]["app"]["rss_mb"], own[-1]["app"]["rss_mb"], max(s["app"]["rss_mb"] for s in own)],
            "rss_mb_per_hour_after_10_min": round(slope([(s["t"], s["app"]["rss_mb"]) for s in warm]), 1), "cpu_percent_mean": round(100 * statistics.mean(cpu), 1) if cpu else None,
            "fds_first_last_max": [own[0]["app"]["fds"], own[-1]["app"]["fds"], max(s["app"]["fds"] for s in own)],
            "fds_per_hour_after_10_min": round(slope([(s["t"], s["app"]["fds"]) for s in warm]), 1), "threads_max": max(s["app"]["threads"] for s in own)})
    last = [s for s in samples if s.get("db_mb")]
    out["storage"] = {k: [last[0][k], last[len(last) // 2][k], last[-1][k], max(s[k] for s in last)] for k in ("db_mb", "wal_mb", "data_mb", "tmp_files", "sandbox_containers")}
    out["backups"] = [{"minute": round(e["t"] / 60), "seconds": e["seconds"], "mb": e["mb"]} for e in events if e["kind"] == "backup"]
    out["restarts"] = [{"minute": round(e["t"] / 60), "kind": e["what"], "healthy_after_s": e["seconds"]} for e in events if e["kind"] == "restart"]
    out["median_ms"], out["p95_ms"] = samples[-1]["median_ms"], samples[-1]["p95_ms"]
    first_hour = [s for s in samples if s["t"] < 3600 or s is samples[0]][-1]
    out["median_ms_after_an_hour"] = first_hour["median_ms"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", default="airag:local")
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--hours", type=float, default=5.0)
    ap.add_argument("--port", type=int, default=18600)
    ap.add_argument("--faster", type=float, default=1.0, help="to try the script itself: all intervals are shorter by this factor")
    ap.add_argument("--restart-every", type=float, default=80, help="minutes between two restarts after the first hour")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--remove", action="store_true", help="remove containers and data at the end; the records stay")
    args = ap.parse_args()
    work: Path = args.work.resolve()
    if args.report:
        print(json.dumps(report(work), indent=1))
        return 0
    work.mkdir(parents=True, exist_ok=True)
    drill.RUN = "stability"
    global RESTARTS, RESTART_EVERY, BACKUP_EVERY, OUTAGE_EVERY, OUTAGE_S, SAMPLE_EVERY, REST_EVERY, REST_S
    BACKUP_EVERY, OUTAGE_EVERY, OUTAGE_S, SAMPLE_EVERY, REST_EVERY, REST_S = (
        x / args.faster for x in (BACKUP_EVERY, OUTAGE_EVERY, OUTAGE_S, SAMPLE_EVERY, REST_EVERY, REST_S))
    RESTARTS, RESTART_EVERY = [(k, m / args.faster) for k, m in RESTARTS], args.restart_every / args.faster
    seg_file = work / "segments.json"
    segments = json.loads(seg_file.read_text()) if seg_file.exists() else []
    commit = sh("git", "rev-parse", "HEAD", cwd=drill.ROOT).stdout.strip()[:12] + ("+" if sh("git", "status", "--porcelain", cwd=drill.ROOT).stdout else "")
    fresh = not (work / "checkout-S").exists()
    if fresh:
        h = Host(work, "S", args.image, port=args.port, uid=1000, data=work / "data", init=["--profile", "standard", "--sandbox", "--memory", "2g", "--cpus", "2"])
        h.ctl("start")
        for u in PASSWORDS:
            h.airag("user", "create", u, *(["--admin"] if u == "alice" else []), "--password-stdin", stdin=PASSWORDS[u] + "\n")
        h.model()
    else:
        h = Host.__new__(Host)
        h.name, h.port, h.uid, h.data, h.dir, h.project, h.clients = "S", args.port, 1000, work / "data", work / "checkout-S", "airag-stability-s", {}
        h.image = f"{h.project}:local"
        h.ctl("start")
        sh("docker", "start", f"{h.project}-model", ok=False)
    al = h.login("alice")
    for name, config in {"slow": {"mode": "lorem", "token_delay_ms": 40}, "broken": {"mode": "lorem", "token_delay_ms": 5, "fail": "after_tokens", "fail_after_tokens": 6}}.items():
        drill.good(al.put(f"/api/providers/{name}", json={"id": name, "kind": "simulated", "display_name": name, "locality": "local",
                                                          "approved_classifications": ["public", "private"], "config": {**config, "models": [{"id": "m"}]}}))
    drill.good(al.put("/api/providers/drill", json={"id": "drill", "kind": "openai_compatible", "display_name": "Drill", "locality": "local",
                                                    "base_url": f"http://{drill.MODEL_HOST}:9000/v1", "approved_classifications": ["public", "private", "sensitive"],
                                                    "config": {"models": [{"id": "scripted"}], "default_model": "scripted"}}))
    for u in PASSWORDS:
        h.login(u)
    begin = segments[0]["begin"] if segments else time.time()
    segments.append({"begin": time.time(), "end": time.time(), "commit": commit, "image": sh("docker", "inspect", "-f", "{{.Id}}", h.image).stdout.strip()[:19]})
    run = Run(h, work, begin, len(segments) - 1)
    people = run.people = [Person(run, "alice", chatting, 1), Person(run, "bob", documents, 2), Person(run, "alice", coding, 3), Person(run, "carol", chatting, 4), Person(run, "alice", looking, 5)]
    for p in people:
        p.start()
    beat = threading.Thread(target=heartbeat, args=(run, segments, seg_file), daemon=True)
    beat.start()
    try:
        operate(run, begin + args.hours * 3600, (time.time() - begin) / 60)
    finally:
        run.stop.set()
        for p in people:
            p.join(timeout=60)
        segments[-1]["end"] = time.time()
        seg_file.write_text(json.dumps(segments))
        final = {"integrity": h.sql("PRAGMA integrity_check"), "foreign_keys": len(h.sql("PRAGMA foreign_key_check")),
                 "streaming_left": h.sql("SELECT COUNT(*) FROM messages WHERE status='streaming'"), "log_errors": [
                     x[:400] for x in h.compose("logs", "--no-log-prefix", "app", ok=False).stdout.splitlines() if '"ERROR"' in x or "Traceback" in x][-20:]}
        (work / "final.json").write_text(json.dumps(final, indent=1))
        out = report(work) | {"final": final}
        (work / "report.json").write_text(json.dumps(out, indent=1))
        print(json.dumps(out, indent=1))
        if args.remove:
            h.remove()
    bad = [name for name, wrong in {
        "unexpected events": out["unexpected"], "integrity": final["integrity"] != [["ok"]], "foreign keys": final["foreign_keys"],
        "answers that never ended": final["streaming_left"] != [[0]], "errors in the log": final["log_errors"]}.items() if wrong]
    print("NOT IN ORDER: " + ", ".join(bad) if bad else "all in order")
    return 1 if bad else 0


def heartbeat(run: Run, segments: list[dict[str, Any]], file: Path) -> None:
    while not run.stop.wait(60):
        segments[-1]["end"] = time.time()
        tmp = file.with_suffix(".new")
        tmp.write_text(json.dumps(segments))
        tmp.replace(file)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.SubprocessError as exc:
        sys.exit(str(exc))
