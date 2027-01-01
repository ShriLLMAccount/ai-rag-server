"""Ends the application at every single step of one operation, and looks at what is left. Started by test_rc10d2a_interruptions.py in a process of its
own: python rc10d2a_crash.py <operation> <empty directory>. Prints one line of JSON.

A step is a writing SQL statement on any connection (a backup has its own), a file that gets its final name, is flushed or is removed, a directory that
is removed, or an entry of an archive. The process that does the operation ends with ``os._exit`` right before that step:
no ``finally``, no commit, no flush, like a process that is killed. (Not a power failure: what the kernel has got is not lost.) Each step gets a
fresh copy of the same data, so the trials do not depend on one another."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests"), str(ROOT / "workers" / "common")]

from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.ops import backup  # noqa: E402
from airag.workspace import safefs  # noqa: E402
from rc10d2a_tools import (  # noqa: E402
    ask,
    attach,
    conversation,
    in_archive,
    in_database,
    index,
    ok,
    project,
    settle,
    texts,
    upload,
    write,
)

GONE, KEPT, NEW = "Zqvorlax7731", "Xjumbrel2204", "Wyldemar5518"
WAS, STAYS = f"The {GONE} valve is opened at 23 bar.\n", f"The {KEPT} pump is checked every 14 days.\n"
PASSWORD = "correct-horse-battery-staple"  # synthetic
KILLED = 77


class World:
    def __init__(self, data: Path) -> None:
        self.settings = load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_WORKER_API_ON_MAIN": "true"})
        self.ctx = build_context(self.settings)
        self.client = TestClient(create_app(self.ctx, background=False), base_url="http://testserver")

    def __enter__(self) -> World:
        if self.ctx.db.one("SELECT 1 FROM users") is None:
            self.ctx.auth.create_user("alice", PASSWORD, is_admin=True)
        self.client.__enter__()
        self.client.headers["X-CSRF-Token"] = ok(self.client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}))["csrf_token"]
        return self

    def __exit__(self, *exc: Any) -> None:
        self.client.__exit__(*exc)


def prepare(w: World) -> dict[str, str]:
    c = w.client
    p, q = project(c, "Goes"), project(c, "Stays")
    ids = {"p": p, "q": q, "gone": upload(c, p, "valve.md", WAS), "kept": upload(c, p, "pump.md", STAYS)}
    upload(c, q, "pump.md", STAYS)
    write(c, p, "w.md", WAS)
    write(c, q, "w.md", STAYS)
    index(c, p), index(c, q)
    ids["cid"] = conversation(c, p)
    ids["shared"] = attach(c, ids["cid"], p, "shared.txt", STAYS)
    last = ok(ask(c, ids["cid"], "What is attached?", attachment_ids=[ids["shared"]], grounding="general"))
    ids["fork"] = str(ok(c.post(f"/api/messages/{last['message_id']}/fork"))["id"])
    ok(c.patch(f"/api/conversations/{ids['fork']}", json={"project_id": q}))
    ids["a"] = attach(c, ids["cid"], p, "a.txt", WAS)  # only the first conversation goes on with this one
    ids["question"] = ok(ask(c, ids["cid"], "And this one?", attachment_ids=[ids["a"]], grounding="general"))["user_message_id"]
    ids["new"] = upload(c, p, "valve2.md", WAS.replace(GONE, NEW))
    return ids


def look(w: World, ids: dict[str, str]) -> dict[str, Any]:
    """What a user can still find of the text that goes, by where it was."""
    c, p = w.client, ids["p"]
    alive = c.get(f"/api/projects/{p}").status_code == 200
    found = json.loads(texts(c, p, f"{GONE} valve")) if alive else []
    return {"found": sorted({h["path"] for h in found if GONE in h["text"]}),
            "upload": c.get(f"/api/files/{ids['gone']}/content").status_code == 200, "file": alive and c.get(f"/api/projects/{p}/files/content", params={"path": "w.md"}).status_code == 200,
            "attachment": c.get(f"/api/files/{ids['a']}/content").status_code == 200, "conversation": c.get(f"/api/conversations/{ids['cid']}").status_code == 200, "project": alive}


# Name of the operation -> (what is done, what of ``look`` is gone or not found when it is done).
def _replace(w: World, ids: dict[str, str]) -> Any:
    return w.client.post(f"/api/projects/{ids['p']}/documents/replace", json={"old": ids["gone"], "new": ids["new"]})


def _delete(what: str, key: str) -> Callable[..., Any]:
    return lambda w, ids: w.client.delete(f"/api/{what}/{ids[key]}")


def _edit(w: World, ids: dict[str, str]) -> Any:
    return w.client.put(f"/api/projects/{ids['p']}/files/content", json={"path": "w.md", "content": f"Now {NEW}.\n"})


def _index_after_edit(w: World, ids: dict[str, str]) -> Any:
    return w.client.post(f"/api/projects/{ids['p']}/index")


def _forever(w: World, ids: dict[str, str]) -> Any:
    return w.client.post(f"/api/projects/{ids['p']}/files/delete", json={"path": "w.md", "forever": True})


def _rename(w: World, ids: dict[str, str]) -> Any:
    return w.client.post(f"/api/projects/{ids['p']}/files/rename", json={"src": "w.md", "dst": "moved.md"})


def _scrub(w: World, ids: dict[str, str]) -> Any:
    settle(w.ctx)


def _backup(w: World, ids: dict[str, str]) -> Any:
    backup.run_backup(w.settings)


OPERATIONS: dict[str, tuple[Callable[..., Any], set[str]]] = {
    "document": (_delete("files", "gone"), {"upload"}),
    "replace": (_replace, {"upload"}),
    "message": (_delete("messages", "question"), {"attachment"}),
    "conversation": (_delete("conversations", "cid"), {"attachment", "conversation"}),
    "project": (_delete("projects", "p"), {"upload", "file", "attachment", "conversation", "project"}),
    "workspace file": (_forever, {"file"}),
    "edit": (_edit, set()),
    "rename": (_rename, set()),
    "index": (_index_after_edit, set()),
    "clean the index": (_scrub, set()),
    "backup": (_backup, set()),
    "backup of a changed file": (_backup, set()),  # by another program, with the same size and time
}


def end_at(step: int) -> tuple[list[str], list[bool]]:
    """As soon as something is in the second list, every step is counted, and the process ends right before number ``step`` (0: never)."""
    steps: list[str] = []
    counting: list[bool] = []

    def count(what: str) -> None:
        if not counting:
            return
        steps.append(what)
        if len(steps) == step:
            os._exit(KILLED)

    connect = sqlite3.connect

    def traced(*a: Any, **kw: Any) -> Any:
        conn = connect(*a, **kw)
        conn.set_trace_callback(lambda sql: count(" ".join(sql.split())[:80]) if not sql.startswith(("SELECT", "PRAGMA", "--", "WITH")) else None)
        return conn

    sqlite3.connect = traced  # type: ignore[assignment]
    unlink, rmtree = os.unlink, shutil.rmtree

    def unlink_(path: Any, *a: Any, **kw: Any) -> None:
        count(f"unlink {Path(os.fspath(path)).name[:12]}")
        unlink(path, *a, **kw)

    def rmtree_(path: Any, *a: Any, **kw: Any) -> None:
        count(f"rmtree {Path(path).name[:12]}")
        rmtree(path, *a, **kw)
        count(f"after rmtree {Path(path).name[:12]}")

    def before(what: str, f: Callable[..., Any]) -> Callable[..., Any]:
        def counted(*a: Any, **kw: Any) -> Any:
            count(what)
            return f(*a, **kw)
        return counted

    os.unlink, shutil.rmtree = unlink_, rmtree_  # type: ignore[assignment]
    for name in ("replace", "rename", "link", "fsync"):
        setattr(os, name, before(name, getattr(os, name)))
    if hasattr(safefs, "_renameat2"):
        safefs._renameat2 = before("change places", safefs._renameat2)
    tarfile.TarFile.addfile = before("entry of an archive", tarfile.TarFile.addfile)  # type: ignore[method-assign]
    return steps, counting


def do(name: str, data: Path, ids: dict[str, str], step: int, report: Path) -> None:
    """In a child: the operation up to this step."""
    steps, counting = end_at(step)
    with World(data) as w:
        if name in ("index",):
            (w.settings.workspaces_dir / ids["p"] / "w.md").write_text(f"Now {NEW}.\n")
        if name == "backup of a changed file":
            f = w.settings.workspaces_dir / ids["p"] / "w.md"
            st = f.stat()
            f.write_text(WAS.replace(GONE, NEW))
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
            assert f.stat().st_size == st.st_size
        if name in ("clean the index", "backup"):
            ok(w.client.delete(f"/api/files/{ids['gone']}"))
        counting.append(True)
        r = OPERATIONS[name][0](w, ids)
        assert r is None or r.status_code == 200, r.text
        report.write_text(json.dumps(steps))
    os._exit(0)


def check(name: str, data: Path, ids: dict[str, str]) -> list[str]:
    """After the restart: is it as if it had not been done, or done? Does it work when it is repeated? Is what stays there?"""
    wrong = []
    operation, goes = OPERATIONS[name]
    with World(data) as w:
        w.ctx.tidy()
        if hasattr(w.ctx.retrieval, "look_at_all"):  # (not in the version that this is compared with)
            w.ctx.retrieval.look_at_all()
        c, state = w.client, look(w, ids)
        if name.startswith("backup"):  # what has the name of a backup is a whole one, and does not have the deleted text
            for n, f in enumerate(w.settings.backups_dir.glob("*.tar.gz")):
                backup.verify_backup(f, scratch=w.settings.tmp_dir)
                backup.restore_backup(f, there := data.parent / f"restored{n}")
                with contextlib.closing(sqlite3.connect(there / "airag.db")) as conn:
                    names = {r[0] for r in conn.execute("SELECT path FROM documents")}
                    passages = " ".join(r[0] for r in conn.execute("SELECT c.text FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.path = 'w.md'"))
                if name != "backup":
                    if GONE in passages or KEPT not in passages:
                        wrong.append("the index in the backup that was made has the text from before the change")
                elif "valve.md" in names or not {"pump.md", "w.md"} <= names:
                    wrong.append(f"the backup that was made has the documents {sorted(names)}")
        halves = {state[k] for k in goes}
        if len(halves) > 1:
            wrong.append(f"half done: {state}")
        if "valve.md" in state["found"] and not state["upload"]:
            wrong.append("the text of a deleted document is found")
        if "w.md" in state["found"] and (not state["file"] or GONE not in c.get(f"/api/projects/{ids['p']}/files/content", params={"path": "w.md"}).text):
            wrong.append("the text of a changed or deleted file is found")
        if state["found"] and "valve.md" in state["found"] and name in ("clean the index", "backup"):
            wrong.append("it came back")
        if (r := operation(w, ids)) is not None and r.status_code not in (200, 404, 409):
            wrong.append(f"cannot be repeated: {r.status_code} {r.text[:100]}")
        after = look(w, ids)
        if left := [k for k in goes if after[k]]:
            wrong.append(f"still there after it was repeated: {left}")
        if name == "replace" and "valve.md" in after["found"]:
            wrong.append("the replaced text is found")
        # what stays
        if KEPT not in texts(c, ids["q"], f"{KEPT} pump"):
            wrong.append("the other project lost its text")
        if c.get(f"/api/files/{ids['shared']}/content").content != STAYS.encode():
            wrong.append("an attachment that another conversation uses is gone")
        if len(ok(c.get(f"/api/conversations/{ids['fork']}"))["messages"]) != 2:
            wrong.append("the other conversation is not whole")
        if name != "project" and (c.get(f"/api/files/{ids['kept']}/content").content != STAYS.encode() or KEPT not in texts(c, ids["p"], f"{KEPT} pump")):
            wrong.append("another document is gone")
        for sql, good in (("PRAGMA integrity_check", "ok"), ("PRAGMA foreign_key_check", None)):
            if w.ctx.db.scalar(sql) != good:
                wrong.append(f"{sql}: {w.ctx.db.scalar(sql)}")
        w.ctx.db.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
        # the disk and the database say the same
        old = time.time() - 7200
        for d in (w.settings.uploads_dir, w.settings.patch_backups_dir):
            for f in d.iterdir() if d.is_dir() else ():
                os.utime(f, (old, old))
        w.ctx.tidy()
        known = {r["storage_name"] for r in w.ctx.db.query("SELECT storage_name FROM files")}
        if (there := {f.name for f in w.settings.uploads_dir.iterdir()}) != known:
            wrong.append(f"files and records differ: {len(there - known)} too many, {len(known - there)} missing")
        if {d.name for d in w.settings.workspaces_dir.iterdir()} != {r["id"] for r in w.ctx.db.query("SELECT id FROM projects")}:
            wrong.append("workspaces and projects differ")
        archive = Path(backup.run_backup(w.settings)["path"])
        if name in ("project", "clean the index", "backup"):
            settle(w.ctx)
            here = in_database(w.settings.db_path, "valve.md") if name != "project" else in_database(w.settings.db_path, GONE)
            if name == "project" and (here or in_archive(archive, GONE)):
                wrong.append(f"its text is still in {here}, or in a new backup")
        if not in_archive(archive, KEPT):
            wrong.append("the backup lacks what stays")
        backup.verify_backup(archive, scratch=w.settings.tmp_dir)
    return wrong


def main(name: str, base: Path, at_once: int = 1) -> None:
    template, ids_file = base / "template", base / "ids.json"
    template.mkdir(parents=True)

    def child(work: Callable[[], Any]) -> int:
        if (pid := os.fork()) == 0:  # this process has no threads and no open database
            try:
                work()
            except BaseException:
                import traceback

                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])

    def first() -> None:
        with World(template / "data") as w:
            ids_file.write_text(json.dumps(prepare(w)))

    assert child(first) == 0
    ids = json.loads(ids_file.read_text())

    def trial(step: int) -> tuple[int, list[str]]:
        data, report = base / f"t{step}" / "data", base / f"t{step}" / "wrong.json"
        shutil.copytree(template / "data", data, symlinks=True)
        code = child(lambda: do(name, data, ids, step, report))
        steps = json.loads(report.read_text()) if code == 0 else []
        if step:
            assert child(lambda: report.write_text(json.dumps(check(name, data, ids)))) == 0, f"step {step}"
            steps = json.loads(report.read_text())
        shutil.rmtree(base / f"t{step}")
        return code, steps

    code, steps = trial(0)
    assert code == 0 and steps, "the operation itself works"

    def some(part: int) -> None:
        wrong, killed = {}, 0
        for step in range(1 + part, len(steps) + 1, at_once):
            code, bad = trial(step)
            assert code in (KILLED, 0), (step, code)
            killed += code == KILLED
            if bad:
                wrong[f"{step} before: {steps[step - 1]}"] = bad
        (base / f"part{part}.json").write_text(json.dumps([killed, wrong]))

    pids = []
    for part in range(at_once):
        if (pid := os.fork()) == 0:
            try:
                some(part)
                os._exit(0)
            except BaseException:
                import traceback

                traceback.print_exc()
                os._exit(1)
        pids.append(pid)
    assert [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids] == [0] * at_once, "see above"
    parts = [json.loads((base / f"part{i}.json").read_text()) for i in range(at_once)]
    print(json.dumps({"steps": len(steps), "killed": sum(k for k, _ in parts), "wrong": {k: v for _, w in parts for k, v in w.items()}}))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1)
