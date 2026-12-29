"""What the long run of the stability test found: things that only matter when the application runs for weeks."""

from __future__ import annotations

import asyncio
import gc
import io
import os
import time
import tracemalloc
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from airag.core.files import FileStore
from airag.ops import datadir
from airag.ops.backup import create_backup, verify_backup
from airag.retrieval.service import _read_regular_file
from airag.workspace import safefs
from airag.workspace.archives import import_archive


def keyed_by(what: str) -> list[str]:
    """Collections in memory that still have an entry for this id."""
    def about(key: object) -> bool:
        return what in key if isinstance(key, tuple) else key == what

    return [f"{type(o).__name__} with {len(o)} entries" for o in gc.get_objects() if type(o) in (dict, set) and any(about(k) for k in list(o))]


def test_defect_nothing_stays_in_memory_of_a_project_that_is_gone(app_ctx: Any) -> None:
    """There was a lock for indexing for every project that had ever existed."""
    c, _ = app_ctx
    pid = c.post("/api/projects", json={"name": "short-lived"}).json()["id"]
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "# Zebra\n\nThe zebra eats grass.\n"}).raise_for_status()
    assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 1
    assert c.post(f"/api/projects/{pid}/search", json={"query": "zebra"}).json()["results"]
    assert keyed_by(pid), "the vectors of the project are in memory while it is in use: this test sees them"
    c.delete(f"/api/projects/{pid}").raise_for_status()
    gc.collect()
    assert keyed_by(pid) == []


def test_a_project_is_indexed_by_one_at_a_time_also_after_a_failure(app_ctx: Any, monkeypatch: Any) -> None:
    c, ctx = app_ctx
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    calls: list[str] = []

    async def slow(project_id: str, **_: Any) -> dict[str, Any]:
        calls.append(project_id)
        await asyncio.sleep(0.05)
        if len(calls) == 3:
            raise RuntimeError("synthetic")
        return {"status": "ready"}

    async def scenario() -> list[Any]:
        at_once = await asyncio.gather(*(ctx.retrieval.index_project(p) for p in (pid, pid, "p_other")))
        fails = await asyncio.gather(ctx.retrieval.index_project(pid), return_exceptions=True)
        return [*at_once, str(fails[0]), await ctx.retrieval.index_project(pid)]

    monkeypatch.setattr(ctx.retrieval, "_index", slow)
    ready, busy = {"status": "ready"}, {"status": "already_running"}
    assert asyncio.run(scenario()) == [ready, busy, ready, "synthetic", ready]
    assert calls == [pid, "p_other", pid, pid]


def with_patch(c: Any, name: str) -> tuple[str, str]:
    """A project with a file that a patch has changed."""
    pid = c.post("/api/projects", json={"name": name}).json()["id"]
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "secret plan\n"}).raise_for_status()
    patch = c.post(f"/api/projects/{pid}/patches", json={"title": "x", "edits": {"a.txt": "changed\n"}}).json()["id"]
    c.post(f"/api/projects/{pid}/patches/{patch}/decision", json={"approve": True}).raise_for_status()
    return pid, patch


def test_defect_the_saved_files_of_patches_go_with_their_project(app_ctx: Any) -> None:
    """They stayed, with the old content, and went into every backup: 17,500 directories after five hours."""
    c, ctx = app_ctx
    saved = ctx.settings.patch_backups_dir
    gone, _ = with_patch(c, "gone")
    stays, patch = with_patch(c, "stays")
    assert len(list(saved.iterdir())) == 2 and (saved / patch / "0.orig").read_text() == "secret plan\n"
    c.delete(f"/api/projects/{gone}").raise_for_status()
    assert [p.name for p in saved.iterdir()] == [patch]
    c.post(f"/api/projects/{stays}/patches/{patch}/revert").raise_for_status()
    assert c.get(f"/api/projects/{stays}/files/content", params={"path": "a.txt"}).json()["content"] == "secret plan\n"


def test_defect_saved_files_that_belong_to_no_patch_are_removed(app_ctx: Any, tmp_path: Path) -> None:
    """Earlier versions left them behind. What a patch still needs, what is new and what is something else stays."""
    c, ctx = app_ctx
    saved = ctx.settings.patch_backups_dir
    _, needed = with_patch(c, "stays")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("x")
    old, new = "pt_" + "a" * 32, "pt_" + "b" * 32
    for name in (old, new, "notes", "pt_short"):
        (saved / name).mkdir()
        (saved / name / "0.orig").write_text("x")
    link = saved / ("pt_" + "c" * 32)
    link.symlink_to(elsewhere)
    before = time.time() - 7200
    for name in (old, needed, "notes", "pt_short"):
        os.utime(saved / name, (before, before))
    os.utime(link, (before, before), follow_symlinks=False)
    assert datadir.leftovers(ctx.settings.data_dir) == [], "without the database nobody knows what is needed"
    ctx.tidy()
    assert sorted(p.name for p in saved.iterdir()) == sorted([needed, new, "notes", "pt_short", link.name])
    assert (elsewhere / "keep.txt").exists()


def test_small_files_are_read_with_small_buffers(app_ctx: Any, tmp_path: Path) -> None:
    """1 MB was reserved for every file, however small. Memory that comes from the system each time made the check of a backup of 20,000 files a third slower."""
    _, ctx = app_ctx
    small, text, into = tmp_path / "small.txt", b"a small file\n", tmp_path / "into"
    small.write_bytes(text)
    into.mkdir()
    with zipfile.ZipFile(tmp_path / "small.zip", "w") as z:
        z.writestr("a.txt", text)
    store, owner = FileStore(ctx.db, ctx.settings.uploads_dir, 10_000_000), ctx.db.scalar("SELECT id FROM users LIMIT 1")
    backup = create_backup(ctx.settings, tmp_path / "backup.tar.gz")
    readers: dict[str, Callable[[], Any]] = {
        "search index": lambda: _read_regular_file(small, 10_000_000),
        "workspace": lambda: safefs.read_file(str(tmp_path), "small.txt", 10_000_000),
        "archive": lambda: import_archive(str(into), tmp_path / "small.zip", overwrite=True),
        "upload": lambda: store.save(owner, io.BytesIO(text), "a.txt", project_id=None, conversation_id=None, classification="internal", kind="attachment"),
        "backup": lambda: verify_backup(backup, scratch=tmp_path)}
    most = {}
    for name, read in readers.items():
        read()
        tracemalloc.start()
        try:
            read()
            most[name] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert {k: v for k, v in most.items() if v > 700_000} == {}, most
