"""On a file system that is really full, that has no more files to give, or that can only be read: starting, health, the commands of the operator,
and changes to several files (CLAUDE-038, CLAUDE-042). It exists in memory, only for these tests, and is a few megabytes large.

``test_defect_…``: fails on RC10D.2B."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import TEST_PASSWORD
from integration.test_rc7_data_safety import CLI, env_for
from integration.test_rc7_faults import SMALL, client, until

pytestmark = pytest.mark.skipif(not SMALL, reason="needs mount namespaces for users")


class Disk:
    """A file system of its own, and programs that run on it. Other programs of this computer do not see it."""

    def __init__(self, tmp: Path, options: str = "size=24m") -> None:
        self.tmp, self.mount = tmp, tmp / "small"
        self.mount.mkdir()
        self.data = self.mount / "data"
        self.holder = subprocess.Popen(["unshare", "-rm", "sh", "-c", f"mount -t tmpfs -o {options} small {self.mount} && mkdir {self.data} && echo there && exec sleep 900"],
                                       stdout=subprocess.PIPE, text=True)
        assert self.holder.stdout is not None and self.holder.stdout.readline() == "there\n"
        self.port, self.worker = (self._port() for _ in range(2))
        self.url = f"http://127.0.0.1:{self.port}"
        self.server: subprocess.Popen[bytes] | None = None
        self.log = tmp / "serve.log"

    @staticmethod
    def _port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _inside(self, *args: str) -> list[str]:
        return ["nsenter", "-t", str(self.holder.pid), "-U", "-m", "--preserve-credentials", *args]

    def env(self) -> dict[str, str]:
        return env_for(self.data, AIRAG_PORT=str(self.port), AIRAG_WORKER_PORT=str(self.worker), AIRAG_SEED_SIMULATED_PROVIDER="true")

    def airag(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(self._inside(*CLI, *args), env=self.env(), input=stdin, capture_output=True, text=True, timeout=90, check=False)

    def sh(self, script: str) -> str:
        r = subprocess.run(self._inside("sh", "-c", script), capture_output=True, text=True, timeout=60, check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def python(self, code: str) -> str:
        r = subprocess.run(self._inside(sys.executable, "-c", code), capture_output=True, text=True, timeout=60, check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def sql(self, statement: str) -> str:
        return self.python(f"import sqlite3; c = sqlite3.connect({str(self.data / 'airag.db')!r}); print(c.execute({statement!r}).fetchall()); c.commit()")

    def serve(self) -> Disk:
        with open(self.log, "ab") as out:
            self.server = subprocess.Popen(self._inside(*CLI, "serve"), env=self.env(), stdout=out, stderr=out)
        return self

    def answers(self, path: str, status: int, seconds: float = 20) -> Any:
        """Waits until this page answers with this status. The server must not end meanwhile."""
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            assert self.server is not None and self.server.poll() is None, self.log.read_text()[-2000:]
            try:
                last = httpx.get(self.url + path, timeout=5, trust_env=False)
                if last.status_code == status:
                    return last
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        raise AssertionError(f"{path}: {last and last.status_code} instead of {status}\n{self.log.read_text()[-2000:]}")

    def stop(self, sig: int = signal.SIGTERM) -> int:
        assert self.server is not None
        self.server.send_signal(sig)
        return self.server.wait(timeout=30)

    def fill(self, leave: int = 0) -> None:
        """Until nothing fits any more, then ``leave`` bytes are given back. Each processor keeps a little room of this file system to itself."""
        self.python(f"""
