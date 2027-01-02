#!/usr/bin/env python3
"""Storage that runs out and processes that are killed, exercised on the real server with invented data.

    python scripts/storage_drill.py [--json FILE] [--only A,C] [--at-once 3] [--work DIR]

Each drill has a file system of its own in memory, of a few megabytes, and the server and the commands as processes of their own. "Full" means: that file
system is really full. "Killed" means SIGKILL at a named step. Where an error is raised by the drill instead of the kernel, the result says "simulated".
The model is a small program on this computer that counts what it is asked; nothing leaves the computer. Every drill ends with a look at what is stored:
contents, duplicates, files without an owner, leftovers, states that do not end, and how often the model was asked.

Needs mount namespaces for users (Debian has them; Ubuntu: kernel.apparmor_restrict_unprivileged_userns=0)."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

import httpx  # noqa: E402

from conftest import TEST_PASSWORD  # noqa: E402
from rc10d2c_disk import Disk  # noqa: E402

OLD, NEW = {f"f{i}.txt": f"old {i}\n" * 300 for i in range(6)}, {f"f{i}.txt": f"new {i}\n" * 12_000 for i in range(6)}


class Model:
    """Speaks the protocol of OpenAI and counts. ``slow``: seconds between two words."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.slow, self.words = 0.0, 8
        model = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._json({"object": "list", "data": [{"id": "x", "object": "model"}]})

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model.asked.append(str(body["messages"][-1]["content"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                with contextlib.suppress(OSError):
                    for i in range(model.words):
                        self._event({"id": "1", "object": "chat.completion.chunk", "model": "x", "choices": [{"index": 0, "delta": {"content": f"word{i} "}, "finish_reason": None}]})
                        time.sleep(model.slow)
                    self._event({"id": "1", "object": "chat.completion.chunk", "model": "x", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                                 "usage": {"prompt_tokens": 5, "completion_tokens": model.words, "total_tokens": 5 + model.words}})
                    self.wfile.write(b"data: [DONE]\n\n")

            def _event(self, value: dict[str, Any]) -> None:
                self.wfile.write(f"data: {json.dumps(value)}\n\n".encode())
                self.wfile.flush()

            def _json(self, value: dict[str, Any]) -> None:
                out = json.dumps(value).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    @property
    def answer(self) -> str:
        return "".join(f"word{i} " for i in range(self.words))


class World:
    def __init__(self, where: Path, options: str = "size=32m") -> None:
        self.disk, self.model = Disk(where, options), Model()
        self.disk.user()
        self.serve()
        self.c.put("/api/providers/counted", json={
            "id": "counted", "kind": "openai_compatible", "display_name": "counted", "locality": "local", "base_url": self.model.url, "approved_classifications": ["public", "private"],
            "config": {"keyless": True, "models": ["x"], "default_model": "x"}}).raise_for_status()
        self.p = str(self.project("mine").raise_for_status().json()["id"])
        self.write("a.txt", "before\n").raise_for_status()

    def serve(self) -> None:
        self.disk.serve(obeys=True).answers("/healthz", 200, 40)
        self.c = self.client()

    def client(self) -> httpx.Client:
        c = httpx.Client(base_url=self.disk.url, timeout=60, trust_env=False, headers={"origin": self.disk.url, "X-Requested-With": "airag"})
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD}).raise_for_status().json()["csrf_token"]
        return c

    def killed(self, work: Callable[[], Any]) -> None:
        """The request gets no answer, because the server is killed during it. Then it is started again."""
        try:
            r = work()
        except httpx.HTTPError:
            pass
        else:
            raise AssertionError(f"the server was not killed: {r.status_code} {r.text[:200]}")
        self.disk.ended()
        assert self.disk.free_hand()
        self.serve()

    def project(self, name: str) -> httpx.Response:
        return self.c.post("/api/projects", json={"name": name})

    def projects(self) -> list[str]:
        return [str(p["name"]) for p in self.c.get("/api/projects").raise_for_status().json()]

    def write(self, path: str, text: str) -> httpx.Response:
        return self.c.put(f"/api/projects/{self.p}/files/content", json={"path": path, "content": text})

    def read(self, path: str) -> str | None:
        r = self.c.get(f"/api/projects/{self.p}/files/content", params={"path": path})
        return str(r.json()["content"]) if r.status_code == 200 else None

    def texts(self, paths: Any = OLD) -> dict[str, str | None]:
        return {p: self.read(p) for p in paths}

    def patch(self) -> str:
        for path, text in OLD.items():
            self.write(path, text).raise_for_status()
        return self.propose()

    def propose(self) -> str:
        return str(self.c.post(f"/api/projects/{self.p}/patches", json={"edits": NEW}).raise_for_status().json()["id"])

    def apply(self, patch: str) -> httpx.Response:
        return self.c.post(f"/api/projects/{self.p}/patches/{patch}/decision", json={"approve": True})

    def revert(self, patch: str) -> httpx.Response:
        return self.c.post(f"/api/projects/{self.p}/patches/{patch}/revert")

    def status(self, patch: str) -> str:
        return str(self.c.get(f"/api/projects/{self.p}/patches/{patch}").raise_for_status().json()["status"])

    def conversation(self) -> str:
        return str(self.c.post("/api/conversations", json={"title": "t", "provider_id": "counted", "model": "x"}).raise_for_status().json()["id"])

    def ask(self, cid: str, text: str = "hello") -> httpx.Response:
        return self.c.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, "grounding": "general"})

    def messages(self, cid: str) -> list[tuple[str, str]]:
        return [(str(m["role"]), str(m["status"])) for m in self.c.get(f"/api/conversations/{cid}").raise_for_status().json()["messages"]]

    def upload(self, name: str, body: bytes) -> httpx.Response:
        return self.c.post("/api/files", files={"file": (name, body, "text/plain")}, data={"project_id": self.p, "kind": "document"})

    def uploads(self) -> list[str]:
        r = self.c.get(f"/api/projects/{self.p}/documents").raise_for_status().json()
        return sorted(str(f.get("filename") or f.get("path")) for f in (r if isinstance(r, list) else r.get("files") or r.get("documents") or []))

    def sound(self, aged: bool = False) -> str:
        """What has to be true after every drill, as soon as there is room again."""
        d = self.disk
        d.free_hand()
        d.free()
        if aged:  # what nobody knows is removed when it is older than an hour; a start looks
            d.sh(f"find {d.data}/uploads {d.data}/workspaces -mindepth 1 -maxdepth 1 -exec touch -d '2 hours ago' {{}} +")
            assert d.stop() == 0
        if d.server is not None and d.server.poll() is not None:
            self.serve()

        def wrong() -> list[str]:
            out = []
            for what, sql in {"the database is damaged": "SELECT integrity_check FROM pragma_integrity_check WHERE integrity_check != 'ok'",
                              "rows without what they belong to": "SELECT * FROM pragma_foreign_key_check",
                              "answers that are being written by nobody": "SELECT id FROM messages WHERE status='streaming'",
                              "patches that are not in order": "SELECT id FROM patches WHERE status='applying'",
                              "projects twice": "SELECT name FROM projects GROUP BY name HAVING COUNT(*) > 1",
                              "a question twice": "SELECT content FROM messages WHERE role='user' GROUP BY conversation_id, content HAVING COUNT(*) > 1",
                              "an upload twice": "SELECT filename FROM files GROUP BY project_id, conversation_id, filename HAVING COUNT(*) > 1"}.items():
                if (rows := d.sql(sql)) != "[]":
                    out.append(f"{what}: {rows[:200]}")
            there = json.loads(d.python(f"""
import json, os, sqlite3
data = {str(d.data)!r}
c = sqlite3.connect(data + '/airag.db')
owned = [r[0] for r in c.execute('SELECT storage_name FROM files')]
up = [os.path.relpath(os.path.join(r, f), data + '/uploads') for r, _, fs in os.walk(data + '/uploads') for f in fs]
print(json.dumps({{
    'uploads without a record': sorted(u for u in up if not any(o.endswith(os.path.basename(u)) for o in owned)),
    'records without an upload': sorted(o for o in owned if os.path.basename(o) not in map(os.path.basename, up)),
    'workspaces without a project': sorted(set(os.listdir(data + '/workspaces')) - {{"", *(r[0] for r in c.execute('SELECT id FROM projects'))}}),
    'leftovers in workspaces': [f for r, ds, fs in os.walk(data + '/workspaces') for f in fs + ds if 'airag-tmp' in f],
    'temporary files': [f for f in os.listdir(data + '/tmp') if not f.startswith('.airag-probe')]}}))"""))  # noqa: S608
            return out + [f"{k}: {v}" for k, v in there.items() if v]

        end = time.monotonic() + 45
        while (bad := wrong()) and time.monotonic() < end:
            time.sleep(0.5)
        if bad:
            raise AssertionError("; ".join(bad) + "\n" + d.log.read_text()[-1500:])
        assert self.write("after.txt", "it goes on\n").status_code == 200 and self.read("after.txt") == "it goes on\n"
        assert "Traceback" not in d.log.read_text(), d.log.read_text()[-3000:]
        return "everything else is sound"

    def close(self) -> None:
        self.disk.close()
        self.model.server.shutdown()
        self.model.server.server_close()


