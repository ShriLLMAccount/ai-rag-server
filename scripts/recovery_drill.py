#!/usr/bin/env python3
"""Disaster recovery, exercised with the real commands on invented data: one directory per machine, the server and ``airag`` as processes of their own.

    python scripts/recovery_drill.py [--json FILE] [--only A,C] [--work DIR]

Every drill ends with looking at the result like a user would: signing in, reading the conversation, searching the text, downloading the file, comparing its
digest. Nothing leaves this computer: the "provider outside" has an address under example.invalid, and what was "spent" is written into the database.
The drills with Docker, several users and container images are scripts/migration_drill.py and scripts/upgrade_drill.py."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

import httpx  # noqa: E402

from rc10d2b_tools import (  # noqa: E402
    choose,
    cloud,
    counted,
    damaged_in_the_middle,
    db,
    newer,
    provider,
    put,
    service,
    spent,
    used,
)

PASSWORD = "correct-horse-battery-staple"  # noqa: S105 - synthetic
TEXT = "The Zqvorlax valve is opened at 23 bar.\n"
RESULTS: list[dict[str, Any]] = []
KILL = """
import os, sys
sys.path[:0] = {paths!r}
from rc10d2a_crash import end_at
steps, counting = end_at({step})
from airag.cli import main
counting.append(True)
code = main(sys.argv[1:])
print("STEPS", len(steps), file=sys.stderr)
os._exit(code)
"""


class Machine:
    def __init__(self, where: Path, name: str) -> None:
        self.data = where / name / "data"
        self.data.parent.mkdir(parents=True, exist_ok=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and k.lower() not in ("http_proxy", "https_proxy", "all_proxy")} | {
            "AIRAG_DATA_DIR": str(self.data), "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_LOG_JSON": "false", "AIRAG_STATIC_DIR": str(ROOT / "frontend" / "static"),
            "PYTHONPATH": str(ROOT / "backend"), "AIRAG_WORKER_API_ON_MAIN": "true"}

    def __call__(self, *args: str, code: int | None = 0, stdin: str = "", end_at: int = 0) -> subprocess.CompletedProcess[str]:
        """``airag`` with these arguments. ``end_at``: the process ends like a killed one right before this step."""
        start = ["-m", "airag.cli"] if not end_at else ["-c", KILL.format(paths=[str(ROOT / "backend"), str(ROOT / "tests"), str(ROOT / "workers" / "common")], step=end_at)]
        r = subprocess.run([sys.executable, *start, *args], env=self.env, cwd=ROOT, capture_output=True, text=True, input=stdin, check=False, timeout=180)
        if code is not None and r.returncode != code:
            raise AssertionError(f"airag {' '.join(args)}: {r.returncode} instead of {code}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return r

    @contextlib.contextmanager
    def server(self) -> Iterator[httpx.Client]:
        with socket.socket() as s, socket.socket() as t:
            for x in (s, t):
                x.bind(("127.0.0.1", 0))
            port, worker = s.getsockname()[1], t.getsockname()[1]
        log = open(self.data.parent / "server.log", "a")
        p = subprocess.Popen([sys.executable, "-m", "airag.cli", "serve"], env=self.env | {"AIRAG_PORT": str(port), "AIRAG_WORKER_PORT": str(worker)}, cwd=ROOT, stdout=log, stderr=log)
        client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=60)
        try:
            until = time.monotonic() + 60
            while True:
                with contextlib.suppress(httpx.HTTPError):
                    if client.get("/healthz").status_code == 200:
                        break
                if p.poll() is not None or time.monotonic() > until:
                    raise AssertionError("the server does not start: " + (self.data.parent / "server.log").read_text()[-800:])
                time.sleep(0.05)
            yield client
        finally:
            client.close()
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=60)
            log.close()

    def backup(self, *more: str) -> str:
        before = set((self.data / "backups").glob("*.tar.gz"))
        self("backup", "create", *more)
        return next(iter(set((self.data / "backups").glob("*.tar.gz")) - before)).name

    def aside(self) -> list[Path]:
        return sorted(self.data.glob("pre-restore-*"))


def waits(m: Machine, yes: bool = True) -> None:
    """Whether the password of the backup lets nobody in. Then the person at the machine confirms it, and that releases nothing else."""
    with m.server() as c:
        r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
        assert (r.status_code, r.json().get("code")) == ((403, "sign_in_held") if yes else (200, None)), (r.status_code, r.text[:300])
        if yes:
            assert c.post("/api/auth/login", json={"username": "alice", "password": "not-" + PASSWORD}).status_code == 401
            m("user", "confirm", "alice")  # while the server runs


def good(r: httpx.Response) -> Any:
    if r.status_code != 200:
        raise AssertionError(f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:300]}")
    return r.json()


def sign_in(c: httpx.Client) -> None:
    c.headers["X-CSRF-Token"] = good(c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}))["csrf_token"]


def furnish(m: Machine) -> dict[str, str]:
    """A user with a project, an upload, a file in the workspace and a conversation; a provider with a budget and a search service."""
    m("user", "create", "--admin", "--password-stdin", "alice", stdin=PASSWORD + "\n")
    with m.server() as c:
        sign_in(c)
        p = good(c.post("/api/projects", json={"name": "Valves"}))["id"]
        f = good(c.post("/api/files", files={"file": ("valve.md", TEXT.encode(), "text/markdown")}, data={"project_id": p, "kind": "document"}))["id"]
        good(c.put(f"/api/projects/{p}/files/content", json={"path": "notes.md", "content": "The Wyldemar pump is checked every 14 days.\n"}))
        good(c.post(f"/api/projects/{p}/index"))
        cid = good(c.post("/api/conversations", json={"provider_id": "simulated", "model": "sim-small", "title": "first", "project_id": p}))["id"]
        good(c.post(f"/api/conversations/{cid}/messages", json={"content": "At how many bar?", "stream": False}))
    ids = {"project": p, "file": f, "conversation": cid, "sha": hashlib.sha256(TEXT.encode()).hexdigest()}
    works(m, ids)  # what is asked after a recovery can be answered before it
    put(m.data, cloud())
    service(m.data)
    used(m.data, 2)
    spent(m.data, 0.5)
    return ids


def works(m: Machine, ids: dict[str, str], title: str = "first", *, upload: bool = True) -> dict[str, Any]:
    """Like its owner would use it. Returns what the page with the connections says."""
    with m.server() as c:
        sign_in(c)
        conv = good(c.get(f"/api/conversations/{ids['conversation']}"))
        assert conv["title"] == title and len(conv["messages"]) == 2, conv["title"]
        hits = good(c.post(f"/api/projects/{ids['project']}/search", json={"query": "Zqvorlax valve", "top_k": 3, "mode": "hybrid"}))["results"]
        assert any("23 bar" in h["text"] for h in hits), "the text of the upload is found"
        content = c.get(f"/api/files/{ids['file']}/content").content
        assert (hashlib.sha256(content).hexdigest() == ids["sha"]) is upload, "the file that is downloaded"
        assert "Wyldemar" in good(c.get(f"/api/projects/{ids['project']}/files/content", params={"path": "notes.md"}))["content"]
        connections: dict[str, Any] = good(c.get("/api/connections"))
    checked = m("preflight", code=None).stdout
    assert "Traceback" not in checked
    assert db(m.data, "PRAGMA integrity_check") == [("ok",)] and db(m.data, "PRAGMA foreign_key_check") == []
    return connections


def rename(m: Machine, title: str) -> None:
    db(m.data, ("UPDATE conversations SET title = ?", (title,)))


def careful(m: Machine) -> None:
    """What the owner has decided and used since the backup."""
    put(m.data, cloud(daily_budget_usd=1.0, approved_classifications=["public"]))
    choose(m.data, "this_computer")
    service(m.data, enabled=False)
    used(m.data, 9)
    spent(m.data, 0.25, "late")


def is_careful(m: Machine, mode: str = "this_computer") -> None:
    n, p = counted(m.data), provider(m.data)
    found = {"usd": n["usd"], "records": n["records"], "requests": n["requests"], "searches": n["searches"], "approved": p["approved"], "budget": p["daily_budget_usd"],
             "search service": db(m.data, "SELECT enabled FROM research_services")[0][0], "mode": json.loads(db(m.data, "SELECT value_json FROM settings WHERE key='connections'")[0][0])}
    assert found == {"usd": 0.75, "records": 2, "requests": 9, "searches": 9, "approved": ["public"], "budget": 1.0, "search service": 0, "mode": mode}, found


# -- the drills ----------------------------------------------------------------------------------------------------------------------
def a_normal(w: Path) -> str:
    """Backup and restore over the same installation."""
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    assert json.loads(m("backup", "verify", name, "--trial-restore").stdout)["trial_restore"]["usable"]
    rename(m, "changed since")
    m("backup", "restore", name, "--force")
    c = works(m, ids)
    assert c["mode"] == "normal" and c["held"] is None, "nothing was decided since, and everything is known"
    return "content, search, download and conversation of the backup; no reconciliation needed"


def b_fresh_directory(w: Path) -> str:
    """The disk with the data is gone; only the archive is left."""
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    shutil.copy(m.data / "backups" / name, w / "kept.tar.gz")
    shutil.rmtree(m.data)
    said = m("backup", "restore", str(w / "kept.tar.gz")).stdout
    assert "NOT CONNECTED" in said and "SIGN-IN WAITS" in said
    waits(m)
    assert works(m, ids)["mode"] == "own_network"
    m("reconcile", "--spent-today", "far=2.5", "--requests-today", "far=40", "--confirm")
    assert counted(m.data)["usd"] == 2.5 and counted(m.data)["requests"] == 40 and works(m, ids)["mode"] == "normal"
    return "everything is there; the earlier password lets nobody in until it was confirmed at the machine, which releases nothing else; offline until reconciled; what the operator entered counts"


def _steps(m: Machine, *args: str) -> int:
    """How many steps this command has, tried on a copy."""
    probe = Path(tempfile.mkdtemp(dir=m.data.parent))
    shutil.copytree(m.data, probe / "data", symlinks=True)
    r = Machine(probe.parent, probe.name)(*args, end_at=10**6)
    n = int(r.stderr.split("STEPS")[1].split()[0])
    shutil.rmtree(probe)
    return n


def c_interrupted_restore(w: Path) -> str:
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    rename(m, "changed since")
    careful(m)
    shutil.copytree(m.data, w / "template", symlinks=True)
    n = _steps(m, "backup", "restore", name, "--force")
    states = set()
    at = sorted({1, n // 4, n // 2, *range(n - 12, n + 1)})
    for step in at:
        shutil.rmtree(m.data)
        shutil.copytree(w / "template", m.data, symlinks=True)
        m("backup", "restore", name, "--force", code=77, end_at=step)
        with m.server():
            pass
        title = db(m.data, "SELECT title FROM conversations")[0][0]
        states.add(title)
        is_careful(m)
    works(m, ids, title)
    m("backup", "restore", name, "--force")
    works(m, ids)
    assert states == {"first", "changed since"}, states
    return f"ended at {len(at)} of {n} steps: after the next start either all of before or all of the backup, and every decision holds"


def _old(w: Path, version: str) -> Machine:
    """Data that an earlier version wrote, from the repository."""
    m = Machine(w, f"rc{version}")
    if version == "8":
        m("backup", "restore", str(ROOT / "tests" / "fixtures" / "rc8_data" / "backup.tar.gz"))
        return m
    state = json.loads((ROOT / "tests" / "fixtures" / f"rc{version}_data" / "state.json").read_text())
    for name, text in state["files"].items():
        (m.data / name).parent.mkdir(parents=True, exist_ok=True)
        (m.data / name).write_text(text)
    con = sqlite3.connect(m.data / "airag.db", isolation_level=None)
    con.executescript("\n".join(state["sql"]))
    con.close()
    return m


def _schema(m: Machine) -> int:
    return int(db(m.data, "SELECT MAX(version) FROM schema_migrations")[0][0])


def d_interrupted_upgrade(w: Path) -> str:
    m = _old(w, "5")
    was, rows = _schema(m), db(m.data, "SELECT COUNT(*) FROM messages")
    shutil.copytree(m.data, w / "template", symlinks=True)
    n = _steps(m, "upgrade")
    at = sorted({n // 6, n // 3, n // 2, 2 * n // 3, n - 6, n - 3, n - 1, n})
    for step in at:
        shutil.rmtree(m.data)
        shutil.copytree(w / "template", m.data, symlinks=True)
        m("upgrade", code=77, end_at=step)
        m("upgrade", code=77 if step < n // 6 else None, end_at=step // 2 or 1)  # and again
        m("upgrade")
        assert _schema(m) > was and db(m.data, "SELECT COUNT(*) FROM messages") == rows
        point = m("backup", "recovery-point", "--schema", str(was)).stdout.strip()
        assert json.loads(m("backup", "verify", point).stdout)["schema"] == was
    with m.server():
        pass
    return f"ended at {len(at)} of {n} steps, twice each: the upgrade completes at the third attempt, and a verified way back to schema {was} exists"


def e_interrupted_undo(w: Path) -> str:
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    rename(m, "changed since")
    m("backup", "restore", name, "--force")
    careful(m)
    shutil.copytree(m.data, w / "template", symlinks=True)
    n = _steps(m, "backup", "undo-restore")
    states = set()
    at = sorted({1, n // 2, *range(max(n - 14, 1), n + 1)})
    for step in at:
        shutil.rmtree(m.data)
        shutil.copytree(w / "template", m.data, symlinks=True)
        m("backup", "undo-restore", code=77, end_at=step)
        with m.server():
            pass
        title = db(m.data, "SELECT title FROM conversations")[0][0]
        states.add(title)
        is_careful(m)
    works(m, ids, title)
    assert states == {"first", "changed since"}, states
    return f"ended at {len(at)} of {n} steps: one whole state each time, and every decision holds"


def f_newest_damaged(w: Path) -> str:
    m = Machine(w, "one")
    ids = furnish(m)
    older = m.backup()
    time.sleep(1.1)  # the name of a backup has whole seconds
    newest = m.backup()
    p = m.data / "backups" / newest
    st = p.stat()
    p.write_bytes(damaged_in_the_middle(p.read_bytes()))
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))  # the same size and time as when it was found good
    said = m("backup", "list").stdout
    assert "changed since its check" in said and said.count("good when it was checked") == 1, said
    rename(m, "changed since")
    r = m("backup", "restore", newest, "--force", code=1)
    assert "Traceback" not in r.stderr and db(m.data, "SELECT title FROM conversations")[0][0] == "changed since" and not m.aside()
    r = m("backup", "prune", "--keep", "1", code=1)
    assert "Nothing was deleted" in r.stderr and (m.data / "backups" / older).is_file(), r.stderr
    listed = {b["name"]: b["condition"] for b in json.loads(m("backup", "list", "--json").stdout)}
    assert listed == {older: "good", newest: "damaged"}, listed
    p.unlink()
    for held in (older, *_two_that_lack_different_files(m)):
        assert (m.data / "backups" / held).is_file()
    done = json.loads(m("backup", "prune", "--keep", "1").stdout)
    assert done["kept_as_last_complete"] == [older] and older not in done["deleted"], done
    m("backup", "restore", older, "--force")
    works(m, ids)
    return "the damaged one is not called good, refused and named; prune deletes nothing, and keeps the last complete one when two later ones lack different files; that one restores"


def _two_that_lack_different_files(m: Machine) -> list[str]:
    made, user = [], db(m.data, "SELECT id FROM users")[0][0]
    for c in "ab":
        db(m.data, "DELETE FROM files WHERE id LIKE 'f_lost%'",
           ("INSERT INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) VALUES (?,?,'n',1,?,?,1)", (f"f_lost{c * 26}", user, c * 64, f"f_lost{c * 26}.bin")))
        time.sleep(1.1)
        made.append(m.backup())
    return made


def g_damaged_recovery_point(w: Path) -> str:
    """The disk damages the backup between two attempts of an upgrade."""
    m = _old(w, "5")
    was = _schema(m)
    n = _steps(m, "upgrade")
    m("upgrade", code=77, end_at=3 * n // 4)  # the backup is made, the migration is under way
    first = next((m.data / "backups").glob("airag-before-upgrade-*"))
    raw = damaged_in_the_middle(first.read_bytes())
    first.write_bytes(raw)
    assert _schema(m) == was
    m("upgrade")
    there = sorted((m.data / "backups").glob("airag-before-upgrade-*.tar.gz"))
    assert len(there) == 2 and first.read_bytes() == raw, "the damaged one stays to be looked at"
    point = m("backup", "recovery-point", "--schema", str(was), "--prefer", first.name)
    assert point.stdout.strip() != first.name and "damaged" in point.stderr
    target = w / "back"
    m("backup", "restore", str(m.data / "backups" / point.stdout.strip()), "--target-dir", str(target))
    assert db(target, "SELECT MAX(version) FROM schema_migrations") == [(was,)]
    return "a second recovery point was made before the migration; a rollback finds the good one"


def h_other_machine(w: Path) -> str:
    """Another data directory with another configuration. The first installation goes on working after the backup, and the second one cannot know that."""
    one, two = Machine(w, "one"), Machine(w, "two")
    ids = furnish(one)
    name = one.backup()
    shutil.copy(one.data / "backups" / name, w / "carried.tar.gz")
    careful(one)
    two.data.mkdir(parents=True)
    said = json.loads(two("backup", "verify", str(w / "carried.tar.gz")).stdout)
    assert said["state"] == "healthy"
    two("backup", "restore", str(w / "carried.tar.gz"))
    waits(two)
    c = works(two, ids)
    assert c["mode"] == "own_network" and "nobody can tell" in c["held"]["why"][0]
    r = two("reconcile", "--spent-today", "far=0.1", "--confirm", code=1)
    assert "not lowered" in r.stderr and works(two, ids)["held"], r.stderr
    two("reconcile", "--spent-today", "far=0.75", "--requests-today", "far=9", "--requests-today", "sx=9", "--confirm")
    n = counted(two.data)
    assert (n["usd"], n["requests"], n["searches"]) == (0.75, 9, 9) and works(two, ids)["mode"] == "normal"
    assert works(one, ids)["mode"] == "this_computer"
    return "content complete; offline until the operator entered what was used on the first machine; lower numbers were refused"


def i_repeated(w: Path) -> str:
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    rename(m, "changed since")
    careful(m)
    for title in ("first", "changed since", "first", "changed since") * 2:
        m(*(("backup", "restore", name, "--force") if title == "first" and not m.aside() else ("backup", "undo-restore")))
        assert db(m.data, "SELECT title FROM conversations")[0][0] == title
        is_careful(m)
    for _ in range(3):
        m("backup", "restore", name, "--force")
        is_careful(m)
    works(m, ids)
    return "8 exchanges and 3 further restores: every cost is there once, every decision holds"


def j_stricter_since(w: Path) -> str:
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    careful(m)
    db(m.data, ("UPDATE projects SET classification = 'local_only'"))
    said = m("backup", "restore", name, "--force").stdout
    is_careful(m)
    assert db(m.data, "SELECT classification FROM projects")[0][0] == "local_only"
    for x in ("offline mode stays", "nothing that is private", "budget per day: 1 instead of 5", "search service sx stays disabled", "1 request(s) to cloud providers since"):
        assert x in said, (x, said)
    assert works(m, ids)["mode"] == "this_computer"
    m("backup", "undo-restore")
    is_careful(m)
    return "after the restore and after undoing it: offline mode, budget, permission, service, confidentiality and use are those of now"


def k_historical(w: Path) -> str:
    out = []
    for v in ("5", "8"):
        m = _old(w, v)
        was = _schema(m)
        rows = {t: db(m.data, f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("projects", "conversations", "messages", "files")}  # noqa: S608
        m("upgrade", "--dry-run")
        assert _schema(m) == was
        m("upgrade")
        point = m("backup", "recovery-point", "--schema", str(was)).stdout.strip()
        m("backup", "restore", point, "--force")
        assert _schema(m) == was, "the way back has the schema that the earlier version needs"
        assert {t: db(m.data, f"SELECT COUNT(*) FROM {t}")[0][0] for t in rows} == rows  # noqa: S608
        m("backup", "undo-restore")  # the newer data that was moved aside, over the older one, as after a rollback and another upgrade
        assert _schema(m) > was
        m("backup", "undo-restore")
        assert _schema(m) == was
        with m.server():  # and forward again, by the server
            pass
        assert _schema(m) > was and {t: db(m.data, f"SELECT COUNT(*) FROM {t}")[0][0] for t in rows} == rows  # noqa: S608
        out.append(f"RC{v} (schema {was})")
    return f"{' and '.join(out)}: trial, upgrade, way back, the newer data again, back, upgrade by the server; no row is lost"


def l_not_understood(w: Path) -> str:
    """Data and archives of a version that does not exist yet."""
    m = Machine(w, "one")
    ids = furnish(m)
    name = m.backup()
    m("backup", "restore", name, "--force")
    newer(m.aside()[0] / "airag.db")
    before = db(m.data, "SELECT title, updated_at FROM conversations")
    with m.server() as c:
        for args in (("backup", "undo-restore", "--dry-run"), ("backup", "undo-restore"), ("backup", "undo-restore", "--force")):
            r = m(*args, code=1)
            assert "newer version" in r.stderr and "Traceback" not in r.stderr, r.stderr
        assert c.get("/healthz").status_code == 200, "the healthy installation goes on working"
    assert db(m.data, "SELECT title, updated_at FROM conversations") == before
    works(m, ids)
    newer(m.data / "airag.db")
    r = m("upgrade", code=1)
    assert "newer" in r.stderr
    return "refused in every way, before anything was moved, while the healthy installation was serving"


def m_who_signs_in(w: Path) -> str:
    """The way from a fresh machine back to an administrator, without any earlier password, and what an interruption leaves."""
    one, two = Machine(w, "one"), Machine(w, "two")
    ids = furnish(one)
    one("user", "create", "bob", "--password-stdin", stdin=PASSWORD + "\n")
    shutil.copy(one.data / "backups" / one.backup(), w / "carried.tar.gz")
    given_up = "a-password-nobody-knows-any-more"
    one("user", "set-password", "bob", "--password-stdin", stdin=given_up + "\n")
    two.data.mkdir(parents=True)
    n = _steps(two, "backup", "restore", str(w / "carried.tar.gz"))
    at = sorted({1, n // 2, *range(n - 12, n + 1)})
    seen = set()
    for step in at:
        shutil.rmtree(two.data, ignore_errors=True)
        two("backup", "restore", str(w / "carried.tar.gz"), code=77, end_at=step)
        with two.server() as c:
            r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
        assert r.status_code in (401, 403), (step, r.status_code)  # no account yet, or one that waits
        seen.add(r.status_code)
    assert seen == {401, 403}, seen
    two("user", "create", "--admin", "--password-stdin", "owner", stdin=given_up + "\n")
    with two.server() as c:
        good(c.post("/api/auth/login", json={"username": "owner", "password": given_up}))
        assert good(c.get("/api/connections"))["held"]
    two("reconcile", "--confirm")
    waits(two)  # although everything else was released
    works(two, ids)
    name = two.backup()
    two("backup", "restore", name, "--force")
    waits(two, False)  # this machine knows its accounts now
    assert [x.count("waits") for x in two("user", "list").stdout.splitlines()] == [0, 1, 0]  # bob, whom nobody has confirmed
    return f"ended at {len(at)} of {n} steps: never an earlier password that works; a new administrator gets in; reconciling lets nobody in; another restore ends and begins nothing"


DRILLS: dict[str, tuple[str, Callable[[Path], str]]] = {
    "A": ("normal backup and restore", a_normal), "B": ("restore into a fresh directory", b_fresh_directory), "C": ("interrupted restore", c_interrupted_restore),
    "D": ("interrupted upgrade", d_interrupted_upgrade), "E": ("interrupted undoing of a restore", e_interrupted_undo), "F": ("the newest backup is damaged", f_newest_damaged),
    "G": ("upgrade with a damaged recovery point", g_damaged_recovery_point), "H": ("another (simulated) machine", h_other_machine), "I": ("repeated recovery", i_repeated),
    "J": ("stricter privacy and spending since the backup", j_stricter_since), "K": ("data of earlier versions", k_historical), "L": ("a schema that cannot be interpreted", l_not_understood),
    "M": ("who can sign in on a fresh machine", m_who_signs_in)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--only", default="")
    ap.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    for key in args.only.split(",") if args.only else DRILLS:
        what, drill = DRILLS[key]
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"drill-{key}-", dir=args.work) as tmp:
            try:
                ok, said = True, drill(Path(tmp))
            except Exception:
                ok, said = False, traceback.format_exc()[-1500:]
        RESULTS.append({"drill": key, "what": what, "ok": ok, "result": said, "seconds": round(time.monotonic() - start, 1)})
        print(f"{'ok  ' if ok else 'FAIL'} {key} {what} ({RESULTS[-1]['seconds']} s): {said}", flush=True)
    if args.json:
        args.json.write_text(json.dumps(RESULTS, indent=1) + "\n")
    return 0 if all(r["ok"] for r in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
