"""Run a bounded recovery drill on disposable, synthetic data only.

Requires a Git checkout with RC8 in history and the RC9 dependencies.
Run PYTHONPATH=backend python review/rc10b/recovery_drill.py
"""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
from recovery import (
    RC8,
    ROOT,
    SAMPLE,
    api,
    application,
    conversation,
    digest,
    hits,
    index,
    project,
    settings,
    upload,
)

from airag import __version__
from airag.agent.states import S, transition
from airag.config import Settings
from airag.core.connections import Connections
from airag.core.context import build_context
from airag.db import Database
from airag.db.migrate import migrate
from airag.ops import backup, datadir, upgrade
from airag.providers.base import ProviderConfig, ProviderError
from airag.providers.costs import CostLedger, Price
from airag.research.service import ResearchError

CHILD = """
import asyncio, io, logging, os, secrets, sys
from pathlib import Path
from airag import __version__
from airag.config import Settings
from airag.core.context import build_context
from airag.core.files import FileStore
from airag.db import Database
from airag.ops import backup, datadir, upgrade
logging.disable(logging.WARNING)
path = Path(sys.argv[1])
st = Settings(data_dir=path)
"""


def process(code, path, *args, expected=73, source=ROOT):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(source / "backend"), "PYTHONDONTWRITEBYTECODE": "1",
           "HOME": str(path.parent), "LANG": "C.UTF-8"}
    task = subprocess.run([sys.executable, "-c", CHILD + code, path, *args], env=env, cwd=path.parent, timeout=75)
    assert task.returncode == expected, task.returncode


def verify_db(path):
    with closing(sqlite3.connect(path / "airag.db")) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        # FTS5 rank=1 also checks its external content table, unlike integrity_check alone.
        conn.execute("INSERT INTO chunks_fts(chunks_fts,rank) VALUES('integrity-check',1)")
        assert not conn.execute("SELECT id FROM documents d WHERE chunk_count != "
                                "(SELECT count(*) FROM chunks c WHERE c.document_id=d.id)").fetchall()
        for name, size, sha in conn.execute("SELECT storage_name,size,sha256 FROM files"):
            data = (path / "uploads" / name).read_bytes()
            assert (len(data), digest(data)) == (size, sha)
        return conn.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]


def rejected(func, *args, error=backup.BackupError, **kwargs):
    try:
        func(*args, **kwargs)
    except error:
        return True
    raise AssertionError("expected refusal")


async def undo(path):
    """Observe what happens when undo follows a change of policy and usage."""
    st = Settings(data_dir=path)
    upgrade.bring_up_to_date(st)
    cfg = ProviderConfig("fixture", "openai_compatible", "fixture", "cloud", "https://example.invalid",
                         config={"may_cost": True, "daily_budget_usd": 1.0})
    archive = Path(backup.run_backup(st)["path"])

    async def account(step=None):
        db = Database(st.db_path)
        try:
            mode, ledger = Connections(db, st.connections), CostLedger(db)  # default configuration, no networking
            if step:
                # Only the local ledger is invoked. The provider is never registered or contacted.
                ticket = await ledger.reserve(cfg, "fixture", "chat", price=Price(0, 0, 0.5), prompt_tokens=1, max_tokens=1)
                ticket.saw({"cost": 0.5})
                ticket.end("complete")
                mode.choose(step)
            return {"mode": mode.mode(), "daily": ledger.spent(cfg)["daily"]}
        finally:
            db.close()

    before = await account("normal")
    backup.restore_backup(archive, path, force=True)
    restored = await account()
    assert restored == before
    now = await account("this_computer")
    assert now == {"mode": "this_computer", "daily": 1.0}
    backup.undo_restore(path)
    after = await account()
    return {"before_restore": before, "after_restore": restored, "before_undo": now, "after_undo": after,
            "invariant": now == after}