def until(condition: Callable[[], Any], seconds: float = 45) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


def a_project_interrupted(w: World) -> str:
    seen = []
    for name, do, match, there in (("one", "kill", ("INSERT INTO projects",), False), ("two", "kill", ("COMMIT", "INSERT INTO projects"), False),
                                   ("three", "kill after", ("COMMIT", "INSERT INTO projects"), True)):
        w.disk.order(do, *match)
        w.killed(lambda name=name: w.project(name))  # type: ignore[misc]
        assert w.projects().count(name) == there, (name, w.projects())
        if not there:
            assert w.project(name).status_code == 200
        seen.append(f"{do} {' of '.join(match)}: {'there, whole' if there else 'not there, made again'}")
    assert sorted(w.projects()) == ["mine", "one", "three", "two"]
    return "; ".join(seen)


def b_bookkeeping_fails(w: World) -> str:
    w.disk.order("full", "INSERT INTO audit_log", lasts=True)
    r = w.project("once")
    assert r.status_code == 507 and r.json()["outcome"] == "rejected" and w.projects() == ["mine"], r.text  # the entry belongs to the transaction
    r = w.write("b.txt", "stored\n")  # a file is no part of a transaction: it is there, and that is said
    assert r.status_code == 200 and r.headers.get("X-AIRAG-Incomplete") == "audit" and w.read("b.txt") == "stored\n", r.text
    count = lambda what: w.disk.sql(f"SELECT COUNT(*) FROM audit_log WHERE action='{what}'")  # noqa: E731, S608
    before = count("file_written")
    assert w.disk.free_hand() and w.project("once").status_code == 200
    assert w.projects().count("once") == 1 and count("project_created") == "[(2,)]" and until(lambda: count("file_written") > before)
    return ("simulated: a project is refused together with its entry, and repeating it makes one; a file is confirmed, the missing entry is said and written as soon as"
            " the storage takes it")


