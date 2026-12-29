"""Faults of the machine: a full, read-only or missing disk, kills at any moment, a busy database, connections that end early.

The full disk is real but small: a temporary file system of its own that only the server sees. The disk of the machine is never filled.
"""

from __future__ import annotations

import errno
import json
import os
import random
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.api.app import create_app
from airag.core.context import build_context
from conftest import TEST_PASSWORD, make_settings
from integration.test_rc7_data_safety import CLI, ROOT, Server, env_for, one

SMALL = shutil.which("unshare") is not None and subprocess.run(["unshare", "-rm", "sh", "-c", "mount -t tmpfs -o size=1m x /mnt"],
                                                               capture_output=True, check=False).returncode == 0


def client(url: str) -> httpx.Client:
    c = httpx.Client(base_url=url, timeout=30, trust_env=False, headers={"origin": url, "X-Requested-With": "airag"})
    r = c.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


def slow_chat(c: httpx.Client) -> str:
    """A conversation with a provider that needs a few seconds for an answer of 20 to 60 words."""
    r = c.put("/api/providers/slow", json={
        "id": "slow", "kind": "simulated", "display_name": "slow", "locality": "local", "approved_classifications": ["public", "private"],
        "config": {"mode": "lorem", "token_delay_ms": 60, "models": [{"id": "m"}]}})
    assert r.status_code == 200, r.text
    return str(c.post("/api/conversations", json={"title": "x", "provider_id": "slow", "model": "m"}).json()["id"])


ASK = {"content": "write something", "use_retrieval": False}


def until(condition: Callable[[], Any], seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


class SmallDisk(Server):
    """A server whose data are on a file system of 180 MB that exists only for it."""

    def __init__(self, tmp: Path) -> None:
        self.mount = tmp / "small"
        self.mount.mkdir()
        self.data = self.mount / "data"
        script = f"mount -t tmpfs -o size=180m small {self.mount} && mkdir {self.data} && "
        script += '"$@" user create --admin alice --password-stdin < "$PASSWORD" && exec "$@" serve'
        (tmp / "password").write_text(TEST_PASSWORD)
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                ports.append(str(s.getsockname()[1]))
        self.log = tmp / "serve.log"
        env = env_for(self.data, AIRAG_PORT=ports[0], AIRAG_WORKER_PORT=ports[1], PASSWORD=str(tmp / "password"),
                      AIRAG_SEED_SIMULATED_PROVIDER="true", PYTHONPATH=str(ROOT / "backend"))
        with open(self.log, "wb") as out:
            self.p = subprocess.Popen(["unshare", "-rm", "sh", "-c", script, "sh", *CLI], env=env, stdout=out, stderr=out)
        self.url = f"http://127.0.0.1:{ports[0]}"

    def seen(self, path: Path) -> Path:
        """The same path as this test can reach it."""
        return Path(f"/proc/{self.p.pid}/root{path}")

    def fill_up(self) -> Path:
        ballast = self.seen(self.mount / "ballast")
        with open(ballast, "wb", buffering=0) as fh:
            try:
                while True:
                    fh.write(b"\0" * 4096)
            except OSError:
                pass
        assert shutil.disk_usage(ballast.parent).free == 0
        return ballast

    def inside(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["nsenter", "-t", str(self.p.pid), "-U", "-m", "--preserve-credentials", *args], env=env_for(self.data), capture_output=True,
                              text=True, check=False, timeout=60)


@pytest.mark.skipif(not SMALL, reason="needs mount namespaces for users")
def test_defect_a_full_disk_is_said_clearly_and_nothing_is_lost(tmp_path: Path) -> None:
    with SmallDisk(tmp_path) as srv:
        c = client(srv.url)
        pid = c.post("/api/projects", json={"name": "demo"}).json()["id"]
        cid = c.post("/api/conversations", json={"title": "before", "project_id": pid}).json()["id"]
        c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "before\n"}).raise_for_status()
        ballast = srv.fill_up()
        answers = {}
        for i in range(400):  # the write-ahead log still has room for a few
            r = c.post("/api/conversations", json={"title": f"full {i} " + "x" * 150, "project_id": pid})
            answers[r.status_code] = r.text
            if r.status_code >= 400:
                break
        assert set(answers) <= {200, 201, 507} and "storage is full" in answers[507]
        r = c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "y" * 100_000})
        assert r.status_code == 507, r.text
        assert c.get(f"/api/projects/{pid}/files/content", params={"path": "a.txt"}).json()["content"] == "before\n", "the old content stays"
        r = c.post("/api/files", files={"file": ("n.txt", b"z" * 100_000)}, data={"project_id": pid})
        assert r.status_code == 507 and not list(srv.seen(srv.data / "uploads").iterdir())
        assert c.get("/healthz").status_code == 200 and c.get(f"/api/conversations/{cid}").status_code == 200, "reading goes on"
        r2 = srv.inside(*CLI, "backup", "create")
        assert r2.returncode == 1 and "space" in r2.stderr and "Traceback" not in r2.stderr, r2.stderr
        assert not [p for p in srv.seen(srv.data / "backups").iterdir() if p.is_file()]

        ballast.unlink()
        r = c.post("/api/conversations", json={"title": "after", "project_id": pid})
        assert r.status_code < 300, r.text
        assert c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "after\n"}).status_code == 200
        r2 = srv.inside(*CLI, "backup", "create")
        assert r2.returncode == 0, r2.stderr
        r2 = srv.inside(sys.executable, "-c", f"import sqlite3; print(sqlite3.connect({str(srv.data / 'airag.db')!r}).execute('PRAGMA integrity_check').fetchone()[0])")
        assert r2.stdout.strip() == "ok", r2.stderr
        assert "Traceback" not in srv.log.read_text()


