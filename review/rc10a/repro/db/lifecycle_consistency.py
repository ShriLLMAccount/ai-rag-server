"""Runs the usual life of an installation through the HTTP interface and checks the data directory with check_data_dir.py after each step:
uploads, index, index again, replacement, stop of an index run, conversations, versions, forks, deletions, bin (patches), agent runs,
an evaluation, disabling a user, restart, project deletion. Prints what the checker says that is not in order at each step.

    AIRAG_SRC=<repo> python lifecycle_consistency.py
"""

from __future__ import annotations

import asyncio
import threading
import time

from dbcommon import app, login, new_conv, new_project, note, ok, say, temp_data, upload, verdict, done
from check_data_dir import check

STEPS = 0


def look(data, step: str) -> list:
    global STEPS
    STEPS += 1
    found = check(data)
    errors = [f for f in found if f[0] == "ERROR"]
    verdict(not errors, f"after: {step}")
    for f in found:
        if f[0] != "INFO" or "without a workspace" not in f[1]:
            note(" ".join(f))
    return found


def main() -> None:
    with temp_data() as data:
        with app(data) as (c, ctx):
            look(data, "first start")
            p = new_project(c, "kiln")
            docs = [upload(c, f"d{i}.md", f"# Doc {i}\n\n" + f"The kiln number {i} fires at {900 + i} degrees.\n\n" * 40, project_id=p, kind="document") for i in range(6)]
            for i in range(5):
                ok(c.put(f"/api/projects/{p}/files/content", json={"path": f"src/m{i}.py", "content": f"def fire_{i}():\n    return {i}\n"}))
            look(data, "uploads, not indexed")
            ok(c.post(f"/api/projects/{p}/index"))
            look(data, "index")
            r = ok(c.post(f"/api/projects/{p}/index"))
            verdict(r["indexed"] == 0 and r["unchanged"] == 11, f"a second run changes nothing: {r['indexed']} indexed, {r['unchanged']} unchanged")
            ok(c.post(f"/api/projects/{p}/index?force=true"))
            look(data, "index built again (force)")
            twin = upload(c, "d0.md", b"# Doc 0\n\nNew text of the kiln.\n", project_id=p, kind="document")
            ok(c.post(f"/api/projects/{p}/documents/replace", json={"old": docs[0]["id"], "new": twin["id"]}))
            look(data, "a document was replaced, before the index run")
            ok(c.post(f"/api/projects/{p}/index"))
            look(data, "a document was replaced")
            before = ctx.db.scalar("SELECT COUNT(*) FROM files")
            again = [ok(c.post("/api/files", files={"file": ("d1.md", (data / "uploads" / ctx.db.scalar("SELECT storage_name FROM files WHERE id=?", (docs[1]["id"],))).read_bytes())},
                               data={"project_id": p, "kind": "document", "once": "true"})) for _ in range(3)]
            verdict(ctx.db.scalar("SELECT COUNT(*) FROM files") == before and all(a.get("already_there") for a in again), "the same document three times more (once=true): stored once")
            look(data, "same uploads again")
            # stop during a run
            for i in range(40):
                upload(c, f"n{i}.md", f"# N {i}\n\n" + f"Note {i} about glaze.\n\n" * 200, project_id=p, kind="document")
            t = threading.Thread(target=lambda: ok(c.post(f"/api/projects/{p}/index")))
            t.start()
            while t.is_alive() and not ok(c.post(f"/api/projects/{p}/index/stop"))["stopping"]:
                time.sleep(0.01)
            t.join()
            look(data, f"index run stopped ({ctx.db.scalar('SELECT COUNT(*) FROM documents WHERE project_id=?', (p,))} of 51 documents)")
            ok(c.post(f"/api/projects/{p}/index"))
            look(data, "index run went on")
            for d in docs[1:3]:
                ok(c.delete(f"/api/files/{d['id']}"))
            look(data, "two documents deleted")

            cid = new_conv(c, project_id=p)
            a1 = upload(c, "a1.txt", "attachment one", conversation_id=cid, project_id=p, kind="attachment")
            say(c, cid, "How hot is kiln 3?", attachment_ids=[a1["id"]])
            say(c, cid, "And kiln 4?")
            say(c, cid, "And kiln 5?")
            msgs = ok(c.get(f"/api/conversations/{cid}"))["messages"]
            ok(c.post(f"/api/messages/{msgs[2]['id']}/edit", json={"content": "And number 4, please?", "stream": False}))
            ok(c.post(f"/api/conversations/{cid}/regenerate", json={"stream": False}))
            look(data, "conversation with an attachment, a changed question and a second answer")
            last = ok(c.get(f"/api/conversations/{cid}"))["messages"][-1]["id"]
            fork = ok(c.post(f"/api/messages/{last}/fork"))["id"]
            look(data, "fork")
            ok(c.delete(f"/api/conversations/{cid}"))
            verdict(c.get(f"/api/files/{a1['id']}/content").status_code == 200, "the attachment that the fork needs is still there after the original is deleted")
            look(data, "original conversation deleted")
            m = ok(c.get(f"/api/conversations/{fork}"))["messages"]
            ok(c.delete(f"/api/messages/{m[2]['id']}"))
            look(data, "a question and its versions deleted")
            # bin
            ok(c.post(f"/api/projects/{p}/files/delete", json={"path": "src/m0.py"}))
            pid = ok(c.post(f"/api/projects/{p}/files/delete", json={"path": "src"}))["patch_id"]
            look(data, "a file and a folder deleted (kept in the bin)")
            ok(c.post(f"/api/projects/{p}/patches/{pid}/revert"))
            look(data, "folder brought back")
            # evaluation (tests of the application)
            ev = c.post("/api/evaluations/app", json={})
            if ev.status_code < 300:
                eid = ev.json()["id"]
                end = time.monotonic() + 90
                while time.monotonic() < end and ok(c.get(f"/api/evaluations/{eid}"))["status"] in ("queued", "running"):
                    time.sleep(0.5)
                e = ok(c.get(f"/api/evaluations/{eid}"))
                look(data, f"evaluation: {e['status']} {e['progress']}")
                ok(c.delete(f"/api/evaluations/{eid}"))
                look(data, "evaluation deleted")
            else:
                note(f"evaluation not started: {ev.status_code} {ev.text[:200]}")
        with app(data) as (c, ctx):
            look(data, "restart")
        agent(data)
        with app(data) as (c, ctx):
            ctx.auth.create_user("bob", "correct-horse-battery-staple")
            token = c.headers["X-CSRF-Token"], dict(c.cookies)
            c.cookies.clear()
            login(c, "bob")
            new_conv(c)
            ctx.auth.set_disabled("bob", True)
            verdict(c.get("/api/projects").status_code == 401 and ctx.db.scalar("SELECT COUNT(*) FROM sessions s JOIN users u ON u.id=s.user_id WHERE username='bob'") == 0,
                    "a disabled user has no session")
            c.headers["X-CSRF-Token"], cookies = token
            c.cookies.clear()
            c.cookies.update(cookies)
            look(data, "user disabled (its data stays; there is no deletion of users)")
            for x in ok(c.get("/api/projects")):
                ok(c.delete(f"/api/projects/{x['id']}"))
            look(data, "all projects deleted")
            left = {t: ctx.db.scalar(f"SELECT COUNT(*) FROM {t}") for t in (  # noqa: S608
                "projects", "documents", "chunks", "chunks_fts_docsize", "embeddings", "patches", "executions", "agent_runs", "agent_steps", "agent_events", "repo_files", "repo_symbols",
                "repo_refs", "project_memory", "files", "index_state")}
            verdict(not any(left.values()), f"nothing of the projects is left in {len(left)} tables: {({k: v for k, v in left.items() if v})}")
            verdict(not list((data / 'uploads').iterdir()) and not list((data / 'workspaces').iterdir()) and not list((data / 'patch-backups').iterdir()),
                    "no upload, workspace or patch backup is left on the disk")
    done()


def agent(data) -> None:
    from airag.core.context import build_context
    from dbcommon import settings
    from fixtures.agent_harness import FIX, PLAN, WRONG, Harness

    async def runs() -> None:
        ctx = build_context(settings(data))
        await ctx.startup(background=False)
        h = Harness(ctx)
        project = h.project()
        h.model(PLAN, FIX, WRONG, FIX)
        run = await h.settle(h.create(project))
        look(data, f"agent run, first stop: {run['state']}")
        for _ in range(5):
            if run["state"].startswith("AWAITING"):
                run = await h.go(run)
        look(data, f"agent run: {run['state']}")
        h.model(PLAN, FIX)
        second = await h.settle(h.create(h.project()))
        await asyncio.to_thread(ctx.agent.cancel, h.user, second["id"])
        await asyncio.sleep(0.3)
        look(data, "second agent run cancelled")
        ctx.agent.delete(h.user, second["id"])
        look(data, "second agent run deleted")
        await ctx.shutdown()

    asyncio.run(runs())


if __name__ == "__main__":
    main()