def c_patch_without_room(w: World) -> str:
    patch, refused = w.patch(), 0
    for room in (0, 60_000, 400_000, 900_000, 2_000_000, 3_000_000, 5_000_000, 9_000_000):
        w.disk.free()
        w.disk.fill(room)
        r = w.apply(patch)
        now = w.texts()
        assert now == (NEW if r.status_code == 200 else OLD), f"{room}: {r.status_code}: a mixture"
        if r.status_code == 200:
            break
        assert r.status_code == 507 and r.json()["outcome"] == "rejected", r.text
        refused += 1
    assert r.status_code == 200 and refused
    return f"really full: refused {refused} times with all six files as before, applied with {room / 1e6:.1f} MB free; never a mixture"


def d_way_back_without_room(w: World) -> str:
    patch = w.patch()
    w.apply(patch).raise_for_status()
    w.disk.fill()
    r = w.revert(patch)
    assert w.texts() == OLD, "the originals only have to be moved"
    said = r.json().get("outcome", "done")
    w.disk.free()
    if r.status_code != 200:
        assert said == "partial" and "could not be recorded" in r.text, r.text
        assert until(lambda: w.revert(patch).status_code == 200)
    assert w.status(patch) == "reverted"
    # the way back itself stops: an error of the device in the middle of applying, and then for every file that is to be put back
    second = w.propose()
    w.disk.order("io", "rename ", nth=4, lasts=True)
    r = w.apply(second)
    assert r.status_code >= 500 and r.json()["outcome"] == "partial" and w.status(second) == "applying", r.text[:800]
    now = w.texts()
    changed = [p for p in now if now[p] == NEW[p]]
    assert all(now[p] in (OLD[p], NEW[p]) for p in now) and changed and all(p in r.text for p in changed), (changed, r.text)
    assert w.disk.free_hand()
    assert w.c.post(f"/api/projects/{w.p}/patches/{second}/finish").status_code == 200 and w.texts() == OLD
    return (f"really full: undoing needs no room for contents (answer: {said}). Simulated device error: {len(changed)} files that stay changed are named,"
            " and one click puts them back")


