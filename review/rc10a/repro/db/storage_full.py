"""A full, and then a read-only, data directory (a small tmpfs; needs root or an own mount namespace): are errors honest, is nothing half
done, does work go on without a restart once there is room, can one make room by deleting, does the server start on a full disk?

    sudo AIRAG_SRC=<repo> unshare -m python storage_full.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from check_data_dir import check
from dbcommon import app, done, new_conv, new_project, note, say, upload, verdict, ok


def fill(data: Path, leave: int = 0) -> int:
    """Take all space but ``leave`` bytes."""
    n = 0
    with open(data / "tmp" / "ballast", "ab", buffering=0) as fh:
        try:
            while True:
                n += fh.write(b"\0" * 4096)
        except OSError:
            pass
    if leave:
        size = (data / "tmp" / "ballast").stat().st_size
        with open(data / "tmp" / "ballast", "r+b") as fh:
            fh.truncate(max(0, size - leave))
    return n


def tell(name: str, r, want=(507,)) -> None:
    text = r.text[:150].replace("\n", " ")
    verdict(r.status_code in want, f"{name}: {r.status_code} {text}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="airag-dbcheck-") as d:
        data = Path(d) / "data"
        data.mkdir()
        subprocess.run(["mount", "-t", "tmpfs", "-o", "size=24m", "none", str(data)], check=True)
        try:
            with app(data, raise_errors=False) as (c, ctx):
                p = new_project(c)
                docs = [upload(c, f"d{i}.md", f"# D{i}\n\n" + f"The kiln {i} fires at {900 + i}. " * 400, project_id=p, kind="document") for i in range(8)]
                ok(c.post(f"/api/projects/{p}/index"))
                cid, gone = new_conv(c, project_id=p), new_conv(c)
                say(c, cid, "How hot is kiln 3?")
                say(c, gone, "something " * 500)
                ok(c.put(f"/api/projects/{p}/files/content", json={"path": "a.txt", "content": "before\n"}))
                patch = ok(c.post(f"/api/projects/{p}/patches", json={"title": "t", "edits": {"a.txt": "after\n", "b.txt": "x" * 100_000}}))["id"]
                ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                print("\n== no byte left")
                fill(data)
                rows = {t: ctx.db.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("files", "messages", "projects", "conversations", "documents", "chunks")}  # noqa: S608
                tell("upload", c.post("/api/files", files={"file": ("n.md", b"x" * 300_000)}, data={"project_id": p, "kind": "document"}))
                tell("new project", c.post("/api/projects", json={"name": "q"}))
                tell("save a file", c.put(f"/api/projects/{p}/files/content", json={"path": "a.txt", "content": "y" * 200_000}))
                r = c.post(f"/api/conversations/{cid}/messages", json={"content": "And kiln 4?", "stream": False})
                tell("question (answer at once)", r)
                r = c.post(f"/api/conversations/{cid}/messages", json={"content": "And kiln 5?"})
                tell("question (streamed)", r)
                tell("index again", c.post(f"/api/projects/{p}/index?force=true"))
                r = c.post(f"/api/projects/{p}/patches/{patch}/decision", json={"decision": "approve"})
                r = c.post(f"/api/projects/{p}/patches/{patch}/decision", json={"approve": True}) if r.status_code == 422 else r
                tell("apply a patch", r, (507, 500, 503))
                tell("reading a conversation", c.get(f"/api/conversations/{cid}"), (200,))
                tell("searching", c.post(f"/api/projects/{p}/search", json={"query": "kiln"}), (200,))
                tell("health", c.get("/healthz"), (200, 503))
                tell("sign in again", c.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"}), (200, 507))
                now = {t: ctx.db.scalar(f"SELECT COUNT(*) FROM {t}") for t in rows}  # noqa: S608
                verdict(now == rows, f"nothing half done: rows {rows} -> {now}")
                verdict((data / "workspaces" / p / "a.txt").read_text() == "before\n" and not (data / "workspaces" / p / "b.txt").exists(), "the file of the workspace is as it was")
                print("\n== can the user make room by deleting?")
                r1, r2 = c.delete(f"/api/files/{docs[0]['id']}"), c.delete(f"/api/conversations/{gone}")
                note(f"delete a document: {r1.status_code} {r1.text[:110]}; delete a conversation: {r2.status_code} {r2.text[:110]}")
                r3 = c.post(f"/api/projects/{p}/files/delete", json={"path": "a.txt", "forever": True})
                note(f"delete a workspace file for good: {r3.status_code} {r3.text[:110]}, file there: {(data / 'workspaces' / p / 'a.txt').exists()}")
                note(f"delete a project: {c.delete(f'/api/projects/{p}').status_code}")
                verdict(c.get(f"/api/projects/{p}").status_code == 200, "the refused deletion of a project has deleted nothing" if c.get(f"/api/projects/{p}").status_code == 200 else "the project is gone")
                found = [f for f in check_on(data) if f[0] != "INFO"]
                verdict(not [f for f in found if f[0] == "ERROR"], f"consistency while full: {found}")
                print("\n== a little room (300 KB), many writes")
                fill(data, 300_000)
                codes = [c.post("/api/files", files={"file": (f"m{i}.md", b"y" * 60_000)}, data={"project_id": p, "kind": "document"}).status_code for i in range(12)]
                files = ctx.db.scalar("SELECT COUNT(*) FROM files")
                verdict(set(codes) <= {200, 507} and files == rows["files"] + codes.count(200) - (r1.status_code == 200), f"uploads until full: {codes}; rows {files}")
                r = c.post(f"/api/projects/{p}/index")
                note(f"index with almost no room: {r.status_code} {r.text[:160]}; state {ctx.db.one('SELECT status, error FROM index_state')[:] if ctx.db.one('SELECT 1 FROM index_state') else None}")
                (data / "tmp" / "ballast").unlink()
                print("\n== room again, without a restart")
                tell("question", c.post(f"/api/conversations/{cid}/messages", json={"content": "And kiln 6?", "stream": False}), (200,))
                r = c.post(f"/api/projects/{p}/index")
                tell("index", r, (200,))
                r = c.get(f"/api/projects/{p}/patches").json()
                note(f"patch: {[(x['status'], x['error']) for x in r]}")
                found = [f for f in check_on(data) if f[0] != "INFO"]
                verdict(not [f for f in found if f[0] == "ERROR"], f"consistency: {found}")
                streaming = ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE status='streaming'")
                verdict(streaming == 0, f"no message stays 'streaming': {streaming}")
            print("\n== start on a full disk")
            fill(data)
            try:
                with app(data, raise_errors=False) as (c, ctx):
                    tell("start, reading", c.get("/api/projects"), (200,))
            except BaseException as exc:
                note(f"start or sign-in is not possible: {type(exc).__name__}: {str(exc)[:200]}")
            (data / "tmp" / "ballast").unlink()
            print("\n== read-only while running")
            with app(data, raise_errors=False) as (c, ctx):
                p = new_project(c)
                cid = new_conv(c)
                ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                if subprocess.run(["mount", "-o", "remount,ro", str(data)], capture_output=True, check=False).returncode:
                    note("could not be made read-only while files are open for writing (tmpfs says busy): not tested here")
                else:
                    tell("upload", c.post("/api/files", files={"file": ("n.md", b"x")}, data={"project_id": p, "kind": "document"}), (503,))
                    tell("question", c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False}), (503,))
                    tell("reading", c.get(f"/api/conversations/{cid}"), (200, 503))
                    subprocess.run(["mount", "-o", "remount,rw", str(data)], check=True)
                    tell("question when writable again", c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False}), (200,))
        finally:
            subprocess.run(["umount", str(data)], check=False)
    done()


def check_on(data: Path) -> list:
    return check(data)


if __name__ == "__main__":
    sys.exit(main())
