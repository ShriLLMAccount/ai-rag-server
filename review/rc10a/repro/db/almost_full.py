"""Real shortage of space at every point: on a small tmpfs the free space is varied in steps, and a patch is applied and a question asked with
each. After every attempt the files are either all changed or all as before, and no answer stays 'streaming'. Then the failure is injected
at the one write that follows the transaction of a new question. Needs root:

    AIRAG_SRC=<repo> unshare -m python almost_full.py
"""

import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

from check_data_dir import check
from dbcommon import app, done, new_conv, new_project, note, ok, temp_data, verdict
from storage_full import fill


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="airag-dbcheck-") as d:
        data = Path(d) / "data"
        data.mkdir()
        subprocess.run(["mount", "-t", "tmpfs", "-o", "size=32m", "none", str(data)], check=True)
        try:
            with app(data, raise_errors=False) as (c, ctx):
                p, wrong, stuck, seen, said, text = new_project(c), [], [], Counter(), Counter(), ''
                root = data / "workspaces" / p
                for step in range(18, 45):
                    names = [f"f{i}.txt" for i in range(4)]
                    for n in names:
                        (root / n).write_text("before " * 3000)
                    old = {n: (root / n).read_bytes() for n in names}
                    pt = ok(c.post(f"/api/projects/{p}/patches", json={"title": "t", "edits": {n: "after " * 6000 for n in names} | {"new.txt": "n" * 9000}}))["id"]
                    cid = new_conv(c)
                    ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    fill(data, step * 40_000)
                    r = c.post(f"/api/projects/{p}/patches/{pt}/decision", json={"approve": True})
                    seen[r.status_code] += 1
                    now = {n: (root / n).read_bytes() for n in names}
                    changed = [n for n in names if now[n] != old[n]] + (["new.txt"] if (root / "new.txt").exists() else [])
                    if len(changed) != (5 if r.status_code == 200 else 0):
                        text = r.text
                        wrong.append((r.status_code, len(changed), all(now[n].startswith((b"after ", b"before ")) for n in names)))
                    (data / "tmp" / "ballast").unlink()
                    ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    fill(data, (step - 18) * 4096)
                    q = c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False})
                    said[q.status_code] += 1
                    (data / "tmp" / "ballast").unlink()
                    end = time.monotonic() + 8  # an answer that could not be stored is kept in memory and stored when there is room
                    while time.monotonic() < end and ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE status='streaming'"):
                        time.sleep(0.1)
                    if ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE status='streaming'"):
                        stuck.append((step, q.status_code))
                        ctx.db.execute("UPDATE messages SET status='error' WHERE status='streaming'")
                    (root / "new.txt").unlink(missing_ok=True)
                verdict(not wrong, f"patch with 27 amounts of free space (0.7 to 1.7 MB): answers {dict(seen)}, neither all nor nothing: {Counter(wrong)} (status, files changed, of 5; every file whole)")
                note(f"text of the last such answer: {text}")
                verdict(not stuck, f"question with 0 to 104 KB: answers {dict(said)}, answers that stay 'streaming' 8 s after there is room again: {stuck}")
                note(f"patches: {[tuple(x) for x in ctx.db.query('SELECT status, COUNT(*) FROM patches GROUP BY 1')]}")
                bad = [f for f in check(data) if f[0] == "ERROR"]
                verdict(not bad, f"consistency: {bad}")
            for how in ("a new start", "applying the patch again without a restart"):
                with app(data, raise_errors=False) as (c, ctx):
                    p = new_project(c)
                    root = data / "workspaces" / p
                    left = None
                    for step in range(24, 46):
                        (data / "tmp" / "ballast").unlink(missing_ok=True)
                        for i in range(4):
                            (root / f"f{i}.txt").write_text("before " * 3000)
                        (root / "new.txt").unlink(missing_ok=True)
                        pt = ok(c.post(f"/api/projects/{p}/patches", json={"title": "t", "edits": {f"f{i}.txt": "after " * 6000 for i in range(4)} | {"new.txt": "n" * 9000}}))["id"]
                        ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                        fill(data, step * 40_000)
                        c.post(f"/api/projects/{p}/patches/{pt}/decision", json={"approve": True})
                        left = [f"f{i}.txt" for i in range(4) if (root / f"f{i}.txt").read_text().startswith("after")]
                        if left and ctx.db.scalar("SELECT status FROM patches WHERE id=?", (pt,)) == "applying":
                            break
                    (data / "tmp" / "ballast").unlink()
                    note(f"with room again: {len(left)} files changed, patch says '{ctx.db.scalar('SELECT status FROM patches WHERE id=?', (pt,))}', the page can revert it: "
                         f"{c.post(f'/api/projects/{p}/patches/{pt}/revert').status_code}")
                    if how != "a new start":
                        note(f"answer to applying it again: {c.post(f'/api/projects/{p}/patches/{pt}/decision', json={'approve': True}).text[:120]}")
                        good = all((root / f"f{i}.txt").read_text() == "before " * 3000 for i in range(4))
                if how == "a new start":
                    with app(data, raise_errors=False) as (c, ctx):
                        good = all((root / f"f{i}.txt").read_text() == "before " * 3000 for i in range(4))
                verdict(good, f"{how} brings the earlier files back completely")
        finally:
            subprocess.run(["umount", str(data)], check=False)
    import sqlite3

    with temp_data() as data, app(data, raise_errors=False) as (c, ctx):
        cid, real = new_conv(c), ctx.db.execute

        def full(sql, params=()):
            if sql.startswith("UPDATE conversations SET updated_at"):
                exc = sqlite3.OperationalError("database or disk is full")
                exc.sqlite_errorcode = 13
                raise exc
            return real(sql, params)
        ctx.db.execute = full
        r = c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False})
        ctx.db.execute = real
        m = ok(c.get(f"/api/conversations/{cid}"))["messages"]
        again = c.post(f"/api/conversations/{cid}/regenerate", json={"stream": False})
        verdict(not any(x["status"] == "streaming" for x in m), f"injected: {r.status_code} '{r.json()['detail'][-32:]}', stored {[(x['role'], x['status']) for x in m]}; asking again: {again.status_code} {again.text[:80]}")
        if m:
            c.post(f"/api/messages/{m[-1]['id']}/cancel")
            note(f"after Stop: asking again {c.post(f'/api/conversations/{cid}/regenerate', json={'stream': False}).status_code}")
    done()


if __name__ == "__main__":
    main()