def e_patch_killed(w: World) -> str:
    patch, seen = w.patch(), []
    for do, match, nth in (("kill", ("UPDATE patches SET status",), 1), ("kill", ("rename ",), 1), ("kill", ("rename ",), 4), ("kill after", ("rename ",), 6), ("kill", ("COMMIT", "'applied'"), 1)):
        w.disk.order(do, *match, nth=nth)
        try:
            w.killed(lambda patch=patch: w.apply(patch))  # type: ignore[misc]
        except AssertionError as exc:
            if "was not killed" in str(exc) and not w.disk.free_hand():
                raise AssertionError(f"there is no such step: {match} {nth}") from exc
            raise
        assert until(lambda patch=patch: w.status(patch) in ("failed", "proposed"), 20), w.status(patch)  # type: ignore[misc]
        assert w.texts() == OLD
        patch = w.propose()
        seen.append(f"{do} {match[-1].strip()} {nth}")
    # twice: the recovery is killed as well
    w.disk.order("kill", "rename ", nth=5)
    with contextlib.suppress(httpx.HTTPError):
        w.apply(patch)
    w.disk.ended()
    w.disk.order("kill", "rename ", nth=2)
    w.disk.serve(obeys=True).ended()
    assert w.disk.free_hand()
    w.serve()
    assert until(lambda: w.status(patch) == "failed") and w.texts() == OLD
    patch = w.propose()
    w.apply(patch).raise_for_status()
    assert w.texts() == NEW and w.status(patch) == "applied"
    return f"all files as before after each of: {', '.join(seen)}; also when the recovery itself is killed and repeated; then applied"


def f_question_without_answer(w: World) -> str:
    cid = w.conversation()
    w.disk.order("full", "INSERT INTO messages", nth=2)
    r = w.ask(cid, "first")
    assert r.status_code == 507 and r.json()["outcome"] == "rejected" and w.messages(cid) == [] and w.model.asked == [], r.text
    w.disk.order("full", "UPDATE messages SET provider_id", lasts=True)
    r = w.ask(cid, "second")
    assert w.model.asked == [] and "was not asked" in r.text, r.text
    assert w.disk.free_hand()
    assert until(lambda: w.messages(cid) == [("user", "complete"), ("assistant", "error")], 20), w.messages(cid)
    r = w.ask(cid, "third")
    assert r.status_code == 200 and r.json()["content"].strip() == w.model.answer.strip() and len(w.model.asked) == 1
    return "simulated: refused as a whole, or stored with an answer that says that no model was asked; the model was asked once, for the one that went through"


