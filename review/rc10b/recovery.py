"""RC10B disposable storage and concurrency checks. Run with PYTHONPATH=backend.

Prints observations and checks the positive controls. Pass --strict to fail
when any of the additional desired invariants are violated.
"""

import argparse
import asyncio
import errno
import hashlib
import json
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

from airag import __version__
from airag.api.app import create_app
from airag.config import Settings
from airag.core.context import build_context
from airag.core.files import FileStore
from airag.ops import backup, datadir, upgrade

RC8 = "a2778e1c2ae1a0524bec107c8b2054464c0174dd"
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = b"Maplequartz. Inspection interval is 23 days."
ORIGIN = "http://localhost"
logging.disable(logging.WARNING)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def settings(path):
    return Settings(data_dir=path, connections="this_computer")


async def api(client, method, route, **kwargs):
    response = await client.request(method, "/api/" + route, **kwargs)
    assert response.status_code == 200, (method, route.split("/")[0], response.status_code)
    return response.json()


@asynccontextmanager
async def application(path, password, create=False):
    st = settings(path)
    datadir.finish_interrupted_restore(path)
    upgrade.bring_up_to_date(st)
    with datadir.use(path), datadir.server(path):
        ctx = build_context(st)
        try:
            await ctx.startup(background=False)
            if create:
                ctx.auth.create_user("drill", password, is_admin=True)
            transport = httpx.ASGITransport(app=create_app(ctx, manage_lifecycle=False))
            async with httpx.AsyncClient(
                transport=transport, base_url=ORIGIN, headers={"Origin": ORIGIN}
            ) as client:
                login = await api(client, "POST", "auth/login", json={"username": "drill", "password": password})
                client.headers["X-CSRF-Token"] = login["csrf_token"]
                yield ctx, client
        finally:
            await ctx.shutdown()


async def project(client, name="Willow"):
    return (await api(client, "POST", "projects", json={"name": name}))["id"]


async def upload(client, pid, *, body=SAMPLE, title="leaf.txt", cid=None):
    data = {"project_id": pid, "kind": "document", "once": "true"}
    if cid:
        data.update(conversation_id=cid, kind="attachment")
    return await api(client, "POST", "files", files={"file": (title, body, "text/plain")}, data=data)


async def index(client, pid, force=False):
    return await api(client, "POST", f"projects/{pid}/index", params={"force": force})


async def hits(client, pid, term="maplequartz"):
    return (await api(client, "POST", f"projects/{pid}/search", json={"query": term, "mode": "keyword"}))["results"]


async def conversation(client, pid, with_file=False):
    cid = (await api(client, "POST", "conversations", json={"project_id": pid, "provider_id": "simulated"}))["id"]
    fid = (await upload(client, pid, cid=cid))["id"] if with_file else None
    body = {"content": "What is the Maplequartz inspection interval?", "stream": False,
            "local_only": True, "attachment_ids": [fid] if fid else []}
    result = await api(client, "POST", f"conversations/{cid}/messages", json=body)
    assert result["error"] is None, result["status"]
    messages = (await api(client, "GET", f"conversations/{cid}"))["messages"]
    assert len(messages) == 2 and messages[1]["content"]
    return cid, fid, messages


async def duplicate(path):
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        pid = await project(c)
        first, second = await upload(c, pid), await upload(c, pid)
        assert first["id"] == second["id"] and second["already_there"]
        assert len(await api(c, "GET", "files")) == 1
        await api(c, "DELETE", "files/" + first["id"])
        # Both requests execute the real SELECT before either performs its DELETE.
        both = threading.Barrier(2, timeout=15)
        select = FileStore.same_as

        def together(*args):
            both.wait()
            result = select(*args)
            both.wait()
            return result

        with patch.object(FileStore, "same_as", together):
            rows = await asyncio.gather(upload(c, pid), upload(c, pid, title="other.txt"))
        statuses = [(await c.get("/api/files/" + row["id"] + "/content")).status_code for row in rows]
        return {"sequential_survivors": 1, "http": [200, 200], "already_there": [r.get("already_there", False) for r in rows],
                "get_returned_ids": statuses, "records": len(await api(c, "GET", "files")),
                "blobs": len(list(ctx.settings.uploads_dir.glob("*.bin"))),
                "invariant": statuses == [200, 200] and rows[0]["id"] == rows[1]["id"]}


