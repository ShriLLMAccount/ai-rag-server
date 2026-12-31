"""Is the data directory consistent (check_data_dir.py) after
  1. two processes index the same project (server and `airag reindex`), while documents come and go and conversations are written by threads
  2. a project is deleted while it is being indexed
  3. SIGKILL at random moments of mixed work, KILLS times (default 15), each followed by a new start

    AIRAG_SRC=<repo> python concurrency_and_kill.py [KILLS]
"""

from __future__ import annotations

import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from check_data_dir import check
from dbcommon import SRC, app, done, new_conv, new_project, note, ok, temp_data, upload, verdict


def text(i: int) -> str:
    return f"# D{i}\n\n" + f"The kiln {i} fires at {900 + i} degrees. " * random.randint(5, 400)


def errors(data: Path) -> list:
    return [f for f in check(data) if f[0] != "INFO"]


def busy_child(data: Path) -> None:
    """Mixed work until it is killed."""
    random.seed(os.getpid())
    with app(data, raise_errors=False) as (c, ctx):
        pids = [p["id"] for p in c.get("/api/projects").json()]
        print("ready", flush=True)

        def work(n: int) -> None:
            rnd = random.Random(n + os.getpid())
            while True:
                p = rnd.choice(pids)
                try:
                    k = rnd.random()
                    if k < .3:
                        upload(c, f"x{rnd.random()}.md", text(rnd.randint(0, 99)), project_id=p, kind="document")
                    elif k < .45:
                        fs = [f for f in c.get("/api/files", params={"project_id": p}).json() if f["kind"] == "document"]
                        if len(fs) > 5:
                            c.delete(f"/api/files/{rnd.choice(fs)['id']}")
                    elif k < .6:
                        c.post(f"/api/projects/{p}/index", params={"force": rnd.random() < .2})
                    elif k < .8:
                        cid = new_conv(c, project_id=p)
                        f = upload(c, "a.txt", "att", conversation_id=cid, project_id=p, kind="attachment")
                        c.post(f"/api/conversations/{cid}/messages", json={"content": "kiln?", "stream": False, "attachment_ids": [f["id"]]})
                        c.post(f"/api/conversations/{cid}/regenerate", json={"stream": False})
                        if rnd.random() < .5:
                            c.delete(f"/api/conversations/{cid}")
                    elif k < .9:
                        c.put(f"/api/projects/{p}/files/content", json={"path": f"s{rnd.randint(0, 5)}.py", "content": f"x = {rnd.random()}\n" * 200})
                    else:
                        r = c.post(f"/api/projects/{p}/files/delete", json={"path": f"s{rnd.randint(0, 5)}.py"})
                        if r.status_code == 200 and rnd.random() < .5:
                            c.post(f"/api/projects/{p}/patches/{r.json()['patch_id']}/revert")
                except AssertionError:
                    pass
        for n in range(4):
            threading.Thread(target=work, args=(n,), daemon=True).start()
        time.sleep(60)


def main() -> None:
    kills = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    env = {**os.environ, "PYTHONPATH": str(SRC / "backend")}
    with temp_data() as data:
        with app(data, raise_errors=False) as (c, ctx):
            p = new_project(c)
            ids = [upload(c, f"d{i}.md", text(i), project_id=p, kind="document")["id"] for i in range(80)]
            cli = [sys.executable, "-m", "airag.cli", "reindex", "--project", p, "--force"]
            other = subprocess.Popen(cli, env={**env, "AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "ERROR"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            bad: list[int] = []

            def index() -> None:
                for _ in range(6):
                    bad.append(c.post(f"/api/projects/{p}/index?force=true").status_code)

            def docs() -> None:
                for i in range(30):
                    bad.append(c.delete(f"/api/files/{ids[i]}").status_code)
                    upload(c, f"n{i}.md", text(i), project_id=p, kind="document")

            def chat() -> None:
                for _ in range(15):
                    bad.append(c.post(f"/api/conversations/{new_conv(c, project_id=p)}/messages", json={"content": "kiln 7?", "stream": False}).status_code)
            ts = [threading.Thread(target=f) for f in (index, docs, chat, chat)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            out = other.communicate(timeout=100)[0]
            note(f"command beside the server: exit {other.returncode} {out[-160:].strip()}")
            verdict(set(bad) == {200} and other.returncode == 0, f"{len(bad)} requests while two processes index: {sorted(set(bad))}")
            ok(c.post(f"/api/projects/{p}/index"))
            n = ctx.db.scalar("SELECT COUNT(*) FROM documents")
            verdict(not errors(data) and n == 80, f"consistent, {n} documents for 80 files: {errors(data)}")

            q = new_project(c)
            for i in range(60):
                upload(c, f"d{i}.md", text(i), project_id=q, kind="document")
            r: dict = {}
            t = threading.Thread(target=lambda: r.setdefault("r", c.post(f"/api/projects/{q}/index")))
            t.start()
            time.sleep(0.15)
            ok(c.delete(f"/api/projects/{q}"))
            t.join()
            left = {x: ctx.db.scalar(f"SELECT COUNT(*) FROM {x} WHERE project_id=?", (q,)) for x in ("documents", "chunks", "embeddings", "index_state", "files")}  # noqa: S608
            verdict(not any(left.values()) and not errors(data), f"a project deleted while it is indexed ({r['r'].status_code}): {left} {errors(data)}")
            new_project(c)
        found_all: list[str] = []
        t0 = time.monotonic()
        for i in range(kills):
            child = subprocess.Popen([sys.executable, __file__, "child", str(data)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            child.stdout.readline()
            time.sleep(random.uniform(0.2, 2.0))
            child.send_signal(signal.SIGKILL)
            child.wait()
            raw = [f for f in check(data) if f[0] == "ERROR"]
            with app(data) as (c, ctx):
                after = errors(data)
            found_all += [f"kill {i} before start: {f}" for f in raw] + [f"kill {i} after start: {f}" for f in after if f[0] == "ERROR"]
            last = after
            if time.monotonic() - t0 > 100:
                kills = i + 1
                break
        with app(data) as (c, ctx):
            size = {x: ctx.db.scalar(f"SELECT COUNT(*) FROM {x}") for x in ("documents", "chunks", "messages", "files", "patches")}  # noqa: S608
            for pr in c.get("/api/projects").json():
                ok(c.post(f"/api/projects/{pr['id']}/index"))
            end = errors(data)
        verdict(not found_all, f"{kills} times SIGKILL during mixed work ({size}): {len(found_all)} errors {found_all[:4]}")
        note(f"left over after the last start: {last}")
        verdict(not [f for f in end if f[0] == "ERROR"], f"after a last index run: {end}")
    done()


if __name__ == "__main__":
    busy_child(Path(sys.argv[2])) if sys.argv[1:2] == ["child"] else main()