CREATE8 = """
assert __version__ == "0.1.0rc8"
upgrade.bring_up_to_date(st)
ctx = build_context(st)
user = ctx.auth.create_user("old", secrets.token_hex(16), is_admin=True)
ctx.db.execute("INSERT INTO projects(id,owner_id,name,created_at,updated_at) VALUES ('p_old',?,'Legacy',1,1)", (user.id,))
ctx.workspace.ensure("p_old")
ctx.workspace.write("p_old", "guide.txt", "Crimson field guide")
FileStore(ctx.db, st.uploads_dir, 1000).save(user.id,io.BytesIO(b"Cobalt specimen"),"old.txt",
    project_id="p_old",conversation_id=None,classification="private",kind="document")
assert asyncio.run(ctx.retrieval.index_project("p_old"))["indexed"] == 2
ctx.db.close()
"""
ROLLBACK8 = """
assert __version__ == "0.1.0rc8"
assert upgrade.inspect(st)["state"] == "newer"
backup.restore_backup(Path(sys.argv[2]), path, force=True)
assert upgrade.bring_up_to_date(st)["schema"] == 9
ctx = build_context(st)
hits, info = asyncio.run(ctx.retrieval.search(["p_old"], "Cobalt", mode="keyword"))
assert len(hits) == 1 and "specimen" in hits[0].text and ctx.auth.user_count() == 1
assert ctx.workspace.read("p_old", "guide.txt")["content"] == "Crimson field guide"
ctx.db.close()
"""
KILL_UPGRADE = """
assert __version__ == "0.1.0rc9"
migrated = upgrade._migrated
def stop(db_file):
    migrated(db_file)
    os._exit(73)
upgrade._migrated = stop
upgrade.bring_up_to_date(st)
"""


async def migration(path):
    old = path.parent / "release8"
    old.mkdir()
    source = subprocess.check_output(["git", "archive", RC8, "backend"], cwd=ROOT)  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
    subprocess.run(["tar", "-xf", "-", "-C", old], input=source, check=True)  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
    process(CREATE8, path, expected=0, source=old)
    assert verify_db(path) == 9
    st = settings(path)
    preview = upgrade.rehearse(st)
    assert verify_db(path) == 9 and len(preview["would_apply"]) == 9
    process(KILL_UPGRADE, path)
    assert verify_db(path) == 9
    point = Path(datadir.read_state(path)["before_upgrade"]["path"])
    assert backup.verify_backup(point)["ok"]
    done = upgrade.bring_up_to_date(st)
    assert verify_db(path) == 18 and len(done["applied"]) == 9
    assert (st.workspaces_dir / "p_old" / "guide.txt").read_text() == "Crimson field guide"
    with closing(sqlite3.connect(st.db_path)) as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM chunks").fetchone() == (2,)
    again = upgrade.bring_up_to_date(st)
    assert not again["applied"]
    process(ROLLBACK8, path, done["backup"], source=old, expected=0)
    assert verify_db(path) == 9
    # Independent second installation. Damage the recovery point between attempts.
    second = path.parent / "second"
    process(CREATE8, second, expected=0, source=old)
    process(KILL_UPGRADE, second)
    saved = Path(datadir.read_state(second)["before_upgrade"]["path"])
    assert backup.verify_backup(saved)["ok"]
    saved.write_bytes(saved.read_bytes()[:128])  # noqa: ASYNC240 - serial fixture step outside the concurrent phase
    assert rejected(backup.verify_backup, saved)
    retry = upgrade.bring_up_to_date(settings(second))
    try:
        usable = backup.verify_backup(Path(retry["backup"]))["ok"]
    except backup.BackupError:
        usable = False
    return {"schema_sequence": [9, 9, 18, 18, 9], "rehearsed": len(preview["would_apply"]),
            "first_child_exit": 73, "rc8_search_after_rollback": True, "rc8_user_count": 1,
            "retry_after_truncation_schema": verify_db(second), "reused_damaged_file": Path(retry["backup"]) == saved,
            "retry_backup_valid": usable, "invariant": usable}