def g_streaming_interrupted(w: World) -> str:
    w.model.slow, w.model.words = 0.1, 30
    cid, out = w.conversation(), []
    got: list[Any] = []

    def asking() -> None:
        try:
            got.append(w.ask(cid, "killed"))
        except httpx.HTTPError as exc:
            got.append(exc)

    t = threading.Thread(target=asking)
    t.start()
    assert until(lambda: w.model.asked, 10)
    time.sleep(1)
    assert w.disk.server is not None
    w.disk.server.kill()
    t.join()
    w.disk.ended()
    w.serve()
    assert w.messages(cid) == [("user", "complete"), ("assistant", "interrupted")], w.messages(cid)
    time.sleep(2)
    assert len(w.model.asked) == 1, "a restart asks no model"
    out.append("killed: marked as interrupted, not asked again")
    cid = w.conversation()
    got.clear()
    t = threading.Thread(target=asking)
    t.start()
    assert until(lambda: len(w.model.asked) == 2, 10)
    w.disk.fill()
    t.join()
    r = got[0]
    assert r.status_code == 200 and r.json()["status"] == "complete" and r.json()["content"].strip() == w.model.answer.strip(), r.text
    w.disk.free()
    assert until(lambda: w.messages(cid)[-1] == ("assistant", "complete"), 60), w.messages(cid)
    assert w.c.get(f"/api/conversations/{cid}").json()["messages"][-1]["content"].strip() == w.model.answer.strip() and len(w.model.asked) == 2
    out.append(f"really full during the answer: all of it was shown (stored at once: {r.json().get('stored', True)}), and it is stored after room was made; asked once")
    return "; ".join(out)


def h_upload_killed(w: World) -> str:
    body = b"The Zqvorlax valve is opened at 23 bar.\n" * 2000
    for do, there in (("kill", False), ("kill after", True)):
        w.disk.order(do, "COMMIT", "INSERT INTO files")
        name = f"{do.replace(' ', '-')}.txt"
        w.killed(lambda name=name: w.upload(name, body))  # type: ignore[misc]
        have = w.disk.sql(f"SELECT COUNT(*) FROM files WHERE filename='{name}'")  # noqa: S608 - a constant
        assert have == f"[({int(there)},)]", have
        if not there:
            assert w.upload(name, body).status_code == 200
        fid = json.loads(w.disk.sql(f"SELECT id FROM files WHERE filename='{name}'").replace("(", "[").replace(",)", "]").replace("'", '"'))[0][0]  # noqa: S608
        assert w.c.get(f"/api/files/{fid}/content").content == body or w.c.get(f"/api/files/{fid}/download").content == body
    w.disk.fill(20_000)
    r = w.upload("large.txt", body)
    assert r.status_code == 507 and r.json()["outcome"] == "rejected", r.text
    return "killed before the record: not there, uploaded again; after it: there, with its content. Really full: refused, nothing is left of it"


def i_deleted_without_entry(w: World) -> str:
    w.disk.order("io", "INSERT INTO audit_log", lasts=True)
    r = w.c.post(f"/api/projects/{w.p}/files/delete", json={"path": "a.txt"})  # kept for undoing: one transaction with its entry
    assert r.status_code == 503 and r.json()["outcome"] == "rejected" and w.read("a.txt") == "before\n", r.text
    r = w.c.post(f"/api/projects/{w.p}/files/delete", json={"path": "a.txt", "forever": True})
    assert r.status_code == 200 and "audit" in r.headers.get("X-AIRAG-Incomplete", ""), (r.status_code, r.text, dict(r.headers))
    assert w.read("a.txt") is None and w.disk.free_hand()
    found = lambda: w.disk.sql("SELECT COUNT(*) FROM audit_log WHERE action = 'file_deleted'")  # noqa: E731
    assert until(lambda: found() != "[(0,)]"), "the entry does not come"
    return "simulated: a deletion that can be undone is refused as a whole, and the file is there; one for ever is confirmed, the missing entry is said and written later"


def _start_without_room(w: World, orderly: bool) -> str:
    d = w.disk
    if orderly:
        assert d.stop() == 0 and "airag.db-shm" not in d.sh(f"ls {d.data}")
    else:
        assert d.server is not None
        d.server.kill()
        d.ended()
        d.sh(f"rm -f {d.data}/airag.db-shm")  # it is in memory only on a disk: a power failure takes it away
    d.fill()
    d.serve(obeys=True)
    d.answers("/livez", 200)
    said = d.answers("/healthz", 503)
    assert "no sign of damage" in d.answers("/api/projects", 503).text and said.json()["ok"] is False
    began = time.monotonic()
    d.free()
    d.answers("/healthz", 200, 40)
    took = time.monotonic() - began
    w.c = w.client()
    assert w.projects() == ["mine"] and w.read("a.txt") == "before\n"
    return f"really full: the server says why it cannot start (503), is not restarted in a loop, and went on by itself {took:.1f} s after there was room"


