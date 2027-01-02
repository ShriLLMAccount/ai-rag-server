#!/usr/bin/env python3
"""Moves a filled installation from machine to machine and checks that nothing is lost and nothing starts by itself.

    python scripts/migration_drill.py --image airag:local --work /tmp/drill [--source-image airag:rc6] [--files 60] [--json out.json]

Three "machines" on one Docker engine: each has its own checkout, compose project, data directory, user id, limits and ports, and
is driven with ./airagctl and the HTTP API like a real one. A is filled with synthetic data, backed up and removed before B is
set up; B is used, backed up and removed before C is set up. The model is a script in a container; nothing is inferred.
Needs Docker, the sandbox image, and the right to create files for other user ids (root, or a user namespace).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
PASSWORDS = {u: f"synthetic-{u}-password" for u in ("alice", "bob", "carol")}
MODEL_HOST = "model.example.invalid"

# A server that speaks the OpenAI protocol and answers by keyword. "SLOW" in a question keeps it busy: work that is interrupted.
MODEL = r'''
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PLAN = json.dumps({"understanding": "discounted subtracts the number instead of a percentage", "steps": [{"title": "Correct discounted",
  "description": "Compute the percentage", "kind": "code", "files": ["calc/prices.py"], "depends_on": []}], "acceptance": ["discounted(200, 10) is 180"]})
FIX = "SUMMARY: discounted applies a percentage.\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n    return price - percent\n=======\n    return price - price * percent / 100\n>>>>>>> REPLACE\nEDIT>>>\n"
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def out(self, body, kind="application/json"):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.out(json.dumps({"object": "list", "data": [{"id": "scripted"}]}).encode())
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = "\n".join(str(m["content"]) for m in req["messages"])
        if "SLOW" in text: time.sleep(900)
        answer = FIX if "<<<EDIT" in text else PLAN if '"understanding"' in text else "The synthetic answer mentions " + str(len(text)) + " characters."
        if req.get("stream"):
            ev = [{"choices": [{"index": 0, "delta": {"content": answer[i:i+40]}, "finish_reason": None}]} for i in range(0, len(answer), 40)]
            ev.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18}})
            self.out(("".join("data: " + json.dumps(e) + "\n\n" for e in ev) + "data: [DONE]\n\n").encode(), "text/event-stream")
        else:
            self.out(json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
                                 "usage": {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18}}).encode())
ThreadingHTTPServer(("0.0.0.0", 9000), H).serve_forever()
'''

# Runs inside the container: a digest of every table and every file, as the application's user sees them.
FINGERPRINT = r'''
import hashlib, json, os, sqlite3, subprocess, sys
os.environ["GIT_OPTIONAL_LOCKS"] = "0"  # else looking at the status writes the index
c = sqlite3.connect("/data/airag.db", timeout=30)
out = {"tables": {}, "columns": {}, "files": {}, "git": {}, "users": {}}
skip = {"sessions", "workers", "worker_enrollments", "sqlite_sequence", "settings"}
for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%' ORDER BY name").fetchall():
    if t in skip or "fts" in t: continue
    names = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
    out["columns"][t] = [n for n in KNOWN.get(t, names) if n in names]
    rows = sorted(hashlib.sha256(repr(r).encode()).hexdigest() for r in c.execute("SELECT " + ", ".join(f'"{n}"' for n in out["columns"][t] if n != "password_hash") + " FROM " + t))
    out["tables"][t] = [len(rows), hashlib.sha256("".join(rows).encode()).hexdigest()[:16]]
# The passwords are compared by themselves: on another machine they wait for a confirmation.
out["users"] = dict(c.execute("SELECT username, password_hash FROM users"))
out["integrity"] = c.execute("PRAGMA integrity_check").fetchone()[0]
out["foreign_keys"] = len(c.execute("PRAGMA foreign_key_check").fetchall())
for top in ("uploads", "workspaces", "patch-backups"):
    for root, dirs, files in os.walk("/data/" + top):
        dirs.sort()
        for d in dirs:
            p = os.path.join(root, d); st = os.lstat(p)
            out["files"][os.path.relpath(p, "/data") + "/"] = os.readlink(p) if os.path.islink(p) else "directory"
        for f in files:
            p = os.path.join(root, f); st = os.lstat(p)
            out["files"][os.path.relpath(p, "/data")] = ["link", os.readlink(p)] if os.path.islink(p) else [hashlib.sha256(open(p, "rb").read()).hexdigest(), bool(st.st_mode & 0o100), st.st_mtime_ns]
        for d in list(dirs):
            if d == ".git":
                g = lambda *a: subprocess.run(["git", "-c", "safe.directory=*", "-C", root, *a], capture_output=True, text=True)
                out["git"][os.path.basename(root)] = {"log": g("log", "--all", "--format=%H %s").stdout, "status": g("status", "--porcelain").stdout, "fsck": g("fsck", "--full").returncode}
print(json.dumps(out))
'''

CALC = {
    "calc/__init__.py": "",
    "calc/prices.py": 'def discounted(price, percent):\n    """Price after a discount in percent."""\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n',
    "tests/test_prices.py": "from calc.prices import discounted, total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n\n\ndef test_discounted():\n    assert discounted(200, 10) == 180\n",
    "README.md": "# Calc\n\nSmall price library.\n",
}

RUN = "drill"  # part of the names of containers and images, so that two drills can run at the same time
RESULTS: list[dict[str, Any]] = []
MEASURED: dict[str, Any] = {}


def check(name: str, good: Any, detail: Any = "") -> None:
    RESULTS.append({"check": name, "ok": bool(good), **({} if good else {"detail": str(detail)[:1000]})})
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f": {str(detail)[:1000]}"), flush=True)


def sh(*args: Any, stdin: str | None = None, ok: bool = True, **kw: Any) -> subprocess.CompletedProcess[str]:
    r = subprocess.run([str(a) for a in args], input=stdin, capture_output=True, text=True, check=False, **kw)
    if ok and r.returncode:
        raise SystemExit(f"{' '.join(map(str, args))[:300]} failed ({r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}")
    return r


def timed(name: str, fn: Callable[[], Any]) -> Any:
    t = time.monotonic()
    out = fn()
    MEASURED[name] = round(time.monotonic() - t, 2)
    return out


class Host:
    """One machine: a checkout, a .env, a data directory, a compose project."""

    def __init__(self, work: Path, name: str, image: str, *, port: int, uid: int, data: Path, init: list[str]) -> None:
        self.name, self.port, self.uid, self.data = name, port, uid, data
        self.dir, self.project = work / f"checkout-{name}", f"airag-{RUN}-{name.lower()}"
        self.image = f"{self.project}:local"
        for f in sh("git", "ls-files", "-co", "--exclude-standard", cwd=ROOT).stdout.splitlines():
            if (ROOT / f).is_file():
                (self.dir / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / f, self.dir / f)
        sh("docker", "tag", image, self.image)
        data.parent.mkdir(parents=True, exist_ok=True)
        self.ctl("init", "--data-dir", data, "--uid", uid, "--gid", uid, "--ui-port", port, "--worker-port", port + 1, *init)
        with (self.dir / ".env").open("a") as fh:
            fh.write(f"COMPOSE_PROJECT_NAME={self.project}\nAIRAG_IMAGE={self.image}\n")
        self.clients: dict[str, httpx.Client] = {}

    def ctl(self, *args: Any, stdin: str | None = None, ok: bool = True) -> subprocess.CompletedProcess[str]:
        return sh("./airagctl", "--yes", *args, stdin=stdin, ok=ok, cwd=self.dir)

    def compose(self, *args: Any, stdin: str | None = None, ok: bool = True) -> subprocess.CompletedProcess[str]:
        return sh("docker", "compose", "--profile", "sandbox", *args, stdin=stdin, ok=ok, cwd=self.dir)

    def airag(self, *args: Any, stdin: str | None = None, ok: bool = True) -> subprocess.CompletedProcess[str]:
        return self.compose("exec", "-T", "app", "airag", *args, stdin=stdin, ok=ok)

    def python(self, code: str) -> Any:
        return json.loads(self.compose("exec", "-T", "app", "python", "-", stdin=code).stdout)

    def sql(self, query: str) -> list[Any]:
        return self.python(f"import json, sqlite3; print(json.dumps(sqlite3.connect('/data/airag.db', timeout=30).execute({query!r}).fetchall()))")

    def model(self) -> None:
        """The model server, reachable under the same name on every machine."""
        sh("docker", "run", "-d", "--name", f"{self.project}-model", "--network", f"{self.project}_default", "--network-alias", MODEL_HOST,
           "--read-only", "--cap-drop", "ALL", "--user", "65534", "--entrypoint", "python", self.image, "-c", MODEL)

    def login(self, user: str) -> httpx.Client:
        c = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=120, trust_env=False)
        r = c.post("/api/auth/login", json={"username": user, "password": PASSWORDS[user]})
        r.raise_for_status()
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        self.clients[user] = c
        return c

    def peak_mb(self) -> float | None:
        r = self.compose("exec", "-T", "app", "sh", "-c", "cat /sys/fs/cgroup/memory.peak 2>/dev/null || cat /sys/fs/cgroup/memory/memory.max_usage_in_bytes", ok=False)
        return round(int(r.stdout) / 1e6, 1) if r.returncode == 0 and r.stdout.strip().isdigit() else None

    def remove(self) -> None:
        """The machine is gone: containers, checkout and data."""
        for c in self.clients.values():
            c.close()
        sh("docker", "rm", "-f", f"{self.project}-model", ok=False)
        if self.dir.exists():
            self.compose("down", "--remove-orphans", "--timeout", "15", ok=False)
        for name in (self.image, *(f"airag-{what}:{self.project}" for what in ("new", "previous", "undone"))):
            sh("docker", "image", "rm", name, ok=False)
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)


def good(r: httpx.Response) -> Any:
    if r.status_code >= 400:
        raise SystemExit(f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:500]}")
    return r.json()


def until(what: str | Callable[[], str], condition: Callable[[], Any], timeout: float = 90) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := condition():
            return value
        time.sleep(0.3)
    raise SystemExit(f"timeout: {what() if callable(what) else what}")


# -- machine A ----------------------------------------------------------------------------------------------------------
WORDS = "harbor lantern copper meadow signal orbit velvet cedar granite tunnel compass ribbon falcon ember willow quartz".split()


def new_run(c: httpx.Client, pid: str, request: str) -> dict[str, Any]:
    body = {"request": request, "kind": "bugfix", "test_command": "python -m pytest -q", "roles": {"default": {"provider_id": "drill", "model": "scripted"}},
            "add_tests": False, "edit_format": "blocks", "strategy": "standard", "plan": "always", "acceptance_tests": "never"}
    r = c.post(f"/api/projects/{pid}/agent/runs", json=body)
    if r.status_code == 422:  # before 0.1.0rc6 there was one strategy, and a plan always waited
        r = c.post(f"/api/projects/{pid}/agent/runs", json={k: v for k, v in body.items() if k not in ("strategy", "plan", "acceptance_tests")})
    return good(r)


def run_until(c: httpx.Client, rid: str, *states: str) -> dict[str, Any]:
    seen: list[str] = []

    def there() -> Any:
        r = good(c.get(f"/api/agent/runs/{rid}"))
        if r["state"] not in seen[-1:]:
            seen.append(r["state"])
        if r["state"] in ("FAILED", "PAUSED", "BLOCKED") and r["state"] not in states:
            raise SystemExit(f"run {rid} is {r['state']}: {r.get('reason')}")
        return r if r["state"] in states else None
    return until(lambda: f"{rid} in one of {states}; it went through {seen}", there)


def decide(c: httpx.Client, run: dict[str, Any], decision: str = "approve", **kw: Any) -> httpx.Response:
    a = run["approval"]
    return c.post(f"/api/agent/runs/{run['id']}/decision", json={"approval_id": a["id"], "digest": a["digest"], "decision": decision, **kw})


def complete_run(c: httpx.Client, pid: str) -> str:
    run = new_run(c, pid, "discounted(200, 10) must be 180.")
    for _ in range(6):
        run = run_until(c, run["id"], "AWAITING_PLAN_APPROVAL", "AWAITING_PATCH_APPROVAL", "AWAITING_EXECUTION_APPROVAL", "AWAITING_FINAL_APPROVAL", "COMPLETED")
        if run["state"] == "COMPLETED":
            return run["id"]
        kw = {"run_tests": True, "command": "python -m pytest -q"} if run["state"] == "AWAITING_PATCH_APPROVAL" else {}
        good(decide(c, run, **kw))
    raise SystemExit(f"the run did not complete: {run['state']}")


def fill(a: Host, files: int) -> dict[str, Any]:
    """Three people with several projects each, and work in every state."""
    rnd = random.Random(7)  # noqa: S311 - synthetic text
    for u in PASSWORDS:
        a.airag("user", "create", u, *(["--admin"] if u == "alice" else []), "--password-stdin", stdin=PASSWORDS[u] + "\n")
    al, bo, ca = (a.login(u) for u in PASSWORDS)
    drill = {"id": "drill", "kind": "openai_compatible", "display_name": "Drill", "locality": "local",
             "base_url": f"http://{MODEL_HOST}:9000/v1", "approved_classifications": ["public", "private", "sensitive"],
             "config": {"models": [{"id": "scripted"}], "default_model": "scripted"}}
    if al.put("/api/providers/drill", json=drill).status_code != 200:  # since RC8 only this computer itself is "local"
        good(al.put("/api/providers/drill", json={**drill, "locality": "private_remote"}))
    ids: dict[str, Any] = {"projects": {}, "conversations": {}, "secret": {}}
    for user, c in a.clients.items():
        for n in range(3):
            pid = good(c.post("/api/projects", json={"name": f"{user} project {n}", "description": "synthetic", "classification": ["private", "public", "sensitive"][n]}))["id"]
            ids["projects"].setdefault(user, []).append(pid)
            word = ids["secret"][pid] = f"zebra{user}{n}quill"
            for i in range(files // 9):
                text = f"# Note {i}\n\n" + "\n\n".join(" ".join(rnd.choices(WORDS, k=60)) for _ in range(6))
                if i == 0:
                    text += f"\n\nThe unusual word of this project is {word}.\n"
                good(c.put(f"/api/projects/{pid}/files/content", json={"path": f"docs/note{i}.md", "content": text}))
            doc = f"An uploaded document. The upload code is up{word}.\n" * 3
            fid = good(c.post("/api/files", data={"project_id": pid, "kind": "document"}, files={"file": (f"{user}-{n}.txt", doc.encode(), "text/plain")}))["id"]
            ids.setdefault("uploads", {})[pid] = [fid, hashlib.sha256(doc.encode()).hexdigest()]
            good(c.post(f"/api/projects/{pid}/index"))
            good(c.post(f"/api/projects/{pid}/memory", json={"kind": "decision", "text": f"Decision {n} of {user}: use {word}."}))
            conv = good(c.post("/api/conversations", json={"project_id": pid, "provider_id": "drill", "model": "scripted", "title": f"Talk about {word}",
                                                           "classification": ["private", "public", "sensitive"][n]}))["id"]
            for q in ("What is in the notes?", f"Where is {word}?"):
                good(c.post(f"/api/conversations/{conv}/messages", json={"content": q, "stream": False}))
            ids["conversations"].setdefault(user, []).append(conv)
    # Alice's first project is code with a history.
    p = ids["code"] = ids["projects"]["alice"][0]
    for path, text in CALC.items():
        good(al.put(f"/api/projects/{p}/files/content", json={"path": path, "content": text}))
    good(al.post(f"/api/projects/{p}/git/init"))
    for i in range(4):
        good(al.put(f"/api/projects/{p}/files/content", json={"path": "CHANGES.md", "content": f"change {i}\n" * (i + 1)}))
        good(al.post(f"/api/projects/{p}/git/commit", json={"message": f"Synthetic change {i}"}))
    good(al.post(f"/api/projects/{p}/files/mkdir", json={"path": "empty/inner"}))
    a.compose("exec", "-T", "app", "sh", "-c", f"cd /data/workspaces/{p} && ln -s README.md link.md && chmod 755 calc/prices.py && git gc -q")
    # A generated patch that was applied, one that waits, one that will not fit any more.
    applied = good(al.post(f"/api/projects/{p}/patches", json={"title": "applied", "edits": {"README.md": "# Calc\n\nChanged by a patch.\n"}}))["id"]
    good(al.post(f"/api/projects/{p}/patches/{applied}/decision", json={"approve": True}))
    ids["waiting_patch"] = good(al.post(f"/api/projects/{p}/patches", json={"title": "waiting", "edits": {"notes.txt": "from a patch\n"}}))["id"]
    ids["stale_patch"] = good(al.post(f"/api/projects/{p}/patches", json={"title": "stale", "edits": {"docs/note1.md": "replaced by a patch\n"}}))["id"]
    # Commands: one has run, one waits for approval, one is running when the backup is made.
    done = good(al.post(f"/api/projects/{p}/executions", json={"command": "echo ran-once >> ran.txt; id -u"}))["id"]
    until("the first command", lambda: good(al.get(f"/api/projects/{p}/executions/{done}"))["status"] == "completed")
    ids["done"] = done
    ids["waiting_command"] = good(al.post(f"/api/projects/{p}/executions", json={"command": "echo from-approval >> ran.txt", "origin": "model"}))["id"]
    # Coding runs: completed, waiting for a decision, and in the middle of a question to the model.
    ids["completed_run"] = complete_run(al, p)
    q, w = ids["projects"]["alice"][1:]
    for pid in (q, w):
        for path, text in CALC.items():
            good(al.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": text}))
    ids["waiting_run"] = new_run(al, w, "discounted(300, 10) must be 270.")["id"]
    run_until(al, ids["waiting_run"], "AWAITING_PLAN_APPROVAL")
    ids["busy_run"] = new_run(al, q, "SLOW: discounted(200, 10) must be 180.")["id"]
    ids["running_command"] = good(al.post(f"/api/projects/{p}/executions", json={"command": "echo long-start >> ran.txt; sleep 600; echo long-end >> ran.txt"}))["id"]
    until("the long command", lambda: "long-start" in good(al.get(f"/api/projects/{p}/files/content", params={"path": "ran.txt"}))["content"])
    for user, c in a.clients.items():
        for pid in ids["projects"][user]:
            good(c.post(f"/api/projects/{pid}/index"))
    ids["worker_token"] = None
    ids["cookie"] = dict(al.cookies)
    return ids


def fingerprint(h: Host, known: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """`known`: the columns of an older version. A migration may add some; what stood in the others has to be there still."""
    return h.python(f"KNOWN = {known or {}!r}\n" + FINGERPRINT)


# provider_lists: what a provider said it offers, stored so that it need not be asked at once after a restart; it is asked again anyway.
CHANGED_BY_THE_FIRST_START = {"provider_lists", "agent_runs", "agent_events", "agent_steps", "agent_approvals", "executions", "audit_log", "messages", "workflow_runs", "agent_items", "inference_jobs"}


def compare(name: str, before: dict[str, Any], after: dict[str, Any], *, started: bool, going_on: bool = False, moved: bool = False) -> None:
    differ = [t for t in before["tables"] if before["tables"][t] != after["tables"].get(t)]
    # After a restore interrupted work waits. After an upgrade in place it goes on, and looks at the project's memory again.
    allowed = (CHANGED_BY_THE_FIRST_START if started else set()) | ({"project_memory", "schema_migrations"} if going_on else set())
    lost = [t for t in before["tables"] if after["tables"].get(t, [0])[0] < before["tables"][t][0]]
    check(f"{name}: every table has the same rows" + (", except the states of interrupted work" if started else ""), not (set(differ) - allowed) and not lost,
          [differ, lost])
    files = {k for k in before["files"].keys() | after["files"].keys() if before["files"].get(k) != after["files"].get(k)}
    check(f"{name}: {len(before['files'])} files and directories are the same (content, executable, time, links)", not files,
          [[k, before["files"].get(k), after["files"].get(k)] for k in sorted(files)[:4]])
    check(f"{name}: password hashes are the same" + (", and wait" if moved else ""), {u: ("held$" + h if moved and not h.startswith("held$") else h) for u, h in before["users"].items()} == after["users"])
    check(f"{name}: Git histories are the same and pass fsck", before["git"] == after["git"] and all(g["fsck"] == 0 for g in after["git"].values()),
          [before["git"], after["git"]])
    check(f"{name}: database integrity and references", after["integrity"] == "ok" and after["foreign_keys"] == 0)


# -- moving -------------------------------------------------------------------------------------------------------------
def back_up(h: Host, work: Path, label: str) -> tuple[Path, dict[str, Any]]:
    timed(f"{label}: airagctl backup (s)", lambda: h.ctl("backup"))
    name = h.ctl("backups").stdout.split()[0]
    out = work / f"moving-{h.name}" / name
    out.parent.mkdir()
    timed(f"{label}: export (s)", lambda: h.ctl("export-backup", name, out))
    info = json.loads(h.ctl("verify", name).stdout)
    MEASURED[f"{label}: archive (bytes)"] = out.stat().st_size
    MEASURED[f"{label}: data in it (bytes)"] = info["data_bytes"] if "data_bytes" in info else info.get("bytes")
    check(f"{label}: the archive is private and passes its check", out.stat().st_mode & 0o077 == 0 and info.get("ok", True), info)
    return out, info


def refused_archives(h: Host, good_one: Path) -> None:
    """Damaged archives do not touch the installation."""
    raw = good_one.read_bytes()
    for what, content in {"cut off": raw[: len(raw) // 2], "changed": raw[: len(raw) // 2] + bytes([raw[len(raw) // 2] ^ 1]) + raw[len(raw) // 2 + 1:], "no archive": b"x" * 5000}.items():
        bad = good_one.with_name("airag-backup-20200101T000000Z.tar.gz")
        bad.write_bytes(content)
        r = h.ctl("restore", bad, ok=False)
        check(f"{h.name}: an archive that is {what} is refused", r.returncode != 0 and "Traceback" not in r.stderr, r.stderr)
        bad.unlink()
        for f in (h.data / "backups").glob("airag-backup-20200101*"):
            f.unlink()
    check(f"{h.name}: the application still runs after that", h.ctl("health", ok=False).returncode == 0)


def arrive(h: Host, archive: Path, reference: dict[str, Any], ids: dict[str, Any], *, sandbox: bool) -> None:
    """Restore on a machine that never saw the data, and use it like its owner would."""
    n = h.name
    dry = h.ctl("--dry-run", "restore", archive.name if (h.data / "backups" / archive.name).exists() else archive, ok=False)
    check(f"{n}: a dry run changes nothing", dry.returncode == 0 and not (h.data / "airag.db").exists(), dry.stderr)
    timed(f"{n}: import and restore (s)", lambda: h.ctl("restore", archive))
    timed(f"{n}: start until healthy (s)", lambda: h.ctl("start"))
    time.sleep(12)  # background work had its chance
    after = fingerprint(h)
    compare(f"{n} after its first start", reference, after, started=True, moved=True)
    owners = {p.lstat().st_uid for p in [h.data, *h.data.rglob("*")]}
    check(f"{n}: everything belongs to user {h.uid}, nothing to root", owners == {h.uid}, owners)
    check(f"{n}: the data directory is private", h.data.stat().st_mode & 0o077 == 0)

    p, code = ids["code"], ids["projects"]["alice"][1]
    r = httpx.get(f"http://127.0.0.1:{h.port}/api/projects", cookies=ids["cookie"], trust_env=False)
    check(f"{n}: a session of the old machine is not valid", r.status_code == 401, r.status_code)
    bad = httpx.post(f"http://127.0.0.1:{h.port}/api/auth/login", json={"username": "alice", "password": "wrong-password-1"}, trust_env=False)
    check(f"{n}: a wrong password is refused", bad.status_code == 401)
    early = [httpx.post(f"http://127.0.0.1:{h.port}/api/auth/login", json={"username": u, "password": p}, trust_env=False) for u, p in PASSWORDS.items()]
    check(f"{n}: on another machine the old passwords let nobody in by themselves", [(r.status_code, r.json().get("code")) for r in early] == [(403, "sign_in_held")] * 3, early)
    h.ctl("user", "confirm", "alice")
    h.ctl("user", "confirm", "--all", "--yes")
    al, bo, _ = (h.login(u) for u in PASSWORDS)
    check(f"{n}: after the confirmation at the machine everybody signs in with the old password", True)

    # This machine has never seen what was decided and spent on the other one after the backup
    c = good(al.get("/api/connections"))
    check(f"{n}: nothing leaves the own network until somebody has said what was used since the backup", c["held"] and c["mode"] == "own_network", c)
    check(f"{n}: a choice of the mode does not end that", good(al.put("/api/connections", json={"mode": "normal"}))["mode"] == "own_network")
    said = h.ctl("reconcile")
    check(f"{n}: what is known is shown, and nothing is changed by looking", "--confirm" in said.stdout and good(al.get("/api/connections"))["held"], said.stdout)
    h.ctl("reconcile", "--confirm")
    c = good(al.get("/api/connections"))
    check(f"{n}: after the reconciliation the chosen mode applies, while the application runs", not c["held"] and c["mode"] == "normal", c)

    # What each person had
    for user, c in h.clients.items():
        have = {x["id"] for x in good(c.get("/api/projects"))}
        convs = {x["id"] for x in good(c.get("/api/conversations"))}
        check(f"{n}: {user} has exactly the own projects and conversations",
              set(ids["projects"][user]) <= have and set(ids["conversations"][user]) <= convs
              and not any(q in have for u, ps in ids["projects"].items() if u != user for q in ps), [have, convs])
        found = []
        for pid in ids["projects"][user]:
            for query in (ids["secret"][pid], "up" + ids["secret"][pid]):
                hits = good(c.post(f"/api/projects/{pid}/search", json={"query": query, "top_k": 3, "mode": "hybrid"}))["results"]
                found.append(any(query in x["text"] for x in hits))
        check(f"{n}: {user} finds documents and uploads by search", all(found), found)
        fine = []
        for pid in ids["projects"][user]:
            fid, sha = ids["uploads"][pid]
            fine.append(hashlib.sha256(c.get(f"/api/files/{fid}/content").content).hexdigest() == sha)
            fine.append(any(ids["secret"][pid] in m["text"] for m in good(c.get(f"/api/projects/{pid}/memory"))["items"]))
        conv = good(c.get(f"/api/conversations/{ids['conversations'][user][0]}"))
        fine.append(len(conv["messages"]) >= 4)
        check(f"{n}: {user}'s uploads, memory and conversations are readable", all(fine), fine)

    # What nobody else may see
    codes = [bo.get(u).status_code for u in (f"/api/projects/{p}", f"/api/projects/{p}/files/content?path=README.md", f"/api/projects/{p}/patches", f"/api/projects/{p}/git/log",
                                            f"/api/agent/runs/{ids['completed_run']}", f"/api/conversations/{ids['conversations']['alice'][0]}",
                                            f"/api/files/{ids['uploads'][p][0]}/content", f"/api/projects/{p}/memory")]
    codes.append(bo.post(f"/api/projects/{p}/search", json={"query": ids["secret"][p]}).status_code)
    codes.append(bo.post(f"/api/projects/{p}/executions/{ids['waiting_command']}/decision", json={"approve": True}).status_code)
    check(f"{n}: another user sees and decides nothing of it", set(codes) == {404}, codes)
    check(f"{n}: administration is for administrators", bo.get("/api/admin/status").status_code == 403)

    # Work that was going on
    states = dict(h.sql("SELECT id, state FROM agent_runs"))
    check(f"{n}: the completed run is still completed", states[ids["completed_run"]] == "COMPLETED", states)
    # Data of 0.1.0rc5: the newer version makes the plan without a model, so this run had stopped to ask a person before the move.
    expected = ids["busy_state"] if ids["busy_state"].startswith("AWAITING") else "PAUSED"
    check(f"{n}: the run that was in the middle of a question is {expected}", states[ids["busy_run"]] == expected, states)
    check(f"{n}: the run that waited for a decision still waits", states[ids["waiting_run"]] == "AWAITING_PLAN_APPROVAL", states)
    report = al.get(f"/api/agent/runs/{ids['completed_run']}/report")
    check(f"{n}: the history of the completed run is readable", report.status_code == 200 and len(report.text) > 200)
    ex = dict(h.sql("SELECT id, status FROM executions"))
    check(f"{n}: the command that was running is over, and the one that waited still waits",
          ex[ids["running_command"]] in ("interrupted", "failed", "cancelled") and ex[ids["waiting_command"]] == "pending_approval", ex)
    ran = good(al.get(f"/api/projects/{p}/files/content", params={"path": "ran.txt"}))["content"].split()
    check(f"{n}: no command ran by itself", ran == ids["ran"], [ids["ran"], ran])

    # Old approvals and changed operations
    waiting = good(al.get(f"/api/agent/runs/{ids['waiting_run']}"))
    forged = al.post(f"/api/agent/runs/{waiting['id']}/decision", json={"approval_id": waiting["approval"]["id"], "digest": "0" * 64, "decision": "approve"})
    check(f"{n}: a decision about something else than what is shown is refused", forged.status_code in (400, 409), [forged.status_code, forged.text])
    good(al.put(f"/api/projects/{p}/files/content", json={"path": "docs/note1.md", "content": f"changed on {n} after the restore\n"}))
    stale = al.post(f"/api/projects/{p}/patches/{ids['stale_patch']}/decision", json={"approve": True})
    text = good(al.get(f"/api/projects/{p}/files/content", params={"path": "docs/note1.md"}))["content"]
    check(f"{n}: a patch from before does not overwrite a file that changed since", stale.status_code == 409 and text.startswith("changed on"), [stale.status_code, stale.text])
    try_patch = good(al.get(f"/api/projects/{p}/patches/{ids['waiting_patch']}"))
    check(f"{n}: the waiting patch can still be read", try_patch["status"] == "proposed", try_patch["status"])

    # Without the model server first: nothing hangs, the reason is told
    conv = good(al.post("/api/conversations", json={"provider_id": "drill", "model": "scripted", "title": f"New on {n}"}))["id"]
    r = al.post(f"/api/conversations/{conv}/messages", json={"content": "Hello?", "stream": False}).json()
    check(f"{n}: without the model server a question ends with an error, not a wait", r.get("status") in ("error", "failed", "interrupted") and r.get("error"), r)
    h.model()
    until("the model server", lambda: good(al.post("/api/providers/drill/health")).get("healthy") or good(al.post("/api/providers/drill/health")).get("ok"), 30)
    r = until("an answer", lambda: (lambda x: x if x.get("status") == "complete" else None)(
        al.post(f"/api/conversations/{conv}/messages", json={"content": "Hello again?", "stream": False}).json()), 60)
    check(f"{n}: a new conversation gets an answer when the model server is back", "synthetic answer" in r["content"], r)

    # New work, and old work that goes on
    new = good(bo.post("/api/projects", json={"name": f"made on {n}"}))["id"]
    good(bo.put(f"/api/projects/{new}/files/content", json={"path": "a.md", "content": f"# A\n\nWritten on machine{n}xylo.\n"}))
    good(bo.post(f"/api/projects/{new}/index"))
    check(f"{n}: a new project can be made, indexed and searched",
          f"machine{n}xylo" in json.dumps(good(bo.post(f"/api/projects/{new}/search", json={"query": f"machine{n}xylo"}))))
    ids["projects"]["bob"].append(new)
    ids["secret"][new] = f"machine{n}xylo"
    up = f"upload of up{ids['secret'][new]}\n"
    ids["uploads"][new] = [good(bo.post("/api/files", data={"project_id": new, "kind": "document"}, files={"file": ("n.txt", up.encode(), "text/plain")}))["id"],
                           hashlib.sha256(up.encode()).hexdigest()]
    good(bo.post(f"/api/projects/{new}/index"))
    good(bo.post(f"/api/projects/{new}/memory", json={"kind": "decision", "text": f"Remember {ids['secret'][new]}."}))
    same = timed(f"{n}: index again, nothing changed (s)", lambda: good(al.post(f"/api/projects/{code}/index")))
    check(f"{n}: the index came along: an unchanged project is not indexed again", not (same.get("added") or same.get("updated") or same.get("indexed")), same)
    timed(f"{n}: index one project from nothing (s)", lambda: good(al.post(f"/api/projects/{code}/index", params={"force": True})))
    if sandbox:
        done = decide(al, waiting)
        check(f"{n}: the decision that waited can be made", done.status_code == 200, done.text)
        run = run_until(al, ids["waiting_run"], "AWAITING_PATCH_APPROVAL", "AWAITING_FINAL_APPROVAL", "COMPLETED")
        check(f"{n}: and the run goes on from there", run["state"] != "PAUSED", run["state"])
        good(al.post(f"/api/projects/{p}/executions/{ids['waiting_command']}/decision", json={"approve": True}))
        until("the approved command", lambda: good(al.get(f"/api/projects/{p}/executions/{ids['waiting_command']}"))["status"] == "completed")
        ran = good(al.get(f"/api/projects/{p}/files/content", params={"path": "ran.txt"}))["content"].split()
        check(f"{n}: an approved command runs once, as user {h.uid}", ran == [*ids["ran"], "from-approval"], ran)
        x = good(al.post(f"/api/projects/{p}/executions", json={"command": "id -u; touch made-in-sandbox"}))["id"]
        out = until("a new command", lambda: (lambda e: e if e["status"] not in ("queued", "running") else None)(good(al.get(f"/api/projects/{p}/executions/{x}"))))
        check(f"{n}: the sandbox works with this machine's user", out["status"] == "completed" and out["output"].split()[0] == str(h.uid), out)
        ids["ran"] = ran
    else:
        r = al.post(f"/api/projects/{p}/executions", json={"command": "echo must-not-run >> ran.txt"})
        check(f"{n}: where the sandbox is off, commands are refused", r.status_code >= 400, r.text)
    MEASURED[f"{n}: peak memory of the container with file cache (MB)"] = h.peak_mb()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True, help="image of the version under test; needs git")
    ap.add_argument("--source-image", help="image of the version that machine A runs until it is upgraded before the move")
    ap.add_argument("--work", type=Path, required=True, help="an empty or new directory")
    ap.add_argument("--files", type=int, default=90)
    ap.add_argument("--port", type=int, default=18200)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    work: Path = args.work.resolve()
    if work.exists() and any(work.iterdir()):
        raise SystemExit(f"{work} is not empty")
    global RUN
    RUN = work.name.lower()
    work.mkdir(parents=True, exist_ok=True)
    hosts: list[Host] = []
    begin = time.monotonic()
    try:
        a = Host(work, "A", args.source_image or args.image, port=args.port, uid=1000, data=work / "srv" / "airag-data", init=["--profile", "standard", "--sandbox"])
        hosts.append(a)
        a.compose("run", "--rm", "--no-deps", "-T", "app", "check-config")
        a.ctl("start")
        until("machine A", lambda: a.ctl("health", ok=False).returncode == 0)
        a.model()
        ids = timed("A: filling with synthetic data (s)", lambda: fill(a, args.files))
        if args.source_image:
            before = fingerprint(a)
            sh("docker", "tag", args.image, f"airag-new:{a.project}")
            timed("A: upgrade from the older version (s)", lambda: a.ctl("upgrade", "--no-build"))
            version = httpx.get(f"http://127.0.0.1:{a.port}/healthz", trust_env=False).json()["version"]
            print(f"      upgraded to {version}")
            time.sleep(3)
            after = fingerprint(a, before["columns"])
            gone = [t for t in before["columns"] if after["columns"].get(t) != before["columns"][t]]
            check("A after the upgrade: no column is gone", not gone, gone)
            compare("A after the upgrade", before, after, started=True, going_on=True)
            ids["cookie"] = dict(a.login("alice").cookies)
        al = a.clients["alice"]
        ids["ran"] = good(al.get(f"/api/projects/{ids['code']}/files/content", params={"path": "ran.txt"}))["content"].split()
        ids["busy_state"] = dict(a.sql("SELECT id, state FROM agent_runs"))[ids["busy_run"]]
        reference = fingerprint(a)
        archive, info = back_up(a, work, "A")
        check("A: nothing changed while the backup was made", reference["tables"].keys() == fingerprint(a)["tables"].keys()
              and {k: v for k, v in reference["tables"].items() if k != "audit_log"} == {k: v for k, v in fingerprint(a)["tables"].items() if k != "audit_log"})
        check("A: the archive names the credentials to set again, not their values", "AIRAG_SANDBOX_BROKER_TOKEN" in json.dumps(info.get("credentials_used", [])), info)
        MEASURED["A: rows"] = sum(n for n, _ in reference["tables"].values())
        MEASURED["A: files"] = len(reference["files"])
        MEASURED["A: peak memory of the container with file cache (MB)"] = a.peak_mb()
        refused_archives(a, archive)
        token = re.search(r"AIRAG_SANDBOX_BROKER_TOKEN=(.+)", (a.dir / ".env").read_text())
        assert token
        check("A: the archive does not contain the token of the sandbox", token[1].encode() not in sh_bytes("tar", "-xzOf", archive))
        a.remove()
        check("A is gone", not a.data.exists() and not a.dir.exists())

        b = Host(work, "B", args.image, port=args.port + 10, uid=1234, data=work / "home" / "someone else".replace(" ", "-") / "ai" / "data",
                 init=["--profile", "minimal", "--memory", "1g", "--cpus", "1"])
        hosts.append(b)
        arrive(b, archive, reference, ids, sandbox=False)
        reference = fingerprint(b)
        archive2, _ = back_up(b, work, "B")
        archive.unlink()
        b.remove()
        c = Host(work, "C", args.image, port=args.port + 20, uid=20007, data=work / "mnt" / "disk2" / "airag",
                 init=["--profile", "standard", "--sandbox", "--memory", "3g", "--cpus", "2"])
        hosts.append(c)
        arrive(c, archive2, reference, ids, sandbox=True)
        again = c.ctl("backup")
        check("C: and a further backup works", again.returncode == 0)
        archive2.unlink()
    finally:
        for h in hosts:
            if any(not r["ok"] for r in RESULTS) or sys.exc_info()[0]:
                log = h.compose("logs", "--no-log-prefix", "--tail", "15", "app", ok=False) if h.dir.exists() else None
                if log and log.stdout:
                    print(f"-- last lines of {h.name}\n{log.stdout}")
            h.remove()
    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps(MEASURED, indent=2))
    print(f"{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed in {time.monotonic() - begin:.0f} s")
    if args.json:
        args.json.write_text(json.dumps({"checks": RESULTS, "measured": MEASURED, "image": args.image, "source_image": args.source_image, "cpus": os.cpu_count()}, indent=1))
    return 1 if failed else 0


def sh_bytes(*args: Any) -> bytes:
    return subprocess.run([str(a) for a in args], capture_output=True, check=True).stdout


if __name__ == "__main__":
    sys.exit(main())