async def crashes(path):
    st = settings(path)
    upgrade.bring_up_to_date(st)
    process("""
db = Database(st.db_path)
db.execute("INSERT INTO settings VALUES('flag','1',1)")
with db.tx() as c:
    c.execute("UPDATE settings SET value_json='2' WHERE key='flag'")
    os._exit(73)
""", path)
    assert st.db_path.with_name("airag.db-wal").exists()
    with closing(sqlite3.connect(st.db_path)) as db:
        assert db.execute("SELECT value_json FROM settings WHERE key='flag'").fetchone() == ("1",)
    process("""
write = backup._Sink.write
def stop(self,data):
    n = write(self, data)
    self.flush()
    os._exit(73)
backup._Sink.write = stop
backup.run_backup(st)
""", path)
    assert not backup.list_backups(st.backups_dir)
    assert len(list(st.backups_dir.glob("*.partial"))) == 1
    with datadir.operation(path, "tidy"):
        removed = datadir.remove_leftovers(path)
    assert not list(st.backups_dir.glob("*.partial"))
    archive = Path(backup.run_backup(st)["path"])
    with closing(sqlite3.connect(st.db_path, isolation_level=None)) as db:
        db.execute("UPDATE settings SET value_json='3' WHERE key='flag'")
    process("""
replace = os.replace
def stop(src, dest):
    replace(src, dest)
    if Path(src) == st.db_path:
        os._exit(73)
os.replace = stop
backup.restore_backup(Path(sys.argv[2]), path, force=True)
""", path, archive)
    assert (path / datadir.JOURNAL).exists() and not st.db_path.exists()
    assert datadir.finish_interrupted_restore(path) and not datadir.finish_interrupted_restore(path)
    previous = Path(datadir.read_state(path)["last_restore"]["previous_moved_to"])
    for folder, flag in ((path, "1"), (previous, "3")):
        assert verify_db(folder) == 18
        with closing(sqlite3.connect(folder / "airag.db")) as db:
            assert db.execute("SELECT value_json FROM settings WHERE key='flag'").fetchone() == (flag,)
    return {"terminations": 3, "committed_value": 1, "uncommitted_value_discarded": 2,
            "visible_after_backup_kill": 0, "tidied": removed["removed"], "journal_replays": 1,
            "restored_value": 1, "aside_value": 3}


def rows(path):
    # Compare individual values, including vector BLOBs. No database material is printed.
    with closing(sqlite3.connect(path / "airag.db")) as con:
        snapshot = {}
        for table in ("users", "projects", "files", "conversations", "messages", "documents", "chunks", "embeddings",
                      "index_state", "providers", "agent_runs", "agent_approvals", "evaluations", "evaluation_items"):
            snapshot[table] = con.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()  # noqa: S608
        return snapshot


def tree(data):
    return {str(p.relative_to(data)): digest(p.read_bytes()) for base in ("uploads", "workspaces", "patch-backups")
            for p in (data / base).rglob("*") if p.is_file() and not p.is_symlink()}


def prepare_records(ctx, pid):
    """Use AIRAG services for runs and approval. Seed one completed evaluation directly."""
    db = ctx.db
    owner = db.scalar("SELECT id FROM users")
    proj = dict(db.one("SELECT * FROM projects WHERE id=?", (pid,)))
    roles = {"default": {"provider_id": "simulated"}}
    for task in ("Wait for a plan", "Prepare a note"):
        rid = ctx.agent.create(owner, proj, request=task, roles=roles)["id"]
        if task.startswith("Wait"):
            run = ctx.agent.row(owner, rid)
            transition(db, run, S.ANALYZING)
            transition(db, run, S.PLANNING)
            ctx.agent.engine.request_approval(run, "plan", S.AWAITING_PLAN_APPROVAL, digest=digest(b"test plan"))
    db.execute("INSERT INTO evaluations(id,owner_id,kind,title,evidence,status,created_at) "
               "VALUES('trial',?,'app','Drill','app','completed',1)", (owner,))
    db.execute("INSERT INTO evaluation_items(evaluation_id,case_id,repetition,status,outcome) "
               "VALUES('trial','case',1,'done','ok')")
    ctx.providers.upsert(ProviderConfig("pool", "worker_pool", "Test pool", "worker_pool"))
    enrollment, _ = ctx.broker.create_enrollment("pool")
    ctx.broker.register(enrollment, name="fixture", models=[], capabilities={})
    for table in ("sessions", "worker_enrollments", "workers"):
        assert db.scalar(f"SELECT count(*) FROM {table}") == 1  # noqa: S608