async def fork(path):
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        pid, other = await project(c), await project(c, "Aspen")
        _, fid, msgs = await conversation(c, pid, True)
        fork_id = (await api(c, "POST", "messages/" + msgs[-1]["id"] + "/fork"))["id"]
        route = "conversations/" + fork_id
        await api(c, "PATCH", route, json={"project_id": other})
        before = (await c.get("/api/files/" + fid + "/content")).status_code
        assert before == 200
        await api(c, "DELETE", "projects/" + pid)
        found = await api(c, "GET", route)
        assert found["project_id"] == other and len(found["messages"]) == 2
        referenced = fid in json.dumps(found["messages"][0]["attachments"])
        assert referenced
        after = (await c.get("/api/files/" + fid + "/content")).status_code
        return {"before": before, "after": after, "surviving_messages": len(found["messages"]),
                "still_referenced": referenced, "files": ctx.db.scalar("SELECT count(*) FROM files"),
                "invariant": after == 200}


async def full(path):
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        with patch.object(ctx.workspace, "ensure", side_effect=OSError(errno.ENOSPC, "no space")):
            response = await c.post("/api/projects", json={"name": "Aspen"})
        found = await api(c, "GET", "projects")
        assert response.status_code == 507
        await project(c, "Aspen")
        return {"status": response.status_code, "message": response.json()["detail"], "projects_after_failure": len(found),
                "directories": sum(p["workspace_exists"] for p in found), "projects_after_retry": len(await api(c, "GET", "projects")),
                "invariant": not found}


async def corrupt(path):
    pw = secrets.token_hex(16)
    async with application(path, pw, True) as (ctx, c):
        pid = await project(c)
        fid = (await upload(c, pid))["id"]
        assert (await index(c, pid))["indexed"] == 1
        original = ctx.settings.uploads_dir / (fid + ".bin")
        assert original.read_bytes() == SAMPLE
        original.write_bytes(SAMPLE.replace(b"23", b"92"))  # synthetic latent disk damage, same length
        result = backup.run_backup(ctx.settings)
        archive = Path(result["path"])
        info = backup.verify_backup(archive)
        target = path.parent / "damage-restore"
        backup.restore_backup(archive, target)
    async with application(target, pw) as (ctx, c):
        download = (await c.get("/api/files/" + fid + "/content")).content
        stored = ctx.db.scalar("SELECT sha256 FROM files WHERE id=?", (fid,))
        assert stored == digest(SAMPLE)
        unchanged = (await index(c, pid))["unchanged"]
        return {"verified": result["verified"], "verify_ok": info["ok"], "missing": info["missing"],
                "problems": len(info["problems"]), "file_hash_matches_record": digest(download) == stored,
                "incremental_unchanged": unchanged, "download_contains_92": b"92" in download,
                "indexed_passage_contains_23": any("23" in h["text"] for h in await hits(c, pid)),
                "invariant": digest(download) == stored or bool(info["problems"]) or not info["ok"]}


async def overlap(path):
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        pid = await project(c)
        await upload(c, pid)
        ctx.workspace.write(pid, "manual.txt", "Banyanquartz chapter one.")
        assert (await index(c, pid))["indexed"] == 2
        assert (await index(c, pid))["unchanged"] == 2
        ctx.workspace.write(pid, "manual.txt", "Hazelquartz replacement chapter.")
        entered, release = threading.Event(), threading.Event()
        store = ctx.retrieval._store

        def wait(*args):
            entered.set()
            assert release.wait(15)
            return store(*args)

        with patch.object(ctx.retrieval, "_store", wait):
            job = asyncio.create_task(index(c, pid))
            try:
                assert await asyncio.to_thread(entered.wait, 15)
                before = len(await hits(c, pid, "banyanquartz"))
                clash = (await index(c, pid))["status"]
            finally:
                release.set()
            assert (await job)["indexed"] == 1
        old, new = len(await hits(c, pid, "banyanquartz")), len(await hits(c, pid, "hazelquartz"))
        assert (before, old, new) == (1, 0, 1)
        return {"old_during_commit_wait": before, "old_after": old, "new_after": new, "duplicate_index": clash}