def j_start_after_stop(w: World) -> str:
    return _start_without_room(w, True)


def k_start_after_kill(w: World) -> str:
    w.write("last.txt", "written right before the kill\n").raise_for_status()
    out = _start_without_room(w, False)
    assert w.read("last.txt") == "written right before the kill\n"
    return out


def l_backup_without_room(w: World) -> str:
    d = w.disk
    w.write("big.bin", "x" * 1_900_000).raise_for_status()
    assert d.airag("backup", "create").returncode == 0
    time.sleep(1.1)
    last = d.sh(f"ls {d.data}/backups").split()
    d.fill(100 * 1024 * 1024 + 1_000_000)  # what a backup leaves free, and a little: it begins, or it refuses, and does not end
    r = d.airag("backup", "create")
    assert r.returncode == 1 and "space" in r.stderr and "Traceback" not in r.stderr, r.stderr
    d.free()
    d.fill()
    r2 = d.airag("backup", "prune", "--keep", "1")
    assert r2.returncode == 0 and d.sh(f"ls {d.data}/backups").split() == last, r2.stderr
    assert d.stop() == 0
    r = d.airag("backup", "restore", f"{d.data}/backups/{last[0]}", "--force")
    assert r.returncode == 1 and "Traceback" not in r.stderr and d.sh(f"ls {d.data}/backups").split() == last, r.stdout + r.stderr
    d.free()
    w.serve()
    assert w.projects() == ["mine"] and w.read("a.txt") == "before\n"
    w.write("a.txt", "changed since\n").raise_for_status()
    assert d.stop() == 0
    r = d.airag("backup", "restore", f"{d.data}/backups/{last[0]}", "--force")
    assert r.returncode == 0, r.stderr
    w.serve()
    assert w.read("a.txt") == "before\n"
    return "really full: creating and restoring are refused, the data and the only backup are untouched; with room that backup restores everything"


def m_after_room_was_made(w: World) -> str:
    cid, patch = w.conversation(), w.patch()
    w.disk.fill()
    before = [w.project("no"), w.write("a.txt", "no\n" * 3000), w.upload("no.txt", b"no" * 9000), w.ask(cid, "no"), w.apply(patch)]
    assert [r.status_code for r in before] == [507] * 5 and {r.json()["outcome"] for r in before} == {"rejected"}, [r.text[:200] for r in before]
    assert w.model.asked == [] and w.read("a.txt") == "before\n" and w.texts() == OLD, "reading goes on"
    w.disk.free()
    after = [w.project("yes"), w.write("a.txt", "yes\n"), w.upload("yes.txt", b"yes" * 9000), w.ask(cid, "yes"), w.apply(patch)]
    assert [r.status_code for r in after] == [200] * 5, [r.text[:200] for r in after]
    assert len(w.model.asked) == 1 and w.messages(cid) == [("user", "complete"), ("assistant", "complete")] and w.texts() == NEW and sorted(w.projects()) == ["mine", "yes"]
    return "really full: five kinds of requests are refused as a whole, and all go through without a restart after room was made"


def n_competing(w: World) -> str:
    clients = [w.client() for _ in range(4)]  # a sign-in is stored too, and needs room
    w.disk.fill(900_000)
    made: list[tuple[str, int]] = []
    wrote: list[tuple[str, int]] = []

    def one(who: int) -> None:
        c = clients[who]
        for i in range(30):
            name = f"w{who}-{i}"
            r = c.post("/api/projects", json={"name": name, "description": "x" * 1500})
            assert r.status_code == 200 or r.json()["outcome"] == "rejected", r.text
            made.append((name, r.status_code))
            r = c.put(f"/api/projects/{w.p}/files/content", json={"path": f"{name}.txt", "content": name * 700})
            assert r.status_code == 200 or r.json()["outcome"] == "rejected", r.text
            wrote.append((f"{name}.txt", r.status_code))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, range(4)))
    w.disk.free()
    there = w.projects()
    assert all((n in there) == (s == 200) for n, s in made) and all((w.read(p) == p[:-4] * 700) == (s == 200) for p, s in wrote)
    good, bad = sum(s == 200 for _, s in made + wrote), sum(s == 507 for _, s in made + wrote)
    assert good and bad
    return f"really full: of {good + bad} requests of four clients {good} were confirmed and are there, {bad} were refused and are not there"