async def roundtrip(path):
    pw = secrets.token_hex(16)
    async with application(path, pw, True) as (ctx, c):
        st, db = ctx.settings, ctx.db
        assert not migrate(db)
        pragmas = {n: db.scalar("PRAGMA " + n) for n in ("journal_mode", "foreign_keys", "synchronous", "busy_timeout")}
        assert pragmas == {"journal_mode": "wal", "foreign_keys": 1, "synchronous": 2, "busy_timeout": 10000}
        pid = await project(c)
        fid = (await upload(c, pid))["id"]
        ctx.workspace.write(pid, "readme.txt", "Synthetic repository note.")
        repo = st.workspaces_dir / pid
        (repo / "empty").mkdir()
        (repo / "link").symlink_to("readme.txt")
        (repo / "readme.txt").chmod(0o700)
        # Synthetic repository, files and object database wholly inside this test.
        subprocess.run(["git", "init", "--template=", "--quiet", "--initial-branch=sample"], cwd=repo, check=True)  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
        subprocess.run(["git", "add", "--", "readme.txt"], cwd=repo, check=True)  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
        (st.patch_backups_dir / "fixture").write_text("Previous content")
        assert (await index(c, pid))["indexed"] == 2
        cid, _, messages = await conversation(c, pid)
        assert len(await hits(c, pid)) == 1
        prepare_records(ctx, pid)
        ctx.connections.choose("own_network")
        assert verify_db(path) == 18
        before = rows(path)
        files = tree(path)
        result = backup.run_backup(st)
        archive = Path(result["path"])
        assert archive.stat().st_mode & 0o777 == 0o600  # noqa: ASYNC240 - serial fixture step outside the concurrent phase
        assert digest(archive.read_bytes()) == result["sha256"]  # noqa: ASYNC240 - serial fixture step outside the concurrent phase
        assert result["verified"] and not result["problem_count"] and result["point_in_time"]
        info = backup.verify_backup(archive)
        for table, values in before.items():
            assert info["counts"][table] == len(values) and values
        assert all(info["counts"][t] == 0 for t in ("sessions", "worker_enrollments", "workers"))
        assert info["settings"]["changed"]["connections"] == "this_computer"
        assert "data_dir" in info["settings"]["set_again"]
        with tarfile.open(archive, "r:gz") as tar:
            manifest = json.load(tar.extractfile("manifest.json"))
            for member in manifest["files"]:
                value = tar.extractfile(member["path"]).read()
                assert (len(value), digest(value)) == (member["size"], member["sha256"])
        assert rejected(backup.restore_backup, archive, path, force=True, error=datadir.InUse)
        moved = path.parent / "transport.tar.gz"
        shutil.copy2(archive, moved)
    path.rename(path.parent / "detached")
    target = path.parent / "home" / "other-owner" / "Data with spaces"
    assert backup.restore_backup(moved, target, dry_run=True)["restorable_here"] and not target.exists()
    for n in range(2):
        result = backup.restore_backup(moved, target, force=bool(n))
        assert bool(result["previous_moved_to"]) == bool(n)
        assert verify_db(target) == 18 and rows(target) == before and tree(target) == files
        new_repo = target / "workspaces" / pid
        assert (new_repo / "empty").is_dir() and os.readlink(new_repo / "link") == "readme.txt"
        assert (new_repo / "readme.txt").stat().st_mode & 0o700 == 0o700
        assert subprocess.check_output(["git", "show", ":readme.txt"], cwd=new_repo) == b"Synthetic repository note."  # noqa: ASYNC221 - serial fixture step outside the concurrent phase
        with closing(sqlite3.connect(target / "airag.db")) as db:
            for table in ("sessions", "worker_enrollments", "workers"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)  # noqa: S608
        for _ in range(2):
            async with application(target, pw) as (ctx, c):
                assert (await c.get("/api/files/" + fid + "/content")).content == SAMPLE
                assert len(await hits(c, pid)) == 1
                assert (await api(c, "GET", "conversations/" + cid))["messages"] == messages
                states = sorted(r[0] for r in ctx.db.query("SELECT state FROM agent_runs"))
                assert states == ["AWAITING_PLAN_APPROVAL", "PAUSED"]
                assert ctx.connections.chosen() == "own_network" and ctx.connections.mode() == "this_computer"
                assert ctx.db.scalar("SELECT count(*) FROM audit_log WHERE action='restore.first_start'") == 1
                assert ctx.db.scalar("SELECT count(*) FROM agent_approvals WHERE status='pending'") == 1
                assert ctx.db.scalar("SELECT outcome FROM evaluation_items") == "ok"
    return {"schema": 18, "pragmas": pragmas, "restores": 2, "startups_per_restore": 2,
            "equal_before_start": {k: len(v) for k, v in before.items()}, "files_matched": len(files),
            "sessions_workers_enrollments_after": [0, 0, 0], "states_after_start": states, "active_restore_refused": True,
            "empty_directory_link_mode_git_index_preserved": True, "archive_mode": "0600"}