async def residue(path):
    """Delete a project including a readable, read-only source directory."""
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        pid = await project(c)
        ctx.workspace.write(pid, "vendor_copy/note.txt", SAMPLE.decode())
        folder = ctx.settings.workspaces_dir / pid / "vendor_copy"
        data = folder / "note.txt"
        folder.chmod(0o500)
        try:
            response = await c.delete("/api/projects/" + pid)
            ctx.tidy()
            metadata = backup.run_backup(ctx.settings)
            target = path.parent / "residue-restore"
            backup.restore_backup(Path(metadata["path"]), target)
            restored = target / data.relative_to(path)
            return {"delete_http": response.status_code, "projects": len(await api(c, "GET", "projects")),
                    "still_on_disk_after_tidy": data.exists(), "problems": metadata["problem_count"],
                    "restored_from_new_backup": restored.exists() and restored.read_bytes() == SAMPLE,
                    "invariant": response.status_code != 200 or not data.exists()}
        finally:
            if folder.exists():
                folder.chmod(0o700)


async def interrupted_delete(path):
    """Terminate a disposable app after deleting the upload, before deleting its searchable index."""
    pw = secrets.token_hex(16)
    async with application(path, pw, True) as (ctx, c):
        pid = await project(c)
        fid = (await upload(c, pid))["id"]
        await index(c, pid)
        assert len(await hits(c, pid)) == 1
    script = """
from recovery import *
native_delete = FileStore.delete
def stopped(*args):
    assert native_delete(*args)
    os._exit(71)
async def delete():
    async with application(Path(sys.argv[1]), sys.stdin.read()) as (_, client):
        with patch.object(FileStore, "delete", stopped):
            await client.delete("/api/files/" + sys.argv[2])
asyncio.run(delete())
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "backend"), str(Path(__file__).parent.resolve())])}
    child = subprocess.run([sys.executable, "-c", script, str(path), fid], input=pw, text=True, env=env, timeout=60)  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
    assert child.returncode == 71
    async with application(path, pw) as (ctx, c):
        retry = await c.delete("/api/files/" + fid)
        orphan = ctx.db.scalar("SELECT count(*) FROM documents d LEFT JOIN files f ON f.id=d.source_ref"
                               " WHERE d.source='upload' AND f.id IS NULL")
        before = len(await hits(c, pid))
        files = len(await api(c, "GET", "files"))
        health = ctx.db.integrity_check()
        missing = len(ctx.db.query("PRAGMA foreign_key_check"))
        await index(c, pid)
        after = len(await hits(c, pid))
        return {"child_exit": child.returncode, "retry_delete_http": retry.status_code, "uploads": files, "orphan_documents": orphan,
                "hits_after_restart": before, "hits_after_reindex": after, "integrity": health, "bad_foreign_keys": missing,
                "invariant": not orphan and not before}


async def main(root, requested):
    results = {}
    for check in (duplicate, fork, full, corrupt, overlap, residue, interrupted_delete):
        if not requested or check.__name__ in requested:
            results[check.__name__] = await check(root / check.__name__)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checks", nargs="*")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    assert __version__ == "0.1.0rc9" and __debug__
    with tempfile.TemporaryDirectory(prefix="rc10b-drill-") as tmp:
        results = asyncio.run(main(Path(tmp), args.checks))
    assert results and set(args.checks) <= set(results)
    print(json.dumps(results, indent=2, sort_keys=True))
    if args.strict and any(not r.get("invariant", True) for r in results.values()):
        sys.exit(1)