def _use_up_the_log(c: httpx.Client) -> None:
    """The write-ahead log may still have room from before; another writer takes it."""
    for i in range(400):
        if c.post("/api/conversations", json={"title": f"{i}" + "x" * 150}).status_code == 507:
            return


@pytest.mark.skipif(not SMALL, reason="needs mount namespaces for users")
def test_defect_an_answer_is_not_lost_when_the_disk_is_full_at_its_end(tmp_path: Path) -> None:
    with SmallDisk(tmp_path) as srv:
        c = client(srv.url)
        cid = slow_chat(c)
        with c.stream("POST", f"/api/conversations/{cid}/messages", json=ASK) as r:
            assert r.status_code == 200, r.read()
            lines = r.iter_lines()
            while "delta" not in next(lines):
                pass
            ballast = srv.fill_up()
            _use_up_the_log(c)
            events = [json.loads(x[5:]) for x in lines if x.startswith("data:")]
        assert (events[-1]["type"], events[-1]["status"]) == ("end", "complete"), events[-1]
        ballast.unlink()

        def stored() -> bool:
            m = c.get(f"/api/conversations/{cid}").json()["messages"][-1]
            return bool(m["status"] == "complete" and m["content"].endswith("."))

        assert until(stored), c.get(f"/api/conversations/{cid}").json()["messages"][-1]["status"]


def test_defect_storage_that_became_read_only_is_said_clearly(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """As after an error of the disk, when the kernel stops writing to it."""
    c, ctx = app_ctx
    pid = c.post("/api/projects", json={"name": "demo"}).json()["id"]
    connect = ctx.db._connect

    def read_only() -> sqlite3.Connection:
        conn = connect()
        conn.execute("PRAGMA query_only=1")
        return conn

    monkeypatch.setattr(ctx.db, "_connect", read_only)
    ctx.db._local = threading.local()
    r = c.post("/api/conversations", json={"title": "x"})
    assert r.status_code == 503 and "cannot be written" in r.json()["detail"]
    assert c.get("/healthz").status_code == 200 and c.get("/api/projects").status_code == 200
    monkeypatch.undo()
    ctx.db._local = threading.local()

    def refuse(*a: Any, **k: Any) -> Any:
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(ctx.workspace, "write", refuse)
    r = c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "x"})
    assert r.status_code == 503 and "cannot be written" in r.json()["detail"]