async def damage(path):
    async with application(path, secrets.token_hex(16), True) as (ctx, c):
        st = ctx.settings
        pid = await project(c)
        await upload(c, pid)
        ctx.workspace.write(pid, "note.txt", "before")
        native = backup._snapshot
        reached, release = threading.Event(), threading.Event()
        calls = []

        def wait(*args):
            native(*args)
            calls.append(1)
            if len(calls) == 1:
                reached.set()
                assert release.wait(30)

        with patch.object(backup, "_snapshot", wait):
            job = asyncio.create_task(asyncio.to_thread(backup.run_backup, st))
            try:
                assert await asyncio.to_thread(reached.wait, 30)
                assert rejected(backup.run_backup, st, error=datadir.InUse)
                ctx.workspace.write(pid, "note.txt", "after")
                await upload(c, pid, title="second.txt", body=b"Alternate content")
            finally:
                release.set()
            saved = await job
        assert len(calls) == 2 and saved["point_in_time"]
        archive = Path(saved["path"])
        snap = backup.verify_backup(archive)
        assert snap["counts"]["files"] == 2
        with tarfile.open(archive, "r:gz") as tar:
            assert tar.extractfile(f"data/workspaces/{pid}/note.txt").read() == b"after"
        target = path.parent / "unpacked"
        for suffix in ("truncated", "corrupt"):
            bad = path.parent / (suffix + ".tar.gz")
            contents = bytearray(archive.read_bytes())  # noqa: ASYNC240 - serial fixture step outside the concurrent phase
            if suffix == "truncated":
                contents = contents[:len(contents) // 2]
            else:
                contents[-8] ^= 1
            bad.write_bytes(contents)
            assert rejected(backup.verify_backup, bad)
            assert rejected(backup.restore_backup, bad, target)
            assert not datadir.has_data(target)
        with patch.object(backup, "RESERVE_BYTES", shutil.disk_usage(path).total + 1):
            assert rejected(backup.run_backup, st)
            assert rejected(backup.restore_backup, archive, target, error=backup.NotEnoughSpace)
        assert not datadir.has_data(target)
        assert verify_db(path) == 18
        assert len(backup.list_backups(st.backups_dir)) == 1
        return {"snapshot_attempts": len(calls), "uploads_after_retry": 2, "workspace_after_retry": "after",
                "concurrent_backup_refused": True, "corrupt_and_truncated_refused": 2,
                "simulated_low_space_refusals": 2, "partial_installations": 0}


async def counters(path):
    st = Settings(data_dir=path)
    upgrade.bring_up_to_date(st)
    cfg = ProviderConfig("fake", "simulated", "Fixture", "local", config={"daily_request_limit": 1})
    ctx = build_context(st)
    try:
        ctx.providers.upsert(cfg)
        user = ctx.auth.create_user("observer", secrets.token_hex(16))
        ctx.db.execute("INSERT INTO conversations(id,owner_id,title,classification,settings_json,created_at,updated_at) "
                       "VALUES('demo',?,'Trial','public',?,1,1)", (user.id, json.dumps({"web_research": True})))
        conv = ctx.chat.get_conversation(user.id, "demo")
        ctx.research.save("wiki", "mediawiki", "Trial", "https://example.invalid", {"daily_limit": 1}, True)
        archive = Path(backup.run_backup(st)["path"])
        ctx.providers._count(cfg)
        assert rejected(ctx.providers._count, cfg, error=ProviderError)
        demo = ctx.research
        demo.transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"query": {"search": []}}))
        preview = demo.preview(conv, "public", "wiki", "cedar")
        result = await demo.search(conv, lambda: "public", "wiki", "cedar", 5, preview["token"])
        assert result["status"] == "done"
        assert rejected(demo.preview, conv, "public", "wiki", "cedar", error=ResearchError)
        assert ctx.providers.usage_today(cfg.id)["requests"] == demo.used_today("wiki") == 1
    finally:
        await ctx.shutdown()
    backup.restore_backup(archive, path, force=True)
    ctx = build_context(st)
    try:
        await ctx.startup(background=False)
        counts = [ctx.providers.usage_today(cfg.id)["requests"], ctx.research.used_today("wiki")]
        if counts[0] == 0:
            ctx.providers._count(ctx.providers.get_config(cfg.id))
        if counts[1] == 0:
            assert ctx.research.preview(conv, "public", "wiki", "cedar")["left_today"] == 1
        return {"provider_and_research_limits": [1, 1], "before": [1, 1], "after": counts, "invariant": counts == [1, 1]}
    finally:
        await ctx.shutdown()


async def main(root, requested):
    results = {}
    for check in (undo, migration, crashes, roundtrip, damage, counters):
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