def o_health_under_contention(w: World) -> str:
    cid = w.conversation()
    w.model.slow = 0.05
    w.disk.order("hold", "COMMIT", "INSERT INTO projects")  # the write lock is held until the order is gone
    other, asker, slowest = w.client(), w.client(), 0.0
    with ThreadPoolExecutor(2) as pool:
        held = pool.submit(lambda: other.post("/api/projects", json={"name": "long"}))
        assert until(lambda: (w.disk.orders / "done").exists(), 10)
        asked = pool.submit(lambda: asker.post(f"/api/conversations/{cid}/messages", json={"content": "waits", "stream": False, "grounding": "general"}))
        end, n = time.monotonic() + 7, 0
        while time.monotonic() < end:
            begin = time.monotonic()
            assert w.c.get("/healthz").status_code == 200 and w.c.get("/livez").status_code == 200
            slowest, n = max(slowest, time.monotonic() - begin), n + 1
            time.sleep(0.05)
        w.disk.free_hand()
        assert held.result().status_code == 200 and asked.result().status_code == 200
    assert slowest < 2, f"{slowest:.1f} s"
    return f"the write lock was held for 7 s: {n} looks at the health, the slowest took {slowest * 1000:.0f} ms; project and question went through afterwards"


DRILLS: dict[str, tuple[str, Callable[[World], str], str]] = {
    "A": ("Project creation is killed", a_project_interrupted, ""),
    "B": ("The project is stored, its entry in the audit log is not", b_bookkeeping_fails, ""),
    "C": ("A patch to several files does not fit", c_patch_without_room, ""),
    "D": ("The way back of a patch has no room, or stops", d_way_back_without_room, ""),
    "E": ("The server is killed while it applies a patch", e_patch_killed, ""),
    "F": ("The question is stored, the answer cannot begin", f_question_without_answer, ""),
    "G": ("An answer is interrupted", g_streaming_interrupted, ""),
    "H": ("An upload is killed before and after its record", h_upload_killed, ""),
    "I": ("A file is deleted, its entry in the audit log fails", i_deleted_without_entry, ""),
    "J": ("Start on a full disk after an orderly stop", j_start_after_stop, ""),
    "K": ("Start on a full disk after a kill", k_start_after_kill, ""),
    "L": ("Backup and restore without room", l_backup_without_room, "size=200m"),
    "M": ("Work goes on after room was made", m_after_room_was_made, ""),
    "N": ("Four clients compete for the last room", n_competing, ""),
    "O": ("Health while the database is locked for long", o_health_under_contention, ""),
}


@contextlib.contextmanager
def world(where: Path, options: str) -> Iterator[World]:
    w = World(where, options or "size=32m")
    try:
        yield w
    finally:
        w.close()


def run(key: str, work: Path | None) -> dict[str, Any]:
    what, drill, options = DRILLS[key]
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"storage-{key}-", dir=work) as tmp:
        try:
            with world(Path(tmp), options) as w:
                said, ok = f"{drill(w)}. {w.sound(key in 'AH')}", True
        except Exception:
            said, ok = traceback.format_exc()[-3000:], False
    out = {"drill": key, "what": what, "ok": ok, "result": said, "seconds": round(time.monotonic() - start, 1)}
    print(f"{'ok  ' if ok else 'FAIL'} {key} {what} ({out['seconds']} s): {said}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--only", default="")
    ap.add_argument("--at-once", type=int, default=3)
    ap.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(args.at_once) as pool:
        results = list(pool.map(lambda k: run(k, args.work), args.only.split(",") if args.only else DRILLS))
    if args.json:
        args.json.write_text(json.dumps(results, indent=1) + "\n")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