@pytest.mark.skipif(not SMALL, reason="needs mount namespaces for users")
def test_a_server_does_not_start_on_a_read_only_disk(tmp_path: Path) -> None:
    small = tmp_path / "small"
    small.mkdir()
    (tmp_path / "password").write_text(TEST_PASSWORD)
    script = f"mount -t tmpfs -o size=20m small {small} && mkdir {small}/data && " + '"$@" user create --admin alice --password-stdin < "$PASSWORD" && '
    script += f'mount -o remount,bind,ro {small} && "$@" serve; echo "code $?"; "$@" preflight; echo "code $?"'
    r = subprocess.run(["unshare", "-rm", "sh", "-c", script, "sh", *CLI], env=env_for(small / "data", PASSWORD=str(tmp_path / "password")), capture_output=True,
                       text=True, check=False, timeout=60)
    assert r.stdout.count("code 1") == 2 and "read-only" in r.stderr and "Traceback" not in r.stdout + r.stderr, r.stdout + r.stderr


def test_defect_the_health_check_fails_when_the_database_is_gone(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    from fastapi.testclient import TestClient

    with TestClient(create_app(ctx, background=False), raise_server_exceptions=False) as c:
        assert c.get("/healthz").status_code == 200
        ctx.settings.db_path.rename(tmp_path / "gone")
        r = c.get("/healthz")
        assert r.status_code == 503 and r.json()["ok"] is False
        (tmp_path / "gone").rename(ctx.settings.db_path)
        assert c.get("/healthz").status_code == 200


def test_defect_a_busy_database_asks_to_come_back(app_ctx: Any) -> None:
    c, ctx = app_ctx
    other = sqlite3.connect(ctx.settings.db_path, isolation_level=None)
    ctx.db.timeout_s = 0.05
    ctx.db._local = threading.local()  # new connections with the short wait
    other.execute("BEGIN IMMEDIATE")
    try:
        r = c.post("/api/conversations", json={"title": "x"})
        assert r.status_code == 503 and r.headers["retry-after"] == "2" and "busy" in r.json()["detail"]
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert c.post("/api/conversations", json={"title": "x"}).status_code < 300


def test_an_upload_that_ends_early_leaves_nothing(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _new(data)
    with Server(data) as srv:
        c = client(srv.url)
        cookie = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
        host, port = "127.0.0.1", int(srv.url.rsplit(":", 1)[1])
        head = (f"POST /api/files HTTP/1.1\r\nHost: {host}:{port}\r\nOrigin: {srv.url}\r\nCookie: {cookie}\r\nX-CSRF-Token: {c.headers['X-CSRF-Token']}\r\n"
                "Content-Type: multipart/form-data; boundary=b\r\nContent-Length: 9000000\r\n\r\n"
                '--b\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n').encode()
        for _ in range(3):
            with socket.create_connection((host, port)) as s:
                s.sendall(head + b"x" * 3_000_000)
        time.sleep(0.5)
        assert c.get("/api/files").status_code in (200, 405, 404)
        assert not list((data / "uploads").iterdir()) and one(data, "SELECT COUNT(*) FROM files") == 0
        assert c.post("/api/files", files={"file": ("n.txt", b"hello")}).status_code < 300


def _new(data: Path) -> None:
    ctx = build_context(make_settings(data.parent, data_dir=data, seed_simulated_provider=True))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    ctx.db.close()


def test_what_was_confirmed_survives_repeated_kills(tmp_path: Path) -> None:
    """Six times: four clients write, the server is killed at a random moment, a new one starts."""
    data = tmp_path / "data"
    _new(data)
    rnd = random.Random(7)
    done: list[str] = []
    files: dict[str, str] = {}
    with Server(data) as srv:
        pid = client(srv.url).post("/api/projects", json={"name": "demo"}).json()["id"]
    for n in range(6):
        with Server(data) as srv:
            c = client(srv.url)
            for k, v in files.items():
                assert c.get(f"/api/projects/{pid}/files/content", params={"path": k}).json()["content"] == v
            stop = threading.Event()

            def write(who: int, n: int = n, c: httpx.Client = c, stop: threading.Event = stop) -> None:
                i = 0
                while not stop.is_set():
                    i += 1
                    name = f"r{n}-w{who}-{i}"
                    try:
                        if c.post("/api/conversations", json={"title": name, "project_id": pid}).status_code < 300:
                            done.append(name)
                        if c.put(f"/api/projects/{pid}/files/content", json={"path": f"{name}.txt", "content": name * 50}).status_code == 200:
                            files[f"{name}.txt"] = name * 50
                        if i == 3 and who == 0:
                            c.post(f"/api/projects/{pid}/index")
                    except httpx.HTTPError:
                        return

            threads = [threading.Thread(target=write, args=(w,)) for w in range(4)]
            for t in threads:
                t.start()
            time.sleep(rnd.uniform(0.2, 0.7))
            srv.p.send_signal(signal.SIGKILL)
            srv.p.wait()
            stop.set()
            for t in threads:
                t.join()
        assert one(data, "PRAGMA integrity_check") == "ok"
    conn = sqlite3.connect(data / "airag.db")
    titles = [r[0] for r in conn.execute("SELECT title FROM conversations")]
    conn.close()
    assert len(done) > 20 and set(done) <= set(titles) and len(titles) == len(set(titles)), "nothing confirmed is missing, nothing is there twice"
    root = data / "workspaces" / pid
    assert all((root / k).read_text() == v for k, v in files.items())
    (root / ".airag-tmp-0123456789ab").write_text("half")
    (root / ".airag-tmp-of-a-user").write_text("mine")
    with Server(data) as srv:
        c = client(srv.url)
        assert until(lambda: {p.name for p in root.iterdir() if not p.name.endswith(".txt")} == {".airag-tmp-of-a-user"}), "no half-written files"
        assert c.post(f"/api/projects/{pid}/index").status_code < 300
        assert until(lambda: one(data, "SELECT status FROM index_state") in ("ready", "idle", "complete", "ok")), one(data, "SELECT status FROM index_state")


def test_a_start_that_fails_again_and_again_changes_nothing(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _new(data)
    before = sorted((str(p.relative_to(data)), p.stat().st_size) for p in data.rglob("*") if p.is_file() and "ops" not in p.parts and "airag.db-" not in p.name)
    for bad in ({"AIRAG_PORT": "not-a-number"}, {"AIRAG_SANDBOX__BACKEND": "magic"}, {"AIRAG_CONFIG": str(tmp_path / "none.toml")}):
        for _ in range(2):
            r = subprocess.run([*CLI, "serve"], env=env_for(data, **bad), capture_output=True, text=True, check=False, timeout=60)
            assert r.returncode != 0 and "Traceback" not in r.stderr and r.stderr.strip(), (bad, r.stderr)
    after = sorted((str(p.relative_to(data)), p.stat().st_size) for p in data.rglob("*") if p.is_file() and "ops" not in p.parts and "airag.db-" not in p.name)
    assert before == after


def test_a_port_that_is_in_use_is_named(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _new(data)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        r = subprocess.run([*CLI, "serve"], env=env_for(data, AIRAG_PORT=str(s.getsockname()[1])), capture_output=True, text=True, check=False, timeout=60)
    assert r.returncode != 0 and "address already in use" in (r.stdout + r.stderr).lower(), r.stderr


def test_an_orderly_stop_keeps_what_an_answer_had_so_far(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _new(data)
    with Server(data) as srv:
        c = client(srv.url)
        cid = slow_chat(c)
        with c.stream("POST", f"/api/conversations/{cid}/messages", json=ASK) as r:
            lines = r.iter_lines()
            while "delta" not in next(lines):
                pass
        t = time.monotonic()  # the browser is closed; the answer goes on
        os.kill(srv.p.pid, signal.SIGTERM)
        assert srv.p.wait(timeout=20) == 0 and time.monotonic() - t < 5
    row = json.loads(one(data, "SELECT json_object('s', status, 'n', length(content)) FROM messages WHERE role='assistant'"))
    assert row["s"] in ("interrupted", "cancelled") and row["n"] > 0