import os
for cpu in sorted(os.sched_getaffinity(0)) * 2:
    os.sched_setaffinity(0, [cpu])
    fd = os.open({str(self.mount / 'ballast')!r}, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    for size in (1 << 16, 4096):
        try:
            while True:
                os.write(fd, bytes(size))
        except OSError:
            pass
os.ftruncate(fd, os.fstat(fd).st_size - {leave})
""")

    def free(self) -> None:
        self.sh(f"rm -f {self.mount}/ballast*")

    def left(self) -> int:
        st = os.statvfs(f"/proc/{self.holder.pid}/root{self.mount}")
        return st.f_bavail * st.f_frsize

    def close(self) -> None:
        for p in (self.server, self.holder):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()


@pytest.fixture
def disk(tmp_path: Path) -> Iterator[Callable[..., Disk]]:
    made: list[Disk] = []

    def make(options: str = "size=24m") -> Disk:
        made.append(d := Disk(tmp_path, options))
        r = d.airag("user", "create", "--admin", "alice", "--password-stdin", stdin=TEST_PASSWORD + "\n")
        assert r.returncode == 0, r.stderr
        return d

    yield make
    for d in made:
        d.close()


def _work(d: Disk) -> tuple[httpx.Client, str]:
    c = client(d.url)
    pid = str(c.post("/api/projects", json={"name": "mine"}).raise_for_status().json()["id"])
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "before\n"}).raise_for_status()
    return c, pid


def _whole(d: Disk, pid: str) -> None:
    assert d.sql("PRAGMA integrity_check") == "[('ok',)]"
    c = client(d.url)
    assert [p["name"] for p in c.get("/api/projects").json()] == ["mine"]
    assert c.get(f"/api/projects/{pid}/files/content", params={"path": "a.txt"}).json()["content"] == "before\n"


@pytest.mark.parametrize("end", ["orderly", "killed"])
def test_defect_a_server_waits_for_room_and_goes_on_by_itself(disk: Callable[..., Disk], end: str) -> None:
    """After an orderly stop SQLite has removed its two files beside the database and cannot make them again; "disk I/O error" looked like damage."""
    d = disk()
    d.serve().answers("/healthz", 200)
    _, pid = _work(d)
    code = d.stop(signal.SIGTERM if end == "orderly" else signal.SIGKILL)
    assert code == (0 if end == "orderly" else -signal.SIGKILL)
    beside = d.sh(f"ls {d.data}").split()
    assert ("airag.db-shm" in beside) == (end == "killed")
    if end == "killed":  # with them there, it could start; the kernel has them in memory only, so they are gone after a power failure too
        d.sh(f"rm {d.data}/airag.db-shm")
    d.fill()
    assert d.left() == 0
    began = time.monotonic()
    d.serve()
    assert d.answers("/livez", 200).json() == {"alive": True}
    r = d.answers("/healthz", 503)
    assert r.json()["ok"] is False and r.json()["version"]
    assert d.answers("/readyz", 503).json()["ready"] is False
    said = d.answers("/api/projects", 503)
    assert "full" in said.json()["detail"] and "no sign of damage" in said.json()["detail"] and str(d.data) not in said.text, "no names of folders for strangers"
    assert "<h1>" in httpx.get(d.url, headers={"accept": "text/html"}, trust_env=False).text
    assert httpx.get(d.url, headers={"host": "elsewhere.example"}, trust_env=False).status_code in (400, 403, 421)
    assert httpx.post(d.url + "/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD}, trust_env=False).status_code == 503
    time.sleep(4)  # longer than one look: it stays one process, and does not write a line for each
    assert d.server is not None and d.server.poll() is None and d.log.read_text().count("cannot start and answers every request") == 1
    log = d.log.read_text()
    assert "Traceback" not in log and "backup prune" in log and "no sign of a damaged database" in log
    d.free()
    d.answers("/healthz", 200)
    assert time.monotonic() - began < 30
    assert d.answers("/readyz", 200).json()["database"] == "ok"
    _whole(d, pid)
    assert d.stop() == 0


def test_a_server_that_waits_can_be_stopped(disk: Callable[..., Disk]) -> None:
    d = disk()
    d.fill()
    for sig in (signal.SIGTERM, signal.SIGINT):
        d.serve().answers("/livez", 200)
        begin = time.monotonic()
        assert d.stop(sig) == 0 and time.monotonic() - begin < 8


def test_defect_a_server_waits_when_no_more_files_can_be_made(disk: Callable[..., Disk]) -> None:
    d = disk("size=64m,nr_inodes=400")
    d.python(f"""
i = 0
try:
    while True:
        open(f"{d.mount}/ballast{{i}}", 'w').close()
        i += 1
except OSError:
    pass
""")
    d.serve().answers("/livez", 200)
    assert "no more files" in d.answers("/api/projects", 503).json()["detail"] and d.left() > 1 << 20
    d.free()
    d.answers("/healthz", 200)


def test_damage_is_still_damage(disk: Callable[..., Disk]) -> None:
    """With room there is no waiting, and on a full disk it comes to light as soon as there is room."""
    d = disk()
    d.python(f"f = open({str(d.data / 'airag.db')!r}, 'r+b'); f.write(b'not a database, whatever it was before' * 20)")
    r = subprocess.run(d._inside(*CLI, "serve"), env=d.env(), capture_output=True, text=True, timeout=60, check=False)
    assert r.returncode == 1 and "Traceback" not in r.stderr and ("not a database" in r.stderr or "cannot be used" in r.stderr) and "no sign of" not in r.stderr, r.stderr
    d.fill()
    d.serve()
    d.free()
    assert d.server is not None and d.server.wait(timeout=30) == 1 and ("not a database" in d.log.read_text() or "cannot be used" in d.log.read_text())


def test_defect_the_operator_gets_the_true_reason_and_can_make_room(disk: Callable[..., Disk]) -> None:
    d = disk("size=160m")  # a backup leaves 100 MB free
    names = []
    for _ in range(3):
        r = d.airag("backup", "create")
        assert r.returncode == 0, r.stderr
        time.sleep(1.05)
    names = sorted(d.sh(f"ls {d.data}/backups").split())
    assert len(names) == 3
    d.sh(f"mkdir {d.data}/.upgrade-x && cp {d.data}/airag.db {d.data}/.upgrade-x/")  # what an upgrade that was killed leaves
    d.sh(f"rm -f {d.data}/airag.db-shm {d.data}/airag.db-wal")  # as after an orderly stop of the server
    d.fill()
    for command in ("status", "preflight"):
        r = d.airag(command)
        assert r.returncode == 1 and "no sign of damage" in r.stdout + r.stderr and "airag cleanup" in r.stdout + r.stderr and "Traceback" not in r.stderr, r.stderr
    r = d.airag("backup", "create")
    assert r.returncode == 1 and "free space" in r.stderr + r.stdout
    r = d.airag("backup", "prune", "--keep", "1")
    assert r.returncode == 0, r.stderr
    assert d.sh(f"ls {d.data}/backups").split() == names[-1:], "the last complete backup stays"
    d.fill()
    r = d.airag("backup", "prune", "--keep", "1")
    assert d.sh(f"ls {d.data}/backups").split() == names[-1:] and r.returncode == 0
    r = d.airag("cleanup")
    assert r.returncode == 0 and "removed first: .upgrade-x" in r.stderr, r.stderr
    assert d.sh(f"ls -A {d.data}/backups").split() == names[-1:] and d.airag("status").returncode == 0


def test_cleanup_says_so_if_there_is_nothing_that_it_may_remove(disk: Callable[..., Disk]) -> None:
    d = disk()
    d.fill()
    r = d.airag("cleanup")
    assert r.returncode == 1 and "no sign of damage" in r.stderr and "Traceback" not in r.stderr


def test_defect_readiness_follows_the_disk_and_liveness_does_not(disk: Callable[..., Disk]) -> None:
    d = disk()
    d.serve().answers("/healthz", 200)
    assert d.answers("/readyz", 200).json() == {"ready": True, "database": "ok", "storage": "low"}  # below 2 GB
    d.fill()
    assert d.answers("/readyz", 503).json() == {"ready": False, "database": "ok", "storage": "full"}
    assert d.answers("/livez", 200) and d.answers("/healthz", 200).json()["ok"] is True, "it still answers and shows what there is: a restart would take that away"
    d.free()
    assert d.answers("/readyz", 200).json()["ready"] is True
    assert d.stop() == 0


def test_defect_a_change_to_many_files_on_an_almost_full_disk(disk: Callable[..., Disk]) -> None:
    """The reproduction of CLAUDE-038: with a little room left, some files were changed and the others not. Here with every amount from none to enough."""
    d = disk("size=32m")
    d.serve().answers("/healthz", 200)
    c, pid = _work(d)
    base = f"/api/projects/{pid}"
    old, new = {f"f{i}.txt": f"old {i}\n" * 300 for i in range(6)}, {f"f{i}.txt": f"new {i}\n" * 12_000 for i in range(6)}
    for path, text in old.items():
        c.put(f"{base}/files/content", json={"path": path, "content": text}).raise_for_status()
    patch = c.post(f"{base}/patches", json={"edits": new}).raise_for_status().json()["id"]
    answers = []
    for room in (0, 40_000, 150_000, 300_000, 450_000, 600_000, 900_000, 1_300_000, 2_500_000, 4_000_000, 7_000_000):
        d.free()
        d.fill(room)
        r = c.post(f"{base}/patches/{patch}/decision", json={"approve": True})
        answers.append(r.status_code)
        said = r.text
        now = {p: c.get(f"{base}/files/content", params={"path": p}).json()["content"] for p in old}
        assert now == (new if r.status_code == 200 else old), f"{room}: {r.status_code} {r.text[:200]}: {[p for p in old if now[p] != old[p]]} are changed"
        if r.status_code == 200:
            break
        assert r.status_code == 507 and r.json()["outcome"] == "rejected", r.text
        time.sleep(0.5)
        p = c.get(f"{base}/patches/{patch}")
        assert p.status_code == 200 and p.json()["status"] in ("proposed", "applying"), p.text  # the latter: not even that can be written down
    assert answers[0] == 507 and answers[-1] == 200, (answers, said, d.left())
    d.fill()  # and back again without any room: the originals only have to be moved
    r = c.post(f"{base}/patches/{patch}/revert")
    now = {p: c.get(f"{base}/files/content", params={"path": p}).json()["content"] for p in old}
    assert now == old and (r.status_code == 200 or r.json()["outcome"] == "partial" and "could not be recorded" in r.json()["detail"]), r.text
    d.free()
    assert c.post(f"{base}/patches/{patch}/revert").status_code == (409 if r.status_code == 200 else 200)
    assert c.get(f"{base}/patches/{patch}").json()["status"] == "reverted"


def test_defect_many_who_compete_for_the_last_room(disk: Callable[..., Disk]) -> None:
    """Four clients write until nothing fits, and on. What was confirmed is there, what was refused is not there, nothing is there twice."""
    d = disk()
    d.serve().answers("/healthz", 200)
    c, pid = _work(d)
    d.fill(900_000)
    made: list[tuple[str, str, int]] = []
    files: dict[str, tuple[int, str]] = {}
    vague: list[str] = []

    def one(who: int) -> None:
        mine = client(d.url)
        for i in range(40):
            name = f"w{who}-{i}"
            r = mine.post("/api/projects", json={"name": name, "description": "x" * 1500})
            made.append((name, r.json().get("outcome", "done"), r.status_code))
            r = mine.put(f"/api/projects/{pid}/files/content", json={"path": f"{name}.txt", "content": name * 700})
            files[f"{name}.txt"] = r.status_code, r.json().get("outcome", "done")
            if r.status_code >= 400 and r.json().get("outcome") is None:
                vague.append(r.text)

    threads = [threading.Thread(target=one, args=(w,)) for w in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {s for _, _, s in made} == {200, 507} and not vague, ({s for _, _, s in made}, vague[:3])
    d.free()
    there = [p["name"] for p in c.get("/api/projects").json()]
    assert len(there) == len(set(there))
    for name, outcome, status in made:
        assert (name in there) == (status == 200), (name, outcome, status)
    for path, (status, outcome) in files.items():
        r = c.get(f"/api/projects/{pid}/files/content", params={"path": path})
        assert (r.status_code == 200) == (status == 200), (path, status, outcome)
        assert status != 200 or r.json()["content"] == path[:-4] * 700
    folders = json.loads(d.python(f"import os, json; print(json.dumps(sorted(os.listdir({str(d.data / 'workspaces')!r}))))"))
    assert len(folders) == len(there), "a project that was refused leaves no folder"
    assert "airag-tmp" not in d.sh(f"ls -A {d.data}/workspaces/{pid}") and d.sql("PRAGMA integrity_check") == "[('ok',)]"

    def written() -> bool:
        return d.sql("SELECT COUNT(*) FROM audit_log WHERE action='project_created'") == f"[({len(there)},)]"

    assert until(written, 30), "an entry in the audit log for each, as soon as there is room"
    assert "Traceback" not in d.log.read_text()
